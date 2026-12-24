"""Add stage-specific fines and append-only manual payment records."""

from alembic import op
import sqlalchemy as sa


revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


HISTORY_TABLES = ("payment_declaration", "payment_verification")


def upgrade():
    op.create_table(
        "fine",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("application_id", sa.Integer(), sa.ForeignKey("application.id"), nullable=False),
        sa.Column("stage", sa.String(8), nullable=False),
        sa.Column("reviewer_id", sa.Integer(), sa.ForeignKey("faculty.id"), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("assigned_at", sa.DateTime(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="outstanding"),
        sa.UniqueConstraint("application_id", "stage", name="uq_fine_application_stage"),
        sa.CheckConstraint("stage IN ('mentor', 'advisor')", name="ck_fine_stage"),
        sa.CheckConstraint("amount > 0", name="ck_fine_amount"),
        sa.CheckConstraint("LENGTH(TRIM(reason)) > 0", name="ck_fine_reason"),
        sa.CheckConstraint(
            "status IN ('outstanding', 'pending_verification', 'verified')", name="ck_fine_status"
        ),
    )
    op.create_index("ix_fine_reviewer_id", "fine", ["reviewer_id"])
    op.create_index("ix_fine_status", "fine", ["status"])
    op.create_table(
        "payment_declaration",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("fine_id", sa.Integer(), sa.ForeignKey("fine.id"), nullable=False),
        sa.Column("method", sa.String(16), nullable=False),
        sa.Column("reference", sa.String(120)),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("remarks", sa.String(1000)),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "method IN ('cash', 'bank_transfer', 'other')", name="ck_payment_declaration_method"
        ),
        sa.CheckConstraint(
            "method <> 'bank_transfer' OR (reference IS NOT NULL AND LENGTH(TRIM(reference)) > 0)",
            name="ck_payment_declaration_reference",
        ),
    )
    op.create_index("ix_payment_declaration_fine_id", "payment_declaration", ["fine_id"])
    op.create_table(
        "payment_verification",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("declaration_id", sa.Integer(), sa.ForeignKey("payment_declaration.id"), nullable=False, unique=True),
        sa.Column("reviewer_id", sa.Integer(), sa.ForeignKey("faculty.id"), nullable=False),
        sa.Column("decision", sa.String(8), nullable=False),
        sa.Column("reason", sa.String(1000)),
        sa.Column("decided_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "decision IN ('verified', 'rejected')", name="ck_payment_verification_decision"
        ),
        sa.CheckConstraint(
            "decision <> 'rejected' OR (reason IS NOT NULL AND LENGTH(TRIM(reason)) > 0)",
            name="ck_payment_verification_reason",
        ),
    )
    op.create_index("ix_payment_verification_reviewer_id", "payment_verification", ["reviewer_id"])
    if op.get_context().dialect.name == "sqlite":
        reject = "BEGIN SELECT RAISE(ABORT, 'Payment history is append-only'); END"
    else:
        reject = "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Payment history is append-only'"
    for table in HISTORY_TABLES:
        for action in ("UPDATE", "DELETE"):
            op.execute(f"CREATE TRIGGER {table}_no_{action.lower()} BEFORE {action} "
                       f"ON {table} FOR EACH ROW {reject}")


def downgrade():
    if op.get_bind().execute(sa.text("SELECT id FROM fine LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while recorded fines exist.")
    for table in reversed(HISTORY_TABLES):
        for action in ("update", "delete"):
            op.execute(f"DROP TRIGGER {table}_no_{action}")
        op.drop_table(table)
    op.drop_table("fine")
