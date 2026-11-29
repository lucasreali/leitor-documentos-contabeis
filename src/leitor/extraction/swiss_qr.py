"""Parser determinístico do Swiss QR Code do QR-bill (Swiss Payment Standards, versão 0200).

Posições (1-based) do payload, uma por linha:
 1 SPC | 2 versão 0200 | 3 coding type 1 | 4 IBAN
 5-11 credor (tipo de endereço, nome, linha1/rua, linha2/número, CEP, cidade, país)
 12-18 ultimate creditor (reservado, vazio) | 19 valor | 20 moeda
 21-27 devedor final (mesmo layout do credor, opcional)
 28 tipo de referência | 29 referência | 30 mensagem | 31 trailer EPD
 32+ informação de cobrança e procedimentos alternativos (opcionais, ignorados)
"""

from __future__ import annotations

import re
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from leitor.domain.models import DadosDocumento, Moeda, Parte, TipoDocumento
from leitor.domain.normalizacao import normalizar_iban

_MIN_LINHAS = 31
_TIPOS_ENDERECO = {"S", "K"}
_TIPOS_REFERENCIA = {"QRR", "SCOR", "NON"}
_MOEDAS = {"CHF": Moeda.CHF, "EUR": Moeda.EUR}
# Até 9 dígitos inteiros e 2 decimais, ponto como separador (0.01 a 999999999.99).
_VALOR = re.compile(r"\d{1,9}(\.\d{1,2})?")
_IBAN = re.compile(r"(CH|LI)\d{19}")


class QRInvalido(ValueError):  # noqa: N818 - nome definido pelo contrato do módulo
    """Payload que não é um Swiss QR Code 0200 válido."""


class DadosQR(BaseModel):
    """Campos do Swiss QR Code usados pelo sistema."""

    model_config = ConfigDict(extra="forbid")

    iban: str
    credor_nome: str
    credor_pais: str | None
    valor: Decimal | None
    moeda: Moeda
    devedor_nome: str | None
    tipo_referencia: str
    referencia: str | None
    mensagem: str | None


def _separar(payload: str) -> list[str]:
    return [linha.strip() for linha in payload.lstrip("﻿").replace("\r\n", "\n").split("\n")]


def eh_swiss_qr(payload: str) -> bool:
    """Detecção barata: começa com `SPC` e versão `0200`."""
    linhas = _separar(payload)
    return len(linhas) >= 2 and linhas[0] == "SPC" and linhas[1] == "0200"


def _iban_mod97(iban: str) -> bool:
    rearranjado = iban[4:] + iban[:4]
    return int("".join(str(int(c, 36)) for c in rearranjado)) % 97 == 1


def _eh_qr_iban(iban: str) -> bool:
    """QR-IBAN: IID (posições 5-9) entre 30000 e 31999."""
    return 30000 <= int(iban[4:9]) <= 31999


_TABELA_MOD10 = (0, 9, 4, 6, 8, 2, 7, 1, 3, 5)


def _qrr_valida(ref: str) -> bool:
    """Referência QR (27 dígitos): o último é verificador, módulo 10 recursivo."""
    transporte = 0
    for c in ref[:26]:
        transporte = _TABELA_MOD10[(transporte + int(c)) % 10]
    return (10 - transporte) % 10 == int(ref[26])


def _scor_valida(ref: str) -> bool:
    """Creditor Reference ISO 11649: RF + 2 dígitos + até 21 alfanuméricos, mod 97 == 1."""
    if not re.fullmatch(r"RF\d{2}[0-9A-Z]{1,21}", ref):
        return False
    rearranjado = ref[4:] + ref[:4]
    return int("".join(str(int(c, 36)) for c in rearranjado)) % 97 == 1


def _valor(texto: str) -> Decimal | None:
    if not texto:
        return None
    if not _VALOR.fullmatch(texto):
        raise QRInvalido(f"valor inválido na linha 19: {texto!r}")
    valor = Decimal(texto)
    if valor < Decimal("0.01"):
        raise QRInvalido(f"valor inválido na linha 19: {texto!r} (mínimo 0.01)")
    return valor


