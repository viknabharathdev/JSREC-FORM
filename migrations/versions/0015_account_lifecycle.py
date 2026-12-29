"""Add invitation revocation, assisted recovery and optional contact details."""
from alembic import op
import sqlalchemy as sa

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("student_registration", sa.Column("revoked_at", sa.DateTime()))
    op.create_table(
        "account_recovery",
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("account.id"), primary_key=True),
        sa.Column("digest", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "account_contact",
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("account.id"), primary_key=True),
        sa.Column("phone", sa.String(32), nullable=False),
    )


def downgrade():
    connection = op.get_bind()
    for query in ("SELECT 1 FROM student_registration WHERE revoked_at IS NOT NULL",
                  "SELECT 1 FROM account_contact", "SELECT 1 FROM account_recovery"):
        if connection.execute(sa.text(query + " LIMIT 1")).first():
            raise RuntimeError("Cannot downgrade while account lifecycle records exist.")
    op.drop_table("account_contact")
    op.drop_table("account_recovery")
    with op.batch_alter_table("student_registration") as batch:
        batch.drop_column("revoked_at")
