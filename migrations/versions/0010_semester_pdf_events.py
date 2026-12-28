"""Preserve semester PDF permissions and delivery history."""

from alembic import op
import sqlalchemy as sa


revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "semester_pdf_event",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sheet_id", sa.Integer(), sa.ForeignKey("semester_sheet.id"), nullable=False),
        sa.Column("class_folder_id", sa.Integer(), sa.ForeignKey("class_folder.id")),
        sa.Column("advisor_id", sa.Integer(), sa.ForeignKey("faculty.id")),
        sa.Column("action", sa.String(12), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "(action IN ('enable', 'disable') AND advisor_id IS NOT NULL AND class_folder_id IS NOT NULL) OR "
            "(action = 'download' AND advisor_id IS NULL AND class_folder_id IS NULL)",
            name="ck_semester_pdf_event_action",
        ),
    )
    op.create_index("ix_semester_pdf_event_sheet_id", "semester_pdf_event", ["sheet_id"])
    for event in ("UPDATE", "DELETE"):
        statement = (
            f"CREATE TRIGGER semester_pdf_event_no_{event.lower()} BEFORE {event} "
            "ON semester_pdf_event FOR EACH ROW "
        )
        if op.get_context().dialect.name == "sqlite":
            statement += "BEGIN SELECT RAISE(ABORT, 'PDF permission and download history is append-only'); END"
        else:
            statement += "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'PDF permission and download history is append-only'"
        op.execute(statement)


def downgrade():
    if op.get_bind().execute(sa.text("SELECT id FROM semester_pdf_event LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while semester PDF permission or download history exists.")
    op.drop_table("semester_pdf_event")
