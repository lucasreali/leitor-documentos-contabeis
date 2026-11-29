"""Adapters reais de PDF, OCR e QR. Tesseract e poppler só existem dentro do container."""

from __future__ import annotations

import io

import cv2
import numpy as np
import pdfplumber
import pytesseract
from pdf2image import convert_from_bytes
from PIL import Image

from leitor.extraction.preprocessamento import preparar_para_ocr
from leitor.ports import ResultadoOCR


class TextoPdfplumber:
    def extrair_texto(self, pdf: bytes) -> list[str]:
        with pdfplumber.open(io.BytesIO(pdf)) as doc:
            return [(pagina.extract_text() or "") for pagina in doc.pages]


class RenderizadorPdf2Image:
    def __init__(self, dpi: int = 300, max_paginas: int = 20) -> None:
        self.dpi = dpi
        self.max_paginas = max_paginas

    def renderizar(self, pdf: bytes) -> list[Image.Image]:
        # Limite de páginas: um PDF enorme não pode ocupar a API por minutos.
        return list(convert_from_bytes(pdf, dpi=self.dpi, last_page=self.max_paginas))


class OCRTesseract:
    """Tesseract com por+deu+fra+eng, após cinza, correção de inclinação e binarização."""

    def __init__(self, idiomas: str = "por+deu+fra+eng", psm: int = 4) -> None:
        self.idiomas = idiomas
        self.config = f"--oem 1 --psm {psm}"

    def reconhecer(self, imagem: Image.Image) -> ResultadoOCR:
        pronta, _ = preparar_para_ocr(imagem)
        texto: str = pytesseract.image_to_string(pronta, lang=self.idiomas, config=self.config)
        dados = pytesseract.image_to_data(
            pronta, lang=self.idiomas, config=self.config, output_type=pytesseract.Output.DICT
        )
        confs = [
            float(c)
            for c, p in zip(dados["conf"], dados["text"], strict=True)
            if float(c) >= 0 and str(p).strip()
        ]
        confianca = sum(confs) / len(confs) if confs else 0.0
        return ResultadoOCR(texto=texto, confianca=confianca)


class LeitorQROpenCV:
    """Lê QR codes com o detector do OpenCV (sem dependência nativa extra como a libzbar)."""

    def __init__(self) -> None:
        self._detector = cv2.QRCodeDetector()

    def ler(self, imagem: Image.Image) -> list[str]:
        cinza = np.asarray(imagem.convert("L"), dtype=np.uint8)
        # Tenta na resolução original e reduzida: o detector às vezes falha em imagens grandes.
        for escala in (1.0, 0.5, 0.35):
            alvo = cinza if escala == 1.0 else cv2.resize(cinza, None, fx=escala, fy=escala)
            ok, textos, _, _ = self._detector.detectAndDecodeMulti(alvo)
            achados = [t for t in textos if t] if ok else []
            if achados:
                return achados
            texto, _, _ = self._detector.detectAndDecode(alvo)
            if texto:
                return [texto]
        return []
