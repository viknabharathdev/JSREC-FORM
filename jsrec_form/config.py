import os
from decimal import Decimal

from .institutional import MONEY

from sqlalchemy import URL


def load_config():
    environment = os.getenv("JSREC_ENV", "development")
    if environment not in {"development", "testing", "production"}:
        raise ValueError("JSREC_ENV must be development, testing, or production.")

    allowance = int(os.getenv("JSREC_SEMESTER_ALLOWANCE", "6"))
    if allowance < 0:
        raise ValueError("JSREC_SEMESTER_ALLOWANCE must be nonnegative.")

    type_limits = {kind: os.getenv(f"JSREC_{kind.upper()}_ALLOWANCE") for kind in ("leave", "od")}
    if any(value is not None for value in type_limits.values()):
        if any(value is None or not value.isdecimal() for value in type_limits.values()):
            raise ValueError("Configure both JSREC_LEAVE_ALLOWANCE and JSREC_OD_ALLOWANCE as nonnegative integers.")
        type_limits = {kind: int(value) for kind, value in type_limits.items()}
    else:
        type_limits = None

    fine_limit = os.getenv("JSREC_FINE_MAX_AMOUNT", "99999999.99")
    if not MONEY.fullmatch(fine_limit) or Decimal(fine_limit) <= 0:
        raise ValueError("JSREC_FINE_MAX_AMOUNT must be positive with up to two decimal places.")

    testing = environment == "testing"
    production = environment == "production"
    demo = testing and os.getenv("JSREC_DEMO") == "1"
    secret = os.getenv("SECRET_KEY") or None
    if production and (not secret or len(secret) < 32):
        raise ValueError("Production requires a private SECRET_KEY of at least 32 characters.")
    auth_enabled = not demo and bool(secret and len(secret) >= 32)
    session_minutes = int(os.getenv("JSREC_AUTH_SESSION_MINUTES", "480"))
    if not 5 <= session_minutes <= 1440:
        raise ValueError("JSREC_AUTH_SESSION_MINUTES must be between 5 and 1440.")
    network_attempts = int(os.getenv("JSREC_AUTH_NETWORK_ATTEMPTS", "120"))
    if not 10 <= network_attempts <= 10000:
        raise ValueError("JSREC_AUTH_NETWORK_ATTEMPTS must be between 10 and 10000.")
    trusted_hops = int(os.getenv("JSREC_TRUSTED_PROXY_HOPS", "0"))
    if not 0 <= trusted_hops <= 5:
        raise ValueError("JSREC_TRUSTED_PROXY_HOPS must be between 0 and 5.")
    poll_interval = int(os.getenv("JSREC_POLL_SECONDS", "30"))
    if poll_interval != 0 and not 5 <= poll_interval <= 300:
        raise ValueError("JSREC_POLL_SECONDS must be 0 or between 5 and 300.")
    if testing:
        database_url = "sqlite:///:memory:"
    else:
        mysql_options = {"charset": "utf8mb4"}
        if ssl_ca := os.getenv("MYSQL_SSL_CA"):
            mysql_options.update(ssl_ca=ssl_ca, ssl_check_hostname="true")
        database_url = URL.create(
            "mysql+pymysql",
            username=os.getenv("MYSQL_USER", "jsrec_form"),
            password=os.getenv("MYSQL_PASSWORD") or None,
            host=os.getenv("MYSQL_HOST", "127.0.0.1"),
            port=int(os.getenv("MYSQL_PORT", "3306")),
            database=os.getenv("MYSQL_DATABASE", "jsrec_form"),
            query=mysql_options,
        )

    signature_directory = os.getenv("JSREC_SIGNATURE_DIRECTORY")
    return {
        "TESTING": testing,
        "POLL_SECONDS": poll_interval,
        "ENVIRONMENT": environment,
        "DEMO_ENABLED": demo,
        "SEMESTER_ALLOWANCE": allowance,
        "SEMESTER_TYPE_ALLOWANCES": type_limits,
        "FINE_MAX_AMOUNT": Decimal(fine_limit),
        "SECRET_KEY": secret,
        "AUTH_ENABLED": auth_enabled,
        "AUTH_SESSION_MINUTES": session_minutes,
        "AUTH_NETWORK_ATTEMPTS": network_attempts,
        "TRUSTED_PROXY_HOPS": trusted_hops,
        "SQLALCHEMY_DATABASE_URI": database_url,
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        **({"SIGNATURE_DIRECTORY": signature_directory} if signature_directory else {}),
    }
