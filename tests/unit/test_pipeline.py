import io
from datetime import date

from PIL import Image

from leitor.adapters.falsos import (
    LeitorQRFalso,
    LLMFalso,
    OCRFalso,
    RenderizadorFalso,
    TextoPDFFalso,
)
from leitor.domain.llm_schema import ExtracaoLLM, ImpostoLLM, ItemLLM, ParteLLM
from leitor.domain.models import CamadaTexto, Origem, Status, TipoDocumento
from leitor.extraction.pipeline import Pipeline, converter_llm, detectar_formato

HOJE = date(2026, 11, 29)
PDF_FALSO = b"%PDF-1.7 conteudo irrelevante para os falsos"
TEXTO_FATURA = "FATURA 123 Empresa Fictícia Ltda CNPJ 11.222.333/0001-81 ... " * 2

NFE = b"""<?xml version="1.0" encoding="UTF-8"?>
<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00"><NFe><infNFe Id="NFe1">
<ide><nNF>42</nNF><dhEmi>2026-05-10T10:00:00-03:00</dhEmi></ide>
<emit><CNPJ>11222333000181</CNPJ><xNome>Fornecedora Ficticia Ltda</xNome></emit>
<dest><CPF>52998224725</CPF><xNome>Cliente Ficticio</xNome></dest>
<det nItem="1"><prod><xProd>Parafuso</xProd><qCom>10.0000</qCom><vUnCom>1.5000000000</vUnCom>
<vProd>15.00</vProd></prod></det>
<total><ICMSTot><vProd>15.00</vProd><vICMS>2.70</vICMS><vIPI>0.00</vIPI><vNF>15.00</vNF>
</ICMSTot></total></infNFe></NFe></nfeProc>"""

QR_PAYLOAD = "\n".join(
    [
        "SPC",
        "0200",
        "1",
        "CH9300762011623852957",
        "S",
        "Muster Treuhand AG",
        "Bahnhofstrasse",
        "1",
        "8001",
        "Zürich",
        "CH",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "1081.00",
        "CHF",
        "S",
        "Kunde Fiktiv GmbH",
        "Seeweg",
        "2",
        "3000",
        "Bern",
        "CH",
        "NON",
        "",
        "Rechnung 77",
        "EPD",
    ]
)


def extracao_ok(**kw: object) -> ExtracaoLLM:
    base: dict[str, object] = {
        "tipo_documento": "fatura",
        "numero": "123",
        "emissor": ParteLLM(nome="Empresa Fictícia Ltda", identificador="11.222.333/0001-81"),
        "data_emissao": "10/05/2026",
        "data_vencimento": "10/06/2026",
        "itens": [
            ItemLLM(
                descricao="Consultoria",
                quantidade="2",
                valor_unitario="500,00",
                valor_total="1.000,00",
            ),
        ],
        "total": "R$ 1.000,00",
        "moeda": "BRL",
        "confianca": 0.95,
    }
    base.update(kw)
    return ExtracaoLLM.model_validate(base)


def montar(
    *,
    llm: LLMFalso | None = None,
    texto_pdf: list[str] | None = None,
    ocr: OCRFalso | None = None,
    qr: list[str] | None = None,
) -> tuple[Pipeline, RenderizadorFalso]:
    renderizador = RenderizadorFalso()
    pipeline = Pipeline(
        ocr=ocr or OCRFalso(texto=TEXTO_FATURA),
        llm=llm or LLMFalso(resposta=extracao_ok()),
        leitor_qr=LeitorQRFalso(payloads=qr or []),
        renderizador=renderizador,
        texto_pdf=TextoPDFFalso(paginas=texto_pdf if texto_pdf is not None else [TEXTO_FATURA]),
        hoje=HOJE,
    )
    return pipeline, renderizador


def png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(buf, "PNG")
    return buf.getvalue()


def test_detectar_formato() -> None:
    assert detectar_formato(NFE) == "xml"
    assert detectar_formato(PDF_FALSO) == "pdf"
    assert detectar_formato(png()) == "imagem"
    assert detectar_formato(b"qualquer coisa") == "desconhecido"


