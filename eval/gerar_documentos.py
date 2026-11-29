"""Gera o conjunto de avaliação: 20 documentos contábeis FICTÍCIOS e o gabarito de cada um.

Tudo é inventado (empresas, pessoas, endereços). CNPJ, CPF, UID suíço e IBAN são gerados ao acaso
com dígito verificador válido, exceto o erro intencional do recibo. A saída é determinística
(seed fixa): rodar de novo produz os mesmos arquivos.

Uso: ``uv run python -m eval.gerar_documentos``
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import cv2
import numpy as np
import pypdfium2 as pdfium  # type: ignore[import-untyped]
import qrcode
from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from leitor.domain.models import DadosDocumento, Imposto, Item, Moeda, Parte, TipoDocumento
from leitor.domain.normalizacao import normalizar_identificador, so_digitos
from leitor.domain.validacao import cnpj_valido, cpf_valido, iban_valido, uid_suico_valido, validar

SEED = 20261129
HOJE = date(2026, 11, 29)
DPI = 200
RAIZ = Path(__file__).resolve().parent
DIR_DOCS = RAIZ / "documentos"
DIR_GABARITO = RAIZ / "gabarito"
NS_NFE = "http://www.portalfiscal.inf.br/nfe"
CENTAVO = Decimal("0.01")

rng = random.Random(SEED)
np_rng = np.random.default_rng(SEED)


# --------------------------------------------------------------------------------------------
# Identificadores fictícios com dígito verificador válido
# --------------------------------------------------------------------------------------------


def gerar_cnpj() -> str:
    base = [rng.randint(0, 9) for _ in range(8)] + [0, 0, 0, 1]
    for tamanho in (12, 13):
        pesos = list(range(tamanho - 7, 1, -1)) + list(range(9, 1, -1))
        resto = sum(n * p for n, p in zip(base, pesos, strict=True)) % 11
        base.append(0 if resto < 2 else 11 - resto)
    cnpj = "".join(map(str, base))
    assert cnpj_valido(cnpj)
    return cnpj


def gerar_cpf() -> str:
    base = [rng.randint(0, 9) for _ in range(9)]
    for tamanho in (9, 10):
        soma = sum(n * p for n, p in zip(base, range(tamanho + 1, 1, -1), strict=True))
        base.append((soma * 10) % 11 % 10)
    cpf = "".join(map(str, base))
    assert cpf_valido(cpf)
    return cpf


def gerar_uid() -> str:
    pesos = [5, 4, 3, 2, 7, 6, 5, 4]
    while True:
        base = [rng.randint(0, 9) for _ in range(8)]
        dv = 11 - sum(n * p for n, p in zip(base, pesos, strict=True)) % 11
        if dv == 10:
            continue
        uid = normalizar_identificador("CHE" + "".join(map(str, base)) + str(0 if dv == 11 else dv))
        assert uid is not None and uid_suico_valido(uid)
        return uid


def _mod97(texto: str) -> int:
    return int("".join(str(int(c, 36)) for c in texto)) % 97


def gerar_iban_ch() -> str:
    """IBAN suíço: CH + 2 dígitos de controle + 5 do banco + 12 da conta (ISO 13616, mod 97).

    O código do banco fica fora de 30000-31999 (faixa de QR-IBAN), porque as faturas usam
    referência SCOR ou NON, que exigem IBAN comum.
    """
    banco = f"{rng.choice([rng.randint(1000, 9999), rng.randint(80000, 89999)]):05d}"
    conta = "".join(str(rng.randint(0, 9)) for _ in range(12))
    bban = banco + conta
    controle = 98 - _mod97(bban + "CH00")
    iban = f"CH{controle:02d}{bban}"
    assert iban_valido(iban)
    return iban


def gerar_referencia_rf() -> str:
    """Referência ISO 11649 (RF + 2 dígitos de controle + até 21 caracteres)."""
    corpo = "".join(rng.choice("0123456789") for _ in range(12))
    controle = 98 - _mod97(corpo + "RF00")
    ref = f"RF{controle:02d}{corpo}"
    assert _mod97(ref[4:] + ref[:4]) == 1
    return ref


def agrupar4(texto: str) -> str:
    return " ".join(texto[i : i + 4] for i in range(0, len(texto), 4))


def cnpj_fmt(cnpj: str) -> str:
    resultado = normalizar_identificador(cnpj)
    assert resultado is not None
    return resultado


# --------------------------------------------------------------------------------------------
# Formatação local
# --------------------------------------------------------------------------------------------


def fmt_num(valor: Decimal, milhar: str, decimal: str) -> str:
    q = valor.quantize(CENTAVO, rounding=ROUND_HALF_UP)
    sinal = "-" if q < 0 else ""
    inteiro, frac = f"{abs(q):.2f}".split(".")
    grupos: list[str] = []
    while inteiro:
        grupos.insert(0, inteiro[-3:])
        inteiro = inteiro[:-3]
    return f"{sinal}{milhar.join(grupos)}{decimal}{frac}"


def fmt_br(valor: Decimal) -> str:
    return fmt_num(valor, ".", ",")


def fmt_ch(valor: Decimal) -> str:
    return fmt_num(valor, "'", ".")


def fmt_en(valor: Decimal) -> str:
    return fmt_num(valor, ",", ".")


def fmt_qr_valor(valor: Decimal) -> str:
    """Valor na seção de pagamento do QR-bill: espaço como separador de milhar."""
    return fmt_num(valor, " ", ".")


def fmt_qtd(qtd: Decimal, decimal: str) -> str:
    if qtd == qtd.to_integral_value():
        return str(int(qtd))
    return format(qtd.normalize(), "f").replace(".", decimal)


def data_br(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def data_ch(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def data_aleatoria(inicio: date, fim: date) -> date:
    return inicio + timedelta(days=rng.randint(0, (fim - inicio).days))


def dinheiro(minimo: int, maximo: int, passo: int = 1) -> Decimal:
    """Valor aleatório em centavos, múltiplo de `passo` centavos."""
    return (Decimal(rng.randrange(minimo * 100, maximo * 100, passo)) / 100).quantize(CENTAVO)


def gerar_itens(catalogo: list[tuple[str, int, int, bool]], n: int) -> list[Item]:
    """`catalogo`: (descrição, preço mín., preço máx., quantidade fracionada em meias horas)."""
    itens = []
    for descricao, minimo, maximo, fracionado in rng.sample(catalogo, n):
        if fracionado:
            qtd = Decimal(rng.randint(2, 16)) / 2
            unit = dinheiro(minimo, maximo, 100)
        else:
            qtd = Decimal(rng.randint(1, 12))
            unit = dinheiro(minimo, maximo)
        total = qtd * unit
        assert total == total.quantize(CENTAVO)
        itens.append(
            Item(descricao=descricao, quantidade=qtd, valor_unitario=unit, valor_total=total)
        )
    return itens


def soma(itens: list[Item]) -> Decimal:
    return sum((i.valor_total for i in itens), Decimal("0"))


def imposto(base: Decimal, aliquota: str) -> Decimal:
    return (base * Decimal(aliquota) / 100).quantize(CENTAVO, rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------------------------
# Gabarito
# --------------------------------------------------------------------------------------------


@dataclass
class Gabarito:
    arquivo: str
    categoria: str
    dados: DadosDocumento
    espera_revisao: bool = False
    motivo_revisao: str | None = None
    payload_qr: str | None = None

    def gravar(self) -> None:
        conteudo = {
            "arquivo": self.arquivo,
            "categoria": self.categoria,
            "espera_revisao": self.espera_revisao,
            "motivo_revisao": self.motivo_revisao,
            "dados": self.dados.model_dump(mode="json"),
        }
        id_doc = self.arquivo.split("_", 1)[0]
        destino = DIR_GABARITO / f"{id_doc}.json"
        destino.write_text(json.dumps(conteudo, indent=2, ensure_ascii=False) + "\n", "utf-8")


# --------------------------------------------------------------------------------------------
# NF-e XML (layout 4.00)
# --------------------------------------------------------------------------------------------


def _sub(pai: ET.Element, tag: str, texto: str | None = None, **attrs: str) -> ET.Element:
    el = ET.SubElement(pai, f"{{{NS_NFE}}}{tag}", attrs)
    if texto is not None:
        el.text = texto
    return el


def _dv_chave(chave43: str) -> int:
    pesos = [2, 3, 4, 5, 6, 7, 8, 9]
    total = sum(int(c) * pesos[i % 8] for i, c in enumerate(reversed(chave43)))
    resto = total % 11
    return 0 if resto < 2 else 11 - resto


@dataclass
class PessoaBR:
    nome: str
    identificador: str  # só dígitos (CNPJ ou CPF)
    logradouro: str
    numero: str
    bairro: str
    municipio: str
    uf: str
    cep: str

    @property
    def fmt_id(self) -> str:
        return cnpj_fmt(self.identificador)

    @property
    def rotulo_id(self) -> str:
        return "CNPJ:" if len(self.identificador) == 14 else "CPF:"

    def linhas_endereco(self) -> list[str]:
        cep = f"{self.cep[:5]}-{self.cep[5:]}"
        return [
            f"{self.logradouro}, {self.numero} - {self.bairro}",
            f"{self.municipio} - {self.uf} - CEP {cep}",
        ]


def _endereco_xml(pai: ET.Element, tag: str, p: PessoaBR, cmun: str) -> None:
    end = _sub(pai, tag)
    _sub(end, "xLgr", p.logradouro)
    _sub(end, "nro", p.numero)
    _sub(end, "xBairro", p.bairro)
    _sub(end, "cMun", cmun)
    _sub(end, "xMun", p.municipio)
    _sub(end, "UF", p.uf)
    _sub(end, "CEP", p.cep)
    _sub(end, "cPais", "1058")
    _sub(end, "xPais", "BRASIL")


def gerar_nfe(
    arquivo: str,
    emit: PessoaBR,
    dest: PessoaBR,
    n_nf: int,
    emissao: date,
    catalogo: list[tuple[str, int, int, bool]],
    n_itens: int,
    vencimento: date | None,
) -> Gabarito:
    itens = gerar_itens(catalogo, n_itens)
    dh = datetime.combine(
        emissao, time(rng.randint(8, 17), rng.randint(0, 59)), timezone(timedelta(hours=-3))
    )
    c_nf = f"{rng.randint(0, 99999999):08d}"
    chave43 = f"35{emissao:%y%m}{emit.identificador}55001{n_nf:09d}1{c_nf}"
    chave = chave43 + str(_dv_chave(chave43))

    ET.register_namespace("", NS_NFE)
    proc = ET.Element(f"{{{NS_NFE}}}nfeProc", {"versao": "4.00"})
    nfe = _sub(proc, "NFe")
    inf = _sub(nfe, "infNFe", Id=f"NFe{chave}", versao="4.00")

    ide = _sub(inf, "ide")
    pf = len(dest.identificador) == 11
    for tag, valor in [
        ("cUF", "35"),
        ("cNF", c_nf),
        ("natOp", "Venda de mercadoria"),
        ("mod", "55"),
        ("serie", "1"),
        ("nNF", str(n_nf)),
        ("dhEmi", dh.isoformat()),
        ("tpNF", "1"),
        ("idDest", "1"),
        ("cMunFG", "3550308"),
        ("tpImp", "1"),
        ("tpEmis", "1"),
        ("cDV", chave[-1]),
        ("tpAmb", "2"),
        ("finNFe", "1"),
        ("indFinal", "1" if pf else "0"),
        ("indPres", "1"),
        ("procEmi", "0"),
        ("verProc", "GeradorFicticio 1.0"),
    ]:
        _sub(ide, tag, valor)

    emit_el = _sub(inf, "emit")
    _sub(emit_el, "CNPJ", emit.identificador)
    _sub(emit_el, "xNome", emit.nome)
    _endereco_xml(emit_el, "enderEmit", emit, "3550308")
    _sub(emit_el, "IE", "".join(str(rng.randint(0, 9)) for _ in range(12)))
    _sub(emit_el, "CRT", "3")

    dest_el = _sub(inf, "dest")
    _sub(dest_el, "CPF" if pf else "CNPJ", dest.identificador)
    _sub(dest_el, "xNome", dest.nome)
    _endereco_xml(dest_el, "enderDest", dest, "3550308")
    _sub(dest_el, "indIEDest", "9")

    v_icms_total = Decimal("0")
    for n, item in enumerate(itens, start=1):
        det = _sub(inf, "det", nItem=str(n))
        prod = _sub(det, "prod")
        assert item.valor_unitario is not None
        for tag, valor in [
            ("cProd", f"{rng.randint(1000, 99999)}"),
            ("cEAN", "SEM GTIN"),
            ("xProd", item.descricao),
            ("NCM", f"{rng.randint(10000000, 99999999)}"),
            ("CFOP", "5102"),
            ("uCom", "UN"),
            ("qCom", f"{item.quantidade:.4f}"),
            ("vUnCom", f"{item.valor_unitario:.10f}"),
            ("vProd", f"{item.valor_total:.2f}"),
            ("cEANTrib", "SEM GTIN"),
            ("uTrib", "UN"),
            ("qTrib", f"{item.quantidade:.4f}"),
            ("vUnTrib", f"{item.valor_unitario:.10f}"),
            ("indTot", "1"),
        ]:
            _sub(prod, tag, valor)
        v_icms = imposto(item.valor_total, "18")
        v_icms_total += v_icms
        imp = _sub(det, "imposto")
        icms00 = _sub(_sub(imp, "ICMS"), "ICMS00")
        for tag, valor in [
            ("orig", "0"),
            ("CST", "00"),
            ("modBC", "3"),
            ("vBC", f"{item.valor_total:.2f}"),
            ("pICMS", "18.00"),
            ("vICMS", f"{v_icms:.2f}"),
        ]:
            _sub(icms00, tag, valor)

    v_prod = soma(itens)
    tot = _sub(_sub(inf, "total"), "ICMSTot")
    zero = "0.00"
    for tag, valor in [
        ("vBC", f"{v_prod:.2f}"),
        ("vICMS", f"{v_icms_total:.2f}"),
        ("vICMSDeson", zero),
        ("vFCP", zero),
        ("vBCST", zero),
        ("vST", zero),
        ("vFCPST", zero),
        ("vFCPSTRet", zero),
        ("vProd", f"{v_prod:.2f}"),
        ("vFrete", zero),
        ("vSeg", zero),
        ("vDesc", zero),
        ("vII", zero),
        ("vIPI", zero),
        ("vIPIDevol", zero),
        ("vPIS", zero),
        ("vCOFINS", zero),
        ("vOutro", zero),
        ("vNF", f"{v_prod:.2f}"),
    ]:
        _sub(tot, tag, valor)

    _sub(_sub(inf, "transp"), "modFrete", "9")
    if vencimento is not None:
        cobr = _sub(inf, "cobr")
        fat = _sub(cobr, "fat")
        _sub(fat, "nFat", str(n_nf))
        _sub(fat, "vOrig", f"{v_prod:.2f}")
        _sub(fat, "vDesc", zero)
        _sub(fat, "vLiq", f"{v_prod:.2f}")
        dup = _sub(cobr, "dup")
        _sub(dup, "nDup", "001")
        _sub(dup, "dVenc", vencimento.isoformat())
        _sub(dup, "vDup", f"{v_prod:.2f}")
    det_pag = _sub(_sub(inf, "pag"), "detPag")
    _sub(det_pag, "tPag", "15" if vencimento else "17")
    _sub(det_pag, "vPag", f"{v_prod:.2f}")

    prot = _sub(proc, "protNFe", versao="4.00")
    inf_prot = _sub(prot, "infProt")
    for tag, valor in [
        ("tpAmb", "2"),
        ("verAplic", "SP_NFE_FICTICIO"),
        ("chNFe", chave),
        ("dhRecbto", (dh + timedelta(seconds=7)).isoformat()),
        ("nProt", f"135{rng.randint(10**11, 10**12 - 1)}"),
        ("digVal", "RklDVElDSU8gLSBTRU0gQVNTSU5BVFVSQQ=="),
        ("cStat", "100"),
        ("xMotivo", "Autorizado o uso da NF-e"),
    ]:
        _sub(inf_prot, tag, valor)

    ET.indent(proc)
    ET.ElementTree(proc).write(DIR_DOCS / arquivo, encoding="UTF-8", xml_declaration=True)

    dados = DadosDocumento(
        tipo_documento=TipoDocumento.NFE,
        numero=str(n_nf),
        emissor=Parte(nome=emit.nome, identificador=emit.fmt_id),
        destinatario=Parte(nome=dest.nome, identificador=dest.fmt_id),
        data_emissao=emissao,
        data_vencimento=vencimento,
        itens=itens,
        impostos=[Imposto(tipo="ICMS", valor=v_icms_total)],
        total=v_prod,
        moeda=Moeda.BRL,
    )
    return Gabarito(arquivo, "nfe_xml", dados)


# --------------------------------------------------------------------------------------------
# PDFs com texto (reportlab)
# --------------------------------------------------------------------------------------------

MARGEM_E = 20 * mm
MARGEM_D = A4[0] - 20 * mm


@dataclass
class Layout:
    emissor_linhas: list[str]
    titulo: str
    meta: list[tuple[str, str]]
    dest_titulo: str
    dest_linhas: list[str]
    cabecalho: tuple[str, str, str, str]
    linhas: list[tuple[str, str, str, str]]
    totais: list[tuple[str, str]]
    observacoes: list[str] = field(default_factory=list)
    rodape: list[str] = field(default_factory=list)


def novo_canvas(caminho: Path, titulo: str) -> Any:
    c = canvas.Canvas(str(caminho), pagesize=A4, invariant=1)
    c.setTitle(titulo)
    c.setAuthor("Gerador de documentos fictícios")
    return c


def desenhar_documento(c: Any, lay: Layout, base_rodape: float) -> None:
    topo = A4[1] - 20 * mm
    c.setFont("Helvetica-Bold", 12)
    c.drawString(MARGEM_E, topo, lay.emissor_linhas[0])
    c.setFont("Helvetica", 9)
    y = topo - 5 * mm
    for linha in lay.emissor_linhas[1:]:
        c.drawString(MARGEM_E, y, linha)
        y -= 4.2 * mm

    c.setFont("Helvetica-Bold", 16)
    c.drawRightString(MARGEM_D, topo, lay.titulo)
    c.setFont("Helvetica", 9)
    ym = topo - 7 * mm
    for rotulo, valor in lay.meta:
        c.drawRightString(MARGEM_D - 36 * mm, ym, rotulo)
        c.drawRightString(MARGEM_D, ym, valor)
        ym -= 4.5 * mm

    y = min(y, ym) - 8 * mm
    c.setFont("Helvetica-Bold", 9)
    c.drawString(MARGEM_E, y, lay.dest_titulo)
    c.setFont("Helvetica", 9)
    y -= 4.5 * mm
    for linha in lay.dest_linhas:
        c.drawString(MARGEM_E, y, linha)
        y -= 4.2 * mm

    y -= 7 * mm
    col_qtd, col_unit, col_total = MARGEM_D - 70 * mm, MARGEM_D - 32 * mm, MARGEM_D
    c.setFont("Helvetica-Bold", 9)
    c.drawString(MARGEM_E, y, lay.cabecalho[0])
    c.drawRightString(col_qtd, y, lay.cabecalho[1])
    c.drawRightString(col_unit, y, lay.cabecalho[2])
    c.drawRightString(col_total, y, lay.cabecalho[3])
    c.setLineWidth(0.6)
    c.line(MARGEM_E, y - 1.8 * mm, MARGEM_D, y - 1.8 * mm)
    c.setFont("Helvetica", 9)
    y -= 6.5 * mm
    for descricao, qtd, unit, total in lay.linhas:
        c.drawString(MARGEM_E, y, descricao)
        c.drawRightString(col_qtd, y, qtd)
        c.drawRightString(col_unit, y, unit)
        c.drawRightString(col_total, y, total)
        y -= 5.5 * mm
    c.line(MARGEM_E, y + 2.5 * mm, MARGEM_D, y + 2.5 * mm)

    y -= 3 * mm
    for i, (rotulo, valor) in enumerate(lay.totais):
        ultimo = i == len(lay.totais) - 1
        c.setFont("Helvetica-Bold" if ultimo else "Helvetica", 11 if ultimo else 9)
        c.drawRightString(col_unit, y, rotulo)
        c.drawRightString(col_total, y, valor)
        y -= 6 * mm if ultimo else 5 * mm

    c.setFont("Helvetica", 9)
    y -= 5 * mm
    for linha in lay.observacoes:
        c.drawString(MARGEM_E, y, linha)
        y -= 4.5 * mm

    c.setFont("Helvetica", 8)
    yr = base_rodape + 4 * mm * (len(lay.rodape) - 1)
    for linha in lay.rodape:
        c.drawString(MARGEM_E, yr, linha)
        yr -= 4 * mm


def gravar_pdf(caminho: Path, lay: Layout) -> None:
    c = novo_canvas(caminho, lay.titulo)
    desenhar_documento(c, lay, 18 * mm)
    c.showPage()
    c.save()


def linhas_tabela(
    itens: list[Item], fmt: Callable[[Decimal], str], decimal: str
) -> list[tuple[str, str, str, str]]:
    linhas = []
    for i in itens:
        assert i.valor_unitario is not None
        linhas.append(
            (i.descricao, fmt_qtd(i.quantidade, decimal), fmt(i.valor_unitario), fmt(i.valor_total))
        )
    return linhas


@dataclass
class EmpresaCH:
    nome: str
    rua: str
    numero: str
    cep: str
    cidade: str
    uid: str | None
    pais: str = "CH"

    def linhas(self) -> list[str]:
        prefixo = "" if self.pais == "CH" else f"{self.pais}-"
        return [f"{self.rua} {self.numero}", f"{prefixo}{self.cep} {self.cidade}"]


# --------------------------------------------------------------------------------------------
# Seção de pagamento do QR-bill
# --------------------------------------------------------------------------------------------


def payload_qr(
    iban: str,
    credor: EmpresaCH,
    valor: Decimal,
    moeda: Moeda,
    devedor: EmpresaCH,
    tipo_ref: str,
    referencia: str,
    mensagem: str,
) -> str:
    linhas = [
        "SPC",
        "0200",
        "1",
        iban,
        "S",
        credor.nome,
        credor.rua,
        credor.numero,
        credor.cep,
        credor.cidade,
        credor.pais,
        *[""] * 7,
        f"{valor:.2f}",
        moeda.value,
        "S",
        devedor.nome,
        devedor.rua,
        devedor.numero,
        devedor.cep,
        devedor.cidade,
        devedor.pais,
        tipo_ref,
        referencia,
        mensagem,
        "EPD",
    ]
    assert len(linhas) == 31
    return "\n".join(linhas)


def desenhar_qr(c: Any, payload: str, x: float, y: float, lado: float) -> None:
    """Desenha o QR como vetor (um retângulo por módulo): fica nítido em qualquer dpi."""
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=0)
    qr.add_data(payload.encode("utf-8"))
    qr.make(fit=True)
    matriz: list[list[bool]] = qr.get_matrix()
    n = len(matriz)
    modulo = lado / n
    c.setFillColorRGB(0, 0, 0)
    for lin, linha in enumerate(matriz):
        col = 0
        while col < n:
            if linha[col]:
                inicio = col
                while col < n and linha[col]:
                    col += 1
                c.rect(
                    x + inicio * modulo,
                    y + lado - (lin + 1) * modulo,
                    (col - inicio) * modulo,
                    modulo,
                    stroke=0,
                    fill=1,
                )
            else:
                col += 1


ROTULOS_QR = {
    "de": {
        "recibo": "Empfangsschein",
        "pagamento": "Zahlteil",
        "conta": "Konto / Zahlbar an",
        "ref": "Referenz",
        "info": "Zusätzliche Informationen",
        "devedor": "Zahlbar durch",
        "moeda": "Währung",
        "valor": "Betrag",
        "deposito": "Annahmestelle",
    },
    "fr": {
        "recibo": "Récépissé",
        "pagamento": "Section paiement",
        "conta": "Compte / Payable à",
        "ref": "Référence",
        "info": "Informations supplémentaires",
        "devedor": "Payable par",
        "moeda": "Monnaie",
        "valor": "Montant",
        "deposito": "Point de dépôt",
    },
}


def desenhar_secao_pagamento(
    c: Any,
    idioma: str,
    payload: str,
    iban: str,
    credor: EmpresaCH,
    devedor: EmpresaCH,
    valor: Decimal,
    moeda: Moeda,
    referencia: str | None,
    mensagem: str,
) -> None:
    r = ROTULOS_QR[idioma]
    altura = 105 * mm
    c.setLineWidth(0.5)
    c.setDash(3, 2)
    c.line(0, altura, A4[0], altura)
    c.line(62 * mm, 0, 62 * mm, altura)
    c.setDash()

    def bloco(x: float, y: float, titulo: str, linhas: list[str], t: float, v: float) -> float:
        c.setFont("Helvetica-Bold", t)
        c.drawString(x, y, titulo)
        y -= v
        c.setFont("Helvetica", t + 2)
        for linha in linhas:
            c.drawString(x, y, linha)
            y -= v
        return y - v * 0.6

    conta = [agrupar4(iban), credor.nome, *credor.linhas()]
    deve = [devedor.nome, *devedor.linhas()]
    ref = [agrupar4(referencia)] if referencia else []

    # Recibo (esquerda)
    x = 5 * mm
    c.setFont("Helvetica-Bold", 11)
    c.drawString(x, altura - 10 * mm, r["recibo"])
    y = altura - 17 * mm
    y = bloco(x, y, r["conta"], conta, 6, 3.4 * mm)
    if ref:
        y = bloco(x, y, r["ref"], ref, 6, 3.4 * mm)
    bloco(x, y, r["devedor"], deve, 6, 3.4 * mm)
    c.setFont("Helvetica-Bold", 6)
    c.drawString(x, 35 * mm, r["moeda"])
    c.drawString(x + 14 * mm, 35 * mm, r["valor"])
    c.setFont("Helvetica", 8)
    c.drawString(x, 31 * mm, moeda.value)
    c.drawString(x + 14 * mm, 31 * mm, fmt_qr_valor(valor))
    c.setFont("Helvetica-Bold", 6)
    c.drawRightString(57 * mm, 18 * mm, r["deposito"])

    # Seção de pagamento (direita)
    x = 67 * mm
    c.setFont("Helvetica-Bold", 11)
    c.drawString(x, altura - 10 * mm, r["pagamento"])
    desenhar_qr(c, payload, x, altura - 17 * mm - 46 * mm, 46 * mm)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(x, 35 * mm, r["moeda"])
    c.drawString(x + 15 * mm, 35 * mm, r["valor"])
    c.setFont("Helvetica", 10)
    c.drawString(x, 30.5 * mm, moeda.value)
    c.drawString(x + 15 * mm, 30.5 * mm, fmt_qr_valor(valor))

    x = 118 * mm
    y = altura - 10 * mm
    y = bloco(x, y, r["conta"], conta, 8, 4.2 * mm)
    if ref:
        y = bloco(x, y, r["ref"], ref, 8, 4.2 * mm)
    y = bloco(x, y, r["info"], [mensagem], 8, 4.2 * mm)
    bloco(x, y, r["devedor"], deve, 8, 4.2 * mm)


# --------------------------------------------------------------------------------------------
# "Escaneamento": renderiza o PDF e degrada a imagem
# --------------------------------------------------------------------------------------------


def renderizar(caminho: Path, dpi: int = DPI) -> Image.Image:
    pdf = pdfium.PdfDocument(str(caminho))
    try:
        imagem: Image.Image = pdf[0].render(scale=dpi / 72).to_pil()
    finally:
        pdf.close()
    return imagem


def escanear(origem: Path, angulo: float, foto: bool = False) -> Image.Image:
    img = renderizar(origem).convert("L")
    img = img.rotate(angulo, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    img = img.filter(ImageFilter.GaussianBlur(0.8 if foto else 0.6))
    arr = np.asarray(img, dtype=np.float64)
    if foto:
        # iluminação irregular, como numa foto de celular
        alt, larg = arr.shape
        gy, gx = np.mgrid[0:alt, 0:larg]
        arr = arr * (0.86 + 0.10 * (gx / larg) + 0.04 * (gy / alt))
    arr = arr + np_rng.normal(0.0, 7.0, arr.shape)
    sorteio = np_rng.random(arr.shape)
    arr[sorteio < 0.0006] = 0
    arr[sorteio > 0.9994] = 255
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="L")


def gerar_scan(
    origem: Gabarito, arquivo: str, categoria: str, angulo: float, formato: str
) -> Gabarito:
    img = escanear(DIR_DOCS / origem.arquivo, angulo, foto=formato == "JPEG")
    destino = DIR_DOCS / arquivo
    if formato == "PDF":
        momento = datetime(2026, 11, 29, tzinfo=UTC).timetuple()  # fixo: PDF sai idêntico
        img.save(destino, "PDF", resolution=float(DPI), creationDate=momento, modDate=momento)
    elif formato == "JPEG":
        img.save(destino, "JPEG", quality=82, dpi=(DPI, DPI))
    else:
        img.save(destino, "PNG", dpi=(DPI, DPI))
    return Gabarito(
        arquivo,
        categoria,
        origem.dados,
        origem.espera_revisao,
        origem.motivo_revisao,
        origem.payload_qr,
    )


# --------------------------------------------------------------------------------------------
# Documentos
# --------------------------------------------------------------------------------------------

PRODUTOS_BR = [
    ("Parafuso sextavado M8 x 40 (cx 100)", 18, 65, False),
    ("Chave de fenda isolada 1/4", 12, 40, False),
    ("Fita isolante 19 mm x 20 m", 4, 12, False),
    ("Luva de proteção nitrílica (par)", 6, 22, False),
    ("Cabo flexível 2,5 mm² (rolo 100 m)", 180, 420, False),
    ("Disjuntor bipolar 32 A", 35, 90, False),
    ("Tinta acrílica branca 18 L", 190, 460, False),
    ("Rolo de lã 23 cm", 15, 45, False),
    ("Furadeira de impacto 650 W", 210, 520, False),
    ("Caixa organizadora plástica 40 L", 28, 75, False),
]

SERVICOS_BR = [
    ("Desenvolvimento de sistema web (horas)", 90, 180, True),
    ("Consultoria em processos contábeis (horas)", 120, 260, True),
    ("Suporte técnico mensal", 450, 1500, False),
    ("Treinamento de equipe (horas)", 80, 150, True),
    ("Hospedagem de aplicação (mês)", 120, 380, False),
]

SERVICOS_CH = [
    ("Wartung Server (Std.)", 120, 190, True),
    ("Softwarelizenz Jahresabo", 290, 900, False),
    ("Beratung Buchhaltung (Std.)", 140, 220, True),
    ("Druckerpatrone schwarz", 30, 85, False),
    ("Schulung Mitarbeitende (Std.)", 110, 170, True),
]

SERVICOS_FR = [
    ("Maintenance informatique (h)", 120, 180, True),
    ("Abonnement logiciel comptable", 250, 700, False),
    ("Conseil fiscal (h)", 150, 240, True),
    ("Papier A4 80 g (carton)", 35, 60, False),
    ("Installation réseau (forfait)", 400, 1200, False),
]

SERVICOS_EN = [
    ("Cloud hosting (monthly)", 150, 600, False),
    ("Software development (hours)", 110, 190, True),
    ("Technical documentation (hours)", 90, 140, True),
    ("Support plan - premium", 400, 1100, False),
]


def pessoas_br() -> dict[str, PessoaBR]:
    return {
        "ferragens": PessoaBR(
            "Ferragens Horizonte Azul Ltda",
            gerar_cnpj(),
            "Rua das Acácias Imaginárias",
            "482",
            "Jardim Fictício",
            "São Paulo",
            "SP",
            "04512090",
        ),
        "distribuidora": PessoaBR(
            "Distribuidora Vale do Ipê Comércio Ltda",
            gerar_cnpj(),
            "Avenida Exemplo Norte",
            "1350",
            "Vila Inventada",
            "São Paulo",
            "SP",
            "02145010",
        ),
        "construtora": PessoaBR(
            "Construtora Pedra Lisa S.A.",
            gerar_cnpj(),
            "Rua Projetada Doze",
            "77",
            "Parque Modelo",
            "Campinas",
            "SP",
            "13087150",
        ),
        "padaria": PessoaBR(
            "Panificadora Trigo de Ouro ME",
            gerar_cnpj(),
            "Travessa Sem Saída",
            "15",
            "Centro",
            "Santos",
            "SP",
            "11010020",
        ),
        "maria": PessoaBR(
            "Maria Fictícia dos Santos",
            gerar_cpf(),
            "Rua Hipotética",
            "230",
            "Bela Vista",
            "São Paulo",
            "SP",
            "01310000",
        ),
        "joao": PessoaBR(
            "João Inventado Pereira",
            gerar_cpf(),
            "Alameda dos Testes",
            "9",
            "Moema",
            "São Paulo",
            "SP",
            "04077000",
        ),
        "software": PessoaBR(
            "Codex Imaginário Tecnologia Ltda",
            gerar_cnpj(),
            "Rua dos Programadores",
            "1024",
            "Vila Digital",
            "São Paulo",
            "SP",
            "05425070",
        ),
        "contabil": PessoaBR(
            "Escritório Contábil Balanço Certo Ltda",
            gerar_cnpj(),
            "Avenida Ficção",
            "500",
            "Centro",
            "Curitiba",
            "PR",
            "80010000",
        ),
        "marcos": PessoaBR(
            "Marcos Exemplo Ribeiro",
            gerar_cpf(),
            "Rua Ilustrativa",
            "61",
            "Batel",
            "Curitiba",
            "PR",
            "80420090",
        ),
    }


def doc_nfse(arquivo: str, prest: PessoaBR, tom: PessoaBR) -> Gabarito:
    emissao = data_aleatoria(date(2026, 2, 1), date(2026, 10, 31))
    vencimento = emissao + timedelta(days=15)
    numero = str(rng.randint(100, 9999))
    itens = gerar_itens(SERVICOS_BR, 3)
    total = soma(itens)
    iss = imposto(total, "5")
    lay = Layout(
        emissor_linhas=[
            prest.nome,
            *prest.linhas_endereco(),
            f"CNPJ: {prest.fmt_id}",
            f"Inscrição Municipal: {rng.randint(1000000, 9999999)}",
        ],
        titulo="NOTA FISCAL DE SERVIÇOS",
        meta=[
            ("Número da nota:", numero),
            ("Data de emissão:", data_br(emissao)),
            ("Vencimento:", data_br(vencimento)),
            ("Código de verificação:", f"{rng.randint(10**7, 10**8 - 1):X}"),
        ],
        dest_titulo="TOMADOR DE SERVIÇOS",
        dest_linhas=[tom.nome, f"CNPJ: {tom.fmt_id}", *tom.linhas_endereco()],
        cabecalho=("Discriminação dos serviços", "Qtd.", "Valor unit. (R$)", "Total (R$)"),
        linhas=linhas_tabela(itens, fmt_br, ","),
        totais=[
            ("ISS (5,00%) - informativo:", f"R$ {fmt_br(iss)}"),
            ("Total:", f"R$ {fmt_br(total)}"),
        ],
        observacoes=[
            "Documento emitido por ME ou EPP optante pelo Simples Nacional? Não.",
            "ISS devido ao município do prestador. Não há retenção na fonte.",
        ],
        rodape=["Prefeitura Municipal (fictícia) - Nota Fiscal de Serviços Eletrônica - NFS-e"],
    )
    gravar_pdf(DIR_DOCS / arquivo, lay)
    dados = DadosDocumento(
        tipo_documento=TipoDocumento.NOTA_FISCAL,
        numero=numero,
        emissor=Parte(nome=prest.nome, identificador=prest.fmt_id),
        destinatario=Parte(nome=tom.nome, identificador=tom.fmt_id),
        data_emissao=emissao,
        data_vencimento=vencimento,
        itens=itens,
        impostos=[Imposto(tipo="ISS", valor=iss)],
        total=total,
        moeda=Moeda.BRL,
    )
    return Gabarito(arquivo, "pdf_texto", dados)


def doc_recibo(arquivo: str, emitente: PessoaBR, pagador: PessoaBR) -> Gabarito:
    # ERRO INTENCIONAL: CPF do emitente com o último dígito verificador trocado.
    cpf = emitente.identificador
    cpf_errado = cpf[:-1] + str((int(cpf[-1]) + 3) % 10)
    assert not cpf_valido(cpf_errado)
    cpf_fmt = cnpj_fmt(cpf_errado)
    emissao = data_aleatoria(date(2026, 1, 10), date(2026, 11, 20))
    numero = f"{rng.randint(1, 250):04d}"
    itens = gerar_itens(
        [
            ("Aulas particulares de violão (horas)", 60, 120, True),
            ("Revisão de texto acadêmico (laudas)", 8, 15, False),
            ("Deslocamento", 30, 80, False),
        ],
        2,
    )
    total = soma(itens)
    lay = Layout(
        emissor_linhas=[emitente.nome, *emitente.linhas_endereco(), f"CPF: {cpf_fmt}"],
        titulo="RECIBO",
        meta=[("Recibo nº:", numero), ("Data de emissão:", data_br(emissao))],
        dest_titulo="RECEBIDO DE",
        dest_linhas=[pagador.nome, f"CNPJ: {pagador.fmt_id}", *pagador.linhas_endereco()],
        cabecalho=("Descrição", "Qtd.", "Unitário (R$)", "Total (R$)"),
        linhas=linhas_tabela(itens, fmt_br, ","),
        totais=[("Total:", f"R$ {fmt_br(total)}")],
        observacoes=[
            f"Recebi de {pagador.nome} a importância de R$ {fmt_br(total)},",
            "referente aos serviços discriminados acima, dando plena quitação.",
            "",
            f"{emitente.municipio}, {data_br(emissao)}.",
            "",
            "______________________________________",
            emitente.nome,
        ],
    )
    gravar_pdf(DIR_DOCS / arquivo, lay)
    dados = DadosDocumento(
        tipo_documento=TipoDocumento.RECIBO,
        numero=numero,
        emissor=Parte(nome=emitente.nome, identificador=cpf_fmt),
        destinatario=Parte(nome=pagador.nome, identificador=pagador.fmt_id),
        data_emissao=emissao,
        itens=itens,
        total=total,
        moeda=Moeda.BRL,
    )
    return Gabarito(
        arquivo,
        "pdf_texto",
        dados,
        espera_revisao=True,
        motivo_revisao="CPF do emitente com dígito verificador inválido",
    )


def doc_fatura_br(arquivo: str, emit: PessoaBR, cliente: PessoaBR) -> Gabarito:
    emissao = data_aleatoria(date(2026, 3, 1), date(2026, 11, 15))
    vencimento = emissao + timedelta(days=30)
    numero = f"FAT-2026/{rng.randint(100, 999)}"
    itens = gerar_itens(PRODUTOS_BR, 4)
    # ERRO INTENCIONAL: total impresso não bate com a soma dos itens.
    total_impresso = soma(itens) + Decimal("90.00")
    lay = Layout(
        emissor_linhas=[emit.nome, *emit.linhas_endereco(), f"CNPJ: {emit.fmt_id}"],
        titulo="FATURA",
        meta=[
            ("Fatura nº:", numero),
            ("Data de emissão:", data_br(emissao)),
            ("Vencimento:", data_br(vencimento)),
        ],
        dest_titulo="CLIENTE",
        dest_linhas=[cliente.nome, f"CNPJ: {cliente.fmt_id}", *cliente.linhas_endereco()],
        cabecalho=("Descrição", "Qtd.", "Unitário (R$)", "Total (R$)"),
        linhas=linhas_tabela(itens, fmt_br, ","),
        totais=[("Total:", f"R$ {fmt_br(total_impresso)}")],
        observacoes=["Pagamento por boleto bancário ou transferência até a data de vencimento."],
        rodape=["Após o vencimento: multa de 2% e juros de 1% ao mês."],
    )
    gravar_pdf(DIR_DOCS / arquivo, lay)
    dados = DadosDocumento(
        tipo_documento=TipoDocumento.FATURA,
        numero=numero,
        emissor=Parte(nome=emit.nome, identificador=emit.fmt_id),
        destinatario=Parte(nome=cliente.nome, identificador=cliente.fmt_id),
        data_emissao=emissao,
        data_vencimento=vencimento,
        itens=itens,
        total=total_impresso,
        moeda=Moeda.BRL,
    )
    return Gabarito(
        arquivo,
        "pdf_texto",
        dados,
        espera_revisao=True,
        motivo_revisao="total impresso não bate com a soma dos itens",
    )


@dataclass
class Idioma:
    titulo: str
    num: str
    data: str
    venc: str
    dest: str
    cab: tuple[str, str, str, str]
    subtotal: str
    imposto: str
    total: str
    obs: str
    fmt: Callable[[Decimal], str]
    decimal: str
    rotulo_iban: str = "IBAN:"


IDIOMAS = {
    "de": Idioma(
        "Rechnung",
        "Rechnungsnummer:",
        "Rechnungsdatum:",
        "Fällig am:",
        "Rechnung an",
        ("Beschreibung", "Menge", "Einzelpreis", "Betrag"),
        "Zwischensumme:",
        "MWST",
        "Total:",
        "Zahlbar innert 30 Tagen netto.",
        fmt_ch,
        ".",
    ),
    "fr": Idioma(
        "Facture",
        "Facture n°:",
        "Date de facture:",
        "Échéance:",
        "Facturé à",
        ("Désignation", "Quantité", "Prix unitaire", "Montant"),
        "Sous-total:",
        "TVA",
        "Total:",
        "Payable à 30 jours net.",
        fmt_ch,
        ".",
    ),
    "en": Idioma(
        "Invoice",
        "Invoice no.:",
        "Invoice date:",
        "Due date:",
        "Bill to",
        ("Description", "Qty", "Unit price", "Amount"),
        "Subtotal:",
        "VAT",
        "Total:",
        "Payment due within 30 days.",
        fmt_en,
        ".",
    ),
}


def doc_fatura_ch(
    arquivo: str,
    idioma: str,
    credor: EmpresaCH,
    devedor: EmpresaCH,
    moeda: Moeda,
    catalogo: list[tuple[str, int, int, bool]],
    n_itens: int,
    prefixo_numero: str,
    qr: str | None = None,
) -> Gabarito:
    """Fatura suíça (DE/FR/EN). `qr` = None, "SCOR" ou "NON" (com seção de pagamento)."""
    t = IDIOMAS[idioma]
    emissao = data_aleatoria(date(2026, 2, 1), date(2026, 11, 20))
    vencimento = emissao + timedelta(days=30)
    numero = f"{prefixo_numero}-2026-{rng.randint(100, 999):04d}"
    itens = gerar_itens(catalogo, n_itens)
    subtotal = soma(itens)
    mwst = imposto(subtotal, "8.1")
    total = subtotal + mwst
    iban = gerar_iban_ch()
    ref = gerar_referencia_rf() if qr == "SCOR" else None
    cur = moeda.value
    emissor_linhas = [credor.nome, *credor.linhas(), f"UID: {credor.uid} MWST"]
    if idioma == "fr":
        emissor_linhas[-1] = f"UID: {credor.uid} TVA"
    if idioma == "en":
        emissor_linhas[-1] = f"UID: {credor.uid} VAT"
    dest_linhas = [devedor.nome, *devedor.linhas()]
    if devedor.uid:
        dest_linhas.append(f"UID: {devedor.uid}")
    meta = [(t.num, numero), (t.data, data_ch(emissao)), (t.venc, data_ch(vencimento))]
    if ref:
        meta.append(("Referenz:" if idioma == "de" else "Référence:", agrupar4(ref)))
    lay = Layout(
        emissor_linhas=emissor_linhas,
        titulo=t.titulo,
        meta=meta,
        dest_titulo=t.dest,
        dest_linhas=dest_linhas,
        cabecalho=(t.cab[0], t.cab[1], f"{t.cab[2]} ({cur})", f"{t.cab[3]} ({cur})"),
        linhas=linhas_tabela(itens, t.fmt, t.decimal),
        totais=[
            (t.subtotal, f"{cur} {t.fmt(subtotal)}"),
            (f"{t.imposto} 8.1%:", f"{cur} {t.fmt(mwst)}"),
            (t.total, f"{cur} {t.fmt(total)}"),
        ],
        observacoes=[t.obs],
        rodape=[f"{t.rotulo_iban} {agrupar4(iban)}", f"{credor.nome}, {credor.cidade}"],
    )
    caminho = DIR_DOCS / arquivo
    c = novo_canvas(caminho, t.titulo)
    payload: str | None = None
    if qr is None:
        desenhar_documento(c, lay, 18 * mm)
    else:
        desenhar_documento(c, lay, 112 * mm)
        mensagem = f"{t.titulo} {numero}"
        payload = payload_qr(iban, credor, total, moeda, devedor, qr, ref or "", mensagem)
        desenhar_secao_pagamento(
            c, idioma, payload, iban, credor, devedor, total, moeda, ref, mensagem
        )
    c.showPage()
    c.save()
    dados = DadosDocumento(
        tipo_documento=TipoDocumento.FATURA_QR if qr else TipoDocumento.FATURA,
        numero=numero,
        emissor=Parte(nome=credor.nome, identificador=credor.uid),
        destinatario=Parte(nome=devedor.nome, identificador=devedor.uid),
        data_emissao=emissao,
        data_vencimento=vencimento,
        itens=itens,
        impostos=[Imposto(tipo=t.imposto, valor=mwst)],
        total=total,
        moeda=moeda,
        iban=iban,
        referencia=ref,
    )
    return Gabarito(arquivo, "qr_bill" if qr else "pdf_texto", dados, payload_qr=payload)


def empresas_ch() -> dict[str, EmpresaCH]:
    return {
        "bergblick": EmpresaCH(
            "Bergblick Informatik AG", "Lindenhofweg", "12", "8001", "Zürich", gerar_uid()
        ),
        "seeufer": EmpresaCH(
            "Seeufer Treuhand GmbH", "Uferstrasse", "48", "6003", "Luzern", gerar_uid()
        ),
        "alpenrose": EmpresaCH(
            "Alpenrose Bürobedarf AG", "Mattenweg", "3", "3011", "Bern", gerar_uid()
        ),
        "lac": EmpresaCH(
            "Atelier Numérique du Lac Sàrl",
            "Rue des Saules",
            "21",
            "1003",
            "Lausanne",
            gerar_uid(),
        ),
        "vigne": EmpresaCH(
            "Fiduciaire La Vigne SA", "Chemin des Ceps", "7", "1204", "Genève", gerar_uid()
        ),
        "nordlicht": EmpresaCH(
            "Nordlicht Software AG", "Industriestrasse", "88", "4051", "Basel", gerar_uid()
        ),
        "kunde_en": EmpresaCH(
            "Helvetic Sample Trading AG", "Bahnhofplatz", "5", "9000", "St. Gallen", gerar_uid()
        ),
        "kunde_de": EmpresaCH(
            "Schreinerei Holzwurm GmbH",
            "Werkstattgasse",
            "14",
            "8400",
            "Winterthur",
            gerar_uid(),
        ),
        "client_fr": EmpresaCH(
            "Boulangerie du Coin Sàrl", "Avenue Imaginaire", "102", "1950", "Sion", None
        ),
    }


# --------------------------------------------------------------------------------------------
# Conferências
# --------------------------------------------------------------------------------------------


def decodificar_qr(imagem: Image.Image) -> str:
    arr = np.asarray(imagem.convert("L"))
    texto, _, _ = cv2.QRCodeDetector().detectAndDecode(arr)
    return str(texto)


def conferir(gabaritos: list[Gabarito]) -> None:
    erros: list[str] = []
    for g in gabaritos:
        conteudo = json.loads((DIR_GABARITO / f"{g.arquivo.split('_', 1)[0]}.json").read_text())
        dados = DadosDocumento.model_validate(conteudo["dados"])
        motivos = validar(dados, hoje=HOJE)
        if bool(motivos) != g.espera_revisao:
            erros.append(f"{g.arquivo}: espera_revisao={g.espera_revisao}, motivos={motivos}")
        else:
            print(f"ok  {g.arquivo:<34} revisão={g.espera_revisao!s:<5} {motivos}")
        if g.payload_qr is not None:
            caminho = DIR_DOCS / g.arquivo
            img = renderizar(caminho) if caminho.suffix == ".pdf" else Image.open(caminho)
            lido = decodificar_qr(img)
            if lido != g.payload_qr:
                erros.append(f"{g.arquivo}: QR não decodificou igual ao payload (lido={lido!r})")
            else:
                print(f"qr  {g.arquivo:<34} decodificado ({len(lido)} caracteres) e idêntico")
    if erros:
        raise SystemExit("Falhas:\n" + "\n".join(erros))


README = """\
# Conjunto de avaliação (fictício)

