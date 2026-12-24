"""Allow a cohort-specific semester number for the official printed header."""

from alembic import op
import sqlalchemy as sa


revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "semester_number",
        sa.Column("semester_id", sa.Integer(), sa.ForeignKey("semester.id"), primary_key=True),
        sa.Column("year_level_id", sa.Integer(), sa.ForeignKey("year_level.id"), primary_key=True),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.CheckConstraint("number > 0", name="ck_semester_number_positive"),
    )
    op.create_index("ix_semester_number_year_level_id", "semester_number", ["year_level_id"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT number FROM semester_number LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while cohort semester numbers are configured.")
    op.drop_table("semester_number")
