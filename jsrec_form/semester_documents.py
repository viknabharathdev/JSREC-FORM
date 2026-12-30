"""Prepare a semester document from one database read snapshot."""
from dataclasses import dataclass
from datetime import date, timezone
import re

from sqlalchemy import text

from .applications import COLLEGE_TIME
from .extensions import db
from .models import SemesterNumber
from .signatures import SignatureError, read_signature


class SemesterDocumentError(ValueError):
    """A document could not be generated without losing or inventing information."""


@dataclass(frozen=True)
class AcademicDetails:
    registration: str
    student_name: str
    department: str
    academic_year: str
    year_level: str
    section: str
    semester: str
    parity: str


@dataclass(frozen=True)
class PrintedApproval:
    day: date
    image: bytes | None


@dataclass(frozen=True)
class PrintedApplication:
    id: int
    kind: str
    from_date: date
    to_date: date
    description: str
    status: str
    approvals: tuple[PrintedApproval | None, ...]


@dataclass(frozen=True)
class SemesterDocument:
    details: AcademicDetails
    rows: tuple[PrintedApplication, ...]


def begin_document_read():
    if db.engine.dialect.name == "sqlite":
        db.session.execute(text("BEGIN"))
    elif db.engine.dialect.name == "mysql":
        db.session.connection(execution_options={"isolation_level": "REPEATABLE READ"})


def semester_folder(sheet):
    """Use the latest class enrollment that overlaps the semester."""
    term = sheet.semester
    matches = (
        entry for entry in sheet.student_year.enrollments
        if entry.starts_on < term.ends_on and (entry.ends_on is None or entry.ends_on > term.starts_on)
    )
    entry = max(matches, key=lambda item: (item.starts_on, item.id), default=None)
    return entry.class_folder if entry else None


def _numbered_label(label):
    value = re.sub(r"^semester\s+", "", label.strip(), flags=re.IGNORECASE).upper()
    if re.fullmatch(r"[1-9][0-9]*", value):
        return int(value)
    if value and re.fullmatch(r"M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})", value):
        numerals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
        return sum((-1 if i+1 < len(value) and numerals[letter] < numerals[value[i+1]] else 1) * numerals[letter]
                   for i, letter in enumerate(value))
    return None


def semester_parity(label):
    first_word = label.strip().casefold().split(maxsplit=1)
    if first_word and first_word[0] in {"odd", "even"}:
        return first_word[0].upper()
    number = _numbered_label(label)
    return ("ODD" if number % 2 else "EVEN") if number is not None else ""


def academic_details(sheet):
    student = sheet.student_year.student
    term = sheet.semester
    folder = semester_folder(sheet)
    configuration = db.session.get(SemesterNumber, (term.id, folder.year_level_id)) if folder else None
    number = configuration.number if configuration else _numbered_label(term.name)
    return AcademicDetails(
        student.registration_number, student.name,
        folder.department.name if folder else "Department unavailable",
        term.academic_year.name,
        folder.year_level.name if folder else "Year unavailable",
        folder.section.name if folder else "Section unavailable",
        f"Semester {number}" if number is not None else term.name,
        ("ODD" if number % 2 else "EVEN") if number is not None else semester_parity(term.name),
    )


def ordered_applications(applications):
    return sorted(applications, key=lambda app: (app.from_date, app.to_date, app.submitted_at, app.id))


def snapshot_semester(sheet):
    rows = []
    for app in ordered_applications(sheet.applications):
        approvals = []
        for stage in ("mentor", "advisor", "hod"):
            decision = app.decision_at(stage)
            if decision is None or decision.decision != "approve":
                approvals.append(None)
                continue
            payload = None
            if decision.signature_version_id is not None:
                try:
                    payload = read_signature(decision.signature_version)
                except SignatureError as error:
                    raise SemesterDocumentError(
                        f"The saved {stage} signature for application #{app.id} could not be verified."
                    ) from error
            day = decision.decided_at.replace(tzinfo=timezone.utc).astimezone(COLLEGE_TIME).date()
            approvals.append(PrintedApproval(day, payload))
        rows.append(PrintedApplication(app.id, app.kind, app.from_date, app.to_date,
                                      app.description, app.status, tuple(approvals)))
    return SemesterDocument(academic_details(sheet), tuple(rows))
