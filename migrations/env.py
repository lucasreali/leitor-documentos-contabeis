"""Ambiente do Alembic. A URL vem de DATABASE_URL (ou de config.attributes['url'] nos testes)."""

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import create_engine

from leitor.adapters.db.repositorio import Base

config = context.config
url = config.attributes.get("url") or os.environ["DATABASE_URL"]
engine = create_engine(url)

with engine.connect() as conexao:
    context.configure(connection=conexao, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
