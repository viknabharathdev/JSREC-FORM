"""Opt-in identities and synthetic records for the local workspace."""
from dataclasses import dataclass
from datetime import date
from secrets import compare_digest, token_urlsafe

import click
from flask import abort, current_app, g, request, session
from flask.cli import with_appcontext
from flask_migrate import upgrade
from sqlalchemy import select

from .extensions import db
from .models import (
    AcademicYear, ClassAdvisorAssignment, ClassEnrollment, ClassFolder, Department, DepartmentHod,
    Faculty, MentorAssignment, MentorGroup, Section, Semester, SemesterSheet, Student,
    StudentAcademicYear, YearLevel,
)


@dataclass(frozen=True)
class Identity:
    name: str
    workspace: str
    code: str
    advisor_department: str | None = None
    mentor: bool = False
    hod_staff_code: str | None = None


IDENTITIES = {
    "student": Identity("Avery Rao", "student", "DEMO-101"),
    "faculty": Identity("Sam Rivera", "faculty", "DEMO-F1", "CSE", True),
    "mentor": Identity("Jordan Lee", "faculty", "DEMO-F2", mentor=True),
    "hod": Identity("Computing HOD", "hod", "CSE", hod_staff_code="DEMO-H1"),
    "hod-ece": Identity("ECE HOD", "hod", "ECE", hod_staff_code="DEMO-H2"),
}


def enabled():
    return current_app.config["DEMO_ENABLED"] and current_app.config["ENVIRONMENT"] in {
        "development", "testing",
    }


def load_identity():
    if not enabled():
        abort(404)
    g.identity_key = session.get("demo_identity", "student")
    g.identity = IDENTITIES.get(g.identity_key, IDENTITIES["student"])
    if request.method == "POST":
        token = session.get("demo_csrf", "")
        supplied = request.form.get("csrf", "")
        if not token or not compare_digest(token.encode(), supplied.encode()):
            abort(400)
    if "demo_csrf" not in session:
        session["demo_csrf"] = token_urlsafe(32)


@click.command("demo-init")
@with_appcontext
def init_demo():
    """Migrate and seed the isolated demo database."""
    if not enabled():
        raise click.ClickException("Enable JSREC_DEMO=1 first.")
    upgrade()
    if db.session.scalar(select(AcademicYear.id).limit(1)) is not None:
        seed_hods()
        click.echo("Demo database already initialized.")
        return

    today = date.today()
    start = date(today.year, 1, 1)
    end = date(today.year + 1, 1, 1)
    year = AcademicYear(name=str(today.year), starts_on=start, ends_on=end)
    semester = Semester(name="Semester 1", academic_year=year, starts_on=start, ends_on=end)
    cse = Department(code="CSE", name="Computer Science and Engineering")
    ece = Department(code="ECE", name="Electronics and Communication Engineering")
    level = YearLevel(name="Year 2")
    first_section, second_section = Section(name="Section A"), Section(name="Section B")
    computing = ClassFolder(
        name="Computing · Section A", academic_year=year, department=cse,
        year_level=level, section=first_section,
    )
    electronics = ClassFolder(
        name="Electronics · Section B", academic_year=year, department=ece,
        year_level=level, section=second_section,
    )
    advisor = Faculty(name=IDENTITIES["faculty"].name, staff_code="DEMO-F1")
    mentor = Faculty(name=IDENTITIES["mentor"].name, staff_code="DEMO-F2")
    group = MentorGroup(name="Interdepartmental mentees", academic_year=year, mentor=advisor)
    db.session.add_all([
        ClassAdvisorAssignment(class_folder=computing, advisor=advisor, starts_on=start),
        electronics, mentor, group, semester,
    ])
    db.session.flush()
    for index, (name, folder) in enumerate([
        ("Avery Rao", computing), ("Morgan Shah", computing),
        ("Reese Kumar", electronics), ("Taylor Das", electronics), ("Robin Sen", electronics),
    ], 101):
        record = StudentAcademicYear(
            student=Student(name=name, registration_number=f"DEMO-{index}"), academic_year=year,
        )
        db.session.add_all([
            ClassEnrollment(student_year=record, class_folder_id=folder.id, starts_on=start),
            SemesterSheet(student_year=record, semester_id=semester.id),
        ])
        if index in (101, 103):
            db.session.add(MentorAssignment(
                student_year=record, mentor_group_id=group.id, starts_on=start,
            ))
    db.session.commit()
    seed_hods()
    click.echo("Synthetic workspaces initialized.")


def seed_hods():
    # Old demo revisions can still be initialized when testing migrations.
    if not db.inspect(db.engine).has_table("department_hod"):
        return
    for identity in IDENTITIES.values():
        if not identity.hod_staff_code:
            continue
        department = db.session.scalar(select(Department).where(Department.code == identity.code))
        if department is None or db.session.get(DepartmentHod, department.id):
            continue
        reviewer = db.session.scalar(select(Faculty).where(Faculty.staff_code == identity.hod_staff_code))
        if reviewer is None:
            reviewer = Faculty(name=identity.name, staff_code=identity.hod_staff_code)
        db.session.add(DepartmentHod(department_id=department.id, faculty=reviewer))
    db.session.commit()
