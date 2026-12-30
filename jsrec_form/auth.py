"""Institutional account authentication and revocable sessions."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import re
from secrets import compare_digest, token_urlsafe

from flask import abort, current_app, g, request, session
from sqlalchemy import case, delete, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import begin_write, db
from .models import (
    Account, AccountRecovery, AccountSession, Administrator, AuthEvent, AuthThrottle, Department,
    DepartmentHod, Faculty, StaffDepartmentSetup, Student,
)


@dataclass(frozen=True)
class Identity:
    name: str
    workspace: str
    code: str
    advisor_department: str | None = None
    mentor: bool = False
    hod_staff_code: str | None = None
    current_hod: bool = True


IDENTIFIER = re.compile(r"[A-Z0-9][A-Z0-9._/-]{0,47}", re.ASCII | re.IGNORECASE)
SESSION_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)
RATE_WINDOW = 15 * 60
ACCOUNT_ATTEMPTS = 5


def enabled():
    return current_app.config["AUTH_ENABLED"]


def normalize_identifier(value):
    value = value.strip()
    if IDENTIFIER.fullmatch(value):
        code = value.upper()
        if not code.startswith("DEMO-"):
            return code
    return None


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = token_urlsafe(32)
    return session["csrf"]


def check_csrf():
    expected = session.get("csrf", "")
    supplied = request.form.get("csrf", "")
    if not expected or not compare_digest(expected.encode(), supplied.encode()):
        abort(400)


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def validate_password(password):
    if not 12 <= len(password) <= 256 or not password.strip():
        raise ValueError("Use a password of 12–256 characters.")


def private_key(purpose, value):
    key = current_app.secret_key
    if isinstance(key, str):
        key = key.encode()
    return hmac.new(key, f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()


def network_key():
    return private_key("network", request.remote_addr or "unknown")


def audit(action, role, account_id=None, network=None):
    db.session.add(AuthEvent(
        account_id=account_id, action=action, role=role, network_key=network, occurred_at=utc_now(),
    ))


def count_attempt(key, bucket):
    if db.engine.dialect.name == "mysql":
        statement = mysql_insert(AuthThrottle).values(key=key, bucket=bucket, attempts=1)
        statement = statement.on_duplicate_key_update([
            ("attempts", case((AuthThrottle.bucket == bucket, AuthThrottle.attempts + 1), else_=1)),
            ("bucket", bucket),
        ])
    else:
        statement = sqlite_insert(AuthThrottle).values(key=key, bucket=bucket, attempts=1)
        statement = statement.on_conflict_do_update(index_elements=[AuthThrottle.key], set_={
            "attempts": case((AuthThrottle.bucket == bucket, AuthThrottle.attempts + 1), else_=1),
            "bucket": bucket,
        })
    db.session.execute(statement)
    return db.session.scalar(select(AuthThrottle.attempts).where(AuthThrottle.key == key))


def rate_limited(purpose, code, role):
    now = int(datetime.now(timezone.utc).timestamp())
    bucket = now // RATE_WINDOW
    network = network_key()
    begin_write()
    count = count_attempt(private_key(purpose, network), bucket)
    limit = current_app.config["AUTH_NETWORK_ATTEMPTS"]
    if count <= limit and code is not None:
        count = count_attempt(private_key(purpose + "-identifier", code), bucket)
        limit = ACCOUNT_ATTEMPTS
    if count == limit + 1:
        audit("rate_limited", role, network=network)
    db.session.commit()
    return RATE_WINDOW - now % RATE_WINDOW if count > limit else None


def clear_failed_attempts(purpose, code):
    db.session.execute(delete(AuthThrottle).where(AuthThrottle.key == private_key(purpose + "-identifier", code)))


def token_digest():
    token = session.get("account_token", "")
    return hashlib.sha256(token.encode()).hexdigest() if SESSION_TOKEN.fullmatch(token) else None


def invalidate_recovery(account_id):
    db.session.execute(delete(AccountRecovery).where(AccountRecovery.account_id == account_id))


def revoke_sessions(account_id):
    db.session.execute(update(AccountSession).where(
        AccountSession.account_id == account_id, AccountSession.revoked_at.is_(None)
    ).values(revoked_at=utc_now()))


def revoke_current_session():
    digest = token_digest()
    if digest:
        db.session.execute(update(AccountSession).where(
            AccountSession.token_digest == digest, AccountSession.revoked_at.is_(None)
        ).values(revoked_at=utc_now()))


def create_session(account_id):
    token = token_urlsafe(32)
    now = utc_now()
    db.session.add(AccountSession(
        token_digest=hashlib.sha256(token.encode()).hexdigest(), account_id=account_id,
        created_at=now, expires_at=now + timedelta(minutes=current_app.config["AUTH_SESSION_MINUTES"]),
    ))
    return token


def set_session(token):
    session.clear()
    session.permanent = True
    session["account_token"] = token
    csrf_token()


def lock_session_account():
    query = select(Account).join(AccountSession).where(
        Account.id == g.auth_account_id, Account.active.is_(True),
        AccountSession.token_digest == token_digest(), AccountSession.revoked_at.is_(None),
        AccountSession.expires_at > utc_now(),
    )
    account = db.session.scalar(query.with_for_update())
    if account is None:
        abort(403)
    return account


def authenticate(role, submitted_code, password):
    code = normalize_identifier(submitted_code)
    retry = rate_limited("login", code, role)
    if retry:
        return False, retry
    row = db.session.execute(select(Account.id, Account.password_hash).where(
        Account.active.is_(True), Account.identifier == code, Account.role == role
    )).first() if code else None
    db.session.rollback()
    candidate = password if len(password) <= 256 else ""
    matched = check_password_hash(row.password_hash if row else current_app.config["AUTH_DUMMY_HASH"], candidate)
    if not row or not matched:
        audit("login_failed", role, row.id if row else None, network_key())
        db.session.commit()
        return False, None

    begin_write()
    account = db.session.scalar(select(Account).where(Account.id == row.id).with_for_update())
    if account is None or not account.active or account.password_hash != row.password_hash or account.role != role:
        db.session.rollback()
        return False, None
    revoke_current_session()
    token = create_session(account.id)
    clear_failed_attempts("login", code)
    audit("login", role, account.id, network_key())
    db.session.commit()
    set_session(token)
    return True, None


def authenticated_identity():
    digest = token_digest()
    g.staff_setup_required = False
    if not digest:
        return None
    query = select(
        Account.id, Account.role, Account.identifier, Account.mentor_enabled,
        Student.name.label("student_name"), Student.registration_number,
        Faculty.name.label("faculty_name"), Faculty.staff_code, Department.code.label("department"),
        DepartmentHod.faculty_id.label("current_hod_id"), Account.faculty_id, Account.department_id,
        Administrator.name.label("admin_name"), Administrator.scopes.label("admin_scopes"),
        StaffDepartmentSetup.department_id.label("setup_department_id"), StaffDepartmentSetup.confirmed_at,
    ).select_from(AccountSession).join(Account).outerjoin(Student, Account.student_id == Student.id).outerjoin(
        Faculty, Account.faculty_id == Faculty.id
    ).outerjoin(Department, Account.department_id == Department.id).outerjoin(
        DepartmentHod, Account.department_id == DepartmentHod.department_id
    ).outerjoin(Administrator, Account.id == Administrator.account_id).outerjoin(
        StaffDepartmentSetup, Account.id == StaffDepartmentSetup.account_id,
    ).where(
        AccountSession.token_digest == digest, AccountSession.revoked_at.is_(None),
        AccountSession.expires_at > utc_now(), Account.active.is_(True),
    )
    # Keep identity lookup outside the business transaction's lock order.
    with db.engine.connect() as connection:
        record = connection.execute(query).first()
    if record is None or normalize_identifier(record.identifier) is None:
        return None
    if record.role == "student" and normalize_identifier(record.registration_number) != record.identifier:
        return None
    if record.role == "admin" and record.admin_name:
        g.auth_account_id = record.id
        g.admin_scopes = frozenset(record.admin_scopes.split(","))
        return Identity(record.admin_name, "admin", record.identifier)
    if record.role != "student" and (not record.staff_code or normalize_identifier(record.staff_code) != record.identifier):
        return None
    g.auth_account_id = record.id
    if record.role == "student":
        return Identity(record.student_name, "student", record.registration_number)
    g.staff_setup_required = not (
        record.confirmed_at and record.setup_department_id == record.department_id
    )
    g.staff_department_id = record.department_id
    if record.role == "hod":
        return Identity(record.faculty_name, "hod", record.department, hod_staff_code=record.staff_code,
                        current_hod=record.current_hod_id == record.faculty_id)
    return Identity(record.faculty_name, "faculty", record.staff_code, record.department, record.mentor_enabled)


def logout():
    begin_write()
    revoke_current_session()
    audit("logout", g.identity.workspace, g.auth_account_id, network_key())
    db.session.commit()


def change_password(current, replacement):
    from .notifications import for_account

    try:
        validate_password(replacement)
    except ValueError as error:
        return str(error), None
    role = g.identity.workspace
    retry = rate_limited("password", str(g.auth_account_id), role)
    if retry:
        return "Password change temporarily unavailable. Try again later.", retry
    previous = db.session.scalar(select(Account.password_hash).where(Account.id == g.auth_account_id))
    db.session.rollback()
    if not previous or len(current) > 256 or not check_password_hash(previous, current):
        audit("password_failed", role, g.auth_account_id, network_key())
        db.session.commit()
        return "The current password could not be verified.", None
    if compare_digest(current.encode(), replacement.encode()):
        return "Choose a different password.", None
    new_hash = generate_password_hash(replacement)
    begin_write()
    account = db.session.scalar(select(Account).where(Account.id == g.auth_account_id).with_for_update())
    active_session = db.session.scalar(select(AccountSession).where(
        AccountSession.token_digest == token_digest(), AccountSession.revoked_at.is_(None),
        AccountSession.expires_at > utc_now(),
    ).with_for_update())
    if account is None or not account.active or account.password_hash != previous or active_session is None:
        db.session.rollback()
        return "Your sign-in changed. Sign in again before changing your password.", None
    account.password_hash = new_hash
    revoke_sessions(account.id)
    invalidate_recovery(account.id)
    token = create_session(account.id)
    clear_failed_attempts("password", str(account.id))
    audit("password_changed", role, account.id, network_key())
    for_account(account.id, "password_changed")
    db.session.commit()
    set_session(token)
    return None, None
