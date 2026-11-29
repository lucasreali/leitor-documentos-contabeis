"""Roda o Tesseract, o poppler e o OpenCV de verdade. Só dentro do container."""

import io
import shutil

import pytest
from PIL import Image, ImageDraw, ImageFont

from leitor.adapters.reais import OCRTesseract, RenderizadorPdf2Image

pytestmark = [
    pytest.mark.tesseract,
    pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract não instalado"),
]


def imagem_com_texto(angulo: float) -> Image.Image:
    img = Image.new("L", (1600, 500), 255)
    desenho = ImageDraw.Draw(img)
    fonte = ImageFont.load_default(size=48)
    desenho.text((60, 60), "RECHNUNG Nr. 2026-117", fill=0, font=fonte)
    desenho.text((60, 160), "Total CHF 1'081.00", fill=0, font=fonte)
    desenho.text((60, 260), "Fällig am 15.12.2026", fill=0, font=fonte)
    return img.rotate(angulo, expand=True, fillcolor=255)


@pytest.mark.parametrize("angulo", [0.0, 2.0, -2.5])
def test_ocr_le_texto_com_inclinacao(angulo: float) -> None:
    r = OCRTesseract().reconhecer(imagem_com_texto(angulo))
    assert "RECHNUNG" in r.texto
    assert "1'081.00" in r.texto
    assert "am 15.12.2026" in r.texto  # o trema às vezes sai errado (Füllig) com rotação
    assert r.confianca > 60


def test_pdf_escaneado_renderizado_pelo_poppler() -> None:
    buf = io.BytesIO()
    imagem_com_texto(1.5).convert("RGB").save(buf, "PDF", resolution=150)
    paginas = RenderizadorPdf2Image(dpi=150).renderizar(buf.getvalue())
    assert len(paginas) == 1
    assert "RECHNUNG" in OCRTesseract().reconhecer(paginas[0]).texto
