"""Opt-in identities and synthetic records for the local workspace."""
from dataclasses import dataclass, replace
from datetime import date
from secrets import compare_digest, token_urlsafe

import click
from flask import abort, current_app, g, redirect, request, session, url_for
from flask.cli import with_appcontext
from flask_migrate import upgrade
from sqlalchemy import select
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db
from .models import (
    AcademicYear, ClassAdvisorAssignment, ClassEnrollment, ClassFolder, DemoAccount, Department, DepartmentHod,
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


def login_code(identity):
    return identity.hod_staff_code if identity.workspace == "hod" else identity.code


def csrf_token():
    if "demo_csrf" not in session:
        session["demo_csrf"] = token_urlsafe(32)
    return session["demo_csrf"]


def check_csrf():
    expected = session.get("demo_csrf", "")
    supplied = request.form.get("csrf", "")
    if not expected or not compare_digest(expected.encode(), supplied.encode()):
        abort(400)


def authenticate(role, code, password):
    key = next((key for key, identity in IDENTITIES.items()
                if identity.workspace == role and login_code(identity) == code.upper()), None)
    if key is None or not password or len(password) > 256:
        return False
    account = db.session.scalar(select(DemoAccount).where(DemoAccount.identity_key == key))
    if account is None or not check_password_hash(account.password_hash, password):
        return False
    session.clear()
    session["demo_account_id"] = account.id
    session["demo_session_version"] = account.session_version
    csrf_token()
    return True


def load_identity():
    if not enabled():
        abort(404)
    account_id = session.get("demo_account_id")
    if isinstance(account_id, int):
        # Keep identity lookup separate from workspace write transactions.
        with db.engine.connect() as connection:
            row = connection.execute(select(DemoAccount.identity_key, DemoAccount.session_version)
                                     .where(DemoAccount.id == account_id)).first()
            identity = IDENTITIES.get(row.identity_key) if row else None
            if identity and row.session_version == session.get("demo_session_version"):
                if identity.workspace == "student":
                    name = connection.scalar(select(Student.name).where(
                        Student.registration_number == identity.code))
                    if name is None:
                        session.clear()
                        abort(404)
                    identity = replace(identity, name=name)
                g.identity = identity
    if "identity" not in g:
        session.clear()
        if request.method == "GET" or request.method == "HEAD":
            return redirect(url_for("pages.home"))
        abort(401)
    if request.method == "POST":
        check_csrf()


def provision_demo_accounts(reset=False):
    issued = {}
    if not db.inspect(db.engine).has_table("demo_account"):
        return issued
    for key, identity in IDENTITIES.items():
        account = db.session.scalar(select(DemoAccount).where(DemoAccount.identity_key == key))
        if account is not None and not reset:
            continue
        if account is None:
            account = DemoAccount(identity_key=key)
            db.session.add(account)
        secret = token_urlsafe(16)
        account.password_hash = generate_password_hash(secret)
        account.session_version = token_urlsafe(24)
        issued[login_code(identity)] = secret
    db.session.commit()
    return issued


def print_demo_accounts(reset):
    issued = provision_demo_accounts(reset)
    if issued:
        click.echo("Local demo credentials. Save these passwords for this workspace.")
        for code, password in issued.items():
            click.echo(f"{code}  {password}")
    elif db.inspect(db.engine).has_table("demo_account"):
        click.echo("Existing demo passwords are unchanged. Use demo-init --reset-passwords to issue new ones.")


@click.command("demo-init")
@click.option("--reset-passwords", is_flag=True, help="Rotate passwords and invalidate existing demo sessions.")
@with_appcontext
def init_demo(reset_passwords):
    """Migrate and seed the isolated demo database."""
    if not enabled():
        raise click.ClickException("Enable JSREC_DEMO=1 first.")
    upgrade()
    if db.session.scalar(select(AcademicYear.id).limit(1)) is not None:
        seed_hods()
        click.echo("Demo database already initialized.")
        print_demo_accounts(reset_passwords)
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
    print_demo_accounts(reset_passwords)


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
