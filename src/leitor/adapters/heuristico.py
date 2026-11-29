"""LLM falso: extrator por regras (regex sobre rótulos em pt, de, fr e en).

Implementa a mesma porta do Gemini e devolve o mesmo esquema (strings transcritas).
Serve para rodar o sistema e a avaliação sem chave de API. Foi escrito olhando os modelos
de documento deste repositório, então o resultado dele NÃO mede a qualidade de um LLM:
é uma linha de base determinística para comparar.
"""

from __future__ import annotations

import re

from leitor.domain.llm_schema import ExtracaoLLM, ImpostoLLM, ItemLLM, ParteLLM

_NUM = r"-?\d[\d.,']*\d|\d"

_ROTULOS_NUMERO = (
    r"N[úu]mero da nota|Recibo n[º°o]|Fatura n[º°o]|Rechnungsnummer|Facture n[º°o]"
    r"|Invoice no\.?|Rechnung Nr\.?|Nota n[º°o]"
)
_ROTULOS_EMISSAO = r"Data de emiss[ãa]o|Rechnungsdatum|Date de facture|Invoice date|Datum"
_ROTULOS_VENCIMENTO = r"Vencimento|F[äa]llig am|[ÉE]ch[ée]ance|Due date"
_ROTULOS_DESTINATARIO = (
    r"TOMADOR DE SERVI[ÇC]OS|RECEBIDO DE|CLIENTE|Rechnung an|Factur[ée] [àa]|Bill to"
)
_FIM_ITENS = re.compile(
    r"^(Total|Subtotal|Sub-total|Sous-total|Zwischensumme|ISS|ICMS|MWST|TVA|VAT|IVA)\b",
    re.IGNORECASE,
)
_CABECALHO_ITENS = re.compile(r"\b(Qtd|Menge|Quantit[ée]|Qty)\b", re.IGNORECASE)
_LINHA_ITEM = re.compile(rf"^(?P<desc>.+?)\s+(?P<q>{_NUM})\s+(?P<u>{_NUM})\s+(?P<t>{_NUM})\s*$")
_IMPOSTO = re.compile(
    rf"^(?P<tipo>ISS|ICMS|IPI|MWST|TVA|VAT|IVA)\b[^:\n]*:\s*(?:R\$|CHF|EUR)?\s*(?P<v>{_NUM})\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_TOTAL = re.compile(
    rf"^\s*(?:Total|Gesamttotal|Montant total)\s*(?:\([^)]*\))?\s*:?\s*(?:R\$|CHF|EUR)?\s*"
    rf"(?P<v>{_NUM})\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_IDENTIFICADOR = re.compile(
    r"\b(?:CNPJ|CPF|UID)\s*[:.]?\s*(?P<id>CHE[-\s]?\d{3}[.\s]?\d{3}[.\s]?\d{3}"
    r"|\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}|\d{3}\.?\d{3}\.?\d{3}-?\d{2})",
    re.IGNORECASE,
)
# Só espaço comum entre os grupos: \s atravessaria a quebra de linha e pegaria a linha seguinte.
_IBAN = re.compile(r"IBAN[ \t]*:?[ \t]*(?P<v>[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{1,4}){3,8})\b")
_TITULOS = re.compile(
    r"NOTA FISCAL DE SERVI[ÇC]OS|NOTA FISCAL|RECIBO|FATURA|RECHNUNG|FACTURE|INVOICE",
    re.IGNORECASE,
)


def _apos_rotulo(rotulos: str, texto: str) -> str | None:
    m = re.search(rf"(?:{rotulos})\s*:?\s*(?P<v>[^\n]+)", texto, re.IGNORECASE)
    return m.group("v").strip() if m else None


def _emissor_nome(linhas: list[str]) -> str | None:
    """Primeira linha do documento, sem o título (que o OCR às vezes junta na mesma linha)."""
    for linha in linhas[:3]:
        limpa = " ".join(_TITULOS.sub(" ", linha).split())
        if len(limpa) >= 3:
            return limpa
    return None


def _tipo(texto: str) -> str:
    cabeca = texto[:600].upper()
    if "NOTA FISCAL" in cabeca or "NFS-E" in cabeca:
        return "nota_fiscal"
    if "RECIBO" in cabeca:
        return "recibo"
    if re.search(r"FATURA|RECHNUNG|FACTURE|INVOICE", cabeca):
        return "fatura"
    return "outro"


def _moeda(texto: str) -> str | None:
    contagem = {
        "BRL": texto.count("R$"),
        "CHF": len(re.findall(r"\bCHF\b", texto)),
        "EUR": len(re.findall(r"\bEUR\b|€", texto)),
    }
    moeda, n = max(contagem.items(), key=lambda kv: kv[1])
    return moeda if n else None


def _itens(linhas: list[str]) -> list[ItemLLM]:
    itens: list[ItemLLM] = []
    dentro = False
    for linha in linhas:
        if not dentro:
            dentro = bool(_CABECALHO_ITENS.search(linha))
            continue
        if _FIM_ITENS.match(linha.strip()):
            break
        m = _LINHA_ITEM.match(linha.strip())
        if m:
            itens.append(
                ItemLLM(
                    descricao=m.group("desc"),
                    quantidade=m.group("q"),
                    valor_unitario=m.group("u"),
                    valor_total=m.group("t"),
                )
            )
    return itens


def _destinatario_nome(linhas: list[str]) -> str | None:
    for i, linha in enumerate(linhas):
        if re.fullmatch(rf"\s*(?:{_ROTULOS_DESTINATARIO})\s*:?\s*", linha, re.IGNORECASE):
            for seguinte in linhas[i + 1 : i + 3]:
                if seguinte.strip():
                    return seguinte.strip()
    return None


class LLMHeuristico:
    def extrair(self, texto: str) -> ExtracaoLLM:
        linhas = [linha for linha in texto.splitlines() if linha.strip()]
        ids = [m.group("id") for m in _IDENTIFICADOR.finditer(texto)]
        totais = _TOTAL.findall(texto)
        iban = _IBAN.search(texto)
        dest_nome = _destinatario_nome(linhas)

        extracao = ExtracaoLLM(
            tipo_documento=_tipo(texto),
            numero=_apos_rotulo(_ROTULOS_NUMERO, texto),
            emissor=ParteLLM(
                nome=_emissor_nome(linhas),
                identificador=ids[0] if ids else None,
            ),
            destinatario=ParteLLM(nome=dest_nome, identificador=ids[1] if len(ids) > 1 else None)
            if dest_nome or len(ids) > 1
            else None,
            data_emissao=_apos_rotulo(_ROTULOS_EMISSAO, texto),
            data_vencimento=_apos_rotulo(_ROTULOS_VENCIMENTO, texto),
            itens=_itens(linhas),
            impostos=[
                ImpostoLLM(tipo=m.group("tipo").upper(), valor=m.group("v"))
                for m in _IMPOSTO.finditer(texto)
            ],
            total=totais[-1] if totais else None,
            moeda=_moeda(texto),
            iban=iban.group("v") if iban else None,
        )
        essenciais = [
            extracao.numero,
            extracao.data_emissao,
            extracao.total,
            extracao.emissor.nome,
            extracao.moeda,
        ]
        extracao.confianca = sum(1 for c in essenciais if c) / len(essenciais)
        return extracao
