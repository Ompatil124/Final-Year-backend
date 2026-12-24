"""push subscriptions

Revision ID: a41c7e90d2b5
Revises: 6ed4064158b6
"""
from alembic import op
import sqlalchemy as sa

revision = "a41c7e90d2b5"
down_revision = "6ed4064158b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The app's startup (create_all) may already have made it.
    op.create_table(
        "push_subscriptions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("endpoint", sa.String(1024), nullable=False, unique=True),
        sa.Column("p256dh", sa.String(128), nullable=False),
        sa.Column("auth", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        if_not_exists=True,
    )
    op.create_index("ix_push_subscriptions_user_id", "push_subscriptions", ["user_id"], if_not_exists=True)


def downgrade() -> None:
    op.drop_table("push_subscriptions")
