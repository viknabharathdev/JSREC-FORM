"""Add verified student registration contacts and invitations."""

from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "student_registration",
        sa.Column("student_id", sa.Integer(), sa.ForeignKey("student.id"), primary_key=True),
        sa.Column("college_email", sa.String(254), nullable=False, unique=True),
        sa.Column("enrollment_id", sa.Integer(), sa.ForeignKey("class_enrollment.id")),
        sa.Column("invitation_digest", sa.String(64), unique=True),
        sa.Column("expires_at", sa.DateTime()),
        sa.Column("consumed_at", sa.DateTime()),
    )


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM student_registration LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while verified registration contacts exist.")
    op.drop_table("student_registration")
