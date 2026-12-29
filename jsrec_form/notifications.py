"""In-app notices accompany the original transaction and grant no record access."""

from flask import g, url_for
from sqlalchemy import func, select

from . import auth
from .extensions import db
from .models import Account, Notification


LABELS = {
    "application_received": "An application is ready for your review.",
    "stage_approved": "Your application cleared an approval stage.",
    "application_approved": "Your application received final approval.",
    "application_rejected": "Your application was rejected.",
    "fine_assigned": "A fine was assigned to your application.",
    "payment_recorded": "A payment is awaiting your verification.",
    "payment_verified": "Your payment was verified.",
    "payment_rejected": "Your payment declaration was rejected.",
    "pdf_enabled": "Download access was enabled for one of your semester records.",
    "pdf_disabled": "Download access was revoked for one of your semester records.",
    "account_registered": "Your student account is active.",
    "account_activated": "Your account was activated.",
    "account_deactivated": "Your account was deactivated.",
    "password_changed": "Your account password was changed.",
    "password_recovered": "Your account password was reset with a recovery code.",
    "contact_changed": "Your profile contact details were updated.",
}


def for_account(account_id, kind, application=None, stage=None):
    if account_id is not None:
        db.session.add(Notification(
            account_id=account_id, kind=kind, application_id=application.id if application else None,
            stage=stage, created_at=auth.utc_now(),
        ))


def for_student(application, kind, stage=None):
    if auth.enabled():
        account_id = db.session.scalar(select(Account.id).where(
            Account.role == "student", Account.student_id == application.sheet.student_id,
        ))
        for_account(account_id, kind, application, stage)


def for_pdf_students(student_ids, enabled):
    if student_ids and auth.enabled():
        accounts = db.session.scalars(select(Account.id).where(
            Account.role == "student", Account.student_id.in_(student_ids),
        ))
        for account_id in accounts:
            for_account(account_id, "pdf_enabled" if enabled else "pdf_disabled")


def for_reviewer(application, stage, kind="application_received"):
    reviewer_id = getattr(application, f"{stage}_id")
    if not reviewer_id or not auth.enabled():
        return
    role = "hod" if stage == "hod" else "faculty"
    query = select(Account.id).where(Account.faculty_id == reviewer_id, Account.role == role)
    if stage == "hod":
        if not application.class_folder:
            return
        query = query.where(Account.department_id == application.class_folder.department_id)
    for_account(db.session.scalar(query), kind, application, stage)


def owned_notices():
    return select(Notification).where(Notification.account_id == g.auth_account_id)


def unread_count():
    return db.session.scalar(select(func.count(Notification.id)).where(
        Notification.account_id == g.auth_account_id, Notification.read_at.is_(None),
    ))


def notice_link(notice):
    if notice.kind == "application_received":
        return url_for("workspace.review_inbox", stage=notice.stage)
    if notice.kind == "payment_recorded":
        return url_for("workspace.payment_inbox", stage=notice.stage)
    if notice.application_id:
        return url_for("workspace.application_detail", application_id=notice.application_id)
    if notice.kind.startswith("pdf_"):
        return url_for("workspace.student_section", page="semester")
    return url_for("workspace.password_settings") if notice.kind.startswith("password_") else None
