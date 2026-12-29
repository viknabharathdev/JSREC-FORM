"""Institutional privileges, audit records, and runtime policy overrides."""

from decimal import Decimal
import re

from flask import current_app, g, has_request_context
from sqlalchemy import select

from .auth import utc_now
from .extensions import db
from .models import AdministrativeEvent, InstitutionalSetting


MONEY = re.compile(r"[0-9]{1,8}(?:\.[0-9]{1,2})?")
SCOPES = ("academic", "accounts", "invitations", "settings", "audit")
SETTINGS = {
    "SEMESTER_ALLOWANCE": "Combined semester allowance",
    "FINE_MAX_AMOUNT": "Maximum fine (₹)",
    "POLL_SECONDS": "Dashboard refresh interval (seconds)",
}


def record_event(action, subject, actor_id=None):
    db.session.add(AdministrativeEvent(action=action, subject=str(subject),
                                          actor_id=actor_id, occurred_at=utc_now()))


def parse_setting(key, raw):
    if key == "FINE_MAX_AMOUNT":
        if not MONEY.fullmatch(raw) or Decimal(raw) <= 0:
            raise ValueError("Enter a positive fine ceiling with up to two decimal places.")
        return Decimal(raw)
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 9:
        raise ValueError("Enter a nonnegative whole number.")
    value = int(raw)
    if key == "POLL_SECONDS" and value != 0 and not 5 <= value <= 300:
        raise ValueError("Enter 0 or a refresh interval between 5 and 300 seconds.")
    return value


def policy(key):
    if has_request_context() and g.get("auth_account_id") is not None:
        if "institution_settings" not in g:
            # This read must not start the route's SQLAlchemy write transaction.
            with db.engine.connect() as connection:
                g.institution_settings = dict(connection.execute(select(
                    InstitutionalSetting.key, InstitutionalSetting.value
                )).all())
        if key in g.institution_settings:
            return parse_setting(key, g.institution_settings[key])
    if key in {"PAUSED_YEAR", "PAUSED_SEMESTER"}:
        return None
    return current_app.config[key]
