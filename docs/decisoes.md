# Decisões de projeto

Cada item tem o contexto, a decisão e o porquê. Quando havia escolha, ficou o caminho mais
simples que funciona.

## Extração

1. **Camadas em ordem de custo.** XML → texto embutido do PDF → OCR → QR → LLM. NF-e em XML
   nunca chega ao LLM: o parser direto é exato e de graça.
2. **PDF "com texto" = pelo menos 40 caracteres embutidos.** Abaixo disso a página é tratada como
   escaneada e vai para o OCR. É um limiar simples que separa PDFs gerados de PDFs só-imagem.
3. **PDF com texto só é renderizado para procurar QR quando o texto tem marcas do QR-bill**
   ("Zahlteil", "Empfangsschein", "Section paiement", "Récépissé", "Payment part"). Renderizar
   custa bem mais que ler o texto embutido (compare os tempos dos PDFs com e sem QR em
   `eval/resultado.md`) e não traz nada nos outros documentos.
   Escaneados e imagens sempre passam pelo leitor de QR, porque a imagem já está em memória.
4. **QR com OpenCV (`cv2.QRCodeDetector`) em vez de pyzbar.** O pyzbar precisa da libzbar
   instalada no sistema; o OpenCV vem inteiro na wheel `opencv-python-headless` e também é usado
   no pré-processamento. Uma dependência nativa a menos.
5. **Dados do QR têm prioridade sobre o texto.** O Swiss QR Code é estruturado (IBAN, valor,
   moeda, credor, devedor, referência). Se o total do texto diverge do total do QR, o documento
   vai para revisão com os dois valores no motivo.
6. **Pré-processamento:** escala de cinza → mediana 3×3 → Otsu → correção de inclinação por perfil
   de projeção (testa ângulos de −5° a +5° em passos de 0,25° numa cópia reduzida e escolhe o que
   deixa as linhas de texto mais separadas). É determinístico e não depende do ângulo
   retornado por `minAreaRect`, que muda de convenção entre versões do OpenCV.
7. **Tesseract com `--psm 4`.** Testei os modos 3, 4 e 6 em três documentos escaneados do
   conjunto (11, 15 e 19). O 6 junta as duas colunas do cabeçalho e embaralha as datas; o 3 lê as
   datas mas separa a tabela de itens em colunas soltas; o 4 acertou as datas em 2 dos 3 e manteve
   as linhas da tabela. **Atenção:** a escolha foi feita olhando documentos do próprio conjunto
   de avaliação, então há risco de sobreajuste. Com um conjunto maior, isso deve ser medido num
   conjunto separado.
8. **Valores da NF-e convertidos com `Decimal` estrito, não com `parse_valor`.** O XML tem formato
   fixo (ponto decimal, até 10 casas). `parse_valor` é para texto livre e trata "10.0000" como
   milhar. Os valores do QR seguem a mesma regra.

## LLM

9. **O LLM só transcreve.** O esquema (`ExtracaoLLM`) tem só strings, copiadas como aparecem
   ("1'234.50", "15.03.2026"). Conversão para `Decimal`/`date` e todas as contas são feitas por
   código (`normalizacao.py`, `validacao.py`). Um valor ilegível vira motivo de revisão, nunca
   uma correção.
10. **Gemini via `google-genai` com `response_schema` = modelo Pydantic**, `temperature=0`,
    modelo padrão `gemini-2.5-flash` (configurável por `GEMINI_MODEL`). Repete com espera
    exponencial em 429/5xx, porque a cota gratuita limita requisições por minuto.
11. **Sem chave, o "LLM falso" é um extrator por regras (`LLMHeuristico`).** Implementa a mesma
    porta e devolve o mesmo esquema. Dá para rodar a API e a avaliação sem rede. Ele foi escrito
    olhando os modelos dos documentos fictícios, então a acurácia dele na camada de texto é
    otimista e não mede um LLM. Os testes unitários usam outro falso (`LLMFalso`) que devolve
    uma resposta fixa.
