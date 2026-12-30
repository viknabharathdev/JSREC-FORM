"""Store staff department confirmations and academic folder archives."""

from alembic import op
import sqlalchemy as sa

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade():
    for period in ("academic_year", "semester"):
        op.create_table(
            period + "_archive",
            sa.Column(period + "_id", sa.Integer(), sa.ForeignKey(period + ".id"), primary_key=True),
            sa.Column("archived_at", sa.DateTime(), nullable=False),
        )
    op.create_table(
        "staff_department_setup",
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("account.id"), primary_key=True),
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("department.id"), nullable=False),
        sa.Column("confirmed_at", sa.DateTime()),
    )


def downgrade():
    connection = op.get_bind()
    for query in ("SELECT 1 FROM staff_department_setup",
                  "SELECT 1 FROM academic_year_archive", "SELECT 1 FROM semester_archive"):
        if connection.execute(sa.text(query + " LIMIT 1")).first():
            raise RuntimeError("Staff department confirmations and folder archives must be preserved.")
    op.drop_table("staff_department_setup")
    op.drop_table("semester_archive")
    op.drop_table("academic_year_archive")
