"""Add institutional accounts, revocable sessions, and authentication history."""

from alembic import op
import sqlalchemy as sa


revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "account",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("identifier", sa.String(48), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(10), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("student_id", sa.Integer(), sa.ForeignKey("student.id"), unique=True),
        sa.Column("faculty_id", sa.Integer(), sa.ForeignKey("faculty.id"), unique=True),
        sa.Column("department_id", sa.Integer(), sa.ForeignKey("department.id")),
        sa.Column("mentor_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.CheckConstraint(
            "(role = 'student' AND student_id IS NOT NULL AND faculty_id IS NULL "
            "AND department_id IS NULL AND mentor_enabled = FALSE) OR "
            "(role = 'faculty' AND student_id IS NULL AND faculty_id IS NOT NULL) OR "
            "(role = 'hod' AND student_id IS NULL AND faculty_id IS NOT NULL "
            "AND department_id IS NOT NULL AND mentor_enabled = FALSE)",
            name="ck_account_role_profile",
        ),
    )
    op.create_table(
        "account_session",
        sa.Column("token_digest", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("account.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime()),
    )
    op.create_index("ix_account_session_account_id", "account_session", ["account_id"])
    op.create_table(
        "auth_throttle",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("bucket", sa.Integer(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
    )
    op.create_table(
        "auth_event",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("account.id")),
        sa.Column("role", sa.String(10), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("network_key", sa.String(64)),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_auth_event_account_id", "auth_event", ["account_id"])
    for event in ("UPDATE", "DELETE"):
        statement = f"CREATE TRIGGER auth_event_no_{event.lower()} BEFORE {event} ON auth_event FOR EACH ROW "
        if op.get_context().dialect.name == "sqlite":
            statement += "BEGIN SELECT RAISE(ABORT, 'Authentication history is append-only'); END"
        else:
            statement += "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Authentication history is append-only'"
        op.execute(statement)


def downgrade():
    connection = op.get_bind()
    if (connection.execute(sa.text("SELECT id FROM auth_event LIMIT 1")).first()
            or connection.execute(sa.text("SELECT id FROM account LIMIT 1")).first()):
        raise RuntimeError("Cannot downgrade while institutional accounts or authentication history exist.")
    op.drop_table("auth_event")
    op.drop_table("auth_throttle")
    op.drop_table("account_session")
    op.drop_table("account")