Todos os documentos desta pasta são **fictícios**, gerados por `eval/gerar_documentos.py`.
Empresas, pessoas e endereços são inventados. CNPJ, CPF, UID suíço (CHE) e IBAN foram sorteados
com dígito verificador válido, mas não correspondem a ninguém. Não há assinatura digital nas NF-e
(o ambiente indicado é o de homologação, `tpAmb=2`).

São 20 arquivos: 4 NF-e XML, 6 PDFs com texto (BR, DE/CHF, FR/CHF, EN/EUR), 6 versões escaneadas
desses PDFs (4 PDF só-imagem e 2 JPG), 2 QR-bills suíços em PDF e 2 versões escaneadas em PNG.
O gabarito de cada um está em `eval/gabarito/<id>.json`. Dois documentos (recibo e fatura BR, e
seus scans) têm erros intencionais e devem ir para revisão: CPF do emitente inválido e total que
não bate com a soma dos itens.

Para regenerar (determinístico, seed fixa):

```bash
uv run python -m eval.gerar_documentos
```
"""


def main() -> None:
    DIR_DOCS.mkdir(parents=True, exist_ok=True)
    DIR_GABARITO.mkdir(parents=True, exist_ok=True)
    br = pessoas_br()
    ch = empresas_ch()

    def emissao_nfe() -> date:
        return data_aleatoria(date(2026, 1, 5), date(2026, 11, 25))

    e1, e2, e3, e4 = (emissao_nfe() for _ in range(4))
    gabaritos = [
        gerar_nfe(
            "01_nfe.xml",
            br["ferragens"],
            br["construtora"],
            rng.randint(1000, 9999),
            e1,
            PRODUTOS_BR,
            1,
            e1 + timedelta(days=28),
        ),
        gerar_nfe(
            "02_nfe.xml",
            br["distribuidora"],
            br["maria"],
            rng.randint(1000, 9999),
            e2,
            PRODUTOS_BR,
            3,
            None,
        ),
        gerar_nfe(
            "03_nfe.xml",
            br["ferragens"],
            br["padaria"],
            rng.randint(1000, 9999),
            e3,
            PRODUTOS_BR,
            5,
            e3 + timedelta(days=30),
        ),
        gerar_nfe(
            "04_nfe.xml",
            br["distribuidora"],
            br["joao"],
            rng.randint(1000, 9999),
            e4,
            PRODUTOS_BR,
            2,
            None,
        ),
    ]
    pdfs = [
        doc_nfse("05_nfse_servico.pdf", br["software"], br["contabil"]),
        doc_recibo("06_recibo.pdf", br["marcos"], br["contabil"]),
        doc_fatura_br("07_fatura_br.pdf", br["distribuidora"], br["construtora"]),
        doc_fatura_ch(
            "08_rechnung_chf.pdf",
            "de",
            ch["bergblick"],
            ch["kunde_de"],
            Moeda.CHF,
            SERVICOS_CH,
            3,
            "RE",
        ),
        doc_fatura_ch(
            "09_facture_chf.pdf", "fr", ch["lac"], ch["vigne"], Moeda.CHF, SERVICOS_FR, 3, "FA"
        ),
        doc_fatura_ch(
            "10_invoice_eur.pdf",
            "en",
            ch["nordlicht"],
            ch["kunde_en"],
            Moeda.EUR,
            SERVICOS_EN,
            3,
            "INV",
        ),
    ]
    gabaritos += pdfs
    nomes_scan = [
        ("11_nfse_servico_scan.pdf", "pdf_escaneado", 1.4, "PDF"),
        ("12_recibo_foto.jpg", "imagem", -2.2, "JPEG"),
        ("13_fatura_br_scan.pdf", "pdf_escaneado", 2.7, "PDF"),
        ("14_rechnung_chf_scan.pdf", "pdf_escaneado", -1.1, "PDF"),
        ("15_facture_chf_foto.jpg", "imagem", 1.8, "JPEG"),
        ("16_invoice_eur_scan.pdf", "pdf_escaneado", -2.9, "PDF"),
    ]
    for origem, (arquivo, categoria, angulo, formato) in zip(pdfs, nomes_scan, strict=True):
        gabaritos.append(gerar_scan(origem, arquivo, categoria, angulo, formato))

    qr1 = doc_fatura_ch(
        "17_qrbill_rechnung_chf.pdf",
        "de",
        ch["seeufer"],
        ch["alpenrose"],
        Moeda.CHF,
        SERVICOS_CH,
        3,
        "RE",
        qr="SCOR",
    )
    qr2 = doc_fatura_ch(
        "18_qrbill_facture_eur.pdf",
        "fr",
        ch["vigne"],
        ch["client_fr"],
        Moeda.EUR,
        SERVICOS_FR,
        3,
        "FA",
        qr="NON",
    )
    gabaritos += [
        qr1,
        qr2,
        gerar_scan(qr1, "19_qrbill_rechnung_chf_scan.png", "qr_bill", 1.6, "PNG"),
        gerar_scan(qr2, "20_qrbill_facture_eur_scan.png", "qr_bill", -2.4, "PNG"),
    ]

    assert len(gabaritos) == 20
    for g in gabaritos:
        g.gravar()
    (DIR_DOCS / "README.md").write_text(README, "utf-8")
    assert all(so_digitos(g.arquivo[:2]) == g.arquivo[:2] for g in gabaritos)
    conferir(gabaritos)
    print(f"{len(gabaritos)} documentos em {DIR_DOCS}")


if __name__ == "__main__":
    main()
