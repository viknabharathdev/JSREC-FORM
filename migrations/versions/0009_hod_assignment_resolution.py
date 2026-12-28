"""Record the explicit resolution of previously unassigned HOD reviews."""

from alembic import op
import sqlalchemy as sa


revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "hod_assignment_resolution",
        sa.Column("application_id", sa.Integer(), sa.ForeignKey("application.id"), primary_key=True),
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("department.id"), nullable=False),
        sa.Column("reviewer_id", sa.Integer(), sa.ForeignKey("faculty.id"), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("LENGTH(TRIM(reason)) > 0", name="ck_hod_resolution_reason"),
    )
    for event in ("UPDATE", "DELETE"):
        statement = (
            f"CREATE TRIGGER hod_resolution_no_{event.lower()} BEFORE {event} "
            "ON hod_assignment_resolution FOR EACH ROW "
        )
        if op.get_context().dialect.name == "sqlite":
            statement += "BEGIN SELECT RAISE(ABORT, 'HOD resolution history is append-only'); END"
        else:
            statement += "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'HOD resolution history is append-only'"
        op.execute(statement)


def downgrade():
    if op.get_bind().execute(sa.text("SELECT application_id FROM hod_assignment_resolution LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while HOD assignment resolution history exists.")
    op.drop_table("hod_assignment_resolution")
