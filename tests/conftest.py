"""Run the same test suite against disposable MySQL schemas on request."""

import os
from uuid import uuid4

import pytest
from sqlalchemy import URL, create_engine, make_url

from jsrec_form.extensions import db


def pytest_addoption(parser):
    parser.addoption("--mysql", action="store_true", help="Use an isolated MySQL 8.4 schema per test.")


@pytest.fixture(scope="session")
def mysql_admin(pytestconfig):
    if not pytestconfig.getoption("--mysql"):
        yield None
        return
    url = URL.create(
        "mysql+pymysql",
        username=os.getenv("MYSQL_TEST_USER", "jsrec_test"),
        password=os.getenv("MYSQL_TEST_PASSWORD") or None,
        host=os.getenv("MYSQL_TEST_HOST", "127.0.0.1"),
        port=int(os.getenv("MYSQL_TEST_PORT", "3306")),
        query={"charset": "utf8mb4"},
    )
    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect():
            version = engine.dialect.server_version_info
            if version[:2] != (8, 4) or engine.dialect.is_mariadb:
                raise pytest.UsageError(f"--mysql requires MySQL 8.4. Server reported {version}.")
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(autouse=True)
def temporary_mysql_schema(mysql_admin, monkeypatch):
    if mysql_admin is None:
        yield
        return
    schema = f"jsrec_test_{uuid4().hex}"
    original_init = db.init_app
    engines = []
    created = False

    def configure(app):
        nonlocal created
        backend = make_url(app.config["SQLALCHEMY_DATABASE_URI"]).get_backend_name()
        if backend != "sqlite":
            original_init(app)
            return
        if not created:
            with mysql_admin.connect() as connection:
                connection.exec_driver_sql(f"CREATE DATABASE `{schema}` CHARACTER SET utf8mb4")
                created = True
        app.config["SQLALCHEMY_DATABASE_URI"] = mysql_admin.url.set(database=schema)
        original_init(app)
        with app.app_context():
            engines.append(db.engine)

    monkeypatch.setattr(db, "init_app", configure)
    try:
        yield
    finally:
        if created:
            for engine in engines:
                engine.dispose()
            with mysql_admin.connect() as connection:
                connection.exec_driver_sql(f"DROP DATABASE `{schema}`")
