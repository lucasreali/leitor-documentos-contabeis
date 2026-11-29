"""Testes do parser do Swiss QR Code (QR-bill, versão 0200). Todos os dados são fictícios."""

from __future__ import annotations

from decimal import Decimal

import pytest

from leitor.domain.models import Moeda, TipoDocumento
from leitor.extraction.swiss_qr import (
    DadosQR,
    QRInvalido,
    eh_swiss_qr,
    parse_swiss_qr,
    qr_para_dados,
)

# IBANs fictícios com check digits calculados (ISO 13616, mod 97):
QR_IBAN = "CH5730000123456789012"  # IID 30000: faixa de QR-IBAN
IBAN = "CH0300700110000123456"
# Referência QR fictícia (26 dígitos + dígito verificador mod 10 recursivo).
REF_QRR = "210000000003139471430009017"


def _iban_valido(iban: str) -> bool:
    rearranjado = iban[4:] + iban[:4]
    return int("".join(str(int(c, 36)) for c in rearranjado)) % 97 == 1


def _linhas(**trocas: str) -> list[str]:
    campos = {
        "tipo": "SPC",
        "versao": "0200",
        "coding": "1",
        "iban": QR_IBAN,
        "cr_adr": "S",
        "cr_nome": "Musterfirma Fiktiv AG",
        "cr_rua": "Beispielstrasse",
        "cr_num": "12",
        "cr_cep": "8000",
        "cr_cidade": "Zürich",
        "cr_pais": "CH",
        "valor": "1949.75",
        "moeda": "CHF",
        "ud_adr": "K",
        "ud_nome": "Max Fiktiv",
        "ud_l1": "Testweg 3",
        "ud_l2": "3000 Bern",
        "ud_pais": "CH",
        "ref_tipo": "QRR",
        "ref": REF_QRR,
        "msg": "Rechnung Nr. 42",
        "trailer": "EPD",
    }
    campos.update(trocas)
    c = campos
    return [
        c["tipo"],
        c["versao"],
        c["coding"],
        c["iban"],
        c["cr_adr"],
        c["cr_nome"],
        c["cr_rua"],
        c["cr_num"],
        c["cr_cep"],
        c["cr_cidade"],
        c["cr_pais"],
        *[""] * 7,  # ultimate creditor (12-18): reservado, vazio
        c["valor"],
        c["moeda"],
        c["ud_adr"],
        c["ud_nome"],
        c["ud_l1"],
        c["ud_l2"],
        "",
        "",
        c["ud_pais"],
        c["ref_tipo"],
        c["ref"],
        c["msg"],
        c["trailer"],
    ]


def _payload(sep: str = "\n", **trocas: str) -> str:
    return sep.join(_linhas(**trocas))


def test_fixtures_tem_iban_valido() -> None:
    assert _iban_valido(QR_IBAN)
    assert _iban_valido(IBAN)
    assert len(_linhas()) == 31


def test_parse_payload_completo() -> None:
    q = parse_swiss_qr(_payload())
    assert q == DadosQR(
        iban=QR_IBAN,
        credor_nome="Musterfirma Fiktiv AG",
        credor_pais="CH",
        valor=Decimal("1949.75"),
        moeda=Moeda.CHF,
        devedor_nome="Max Fiktiv",
        tipo_referencia="QRR",
        referencia=REF_QRR,
        mensagem="Rechnung Nr. 42",
    )
    assert isinstance(q.valor, Decimal)


def test_aceita_crlf_e_dados_opcionais_apos_trailer() -> None:
    payload = _payload("\r\n") + "\r\n//S1/10/42\r\n"
    assert parse_swiss_qr(payload) == parse_swiss_qr(_payload())


def test_iban_com_espacos_e_normalizado() -> None:
    q = parse_swiss_qr(_payload(iban="CH57 3000 0123 4567 8901 2"))
    assert q.iban == QR_IBAN


def test_valor_vazio_e_none() -> None:
    q = parse_swiss_qr(_payload(valor=""))
    assert q.valor is None


