"""Configure authoritative academic records and review roster imports."""

import csv
from datetime import date

import click
from flask.cli import AppGroup, with_appcontext
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from . import auth
from .applications import add_enrollment_sheets
from .extensions import begin_write, db
from .models import (
    AcademicYear, AcademicYearArchive, ClassAdvisorAssignment, ClassEnrollment, ClassFolder, Department, DepartmentArchive, DepartmentHod, Faculty,
    MentorAssignment, MentorGroup, Section, Semester, SemesterSheet, Student, StudentAcademicYear,
    StudentRegistration, YearLevel,
)
from .registration import verified_email


def field(value, limit):
    value = " ".join(value.split())
    if not value or len(value) > limit or not value.isprintable():
        raise ValueError(f"Use 1–{limit} printable characters.")
    return value


# Argument order matches the short setup commands in README.md.
CATALOG = {
    "department": (Department, ("code", "name")),
    "year": (AcademicYear, ("name", "starts_on", "ends_on")),
    "semester": (Semester, ("academic_year_id", "name", "starts_on", "ends_on")),
    "level": (YearLevel, ("name",)),
    "section": (Section, ("name",)),
    "class": (ClassFolder, ("academic_year_id", "department_id", "year_level_id", "section_id", "name")),
    "staff": (Faculty, ("staff_code", "name")),
    "hod": (DepartmentHod, ("department_id", "faculty_id")),
    "advisor": (ClassAdvisorAssignment, ("class_folder_id", "advisor_id", "starts_on")),
    "group": (MentorGroup, ("academic_year_id", "mentor_id", "name")),
    "student": (Student, ("registration_number", "name")),
}
FOREIGN = {
    "academic_year_id": AcademicYear, "department_id": Department, "year_level_id": YearLevel,
    "section_id": Section, "class_folder_id": ClassFolder, "faculty_id": Faculty,
    "advisor_id": Faculty, "mentor_id": Faculty,
}


@click.group(cls=AppGroup)
@with_appcontext
def academic():
    """Maintain institutional academic data using authorized database credentials."""
    if not auth.enabled():
        raise click.ClickException("Configure institutional authentication first.")


def lookup(model, key):
    identifier = int(key)
    if not 1 <= identifier <= 2147483647:
        raise ValueError("Use a valid academic record ID.")
    result = db.session.get(model, identifier)
    if result is None:
        raise ValueError(f"{model.__name__} ID {identifier} was not found.")
    return result


def save():
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise click.ClickException("The records conflict with existing institutional data. No changes saved.") from None


@academic.command("list")
@click.argument("kind", type=click.Choice(list(CATALOG)))
def list_catalog(kind):
    """Show the record IDs used by the setup and roster commands."""
    model, names = CATALOG[kind]
    for row in db.session.scalars(select(model).order_by(*model.__table__.primary_key.columns)):
        key = getattr(row, "id", None)
        click.echo(" | ".join(str(value) for value in (key, *(getattr(row, key) for key in names)) if value is not None))


@academic.command("add")
@click.argument("kind", type=click.Choice([kind for kind in CATALOG if kind != "student"]))
@click.argument("values", nargs=-1, required=True)
def add(kind, values):
    """Add one configuration record, without replacing historical records."""
    begin_write()
    try:
        row = add_catalog(kind, values)
        save()
    except ValueError as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from None
    except IntegrityError:
        db.session.rollback()
        raise click.ClickException("The configuration conflicts with an existing record.") from None
    key = row.department_id if kind == "hod" else row.id
    click.echo(f"Added {kind} #{key}.")


class CatalogFieldError(ValueError):
    def __init__(self, field_name, message):
        super().__init__(message)
        self.field_name = field_name


def academic_year_range(year):
    return f"{year.name} · {year.starts_on:%d %b %Y} to {year.ends_on:%d %b %Y} (exclusive end)"


