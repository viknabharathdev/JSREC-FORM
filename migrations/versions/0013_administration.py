"""Support institutional administrators without changing existing identities."""

from alembic import op
import sqlalchemy as sa


revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

PRIOR_ROLES = (
    "(role = 'student' AND student_id IS NOT NULL AND faculty_id IS NULL "
    "AND department_id IS NULL AND mentor_enabled = FALSE) OR "
    "(role = 'faculty' AND student_id IS NULL AND faculty_id IS NOT NULL) OR "
    "(role = 'hod' AND student_id IS NULL AND faculty_id IS NOT NULL "
    "AND department_id IS NOT NULL AND mentor_enabled = FALSE)"
)
ADMIN_ROLE = (
    " OR (role = 'admin' AND student_id IS NULL AND faculty_id IS NULL "
    "AND department_id IS NULL AND mentor_enabled = FALSE)"
)


def change_roles(expression):
    connection = op.get_bind()
    if connection.dialect.name != "sqlite":
        # Change both constraints in a single statement on MySQL.
        op.execute("ALTER TABLE account DROP CHECK ck_account_role_profile, "
                   f"ADD CONSTRAINT ck_account_role_profile CHECK ({expression})")
        return
    # SQLite requires rebuilding this table. Foreign keys must be disabled
    # outside a transaction; validate them before committing the rebuild.
    with op.get_context().autocommit_block():
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.exec_driver_sql("BEGIN")
        try:
            with op.batch_alter_table("account") as batch:
                batch.drop_constraint("ck_account_role_profile", type_="check")
                batch.create_check_constraint("ck_account_role_profile", expression)
            if connection.exec_driver_sql("PRAGMA foreign_key_check").first():
                raise RuntimeError("Account migration would invalidate existing foreign keys.")
            connection.exec_driver_sql("COMMIT")
        except BaseException:
            connection.exec_driver_sql("ROLLBACK")
            raise
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")


def upgrade():
    change_roles(PRIOR_ROLES + ADMIN_ROLE)
    op.create_table(
        "administrator",
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("account.id"), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("scopes", sa.String(100), nullable=False),
    )
    op.create_table(
        "administrative_event",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("account.id")),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("subject", sa.String(120), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_administrative_event_actor_id", "administrative_event", ["actor_id"])
    op.create_index("ix_administrative_event_occurred_at", "administrative_event", ["occurred_at"])
    op.create_table(
        "institutional_setting",
        sa.Column("key", sa.String(32), primary_key=True),
        sa.Column("value", sa.String(32), nullable=False),
    )
    for action in ("UPDATE", "DELETE"):
        trigger = f"CREATE TRIGGER administrative_event_no_{action.lower()} BEFORE {action} ON administrative_event FOR EACH ROW "
        if op.get_bind().dialect.name == "sqlite":
            trigger += "BEGIN SELECT RAISE(ABORT, 'Administrative history is append-only'); END"
        else:
            trigger += "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Administrative history is append-only'"
        op.execute(trigger)


def downgrade():
    connection = op.get_bind()
    for query in ("SELECT 1 FROM account WHERE role = 'admin'", "SELECT 1 FROM administrative_event",
                  "SELECT 1 FROM institutional_setting"):
        if connection.execute(sa.text(query + " LIMIT 1")).first():
            raise RuntimeError("Cannot downgrade while administrative accounts, settings or history exist.")
    op.drop_table("institutional_setting")
    op.drop_table("administrative_event")
    op.drop_table("administrator")
    change_roles(PRIOR_ROLES)
