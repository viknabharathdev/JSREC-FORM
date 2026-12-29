"""Add the private institutional notification inbox."""
from alembic import op
import sqlalchemy as sa

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "notification",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("account.id"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("application_id", sa.Integer(), sa.ForeignKey("application.id")),
        sa.Column("stage", sa.String(10)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("read_at", sa.DateTime()),
    )
    op.create_index("ix_notification_inbox", "notification", ["account_id", "read_at", "id"])
    op.create_index("ix_notification_application_id", "notification", ["application_id"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM notification LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while notification records exist.")
    op.drop_table("notification")
