# Resultado da avaliação

- Execução: 2026-11-30 14:22 UTC
- LLM: Gemini (`gemini-3.8-flash`)
- Ambiente: container Docker, Python 3.12.16, aarch64, 10 CPUs visíveis
- Documentos: 20 fictícios (`eval/documentos`), gabarito em `eval/gabarito`
- **Documentos avaliados de fato: 15 de 20**

> **Avaliação incompleta.** 5 documento(s) não foram avaliados
> por falha transitória do LLM (cota, rede ou erro 5xx) e ficaram fora de todas
> as contas abaixo. Rode de novo quando a cota renovar: as respostas já obtidas
> estão em cache.

## Resumo

- Acurácia geral por campo: 94.9% (168/177)
- Documentos com todos os campos corretos: 66.7% (10/15)
- Foram para revisão: 6 de 15; rejeitados: 0
- Erros intencionais detectados pelo motivo certo: 4 de 4
- Documentos corretos mandados para revisão sem precisar: 2 de 11
- Aprovados automaticamente com algum campo errado: 1
- Tempo por página (4 documentos sem cache): mediana 0.00s, máximo 0.00s
- Respostas do LLM vindas do cache: 11 (tempo desses fica fora da mediana)

## Por categoria

| Categoria | Docs | Acurácia por campo | Docs 100% | Revisão | Tempo médio/página |
|---|---|---|---|---|---|
| nfe_xml | 4 | 100.0% (46/46) | 4/4 | 0 | 0.00s |
| pdf_texto | 6 | 100.0% (72/72) | 6/6 | 2 | cache |
| pdf_escaneado | 3 | 86.1% (31/36) | 0/3 | 2 | cache |
| imagem | 2 | 82.6% (19/23) | 0/2 | 2 | cache |

## Por campo

| Campo | Acurácia |
|---|---|
| tipo_documento | 100.0% (15/15) |
| numero | 80.0% (12/15) |
| emissor.nome | 93.3% (14/15) |
| emissor.identificador | 100.0% (15/15) |
| destinatario.nome | 100.0% (15/15) |
| destinatario.identificador | 100.0% (15/15) |
| data_emissao | 86.7% (13/15) |
| data_vencimento | 100.0% (11/11) |
| itens | 93.3% (14/15) |
| impostos | 90.9% (10/11) |
| total | 93.3% (14/15) |
| moeda | 100.0% (15/15) |
| iban | 100.0% (5/5) |
| referencia | n/a |

## Por documento

| Doc | Arquivo | Camada | Status | Esperava revisão | Campos | Errados | Tempo |
|---|---|---|---|---|---|---|---|
| 01 | 01_nfe.xml | xml | extraido | não | 12/12 | - | 0.00s |
| 02 | 02_nfe.xml | xml | extraido | não | 11/11 | - | 0.00s |
| 03 | 03_nfe.xml | xml | extraido | não | 12/12 | - | 0.00s |
| 04 | 04_nfe.xml | xml | extraido | não | 11/11 | - | 0.00s |
| 05 | 05_nfse_servico.pdf | texto | extraido | não | 12/12 | - | cache |
| 06 | 06_recibo.pdf | texto | revisao | sim | 10/10 | - | cache |
| 07 | 07_fatura_br.pdf | texto | revisao | sim | 11/11 | - | cache |
| 08 | 08_rechnung_chf.pdf | texto | extraido | não | 13/13 | - | cache |
| 09 | 09_facture_chf.pdf | texto | extraido | não | 13/13 | - | cache |
| 10 | 10_invoice_eur.pdf | texto | extraido | não | 13/13 | - | cache |
| 11 | 11_nfse_servico_scan.pdf | ocr | revisao | não | 10/12 | numero, data_emissao | cache |
| 12 | 12_recibo_foto.jpg | ocr | revisao | sim | 9/10 | numero | cache |
| 13 | 13_fatura_br_scan.pdf | ocr | revisao | sim | 9/11 | numero, data_emissao | cache |
| 14 | 14_rechnung_chf_scan.pdf | ocr | extraido | não | 12/13 | impostos | cache |
| 15 | 15_facture_chf_foto.jpg | ocr | revisao | não | 10/13 | emissor.nome, itens, total | cache |
| 16 | 16_invoice_eur_scan.pdf | ocr | não avaliado | não | - | - | - |
| 17 | 17_qrbill_rechnung_chf.pdf | texto | não avaliado | não | - | - | - |
| 18 | 18_qrbill_facture_eur.pdf | texto | não avaliado | não | - | - | - |
| 19 | 19_qrbill_rechnung_chf_scan.png | ocr | não avaliado | não | - | - | - |
| 20 | 20_qrbill_facture_eur_scan.png | ocr | não avaliado | não | - | - | - |

## Não avaliados

- **16** (16_invoice_eur_scan.pdf): ServerError: 504 DEADLINE_EXCEEDED. {'error': {'code': 504, 'message': 'Deadline expired before operation could complete.', 'status': 'DEADLINE_EXCEEDED'}}
- **17** (17_qrbill_rechnung_chf.pdf): ServerError: 504 DEADLINE_EXCEEDED. {'error': {'code': 504, 'message': 'Deadline expired before operation could complete.', 'status': 'DEADLINE_EXCEEDED'}}
- **18** (18_qrbill_facture_eur.pdf): ServerError: 504 DEADLINE_EXCEEDED. {'error': {'code': 504, 'message': 'Deadline expired before operation could complete.', 'status': 'DEADLINE_EXCEEDED'}}
- **19** (19_qrbill_rechnung_chf_scan.png): ServerError: 504 DEADLINE_EXCEEDED. {'error': {'code': 504, 'message': 'Deadline expired before operation could complete.', 'status': 'DEADLINE_EXCEEDED'}}
- **20** (20_qrbill_facture_eur_scan.png): ServerError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again 

## Motivos de revisão

- **06** (06_recibo.pdf): identificador do emissor inválido: 004.592.308-60
- **07** (07_fatura_br.pdf): soma dos itens (1216.94) + impostos (0) não bate com o total (1306.94)
- **11** (11_nfse_servico_scan.pdf): data de emissão ausente
- **12** (12_recibo_foto.jpg): identificador do emissor inválido: 004.592.308-60
- **13** (13_fatura_br_scan.pdf): soma dos itens (1216.94) + impostos (0) não bate com o total (1306.94); data de emissão ausente
- **15** (15_facture_chf_foto.jpg): total ilegível: '19°422.13'; total ausente; item 2: quantidade x unitário (11625.00) difere do total da linha (1162.50)
