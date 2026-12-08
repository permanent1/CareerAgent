"""Explicit member catalogue; personal imports stay isolated by default."""

import sqlalchemy as sa
from alembic import op

revision = "0011_member_jobs"
down_revision = "0010_username_registration"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column(
            "shared_with_members", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )
    op.add_column("jobs", sa.Column("member_shared_from_version", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "member_shared_from_version")
    op.drop_column("jobs", "shared_with_members")
