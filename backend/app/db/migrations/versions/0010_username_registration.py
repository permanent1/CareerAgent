"""Invite-gated username registration; preserve existing email identities."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010_username_registration"
down_revision = "0009_application_stage_notes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("users", "email", existing_type=postgresql.CITEXT(), nullable=True)
    op.add_column("users", sa.Column("username", postgresql.CITEXT(), nullable=True))
    op.create_unique_constraint("uq_users_username", "users", ["username"])
    op.create_check_constraint(
        "ck_users_identity", "users", "username IS NOT NULL OR email IS NOT NULL"
    )
    op.create_table(
        "registration_grants",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("token_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_registration_grants_expires_at", "registration_grants", ["expires_at"])


def downgrade() -> None:
    # A rollback must never silently discard accounts with no email identity.
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM users WHERE email IS NULL")):
        raise RuntimeError(
            "Username-only accounts exist; retain this schema when rolling back code"
        )
    op.drop_table("registration_grants")
    op.drop_constraint("ck_users_identity", "users", type_="check")
    op.drop_constraint("uq_users_username", "users", type_="unique")
    op.drop_column("users", "username")
    op.alter_column("users", "email", existing_type=postgresql.CITEXT(), nullable=False)
