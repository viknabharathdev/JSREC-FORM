"""Create isolated demo portal accounts without changing workspace records."""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "demo_account",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("identity_key", sa.String(24), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("session_version", sa.String(32), nullable=False),
    )


def downgrade():
    op.drop_table("demo_account")
