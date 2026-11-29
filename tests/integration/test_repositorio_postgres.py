"""PostgreSQL real via Testcontainers, com as migrações do Alembic."""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from testcontainers.community.postgres import PostgresContainer

from leitor.adapters.db.repositorio import RepositorioSQL
from leitor.adapters.falsos import LLMFalso
from leitor.api.app import criar_app
from leitor.domain.models import Origem, Status
from tests.unit.test_pipeline import NFE, PDF_FALSO, extracao_ok, montar

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def url() -> Iterator[str]:
    with PostgresContainer("postgres:17-alpine", driver="psycopg") as pg:
        url = pg.get_connection_url()
        cfg = AlembicConfig("alembic.ini")
        cfg.attributes["url"] = url
        command.upgrade(cfg, "head")
        yield url


def test_salvar_obter_listar_atualizar(url: str) -> None:
    repo = RepositorioSQL.de_url(url)
    pipeline, _ = montar()
    resultado = pipeline.processar(NFE)
    salvo = repo.salvar("nfe.xml", "application/xml", NFE, resultado)

    lido = repo.obter(salvo.id)
    assert lido is not None
    assert lido.resultado.dados.total == Decimal("15.00")
    assert lido.resultado.origens["total"] == Origem.XML
    assert repo.obter_original(salvo.id) == NFE
    assert salvo.id in {d.id for d in repo.listar(Status.EXTRAIDO)}

    novo = resultado.model_copy(update={"status": Status.REJEITADO})
    atualizado = repo.atualizar(salvo.id, novo, {"rejeitar": True})
    assert atualizado.resultado.status == Status.REJEITADO
    assert atualizado.correcoes == [{"rejeitar": True}]


def test_fluxo_http_com_banco_real(url: str) -> None:
    pipeline, _ = montar(llm=LLMFalso(resposta=extracao_ok(total="R$ 1.100,00")))
    c = TestClient(criar_app(pipeline, RepositorioSQL.de_url(url)))
    r = c.post("/documentos", files={"arquivo": ("f.pdf", PDF_FALSO, "application/pdf")})
    doc = r.json()
    assert doc["status"] == "revisao"
    assert doc["id"] in [d["id"] for d in c.get("/documentos/revisao").json()]
    r = c.patch(f"/documentos/{doc['id']}", json={"campos": {"total": "1000.00"}})
    assert r.json()["status"] == "extraido"
    assert "f.pdf" in c.get("/exportar", params={"formato": "csv"}).text


def test_downgrade_e_upgrade(url: str) -> None:
    cfg = AlembicConfig("alembic.ini")
    cfg.attributes["url"] = url
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
