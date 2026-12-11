"""Add independent collaborative recommendation consent and interaction indexes."""

import sqlalchemy as sa
from alembic import op

revision = "0013_collab_recs"
down_revision = "0012_profile_resume"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "profiles",
        sa.Column(
            "collaborative_recommendations", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.create_index("ix_saved_jobs_collaborative_job", "saved_jobs", ["job_id", "created_at"])
    op.create_index(
        "ix_applications_collaborative_job",
        "applications",
        ["job_id", "user_id"],
        postgresql_where=sa.text("job_id IS NOT NULL AND NOT is_archived"),
    )


def downgrade() -> None:
    op.drop_index("ix_applications_collaborative_job", table_name="applications")
    op.drop_index("ix_saved_jobs_collaborative_job", table_name="saved_jobs")
    op.drop_column("profiles", "collaborative_recommendations")
