"""Sequential decisions on a locked application and its saved reviewers."""
from datetime import datetime, timezone

from sqlalchemy import select

from .extensions import db
from .fines import unresolved_fine
from .models import Application, ApprovalDecision, ClassFolder, Department, DepartmentHod
from .signatures import SignatureError, active_signature, read_signature


STAGE_LABELS = {"mentor": "Mentor", "advisor": "Class Advisor", "hod": "HOD"}
APPROVED_NEXT = {"mentor": "pending_advisor", "advisor": "pending_hod", "hod": "approved"}
PREREQUISITE = {"advisor": "mentor", "hod": "advisor"}


def pending_status(stage):
    return f"pending_{stage}"


def review_scope(stage, reviewer_id, department_code=None):
    query = select(Application).where(getattr(Application, f"{stage}_id") == reviewer_id)
    if stage == "hod":
        query = query.join(Application.class_folder).join(ClassFolder.department).where(
            Department.code == department_code
        )
    return query


def pending_reviews(query, stage):
    return query.where(Application.status == pending_status(stage))


def can_view_review(query, stage):
    return query.where(
        (Application.status == pending_status(stage))
        | Application.decisions.any(ApprovalDecision.stage == stage)
    )


class DecisionConflict(ValueError):
    pass


class InvalidDecision(ValueError):
    pass


def review_block(application, stage):
    """Check progression before an action. Later review holds belong here."""
    if application.status != pending_status(stage) or application.decision_at(stage):
        return "This application is no longer awaiting a decision at this stage."
    earlier = PREREQUISITE.get(stage)
    if earlier:
        previous = application.decision_at(earlier)
        if previous is None or previous.decision != "approve":
            return "The previous reviewer must approve before this stage can begin."
    return None


def record_decision(application, stage, reviewer, choice, remarks, expected_signature_id=None):
    """Append one decision and update the locked application in the same transaction."""
    if getattr(application, f"{stage}_id") != reviewer.id:
        raise DecisionConflict("The reviewer assignment no longer matches this request.")
    blocker = review_block(application, stage)
    if blocker:
        raise DecisionConflict(blocker)
    if choice not in ("approve", "reject"):
        raise InvalidDecision("Choose Approve or Reject.")
    if choice == "approve" and unresolved_fine(application, stage):
        raise DecisionConflict("Resolve the fine and verify payment before approving.")
    remarks = remarks.strip()
    if len(remarks) > 1000:
        raise InvalidDecision("Use at most 1,000 characters for remarks.")
    if choice == "reject" and not remarks:
        raise InvalidDecision("A rejection reason is required.")

    signature = None
    if choice == "approve":
        signature = active_signature(reviewer.id, lock_owner=True)
        if signature is None:
            raise InvalidDecision("Upload an active signature in Signature Settings before approving.")
        if signature.id != expected_signature_id:
            raise InvalidDecision("Confirm approval with the current signature shown below.")
        try:
            read_signature(signature)
        except SignatureError as error:
            raise InvalidDecision("The active image is unavailable. Replace it in Signature Settings.") from error

    resulting_status = APPROVED_NEXT[stage] if choice == "approve" else "rejected"
    if resulting_status == "pending_hod" and application.hod_id is None and application.class_folder:
        # CP-004 records have no HOD snapshot. Resolve this assignment once,
        # when first routing to the department, and retain it from then on.
        assignment = db.session.get(DepartmentHod, application.class_folder.department_id)
        if assignment is not None:
            application.hod_id = assignment.faculty_id

    entry = ApprovalDecision(
        application=application, stage=stage, reviewer=reviewer, decision=choice,
        signature_version_id=signature.id if signature else None,
        previous_status=application.status, resulting_status=resulting_status,
        remarks=remarks or None, decided_at=datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0),
    )
    application.status = resulting_status
    db.session.add(entry)
