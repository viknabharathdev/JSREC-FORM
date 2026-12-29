from datetime import date, datetime

import pytest
from flask_migrate import downgrade, upgrade
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from jsrec_form import create_app
from jsrec_form.extensions import db
from jsrec_form.models import (
    AcademicYear, ClassAdvisorAssignment, ClassEnrollment, ClassFolder, Department,
    Faculty, MentorAssignment, MentorGroup, Section, Semester, SemesterSheet,
    Student, StudentAcademicYear, YearLevel,
)


START = date(2025, 7, 1)
TRANSFER = date(2025, 9, 1)
YEAR_END = date(2026, 6, 30)


@pytest.fixture
def database(monkeypatch):
    monkeypatch.setenv("JSREC_ENV", "testing")
    app = create_app()
    with app.app_context():
        upgrade()
        yield db.session


@pytest.fixture
def workspace(database):
    academic_year = AcademicYear(name="2025/26", starts_on=START, ends_on=YEAR_END)
    cse = Department(code="CSE", name="Computer Science and Engineering")
    robotics = Department(code="ROB", name="Robotics")
    year_level = YearLevel(name="Third year")
    first = ClassFolder(
        name="Computing", academic_year=academic_year, department=cse,
        year_level=year_level, section=Section(name="Evening"),
    )
    second = ClassFolder(
        name="Robotics", academic_year=academic_year, department=robotics,
        year_level=year_level, section=Section(name="Day"),
    )
    first_member, second_member, third_member = [
        StudentAcademicYear(
            student=Student(registration_number=f"DEMO-{number}", name=f"Demo {number}"),
            academic_year=academic_year,
        )
        for number in range(1, 4)
    ]
    advisor = Faculty(staff_code="DEMO-A", name="Demo Advisor")
    mentor = Faculty(staff_code="DEMO-M", name="Demo Mentor")
    advisor_assignment = ClassAdvisorAssignment(
        class_folder=first, advisor=advisor, starts_on=START,
    )
    group = MentorGroup(name="Mixed cohort", academic_year=academic_year, mentor=mentor)
    small_group = MentorGroup(name="Other cohort", academic_year=academic_year, mentor=mentor)
    semester = Semester(
        name="Autumn", academic_year=academic_year,
        starts_on=START, ends_on=date(2025, 12, 31),
    )
    database.add_all([
        first, second, first_member, second_member, third_member,
        advisor_assignment, group, small_group, semester,
    ])
    database.flush()

    database.add_all([
        ClassEnrollment(student_year=first_member, class_folder_id=first.id, starts_on=START),
        ClassEnrollment(student_year=second_member, class_folder_id=second.id, starts_on=START),
        ClassEnrollment(student_year=third_member, class_folder_id=second.id, starts_on=START),
        MentorAssignment(student_year=first_member, mentor_group_id=group.id, starts_on=START),
        MentorAssignment(student_year=second_member, mentor_group_id=group.id, starts_on=START),
        MentorAssignment(
            student_year=third_member, mentor_group_id=small_group.id, starts_on=START,
        ),
        SemesterSheet(student_year=first_member, semester_id=semester.id),
    ])
    database.commit()
    return first, second, group


def test_dynamic_workspaces_share_students_and_sheets(database, workspace):
    first, second, group = workspace
    advisor = first.advisor_assignments[0].advisor
    advisor_folder = advisor.advisor_assignments[0].class_folder
    assert [len(folder.enrollments) for folder in (advisor_folder, second)] == [1, 2]
    assert sorted(len(item.assignments) for item in group.mentor.mentor_groups) == [1, 2]
    group_departments = {
        enrollment.class_folder.department.code
        for assignment in group.assignments
        for enrollment in assignment.student_year.enrollments
    }
    assert group_departments == {"CSE", "ROB"}

    advisor_student = advisor_folder.enrollments[0].student_year
    mentor_student = next(
        assignment.student_year for assignment in group.assignments
        if assignment.student_id == advisor_student.student_id
    )
    assert mentor_student.student is advisor_student.student
    assert mentor_student.semester_sheets[0] is advisor_student.semester_sheets[0]
    assert advisor_student.semester_sheets[0].download_enabled is False

    advisor_folder.name = "Computing (archived)"
    advisor_folder.archived_at = datetime(2026, 7, 1)
    database.commit()
    assert advisor.advisor_assignments[0].class_folder.name == "Computing (archived)"
    assert mentor_student.semester_sheets[0].semester.name == "Autumn"


