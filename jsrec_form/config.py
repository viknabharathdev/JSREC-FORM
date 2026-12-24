import os

from sqlalchemy import URL


def load_config():
    environment = os.getenv("JSREC_ENV", "development")
    if environment not in {"development", "testing"}:
        raise ValueError("JSREC_ENV must be development or testing.")

    testing = environment == "testing"
    if testing:
        database_url = "sqlite:///:memory:"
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
        "SECRET_KEY": os.getenv("SECRET_KEY") or None,
        "SQLALCHEMY_DATABASE_URI": database_url,
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
    }
