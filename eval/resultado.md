# Resultado da avaliação

- Execução: 2026-11-29 17:20 UTC
- LLM: LLM falso: extrator por regras (`LLMHeuristico`), sem chamada de rede
- Ambiente: container Docker, Python 3.12.16, aarch64, 10 CPUs visíveis
- Documentos: 20 fictícios (`eval/documentos`), gabarito em `eval/gabarito`

> Avaliação com o LLM **falso**. O extrator por regras foi escrito olhando os modelos
> destes documentos, então os números da camada de texto são otimistas e não medem um
> LLM. A avaliação com o Gemini de verdade está pendente
> (precisa de `GEMINI_API_KEY`).

## Resumo

- Acurácia geral por campo: 93.8% (227/242)
- Documentos com todos os campos corretos: 65.0% (13/20)
- Foram para revisão: 9 de 20; rejeitados: 0
- Erros intencionais detectados pelo motivo certo: 4 de 4
- Documentos corretos mandados para revisão sem precisar: 5 de 16
- Aprovados automaticamente com algum campo errado: 0
- Tempo por página: mediana 0.56s, máximo 21.14s

## Por categoria

| Categoria | Docs | Acurácia por campo | Docs 100% | Revisão | Tempo médio/página |
|---|---|---|---|---|---|
| nfe_xml | 4 | 100.0% (46/46) | 4/4 | 0 | 0.00s |
| pdf_texto | 6 | 100.0% (72/72) | 6/6 | 2 | 0.04s |
| pdf_escaneado | 4 | 89.8% (44/49) | 1/4 | 3 | 5.92s |
| imagem | 2 | 78.3% (18/23) | 0/2 | 2 | 12.79s |
| qr_bill | 4 | 90.4% (47/52) | 2/4 | 2 | 7.60s |

## Por campo

| Campo | Acurácia |
|---|---|
| tipo_documento | 100.0% (20/20) |
| numero | 80.0% (16/20) |
| emissor.nome | 95.0% (19/20) |
| emissor.identificador | 100.0% (20/20) |
| destinatario.nome | 100.0% (20/20) |
| destinatario.identificador | 100.0% (18/18) |
| data_emissao | 80.0% (16/20) |
| data_vencimento | 93.8% (15/16) |
| itens | 95.0% (19/20) |
| impostos | 87.5% (14/16) |
| total | 95.0% (19/20) |
| moeda | 100.0% (20/20) |
| iban | 90.0% (9/10) |
| referencia | 100.0% (2/2) |

## Por documento

| Doc | Arquivo | Camada | Status | Esperava revisão | Campos | Errados | Tempo |
|---|---|---|---|---|---|---|---|
| 01 | 01_nfe.xml | xml | extraido | não | 12/12 | - | 0.00s |
| 02 | 02_nfe.xml | xml | extraido | não | 11/11 | - | 0.00s |
| 03 | 03_nfe.xml | xml | extraido | não | 12/12 | - | 0.00s |
| 04 | 04_nfe.xml | xml | extraido | não | 11/11 | - | 0.00s |
| 05 | 05_nfse_servico.pdf | texto | extraido | não | 12/12 | - | 0.04s |
| 06 | 06_recibo.pdf | texto | revisao | sim | 10/10 | - | 0.03s |
| 07 | 07_fatura_br.pdf | texto | revisao | sim | 11/11 | - | 0.06s |
| 08 | 08_rechnung_chf.pdf | texto | extraido | não | 13/13 | - | 0.03s |
| 09 | 09_facture_chf.pdf | texto | extraido | não | 13/13 | - | 0.03s |
| 10 | 10_invoice_eur.pdf | texto | extraido | não | 13/13 | - | 0.02s |
| 11 | 11_nfse_servico_scan.pdf | ocr | revisao | não | 10/12 | numero, data_emissao | 6.98s |
| 12 | 12_recibo_foto.jpg | ocr | revisao | sim | 8/10 | numero, data_emissao | 11.47s |
| 13 | 13_fatura_br_scan.pdf | ocr | revisao | sim | 9/11 | numero, data_emissao | 4.56s |
| 14 | 14_rechnung_chf_scan.pdf | ocr | extraido | não | 13/13 | - | 5.86s |
| 15 | 15_facture_chf_foto.jpg | ocr | revisao | não | 10/13 | emissor.nome, itens, total | 14.12s |
| 16 | 16_invoice_eur_scan.pdf | ocr | revisao | não | 12/13 | iban | 6.29s |
| 17 | 17_qrbill_rechnung_chf.pdf | texto | extraido | não | 14/14 | - | 1.08s |
| 18 | 18_qrbill_facture_eur.pdf | texto | extraido | não | 12/12 | - | 1.05s |
| 19 | 19_qrbill_rechnung_chf_scan.png | ocr | revisao | não | 12/14 | data_vencimento, impostos | 21.14s |
| 20 | 20_qrbill_facture_eur_scan.png | ocr | revisao | não | 9/12 | numero, data_emissao, impostos | 7.11s |

## Motivos de revisão

- **06** (06_recibo.pdf): identificador do emissor inválido: 004.592.308-60
- **07** (07_fatura_br.pdf): soma dos itens (1216.94) + impostos (0) não bate com o total (1306.94)
- **11** (11_nfse_servico_scan.pdf): data de emissão ausente
- **12** (12_recibo_foto.jpg): identificador do emissor inválido: 004.592.308-60; data de emissão ausente
- **13** (13_fatura_br_scan.pdf): soma dos itens (1216.94) + impostos (0) não bate com o total (1306.94); data de emissão ausente
- **15** (15_facture_chf_foto.jpg): total ausente; item 2: quantidade x unitário (11625.00) difere do total da linha (1162.50)
- **16** (16_invoice_eur_scan.pdf): o texto menciona IBAN, mas nenhum IBAN válido foi lido
- **19** (19_qrbill_rechnung_chf_scan.png): data_vencimento ilegível: '07 06.2026'; soma dos itens (1968.05) + impostos (0) não bate com o total (2127.46)
- **20** (20_qrbill_facture_eur_scan.png): soma dos itens (4676.51) + impostos (0) não bate com o total (5055.31); data de emissão ausente
