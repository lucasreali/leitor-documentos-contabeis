"""Parser determinístico de NF-e (layout 4.00), sem LLM.

Aceita o XML distribuído (raiz `nfeProc`) ou só a nota (raiz `NFe`).
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from lxml import etree

from leitor.domain.models import DadosDocumento, Imposto, Item, Moeda, Parte, TipoDocumento
from leitor.domain.normalizacao import normalizar_identificador, parse_data

NS = "http://www.portalfiscal.inf.br/nfe"
_N = {"n": NS}

# Valores no XML da NF-e seguem o formato fixo do schema (ponto decimal, sem milhar).
_DECIMAL_XML = re.compile(r"-?\d+(\.\d+)?")

_IMPOSTOS = (
    ("n:total/n:ICMSTot/n:vICMS", "ICMS"),
    ("n:total/n:ICMSTot/n:vIPI", "IPI"),
    ("n:total/n:ICMSTot/n:vPIS", "PIS"),
    ("n:total/n:ICMSTot/n:vCOFINS", "COFINS"),
    ("n:total/n:ISSQNtot/n:vISS", "ISS"),
)


class NFeInvalida(ValueError):  # noqa: N818 - nome definido pelo contrato do módulo
    """XML que não é uma NF-e legível ou não tem os campos obrigatórios."""


def eh_nfe(conteudo: bytes) -> bool:
    """Detecção barata: parece XML e contém `infNFe`. Não valida a estrutura."""
    inicio = conteudo.removeprefix(b"\xef\xbb\xbf").lstrip()[:1]
    return inicio == b"<" and b"infNFe" in conteudo


def _parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True)


def _texto(no: etree._Element, caminho: str) -> str | None:
    valor = no.findtext(caminho, namespaces=_N)
    if valor is None:
        return None
    valor = valor.strip()
    return valor or None


def _obrigatorio(no: etree._Element, caminho: str, nome: str) -> str:
    valor = _texto(no, caminho)
    if valor is None:
        raise NFeInvalida(f"NF-e sem o campo obrigatório {nome}")
    return valor


def _decimal(texto: str, nome: str) -> Decimal:
    if not _DECIMAL_XML.fullmatch(texto):
        raise NFeInvalida(f"NF-e com valor numérico inválido em {nome}: {texto!r}")
    try:
        return Decimal(texto)
    except InvalidOperation as e:  # pragma: no cover - a regex já garante o formato
        raise NFeInvalida(f"NF-e com valor numérico inválido em {nome}: {texto!r}") from e


def _parte(no: etree._Element | None) -> Parte | None:
    if no is None:
        return None
    ident = _texto(no, "n:CNPJ") or _texto(no, "n:CPF")
    return Parte(nome=_texto(no, "n:xNome"), identificador=normalizar_identificador(ident))


def _infnfe(conteudo: bytes) -> etree._Element:
    try:
        raiz = etree.fromstring(conteudo, parser=_parser())
    except etree.XMLSyntaxError as e:
        raise NFeInvalida(f"XML malformado: {e}") from e
    if raiz.tag not in (f"{{{NS}}}nfeProc", f"{{{NS}}}NFe"):
        raise NFeInvalida(
            f"raiz inesperada {raiz.tag!r}; esperado nfeProc ou NFe no namespace {NS}"
        )
    caminho = "n:NFe/n:infNFe" if raiz.tag == f"{{{NS}}}nfeProc" else "n:infNFe"
    inf = raiz.find(caminho, namespaces=_N)
    if inf is None:
        raise NFeInvalida("NF-e sem o elemento infNFe")
    return inf


def ler_nfe(conteudo: bytes) -> DadosDocumento:
    """Lê uma NF-e 4.00 e devolve os dados do documento. Erros viram `NFeInvalida`."""
    inf = _infnfe(conteudo)

    numero = _obrigatorio(inf, "n:ide/n:nNF", "ide/nNF")
    dh_emi = _obrigatorio(inf, "n:ide/n:dhEmi", "ide/dhEmi")
    data_emissao = parse_data(dh_emi)
    if data_emissao is None:
        raise NFeInvalida(f"NF-e com data de emissão inválida em ide/dhEmi: {dh_emi!r}")

    emissor = _parte(inf.find("n:emit", namespaces=_N))
    if emissor is None:
        raise NFeInvalida("NF-e sem o campo obrigatório emit")

    total = _decimal(_obrigatorio(inf, "n:total/n:ICMSTot/n:vNF", "vNF"), "vNF")

    itens: list[Item] = []
    for i, prod in enumerate(inf.iterfind("n:det/n:prod", namespaces=_N), start=1):
        v_prod = _obrigatorio(prod, "n:vProd", f"det[{i}]/prod/vProd")
        q_com = _texto(prod, "n:qCom")
        v_un = _texto(prod, "n:vUnCom")
        itens.append(
            Item(
                descricao=_texto(prod, "n:xProd") or "",
                quantidade=_decimal(q_com, "qCom") if q_com else Decimal("1"),
                valor_unitario=_decimal(v_un, "vUnCom") if v_un else None,
                valor_total=_decimal(v_prod, "vProd"),
            )
        )

    impostos: list[Imposto] = []
    for caminho, tipo in _IMPOSTOS:
        bruto = _texto(inf, caminho)
        if bruto is None:
            continue
        valor = _decimal(bruto, tipo)
        if valor > 0:
            impostos.append(Imposto(tipo=tipo, valor=valor))

    venc = _texto(inf, "n:cobr/n:dup/n:dVenc")

    return DadosDocumento(
        tipo_documento=TipoDocumento.NFE,
        numero=numero,
        emissor=emissor,
        destinatario=_parte(inf.find("n:dest", namespaces=_N)),
        data_emissao=data_emissao,
        data_vencimento=parse_data(venc),
        itens=itens,
        impostos=impostos,
        total=total,
        moeda=Moeda.BRL,
    )
