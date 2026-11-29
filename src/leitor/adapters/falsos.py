"""Implementações falsas das portas, para testes sem rede, sem chave e sem Tesseract."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from PIL import Image

from leitor.domain.llm_schema import ExtracaoLLM
from leitor.domain.models import ResultadoExtracao, Status
from leitor.ports import DocumentoSalvo, ResultadoOCR


@dataclass
class OCRFalso:
    texto: str = ""
    confianca: float = 90.0
    chamadas: int = 0

    def reconhecer(self, imagem: Image.Image) -> ResultadoOCR:
        self.chamadas += 1
        return ResultadoOCR(texto=self.texto, confianca=self.confianca)


@dataclass
class LLMFalso:
    """Devolve sempre a mesma extração e guarda os textos recebidos."""

    resposta: ExtracaoLLM = field(default_factory=ExtracaoLLM)
    textos: list[str] = field(default_factory=list)
    erro: Exception | None = None

    def extrair(self, texto: str) -> ExtracaoLLM:
        self.textos.append(texto)
        if self.erro:
            raise self.erro
        return self.resposta


@dataclass
class LeitorQRFalso:
    payloads: list[str] = field(default_factory=list)

    def ler(self, imagem: Image.Image) -> list[str]:
        return list(self.payloads)


@dataclass
class RenderizadorFalso:
    paginas: int = 1
    chamadas: int = 0

    def renderizar(self, pdf: bytes) -> list[Image.Image]:
        self.chamadas += 1
        return [Image.new("RGB", (10, 10), "white") for _ in range(self.paginas)]


@dataclass
class TextoPDFFalso:
    paginas: list[str] = field(default_factory=list)

    def extrair_texto(self, pdf: bytes) -> list[str]:
        return list(self.paginas)


class RepositorioMemoria:
    def __init__(self) -> None:
        self._docs: dict[uuid.UUID, DocumentoSalvo] = {}
        self._originais: dict[uuid.UUID, bytes] = {}

    def salvar(
        self, nome_arquivo: str, tipo_conteudo: str, conteudo: bytes, resultado: ResultadoExtracao
    ) -> DocumentoSalvo:
        agora = datetime.now(UTC)
        doc = DocumentoSalvo(
            id=uuid.uuid4(),
            nome_arquivo=nome_arquivo,
            tipo_conteudo=tipo_conteudo,
            sha256=hashlib.sha256(conteudo).hexdigest(),
            resultado=resultado,
            criado_em=agora,
            atualizado_em=agora,
        )
        self._docs[doc.id] = doc
        self._originais[doc.id] = conteudo
        return doc

    def obter(self, id: uuid.UUID) -> DocumentoSalvo | None:
        return self._docs.get(id)

    def obter_original(self, id: uuid.UUID) -> bytes | None:
        return self._originais.get(id)

    def listar(self, status: Status | None = None) -> list[DocumentoSalvo]:
        docs = sorted(self._docs.values(), key=lambda d: d.criado_em)
        return [d for d in docs if status is None or d.resultado.status == status]

    def atualizar(
        self, id: uuid.UUID, resultado: ResultadoExtracao, correcao: dict[str, Any]
    ) -> DocumentoSalvo:
        doc = self._docs[id]
        doc.resultado = resultado
        doc.correcoes.append(correcao)
        doc.atualizado_em = datetime.now(UTC)
        return doc
