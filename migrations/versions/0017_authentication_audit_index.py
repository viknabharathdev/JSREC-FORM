"""Index authentication audit events by timestamp for the administrative view."""
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_auth_event_occurred_at", "auth_event", ["occurred_at"])


def downgrade():
    op.drop_index("ix_auth_event_occurred_at", table_name="auth_event")
