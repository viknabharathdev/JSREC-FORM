"""Track department archives and private, temporary roster drafts."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import MEDIUMTEXT

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("department_archive",
                    sa.Column("department_id", sa.Integer(), sa.ForeignKey("department.id"), primary_key=True),
                    sa.Column("archived_at", sa.DateTime(), nullable=False))
    op.create_table("roster_import_draft",
                    sa.Column("id", sa.Integer(), primary_key=True),
                    sa.Column("actor_id", sa.Integer(), sa.ForeignKey("account.id"), nullable=False),
                    sa.Column("content", sa.Text().with_variant(MEDIUMTEXT(), "mysql"), nullable=False),
                    sa.Column("expires_at", sa.DateTime(), nullable=False))
    op.create_index("ix_roster_import_draft_actor_id", "roster_import_draft", ["actor_id"])
    op.create_index("ix_roster_import_draft_expires_at", "roster_import_draft", ["expires_at"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM department_archive LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade with archived departments.")
    op.drop_table("roster_import_draft")
    op.drop_table("department_archive")
