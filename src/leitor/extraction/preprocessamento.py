"""Pré-processamento de imagem antes do OCR: cinza, correção de inclinação e binarização."""

from __future__ import annotations

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image

Matriz = NDArray[np.uint8]


def para_cinza(imagem: Image.Image) -> Matriz:
    return np.asarray(imagem.convert("L"), dtype=np.uint8)


def binarizar(cinza: Matriz) -> Matriz:
    """Remove ruído fino com mediana e aplica Otsu (limiar automático)."""
    suave = cv2.medianBlur(cinza, 3)
    _, binaria = cv2.threshold(suave, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return np.asarray(binaria, dtype=np.uint8)


def estimar_inclinacao(binaria: Matriz, limite: float = 5.0, passo: float = 0.25) -> float:
    """Estima o ângulo (graus) que deixa as linhas de texto horizontais.

    Usa perfil de projeção: gira a imagem reduzida em cada ângulo candidato e escolhe o
    que maximiza a variância da soma das linhas (linhas de texto bem separadas).
    """
    altura, largura = binaria.shape
    escala = min(1.0, 800 / max(altura, largura))
    pequena = cv2.resize(binaria, (int(largura * escala), int(altura * escala)))
    tinta = (255 - pequena).astype(np.float32)
    centro = (tinta.shape[1] / 2, tinta.shape[0] / 2)
    melhor_angulo, melhor_score = 0.0, -1.0
    for angulo in np.arange(-limite, limite + passo, passo):
        m = cv2.getRotationMatrix2D(centro, float(angulo), 1.0)
        girada = cv2.warpAffine(tinta, m, (tinta.shape[1], tinta.shape[0]), borderValue=0.0)
        score = float(np.var(girada.sum(axis=1)))
        if score > melhor_score:
            melhor_angulo, melhor_score = float(angulo), score
    return melhor_angulo


def girar(imagem: Matriz, angulo: float) -> Matriz:
    altura, largura = imagem.shape
    m = cv2.getRotationMatrix2D((largura / 2, altura / 2), angulo, 1.0)
    girada = cv2.warpAffine(imagem, m, (largura, altura), flags=cv2.INTER_CUBIC, borderValue=(255,))
    return np.asarray(girada, dtype=np.uint8)


def preparar_para_ocr(imagem: Image.Image) -> tuple[Image.Image, float]:
    """Retorna a imagem pronta para o OCR e o ângulo corrigido."""
    cinza = para_cinza(imagem)
    angulo = estimar_inclinacao(binarizar(cinza))
    if abs(angulo) >= 0.25:
        cinza = girar(cinza, angulo)
    return Image.fromarray(binarizar(cinza)), angulo
