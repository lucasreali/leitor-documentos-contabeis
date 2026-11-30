# Leitor de documentos contábeis (OCR + LLM)

API em Python que recebe documentos contábeis do Brasil e da Suíça (NF-e em XML, notas fiscais,
recibos e faturas em PDF ou foto, e faturas suíças com QR-bill), extrai os dados em camadas
(parser de XML, texto do PDF, OCR, QR code e LLM), valida tudo com regras determinísticas e
guarda o original, o texto, o JSON final e a origem de cada campo no PostgreSQL. O que não passa
nas validações vai para uma fila de revisão humana com o motivo.

## O problema

Um escritório de contabilidade recebe a mesma informação em formatos muito diferentes: XML
estruturado da NF-e, PDF gerado por sistema, PDF escaneado torto, foto de recibo, fatura suíça
em alemão ou francês com QR-bill. Ler tudo com um LLM é caro e arriscado: o modelo pode
"corrigir" um total ou inventar um CNPJ. Este projeto lê cada documento pela camada mais barata
que resolve e usa o LLM só para transcrever texto. Toda conta e toda conferência são feitas por
código.

## Arquitetura

```mermaid
flowchart TD
    U[POST /documentos] --> D{formato}
    D -->|XML| X[Parser NF-e 4.00<br/>lxml seguro]
    D -->|PDF| T{tem texto<br/>embutido?}
    D -->|JPG/PNG| R[Pré-processamento<br/>cinza, Otsu, inclinação]
    T -->|sim| P[pdfplumber]
    T -->|não| G[pdf2image + poppler] --> R
    R --> O[Tesseract<br/>por+deu+fra+eng]
    P -->|marcas de QR-bill| G2[pdf2image] --> Q
    R --> Q[QR OpenCV<br/>Swiss QR Code 0200]
    P --> L[LLM: só transcreve<br/>Gemini response_schema]
    O --> L
    L --> N[Normalização determinística<br/>valores, datas, CNPJ/UID, IBAN]
    Q -->|prioridade| N
    X --> V
    N --> V[Validações<br/>DV CNPJ/CPF/UID, IBAN mod 97,<br/>soma dos itens, datas, moeda]
    V --> S{motivos?}
    S -->|não| E[(extraido)]
    S -->|sim| RV[(revisao + motivo)]
    D -->|outro| RJ[(rejeitado)]
    E & RV & RJ --> DB[(PostgreSQL<br/>original, texto, JSON,<br/>origem por campo, status)]
```

Portas e adapters (`src/leitor/ports.py`): OCR, LLM, leitor de QR, renderizador de PDF, texto
de PDF e repositório são interfaces. Cada uma tem a implementação real (Tesseract, Gemini,
OpenCV, pdf2image, pdfplumber, SQLAlchemy) e uma falsa (`src/leitor/adapters/falsos.py`) para os
testes rodarem sem rede, sem chave e sem Tesseract.

```
src/leitor/
  domain/       modelos Pydantic v2, normalização e validação (sem I/O)
  extraction/   parser de NF-e, parser de Swiss QR, pré-processamento e pipeline
  adapters/     Tesseract, Gemini, OpenCV, pdf, SQLAlchemy, LLM por regras e falsos
  api/          FastAPI
migrations/     Alembic
eval/           20 documentos fictícios, gabaritos, gerador e avaliação
```

### Origem de cada campo

Todo campo preenchido registra de onde veio: `xml` (NF-e), `qr` (QR-bill), `llm` (transcrição
do texto), `texto` ou `ocr` (achado por regex direto no texto) e `manual` (corrigido na
revisão). O documento também guarda a camada do texto (`texto`, `ocr` ou `xml`).

## Como rodar

Precisa só de Docker. Tesseract e poppler ficam dentro da imagem.

```bash
docker compose up --build
```

Isso sobe o PostgreSQL, aplica as migrações, sobe a API em `http://localhost:8000` (Swagger em
`/docs`) e roda o serviço `demo`, que envia três documentos de exemplo (uma NF-e XML, uma fatura
suíça escaneada e uma fatura com QR-bill) e imprime o resultado. Para usar o Gemini:

```bash
GEMINI_API_KEY=... docker compose up --build
```

Sem a chave, a API usa o extrator por regras no lugar do LLM (ver Limitações).

### Endpoints

| Método | Caminho | O que faz |
|---|---|---|
| POST | `/documentos` | envia um arquivo (multipart, campo `arquivo`) e devolve o resultado |
| GET | `/documentos/{id}` | status, dados, origens e motivos (`?texto=true` inclui o texto extraído) |
| GET | `/documentos/{id}/original` | o arquivo original |
| GET | `/documentos?status=` | lista, com filtro opcional por status |
| GET | `/documentos/revisao` | pendentes de revisão |
| PATCH | `/documentos/{id}` | corrige campos (`{"campos": {"total": "120.50"}}`) ou rejeita (`{"rejeitar": true}`) |
| GET | `/exportar?formato=json\|csv&status=` | exporta em JSON ou CSV |

