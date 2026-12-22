"""Add teams accounting, api_keys, team_budgets, routing_policies, provider_usage, usage_records.

Revision ID: 0002_team_accounting
Revises: 0001_initial_schema
Create Date: 2026-12-22
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0002_team_accounting"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "api_keys",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("team_id", postgresql.UUID(as_uuid=False), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("key_prefix", sa.String(length=16), nullable=False),
        sa.Column("rpm_limit", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "team_budgets",
        sa.Column("team_id", postgresql.UUID(as_uuid=False), sa.ForeignKey("teams.id"), primary_key=True),
        sa.Column("budget_inr", sa.Numeric(12, 4), nullable=False, server_default="1000.0000"),
        sa.Column("spent_inr", sa.Numeric(12, 4), nullable=False, server_default="0.0000"),
        sa.Column("token_limit", sa.BigInteger(), nullable=True),
        sa.Column("tokens_used", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "routing_policies",
        sa.Column("team_id", postgresql.UUID(as_uuid=False), sa.ForeignKey("teams.id"), primary_key=True),
        sa.Column("strategy", sa.String(length=32), nullable=False, server_default="cheapest"),
        sa.Column("blocked_topics", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "provider_usage",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_inr", sa.Numeric(12, 6), nullable=False, server_default="0.000000"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "usage_records",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("request_id", sa.String(length=64), nullable=False, unique=True),
        sa.Column("team_id", postgresql.UUID(as_uuid=False), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("api_key_id", postgresql.UUID(as_uuid=False), sa.ForeignKey("api_keys.id"), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("token_source", sa.String(length=16), nullable=False, server_default="provider"),
        sa.Column("cost_inr", sa.Numeric(12, 6), nullable=False, server_default="0.000000"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("usage_records")
    op.drop_table("provider_usage")
    op.drop_table("routing_policies")
    op.drop_table("team_budgets")
    op.drop_table("api_keys")
