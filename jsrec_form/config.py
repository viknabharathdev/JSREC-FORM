import os
from decimal import Decimal

from .fines import MONEY

from sqlalchemy import URL


def load_config():
    environment = os.getenv("JSREC_ENV", "development")
    if environment not in {"development", "testing"}:
        raise ValueError("JSREC_ENV must be development or testing.")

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
    demo = os.getenv("JSREC_DEMO") == "1"
    if testing:
        database_url = "sqlite:///:memory:"
    elif demo:
        database_url = "sqlite:///cp003-demo.sqlite"
    else:
        database_url = URL.create(
            "mysql+pymysql",
            username=os.getenv("MYSQL_USER", "jsrec_form"),
            password=os.getenv("MYSQL_PASSWORD") or None,
            host=os.getenv("MYSQL_HOST", "127.0.0.1"),
            port=int(os.getenv("MYSQL_PORT", "3306")),
            database=os.getenv("MYSQL_DATABASE", "jsrec_form"),
            query={"charset": "utf8mb4"},
        )

    return {
        "TESTING": testing,
        "ENVIRONMENT": environment,
        "DEMO_ENABLED": demo,
        "SEMESTER_ALLOWANCE": allowance,
        "SEMESTER_TYPE_ALLOWANCES": type_limits,
        "FINE_MAX_AMOUNT": Decimal(fine_limit),
        "SECRET_KEY": os.getenv("SECRET_KEY") or None,
        "SQLALCHEMY_DATABASE_URI": database_url,
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
    }
