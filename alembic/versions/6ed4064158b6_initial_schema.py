"""initial_schema

Revision ID: 6ed4064158b6
Revises:
Create Date: 2026-09-08

Creates all 11 CivicQueue tables:
  users, organizations, departments, services, counters,
  queue_tokens, notifications, support_tickets, complaints,
  chat_messages, knowledge_base
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "6ed4064158b6"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── users ─────────────────────────────────────────────────────────────────
    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column(
            "role",
            sa.Enum("Student", "Citizen", "Staff", "Administrator", name="userrole"),
            nullable=False,
            server_default="Student",
        ),
        sa.Column("phone", sa.String(50), nullable=True),
        sa.Column("location", sa.String(255), nullable=True),
        sa.Column("notification_pref", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("email_updates_pref", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now()),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    # ── organizations ─────────────────────────────────────────────────────────
    op.create_table(
        "organizations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column(
            "type",
            sa.Enum("College", "Hospital", "Government", "Bank", "University", name="orgtype"),
            nullable=False,
        ),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("city", sa.String(100), nullable=False),
        sa.Column("state", sa.String(100), nullable=False),
        sa.Column("total_counters", sa.Integer(), nullable=False, server_default="12"),
        sa.Column("active_counters", sa.Integer(), nullable=False, server_default="11"),
        sa.Column("crowd_status", sa.String(50), nullable=False, server_default="Moderate"),
        sa.Column("is_open", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("operating_hours", sa.String(100), nullable=False, server_default="Mon-Sat 8:30 AM - 5:00 PM"),
        sa.Column("total_visitors_today", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_organizations_name", "organizations", ["name"])
    op.create_index("ix_organizations_city", "organizations", ["city"])

    # ── departments ───────────────────────────────────────────────────────────
    op.create_table(
        "departments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("building_floor", sa.String(100), nullable=False, server_default="Ground Floor"),
        sa.Column("hall_name", sa.String(100), nullable=False, server_default="Main Administrative Hall"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_departments_organization_id", "departments", ["organization_id"])

    # ── services ──────────────────────────────────────────────────────────────
    op.create_table(
        "services",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("department_id", sa.String(36), sa.ForeignKey("departments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("category", sa.String(100), nullable=False),
        sa.Column("token_prefix", sa.String(10), nullable=False, server_default="A"),
        sa.Column("avg_service_time_mins", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("tone", sa.String(50), nullable=False, server_default="amber"),
        sa.Column("icon_name", sa.String(50), nullable=False, server_default="FileCheck2"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_services_organization_id", "services", ["organization_id"])
    op.create_index("ix_services_name", "services", ["name"])

    # ── counters ──────────────────────────────────────────────────────────────
    op.create_table(
        "counters",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("department_id", sa.String(36), sa.ForeignKey("departments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("service_id", sa.String(36), sa.ForeignKey("services.id", ondelete="SET NULL"), nullable=True),
        sa.Column("counter_number", sa.String(20), nullable=False),
        sa.Column("operator_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("current_token_id", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_counters_organization_id", "counters", ["organization_id"])

    # ── queue_tokens ──────────────────────────────────────────────────────────
    op.create_table(
        "queue_tokens",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(36), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("service_id", sa.String(36), sa.ForeignKey("services.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("counter_id", sa.String(36), sa.ForeignKey("counters.id", ondelete="SET NULL"), nullable=True),
        sa.Column("token_code", sa.String(20), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("pass_ref_code", sa.String(50), nullable=False, unique=True),
        sa.Column(
            "status",
            sa.Enum("waiting", "next", "serving", "completed", "cancelled", "grace_period", name="tokenstatus"),
            nullable=False,
            server_default="waiting",
        ),
        sa.Column("est_wait_minutes", sa.Integer(), nullable=False, server_default="8"),
        sa.Column("joined_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("called_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("serving_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("grace_expiry", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_queue_tokens_service_id", "queue_tokens", ["service_id"])
    op.create_index("ix_queue_tokens_user_id", "queue_tokens", ["user_id"])
    op.create_index("ix_queue_tokens_status", "queue_tokens", ["status"])
    op.create_index("ix_queue_tokens_token_code", "queue_tokens", ["token_code"])
    op.create_index("ix_queue_tokens_pass_ref_code", "queue_tokens", ["pass_ref_code"], unique=True)

    # ── notifications ─────────────────────────────────────────────────────────
    op.create_table(
        "notifications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("icon_name", sa.String(50), nullable=False, server_default="Zap"),
        sa.Column("tone", sa.String(50), nullable=False, server_default="amber"),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
    op.create_index("ix_notifications_is_read", "notifications", ["is_read"])

    # ── support_tickets ───────────────────────────────────────────────────────
    op.create_table(
        "support_tickets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("ticket_ref", sa.String(50), nullable=False, unique=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "issue_type",
            sa.Enum("Counter Delay", "Kiosk Error", "Missed Token", "Wrong Department", name="ticketcategory"),
            nullable=False,
        ),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(50), nullable=False, server_default="OPEN"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_support_tickets_user_id", "support_tickets", ["user_id"])
    op.create_index("ix_support_tickets_ticket_ref", "support_tickets", ["ticket_ref"], unique=True)

    # ── complaints ────────────────────────────────────────────────────────────
    op.create_table(
        "complaints",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("complaint_ref", sa.String(50), nullable=False, unique=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "category",
            sa.Enum(
                "Service Desk Conduct",
                "Accessibility Support",
                "Privacy Concern",
                "Facility Conditions",
                name="complaintcategory",
            ),
            nullable=False,
        ),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(50), nullable=False, server_default="PENDING"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_complaints_user_id", "complaints", ["user_id"])
    op.create_index("ix_complaints_complaint_ref", "complaints", ["complaint_ref"], unique=True)

    # ── chat_messages ─────────────────────────────────────────────────────────
    op.create_table(
        "chat_messages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("session_id", sa.String(100), nullable=False),
        sa.Column(
            "mode",
            sa.Enum("agent", "ai", name="chatmode"),
            nullable=False,
            server_default="agent",
        ),
        sa.Column(
            "sender",
            sa.Enum("user", "agent", "ai", name="chatsender"),
            nullable=False,
            server_default="user",
        ),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_chat_messages_user_id", "chat_messages", ["user_id"])
    op.create_index("ix_chat_messages_session_id", "chat_messages", ["session_id"])

    # ── knowledge_base ────────────────────────────────────────────────────────
    op.create_table(
        "knowledge_base",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("category", sa.String(100), nullable=False),
        sa.Column("keywords", sa.Text(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("action_label", sa.String(100), nullable=True),
        sa.Column("action_page", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("knowledge_base")
    op.drop_table("chat_messages")
    op.drop_table("complaints")
    op.drop_table("support_tickets")
    op.drop_table("notifications")
    op.drop_table("queue_tokens")
    op.drop_table("counters")
    op.drop_table("services")
    op.drop_table("departments")
    op.drop_table("organizations")
    op.drop_table("users")

    # Drop custom enum types (PostgreSQL)
    op.execute("DROP TYPE IF EXISTS userrole")
    op.execute("DROP TYPE IF EXISTS orgtype")
    op.execute("DROP TYPE IF EXISTS tokenstatus")
    op.execute("DROP TYPE IF EXISTS ticketcategory")
    op.execute("DROP TYPE IF EXISTS complaintcategory")
    op.execute("DROP TYPE IF EXISTS chatmode")
    op.execute("DROP TYPE IF EXISTS chatsender")
