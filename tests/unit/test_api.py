import csv
import io

from fastapi.testclient import TestClient

from leitor.adapters.falsos import LLMFalso, RepositorioMemoria
from leitor.api.app import criar_app
from tests.unit.test_pipeline import NFE, PDF_FALSO, extracao_ok, montar


def cliente(total: str = "R$ 1.000,00") -> TestClient:
    pipeline, _ = montar(llm=LLMFalso(resposta=extracao_ok(total=total)))
    return TestClient(criar_app(pipeline, RepositorioMemoria()))


def enviar(c: TestClient, conteudo: bytes, nome: str = "doc.pdf") -> dict[str, object]:
    r = c.post("/documentos", files={"arquivo": (nome, conteudo, "application/pdf")})
    assert r.status_code == 201, r.text
    corpo: dict[str, object] = r.json()
    return corpo


def test_envio_e_consulta() -> None:
    c = cliente()
    doc = enviar(c, NFE, "nfe.xml")
    assert doc["status"] == "extraido"
    r = c.get(f"/documentos/{doc['id']}", params={"texto": True})
    assert r.status_code == 200
    assert r.json()["dados"]["numero"] == "42"
    assert "infNFe" in r.json()["texto"]
    assert c.get(f"/documentos/{doc['id']}/original").content == NFE


def test_documento_inexistente() -> None:
    assert cliente().get("/documentos/00000000-0000-0000-0000-000000000000").status_code == 404


def test_arquivo_vazio() -> None:
    r = cliente().post("/documentos", files={"arquivo": ("x.pdf", b"", "application/pdf")})
    assert r.status_code == 400


def test_revisao_e_correcao_manual() -> None:
    c = cliente(total="R$ 1.100,00")
    doc = enviar(c, PDF_FALSO)
    assert doc["status"] == "revisao"
    pendentes = c.get("/documentos/revisao").json()
    assert [p["id"] for p in pendentes] == [doc["id"]]

    r = c.patch(
        f"/documentos/{doc['id']}",
        json={"campos": {"total": "1000.00"}, "observacao": "conferido no papel"},
    )
    assert r.status_code == 200, r.text
    corrigido = r.json()
    assert corrigido["status"] == "extraido"
    assert corrigido["origens"]["total"] == "manual"
    assert corrigido["correcoes"][0]["status_anterior"] == "revisao"
    assert c.get("/documentos/revisao").json() == []


def test_correcao_de_campo_aninhado_e_invalido() -> None:
    c = cliente()
    doc = enviar(c, PDF_FALSO)
    r = c.patch(
        f"/documentos/{doc['id']}", json={"campos": {"emissor.identificador": "11.222.333/0001-82"}}
    )
    assert r.json()["status"] == "revisao"
    assert c.patch(f"/documentos/{doc['id']}", json={"campos": {"xpto": 1}}).status_code == 422
    assert c.patch(f"/documentos/{doc['id']}", json={"campos": {"total": "abc"}}).status_code == 422


def test_rejeitar() -> None:
    c = cliente()
    doc = enviar(c, PDF_FALSO)
    r = c.patch(f"/documentos/{doc['id']}", json={"rejeitar": True})
    assert r.json()["status"] == "rejeitado"


def test_exportar_json_e_csv() -> None:
    c = cliente()
    enviar(c, NFE, "nfe.xml")
    enviar(c, PDF_FALSO)
    js = c.get("/exportar", params={"formato": "json"}).json()
    assert len(js) == 2
    r = c.get("/exportar", params={"formato": "csv", "status": "extraido"})
    assert r.headers["content-type"].startswith("text/csv")
    linhas = list(csv.DictReader(io.StringIO(r.text)))
    assert {linha["nome_arquivo"] for linha in linhas} == {"nfe.xml", "doc.pdf"}
    assert {linha["total"] for linha in linhas} == {"15.00", "1000.00"}