def add_catalog(kind, values):
    model, names = CATALOG[kind]
    if len(values) != len(names):
        raise ValueError(f"Expected {' '.join(names)}.")
    data = {}
    for name, value in zip(names, values, strict=True):
        if name in FOREIGN:
            data[name] = lookup(FOREIGN[name], value).id
        elif name.endswith("_on"):
            try:
                data[name] = date.fromisoformat(value)
            except ValueError:
                raise CatalogFieldError(name, "Enter a valid date.") from None
        else:
            data[name] = field(value, model.__table__.c[name].type.length)
    if kind == "staff":
        data["staff_code"] = auth.normalize_identifier(data["staff_code"])
        if not data["staff_code"]:
            raise ValueError("Enter an institutional staff code.")
    if kind == "department":
        data["code"] = data["code"].upper()
    if kind in {"class", "hod"}:
        db.session.execute(select(Department.id).where(
            Department.id == data["department_id"],
        ).with_for_update()).scalar_one()
        if db.session.get(DepartmentArchive, data["department_id"]):
            raise ValueError("Choose an available department.")
    if kind in {"class", "semester"} and db.session.get(AcademicYearArchive, data["academic_year_id"]):
        raise ValueError("Choose an available academic year.")
    if kind in ("year", "semester"):
        start, end = data["starts_on"], data["ends_on"]
        periods = select(model.id).where(model.starts_on < end, model.ends_on > start)
        if kind == "semester":
            # Lock the owning year before checking overlapping terms or making sheets.
            year = db.session.scalar(select(AcademicYear).where(
                AcademicYear.id == data["academic_year_id"]
            ).with_for_update().execution_options(populate_existing=True))
            bounds = academic_year_range(year)
            if not year.starts_on <= start < year.ends_on:
                raise CatalogFieldError("starts_on", f"Start date {start:%d %b %Y} is outside {bounds}. "
                                        "Start on or after the academic year begins and before it ends.")
            if not year.starts_on < end <= year.ends_on:
                raise CatalogFieldError("ends_on", f"Exclusive end date {end:%d %b %Y} is outside {bounds}. "
                                        "End after the academic year begins and no later than its exclusive end.")
            periods = periods.where(Semester.academic_year_id == year.id)
        if start >= end:
            raise CatalogFieldError("ends_on", "The exclusive end date must be after the start date.")
        if db.session.scalar(periods.limit(1)):
            raise ValueError("Academic periods of the same type cannot overlap.")
    if kind == "advisor":
        folder = lookup(ClassFolder, data["class_folder_id"])
        if folder.archived_at or not folder.academic_year.starts_on <= data["starts_on"] < folder.academic_year.ends_on:
            raise ValueError("Choose an active class and a date within its academic year.")
        if db.session.scalar(select(ClassAdvisorAssignment.id).where(
            ClassAdvisorAssignment.class_folder_id == folder.id,
            (ClassAdvisorAssignment.ends_on.is_(None) | (ClassAdvisorAssignment.ends_on > data["starts_on"])),
        ).limit(1)):
            raise ValueError("The start date would overlap a saved advisor assignment.")
    row = model(**data)
    db.session.add(row)
    if kind == "semester":
        db.session.flush()
        records = db.session.scalars(select(StudentAcademicYear).where(
            StudentAcademicYear.academic_year_id == row.academic_year_id,
            StudentAcademicYear.enrollments.any(
                (ClassEnrollment.starts_on < row.ends_on)
                & (ClassEnrollment.ends_on.is_(None) | (ClassEnrollment.ends_on > row.starts_on))
            ),
        )).all()
        db.session.add_all(SemesterSheet(student_year=record, semester_id=row.id) for record in records)
    return row


REQUIRED_COLUMNS = {"registration_number", "name", "college_email", "class_id", "starts_on"}


def roster_rows(source):
    reader = csv.DictReader(source, strict=True)
    header = reader.fieldnames or []
    if set(header) not in (REQUIRED_COLUMNS, REQUIRED_COLUMNS | {"mentor_group_id"}) or len(header) != len(set(header)):
        raise ValueError("Use the roster columns documented in README.md.")
    seen = set()
    emails = set()
    for row in reader:
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"Row {reader.line_num} has missing or extra columns.")
        try:
            identifier = auth.normalize_identifier(row["registration_number"])
            if not identifier:
                raise ValueError("Enter a valid institutional register number.")
            name = field(row["name"], 160)
            email = verified_email(row["college_email"])
            if identifier in seen or email in emails:
                raise ValueError("Duplicate register number or college email in the import.")
            seen.add(identifier)
            emails.add(email)
            yield identifier, name, email, row["class_id"], date.fromisoformat(row["starts_on"]), row.get("mentor_group_id")
        except ValueError as exc:
            raise ValueError(f"Row {reader.line_num}: {exc}") from None


