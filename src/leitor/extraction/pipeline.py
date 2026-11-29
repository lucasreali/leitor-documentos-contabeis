"""Pipeline de extração em camadas, da mais barata para a mais cara.

1. NF-e XML: parser direto, sem LLM.
2. PDF com texto embutido: pdfplumber.
3. PDF escaneado ou imagem: renderização + pré-processamento + Tesseract.
4. QR-bill suíço: leitura do QR e interpretação do Swiss QR Code.
5. LLM (só transcrição) sobre o texto, para o que as camadas anteriores não cobrem.
Depois: normalização e validação determinísticas, e decisão de status.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from PIL import Image, UnidentifiedImageError

from leitor.domain.llm_schema import ExtracaoLLM
from leitor.domain.models import (
    CamadaTexto,
    DadosDocumento,
    Imposto,
    Item,
    Origem,
    Parte,
    ResultadoExtracao,
    Status,
    TipoDocumento,
)
from leitor.domain.normalizacao import (
    normalizar_iban,
    normalizar_identificador,
    parse_data,
    parse_moeda,
    parse_tipo,
    parse_valor,
)
from leitor.domain.validacao import iban_valido, validar
from leitor.extraction.nfe import NFeInvalida, eh_nfe, ler_nfe
from leitor.extraction.swiss_qr import QRInvalido, eh_swiss_qr, parse_swiss_qr, qr_para_dados
from leitor.ports import LeitorQRPort, LLMPort, OCRPort, RenderizadorPDFPort, TextoPDFPort

Formato = Literal["xml", "pdf", "imagem", "grande", "desconhecido"]

# Acima disso a imagem é recusada: evita "bombas" de descompressão e OCR de horas.
MAX_PIXELS = 50_000_000
_BOM = b"\xef\xbb\xbf"

# Indícios de que um PDF com texto tem a seção de pagamento do QR-bill.
_MARCAS_QR_BILL = re.compile(
    r"Zahlteil|Empfangsschein|Section paiement|Récépissé|Payment part|Receipt|QR-?bill",
    re.IGNORECASE,
)
_IBAN_NO_TEXTO = re.compile(r"\b([A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,3})?)\b")


def detectar_formato(conteudo: bytes) -> Formato:
    inicio = conteudo[:1024].removeprefix(_BOM).lstrip()
    if inicio.startswith(b"%PDF"):
        return "pdf"
    if inicio.startswith(b"<"):
        return "xml"
    try:
        with Image.open(io.BytesIO(conteudo)) as img:
            if img.width * img.height > MAX_PIXELS:
                return "grande"
            img.verify()
        return "imagem"
    except Image.DecompressionBombError:
        return "grande"
    except (UnidentifiedImageError, OSError, ValueError):
        return "desconhecido"


@dataclass
class _Leitura:
    texto: str = ""
    camada: CamadaTexto | None = None
    confianca_ocr: float | None = None
    paginas: int = 1
    qr_payloads: list[str] = field(default_factory=list)


@dataclass
class Pipeline:
    ocr: OCRPort
    llm: LLMPort
    leitor_qr: LeitorQRPort
    renderizador: RenderizadorPDFPort
    texto_pdf: TextoPDFPort
    limiar_confianca_ocr: float = 60.0
    limiar_confianca_llm: float = 0.6
    min_caracteres_texto: int = 40
    hoje: date | None = None

    def processar(self, conteudo: bytes) -> ResultadoExtracao:
        formato = detectar_formato(conteudo)
        if formato == "xml":
            return self._processar_xml(conteudo)
        if formato == "grande":
            return _rejeitado(f"imagem acima de {MAX_PIXELS:,} pixels".replace(",", "."))
        if formato == "desconhecido":
            return _rejeitado("formato não suportado (esperado XML, PDF, JPG ou PNG)")

        leitura = self._ler_pdf(conteudo) if formato == "pdf" else self._ler_imagem(conteudo)
        return self._interpretar(leitura)

    # ---- camadas de leitura -------------------------------------------------

    def _processar_xml(self, conteudo: bytes) -> ResultadoExtracao:
        if not eh_nfe(conteudo):
            return _rejeitado("XML não é uma NF-e")
        try:
            dados = ler_nfe(conteudo)
        except NFeInvalida as erro:
            return _rejeitado(f"NF-e inválida: {erro}")
        motivos = validar(dados, hoje=self.hoje)
        return ResultadoExtracao(
            dados=dados,
            origens=dict.fromkeys(_campos_preenchidos(dados), Origem.XML),
            camada_texto=CamadaTexto.XML,
            texto=conteudo.decode("utf-8", errors="replace"),
            status=Status.REVISAO if motivos else Status.EXTRAIDO,
            motivos_revisao=motivos,
        )

    def _ler_pdf(self, conteudo: bytes) -> _Leitura:
        paginas_texto = self.texto_pdf.extrair_texto(conteudo)
        texto = "\n".join(paginas_texto).strip()
        if len(texto) >= self.min_caracteres_texto:
            leitura = _Leitura(texto=texto, camada=CamadaTexto.TEXTO, paginas=len(paginas_texto))
            if _MARCAS_QR_BILL.search(texto):
                for imagem in self.renderizador.renderizar(conteudo):
                    leitura.qr_payloads += self.leitor_qr.ler(imagem)
            return leitura
        imagens = self.renderizador.renderizar(conteudo)
        return self._ocr(imagens)

    def _ler_imagem(self, conteudo: bytes) -> _Leitura:
        with Image.open(io.BytesIO(conteudo)) as img:
            img.load()
            return self._ocr([img.convert("RGB")])

    def _ocr(self, imagens: list[Image.Image]) -> _Leitura:
        textos: list[str] = []
        confs: list[float] = []
        payloads: list[str] = []
        for imagem in imagens:
            resultado = self.ocr.reconhecer(imagem)
            textos.append(resultado.texto)
            confs.append(resultado.confianca)
            payloads += self.leitor_qr.ler(imagem)
        return _Leitura(
            texto="\n".join(textos).strip(),
            camada=CamadaTexto.OCR,
            confianca_ocr=sum(confs) / len(confs) if confs else None,
            paginas=len(imagens),
            qr_payloads=payloads,
        )

    # ---- interpretação ------------------------------------------------------

    def _interpretar(self, leitura: _Leitura) -> ResultadoExtracao:
        motivos: list[str] = []
        dados = DadosDocumento()
        origens: dict[str, Origem] = {}
        confianca_llm: float | None = None
        origem_texto = Origem.OCR if leitura.camada == CamadaTexto.OCR else Origem.TEXTO

        if not leitura.texto and not leitura.qr_payloads:
            return _rejeitado("nenhum texto nem QR code legível", paginas=leitura.paginas)

        if leitura.texto:
            try:
                extracao = self.llm.extrair(leitura.texto)
            except Exception as erro:  # o LLM é externo: qualquer falha vira revisão
                motivos.append(f"falha no LLM: {type(erro).__name__}: {erro}")
            else:
                confianca_llm = extracao.confianca
                dados, motivos_conversao = converter_llm(extracao)
                motivos += motivos_conversao
                origens = dict.fromkeys(_campos_preenchidos(dados), Origem.LLM)

        dados, origens, motivos_qr = _aplicar_qr(dados, origens, leitura.qr_payloads)
        motivos += motivos_qr

        if dados.iban is None:
            achado = _iban_no_texto(leitura.texto)
            if achado:
                dados.iban = achado
                origens["iban"] = origem_texto
            elif re.search(r"\bIBAN\b", leitura.texto, re.IGNORECASE):
                motivos.append("o texto menciona IBAN, mas nenhum IBAN válido foi lido")

        motivos += validar(dados, hoje=self.hoje)
        if leitura.confianca_ocr is not None and leitura.confianca_ocr < self.limiar_confianca_ocr:
            motivos.append(
                f"confiança do OCR baixa ({leitura.confianca_ocr:.0f} < "
                f"{self.limiar_confianca_ocr:.0f})"
            )
        if confianca_llm is not None and confianca_llm < self.limiar_confianca_llm:
            motivos.append(
                f"confiança do LLM baixa ({confianca_llm:.2f} < {self.limiar_confianca_llm:.2f})"
            )

        return ResultadoExtracao(
            dados=dados,
            origens=origens,
            camada_texto=leitura.camada,
            texto=leitura.texto,
            status=Status.REVISAO if motivos else Status.EXTRAIDO,
            motivos_revisao=motivos,
            confianca_ocr=leitura.confianca_ocr,
            confianca_llm=confianca_llm,
            paginas=leitura.paginas,
        )


def converter_llm(e: ExtracaoLLM) -> tuple[DadosDocumento, list[str]]:
    """Converte as strings transcritas pelo LLM em tipos do domínio, sem corrigir nada."""
    motivos: list[str] = []

    def valor(campo: str, texto: str | None) -> object:
        convertido = parse_valor(texto)
        if texto and convertido is None:
            motivos.append(f"{campo} ilegível: {texto!r}")
        return convertido

    def data(campo: str, texto: str | None) -> date | None:
        convertida = parse_data(texto)
        if texto and convertida is None:
            motivos.append(f"{campo} ilegível: {texto!r}")
        return convertida

    itens: list[Item] = []
    for i, it in enumerate(e.itens, start=1):
        total = parse_valor(it.valor_total)
        if total is None:
            motivos.append(f"item {i}: valor total ilegível: {it.valor_total!r}")
            continue
        quantidade = parse_valor(it.quantidade) if it.quantidade else None
        itens.append(
            Item(
                descricao=it.descricao.strip(),
                quantidade=quantidade if quantidade is not None else 1,
                valor_unitario=parse_valor(it.valor_unitario),
                valor_total=total,
            )
        )

    impostos: list[Imposto] = []
    for imp in e.impostos:
        v = parse_valor(imp.valor)
        if v is None:
            motivos.append(f"imposto {imp.tipo}: valor ilegível: {imp.valor!r}")
            continue
        impostos.append(Imposto(tipo=imp.tipo.strip().upper(), valor=v))

    moeda = parse_moeda(e.moeda)
    if e.moeda and moeda is None:
        motivos.append(f"moeda não suportada: {e.moeda!r}")

    destinatario = None
    if e.destinatario and (e.destinatario.nome or e.destinatario.identificador):
        destinatario = Parte(
            nome=_limpar(e.destinatario.nome),
            identificador=normalizar_identificador(e.destinatario.identificador),
        )

    dados = DadosDocumento.model_validate(
        {
            "tipo_documento": parse_tipo(e.tipo_documento),
            "numero": _limpar(e.numero),
            "emissor": Parte(
                nome=_limpar(e.emissor.nome),
                identificador=normalizar_identificador(e.emissor.identificador),
            ),
            "destinatario": destinatario,
            "data_emissao": data("data_emissao", e.data_emissao),
            "data_vencimento": data("data_vencimento", e.data_vencimento),
            "itens": itens,
            "impostos": impostos,
            "total": valor("total", e.total),
            "moeda": moeda,
            "iban": normalizar_iban(e.iban),
        }
    )
    return dados, motivos


def _aplicar_qr(
    dados: DadosDocumento, origens: dict[str, Origem], payloads: list[str]
) -> tuple[DadosDocumento, dict[str, Origem], list[str]]:
    """Os dados do QR são estruturados e têm prioridade sobre a transcrição do texto."""
    motivos: list[str] = []
    swiss = [p for p in payloads if eh_swiss_qr(p)]
    if not swiss:
        return dados, origens, motivos
    try:
        qr = parse_swiss_qr(swiss[0])
    except QRInvalido as erro:
        return dados, origens, [f"QR-bill inválido: {erro}"]
    do_qr = qr_para_dados(qr)

    if dados.total is not None and do_qr.total is not None and dados.total != do_qr.total:
        motivos.append(f"total do texto ({dados.total}) difere do QR ({do_qr.total})")

    novo = dados.model_copy(deep=True)
    novo.tipo_documento = TipoDocumento.FATURA_QR
    origens = {**origens, "tipo_documento": Origem.QR}
    if do_qr.emissor.nome:
        novo.emissor.nome = do_qr.emissor.nome
        origens["emissor.nome"] = Origem.QR
    if do_qr.destinatario and do_qr.destinatario.nome:
        if novo.destinatario is None:
            novo.destinatario = Parte()
        novo.destinatario.nome = do_qr.destinatario.nome
        origens["destinatario.nome"] = Origem.QR
    for campo in ("total", "moeda", "iban", "referencia"):
        v = getattr(do_qr, campo)
        if v is not None:
            setattr(novo, campo, v)
            origens[campo] = Origem.QR
    return novo, origens, motivos


def _iban_no_texto(texto: str) -> str | None:
    for m in _IBAN_NO_TEXTO.finditer(texto.upper()):
        candidato = normalizar_iban(m.group(1))
        if candidato and iban_valido(candidato):
            return candidato
    return None


def _campos_preenchidos(dados: DadosDocumento) -> list[str]:
    campos: list[str] = []
    for nome, v in dados:
        if isinstance(v, Parte):
            campos += [f"{nome}.{k}" for k, sub in v if sub is not None]
        elif v not in (None, [], TipoDocumento.OUTRO):
            campos.append(nome)
    return campos


def _limpar(texto: str | None) -> str | None:
    if texto is None:
        return None
    # Remove artefatos comuns de OCR nas pontas (barras de coluna, pontuação solta).
    limpo = " ".join(texto.split()).strip(" |:;,")
    return limpo or None


def _rejeitado(motivo: str, paginas: int = 1) -> ResultadoExtracao:
    return ResultadoExtracao(
        dados=DadosDocumento(),
        status=Status.REJEITADO,
        motivos_revisao=[motivo],
        paginas=paginas,
    )
