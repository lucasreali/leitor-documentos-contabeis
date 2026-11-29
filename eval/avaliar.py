"""Avaliação do pipeline no conjunto fictício.

Uso (dentro do container, onde há Tesseract e poppler):
    docker compose run --rm --no-deps api python -m eval.avaliar [--llm heuristico|gemini]

Mede a acurácia por campo e por categoria de documento, o tempo por página e o
roteamento para revisão. Grava eval/resultado.md e eval/resultado.json.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from leitor.adapters.cache_llm import LLMComCache, LLMRegistrandoFalhas
from leitor.config import Config, construir_pipeline
from leitor.domain.models import DadosDocumento, Status

RAIZ = Path(__file__).parent
HOJE = date(2026, 11, 29)  # data fixa: as validações de "data no futuro" ficam reproduzíveis

CAMPOS = [
    "tipo_documento",
    "numero",
    "emissor.nome",
    "emissor.identificador",
    "destinatario.nome",
    "destinatario.identificador",
    "data_emissao",
    "data_vencimento",
    "itens",
    "impostos",
    "total",
    "moeda",
    "iban",
    "referencia",
]


def _valor(dados: DadosDocumento, campo: str) -> Any:
    if "." in campo:
        parte, sub = campo.split(".")
        p = getattr(dados, parte)
        return getattr(p, sub) if p is not None else None
    return getattr(dados, campo)


def _norm(v: Any) -> Any:
    if isinstance(v, str):
        return " ".join(v.casefold().split())
    if hasattr(v, "value"):
        return v.value
    return v


def igual(campo: str, esperado: Any, obtido: Any) -> bool:
    if campo == "itens":
        return len(esperado) == len(obtido) and all(
            (_norm(e.descricao), e.quantidade, e.valor_unitario, e.valor_total)
            == (_norm(o.descricao), o.quantidade, o.valor_unitario, o.valor_total)
            for e, o in zip(esperado, obtido, strict=True)
        )
    if campo == "impostos":
        return sorted((i.tipo.upper(), i.valor) for i in esperado) == sorted(
            (i.tipo.upper(), i.valor) for i in obtido
        )
    return bool(_norm(esperado) == _norm(obtido))


def _vazio(v: Any) -> bool:
    return v is None or v == []


@dataclass
class Linha:
    id: str
    arquivo: str
    categoria: str
    espera_revisao: bool
    status: str
    paginas: int
    segundos: float
    camada: str | None
    motivo_esperado: str | None = None
    nao_avaliado: str | None = None  # falha transitória do LLM (429, rede): fica fora das contas
    erro_llm: str | None = None  # falha não transitória do LLM: conta como erro e falha a execução
    do_cache: bool = False  # resposta do LLM veio do cache: o tempo não inclui o LLM
    acertos: dict[str, bool] = field(default_factory=dict)
    motivos: list[str] = field(default_factory=list)


def avaliar(llm: str) -> tuple[list[Linha], Config]:
    config = Config(llm=llm)
    pipeline = construir_pipeline(config)
    pipeline.hoje = HOJE
    registrador = LLMRegistrandoFalhas(pipeline.llm)
    cache: LLMComCache | None = None
    if config.modo_llm() == "gemini":
        from leitor.adapters.gemini import VERSAO_PROMPT

        cache = LLMComCache(registrador, RAIZ / "cache_llm", config.gemini_model, VERSAO_PROMPT)
        pipeline.llm = cache
    else:
        pipeline.llm = registrador
    linhas: list[Linha] = []
    for caminho in sorted((RAIZ / "gabarito").glob("*.json")):
        gabarito = json.loads(caminho.read_text(encoding="utf-8"))
        esperado = DadosDocumento.model_validate(gabarito["dados"])
        conteudo = (RAIZ / "documentos" / gabarito["arquivo"]).read_bytes()
        registrador.falhas.clear()
        registrador.erros.clear()
        acertos_cache_antes = cache.acertos if cache else 0
        inicio = time.perf_counter()
        r = pipeline.processar(conteudo)
        segundos = time.perf_counter() - inicio
        linha = Linha(
            id=caminho.stem,
            arquivo=gabarito["arquivo"],
            categoria=gabarito["categoria"],
            espera_revisao=gabarito["espera_revisao"],
            status=r.status.value,
            paginas=r.paginas,
            segundos=segundos,
            camada=r.camada_texto.value if r.camada_texto else None,
            motivos=r.motivos_revisao,
            motivo_esperado=gabarito.get("motivo_revisao"),
            nao_avaliado=registrador.falhas[-1] if registrador.falhas else None,
            erro_llm=registrador.erros[-1] if registrador.erros else None,
            do_cache=bool(cache and cache.acertos > acertos_cache_antes),
        )
        for c in CAMPOS:
            e, o = _valor(esperado, c), _valor(r.dados, c)
            if _vazio(e) and _vazio(o):
                continue  # campo que não existe no documento e não foi inventado
            linha.acertos[c] = igual(c, e, o)
        linhas.append(linha)
        situacao = "NÃO AVALIADO" if linha.nao_avaliado else linha.status
        print(
            f"{linha.id} {linha.arquivo:38} {situacao:12} {segundos:6.2f}s "
            f"{sum(linha.acertos.values())}/{len(linha.acertos)} campos"
            f"{' (cache)' if linha.do_cache else ''}"
        )
    return linhas, config


def _detectou(linha: Linha) -> bool:
    """O erro proposital só conta como detectado se o motivo certo aparece."""
    esperado = (linha.motivo_esperado or "").lower()
    if "cpf" in esperado or "cnpj" in esperado:
        chave = "identificador do emissor inválido"
    elif "soma" in esperado:
        chave = "soma dos itens"
    else:
        return linha.status != Status.EXTRAIDO.value
    return any(chave in m for m in linha.motivos)


def _pct(acertos: int, total: int) -> str:
    return f"{100 * acertos / total:.1f}% ({acertos}/{total})" if total else "n/a"


def relatorio(todas: list[Linha], config: Config) -> str:
    modo = config.modo_llm()
    linhas = [linha for linha in todas if not linha.nao_avaliado]
    nao_avaliadas = [linha for linha in todas if linha.nao_avaliado]
    descricao_llm = (
        f"Gemini (`{config.gemini_model}`)"
        if modo == "gemini"
        else "LLM falso: extrator por regras (`LLMHeuristico`), sem chamada de rede"
    )
    out = [
        "# Resultado da avaliação",
        "",
        f"- Execução: {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}",
        f"- LLM: {descricao_llm}",
        f"- Ambiente: container Docker, Python {platform.python_version()}, "
        f"{platform.machine()}, {os.cpu_count()} CPUs visíveis",
        f"- Documentos: {len(todas)} fictícios (`eval/documentos`), gabarito em `eval/gabarito`",
        f"- **Documentos avaliados de fato: {len(linhas)} de {len(todas)}**",
        "",
    ]
    if nao_avaliadas:
        out += [
            f"> **Avaliação incompleta.** {len(nao_avaliadas)} documento(s) não foram avaliados",
            "> por falha transitória do LLM (cota, rede ou erro 5xx) e ficaram fora de todas",
            "> as contas abaixo. Rode de novo quando a cota renovar: as respostas já obtidas",
            "> estão em cache.",
            "",
        ]
    if modo != "gemini":
        out += [
            "> Avaliação com o LLM **falso**. O extrator por regras foi escrito olhando os modelos",
            "> destes documentos, então os números da camada de texto são otimistas e não medem um",
            "> LLM. A avaliação com o Gemini de verdade está pendente",
            "> (precisa de `GEMINI_API_KEY`).",
            "",
        ]

    total_campos = sum(len(linha.acertos) for linha in linhas)
    total_acertos = sum(sum(linha.acertos.values()) for linha in linhas)
    out += ["## Resumo", "", f"- Acurácia geral por campo: {_pct(total_acertos, total_campos)}"]
    docs_perfeitos = sum(all(linha.acertos.values()) for linha in linhas)
    out.append(f"- Documentos com todos os campos corretos: {_pct(docs_perfeitos, len(linhas))}")
    revisao = [linha for linha in linhas if linha.status == Status.REVISAO.value]
    rejeitados = [linha for linha in linhas if linha.status == Status.REJEITADO.value]
    out.append(
        f"- Foram para revisão: {len(revisao)} de {len(linhas)}; rejeitados: {len(rejeitados)}"
    )
    esperados = [linha for linha in linhas if linha.espera_revisao]
    pegos = [linha for linha in esperados if _detectou(linha)]
    out.append(
        f"- Erros intencionais detectados pelo motivo certo: {len(pegos)} de {len(esperados)}"
    )
    falsos = [
        linha
        for linha in linhas
        if not linha.espera_revisao and linha.status != Status.EXTRAIDO.value
    ]
    out.append(
        f"- Documentos corretos mandados para revisão sem precisar: {len(falsos)} de "
        f"{len(linhas) - len(esperados)}"
    )
    erros_silenciosos = [
        linha
        for linha in linhas
        if linha.status == Status.EXTRAIDO.value and not all(linha.acertos.values())
    ]
    out.append(f"- Aprovados automaticamente com algum campo errado: {len(erros_silenciosos)}")
    medidos = [linha for linha in linhas if not linha.do_cache]
    por_pagina = [linha.segundos / max(linha.paginas, 1) for linha in medidos]
    if por_pagina:
        out.append(
            f"- Tempo por página ({len(medidos)} documentos sem cache): mediana "
            f"{statistics.median(por_pagina):.2f}s, máximo {max(por_pagina):.2f}s"
        )
    em_cache = len(linhas) - len(medidos)
    if em_cache:
        out.append(
            f"- Respostas do LLM vindas do cache: {em_cache} (tempo desses fica fora da mediana)"
        )
    out.append("")

    out += [
        "## Por categoria",
        "",
        "| Categoria | Docs | Acurácia por campo | Docs 100% | Revisão | Tempo médio/página |",
        "|---|---|---|---|---|---|",
    ]
    grupos: dict[str, list[Linha]] = defaultdict(list)
    for linha in linhas:
        grupos[linha.categoria].append(linha)
    for cat, ls in grupos.items():
        a = sum(sum(x.acertos.values()) for x in ls)
        t = sum(len(x.acertos) for x in ls)
        perfeitos = sum(all(x.acertos.values()) for x in ls)
        rev = sum(x.status != Status.EXTRAIDO.value for x in ls)
        tempos = [x.segundos / max(x.paginas, 1) for x in ls if not x.do_cache]
        tempo = f"{statistics.mean(tempos):.2f}s" if tempos else "cache"
        out.append(
            f"| {cat} | {len(ls)} | {_pct(a, t)} | {perfeitos}/{len(ls)} | {rev} | {tempo} |"
        )
    out.append("")

    out += ["## Por campo", "", "| Campo | Acurácia |", "|---|---|"]
    for c in CAMPOS:
        vals = [linha.acertos[c] for linha in linhas if c in linha.acertos]
        out.append(f"| {c} | {_pct(sum(vals), len(vals))} |")
    out.append("")

    out += [
        "## Por documento",
        "",
        "| Doc | Arquivo | Camada | Status | Esperava revisão | Campos | Errados | Tempo |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for linha in todas:
        if linha.nao_avaliado:
            out.append(
                f"| {linha.id} | {linha.arquivo} | {linha.camada or '-'} | não avaliado | "
                f"{'sim' if linha.espera_revisao else 'não'} | - | - | - |"
            )
            continue
        errados = ", ".join(c for c, ok in linha.acertos.items() if not ok) or "-"
        tempo = "cache" if linha.do_cache else f"{linha.segundos:.2f}s"
        out.append(
            f"| {linha.id} | {linha.arquivo} | {linha.camada or '-'} | {linha.status} | "
            f"{'sim' if linha.espera_revisao else 'não'} | "
            f"{sum(linha.acertos.values())}/{len(linha.acertos)} | {errados} | {tempo} |"
        )
    out.append("")
    if nao_avaliadas:
        out += ["## Não avaliados", ""]
        out += [f"- **{x.id}** ({x.arquivo}): {x.nao_avaliado}" for x in nao_avaliadas]
        out.append("")
    out += ["## Motivos de revisão", ""]
    for linha in linhas:
        if linha.motivos:
            out.append(f"- **{linha.id}** ({linha.arquivo}): " + "; ".join(linha.motivos))
    out.append("")
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", default="auto", choices=["auto", "gemini", "heuristico"])
    parser.add_argument("--saida", default=str(RAIZ / "resultado.md"))
    parser.add_argument(
        "--exigir-completa",
        action="store_true",
        help="sai com código 2 se algum documento ficar sem avaliação",
    )
    args = parser.parse_args()
    linhas, config = avaliar(args.llm)
    saida = Path(args.saida)
    saida.write_text(relatorio(linhas, config), encoding="utf-8")
    bruto = [{**linha.__dict__, "segundos": round(linha.segundos, 3)} for linha in linhas]
    saida.with_suffix(".json").write_text(
        json.dumps(
            {"llm": config.modo_llm(), "documentos": bruto},
            ensure_ascii=False,
            indent=2,
            default=lambda o: str(o) if isinstance(o, Decimal) else o,
        ),
        encoding="utf-8",
    )
    print(f"gravado em {saida}")
    com_erro = [linha.id for linha in linhas if linha.erro_llm]
    if com_erro:
        print(f"falha não transitória do LLM (configuração?) em: {', '.join(com_erro)}")
        if args.exigir_completa:
            raise SystemExit(3)
    faltando = [linha.id for linha in linhas if linha.nao_avaliado]
    if faltando:
        print(f"não avaliados: {', '.join(faltando)}")
        if args.exigir_completa:
            raise SystemExit(2)


if __name__ == "__main__":
    main()
