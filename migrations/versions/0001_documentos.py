"""cria tabela documentos

Revision ID: 0001
Revises:
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "documentos",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("nome_arquivo", sa.String(255), nullable=False),
        sa.Column("tipo_conteudo", sa.String(100), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("original", sa.LargeBinary(), nullable=False),
        sa.Column("texto_extraido", sa.Text(), nullable=False),
        sa.Column("camada_texto", sa.String(10), nullable=True),
        sa.Column("dados", postgresql.JSONB(), nullable=False),
        sa.Column("origens", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("motivos_revisao", postgresql.JSONB(), nullable=False),
        sa.Column("confianca_ocr", sa.Float(), nullable=True),
        sa.Column("confianca_llm", sa.Float(), nullable=True),
        sa.Column("paginas", sa.Integer(), nullable=False),
        sa.Column("correcoes", postgresql.JSONB(), nullable=False),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_documentos_status", "documentos", ["status"])
    op.create_index("ix_documentos_sha256", "documentos", ["sha256"])


def downgrade() -> None:
    op.drop_index("ix_documentos_sha256", "documentos")
    op.drop_index("ix_documentos_status", "documentos")
    op.drop_table("documentos")
