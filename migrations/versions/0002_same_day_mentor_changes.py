"""Preserve same-day mentor assignment changes."""

from alembic import op
import sqlalchemy as sa


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _change_constraints(restore=False):
    old_dates = "ends_on IS NULL OR starts_on < ends_on"
    dates = old_dates if restore else "ends_on IS NULL OR starts_on <= ends_on"
    if op.get_context().dialect.name == "sqlite":
        # Generated columns are recalculated by SQLite during the table copy.
        # Alembic's batch copy otherwise includes the generated column in INSERT.
        with op.batch_alter_table("mentor_assignment") as batch:
            batch.drop_constraint("uq_mentor_assignment_active", type_="unique")
            batch.drop_column("active_slot")
            batch.add_column(sa.Column(
                "active_slot", sa.Integer(),
                sa.Computed("CASE WHEN ends_on IS NULL THEN 1 ELSE NULL END", persisted=True),
            ))
            batch.create_unique_constraint(
                "uq_mentor_assignment_active", ["student_id", "academic_year_id", "active_slot"]
            )
            batch.drop_constraint("ck_mentor_assignment_dates", type_="check")
            batch.create_check_constraint("ck_mentor_assignment_dates", dates)
            if restore:
                batch.create_unique_constraint(
                    "uq_mentor_assignment_start", ["student_id", "academic_year_id", "starts_on"]
                )
            else:
                batch.drop_constraint("uq_mentor_assignment_start", type_="unique")
    else:
        with op.batch_alter_table("mentor_assignment") as batch:
            batch.drop_constraint("ck_mentor_assignment_dates", type_="check")
            batch.create_check_constraint("ck_mentor_assignment_dates", dates)
            if restore:
                batch.create_unique_constraint(
                    "uq_mentor_assignment_start", ["student_id", "academic_year_id", "starts_on"]
                )
            else:
                batch.drop_constraint("uq_mentor_assignment_start", type_="unique")


def upgrade():
    _change_constraints()


def downgrade():
    # Check before altering constraints because MySQL DDL commits implicitly.
    conflict = op.get_bind().execute(sa.text("""
        SELECT id FROM mentor_assignment WHERE starts_on = ends_on
        UNION ALL
        SELECT MIN(id) FROM mentor_assignment
        GROUP BY student_id, academic_year_id, starts_on HAVING COUNT(*) > 1
        LIMIT 1
    """)).first()
    if conflict:
        raise RuntimeError("Revision 0001 cannot represent existing same-day mentor history.")
    _change_constraints(restore=True)
