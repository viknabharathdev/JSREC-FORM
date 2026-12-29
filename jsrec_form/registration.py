"""Bind newly registered accounts to an existing, verified enrollment."""

from datetime import datetime, timedelta
from hashlib import sha256
import re
from secrets import token_urlsafe

import click
from sqlalchemy import Integer, cast, select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from . import auth
from .applications import COLLEGE_TIME
from .extensions import begin_write, db
from .models import (
    AcademicYear, Account, ClassEnrollment, ClassFolder, DepartmentArchive, InstitutionalSetting,
    Student, StudentRegistration,
)


PLACEMENT = ("department_id", "academic_year_id", "year_level_id", "section_id")
EMAIL = re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+", re.ASCII)
INVALID_INVITATION = "Registration could not be verified. Check your invitation and roster details or contact the college office."


def verified_email(value):
    email = value.strip().lower()
    if len(email) <= 254 and EMAIL.fullmatch(email):
        return email
    raise ValueError("Enter a valid college email address.")


def current_enrollments():
    today = datetime.now(COLLEGE_TIME).date()
    return select(ClassEnrollment).join(ClassEnrollment.class_folder).join(ClassFolder.academic_year).where(
        ClassFolder.archived_at.is_(None), AcademicYear.starts_on <= today, AcademicYear.ends_on > today,
        ClassEnrollment.starts_on <= today, ClassEnrollment.ends_on.is_(None),
        ~ClassFolder.department_id.in_(select(DepartmentArchive.department_id)),
        ~AcademicYear.id.in_(select(cast(InstitutionalSetting.value, Integer)).where(
            InstitutionalSetting.key == "PAUSED_YEAR"
        )),
    )


def issue_invitation(identifier):
    token = token_urlsafe(32)
    begin_write()
    contact = db.session.scalar(select(StudentRegistration).join(StudentRegistration.student)
        .where(Student.registration_number == identifier).with_for_update())
    if contact is None or db.session.scalar(select(Account.id).where(
        (Account.identifier == identifier) | (Account.student_id == contact.student_id)
    )):
        raise click.ClickException("An eligible roster contact without an account is required.")
    enrollments = db.session.scalars(current_enrollments().where(
        ClassEnrollment.student_id == contact.student_id
    ).limit(2)).all()
    if len(enrollments) != 1:
        raise click.ClickException("Exactly one active enrollment in the current academic period is required.")
    contact.enrollment_id = enrollments[0].id
    contact.invitation_digest = sha256(token.encode()).hexdigest()
    contact.expires_at = auth.utc_now() + timedelta(hours=24)
    contact.consumed_at = None
    auth.audit("invitation_issued", "student")
    db.session.commit()
    return token


def register(form, identifier):
    password = form.get("password", "")
    auth.validate_password(password)
    if password != form.get("confirmation"):
        raise ValueError("The passwords must match.")
    code = form.get("invitation", "").strip()
    if not identifier or not auth.SESSION_TOKEN.fullmatch(code):
        raise ValueError(INVALID_INVITATION)
    email = verified_email(form.get("email", ""))
    digest = sha256(code.encode()).hexdigest()
    # Check the high-entropy token before the expensive hash, then recheck under lock.
    if not db.session.scalar(select(StudentRegistration.student_id)
        .where(StudentRegistration.invitation_digest == digest, StudentRegistration.consumed_at.is_(None))):
        raise ValueError(INVALID_INVITATION)
    db.session.rollback()
    password_hash = generate_password_hash(password)
    begin_write()
    contact = db.session.scalar(select(StudentRegistration)
        .where(StudentRegistration.invitation_digest == digest).with_for_update())
    now = auth.utc_now()
    if not contact or contact.consumed_at or not contact.expires_at or contact.expires_at <= now:
        raise ValueError(INVALID_INVITATION)
    enrollment = db.session.scalar(current_enrollments().where(
        ClassEnrollment.id == contact.enrollment_id, ClassEnrollment.student_id == contact.student_id
    ).with_for_update())
    if (
        enrollment is None or identifier != contact.student.registration_number
        or email != contact.college_email
        or " ".join(form.get("name", "").split()).casefold() != " ".join(contact.student.name.split()).casefold()
        or any(form.get(field) != str(getattr(enrollment.class_folder, field)) for field in PLACEMENT)
    ):
        raise ValueError(INVALID_INVITATION)
    account = Account(identifier=identifier, student_id=contact.student_id, role="student",
                      active=True, password_hash=password_hash)
    contact.consumed_at = now
    db.session.add(account)
    try:
        db.session.flush()
        auth.audit("registered", "student", account.id, auth.network_key())
        auth.clear_failed_attempts("register", identifier)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ValueError(INVALID_INVITATION) from None
