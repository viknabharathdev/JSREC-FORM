"""Add department routing and append-only sequential approval decisions."""

from datetime import timedelta

import sqlalchemy as sa
from alembic import op


revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def _backfill_class_folders():
    apps = sa.table(
        "application", sa.column("id", sa.Integer), sa.column("sheet_id", sa.Integer),
        sa.column("submitted_at", sa.DateTime), sa.column("class_folder_id", sa.Integer),
    )
    sheets = sa.table(
        "semester_sheet", sa.column("id"), sa.column("student_id"), sa.column("academic_year_id"),
    )
    enrollments = sa.table(
        "class_enrollment", sa.column("student_id"), sa.column("academic_year_id"),
        sa.column("class_folder_id", sa.Integer), sa.column("starts_on", sa.Date),
        sa.column("ends_on", sa.Date),
    )
    connection = op.get_bind()
    matches = {}
    ambiguous = set()
    rows = connection.execute(
        sa.select(apps.c.id, apps.c.submitted_at, enrollments.c.class_folder_id,
                  enrollments.c.starts_on, enrollments.c.ends_on)
        .join(sheets, apps.c.sheet_id == sheets.c.id)
        .join(enrollments, (sheets.c.student_id == enrollments.c.student_id)
              & (sheets.c.academic_year_id == enrollments.c.academic_year_id))
    )
    for app_id, submitted_at, folder_id, starts_on, ends_on in rows:
        college_date = (submitted_at + timedelta(hours=5, minutes=30)).date()
        if starts_on <= college_date and (ends_on is None or college_date < ends_on):
            if app_id in matches:
                ambiguous.add(app_id)
            matches[app_id] = folder_id
    params = [{"target_id": app_id, "class_folder_id": folder_id}
              for app_id, folder_id in matches.items() if app_id not in ambiguous]
    if params:
        connection.execute(apps.update().where(apps.c.id == sa.bindparam("target_id")), params)


def upgrade():
    op.create_table(
        "department_hod",
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("department.id"), primary_key=True),
        sa.Column("faculty_id", sa.Integer(), sa.ForeignKey("faculty.id"), nullable=False),
    )
    op.create_index("ix_department_hod_faculty_id", "department_hod", ["faculty_id"])
    with op.batch_alter_table("application") as batch:
        batch.add_column(sa.Column("class_folder_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("hod_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_application_class_folder", "class_folder", ["class_folder_id"], ["id"])
        batch.create_foreign_key("fk_application_hod", "faculty", ["hod_id"], ["id"])
        batch.create_index("ix_application_class_folder_id", ["class_folder_id"])
        batch.create_index("ix_application_hod_id", ["hod_id"])
    _backfill_class_folders()

    op.create_table(
        "approval_decision",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("application_id", sa.Integer(), sa.ForeignKey("application.id"), nullable=False),
        sa.Column("stage", sa.String(8), nullable=False),
        sa.Column("reviewer_id", sa.Integer(), sa.ForeignKey("faculty.id"), nullable=False),
        sa.Column("decision", sa.String(8), nullable=False),
        sa.Column("previous_status", sa.String(24), nullable=False),
        sa.Column("resulting_status", sa.String(24), nullable=False),
        sa.Column("remarks", sa.String(1000)),
        sa.Column("decided_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("application_id", "stage", name="uq_approval_decision_application_stage"),
        sa.CheckConstraint("decision IN ('approve', 'reject')", name="ck_approval_decision_choice"),
        sa.CheckConstraint(
            "decision <> 'reject' OR (resulting_status = 'rejected' "
            "AND remarks IS NOT NULL AND LENGTH(TRIM(remarks)) > 0)",
            name="ck_approval_decision_rejection",
        ),
        sa.CheckConstraint(
            "(stage = 'mentor' AND previous_status = 'pending_mentor' "
            "AND (decision = 'reject' OR resulting_status = 'pending_advisor')) OR "
            "(stage = 'advisor' AND previous_status = 'pending_advisor' "
            "AND (decision = 'reject' OR resulting_status = 'pending_hod')) OR "
            "(stage = 'hod' AND previous_status = 'pending_hod' "
            "AND (decision = 'reject' OR resulting_status = 'approved'))",
            name="ck_approval_decision_transition",
        ),
    )
    op.create_index("ix_approval_decision_reviewer_id", "approval_decision", ["reviewer_id"])
    if op.get_context().dialect.name == "sqlite":
        reject = "BEGIN SELECT RAISE(ABORT, 'Approval history is append-only'); END"
    else:
        reject = "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Approval history is append-only'"
    for action in ("UPDATE", "DELETE"):
        op.execute(
            f"CREATE TRIGGER approval_decision_no_{action.lower()} BEFORE {action} "
            f"ON approval_decision FOR EACH ROW {reject}"
        )


def downgrade():
    connection = op.get_bind()
    if connection.execute(sa.text("SELECT id FROM approval_decision LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while recorded approval decisions exist.")
    for action in ("update", "delete"):
        op.execute(f"DROP TRIGGER approval_decision_no_{action}")
    op.drop_table("approval_decision")
    with op.batch_alter_table("application") as batch:
        batch.drop_constraint("fk_application_class_folder", type_="foreignkey")
        batch.drop_constraint("fk_application_hod", type_="foreignkey")
        batch.drop_index("ix_application_class_folder_id")
        batch.drop_index("ix_application_hod_id")
        batch.drop_column("class_folder_id")
        batch.drop_column("hod_id")
    op.drop_table("department_hod")
