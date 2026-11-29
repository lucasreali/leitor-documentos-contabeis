"""Testes do parser de NF-e (layout 4.00). Todos os dados são fictícios."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from leitor.domain.models import Imposto, Item, Moeda, TipoDocumento
from leitor.extraction.nfe import NFeInvalida, eh_nfe, ler_nfe

# CNPJ 11.222.333/0001-81 e 98.765.432/0001-98 e CPF 123.456.789-09: fictícios,
# com dígitos verificadores válidos.

_INF_NFE = """
  <infNFe versao="4.00" Id="NFe35241111222333000181550010000012341000012345">
    <ide>
      <cUF>35</cUF>
      <natOp>Venda de mercadoria</natOp>
      <mod>55</mod>
      <serie>1</serie>
      <nNF>1234</nNF>
      <dhEmi>2024-11-05T10:30:00-03:00</dhEmi>
    </ide>
    <emit>
      <CNPJ>11222333000181</CNPJ>
      <xNome>Empresa Ficticia Ltda</xNome>
    </emit>
    <dest>
      {dest_id}
      <xNome>Cliente Ficticio SA</xNome>
    </dest>
    <det nItem="1">
      <prod>
        <cProd>001</cProd>
        <xProd>Parafuso sextavado</xProd>
        <qCom>10.0000</qCom>
        <vUnCom>2.5000000000</vUnCom>
        <vProd>25.00</vProd>
      </prod>
    </det>
    <det nItem="2">
      <prod>
        <cProd>002</cProd>
        <xProd>Porca M8</xProd>
        <qCom>3.0000</qCom>
        <vUnCom>25.0000000000</vUnCom>
        <vProd>75.00</vProd>
      </prod>
    </det>
    <total>
      <ICMSTot>
        <vBC>100.00</vBC>
        <vICMS>18.00</vICMS>
        <vIPI>0.00</vIPI>
        <vPIS>1.65</vPIS>
        <vCOFINS>7.60</vCOFINS>
        <vProd>100.00</vProd>
        {vnf}
      </ICMSTot>
    </total>
    {cobr}
  </infNFe>
"""

_COBR = """
    <cobr>
      <dup><nDup>001</nDup><dVenc>2024-12-05</dVenc><vDup>50.00</vDup></dup>
      <dup><nDup>002</nDup><dVenc>2025-01-05</dVenc><vDup>50.00</vDup></dup>
    </cobr>
"""


def _nfe(
    *,
    raiz_proc: bool = True,
    dest_id: str = "<CNPJ>98765432000198</CNPJ>",
    vnf: str = "<vNF>100.00</vNF>",
    cobr: str = _COBR,
) -> bytes:
    inf = _INF_NFE.format(dest_id=dest_id, vnf=vnf, cobr=cobr)
    nfe = f'<NFe xmlns="http://www.portalfiscal.inf.br/nfe">{inf}</NFe>'
    if raiz_proc:
        xml = (
            '<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">'
            f'{nfe}<protNFe versao="4.00"/></nfeProc>'
        )
    else:
        xml = nfe
    return f'<?xml version="1.0" encoding="UTF-8"?>{xml}'.encode()


def test_le_nfe_completa_com_nfeproc() -> None:
    dados = ler_nfe(_nfe())

    assert dados.tipo_documento is TipoDocumento.NFE
    assert dados.numero == "1234"
    assert dados.data_emissao == date(2024, 11, 5)
    assert dados.data_vencimento == date(2024, 12, 5)
    assert dados.emissor.nome == "Empresa Ficticia Ltda"
    assert dados.emissor.identificador == "11.222.333/0001-81"
    assert dados.destinatario is not None
    assert dados.destinatario.nome == "Cliente Ficticio SA"
    assert dados.destinatario.identificador == "98.765.432/0001-98"
    assert dados.itens == [
        Item(
            descricao="Parafuso sextavado",
            quantidade=Decimal("10.0000"),
            valor_unitario=Decimal("2.5000000000"),
            valor_total=Decimal("25.00"),
        ),
        Item(
            descricao="Porca M8",
            quantidade=Decimal("3.0000"),
            valor_unitario=Decimal("25.0000000000"),
            valor_total=Decimal("75.00"),
        ),
    ]
    assert dados.impostos == [
        Imposto(tipo="ICMS", valor=Decimal("18.00")),
        Imposto(tipo="PIS", valor=Decimal("1.65")),
        Imposto(tipo="COFINS", valor=Decimal("7.60")),
    ]
    assert dados.total == Decimal("100.00")
    assert isinstance(dados.total, Decimal)
    assert dados.moeda is Moeda.BRL


def test_aceita_raiz_nfe_sem_protocolo() -> None:
    dados = ler_nfe(_nfe(raiz_proc=False))
    assert dados.numero == "1234"
    assert dados.total == Decimal("100.00")


def test_destinatario_pessoa_fisica_com_cpf() -> None:
    dados = ler_nfe(_nfe(dest_id="<CPF>12345678909</CPF>"))
    assert dados.destinatario is not None
    assert dados.destinatario.identificador == "123.456.789-09"


def test_sem_cobranca_nao_tem_vencimento() -> None:
    assert ler_nfe(_nfe(cobr="")).data_vencimento is None


def test_iss_entra_quando_positivo() -> None:
    xml = _nfe().replace(
        b"</ICMSTot>",
        b"</ICMSTot><ISSQNtot><vServ>10.00</vServ><vISS>0.50</vISS></ISSQNtot>",
    )
    assert Imposto(tipo="ISS", valor=Decimal("0.50")) in ler_nfe(xml).impostos


def test_eh_nfe() -> None:
    assert eh_nfe(_nfe())
    assert eh_nfe(_nfe(raiz_proc=False))
    assert not eh_nfe(b"%PDF-1.7 qualquer coisa")
    assert not eh_nfe(b"<?xml version='1.0'?><outro/>")


def test_xml_malformado() -> None:
    with pytest.raises(NFeInvalida, match="malformado"):
        ler_nfe(b"<nfeProc><NFe><infNFe>")


def test_sem_vnf() -> None:
    with pytest.raises(NFeInvalida, match="vNF"):
        ler_nfe(_nfe(vnf=""))


def test_sem_infnfe() -> None:
    xml = b'<NFe xmlns="http://www.portalfiscal.inf.br/nfe"><outro/></NFe>'
    with pytest.raises(NFeInvalida, match="infNFe"):
        ler_nfe(xml)


def test_sem_namespace_nao_e_nfe_valida() -> None:
    xml = _nfe().replace(b' xmlns="http://www.portalfiscal.inf.br/nfe"', b"")
    with pytest.raises(NFeInvalida):
        ler_nfe(xml)


def test_valor_nao_numerico() -> None:
    with pytest.raises(NFeInvalida, match="vNF"):
        ler_nfe(_nfe(vnf="<vNF>cem reais</vNF>"))


def test_nao_resolve_entidades_externas() -> None:
    corpo = _nfe(raiz_proc=False).split(b"?>", 1)[1]
    corpo = corpo.replace(b"<xNome>Empresa Ficticia Ltda</xNome>", b"<xNome>&xxe;</xNome>")
    doctype = b'<!DOCTYPE NFe [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
    dados = ler_nfe(b'<?xml version="1.0"?>' + doctype + corpo)
    assert not dados.emissor.nome
