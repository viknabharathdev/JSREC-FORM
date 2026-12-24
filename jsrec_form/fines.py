"""Manual fine and payment transitions, serialized on the parent application."""
from datetime import date, datetime, timezone
from decimal import Decimal
import re

from .applications import COLLEGE_TIME
from .extensions import db
from .models import Fine, PaymentDeclaration, PaymentVerification


MONEY = re.compile(r"[0-9]{1,8}(?:\.[0-9]{1,2})?")


class FineError(ValueError):
    pass


class FineConflict(FineError):
    pass


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def stage_fine(application, stage):
    return next((fine for fine in application.fines if fine.stage == stage), None)


def unresolved_fine(application, stage):
    fine = stage_fine(application, stage)
    return fine is not None and fine.status != "verified"


def assign_fine(application, stage, reviewer, amount, reason, maximum):
    if stage_fine(application, stage):
        raise FineConflict("A fine already exists for this approval stage.")
    amount = amount.strip()
    if not MONEY.fullmatch(amount) or not 0 < Decimal(amount) <= maximum:
        raise FineError(
            f"Enter a positive fine amount up to ₹{maximum:,.2f} with at most two decimal places."
        )
    reason = reason.strip()
    if not reason or len(reason) > 1000:
        raise FineError("Enter a fine reason of 1–1,000 characters.")
    db.session.add(Fine(
        application=application, stage=stage, reviewer=reviewer,
        amount=Decimal(amount), reason=reason, assigned_at=utc_now(),
    ))


def record_payment(fine, method, reference, paid_on, remarks):
    if fine.status != "outstanding":
        raise FineConflict("This fine is already paid or awaiting verification.")
    reference, remarks = reference.strip(), remarks.strip()
    if method not in PaymentDeclaration.METHODS:
        raise FineError("Choose a payment method.")
    if method == "bank_transfer" and not reference:
        raise FineError("Enter a payment reference for bank transfers.")
    if len(reference) > 120 or len(remarks) > 1000:
        raise FineError("Use at most 120 characters for the reference and 1,000 for remarks.")
    try:
        paid_on = date.fromisoformat(paid_on)
    except ValueError:
        raise FineError("Enter a valid payment date.") from None
    if paid_on > datetime.now(COLLEGE_TIME).date():
        raise FineError("Payment date cannot be in the future.")
    db.session.add(PaymentDeclaration(
        fine=fine, method=method, reference=reference or None, payment_date=paid_on,
        remarks=remarks or None, recorded_at=utc_now(),
    ))
    fine.status = "pending_verification"


def verify_payment(fine, declaration_id, reviewer, choice, reason):
    declaration = fine.latest_declaration
    if (fine.status != "pending_verification" or declaration is None
            or declaration.id != declaration_id or declaration.verification):
        raise FineConflict("This payment declaration is no longer awaiting verification.")
    if choice not in ("verified", "rejected"):
        raise FineError("Choose Verify payment or Reject payment evidence.")
    reason = reason.strip()
    if len(reason) > 1000 or (choice == "rejected" and not reason):
        raise FineError("Enter a rejection reason of 1–1,000 characters." if choice == "rejected"
                        else "Use at most 1,000 characters for remarks.")
    db.session.add(PaymentVerification(
        declaration=declaration, reviewer=reviewer, decision=choice,
        reason=reason or None, decided_at=utc_now(),
    ))
    fine.status = "verified" if choice == "verified" else "outstanding"
