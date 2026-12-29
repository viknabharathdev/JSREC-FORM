"""Create academic workspace schema

Revision ID: 0001
Revises: none
Create Date: 2026-12-24 05:38:08.627504

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'academic_year',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=32), nullable=False),
        sa.Column('starts_on', sa.Date(), nullable=False),
        sa.Column('ends_on', sa.Date(), nullable=False),
        sa.CheckConstraint('starts_on < ends_on', name='ck_academic_year_dates'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
    )
    op.create_table(
        'department',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(length=32), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code'),
    )
    op.create_table(
        'faculty',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('staff_code', sa.String(length=48), nullable=False),
        sa.Column('name', sa.String(length=160), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('staff_code'),
    )
    op.create_table(
        'section',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
    )
    op.create_table(
        'student',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('registration_number', sa.String(length=48), nullable=False),
        sa.Column('name', sa.String(length=160), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('registration_number'),
    )
    with op.batch_alter_table('student', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_student_name'), ['name'], unique=False)

    op.create_table(
        'year_level',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
    )
    op.create_table(
        'class_folder',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('academic_year_id', sa.Integer(), nullable=False),
        sa.Column('department_id', sa.Integer(), nullable=False),
        sa.Column('year_level_id', sa.Integer(), nullable=False),
        sa.Column('section_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=160), nullable=False),
        sa.Column('archived_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['academic_year_id'], ['academic_year.id'], ),
        sa.ForeignKeyConstraint(['department_id'], ['department.id'], ),
        sa.ForeignKeyConstraint(['section_id'], ['section.id'], ),
        sa.ForeignKeyConstraint(['year_level_id'], ['year_level.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('academic_year_id', 'department_id', 'year_level_id', 'section_id', name='uq_class_folder_coordinates'),
        sa.UniqueConstraint('id', 'academic_year_id', name='uq_class_folder_id_year'),
    )
    with op.batch_alter_table('class_folder', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_class_folder_academic_year_id'), ['academic_year_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_class_folder_department_id'), ['department_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_class_folder_section_id'), ['section_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_class_folder_year_level_id'), ['year_level_id'], unique=False)

    op.create_table(
        'mentor_group',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('academic_year_id', sa.Integer(), nullable=False),
        sa.Column('mentor_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=160), nullable=False),
        sa.ForeignKeyConstraint(['academic_year_id'], ['academic_year.id'], ),
        sa.ForeignKeyConstraint(['mentor_id'], ['faculty.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('id', 'academic_year_id', name='uq_mentor_group_id_year'),
        sa.UniqueConstraint('mentor_id', 'academic_year_id', 'name', name='uq_mentor_group_owner_year_name'),
    )
    with op.batch_alter_table('mentor_group', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_mentor_group_academic_year_id'), ['academic_year_id'], unique=False)

    op.create_table(
        'semester',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('academic_year_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=48), nullable=False),
        sa.Column('starts_on', sa.Date(), nullable=False),
        sa.Column('ends_on', sa.Date(), nullable=False),
        sa.CheckConstraint('starts_on < ends_on', name='ck_semester_dates'),
        sa.ForeignKeyConstraint(['academic_year_id'], ['academic_year.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('academic_year_id', 'name', name='uq_semester_year_name'),
        sa.UniqueConstraint('id', 'academic_year_id', name='uq_semester_id_year'),
    )
    op.create_table(
        'student_academic_year',
        sa.Column('student_id', sa.Integer(), nullable=False),
        sa.Column('academic_year_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['academic_year_id'], ['academic_year.id'], ),
        sa.ForeignKeyConstraint(['student_id'], ['student.id'], ),
        sa.PrimaryKeyConstraint('student_id', 'academic_year_id'),
    )
    with op.batch_alter_table('student_academic_year', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_student_academic_year_academic_year_id'), ['academic_year_id'], unique=False)

    op.create_table(
        'class_advisor_assignment',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('class_folder_id', sa.Integer(), nullable=False),
        sa.Column('advisor_id', sa.Integer(), nullable=False),
        sa.Column('starts_on', sa.Date(), nullable=False),
        sa.Column('ends_on', sa.Date(), nullable=True),
        sa.Column('active_slot', sa.Integer(), sa.Computed('CASE WHEN ends_on IS NULL THEN 1 ELSE NULL END', persisted=True), nullable=True),
        sa.CheckConstraint('ends_on IS NULL OR starts_on < ends_on', name='ck_class_advisor_dates'),
        sa.ForeignKeyConstraint(['advisor_id'], ['faculty.id'], ),
        sa.ForeignKeyConstraint(['class_folder_id'], ['class_folder.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('class_folder_id', 'active_slot', name='uq_class_advisor_active'),
        sa.UniqueConstraint('class_folder_id', 'starts_on', name='uq_class_advisor_start'),
    )
    with op.batch_alter_table('class_advisor_assignment', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_class_advisor_assignment_advisor_id'), ['advisor_id'], unique=False)

    op.create_table(
        'class_enrollment',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('student_id', sa.Integer(), nullable=False),
        sa.Column('academic_year_id', sa.Integer(), nullable=False),
        sa.Column('class_folder_id', sa.Integer(), nullable=False),
        sa.Column('starts_on', sa.Date(), nullable=False),
        sa.Column('ends_on', sa.Date(), nullable=True),
        sa.Column('active_slot', sa.Integer(), sa.Computed('CASE WHEN ends_on IS NULL THEN 1 ELSE NULL END', persisted=True), nullable=True),
        sa.CheckConstraint('ends_on IS NULL OR starts_on < ends_on', name='ck_class_enrollment_dates'),
        sa.ForeignKeyConstraint(['class_folder_id', 'academic_year_id'], ['class_folder.id', 'class_folder.academic_year_id'], name='fk_class_enrollment_folder_year'),
        sa.ForeignKeyConstraint(['student_id', 'academic_year_id'], ['student_academic_year.student_id', 'student_academic_year.academic_year_id'], name='fk_class_enrollment_student_year'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('student_id', 'academic_year_id', 'active_slot', name='uq_class_enrollment_active'),
        sa.UniqueConstraint('student_id', 'academic_year_id', 'starts_on', name='uq_class_enrollment_start'),
    )
    with op.batch_alter_table('class_enrollment', schema=None) as batch_op:
        batch_op.create_index('ix_class_enrollment_folder_year', ['class_folder_id', 'academic_year_id'], unique=False)

    op.create_table(
        'mentor_assignment',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('student_id', sa.Integer(), nullable=False),
        sa.Column('academic_year_id', sa.Integer(), nullable=False),
        sa.Column('mentor_group_id', sa.Integer(), nullable=False),
        sa.Column('starts_on', sa.Date(), nullable=False),
        sa.Column('ends_on', sa.Date(), nullable=True),
        sa.Column('active_slot', sa.Integer(), sa.Computed('CASE WHEN ends_on IS NULL THEN 1 ELSE NULL END', persisted=True), nullable=True),
        sa.CheckConstraint('ends_on IS NULL OR starts_on < ends_on', name='ck_mentor_assignment_dates'),
        sa.ForeignKeyConstraint(['mentor_group_id', 'academic_year_id'], ['mentor_group.id', 'mentor_group.academic_year_id'], name='fk_mentor_assignment_group_year'),
        sa.ForeignKeyConstraint(['student_id', 'academic_year_id'], ['student_academic_year.student_id', 'student_academic_year.academic_year_id'], name='fk_mentor_assignment_student_year'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('student_id', 'academic_year_id', 'active_slot', name='uq_mentor_assignment_active'),
        sa.UniqueConstraint('student_id', 'academic_year_id', 'starts_on', name='uq_mentor_assignment_start'),
    )
    with op.batch_alter_table('mentor_assignment', schema=None) as batch_op:
        batch_op.create_index('ix_mentor_assignment_group_year', ['mentor_group_id', 'academic_year_id'], unique=False)

    op.create_table(
        'semester_sheet',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('student_id', sa.Integer(), nullable=False),
        sa.Column('academic_year_id', sa.Integer(), nullable=False),
        sa.Column('semester_id', sa.Integer(), nullable=False),
        sa.Column('download_enabled', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.ForeignKeyConstraint(['semester_id', 'academic_year_id'], ['semester.id', 'semester.academic_year_id'], name='fk_semester_sheet_semester_year'),
        sa.ForeignKeyConstraint(['student_id', 'academic_year_id'], ['student_academic_year.student_id', 'student_academic_year.academic_year_id'], name='fk_semester_sheet_student_year'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('student_id', 'semester_id', name='uq_semester_sheet_student_term'),
    )
    with op.batch_alter_table('semester_sheet', schema=None) as batch_op:
        batch_op.create_index('ix_semester_sheet_semester_year', ['semester_id', 'academic_year_id'], unique=False)
        batch_op.create_index('ix_semester_sheet_student_year', ['student_id', 'academic_year_id'], unique=False)


def downgrade():
    connection = op.get_bind()
    for table in ("student", "faculty", "academic_year", "department", "year_level", "section"):
        if connection.execute(sa.text(f"SELECT id FROM {table} LIMIT 1")).first():
            raise RuntimeError("Cannot remove the workspace schema while academic records exist.")
    op.drop_table('semester_sheet')
    op.drop_table('mentor_assignment')
    op.drop_table('class_enrollment')
    op.drop_table('class_advisor_assignment')
    op.drop_table('student_academic_year')
    op.drop_table('semester')
    op.drop_table('mentor_group')
    op.drop_table('class_folder')
    op.drop_table('year_level')
    op.drop_table('student')
    op.drop_table('section')
    op.drop_table('faculty')
    op.drop_table('department')
    op.drop_table('academic_year')