```bash
curl -F arquivo=@eval/documentos/17_qrbill_rechnung_chf.pdf localhost:8000/documentos
```

### Desenvolvimento

```bash
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy   # mypy strict
uv run pytest                                      # unitários, sem rede e sem Tesseract
uv run pytest -m integration                       # PostgreSQL real via Testcontainers
docker compose run --rm --no-deps api pytest -m tesseract           # Tesseract real
docker compose run --rm --no-deps api python -m eval.avaliar        # avaliação
uv run python -m eval.gerar_documentos             # regenera o conjunto fictício
```

## Avaliação

Conjunto de 20 documentos **fictícios** em `eval/documentos`, com gabarito em `eval/gabarito`:
4 NF-e XML, 6 PDFs com texto (BR, DE/CHF, FR/CHF, EN/EUR), 6 versões escaneadas desses PDFs
(rotação leve, ruído e desfoque; 4 em PDF só-imagem e 2 em JPG) e 4 faturas suíças com QR-bill
(2 PDFs e 2 PNG escaneados). Quatro deles têm erro proposital (CPF com dígito errado e total que
não bate com os itens) e precisam ir para revisão. Os relatórios completos têm a
tabela por documento e os motivos de revisão.

### Gemini (`gemini-3.8-flash`): 15 de 20 documentos avaliados

Execução de 30/11/2026, no container Docker (aarch64, 10 CPUs visíveis). Relatório completo em
[`eval/resultado_gemini.md`](eval/resultado_gemini.md).

> **Avaliação incompleta.** Os documentos 16 a 20 (a fatura EUR escaneada e os 4 QR-bills) não
> foram avaliados: em três execuções, com duas chaves, a API respondeu `503` (modelo
> sobrecarregado), `504` (prazo esgotado) ou `429` (cota diária gratuita). Falha da API não
> conta como erro de extração: esses documentos ficam fora de todas as contas abaixo.

| Categoria | Docs | Acurácia por campo | Docs com todos os campos certos | Foram para revisão |
|---|---|---|---|---|
| NF-e XML | 4 | 100.0% (46/46) | 4/4 | 0 |
| PDF com texto | 6 | 100.0% (72/72) | 6/6 | 2 |
| PDF escaneado | 3 | 86.1% (31/36) | 0/3 | 2 |
| Imagem (JPG) | 2 | 82.6% (19/23) | 0/2 | 2 |
| QR-bill (PDF e PNG) | 0 | não avaliado | - | - |
| **Total** | **15** | **94.9% (168/177)** | **10/15** | **6** |

- **Erros propositais detectados pelo motivo certo:** 4 de 4.
- **Documentos corretos mandados para revisão sem precisar:** 2 de 11.
- **Aprovados automaticamente com algum campo errado:** 1. No documento 14, o Gemini copiou o
  imposto como "MWST 8.1%" em vez de "MWST". O valor (223.97) está certo, mas o rótulo não bate
  com o gabarito, e nenhuma validação confere o nome do imposto.
- **Campos com mais erro:** `numero` (80.0%) e `data_emissao` (86.7%), no OCR do cabeçalho.
- **Tempo:** a latência do Gemini não foi medida de forma útil. Os `503` dispararam retentativas
  com espera de 5 s a 20 s, e as respostas da execução final vieram do cache. Sem o LLM, o
  pipeline levou de 1.07 s a 1.58 s por página nos escaneados e menos de 0.02 s nos PDFs com
  texto.
- **Comparação justa:** nos mesmos 15 documentos, o extrator por regras (abaixo) também acertou
  168 de 177 campos, com 11 documentos 100% e nenhum aprovado com campo errado. Neste conjunto
  pequeno, o Gemini não foi melhor que as regras escritas para estes modelos de documento.

### Referência: LLM falso (extrator por regras), 20 documentos

O extrator por regras (`LLMHeuristico`) implementa a mesma porta do LLM e roda sem chave. Ele
foi escrito olhando estes modelos de documento, então os 100% da camada de texto não medem um
LLM. As camadas de XML, QR e OCR e as validações são as reais. Relatório em
[`eval/resultado.md`](eval/resultado.md).

Execução de 29/11/2026, no container Docker (aarch64, 10 CPUs visíveis):

