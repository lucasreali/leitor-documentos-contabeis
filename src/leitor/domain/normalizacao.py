"""Conversão determinística das strings transcritas para tipos do domínio."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from leitor.domain.models import Moeda, TipoDocumento

_SIMBOLOS_MOEDA = re.compile(r"(R\$|CHF|EUR|BRL|Fr\.|SFr\.|€|\$)", re.IGNORECASE)


def parse_valor(texto: str | None) -> Decimal | None:
    """Converte "R$ 1.234,56", "CHF 1'234.50", "1 234,50" ou "1234.5" em Decimal.

    Regra para o separador decimal: se há vírgula e ponto, o último é o decimal.
    Uma vírgula sozinha é decimal. Um ponto sozinho é decimal só com 1 ou 2 casas
    ("1.500" é milhar, como no Brasil). O apóstrofo suíço é sempre milhar.
    """
    if texto is None:
        return None
    s = _SIMBOLOS_MOEDA.sub("", texto)
    s = re.sub(r"[\s'’`]", "", s)
    # Negativo: "-15,00", "15,00-" (nota de crédito) ou "(15,00)".
    negativo = s.startswith("-") or s.endswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("-()+")
    if not s or not re.fullmatch(r"[\d.,]+", s):
        return None
    if "," in s and "." in s:
        decimal_sep = "," if s.rfind(",") > s.rfind(".") else "."
    elif "," in s:
        # Uma vírgula só é decimal (BR/EU: "1,500" = 1,5 litro). Várias são milhar.
        decimal_sep = "," if s.count(",") == 1 else ""
    elif "." in s:
        # Um ponto só é decimal com 1 ou 2 casas; "1.500" é milhar (formato BR).
        partes = s.split(".")
        decimal_sep = "." if len(partes) == 2 and 1 <= len(partes[1]) <= 2 else ""
    else:
        decimal_sep = ""
    milhar_sep = {",", "."} - {decimal_sep}
    for m in milhar_sep:
        s = s.replace(m, "")
    if decimal_sep:
        s = s.replace(decimal_sep, ".")
    try:
        valor = Decimal(s)
    except InvalidOperation:
        return None
    return -valor if negativo else valor


_PADROES_DATA = [
    (re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})"), ("a", "m", "d")),
    (re.compile(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{4})$"), ("d", "m", "a")),
    (re.compile(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{2})$"), ("d", "m", "a2")),
]


def parse_data(texto: str | None) -> date | None:
    """Aceita AAAA-MM-DD, DD/MM/AAAA, DD.MM.AAAA e DD-MM-AAAA (formato europeu: dia primeiro)."""
    if texto is None:
        return None
    s = texto.strip()
    for padrao, ordem in _PADROES_DATA:
        m = padrao.match(s)
        if not m:
            continue
        partes = dict(zip(ordem, m.groups(), strict=True))
        ano = int(partes["a"]) if "a" in partes else 2000 + int(partes["a2"])
        try:
            return date(ano, int(partes["m"]), int(partes["d"]))
        except ValueError:
            return None
    return None


def parse_moeda(texto: str | None) -> Moeda | None:
    if texto is None:
        return None
    s = texto.strip().upper()
    if s in {"R$", "BRL", "REAL", "REAIS"}:
        return Moeda.BRL
    if s in {"CHF", "FR.", "SFR.", "FRANKEN", "FRANCS"}:
        return Moeda.CHF
    if s in {"EUR", "€", "EURO", "EUROS"}:
        return Moeda.EUR
    return None


def parse_tipo(texto: str | None) -> TipoDocumento:
    if texto is None:
        return TipoDocumento.OUTRO
    try:
        return TipoDocumento(texto.strip().lower())
    except ValueError:
        return TipoDocumento.OUTRO


def so_digitos(texto: str) -> str:
    return re.sub(r"\D", "", texto)


def normalizar_identificador(texto: str | None) -> str | None:
    """Formata CNPJ (00.000.000/0000-00), CPF (000.000.000-00) e UID (CHE-000.000.000)."""
    if not texto:
        return None
    bruto = texto.strip().upper()
    digitos = so_digitos(bruto)
    if bruto.startswith("CHE") and len(digitos) == 9:
        return f"CHE-{digitos[0:3]}.{digitos[3:6]}.{digitos[6:9]}"
    if len(digitos) == 14:
        return f"{digitos[0:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:14]}"
    if len(digitos) == 11:
        return f"{digitos[0:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:11]}"
    return bruto


def normalizar_iban(texto: str | None) -> str | None:
    if not texto:
        return None
    # Só letras e dígitos: espaços, hífens e pontos de agrupamento saem.
    return re.sub(r"[^0-9A-Za-z]", "", texto).upper() or None
