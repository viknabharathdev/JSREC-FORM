"""Bind approval decisions to immutable private signature versions."""

from alembic import op
import sqlalchemy as sa


revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def _sqlite():
    return op.get_context().dialect.name == "sqlite"


def _history_triggers():
    # SQLite drops the old triggers when a batch operation rebuilds the table.
    if _sqlite():
        for action in ("UPDATE", "DELETE"):
            op.execute(f"CREATE TRIGGER approval_decision_no_{action.lower()} BEFORE {action} "
                       "ON approval_decision FOR EACH ROW "
                       "BEGIN SELECT RAISE(ABORT, 'Approval history is append-only'); END")


def upgrade():
    op.create_table(
        "signature_version",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("reviewer_id", sa.Integer(), sa.ForeignKey("faculty.id"), nullable=False),
        sa.Column("storage_key", sa.String(32), nullable=False, unique=True),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("activated_at", sa.DateTime(), nullable=False),
        sa.Column("active_slot", sa.Integer()),
        sa.UniqueConstraint("id", "reviewer_id", name="uq_signature_version_owner"),
        sa.UniqueConstraint("reviewer_id", "active_slot", name="uq_signature_version_active"),
        sa.CheckConstraint("active_slot IS NULL OR active_slot = 1", name="ck_signature_version_active"),
    )
    with op.batch_alter_table("approval_decision") as batch:
        batch.add_column(sa.Column("signature_version_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_approval_decision_signature_owner", "signature_version",
            ["signature_version_id", "reviewer_id"], ["id", "reviewer_id"],
        )
        batch.create_index("ix_approval_decision_signature_owner", ["signature_version_id", "reviewer_id"])
        batch.create_check_constraint("ck_approval_decision_signature",
                                      "decision = 'approve' OR signature_version_id IS NULL")
    _history_triggers()

    allowed_update = (
        "OLD.active_slot IS NOT NULL AND OLD.active_slot = 1 AND NEW.active_slot IS NULL AND "
        + " AND ".join(f"NEW.{field} = OLD.{field}" for field in
                       ("id", "reviewer_id", "storage_key", "sha256", "created_at", "activated_at"))
    )
    missing = "NEW.decision = 'approve' AND NEW.signature_version_id IS NULL"
    for table, name, event, condition, message in (
        ("signature_version", "signature_version_protect_update", "UPDATE",
         f"NOT ({allowed_update})", "Signature versions may only be deactivated"),
        ("signature_version", "signature_version_protect_delete", "DELETE",
         "1 = 1", "Signature versions are retained"),
        ("approval_decision", "approval_decision_require_signature", "INSERT",
         missing, "New approvals require a signature"),
    ):
        statement = f"CREATE TRIGGER {name} BEFORE {event} ON {table} FOR EACH ROW "
        if _sqlite():
            statement += f"WHEN {condition} BEGIN SELECT RAISE(ABORT, '{message}'); END"
        else:
            statement += f"BEGIN IF {condition} THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '{message}'; END IF; END"
        op.execute(statement)


def downgrade():
    if op.get_bind().execute(sa.text("SELECT id FROM signature_version LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while recorded signature versions exist.")
    op.execute("DROP TRIGGER approval_decision_require_signature")
    with op.batch_alter_table("approval_decision") as batch:
        batch.drop_constraint("ck_approval_decision_signature", type_="check")
        batch.drop_constraint("fk_approval_decision_signature_owner", type_="foreignkey")
        batch.drop_index("ix_approval_decision_signature_owner")
        batch.drop_column("signature_version_id")
    _history_triggers()
    op.drop_table("signature_version")