12. **Confiança.** OCR: média da confiança das palavras do Tesseract; abaixo de 60 vai para
    revisão. LLM: confiança informada pelo modelo (no falso, fração dos 5 campos essenciais
    encontrados); abaixo de 0,6 vai para revisão. Limiares configuráveis por variável de ambiente.

## Validação e status

13. **Status:** `rejeitado` quando nada pôde ser lido (formato não suportado, XML que não é NF-e,
    nenhum texto nem QR); `revisao` quando há qualquer motivo; `extraido` quando não há nenhum.
14. **Soma:** o total precisa bater com a soma dos itens **ou** com a soma dos itens + impostos
    (tolerância de 0,01). Cobre nota brasileira com imposto "por dentro" e fatura suíça com MWST
    somado. Não modela imposto a imposto (por exemplo, ICMS por dentro + IPI por fora na mesma
    NF-e); por isso as NF-e do conjunto têm IPI zero. Ver limitações no README.
15. **IBAN citado mas não lido vai para revisão.** Se o texto tem "IBAN" e nenhum IBAN válido saiu
    da extração, o documento vai para revisão. Surgiu da avaliação: o OCR leu "CHO3" (letra O) e o
    documento estava sendo aprovado sem IBAN.
16. **A data "de hoje" das validações é injetável.** A avaliação fixa 29/11/2026 para a regra de
    "emissão no futuro" ser reproduzível.

## Persistência e API

17. **Uma tabela `documentos`** com original (bytea), texto extraído, JSON final (JSONB), origem
    por campo (JSONB), status, motivos e histórico de correções (JSONB). Para um leitor de
    documentos isso basta; tabelas de itens e correções separadas ficam para quando houver
    consulta por item.
18. **SQLAlchemy 2 + psycopg 3 + Alembic**, migração escrita à mão (sem autogenerate) para ficar
    legível. A coluna `original` é carregada sob demanda para a listagem não trazer os arquivos.
19. **Processamento síncrono na requisição.** O tempo vai de milissegundos (XML) a alguns segundos
    (OCR), conforme `eval/resultado.md`. Fila e worker seriam o próximo passo para volume real.
20. **Correção manual por caminho com ponto** (`{"campos": {"emissor.identificador": "..."}}`).
    O campo corrigido ganha origem `manual` (trocar um objeto inteiro atualiza a origem dos
    subcampos), o documento é revalidado e a correção fica no histórico com o status anterior.
    Avisos que só o pipeline gera (confiança baixa, total diferente do QR, falha do LLM, IBAN
    citado e não lido) continuam até a pessoa mandar `"confirmar_avisos": true`. Valores com
    casas decimais vão como string; número JSON é recusado para não passar por float. Documento
    rejeitado não volta por correção (HTTP 409). Ajustado depois da revisão de código.
21. **Origem por campo:** `xml`, `qr`, `llm` ou `manual`; `texto`/`ocr` quando o valor foi achado
    por regex direto no texto (hoje só o IBAN). A camada do texto (`texto`, `ocr`, `xml`) fica
    num campo próprio do documento (`camada_texto`).

## Infra e processo

22. **Tesseract e poppler só dentro do Docker.** Na máquina só roda o que vem por wheel; os
    testes unitários usam falsos e o teste do Tesseract roda no container (`pytest -m tesseract`).
23. **`docker compose up` sobe banco, API e um serviço `demo`** que envia três documentos e
    imprime o resultado. Esses três documentos são os dados de exemplo no banco.
24. **Avaliação com Gemini no CI num job separado**, que só executa os passos se o secret
    `GEMINI_API_KEY` existir (o contexto `secrets` não pode ser usado no `if` do job, então um
    passo verifica a variável e os seguintes dependem dele).
25. **Conjunto de avaliação gerado por script determinístico** (`eval/gerar_documentos.py`):
    reportlab para os PDFs, pypdfium2 para "escanear" sem poppler na máquina, qrcode para o QR.
    Quatro documentos têm erro proposital (CPF com dígito errado e total que não bate, cada um em
    PDF com texto e na versão escaneada) para medir o roteamento para revisão.