def parse_swiss_qr(payload: str) -> DadosQR:
    """Valida e lê o payload do Swiss QR Code. Erros viram `QRInvalido`."""
    linhas = _separar(payload)
    if len(linhas) < _MIN_LINHAS:
        raise QRInvalido(f"payload com {len(linhas)} linhas; mínimo {_MIN_LINHAS}")

    def campo(n: int) -> str:
        return linhas[n - 1]

    if campo(1) != "SPC":
        raise QRInvalido(f"cabeçalho {campo(1)!r}; esperado SPC")
    if campo(2) != "0200":
        raise QRInvalido(f"versão {campo(2)!r}; só 0200 é suportada")
    if campo(3) != "1":
        raise QRInvalido(f"coding type {campo(3)!r}; esperado 1")
    if campo(31) != "EPD":
        raise QRInvalido(f"trailer {campo(31)!r} na linha 31; esperado EPD")

    iban = normalizar_iban(campo(4)) or ""
    if not _IBAN.fullmatch(iban) or not _iban_mod97(iban):
        raise QRInvalido(f"IBAN inválido na linha 4: {campo(4)!r}")

    if campo(5) not in _TIPOS_ENDERECO:
        raise QRInvalido(f"tipo de endereço do credor {campo(5)!r}; esperado S ou K")
    credor_nome = campo(6)
    if not credor_nome:
        raise QRInvalido("nome do credor vazio na linha 6")

    if any(linhas[11:18]):
        raise QRInvalido("ultimate creditor (linhas 12-18) deve estar vazio")

    valor = _valor(campo(19))
    moeda = _MOEDAS.get(campo(20))
    if moeda is None:
        raise QRInvalido(f"moeda {campo(20)!r} na linha 20; aceitas CHF ou EUR")

    devedor = linhas[20:27]
    if any(devedor) and campo(21) not in _TIPOS_ENDERECO:
        raise QRInvalido(f"tipo de endereço do devedor {campo(21)!r}; esperado S ou K")

    tipo_ref = campo(28)
    referencia = campo(29) or None
    if tipo_ref not in _TIPOS_REFERENCIA:
        raise QRInvalido(f"tipo de referência {tipo_ref!r}; esperado QRR, SCOR ou NON")
    if tipo_ref == "NON" and referencia is not None:
        raise QRInvalido("tipo de referência NON não admite referência na linha 29")
    if tipo_ref != "NON" and referencia is None:
        raise QRInvalido(f"tipo de referência {tipo_ref} exige referência na linha 29")
    if tipo_ref == "QRR" and not re.fullmatch(r"\d{27}", referencia or ""):
        raise QRInvalido(f"referência QRR deve ter 27 dígitos: {referencia!r}")
    if tipo_ref == "QRR" and not _qrr_valida(referencia or ""):
        raise QRInvalido(f"referência QRR com dígito verificador errado: {referencia!r}")
    if tipo_ref == "SCOR":
        referencia = (referencia or "").replace(" ", "").upper()
        if not _scor_valida(referencia):
            raise QRInvalido(f"referência SCOR (ISO 11649) inválida: {referencia!r}")
    if (tipo_ref == "QRR") != _eh_qr_iban(iban):
        raise QRInvalido("referência QRR exige QR-IBAN (IID 30000-31999), e QR-IBAN exige QRR")

    return DadosQR(
        iban=iban,
        credor_nome=credor_nome,
        credor_pais=campo(11) or None,
        valor=valor,
        moeda=moeda,
        devedor_nome=campo(22) or None,
        tipo_referencia=tipo_ref,
        referencia=referencia,
        mensagem=campo(30) or None,
    )


def qr_para_dados(q: DadosQR) -> DadosDocumento:
    """Converte os dados do QR no modelo de documento do domínio."""
    return DadosDocumento(
        tipo_documento=TipoDocumento.FATURA_QR,
        emissor=Parte(nome=q.credor_nome),
        destinatario=Parte(nome=q.devedor_nome) if q.devedor_nome else None,
        total=q.valor,
        moeda=q.moeda,
        iban=q.iban,
        referencia=q.referencia,
    )