def test_nfe_vai_pelo_parser_sem_llm() -> None:
    llm = LLMFalso()
    pipeline, _ = montar(llm=llm)
    r = pipeline.processar(NFE)
    assert r.status == Status.EXTRAIDO, r.motivos_revisao
    assert r.dados.tipo_documento == TipoDocumento.NFE
    assert r.camada_texto == CamadaTexto.XML
    assert r.origens["total"] == Origem.XML
    assert llm.textos == []


def test_nfe_malformada_e_rejeitada() -> None:
    pipeline, _ = montar()
    r = pipeline.processar(b"<nfeProc><infNFe>sem fechar")
    assert r.status == Status.REJEITADO
    assert "NF-e inválida" in r.motivos_revisao[0]


def test_pdf_com_texto_nao_usa_ocr_e_vai_ao_llm() -> None:
    ocr = OCRFalso()
    llm = LLMFalso(resposta=extracao_ok())
    pipeline, renderizador = montar(ocr=ocr, llm=llm)
    r = pipeline.processar(PDF_FALSO)
    assert r.status == Status.EXTRAIDO, r.motivos_revisao
    assert r.camada_texto == CamadaTexto.TEXTO
    assert ocr.chamadas == 0
    assert renderizador.chamadas == 0  # sem marca de QR-bill, não renderiza
    assert str(r.dados.total) == "1000.00"
    assert r.origens["total"] == Origem.LLM
    assert llm.textos == [TEXTO_FATURA.strip()]


def test_pdf_escaneado_cai_no_ocr() -> None:
    ocr = OCRFalso(texto=TEXTO_FATURA, confianca=85)
    pipeline, renderizador = montar(ocr=ocr, texto_pdf=[""])
    r = pipeline.processar(PDF_FALSO)
    assert r.camada_texto == CamadaTexto.OCR
    assert ocr.chamadas == 1
    assert renderizador.chamadas == 1
    assert r.confianca_ocr == 85
    assert r.status == Status.EXTRAIDO, r.motivos_revisao


def test_ocr_com_confianca_baixa_vai_para_revisao() -> None:
    pipeline, _ = montar(ocr=OCRFalso(texto=TEXTO_FATURA, confianca=40), texto_pdf=[""])
    r = pipeline.processar(PDF_FALSO)
    assert r.status == Status.REVISAO
    assert any("confiança do OCR baixa" in m for m in r.motivos_revisao)


def test_llm_com_confianca_baixa_vai_para_revisao() -> None:
    pipeline, _ = montar(llm=LLMFalso(resposta=extracao_ok(confianca=0.3)))
    r = pipeline.processar(PDF_FALSO)
    assert r.status == Status.REVISAO
    assert any("confiança do LLM baixa" in m for m in r.motivos_revisao)


def test_soma_errada_vai_para_revisao_sem_corrigir_total() -> None:
    pipeline, _ = montar(llm=LLMFalso(resposta=extracao_ok(total="1.100,00")))
    r = pipeline.processar(PDF_FALSO)
    assert r.status == Status.REVISAO
    assert str(r.dados.total) == "1100.00"  # o valor transcrito é mantido
    assert any("soma dos itens" in m for m in r.motivos_revisao)


def test_falha_do_llm_vira_revisao() -> None:
    pipeline, _ = montar(llm=LLMFalso(erro=RuntimeError("cota esgotada")))
    r = pipeline.processar(PDF_FALSO)
    assert r.status == Status.REVISAO
    assert any("falha no LLM" in m for m in r.motivos_revisao)


def test_imagem_sem_texto_e_rejeitada() -> None:
    pipeline, _ = montar(ocr=OCRFalso(texto=""))
    r = pipeline.processar(png())
    assert r.status == Status.REJEITADO


def test_formato_desconhecido_e_rejeitado() -> None:
    pipeline, _ = montar()
    assert pipeline.processar(b"texto puro").status == Status.REJEITADO


