"""Adapter do Gemini (SDK google-genai) com saída estruturada."""

from __future__ import annotations

import time

from google import genai
from google.genai import errors, types

from leitor.domain.llm_schema import ExtracaoLLM

# Mude a versão quando mudar o prompt ou o esquema: invalida o cache da avaliação.
VERSAO_PROMPT = "1"

PROMPT = """Você transcreve dados de documentos contábeis (Brasil e Suíça) para JSON.

Regras:
- Copie os valores EXATAMENTE como aparecem no texto, com o mesmo formato de número e data
  (ex.: "1.234,56", "1'234.50", "15.03.2026"). Não converta, não some, não arredonde, não corrija.
- Se um campo não aparece no texto, deixe-o nulo. Nunca invente nem calcule um valor.
- tipo_documento: nota_fiscal (nota fiscal / NFS-e), recibo, fatura (fatura, Rechnung, facture,
  invoice) ou outro.
- emissor é quem emite/cobra; destinatario é o cliente/tomador.
- identificador: CNPJ, CPF ou UID suíço (CHE-...), como escrito.
- itens: uma entrada por linha da tabela de itens. impostos: ICMS, ISS, IPI, MWST, TVA, IVA...
- total: o valor total a pagar do documento.
- moeda: BRL, CHF ou EUR.
- confianca: de 0 a 1, o quanto o texto estava legível e completo para esta transcrição.

Texto do documento:
"""


class LLMGemini:
    def __init__(self, api_key: str, modelo: str, tentativas: int = 4) -> None:
        # Saída estruturada (JSON mode) só existe na v1beta; algumas chaves caem na v1 por
        # padrão e recebem 400 INVALID_ARGUMENT. O timeout (ms) evita uma chamada presa para sempre.
        self._cliente = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(api_version="v1beta", timeout=120_000),
        )
        self.modelo = modelo
        self.tentativas = tentativas

    def extrair(self, texto: str) -> ExtracaoLLM:
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ExtracaoLLM,
            temperature=0.0,
        )
        espera = 5.0
        for tentativa in range(1, self.tentativas + 1):
            try:
                resposta = self._cliente.models.generate_content(
                    model=self.modelo, contents=PROMPT + texto, config=config
                )
                break
            except errors.APIError as erro:
                # 429 (cota gratuita) e 5xx: espera e tenta de novo.
                # Cota diária esgotada não volta em segundos: falha logo.
                diaria = erro.code == 429 and "PerDay" in str(erro)
                if tentativa == self.tentativas or diaria or erro.code not in {429, 500, 503}:
                    raise
                time.sleep(espera)
                espera *= 2
        if isinstance(resposta.parsed, ExtracaoLLM):
            return resposta.parsed
        return ExtracaoLLM.model_validate_json(resposta.text or "{}")
