"""Authorized schedule and assignment changes that retain historical rows."""

from datetime import datetime

from flask import abort
from sqlalchemy import select

from .academic_cli import lookup
from .applications import COLLEGE_TIME, add_enrollment_sheets
from .extensions import db
from .models import (
    Account, Application, ClassAdvisorAssignment, ClassEnrollment, ClassFolder, Department, DepartmentArchive,
    DepartmentHod, Faculty, MentorAssignment, MentorGroup, Student, StudentAcademicYear,
)


def today():
    return datetime.now(COLLEGE_TIME).date()


def eligible_class(folder):
    if folder.archived_at or db.session.get(DepartmentArchive, folder.department_id):
        raise ValueError("Choose a class in an available department.")


def pending(student_id=None, folder_id=None, reviewer=None, department_id=None):
    statement = select(Application).where(Application.status.in_((
        "pending_mentor", "pending_advisor", "pending_hod",
    )))
    if student_id is not None:
        statement = statement.where(Application.sheet.has(student_id=student_id))
    if folder_id is not None:
        statement = statement.where(Application.class_folder_id == folder_id)
    if reviewer:
        field, reviewer_id = reviewer
        statement = statement.where(getattr(Application, field) == reviewer_id)
    if department_id is not None:
        statement = statement.where(Application.class_folder.has(department_id=department_id))
    return statement.order_by(Application.id)


def change_student(code, destination, group=None):
    """Move or promote a student and preserve saved application reviewers."""
    student = lookup(Student, code)
    db.session.execute(select(Student.id).where(Student.id == student.id).with_for_update())
    folder = lookup(ClassFolder, destination)
    eligible_class(folder)
    current = today()
    year = folder.academic_year
    if year.ends_on <= current:
        raise ValueError("Choose a current or future academic year.")
    start = max(current, year.starts_on)
    record = db.session.get(StudentAcademicYear, (student.id, year.id))
    active = None
    if record is not None:
        active = next((entry for entry in record.enrollments if entry.ends_on is None), None)
        if active and active.class_folder_id == folder.id:
            raise ValueError("The student is already enrolled in this class.")
        if active and active.starts_on >= start:
            raise ValueError("The existing enrollment must have started before this transfer date.")
        if any(entry.ends_on and entry.ends_on > start for entry in record.enrollments):
            raise ValueError("This transfer would overlap enrollment history.")
    else:
        if any(r.academic_year.starts_on > year.starts_on for r in student.academic_year_records if r.enrollments):
            raise ValueError("Choose an academic year at or after the latest enrollment.")
        record = StudentAcademicYear(student=student, academic_year=year)
        db.session.add(record)
    if active:
        active.ends_on = start
        db.session.flush()
    db.session.add(ClassEnrollment(student_year=record, class_folder_id=folder.id, starts_on=start))
    add_enrollment_sheets(record, year.id, start)
    if group:
        set_group(student.id, group, start)
    return f"student:{student.id}:class:{active.class_folder_id if active else 'new'}->{folder.id}"


def set_group(student_id, group_id, start=None):
    student = lookup(Student, student_id)
    db.session.execute(select(Student.id).where(Student.id == student.id).with_for_update())
    group = lookup(MentorGroup, group_id)
    start = start or today()
    if not group.academic_year.starts_on <= start < group.academic_year.ends_on:
        raise ValueError("Choose a group in the applicable academic year.")
    record = db.session.get(StudentAcademicYear, (student.id, group.academic_year_id))
    if not record or not any(
        row.starts_on <= start and (row.ends_on is None or row.ends_on > start)
        and row.class_folder.archived_at is None for row in record.enrollments
    ):
        raise ValueError("The student needs an eligible enrollment in the mentor group's year.")
    active = next((entry for entry in record.mentor_assignments if entry.ends_on is None), None)
    if active and active.mentor_group_id == group.id:
        raise ValueError("The student already belongs to this group.")
    if (active and active.starts_on > start) or any(
        entry.ends_on and entry.ends_on > start for entry in record.mentor_assignments
    ):
        raise ValueError("This change would overlap mentor assignment history.")
    if active:
        active.ends_on = start
        db.session.flush()
    db.session.add(MentorAssignment(student_year=record, mentor_group_id=group.id, starts_on=start))
    return f"student:{student.id}:group:{active.mentor_group_id if active else 'new'}->{group.id}"


