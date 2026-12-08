"""Keep one subscription per user and specific job."""

from alembic import op

revision = "0007a_subscription_target_unique"
down_revision = "0007_actions_notifications"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("LOCK TABLE subscriptions IN SHARE ROW EXCLUSIVE MODE")
    op.execute("""
        WITH ranked AS (
            SELECT id, row_number() OVER (
                PARTITION BY user_id, target_job_id
                ORDER BY enabled DESC, created_at, id
            ) AS preference
            FROM subscriptions WHERE target_job_id IS NOT NULL
        )
        DELETE FROM subscriptions
        USING ranked
        WHERE subscriptions.id = ranked.id AND ranked.preference > 1
    """)
    op.create_unique_constraint(
        "uq_subscriptions_user_target", "subscriptions", ["user_id", "target_job_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_subscriptions_user_target", "subscriptions", type_="unique")
