"""Add gateway_traces table for PII-safe async observability.

Revision ID: 0005_async_tracing
Revises: 0004_prompts_and_evals
Create Date: 2026-12-22
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0005_async_tracing"
down_revision: Union[str, None] = "0004_prompts_and_evals"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "gateway_traces",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("trace_id", sa.String(length=64), nullable=False, unique=True),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("team_id", sa.String(length=64), nullable=False),
        sa.Column("api_key_id", sa.String(length=64), nullable=False),
        sa.Column("selected_route", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_inr", sa.Numeric(12, 6), nullable=False, server_default="0.000000"),
        sa.Column("cost_source", sa.String(length=16), nullable=False, server_default="estimated"),
        sa.Column("latency_ms", sa.Numeric(10, 2), nullable=False, server_default="0.00"),
        sa.Column("cache_status", sa.String(length=16), nullable=False, server_default="MISS"),
        sa.Column("fallback_events", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_status", sa.Integer(), nullable=True),
        sa.Column("prompt_version", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_gateway_traces_trace_id", "gateway_traces", ["trace_id"])
    op.create_index("ix_gateway_traces_team_id", "gateway_traces", ["team_id"])
    op.create_index("ix_gateway_traces_created_at", "gateway_traces", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_gateway_traces_created_at", table_name="gateway_traces")
    op.drop_index("ix_gateway_traces_team_id", table_name="gateway_traces")
    op.drop_index("ix_gateway_traces_trace_id", table_name="gateway_traces")
    op.drop_table("gateway_traces")