def replace_advisor(class_id, faculty_id):
    folder = lookup(ClassFolder, class_id)
    db.session.execute(select(ClassFolder.id).where(ClassFolder.id == folder.id).with_for_update())
    eligible_class(folder)
    faculty = lookup(Faculty, faculty_id)
    start = max(today(), folder.academic_year.starts_on)
    if start >= folder.academic_year.ends_on:
        raise ValueError("Choose a class in a current or future academic year.")
    current = next((entry for entry in folder.advisor_assignments if entry.ends_on is None), None)
    if current and current.advisor_id == faculty.id:
        raise ValueError("This faculty member is already assigned.")
    if (current and current.starts_on >= start) or any(
        entry.ends_on and entry.ends_on > start for entry in folder.advisor_assignments
    ):
        raise ValueError("The previous assignment must start before the replacement date.")
    if current:
        current.ends_on = start
        db.session.flush()
    db.session.add(ClassAdvisorAssignment(class_folder=folder, advisor=faculty, starts_on=start))
    return f"class:{folder.id}:advisor:{current.advisor_id if current else 'new'}->{faculty.id}"


def replace_hod(department_id, faculty_id):
    department = lookup(Department, department_id)
    db.session.execute(select(Department.id).where(Department.id == department.id).with_for_update())
    if db.session.get(DepartmentArchive, department.id):
        raise ValueError("Choose an available department.")
    faculty = lookup(Faculty, faculty_id)
    current = db.session.get(DepartmentHod, department.id, with_for_update=True)
    previous = current.faculty_id if current else None
    if previous == faculty.id:
        raise ValueError("This faculty member is already the department HOD.")
    if current:
        current.faculty_id = faculty.id
    else:
        db.session.add(DepartmentHod(department_id=department.id, faculty_id=faculty.id))
    return f"department:{department.id}:hod:{previous or 'new'}->{faculty.id}"


def reviewer_replacement(application):
    """Find the currently assigned reviewer for the application's active stage."""
    stage = application.status.removeprefix("pending_")
    holder = getattr(application, f"{stage}_id", None)
    if not application.status.startswith("pending_") or application.decision_at(stage):
        return None, None
    if any(fine.stage == stage for fine in application.fines):
        return holder, None
    sheet = application.sheet
    record = sheet.student_year
    now = today()
    folder = next((entry.class_folder for entry in record.enrollments
                   if entry.starts_on <= now and (entry.ends_on is None or entry.ends_on > now)), None)
    if stage == "mentor":
        group = next((entry.group for entry in record.mentor_assignments
                      if entry.starts_on <= now and (entry.ends_on is None or entry.ends_on > now)), None)
        candidate = group.mentor_id if group else None
    elif stage == "advisor" and folder:
        current = next((entry for entry in folder.advisor_assignments
                        if entry.starts_on <= now and (entry.ends_on is None or entry.ends_on > now)), None)
        candidate = current.advisor_id if current else None
    # HOD routing is tied to the department snapshot saved at submission.
    elif stage == "hod" and application.class_folder:
        current = db.session.get(DepartmentHod, application.class_folder.department_id)
        candidate = current.faculty_id if current else None
    else:
        candidate = None
    if candidate is None:
        return holder, None
    eligibility = select(Account.id).where(
        Account.faculty_id == candidate, Account.active.is_(True), Account.role == ("hod" if stage == "hod" else "faculty")
    )
    if stage == "hod":
        eligibility = eligibility.where(Account.department_id == application.class_folder.department_id)
    return holder, candidate if db.session.scalar(eligibility) else None
