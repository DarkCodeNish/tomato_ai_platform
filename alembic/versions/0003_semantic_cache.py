"""Add semantic_cache_entries table with pgvector embedding column.

Revision ID: 0003_semantic_cache
Revises: 0002_team_accounting
Create Date: 2026-12-22
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0003_semantic_cache"
down_revision: Union[str, None] = "0002_team_accounting"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "semantic_cache_entries",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "team_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("teams.id"),
            nullable=False,
        ),
        sa.Column("compatibility_key", sa.String(length=64), nullable=False),
        sa.Column("prompt_text", sa.Text(), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("prompt_version", sa.String(length=64), nullable=False, server_default="v1"),
        sa.Column("response_json", postgresql.JSONB(), nullable=False),
        sa.Column("embedding", Vector(1536), nullable=False),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_semantic_cache_team_compat_exp",
        "semantic_cache_entries",
        ["team_id", "compatibility_key", "expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_semantic_cache_team_compat_exp", table_name="semantic_cache_entries")
    op.drop_table("semantic_cache_entries")