| Categoria | Docs | Acurácia por campo | Docs com todos os campos certos | Foram para revisão | Tempo médio por página |
|---|---|---|---|---|---|
| NF-e XML | 4 | 100.0% (46/46) | 4/4 | 0 | 0.00 s |
| PDF com texto | 6 | 100.0% (72/72) | 6/6 | 2 | 0.04 s |
| PDF escaneado | 4 | 89.8% (44/49) | 1/4 | 3 | 5.92 s |
| Imagem (JPG) | 2 | 78.3% (18/23) | 0/2 | 2 | 12.79 s |
| QR-bill (PDF e PNG) | 4 | 90.4% (47/52) | 2/4 | 2 | 7.60 s |
| **Total** | **20** | **93.8% (227/242)** | **13/20** | **9** | mediana 0.56 s, máximo 21.14 s |

- **Erros propositais detectados pelo motivo certo:** 4 de 4.
- **Aprovados automaticamente com algum campo errado:** 0. Todo documento com erro de leitura
  foi para revisão.
- **Documentos corretos mandados para revisão sem precisar:** 5 de 16. Todos escaneados: o OCR
  leu errado uma data, um número ou um IBAN, e uma validação pegou.
- **Campos com mais erro:** `numero` e `data_emissao` (80.0% cada), quase sempre no OCR do
  cabeçalho em duas colunas.

Para refazer: `docker compose run --rm --no-deps api python -m eval.avaliar` (usa o Gemini se
`GEMINI_API_KEY` estiver definida; força o falso com `--llm heuristico`).

## Decisões

As principais estão abaixo; a lista completa, com o porquê de cada uma, está em
[`docs/decisoes.md`](docs/decisoes.md).

- **O LLM só transcreve.** O esquema pedido ao Gemini tem só strings copiadas do documento.
  Conversão para `Decimal`/`date`, somas e conferências são código. Valor ilegível vira motivo
  de revisão, nunca correção.
- **Camadas da mais barata para a mais cara.** NF-e XML não chega ao LLM; PDF com texto não passa
  pelo OCR; o PDF com texto só é renderizado quando tem marcas de QR-bill.
- **Dados do QR-bill têm prioridade** sobre o texto, e divergência de total vai para revisão.
- **QR com OpenCV** em vez de pyzbar, para não depender da libzbar no sistema.
- **Tesseract com `--psm 4`**, escolhido comparando os modos 3, 4 e 6 em três documentos.
- **Uma tabela** no PostgreSQL com JSONB para dados, origens, motivos e histórico de correções.
- **Processamento síncrono** na requisição.

## Limitações

- **A avaliação com o Gemini está incompleta.** Faltam os documentos 16 a 20, incluindo todos
  os QR-bills, por falha da API (`503`, `504` e cota diária). As respostas já obtidas estão em
  cache (`eval/cache_llm`), então rodar de novo só chama a API para os que faltam. O job
  `avaliacao-gemini` do CI roda só por disparo manual, para não gastar a cota gratuita.
- **O nome do imposto não é validado.** "MWST 8.1%" passa como se fosse um rótulo correto; só o
  valor entra nas somas.
- **20 documentos fictícios, de poucos modelos.** É um conjunto pequeno e gerado; documentos
  reais têm muito mais variação de layout. O modo do Tesseract foi escolhido olhando três
  documentos do próprio conjunto (risco de sobreajuste).
- **OCR erra caracteres parecidos.** Na avaliação apareceram "CHO3" no lugar de "CH03" num IBAN,
  "1:407.00" no lugar de "1'407.00" e trema trocado ("Füllig" por "Fällig"). As validações pegam
  boa parte disso e mandam para revisão, mas não tudo.
- **A soma não modela imposto a imposto nem ajustes.** O total precisa bater com a soma dos itens
  ou com a soma dos itens mais todos os impostos. Uma NF-e com desconto, frete, seguro, ST ou
  ICMS por dentro e IPI por fora iria para revisão sem erro de fato.
- **CNPJ alfanumérico** (o novo formato da Receita) ainda não é aceito e manda o documento para
  revisão.
- **Sem assinatura da NF-e.** O parser lê o XML, mas não confere a assinatura digital nem
  consulta a SEFAZ.
- **Extratos bancários não são tratados** (só notas, recibos, faturas e QR-bill).
- **Processamento síncrono e sem autenticação.** Para produção faltam fila, worker,
  autenticação e limite de taxa.

## Como foi desenvolvido

O projeto foi construído com o Claude Code numa única sessão, com agentes de código em paralelo.

- **Regras escritas antes do código.** O [`CLAUDE.md`](CLAUDE.md) fixa as regras de domínio que
  nenhum agente pode quebrar (o LLM só transcreve, dinheiro é `Decimal`, validação não corrige
  valor, todo campo tem origem, dados só fictícios, nenhum número sem execução real), a
  arquitetura de portas e adapters, os comandos de verificação e o fluxo com worktrees.
