"""Persist the originating W3C trace context for asynchronous research.

Revision ID: 0005_runtime_tracing
Revises: 0005_research
"""

import sqlalchemy as sa
from alembic import op

revision = "0005_runtime_tracing"
down_revision = "0005_research"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("research_runs", sa.Column("traceparent", sa.String(length=55), nullable=True))


def downgrade() -> None:
    op.drop_column("research_runs", "traceparent")
