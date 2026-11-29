"""API HTTP. Só traduz requisições para o pipeline e o repositório."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, ValidationError

from leitor.domain.models import (
    CamadaTexto,
    DadosDocumento,
    Origem,
    ResultadoExtracao,
    Status,
)
from leitor.domain.validacao import validar
from leitor.extraction.pipeline import Pipeline
from leitor.ports import DocumentoSalvo, RepositorioPort

TAMANHO_MAXIMO = 15 * 1024 * 1024


class DocumentoResposta(BaseModel):
    id: uuid.UUID
    nome_arquivo: str
    status: Status
    motivos_revisao: list[str]
    dados: DadosDocumento
    origens: dict[str, Origem]
    camada_texto: CamadaTexto | None
    confianca_ocr: float | None
    confianca_llm: float | None
    paginas: int
    criado_em: datetime
    atualizado_em: datetime
    correcoes: list[dict[str, Any]]
    texto: str | None = None


class Correcao(BaseModel):
    campos: dict[str, Any] = Field(
        default_factory=dict,
        description='Campos a corrigir, com caminho por ponto: {"total": "120.50", '
        '"emissor.identificador": "11.222.333/0001-81"}',
    )
    rejeitar: bool = Field(default=False, description="Marca o documento como rejeitado")
    observacao: str | None = None


def _resposta(doc: DocumentoSalvo, com_texto: bool = False) -> DocumentoResposta:
    r = doc.resultado
    return DocumentoResposta(
        id=doc.id,
        nome_arquivo=doc.nome_arquivo,
        status=r.status,
        motivos_revisao=r.motivos_revisao,
        dados=r.dados,
        origens=r.origens,
        camada_texto=r.camada_texto,
        confianca_ocr=r.confianca_ocr,
        confianca_llm=r.confianca_llm,
        paginas=r.paginas,
        criado_em=doc.criado_em,
        atualizado_em=doc.atualizado_em,
        correcoes=doc.correcoes,
        texto=r.texto if com_texto else None,
    )


def aplicar_correcao(
    resultado: ResultadoExtracao, correcao: Correcao, hoje: date | None = None
) -> ResultadoExtracao:
    """Aplica campos corrigidos à mão e revalida. Levanta ValueError se o campo não existe."""
    if correcao.rejeitar:
        return resultado.model_copy(
            update={
                "status": Status.REJEITADO,
                "motivos_revisao": [*resultado.motivos_revisao, "rejeitado na revisão manual"],
            }
        )
    bruto = resultado.dados.model_dump(mode="json")
    origens = dict(resultado.origens)
    for caminho, valor in correcao.campos.items():
        partes = caminho.split(".")
        if partes[0] not in DadosDocumento.model_fields or len(partes) > 2:
            raise ValueError(f"campo desconhecido: {caminho}")
        alvo = bruto
        if len(partes) == 2:
            if alvo.get(partes[0]) is None:
                alvo[partes[0]] = {}
            alvo = alvo[partes[0]]
            if not isinstance(alvo, dict):
                raise ValueError(f"campo não é composto: {partes[0]}")
        alvo[partes[-1]] = valor
        origens[caminho] = Origem.MANUAL
    dados = DadosDocumento.model_validate(bruto)
    motivos = validar(dados, hoje=hoje)
    return resultado.model_copy(
        update={
            "dados": dados,
            "origens": origens,
            "status": Status.REVISAO if motivos else Status.EXTRAIDO,
            "motivos_revisao": motivos,
        }
    )


COLUNAS_CSV = [
    "id",
    "nome_arquivo",
    "status",
    "tipo_documento",
    "numero",
    "emissor_nome",
    "emissor_identificador",
    "destinatario_nome",
    "destinatario_identificador",
    "data_emissao",
    "data_vencimento",
    "qtd_itens",
    "soma_impostos",
    "total",
    "moeda",
    "iban",
    "referencia",
    "motivos_revisao",
]


def _linha_csv(doc: DocumentoSalvo) -> dict[str, str]:
    d = doc.resultado.dados
    dest = d.destinatario

    def s(v: object) -> str:
        return "" if v is None else str(v)

    return {
        "id": str(doc.id),
        "nome_arquivo": doc.nome_arquivo,
        "status": doc.resultado.status.value,
        "tipo_documento": d.tipo_documento.value,
        "numero": s(d.numero),
        "emissor_nome": s(d.emissor.nome),
        "emissor_identificador": s(d.emissor.identificador),
        "destinatario_nome": s(dest.nome if dest else None),
        "destinatario_identificador": s(dest.identificador if dest else None),
        "data_emissao": s(d.data_emissao),
        "data_vencimento": s(d.data_vencimento),
        "qtd_itens": str(len(d.itens)),
        "soma_impostos": str(sum((i.valor for i in d.impostos), Decimal("0"))),
        "total": s(d.total),
        "moeda": s(d.moeda.value if d.moeda else None),
        "iban": s(d.iban),
        "referencia": s(d.referencia),
        "motivos_revisao": " | ".join(doc.resultado.motivos_revisao),
    }


def criar_app(pipeline: Pipeline, repositorio: RepositorioPort) -> FastAPI:
    app = FastAPI(
        title="Leitor de documentos contábeis",
        description="NF-e, notas, recibos, faturas e QR-bill suíço com OCR e LLM.",
        version="0.1.0",
    )
    app.state.pipeline = pipeline
    app.state.repositorio = repositorio

    def repo(request: Request) -> RepositorioPort:
        r: RepositorioPort = request.app.state.repositorio
        return r

    def buscar(request: Request, id: uuid.UUID) -> DocumentoSalvo:
        doc = repo(request).obter(id)
        if doc is None:
            raise HTTPException(404, "documento não encontrado")
        return doc

    @app.get("/saude")
    def saude() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/documentos", status_code=201)
    async def enviar(request: Request, arquivo: Annotated[UploadFile, File()]) -> DocumentoResposta:
        conteudo = await arquivo.read(TAMANHO_MAXIMO + 1)
        if len(conteudo) > TAMANHO_MAXIMO:
            raise HTTPException(413, "arquivo maior que 15 MB")
        if not conteudo:
            raise HTTPException(400, "arquivo vazio")
        p: Pipeline = request.app.state.pipeline
        resultado = p.processar(conteudo)
        doc = repo(request).salvar(
            arquivo.filename or "sem_nome",
            arquivo.content_type or "application/octet-stream",
            conteudo,
            resultado,
        )
        return _resposta(doc)

    @app.get("/documentos")
    def listar(request: Request, status: Status | None = None) -> list[DocumentoResposta]:
        return [_resposta(d) for d in repo(request).listar(status)]

    @app.get("/documentos/revisao")
    def pendentes(request: Request) -> list[DocumentoResposta]:
        return [_resposta(d) for d in repo(request).listar(Status.REVISAO)]

    @app.get("/exportar")
    def exportar(
        request: Request,
        formato: Literal["json", "csv"] = "json",
        status: Annotated[Status | None, Query()] = None,
    ) -> Response:
        docs = repo(request).listar(status)
        if formato == "json":
            corpo = [_resposta(d).model_dump(mode="json", exclude={"texto"}) for d in docs]
            return JSONResponse(corpo)
        saida = io.StringIO()
        escritor = csv.DictWriter(saida, fieldnames=COLUNAS_CSV)
        escritor.writeheader()
        for d in docs:
            escritor.writerow(_linha_csv(d))
        return Response(
            saida.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="documentos.csv"'},
        )

    @app.get("/documentos/{id}")
    def consultar(request: Request, id: uuid.UUID, texto: bool = False) -> DocumentoResposta:
        return _resposta(buscar(request, id), com_texto=texto)

    @app.get("/documentos/{id}/original")
    def original(request: Request, id: uuid.UUID) -> Response:
        doc = buscar(request, id)
        conteudo = repo(request).obter_original(id) or b""
        return Response(conteudo, media_type=doc.tipo_conteudo)

    @app.patch("/documentos/{id}")
    def corrigir(request: Request, id: uuid.UUID, correcao: Correcao) -> DocumentoResposta:
        doc = buscar(request, id)
        try:
            novo = aplicar_correcao(doc.resultado, correcao)
        except ValidationError as erro:
            raise HTTPException(422, erro.errors(include_url=False)) from erro
        except ValueError as erro:
            raise HTTPException(422, str(erro)) from erro
        registro = {
            "em": datetime.now().isoformat(),
            "campos": correcao.campos,
            "rejeitar": correcao.rejeitar,
            "observacao": correcao.observacao,
            "status_anterior": doc.resultado.status.value,
        }
        return _resposta(repo(request).atualizar(id, novo, registro))

    return app
