"""Ponto de entrada do uvicorn: `uvicorn leitor.api.main:app`."""

from leitor.adapters.db.repositorio import RepositorioSQL
from leitor.api.app import criar_app
from leitor.config import Config, construir_pipeline

config = Config()
app = criar_app(construir_pipeline(config), RepositorioSQL.de_url(config.database_url))
