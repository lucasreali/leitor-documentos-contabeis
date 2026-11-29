"""Esquema que o LLM preenche.

Todos os valores são strings transcritas exatamente como aparecem no documento
("1.234,56", "1'234.50", "15.03.2026"). O LLM não converte, não soma e não corrige;
a normalização e as contas são feitas depois, por código determinístico.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ParteLLM(BaseModel):
    nome: str | None = Field(default=None, description="Nome ou razão social, como escrito")
    identificador: str | None = Field(
        default=None, description="CNPJ, CPF ou UID suíço (CHE-...), como escrito"
    )


class ItemLLM(BaseModel):
    descricao: str = Field(description="Descrição do item, como escrita")
    quantidade: str | None = Field(default=None, description="Quantidade, como escrita")
    valor_unitario: str | None = Field(default=None, description="Valor unitário, como escrito")
    valor_total: str = Field(description="Valor total da linha, como escrito")


class ImpostoLLM(BaseModel):
    tipo: str = Field(description="Nome do imposto: ICMS, IPI, ISS, MWST, TVA, IVA...")
    valor: str = Field(description="Valor do imposto, como escrito")


class ExtracaoLLM(BaseModel):
    tipo_documento: str | None = Field(
        default=None, description="Um de: nota_fiscal, recibo, fatura, outro"
    )
    numero: str | None = Field(default=None, description="Número do documento")
    emissor: ParteLLM = Field(default_factory=ParteLLM)
    destinatario: ParteLLM | None = None
    data_emissao: str | None = Field(default=None, description="Data de emissão, como escrita")
    data_vencimento: str | None = Field(default=None, description="Vencimento, como escrito")
    itens: list[ItemLLM] = Field(default_factory=list)
    impostos: list[ImpostoLLM] = Field(default_factory=list)
    total: str | None = Field(default=None, description="Valor total a pagar, como escrito")
    moeda: str | None = Field(default=None, description="Moeda: BRL, CHF ou EUR")
    iban: str | None = Field(default=None, description="IBAN, se houver")
    confianca: float = Field(
        default=0.0, ge=0.0, le=1.0, description="Sua confiança de 0 a 1 na transcrição"
    )
