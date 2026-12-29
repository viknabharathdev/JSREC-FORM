"""Bind newly registered accounts to an existing, verified enrollment."""

from datetime import datetime, timedelta
from hashlib import sha256
import re
from secrets import token_urlsafe

import click
from sqlalchemy import Integer, cast, select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from . import auth, notifications
from .applications import COLLEGE_TIME
from .extensions import begin_write, db
from .institutional import record_event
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


def invitation_state(contact, now=None):
    if contact.consumed_at:
        return "redeemed"
    if contact.revoked_at:
        return "revoked"
    if not contact.invitation_digest or not contact.expires_at:
        return "not_issued"
    return "pending" if contact.expires_at > (now or auth.utc_now()) else "expired"


def stage_invitation(contact, actor_id=None, *, replace_pending=False):
    identifier = contact.student.registration_number
    if not auth.normalize_identifier(identifier) or db.session.scalar(select(Account.id).where(
        (Account.identifier == identifier) | (Account.student_id == contact.student_id)
    )):
        raise ValueError("An eligible roster contact without an account is required.")
    if not replace_pending and invitation_state(contact) == "pending":
        raise ValueError("Revoke the current invitation before reissuing.")
    enrollments = db.session.scalars(current_enrollments().where(
        ClassEnrollment.student_id == contact.student_id
    ).limit(2)).all()
    if len(enrollments) != 1:
        raise ValueError("Exactly one current enrollment is required.")
    token = token_urlsafe(32)
    contact.enrollment_id = enrollments[0].id
    contact.invitation_digest = sha256(token.encode()).hexdigest()
    contact.expires_at = auth.utc_now() + timedelta(hours=24)
    contact.consumed_at = None
    contact.revoked_at = None
    auth.audit("invitation_issued", "student")
    record_event("invitation_issued", f"student:{contact.student_id}", actor_id)
    return token


def issue_invitation(identifier):
    begin_write()
    contact = db.session.scalar(select(StudentRegistration).join(StudentRegistration.student)
        .where(Student.registration_number == identifier).with_for_update())
    if contact is None:
        raise click.ClickException("An eligible roster contact without an account is required.")
    try:
        token = stage_invitation(contact, replace_pending=True)
    except ValueError as error:
        db.session.rollback()
        raise click.ClickException(str(error)) from None
    db.session.commit()
    return token


def verified_contact(digest, lock=False):
    query = select(StudentRegistration).where(StudentRegistration.invitation_digest == digest)
    contact = db.session.scalar(query.with_for_update() if lock else query)
    if not contact or invitation_state(contact) != "pending":
        raise ValueError(INVALID_INVITATION)
    query = current_enrollments().where(
        ClassEnrollment.id == contact.enrollment_id, ClassEnrollment.student_id == contact.student_id
    )
    enrollment = db.session.scalar(query.with_for_update() if lock else query)
    if enrollment is None:
        raise ValueError(INVALID_INVITATION)
    return contact, enrollment


def verify_invitation(code, submitted_email):
    if not auth.SESSION_TOKEN.fullmatch(code):
        raise ValueError(INVALID_INVITATION)
    digest = sha256(code.encode()).hexdigest()
    contact, _ = verified_contact(digest)
    if verified_email(submitted_email) != contact.college_email:
        raise ValueError(INVALID_INVITATION)
    return digest


def register(form, identifier=None, verified_digest=None):
    password = form.get("password", "")
    auth.validate_password(password)
    if password != form.get("confirmation"):
        raise ValueError("The passwords must match.")
    if not verified_digest:
        if not identifier:
            raise ValueError(INVALID_INVITATION)
        verified_digest = verify_invitation(form.get("invitation", "").strip(), form.get("email", ""))

    # Confirm it is a live invitation before the expensive hash, then recheck under lock.
    verified_contact(verified_digest)
    db.session.rollback()
    password_hash = generate_password_hash(password)
    begin_write()
    contact, enrollment = verified_contact(verified_digest, lock=True)
    student = contact.student
    if not auth.normalize_identifier(student.registration_number):
        raise ValueError(INVALID_INVITATION)
    if identifier and (
        identifier != student.registration_number
        or verified_email(form.get("email", "")) != contact.college_email
        or " ".join(form.get("name", "").split()).casefold() != " ".join(student.name.split()).casefold()
        or any(form.get(field) != str(getattr(enrollment.class_folder, field)) for field in PLACEMENT)
    ):
        raise ValueError(INVALID_INVITATION)
    account = Account(identifier=student.registration_number, student_id=contact.student_id, role="student",
                      active=True, password_hash=password_hash)
    contact.consumed_at = auth.utc_now()
    db.session.add(account)
    try:
        db.session.flush()
        auth.audit("registered", "student", account.id, auth.network_key())
        notifications.for_account(account.id, "account_registered")
        auth.clear_failed_attempts("register", student.registration_number)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ValueError(INVALID_INVITATION) from None
