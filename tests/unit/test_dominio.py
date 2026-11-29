from datetime import date
from decimal import Decimal

import pytest

from leitor.domain.models import DadosDocumento, Imposto, Item, Moeda, Parte, TipoDocumento
from leitor.domain.normalizacao import (
    normalizar_identificador,
    parse_data,
    parse_moeda,
    parse_valor,
)
from leitor.domain.validacao import (
    cnpj_valido,
    cpf_valido,
    iban_valido,
    uid_suico_valido,
    validar,
)

HOJE = date(2026, 11, 29)
CNPJ_OK = "11.222.333/0001-81"
CPF_OK = "529.982.247-25"
UID_OK = "CHE-116.281.710"  # fictício, dígito verificador calculado
IBAN_CH_OK = "CH9300762011623852957"


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("R$ 1.234,56", Decimal("1234.56")),
        ("CHF 1'234.50", Decimal("1234.50")),
        ("1 234,50", Decimal("1234.50")),
        ("1234.5", Decimal("1234.5")),
        ("1,234.56", Decimal("1234.56")),
        ("1.000", Decimal("1000")),
        ("12", Decimal("12")),
        ("-15,00", Decimal("-15.00")),
        ("1.000,00-", Decimal("-1000.00")),
        ("(15,00)", Decimal("-15.00")),
        ("1,500", Decimal("1.500")),
        ("5,899", Decimal("5.899")),
        ("1.234.567", Decimal("1234567")),
        ("€ 99,90", Decimal("99.90")),
        ("abc", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_valor(texto: str | None, esperado: Decimal | None) -> None:
    assert parse_valor(texto) == esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("15/03/2026", date(2026, 3, 15)),
        ("15.03.2026", date(2026, 3, 15)),
        ("2026-03-15", date(2026, 3, 15)),
        ("2026-03-15T10:00:00-03:00", date(2026, 3, 15)),
        ("5.3.26", date(2026, 3, 5)),
        ("31/02/2026", None),
        ("março", None),
        (None, None),
    ],
)
def test_parse_data(texto: str | None, esperado: date | None) -> None:
    assert parse_data(texto) == esperado


def test_parse_moeda() -> None:
    assert parse_moeda("R$") is Moeda.BRL
    assert parse_moeda("chf") is Moeda.CHF
    assert parse_moeda("€") is Moeda.EUR
    assert parse_moeda("USD") is None


def test_normalizar_identificador() -> None:
    assert normalizar_identificador("11222333000181") == CNPJ_OK
    assert normalizar_identificador("52998224725") == CPF_OK
    assert normalizar_identificador("CHE116281710") == UID_OK
    assert normalizar_identificador("che-116.281.710 MWST") == UID_OK


def test_digitos_verificadores() -> None:
    assert cnpj_valido(CNPJ_OK)
    assert not cnpj_valido("11.222.333/0001-82")
    assert not cnpj_valido("00.000.000/0000-00")
    assert cpf_valido(CPF_OK)
    assert not cpf_valido("529.982.247-24")
    assert not cpf_valido("111.111.111-11")
    assert uid_suico_valido(UID_OK)
    assert not uid_suico_valido("CHE-116.281.711")
    assert iban_valido(IBAN_CH_OK)
    assert iban_valido("CH93 0076 2011 6238 5295 7")
    assert not iban_valido("CH9400762011623852957")


def _doc(**kw: object) -> DadosDocumento:
    base: dict[str, object] = {
        "tipo_documento": TipoDocumento.FATURA,
        "emissor": Parte(nome="Empresa Fictícia", identificador=CNPJ_OK),
        "data_emissao": date(2026, 3, 1),
        "data_vencimento": date(2026, 3, 31),
        "itens": [
            Item(
                descricao="A",
                quantidade=Decimal(2),
                valor_unitario=Decimal("10"),
                valor_total=Decimal("20"),
            ),
            Item(descricao="B", valor_unitario=Decimal("5.50"), valor_total=Decimal("5.50")),
        ],
        "total": Decimal("25.50"),
        "moeda": Moeda.BRL,
    }
    base.update(kw)
    return DadosDocumento.model_validate(base)


def test_documento_consistente_nao_tem_motivos() -> None:
    assert validar(_doc(), hoje=HOJE) == []


def test_total_com_imposto_somado_e_aceito() -> None:
    doc = _doc(total=Decimal("27.57"), impostos=[Imposto(tipo="MWST", valor=Decimal("2.07"))])
    assert validar(doc, hoje=HOJE) == []


@pytest.mark.parametrize(
    ("alteracao", "trecho"),
    [
        ({"total": Decimal("30")}, "soma dos itens"),
        ({"emissor": Parte(nome="X", identificador="11.222.333/0001-82")}, "emissor inválido"),
        ({"data_vencimento": date(2026, 2, 1)}, "vencimento anterior"),
        ({"data_emissao": date(2027, 1, 1), "data_vencimento": None}, "no futuro"),
        ({"total": None}, "total ausente"),
        ({"moeda": None}, "moeda ausente"),
        ({"iban": "CH9400762011623852957"}, "IBAN inválido"),
        ({"data_emissao": None}, "emissão ausente"),
    ],
)
def test_validacao_aponta_motivo(alteracao: dict[str, object], trecho: str) -> None:
    motivos = validar(_doc(**alteracao), hoje=HOJE)
    assert any(trecho in m for m in motivos), motivos


def test_item_com_conta_errada() -> None:
    itens = [
        Item(
            descricao="A",
            quantidade=Decimal(3),
            valor_unitario=Decimal("10"),
            valor_total=Decimal("20"),
        )
    ]
    motivos = validar(_doc(itens=itens, total=Decimal("20")), hoje=HOJE)
    assert any("quantidade x unitário" in m for m in motivos)


def test_iban_com_hifen_e_normalizado_e_lixo_nao_quebra() -> None:
    from leitor.domain.normalizacao import normalizar_iban

    assert normalizar_iban("CH93-0076-2011-6238-5295-7") == IBAN_CH_OK
    assert not iban_valido("CH93-0076-2011-6238-5295-7!")
    assert not iban_valido("CH93 0076 2011 6238 5295 é")
