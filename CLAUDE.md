# Regras do projeto (para pessoas e agentes de código)

## O que é
API em FastAPI que lê documentos contábeis (NF-e XML, notas/recibos/faturas em PDF ou imagem,
faturas suíças com QR-bill), extrai os dados em camadas (XML → texto do PDF → OCR → QR → LLM),
valida de forma determinística e guarda tudo no PostgreSQL.

## Regras de domínio (não negociáveis)
- O LLM só **transcreve**. Ele devolve strings como estão no documento. Nunca peça ao LLM para
  somar, converter, arredondar ou corrigir valores.
- Valores monetários são `Decimal`. Nunca `float` em dinheiro.
- Conversão de string para número/data fica em `src/leitor/domain/normalizacao.py`.
- Regras de consistência ficam em `src/leitor/domain/validacao.py`. Validação aponta o problema e
  manda para revisão; nunca altera o valor.
- Todo campo preenchido registra a origem (`xml`, `texto`, `ocr`, `llm`, `qr`, `manual`).
- Dados de teste e de avaliação são **fictícios**. Nada de CNPJ, CPF, IBAN ou nome real.
- Nenhum número de acurácia, tempo ou custo entra no README sem ter saído de uma execução real
  (`eval/resultado.md`).

## Arquitetura
- `src/leitor/domain`: modelos Pydantic v2, normalização e validação. Sem I/O.
- `src/leitor/ports.py`: interfaces (OCR, LLM, leitor de QR, renderizador de PDF, repositório).
- `src/leitor/adapters`: implementações reais (Tesseract, Gemini, OpenCV, pdfplumber, pdf2image,
  SQLAlchemy) e falsas (para testes).
- `src/leitor/extraction`: parsers determinísticos (NF-e, Swiss QR) e o pipeline em camadas.
- `src/leitor/api`: FastAPI. Só traduz HTTP para chamadas do pipeline e do repositório.
- Dependências apontam para dentro: `domain` não importa nada de `adapters` nem de `api`.

## Comandos
```bash
uv sync                                  # dependências
uv run ruff check . && uv run ruff format --check .
uv run mypy                              # strict
uv run pytest                            # unitários: sem rede, sem chave, sem Tesseract
uv run pytest -m integration             # PostgreSQL real via Testcontainers (precisa de Docker)
docker compose run --rm api pytest -m tesseract   # Tesseract e poppler de verdade
docker compose run --rm api python -m eval.avaliar  # avaliação, grava eval/resultado.md
```
Tesseract e poppler **só existem dentro do container**. Não instale nada na máquina.

## Como trabalhar
- Antes de dizer que terminou: ruff, mypy e pytest passando. Cole a saída se for perguntado.
- Teste primeiro para regras de domínio (validação, normalização, parsers).
- Commits pequenos em Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `chore:`, `ci:`),
  sem linha de coautoria.
- Tarefas paralelas em git worktrees (`git worktree add ../leitor-<tarefa> -b <tarefa>`), uma
  tarefa por worktree, sem editar arquivos fora do escopo combinado. A integração na `main` é feita
  depois de revisão do diff.
- Decisões de projeto vão para `docs/decisoes.md` (uma linha de contexto, a decisão e o porquê).
