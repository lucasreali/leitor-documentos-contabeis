"""Decoradores da porta do LLM: cache em disco e registro de falhas transitórias.

O cache guarda a resposta pelo hash do texto enviado (mais modelo e versão do prompt), para que
rodar a avaliação de novo não gaste cota. Só respostas bem-sucedidas entram no cache.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from leitor.domain.llm_schema import ExtracaoLLM
from leitor.ports import LLMPort


def chave_cache(modelo: str, versao_prompt: str, texto: str) -> str:
    bruto = f"{modelo}\n{versao_prompt}\n{texto}".encode()
    return hashlib.sha256(bruto).hexdigest()


@dataclass
class LLMComCache:
    interno: LLMPort
    pasta: Path
    modelo: str
    versao_prompt: str
    acertos: int = 0
    faltas: int = 0

    def extrair(self, texto: str) -> ExtracaoLLM:
        arquivo = self.pasta / f"{chave_cache(self.modelo, self.versao_prompt, texto)}.json"
        if arquivo.exists():
            self.acertos += 1
            dados = json.loads(arquivo.read_text(encoding="utf-8"))
            return ExtracaoLLM.model_validate(dados["resposta"])
        self.faltas += 1
        resposta = self.interno.extrair(texto)
        self.pasta.mkdir(parents=True, exist_ok=True)
        arquivo.write_text(
            json.dumps(
                {
                    "modelo": self.modelo,
                    "versao_prompt": self.versao_prompt,
                    "resposta": resposta.model_dump(mode="json"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return resposta


class CotaDiariaEsgotada(RuntimeError):
    """A cota diária acabou: chamadas seguintes falham na hora, sem ir à rede."""


def falha_transitoria(erro: BaseException) -> bool:
    """429, 5xx, timeout e erro de rede: não dizem nada sobre a qualidade da extração."""
    if isinstance(erro, CotaDiariaEsgotada | ConnectionError | TimeoutError):
        return True
    codigo = getattr(erro, "code", None)
    if isinstance(codigo, int) and (codigo == 429 or codigo >= 500):
        return True
    nome = type(erro).__module__ + "." + type(erro).__name__
    return nome.startswith("httpx.") or nome.startswith("httpcore.")


def cota_diaria(erro: BaseException) -> bool:
    return getattr(erro, "code", None) == 429 and "PerDay" in str(erro)


@dataclass
class LLMRegistrandoFalhas:
    """Guarda a última falha transitória e para de chamar a API quando a cota do dia acaba."""

    interno: LLMPort
    falhas: list[str] = field(default_factory=list)  # transitórias: documento não avaliado
    erros: list[str] = field(default_factory=list)  # não transitórias: modelo errado, 4xx...
    esgotada: bool = False

    def extrair(self, texto: str) -> ExtracaoLLM:
        if self.esgotada:
            erro: BaseException = CotaDiariaEsgotada("cota diária do LLM esgotada nesta execução")
            self.falhas.append(str(erro))
            raise erro
        try:
            return self.interno.extrair(texto)
        except Exception as e:
            if cota_diaria(e):
                self.esgotada = True
            resumo = f"{type(e).__name__}: {str(e)[:160]}"
            if falha_transitoria(e):
                self.falhas.append(resumo)
            else:
                self.erros.append(resumo)
            raise
