"""Repositório PostgreSQL com SQLAlchemy 2."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    DateTime,
    Engine,
    Float,
    Integer,
    LargeBinary,
    String,
    Text,
    create_engine,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from leitor.domain.models import DadosDocumento, ResultadoExtracao, Status
from leitor.ports import DocumentoSalvo


class Base(DeclarativeBase):
    pass


class DocumentoORM(Base):
    __tablename__ = "documentos"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    nome_arquivo: Mapped[str] = mapped_column(String(255))
    tipo_conteudo: Mapped[str] = mapped_column(String(100))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    original: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    texto_extraido: Mapped[str] = mapped_column(Text, default="")
    camada_texto: Mapped[str | None] = mapped_column(String(10))
    dados: Mapped[dict[str, Any]] = mapped_column(JSONB)
    origens: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), index=True)
    motivos_revisao: Mapped[list[str]] = mapped_column(JSONB, default=list)
    confianca_ocr: Mapped[float | None] = mapped_column(Float)
    confianca_llm: Mapped[float | None] = mapped_column(Float)
    paginas: Mapped[int] = mapped_column(Integer, default=1)
    correcoes: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def _preencher(orm: DocumentoORM, r: ResultadoExtracao) -> None:
    orm.texto_extraido = r.texto
    orm.camada_texto = r.camada_texto.value if r.camada_texto else None
    orm.dados = r.dados.model_dump(mode="json")
    orm.origens = {k: v.value for k, v in r.origens.items()}
    orm.status = r.status.value
    orm.motivos_revisao = list(r.motivos_revisao)
    orm.confianca_ocr = r.confianca_ocr
    orm.confianca_llm = r.confianca_llm
    orm.paginas = r.paginas


def _para_dominio(orm: DocumentoORM) -> DocumentoSalvo:
    resultado = ResultadoExtracao.model_validate(
        {
            "dados": DadosDocumento.model_validate(orm.dados),
            "origens": orm.origens,
            "camada_texto": orm.camada_texto,
            "texto": orm.texto_extraido,
            "status": orm.status,
            "motivos_revisao": orm.motivos_revisao,
            "confianca_ocr": orm.confianca_ocr,
            "confianca_llm": orm.confianca_llm,
            "paginas": orm.paginas,
        }
    )
    return DocumentoSalvo(
        id=orm.id,
        nome_arquivo=orm.nome_arquivo,
        tipo_conteudo=orm.tipo_conteudo,
        sha256=orm.sha256,
        resultado=resultado,
        criado_em=orm.criado_em,
        atualizado_em=orm.atualizado_em,
        correcoes=list(orm.correcoes),
    )


class RepositorioSQL:
    def __init__(self, engine: Engine) -> None:
        self._sessoes = sessionmaker(engine, expire_on_commit=False)

    @classmethod
    def de_url(cls, url: str) -> RepositorioSQL:
        return cls(create_engine(url, pool_pre_ping=True))

    def _sessao(self) -> Session:
        return self._sessoes()

    def salvar(
        self, nome_arquivo: str, tipo_conteudo: str, conteudo: bytes, resultado: ResultadoExtracao
    ) -> DocumentoSalvo:
        agora = datetime.now(UTC)
        orm = DocumentoORM(
            id=uuid.uuid4(),
            nome_arquivo=nome_arquivo,
            tipo_conteudo=tipo_conteudo,
            sha256=hashlib.sha256(conteudo).hexdigest(),
            original=conteudo,
            correcoes=[],
            criado_em=agora,
            atualizado_em=agora,
        )
        _preencher(orm, resultado)
        with self._sessao() as s, s.begin():
            s.add(orm)
        return _para_dominio(orm)

    def obter(self, id: uuid.UUID) -> DocumentoSalvo | None:
        with self._sessao() as s:
            orm = s.get(DocumentoORM, id)
            return _para_dominio(orm) if orm else None

    def obter_original(self, id: uuid.UUID) -> bytes | None:
        with self._sessao() as s:
            return s.scalar(select(DocumentoORM.original).where(DocumentoORM.id == id))

    def listar(self, status: Status | None = None) -> list[DocumentoSalvo]:
        consulta = select(DocumentoORM).order_by(DocumentoORM.criado_em)
        if status is not None:
            consulta = consulta.where(DocumentoORM.status == status.value)
        with self._sessao() as s:
            return [_para_dominio(o) for o in s.scalars(consulta)]

    def atualizar(
        self, id: uuid.UUID, resultado: ResultadoExtracao, correcao: dict[str, Any]
    ) -> DocumentoSalvo:
        with self._sessao() as s, s.begin():
            orm = s.get(DocumentoORM, id, with_for_update=True)
            if orm is None:
                raise KeyError(id)
            _preencher(orm, resultado)
            orm.correcoes = [*orm.correcoes, correcao]
            orm.atualizado_em = datetime.now(UTC)
        return _para_dominio(orm)
