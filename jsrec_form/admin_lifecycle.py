"""Authorized issuance, revocation, and operator-assisted recovery."""

from flask import abort, render_template, request
from sqlalchemy import select

from . import auth
from .admin import admin, lock_actor, protected
from .admin_academics import changed
from .extensions import begin_write, db
from .institutional import record_event
from .models import Account, ClassEnrollment, ClassFolder, Student, StudentRegistration
from .recovery import stage_recovery
from .registration import current_enrollments, invitation_state, stage_invitation


@admin.post("/invitations/issue")
@protected("invitations", fresh=True)
def issue_invitations():
    mode = request.form.get("mode")
    begin_write()
    actor = lock_actor("invitations")
    query = select(StudentRegistration)
    if mode == "class":
        folder_id = request.form.get("folder_id", type=int)
        if not folder_id:
            abort(400, "Choose a class.")
        folder = db.get_or_404(ClassFolder, folder_id)
        enrollments = current_enrollments().where(ClassFolder.id == folder.id).with_only_columns(
            ClassEnrollment.student_id
        )
        query = query.where(StudentRegistration.student_id.in_(enrollments))
    elif mode == "selected":
        identifiers = sorted(set(request.form.getlist("selected")))
        if not identifiers or any(not value.isascii() or not value.isdecimal() or len(value) > 10 for value in identifiers):
            abort(400, "Select at least one verified student from this list.")
        query = query.where(StudentRegistration.student_id.in_(map(int, identifiers)))
    elif mode == "individual":
        code = auth.normalize_identifier(request.form.get("identifier", ""))
        query = query.join(StudentRegistration.student).where(Student.registration_number == code)
    else:
        abort(400)
    contacts = db.session.scalars(query.order_by(StudentRegistration.student_id).with_for_update()).all()
    issued = []
    skipped = []
    for contact in contacts:
        try:
            token = stage_invitation(contact, actor.id)
        except ValueError as error:
            skipped.append((contact.student.registration_number, str(error)))
        else:
            issued.append((contact.student.registration_number, contact.college_email, token))
    db.session.commit()
    return render_template("admin/secrets.html", title="Registration invitation delivery",
                           invitations=issued, skipped=skipped)


@admin.post("/invitations/<int:student_id>/revoke")
@protected("invitations", fresh=True)
def revoke_invitation(student_id):
    begin_write()
    actor = lock_actor("invitations")
    contact = db.first_or_404(select(StudentRegistration).where(
        StudentRegistration.student_id == student_id
    ).with_for_update())
    if invitation_state(contact) == "pending":
        contact.revoked_at = auth.utc_now()
        contact.invitation_digest = None
        record_event("invitation_revoked", f"student:{student_id}", actor.id)
        auth.audit("invitation_revoked", "student")
        db.session.commit()
    return changed("invitations", "The invitation is no longer usable.")


@admin.post("/accounts/<int:account_id>/recovery")
@protected("accounts", fresh=True)
def issue_account_recovery(account_id):
    begin_write()
    actor = lock_actor("accounts")
    account = db.first_or_404(select(Account).where(
        Account.id == account_id, Account.role.in_(("student", "faculty", "hod"))
    ).with_for_update())
    try:
        code = stage_recovery(account, actor.id)
    except ValueError as exc:
        abort(409, str(exc))
    identifier = account.identifier
    db.session.commit()
    return render_template("admin/secrets.html", title="Account recovery delivery",
                           recovery_code=code, recovery_identifier=identifier)