def test_eur_scor_e_sem_devedor() -> None:
    q = parse_swiss_qr(
        _payload(
            iban=IBAN,
            moeda="EUR",
            ref_tipo="SCOR",
            ref="RF18539007547034",
            ud_adr="",
            ud_nome="",
            ud_l1="",
            ud_l2="",
            ud_pais="",
            msg="",
        )
    )
    assert q.moeda is Moeda.EUR
    assert q.tipo_referencia == "SCOR"
    assert q.referencia == "RF18539007547034"
    assert q.devedor_nome is None
    assert q.mensagem is None


def test_sem_referencia() -> None:
    q = parse_swiss_qr(_payload(iban=IBAN, ref_tipo="NON", ref=""))
    assert q.tipo_referencia == "NON"
    assert q.referencia is None


def test_eh_swiss_qr() -> None:
    assert eh_swiss_qr(_payload())
    assert eh_swiss_qr(_payload("\r\n"))
    assert not eh_swiss_qr(_payload(versao="0100"))
    assert not eh_swiss_qr("https://example.com")
    assert not eh_swiss_qr("")


@pytest.mark.parametrize(
    ("trocas", "mensagem"),
    [
        ({"tipo": "XYZ"}, "SPC"),
        ({"versao": "0100"}, "0200"),
        ({"coding": "2"}, "coding"),
        ({"trailer": "END"}, "EPD"),
        ({"moeda": "USD"}, "moeda"),
        ({"moeda": "BRL"}, "moeda"),
        ({"cr_adr": "X"}, "endereço"),
        ({"ud_adr": "X"}, "endereço"),
        ({"cr_nome": ""}, "credor"),
        ({"valor": "1'949.75"}, "valor"),
        ({"valor": "abc"}, "valor"),
        ({"valor": "0.00"}, "valor"),
        ({"iban": ""}, "IBAN"),
        ({"iban": "CH5830000123456789012"}, "IBAN"),
        ({"iban": "DE89370400440532013000"}, "IBAN"),
        ({"ref_tipo": "ABC"}, "referência"),
        ({"ref_tipo": "NON"}, "referência"),
        ({"ref": ""}, "referência"),
        ({"ref": "12345"}, "referência"),
        ({"iban": IBAN}, "QR-IBAN"),
        ({"ref_tipo": "SCOR", "ref": "RF18539007547034"}, "QR-IBAN"),
        ({"ref": "210000000003139471430009018"}, "dígito verificador"),
        ({"iban": IBAN, "ref_tipo": "SCOR", "ref": "RF19539007547034"}, "ISO 11649"),
        ({"iban": IBAN, "ref_tipo": "SCOR", "ref": "RF00XYZ"}, "ISO 11649"),
    ],
)
def test_payload_invalido(trocas: dict[str, str], mensagem: str) -> None:
    with pytest.raises(QRInvalido, match=mensagem):
        parse_swiss_qr(_payload(**trocas))


def test_poucas_linhas() -> None:
    with pytest.raises(QRInvalido, match="linhas"):
        parse_swiss_qr("\n".join(_linhas()[:30]))


def test_ultimate_creditor_preenchido_e_invalido() -> None:
    linhas = _linhas()
    linhas[11] = "S"
    with pytest.raises(QRInvalido, match="ultimate creditor"):
        parse_swiss_qr("\n".join(linhas))


def test_qr_para_dados() -> None:
    d = qr_para_dados(parse_swiss_qr(_payload()))
    assert d.tipo_documento is TipoDocumento.FATURA_QR
    assert d.emissor.nome == "Musterfirma Fiktiv AG"
    assert d.destinatario is not None
    assert d.destinatario.nome == "Max Fiktiv"
    assert d.total == Decimal("1949.75")
    assert d.moeda is Moeda.CHF
    assert d.iban == QR_IBAN
    assert d.referencia == REF_QRR


def test_qr_para_dados_sem_devedor_nem_valor() -> None:
    q = parse_swiss_qr(_payload(valor="", ud_adr="", ud_nome="", ud_l1="", ud_l2="", ud_pais=""))
    d = qr_para_dados(q)
    assert d.destinatario is None
    assert d.total is None