- **Contrato primeiro, paralelismo depois.** Os modelos de domínio (`domain/models.py`) e as
  portas (`ports.py`) foram escritos e commitados antes de dividir o trabalho. Cada agente recebeu
  as assinaturas públicas exatas que devia entregar.
- **Git worktrees, uma tarefa por worktree.** Duas tarefas independentes rodaram em paralelo,
  cada uma num worktree e branch próprios, sem editar fora do escopo:
  - `feat/parsers`: parser de NF-e 4.00 e parser do Swiss QR Code, com testes escritos antes;
  - `feat/dataset`: gerador determinístico dos 20 documentos fictícios e dos gabaritos, com
    checagem de que os QR decodificam e de que os gabaritos passam (ou não, nos 4 com erro
    proposital) pelas validações.

  Enquanto isso, a sessão principal fez pipeline, adapters, banco, API e Docker na `main`.
- **Testado.** Cada agente só podia entregar com `ruff`, `mypy --strict` e `pytest` passando, e
  colou a saída no relatório. Os unitários usam falsos (sem rede, sem chave, sem Tesseract); a
  integração usa PostgreSQL real via Testcontainers; um teste roda o Tesseract de verdade no
  container. O CI repete tudo em todo push.
- **Revisado.** O diff de cada worktree foi lido antes do merge (`--no-ff`, para o histórico
  mostrar a integração). Os pontos levantados pelos próprios agentes foram avaliados: por
  exemplo, o agente dos parsers apontou que `parse_valor` trataria "10.0000" do XML como milhar, e
  por isso a NF-e usa `Decimal` estrito. No fim, um agente separado fez uma revisão de código
  só de leitura, sem receber as conclusões da sessão principal; ela confirmou 11 defeitos, entre eles: uma correção manual em outro campo apagava o aviso
  de "total diferente do QR" e aprovava o documento; "1,500" virava 1500; "1.000,00-" perdia o
  sinal; IBAN com hífen derrubava a API com HTTP 500; NF-e com BOM era rejeitada; referências QRR
  e SCOR não tinham o dígito conferido; o CSV aceitava fórmulas de planilha. Dez viraram commit
  de correção com teste. O décimo primeiro ficou como limitação documentada, porque só causa
  revisão desnecessária (desconto e frete na NF-e e CNPJ alfanumérico). A revisão também apontou que a
  avaliação contava acerto de item sem olhar a descrição e contava "erro detectado" sem conferir
  o motivo; as duas regras ficaram mais rígidas antes da execução final.
- **A avaliação corrigiu o código.** A primeira execução real mostrou dois problemas que os testes
  unitários não pegavam: o OCR com `--psm 6` misturava as colunas do cabeçalho, e um IBAN lido
  errado ("CHO3") deixava o documento ser aprovado sem IBAN. Os dois viraram correção com teste.

## O que este projeto demonstra

| Requisito | Onde está |
|---|---|
| Python | Python 3.12, uv, tipagem completa com `mypy --strict`, Ruff |
| FastAPI e REST | `src/leitor/api/app.py`: envio, consulta, revisão, correção manual e exportação JSON/CSV |
| OCR | Tesseract (por, deu, fra, eng) com pré-processamento em OpenCV: cinza, Otsu, correção de inclinação (`extraction/preprocessamento.py`) |
| Document AI | extração em camadas (XML, texto do PDF, OCR, QR-bill), parser de NF-e 4.00 e do Swiss QR Code, origem por campo, fila de revisão humana |
| LLMs | Gemini com saída estruturada (`response_schema` Pydantic), com o LLM restrito a transcrever e validação determinística depois (`adapters/gemini.py`) |
| Agentes de código | `CLAUDE.md`, worktrees paralelos, revisão por agente independente (seção acima) |
| PostgreSQL e SQL | SQLAlchemy 2, psycopg 3, JSONB, migrações Alembic |
| Docker | Tesseract e poppler só no container; `docker compose up` com banco, API e demonstração |
| Testes | unitários com falsos, integração com Testcontainers, Tesseract real no container, conjunto de avaliação com gabarito |
| CI/CD | GitHub Actions: lint, tipos, testes, Tesseract no container e avaliação com Gemini por disparo manual |
| Linux | imagem Debian com dependências de sistema via apt; CI em Ubuntu |
| Domínio contábil | NF-e, NFS-e, recibo, Rechnung/facture com MWST/TVA, QR-bill; DV de CNPJ, CPF e UID suíço; IBAN mod 97; soma de itens e impostos |

Todos os documentos, empresas, pessoas, CNPJs, CPFs, UIDs e IBANs do repositório são fictícios.