def add_roster_student(identifier, name, email, class_key, start, group_key):
    folder = lookup(ClassFolder, class_key)
    year = folder.academic_year
    db.session.execute(select(AcademicYear.id).where(AcademicYear.id == year.id).with_for_update())
    if (folder.archived_at or db.session.get(AcademicYearArchive, year.id)
            or db.session.get(DepartmentArchive, folder.department_id)
            or not year.starts_on <= start < year.ends_on):
        raise ValueError(f"{identifier}: choose an active class and a date within its academic year.")
    student = db.session.scalar(select(Student).where(func.upper(Student.registration_number) == identifier).with_for_update())
    if student is None:
        student = Student(registration_number=identifier, name=name)
        db.session.add(student)
        db.session.flush()
    if student.name != name or student.registration_number != identifier:
        raise ValueError(f"{identifier}: the student profile does not match the roster.")
    contact = db.session.get(StudentRegistration, student.id)
    if contact is None:
        db.session.add(StudentRegistration(student_id=student.id, college_email=email))
    elif contact.college_email != email:
        raise ValueError(f"{identifier}: the saved college email does not match.")
    record = db.session.get(StudentAcademicYear, (student.id, year.id))
    if record is None:
        record = StudentAcademicYear(student=student, academic_year=year)
        db.session.add(record)
    else:
        existing = record.enrollments
        if existing and (len(existing) != 1 or existing[0].ends_on is not None
                         or existing[0].class_folder_id != folder.id or existing[0].starts_on != start):
            raise ValueError(f"{identifier}: the imported placement conflicts with enrollment history.")
        if existing and contact is not None:
            raise ValueError(f"{identifier}: this roster enrollment is already recorded.")
    if not record.enrollments:
        db.session.add(ClassEnrollment(student_year=record, class_folder_id=folder.id, starts_on=start))
    add_enrollment_sheets(record, year.id, start)
    if group_key and group_key.strip():
        group = lookup(MentorGroup, group_key)
        if group.academic_year_id != year.id:
            raise ValueError(f"{identifier}: the mentor group belongs to a different academic year.")
        current = next((item for item in record.mentor_assignments if item.ends_on is None), None)
        if current is not None and current.mentor_group_id != group.id:
            raise ValueError(f"{identifier}: the student already has an active mentor assignment.")
        if current is None:
            if any(item.ends_on and item.ends_on > start for item in record.mentor_assignments):
                raise ValueError(f"{identifier}: the mentor start date overlaps assignment history.")
            db.session.add(MentorAssignment(student_year=record, mentor_group_id=group.id, starts_on=start))


@academic.command("import-roster")
@click.argument("source", type=click.File("r", encoding="utf-8-sig"))
@click.option("--apply", is_flag=True, help="Review and confirm the import in this session.")
def import_roster(source, apply):
    """Validate a CSV and preview changes before committing."""
    try:
        rows = list(roster_rows(source))
        if not rows:
            raise ValueError("The roster contains no students.")
        begin_write()
        for row in rows:
            add_roster_student(*row)
        db.session.flush()
        for identifier, _, _, class_id, start, group_id in rows:
            mentor = f", mentor group #{group_id}" if group_id else ""
            click.echo(f"{identifier} → class #{class_id}, start {start}{mentor}")
        click.echo(f"Validated {len(rows)} enrollment(s).")
        if not apply or not click.confirm("Commit these roster changes?"):
            db.session.rollback()
            click.echo("Review complete. No changes saved.")
            return
        save()
    except (ValueError, csv.Error, UnicodeError, IntegrityError) as exc:
        db.session.rollback()
        detail = str(exc) if isinstance(exc, (ValueError, csv.Error, UnicodeError)) else "A roster row conflicts with existing data."
        raise click.ClickException(detail) from None
    click.echo(f"Saved {len(rows)} roster enrollment(s).")
