from pathlib import Path

import pytest

from leitor.adapters.cache_llm import (
    CotaDiariaEsgotada,
    LLMComCache,
    LLMRegistrandoFalhas,
    chave_cache,
    falha_transitoria,
)
from leitor.adapters.falsos import LLMFalso
from leitor.domain.llm_schema import ExtracaoLLM


class ErroAPI(Exception):
    def __init__(self, code: int, mensagem: str = "") -> None:
        super().__init__(mensagem)
        self.code = code


def test_cache_evita_segunda_chamada(tmp_path: Path) -> None:
    falso = LLMFalso(resposta=ExtracaoLLM(numero="42", confianca=0.9))
    cache = LLMComCache(falso, tmp_path, "modelo-x", "1")
    assert cache.extrair("texto A").numero == "42"
    assert cache.extrair("texto A").numero == "42"
    assert falso.textos == ["texto A"]
    assert (cache.acertos, cache.faltas) == (1, 1)


def test_chave_muda_com_texto_modelo_e_prompt() -> None:
    base = chave_cache("m", "1", "t")
    assert base != chave_cache("m", "1", "t2")
    assert base != chave_cache("m2", "1", "t")
    assert base != chave_cache("m", "2", "t")


def test_falha_nao_entra_no_cache(tmp_path: Path) -> None:
    falso = LLMFalso(erro=ErroAPI(429, "quota"))
    cache = LLMComCache(falso, tmp_path, "m", "1")
    with pytest.raises(ErroAPI):
        cache.extrair("t")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("erro", "transitoria"),
    [
        (ErroAPI(429), True),
        (ErroAPI(503), True),
        (ErroAPI(400), False),
        (ConnectionError(), True),
        (TimeoutError(), True),
        (ValueError("json ruim"), False),
    ],
)
def test_classificacao_de_falhas(erro: Exception, transitoria: bool) -> None:
    assert falha_transitoria(erro) is transitoria


def test_cota_diaria_para_de_chamar_a_api() -> None:
    falso = LLMFalso(erro=ErroAPI(429, "GenerateRequestsPerDayPerProjectPerModel-FreeTier"))
    registrador = LLMRegistrandoFalhas(falso)
    with pytest.raises(ErroAPI):
        registrador.extrair("a")
    with pytest.raises(CotaDiariaEsgotada):
        registrador.extrair("b")
    assert falso.textos == ["a"]  # a segunda nem foi à rede
    assert len(registrador.falhas) == 2


def test_erro_nao_transitorio_nao_e_registrado() -> None:
    registrador = LLMRegistrandoFalhas(LLMFalso(erro=ErroAPI(400, "pedido inválido")))
    with pytest.raises(ErroAPI):
        registrador.extrair("a")
    assert registrador.falhas == []
    assert registrador.erros == ["ErroAPI: pedido inválido"]
