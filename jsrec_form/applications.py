from datetime import date, datetime, timezone
from hashlib import sha256
from json import dumps
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .extensions import db
from .institutional import policy
from .models import Application, DepartmentHod, Semester, SemesterSheet


COLLEGE_TIME = ZoneInfo("Asia/Kolkata")


def college_today():
    return datetime.now(COLLEGE_TIME).date()


def display_ist(timestamp, seconds=False):
    local = timestamp.replace(tzinfo=timezone.utc).astimezone(COLLEGE_TIME)
    return local.strftime("%d %b %Y, %H:%M:%S IST" if seconds else "%d %b %Y, %H:%M IST")


def current_sheet(record, today):
    if record is None:
        return None
    matching = [
        sheet for sheet in record.semester_sheets
        if sheet.semester.starts_on <= today < sheet.semester.ends_on
        and sheet.semester_id != policy("PAUSED_SEMESTER")
    ]
    return matching[0] if len(matching) == 1 else None


def add_enrollment_sheets(record, academic_year_id, starts_on):
    existing = {sheet.semester_id for sheet in record.semester_sheets}
    terms = db.session.scalars(select(Semester.id).where(
        Semester.academic_year_id == academic_year_id, Semester.ends_on > starts_on,
    )).all()
    db.session.add_all(
        SemesterSheet(student_year=record, semester_id=term) for term in terms if term not in existing
    )


class SubmissionError(ValueError):
    def __init__(self, message, field_name=None):
        super().__init__(message)
        self.field_name = field_name


def application_date(form, name):
    try:
        return date.fromisoformat(form.get(name, ""))
    except ValueError:
        raise SubmissionError("Enter valid from and to dates.", name) from None


def submit(form, sheet, kind, enrollment, mentor, advisor, allowance, type_limits=None):
    start = application_date(form, "from_date")
    end = application_date(form, "to_date")
    if start > end:
        raise SubmissionError("To date must be on or after from date.", "to_date")
    if not sheet.semester.starts_on <= start <= end < sheet.semester.ends_on:
        field = "from_date" if start < sheet.semester.starts_on or start >= sheet.semester.ends_on else "to_date"
        raise SubmissionError("Both dates must fall within the current semester.", field)

    description = form.get("description", "").strip()
    if not description or len(description) > 500:
        raise SubmissionError("Enter a reason or description of 1–500 characters.", "description")
    flags = [form.get(field) for field in ("mentor_informed", "advisor_informed")]
    if any(flag not in ("yes", "no") for flag in flags):
        raise SubmissionError("Select Yes or No for both informed questions.")

    normalized = dumps([kind, start.isoformat(), end.isoformat(), " ".join(description.split()).casefold()])
    digest = sha256(normalized.encode()).hexdigest()
    # Serialize writers for this sheet before checking duplicate and quota state.
    db.session.execute(select(SemesterSheet.id).where(
        SemesterSheet.id == sheet.id
    ).with_for_update()).scalar_one()
    existing = db.session.execute(select(Application.request_digest, Application.kind).where(
        Application.sheet_id == sheet.id
    )).all()
    if any(previous == digest for previous, _ in existing):
        raise SubmissionError("This application has already been submitted.")
    used = len(existing) if type_limits is None else sum(saved_kind == kind for _, saved_kind in existing)
    if used >= (allowance if type_limits is None else type_limits[kind]):
        raise SubmissionError("The semester application allowance has been used.")

    hod_assignment = db.session.get(DepartmentHod, enrollment.class_folder.department_id)
    application = Application(
        sheet=sheet, kind=kind, from_date=start, to_date=end, description=description,
        mentor_informed=flags[0] == "yes", advisor_informed=flags[1] == "yes",
        submitted_at=datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0),
        mentor_id=mentor.id, advisor_id=advisor.id, request_digest=digest,
        class_folder_id=enrollment.class_folder_id,
        hod_id=hod_assignment.faculty_id if hod_assignment else None,
    )
    db.session.add(application)
    return application
