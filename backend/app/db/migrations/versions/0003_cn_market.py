"""Scope the public jobs board to mainland China."""

import sqlalchemy as sa
from alembic import op

revision = "0003_cn_market"
down_revision = "0003_evidence_retrieval"


def upgrade() -> None:
    op.add_column("job_sources", sa.Column("market", sa.String(2)))
    op.add_column("jobs", sa.Column("country_code", sa.String(2)))
    op.execute("UPDATE job_sources SET enabled = false WHERE slug = 'jobicy'")


def downgrade() -> None:
    op.drop_column("jobs", "country_code")
    op.drop_column("job_sources", "market")
