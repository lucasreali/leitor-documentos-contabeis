"""Portas (interfaces) do sistema. Cada uma tem um adapter real e um falso para testes."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from PIL.Image import Image

from leitor.domain.llm_schema import ExtracaoLLM
from leitor.domain.models import ResultadoExtracao, Status


@dataclass(frozen=True)
class ResultadoOCR:
    texto: str
    confianca: float  # média de confiança das palavras, 0 a 100


class OCRPort(Protocol):
    def reconhecer(self, imagem: Image) -> ResultadoOCR: ...


class LLMPort(Protocol):
    def extrair(self, texto: str) -> ExtracaoLLM: ...


class LeitorQRPort(Protocol):
    def ler(self, imagem: Image) -> list[str]: ...


class RenderizadorPDFPort(Protocol):
    def renderizar(self, pdf: bytes) -> list[Image]: ...


class TextoPDFPort(Protocol):
    def extrair_texto(self, pdf: bytes) -> list[str]:
        """Texto embutido de cada página (string vazia se a página é só imagem)."""
        ...


@dataclass
class DocumentoSalvo:
    id: uuid.UUID
    nome_arquivo: str
    tipo_conteudo: str
    sha256: str
    resultado: ResultadoExtracao
    criado_em: datetime
    atualizado_em: datetime
    correcoes: list[dict[str, Any]] = field(default_factory=list)


class RepositorioPort(Protocol):
    def salvar(
        self, nome_arquivo: str, tipo_conteudo: str, conteudo: bytes, resultado: ResultadoExtracao
    ) -> DocumentoSalvo: ...

    def obter(self, id: uuid.UUID) -> DocumentoSalvo | None: ...

    def obter_original(self, id: uuid.UUID) -> bytes | None: ...

    def listar(self, status: Status | None = None) -> list[DocumentoSalvo]: ...

    def atualizar(
        self, id: uuid.UUID, resultado: ResultadoExtracao, correcao: dict[str, Any]
    ) -> DocumentoSalvo: ...
