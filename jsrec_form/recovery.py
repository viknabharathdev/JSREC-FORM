"""Operator-assisted recovery with expiring, single-use codes."""

from datetime import timedelta
from hashlib import sha256
from secrets import token_urlsafe

from sqlalchemy import select
from werkzeug.security import generate_password_hash

from . import auth, notifications
from .extensions import begin_write, db
from .institutional import record_event
from .models import Account, AccountRecovery


INVALID_RECOVERY = "Recovery could not be verified. Check your details or contact the college office."


def stage_recovery(account, actor_id=None):
    if not account.active:
        raise ValueError("Activate the account before issuing recovery.")
    token = token_urlsafe(32)
    digest = sha256(token.encode()).hexdigest()
    row = db.session.get(AccountRecovery, account.id, with_for_update=True)
    expires = auth.utc_now() + timedelta(minutes=30)
    if row:
        row.digest, row.expires_at = digest, expires
    else:
        db.session.add(AccountRecovery(account_id=account.id, digest=digest, expires_at=expires))
    record_event("recovery_issued", f"account:{account.id}", actor_id)
    auth.audit("recovery_issued", account.role, account.id)
    return token


def recover(code, token, password, confirmation):
    auth.validate_password(password)
    if password != confirmation:
        raise ValueError("The passwords must match.")
    if not code or not auth.SESSION_TOKEN.fullmatch(token):
        raise ValueError(INVALID_RECOVERY)
    digest = sha256(token.encode()).hexdigest()
    candidate = db.session.scalar(select(Account.id).join(AccountRecovery).where(
        Account.identifier == code, Account.active.is_(True),
        AccountRecovery.digest == digest, AccountRecovery.expires_at > auth.utc_now(),
    ))
    db.session.rollback()
    if not candidate:
        raise ValueError(INVALID_RECOVERY)
    hashed = generate_password_hash(password)
    begin_write()
    account = db.session.scalar(select(Account).where(Account.id == candidate).with_for_update())
    proof = db.session.get(AccountRecovery, candidate, with_for_update=True)
    if not account or not account.active or not proof or proof.digest != digest or proof.expires_at <= auth.utc_now():
        raise ValueError(INVALID_RECOVERY)
    account.password_hash = hashed
    auth.revoke_sessions(candidate)
    auth.invalidate_recovery(candidate)
    auth.clear_failed_attempts("recovery", code)
    auth.audit("password_recovered", account.role, account.id, auth.network_key())
    record_event("password_recovered", f"account:{candidate}", candidate)
    notifications.for_account(account.id, "password_recovered")
    role = account.role
    db.session.commit()
    return role
