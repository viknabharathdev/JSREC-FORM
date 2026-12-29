import pytest
from sqlalchemy import text

from jsrec_form import create_app
from jsrec_form.config import load_config
from jsrec_form.extensions import db


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("JSREC_ENV", "testing")
    return create_app()


def test_home_renders_base_and_home_templates(app):
    response = app.test_client().get("/")

    assert response.status_code == 200
    assert response.mimetype == "text/html"
    assert b"<title>JSREC-FORM</title>" in response.data
    assert b"Jai Shriram Engineering College" in response.data
    assert b"Leave and On-Duty Management" in response.data


def test_health_reports_application_status(app):
    response = app.test_client().get("/health")

    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_testing_configuration_initializes_extensions(app):
    assert app.testing
    assert app.extensions["migrate"].db is db
    assert load_config()["SQLALCHEMY_DATABASE_URI"] == "sqlite:///:memory:"
    with app.app_context():
        assert db.session.execute(text("SELECT 1")).scalar_one() == 1


def test_development_configuration_starts_without_mysql(monkeypatch):
    monkeypatch.setenv("JSREC_ENV", "development")
    monkeypatch.setenv("MYSQL_HOST", "localhost")
    monkeypatch.setenv("MYSQL_PORT", "3307")
    monkeypatch.setenv("MYSQL_USER", "local_user")
    monkeypatch.setenv("MYSQL_DATABASE", "local_db")
    monkeypatch.setenv("MYSQL_PASSWORD", "synthetic@:/#password")

    app = create_app()
    assert not app.testing
    with app.app_context():
        url = db.engine.url
        assert url.drivername == "mysql+pymysql"
        assert (url.host, url.port, url.username, url.database) == (
            "localhost", 3307, "local_user", "local_db"
        )
        assert url.password == "synthetic@:/#password"
    assert app.test_client().get("/health").status_code == 200


def test_explicit_mysql_tls_and_private_signature_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("JSREC_ENV", "development")
    monkeypatch.setenv("MYSQL_SSL_CA", str(tmp_path / "mysql-ca.pem"))
    monkeypatch.setenv("JSREC_SIGNATURE_DIRECTORY", str(tmp_path / "signatures"))
    app = create_app()
    assert app.config["SIGNATURE_DIRECTORY"] == (tmp_path / "signatures").resolve()
    with app.app_context():
        assert db.engine.url.query["ssl_ca"] == str(tmp_path / "mysql-ca.pem")
        assert db.engine.url.query["ssl_check_hostname"] == "true"
    monkeypatch.setenv("JSREC_SIGNATURE_DIRECTORY", app.static_folder)
    with pytest.raises(ValueError, match="separate from public static"):
        create_app()
