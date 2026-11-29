"""Modelos do domínio: o resultado final e validado da leitura de um documento."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class TipoDocumento(StrEnum):
    NFE = "nfe"
    NOTA_FISCAL = "nota_fiscal"
    RECIBO = "recibo"
    FATURA = "fatura"
    FATURA_QR = "fatura_qr"
    OUTRO = "outro"


class Status(StrEnum):
    EXTRAIDO = "extraido"
    REVISAO = "revisao"
    REJEITADO = "rejeitado"


class Origem(StrEnum):
    """De onde veio o valor de um campo."""

    XML = "xml"
    TEXTO = "texto"
    OCR = "ocr"
    LLM = "llm"
    QR = "qr"
    MANUAL = "manual"


class CamadaTexto(StrEnum):
    """Como o texto bruto do documento foi obtido."""

    XML = "xml"
    TEXTO = "texto"
    OCR = "ocr"


class Moeda(StrEnum):
    BRL = "BRL"
    CHF = "CHF"
    EUR = "EUR"


class Parte(BaseModel):
    """Emissor ou destinatário. `identificador` é CNPJ, CPF ou UID suíço (CHE-...)."""

    model_config = ConfigDict(extra="forbid")

    nome: str | None = None
    identificador: str | None = None


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")

    descricao: str
    quantidade: Decimal = Decimal("1")
    valor_unitario: Decimal | None = None
    valor_total: Decimal


class Imposto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tipo: str
    valor: Decimal


class DadosDocumento(BaseModel):
    """JSON final de um documento. Valores monetários sempre em Decimal, nunca float."""

    model_config = ConfigDict(extra="forbid")

    tipo_documento: TipoDocumento = TipoDocumento.OUTRO
    numero: str | None = None
    emissor: Parte = Field(default_factory=Parte)
    destinatario: Parte | None = None
    data_emissao: date | None = None
    data_vencimento: date | None = None
    itens: list[Item] = Field(default_factory=list)
    impostos: list[Imposto] = Field(default_factory=list)
    total: Decimal | None = None
    moeda: Moeda | None = None
    iban: str | None = None
    referencia: str | None = None


class ResultadoExtracao(BaseModel):
    """Tudo o que o pipeline produz para um documento."""

    dados: DadosDocumento
    origens: dict[str, Origem] = Field(default_factory=dict)
    camada_texto: CamadaTexto | None = None
    texto: str = ""
    status: Status
    motivos_revisao: list[str] = Field(default_factory=list)
    confianca_ocr: float | None = None
    confianca_llm: float | None = None
    paginas: int = 1
