"""Add Leave and OD applications to semester sheets."""

from alembic import op
import sqlalchemy as sa


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "application",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sheet_id", sa.Integer(), sa.ForeignKey("semester_sheet.id"), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("from_date", sa.Date(), nullable=False),
        sa.Column("to_date", sa.Date(), nullable=False),
        sa.Column("description", sa.String(500), nullable=False),
        sa.Column("mentor_informed", sa.Boolean(), nullable=False),
        sa.Column("advisor_informed", sa.Boolean(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending_mentor"),
        sa.Column("mentor_id", sa.Integer(), sa.ForeignKey("faculty.id"), nullable=False),
        sa.Column("advisor_id", sa.Integer(), sa.ForeignKey("faculty.id"), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.UniqueConstraint("sheet_id", "request_digest", name="uq_application_sheet_request"),
        sa.CheckConstraint("from_date <= to_date", name="ck_application_dates"),
        sa.CheckConstraint("kind IN ('leave', 'od')", name="ck_application_kind"),
        sa.CheckConstraint(
            "status IN ('pending_mentor', 'pending_advisor', 'pending_hod', 'approved', 'rejected')",
            name="ck_application_status",
        ),
    )
    op.create_index("ix_application_mentor_id", "application", ["mentor_id"])
    op.create_index("ix_application_advisor_id", "application", ["advisor_id"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT id FROM application LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while semester applications exist.")
    op.drop_table("application")
