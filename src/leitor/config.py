"""Configuração por variáveis de ambiente e montagem das dependências reais."""

from __future__ import annotations

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from leitor.extraction.pipeline import Pipeline
from leitor.ports import LLMPort


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://leitor:leitor@localhost:5432/leitor"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    # "auto": Gemini se houver chave, senão o extrator heurístico (LLM falso).
    llm: Literal["auto", "gemini", "heuristico"] = "auto"
    limiar_confianca_ocr: float = 60.0
    limiar_confianca_llm: float = 0.6
    dpi: int = 300

    def modo_llm(self) -> Literal["gemini", "heuristico"]:
        if self.llm == "auto":
            return "gemini" if self.gemini_api_key else "heuristico"
        return self.llm


def construir_llm(config: Config) -> LLMPort:
    if config.modo_llm() == "gemini":
        if not config.gemini_api_key:
            raise RuntimeError("LLM=gemini exige GEMINI_API_KEY")
        from leitor.adapters.gemini import LLMGemini

        return LLMGemini(api_key=config.gemini_api_key, modelo=config.gemini_model)
    from leitor.adapters.heuristico import LLMHeuristico

    return LLMHeuristico()


def construir_pipeline(config: Config) -> Pipeline:
    from leitor.adapters.reais import (
        LeitorQROpenCV,
        OCRTesseract,
        RenderizadorPdf2Image,
        TextoPdfplumber,
    )

    return Pipeline(
        ocr=OCRTesseract(),
        llm=construir_llm(config),
        leitor_qr=LeitorQROpenCV(),
        renderizador=RenderizadorPdf2Image(dpi=config.dpi),
        texto_pdf=TextoPdfplumber(),
        limiar_confianca_ocr=config.limiar_confianca_ocr,
        limiar_confianca_llm=config.limiar_confianca_llm,
    )