def test_qr_bill_tem_prioridade_e_origem_qr() -> None:
    texto = "Rechnung 77 Muster Treuhand AG UID CHE-116.281.710 Zahlteil " * 2
    llm = LLMFalso(
        resposta=extracao_ok(
            emissor=ParteLLM(nome="Muster Treuhand", identificador="CHE-116.281.710 MWST"),
            data_emissao="01.11.2026",
            data_vencimento="01.12.2026",
            itens=[
                ItemLLM(
                    descricao="Beratung",
                    quantidade="1",
                    valor_unitario="1'000.00",
                    valor_total="1'000.00",
                )
            ],
            impostos=[ImpostoLLM(tipo="MWST", valor="81.00")],
            total="1'081.00",
            moeda="CHF",
        )
    )
    pipeline, renderizador = montar(llm=llm, texto_pdf=[texto], qr=[QR_PAYLOAD])
    r = pipeline.processar(PDF_FALSO)
    assert renderizador.chamadas == 1
    assert r.dados.tipo_documento == TipoDocumento.FATURA_QR
    assert r.dados.iban == "CH9300762011623852957"
    assert r.origens["iban"] == Origem.QR
    assert r.origens["total"] == Origem.QR
    assert r.dados.emissor.nome == "Muster Treuhand AG"
    assert r.dados.emissor.identificador == "CHE-116.281.710"
    assert r.status == Status.EXTRAIDO, r.motivos_revisao


def test_total_do_texto_diferente_do_qr_vai_para_revisao() -> None:
    texto = "Rechnung Zahlteil " * 5
    llm = LLMFalso(resposta=extracao_ok(total="999.00", moeda="CHF", itens=[]))
    pipeline, _ = montar(llm=llm, texto_pdf=[texto], qr=[QR_PAYLOAD])
    r = pipeline.processar(PDF_FALSO)
    assert r.status == Status.REVISAO
    assert any("difere do QR" in m for m in r.motivos_revisao)


def test_iban_achado_no_texto_tem_origem_do_texto() -> None:
    texto = TEXTO_FATURA + " IBAN: CH93 0076 2011 6238 5295 7"
    pipeline, _ = montar(texto_pdf=[texto])
    r = pipeline.processar(PDF_FALSO)
    assert r.dados.iban == "CH9300762011623852957"
    assert r.origens["iban"] == Origem.TEXTO


def test_converter_llm_aponta_campos_ilegiveis() -> None:
    dados, motivos = converter_llm(extracao_ok(data_emissao="dez de maio", total="mil reais"))
    assert dados.data_emissao is None
    assert dados.total is None
    assert any("data_emissao ilegível" in m for m in motivos)
    assert any("total ilegível" in m for m in motivos)


def test_iban_mencionado_mas_ilegivel_vai_para_revisao() -> None:
    texto = TEXTO_FATURA + " IBAN: CHO3 8587 7240 6722 7406 9"  # O no lugar de 0 (erro de OCR)
    pipeline, _ = montar(texto_pdf=[texto])
    r = pipeline.processar(PDF_FALSO)
    assert r.dados.iban is None
    assert r.status == Status.REVISAO
    assert any("menciona IBAN" in m for m in r.motivos_revisao)


def test_nome_perde_artefatos_de_ocr() -> None:
    dados, _ = converter_llm(extracao_ok(emissor=ParteLLM(nome="Nordlicht Software AG |")))
    assert dados.emissor.nome == "Nordlicht Software AG"


def test_nfe_com_bom_utf8_e_lida() -> None:
    pipeline, _ = montar()
    r = pipeline.processar(b"\xef\xbb\xbf" + NFE)
    assert r.status == Status.EXTRAIDO, r.motivos_revisao


def test_imagem_gigante_e_rejeitada_sem_estourar() -> None:
    buf = io.BytesIO()
    Image.new("1", (8000, 8000)).save(buf, "PNG")  # 64 milhões de pixels, poucos KB
    pipeline, _ = montar()
    r = pipeline.processar(buf.getvalue())
    assert r.status == Status.REJEITADO
    assert "pixels" in r.motivos_revisao[0]
