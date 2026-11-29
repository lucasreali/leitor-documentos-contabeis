# Conjunto de avaliação (fictício)

Todos os documentos desta pasta são **fictícios**, gerados por `eval/gerar_documentos.py`.
Empresas, pessoas e endereços são inventados. CNPJ, CPF, UID suíço (CHE) e IBAN foram sorteados
com dígito verificador válido, mas não correspondem a ninguém. Não há assinatura digital nas NF-e
(o ambiente indicado é o de homologação, `tpAmb=2`).

São 20 arquivos: 4 NF-e XML, 6 PDFs com texto (BR, DE/CHF, FR/CHF, EN/EUR), 6 versões escaneadas
desses PDFs (4 PDF só-imagem e 2 JPG), 2 QR-bills suíços em PDF e 2 versões escaneadas em PNG.
O gabarito de cada um está em `eval/gabarito/<id>.json`. Dois documentos (recibo e fatura BR, e
seus scans) têm erros intencionais e devem ir para revisão: CPF do emitente inválido e total que
não bate com a soma dos itens.

Para regenerar (determinístico, seed fixa):

```bash
uv run python -m eval.gerar_documentos
```