26. **Números:** uma vírgula sozinha é decimal ("1,500" = 1,5); um ponto sozinho só é decimal com 1
    ou 2 casas ("1.500" = mil, como no Brasil); sinal no fim ("1.000,00-") conta como negativo.
    Ajustado depois da revisão de código.
27. **Limites de entrada:** upload até 15 MB, imagem até 50 milhões de pixels, PDF escaneado até
    20 páginas renderizadas. Evita bomba de descompressão e OCR que ocupa a API por minutos.
28. **CSV exportado neutraliza fórmulas** (`=`, `+`, `-`, `@` no início de campos de texto ganham
    um apóstrofo), porque o CSV costuma ser aberto em planilha.
29. **Modelo da avaliação real: `gemini-2.5-flash`, sem troca.** A página oficial de limites
    (aistudio.google.com/docs/rate-limits, consultada em 29/11/2026; ai.google.dev redireciona
    para ela) não publica a tabela do nível gratuito por modelo: diz que os limites "can be viewed
    in Google AI Studio", no painel de cada projeto. A fonte verificável foi a resposta 429 da
    própria API, que informou `GenerateRequestsPerDayPerProjectPerModel-FreeTier` com
    `quotaValue: 20` para o `gemini-2.5-flash`, renovando à meia-noite do Pacífico. A avaliação
    faz 16 chamadas (as 4 NF-e não passam pelo LLM), então o modelo comporta a avaliação num dia
    com a cota livre. Trocar para um modelo "lite" mediria um modelo mais fraco.
30. **Cache das respostas do LLM por hash** de modelo + versão do prompt + texto enviado
    (`eval/cache_llm`, versionado no repositório). Repetir a avaliação não gasta cota, e uma
    execução interrompida por cota continua de onde parou. Só respostas bem-sucedidas entram. O
    tempo dos documentos respondidos pelo cache fica fora da mediana de tempo.
31. **Falha transitória do LLM não é erro de extração.** Na avaliação, 429, 5xx, timeout e erro de
    rede marcam o documento como "não avaliado", fora de todas as contas, e o relatório mostra
    quantos foram avaliados de fato. Quando a cota diária acaba, as chamadas seguintes falham na
    hora, sem ir à rede. Na API o comportamento continua o mesmo: falha do LLM manda o documento
    para revisão.
32. **Job do Gemini no CI só por `workflow_dispatch`.** Rodar em todo push gastaria a cota diária.
33. **Troca para `gemini-3.8-flash` (substitui a decisão 29).** Em 29/11/2026, chaves de projetos
    novos passaram a receber `404 NOT_FOUND` no `gemini-2.5-flash`, com a mensagem "This model
    models/gemini-2.5-flash is no longer available to new users. Please update your code to use
    models/gemini-3.8-flash". A chave original esgotou a cota diária do 2.5 antes de completar a
    avaliação, e as chaves novas só acessam o 3.8. A avaliação passou inteira para o
    `gemini-3.8-flash` (padrão em `Config` e no compose). As 7 respostas do 2.5 que ficaram no
    cache não entram no resultado: o cache é separado por modelo, e misturar dois modelos numa
    mesma tabela não mediria nenhum dos dois.
34. **Falha não transitória do LLM falha a avaliação.** Modelo inexistente (404), pedido inválido
    (400) e afins contam como erro e fazem `--exigir-completa` sair com código 3. Antes disso, o
    404 acima foi contado como extração errada e o script terminou com sucesso.
35. **Timeout de 120 s por chamada ao Gemini.** Uma chamada ficou presa 12 horas sem resposta e
    travou a avaliação. Estourar o prazo vira falha transitória: o documento fica "não avaliado".
36. **README com a avaliação parcial do Gemini (15 de 20).** Os documentos 16 a 20 falharam em três
    execuções com `503`, `504` e cota diária. Publicar os 15 com o aviso é mais útil que esperar;
    os números são trocados quando a avaliação completa sair.
