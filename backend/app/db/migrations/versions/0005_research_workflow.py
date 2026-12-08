"""Add research inputs, reruns and durable workflow task results.

Revision ID: 0005_research_workflow
Revises: 0005_runtime_tracing
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005_research_workflow"
down_revision = "0005_runtime_tracing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("research_runs", sa.Column("research_input", JSONB()))
    op.add_column("research_runs", sa.Column("parent_run_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_research_retry_parent",
        "research_runs",
        "research_runs",
        ["parent_run_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "research_runs", sa.Column("tool_calls", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column("research_tasks", sa.Column("result_summary", JSONB()))
    op.add_column("research_tasks", sa.Column("stage", sa.String(24)))
    op.drop_constraint("claim_evidence_evidence_id_fkey", "claim_evidence", type_="foreignkey")
    op.create_foreign_key(
        "claim_evidence_evidence_id_fkey",
        "claim_evidence",
        "job_evidence",
        ["evidence_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("claim_evidence_evidence_id_fkey", "claim_evidence", type_="foreignkey")
    op.create_foreign_key(
        "claim_evidence_evidence_id_fkey", "claim_evidence", "job_evidence", ["evidence_id"], ["id"]
    )
    op.drop_column("research_tasks", "stage")
    op.drop_column("research_tasks", "result_summary")
    op.drop_column("research_runs", "tool_calls")
    op.drop_constraint("fk_research_retry_parent", "research_runs", type_="foreignkey")
    op.drop_column("research_runs", "parent_run_id")
    op.drop_column("research_runs", "research_input")
