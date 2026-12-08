"""Complete resume profile and asynchronous AI parsing."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012_profile_resume"
down_revision = "0011_member_jobs"
branch_labels = None
depends_on = None

FIELDS = (
    "phone",
    "contact_email",
    "current_location",
    "github_url",
    "gitee_url",
    "education_background",
    "professional_skills",
    "academic_achievements",
    "awards",
    "self_evaluation",
)


def upgrade():
    for name in FIELDS:
        op.add_column("profiles", sa.Column(name, sa.Text(), nullable=True))
    op.add_column(
        "profiles",
        sa.Column(
            "target_recruitment_types",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.execute(
        "UPDATE profiles SET target_recruitment_types = "
        "jsonb_build_array(target_recruitment_type) WHERE target_recruitment_type IS NOT NULL"
    )
    op.add_column("resumes", sa.Column("parse_run_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_resume_parse_run",
        "resumes",
        "research_runs",
        ["parse_run_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade():
    op.drop_constraint("fk_resume_parse_run", "resumes", type_="foreignkey")
    op.drop_column("resumes", "parse_run_id")
    op.drop_column("profiles", "target_recruitment_types")
    for name in reversed(FIELDS):
        op.drop_column("profiles", name)