@pytest.mark.parametrize("duplicate", ["enrollment", "mentor", "advisor", "sheet"])
def test_duplicate_active_records_are_rejected(database, workspace, duplicate):
    first, second, group = workspace
    student_year = first.enrollments[0].student_year
    if duplicate == "enrollment":
        record = ClassEnrollment(
            student_year=student_year, class_folder_id=second.id, starts_on=TRANSFER
        )
    elif duplicate == "mentor":
        other_group = next(item for item in group.mentor.mentor_groups if item is not group)
        record = MentorAssignment(
            student_year=student_year, mentor_group_id=other_group.id, starts_on=TRANSFER
        )
    elif duplicate == "advisor":
        record = ClassAdvisorAssignment(
            class_folder=first, advisor=group.mentor, starts_on=TRANSFER
        )
    else:
        record = SemesterSheet(
            student_year=student_year, semester_id=student_year.semester_sheets[0].semester_id
        )
    database.add(record)
    with pytest.raises(IntegrityError):
        database.flush()
    database.rollback()


def test_transfers_keep_history_and_the_same_sheet(database, workspace):
    first, second, group = workspace
    enrollment = first.enrollments[0]
    student_year = enrollment.student_year
    old_mentor = next(item for item in group.assignments if item.student_year is student_year)
    old_advisor = first.advisor_assignments[0]
    sheet_id = student_year.semester_sheets[0].id
    new_group = MentorGroup(
        name="Transfer group", academic_year=first.academic_year, mentor=old_advisor.advisor,
    )
    database.add(new_group)

    for assignment in (enrollment, old_mentor, old_advisor):
        assignment.ends_on = TRANSFER
    database.flush()

    replacement_advisor = group.mentor
    database.add_all([
        ClassEnrollment(student_year=student_year, class_folder_id=second.id, starts_on=TRANSFER),
        MentorAssignment(student_year=student_year, mentor_group_id=new_group.id, starts_on=TRANSFER),
        ClassAdvisorAssignment(class_folder=first, advisor=replacement_advisor, starts_on=TRANSFER),
    ])
    database.commit()

    assert {(item.class_folder_id, item.ends_on) for item in student_year.enrollments} == {
        (first.id, TRANSFER), (second.id, None),
    }
    assert {(item.mentor_group_id, item.ends_on) for item in student_year.mentor_assignments} == {
        (group.id, TRANSFER), (new_group.id, None),
    }
    assert {(item.advisor_id, item.ends_on) for item in first.advisor_assignments} == {
        (old_advisor.advisor_id, TRANSFER), (group.mentor_id, None),
    }
    assert [sheet.id for sheet in student_year.semester_sheets] == [sheet_id]


@pytest.mark.parametrize("entity", ["folder", "mentor_group", "semester"])
def test_workspace_links_must_use_the_students_academic_year(database, workspace, entity):
    first, _, group = workspace
    next_year = AcademicYear(
        name="2026/27", starts_on=date(2026, 7, 1), ends_on=date(2027, 6, 30),
    )
    same_student_next_year = StudentAcademicYear(
        student=first.enrollments[0].student_year.student, academic_year=next_year,
    )
    database.add(same_student_next_year)
    database.commit()
    if entity == "folder":
        record = ClassEnrollment(
            student_year=same_student_next_year, class_folder_id=first.id, starts_on=START,
        )
    elif entity == "mentor_group":
        record = MentorAssignment(
            student_year=same_student_next_year, mentor_group_id=group.id, starts_on=START,
        )
    else:
        record = SemesterSheet(
            student_year=same_student_next_year,
            semester_id=first.enrollments[0].student_year.semester_sheets[0].semester_id,
        )
    database.add(record)
    with pytest.raises(IntegrityError):
        database.flush()
    database.rollback()


def test_migration_reverses_and_reapplies(database):
    assert inspect(db.engine).has_table("semester_sheet")
    downgrade(revision="base")
    assert inspect(db.engine).get_table_names() == ["alembic_version"]
    upgrade()
    assert inspect(db.engine).has_table("semester_sheet")


def test_migration_keeps_academic_history(database, workspace):
    folder, _, _ = workspace
    folder_id = folder.id
    database.rollback()
    with pytest.raises(SystemExit) as blocked:
        downgrade(revision="base")
    assert blocked.value.code == 1
    assert database.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0001"
    assert database.get(ClassFolder, folder_id).name == "Computing"
