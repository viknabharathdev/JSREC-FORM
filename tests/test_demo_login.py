from datetime import datetime
from zoneinfo import ZoneInfo, reset_tzpath

from sqlalchemy import select
from werkzeug.security import check_password_hash

from demo_clients import login
from jsrec_form.applications import COLLEGE_TIME
from jsrec_form.extensions import db
from jsrec_form.models import Application, DemoAccount
from test_approvals import build_app, decide, post, snapshot, upload_signature  # noqa: F401


def test_portal_entry_login_logout_and_session_ownership(build_app):
    app = build_app()
    client = app.test_client()
    home = client.get("/").data
    assert all(path in home for path in (b"/student/login", b"/faculty/login", b"/hod/login"))
    assert client.get("/workspace/student").status_code == 302
    assert client.post("/workspace/student/applications/leave").status_code == 401
    assert client.get("/student/login").status_code == 200
    with client.session_transaction() as before:
        old_csrf = before["demo_csrf"]
    response = login(client)
    assert response.status_code == 303 and response.location == "/workspace/student"
    with client.session_transaction() as signed_in:
        assert signed_in["demo_csrf"] != old_csrf and "demo_account_id" in signed_in
    with app.app_context():
        account = db.session.scalar(select(DemoAccount).where(DemoAccount.identity_key == "student"))
        secret = app.config["TEST_DEMO_PASSWORDS"]["DEMO-101"]
        assert secret != account.password_hash and check_password_hash(account.password_hash, secret)
    dashboard = client.get("/workspace/student?student_id=2&role=hod").data
    assert b"Avery Rao" in dashboard and b"Demo identity" not in dashboard and b"Morgan Shah" not in dashboard
    assert b'aria-controls="student-menu"' in dashboard and b'<dialog id="student-menu"' in dashboard
    assert client.get("/workspace/faculty").status_code == 404
    assert client.get("/workspace/hod").status_code == 404
    assert client.post("/workspace/identity", data={"identity": "faculty"}).status_code == 404
    assert client.post("/workspace/logout", data={"csrf": old_csrf}).status_code == 400
    assert post(client, "/workspace/logout").status_code == 303
    assert client.get("/workspace/student").status_code == 302
    assert client.post("/workspace/student/applications/leave").status_code == 401


def test_invalid_credentials_cannot_select_an_identity(build_app):
    app = build_app()
    student_secret = app.config["TEST_DEMO_PASSWORDS"]["DEMO-101"]
    client = app.test_client()
    for portal, identifier, password in (
        ("student", "DEMO-101", "wrong-password"),
        ("student", "DEMO-102", student_secret),
        ("faculty", "DEMO-101", student_secret),
        ("hod", "DEMO-101", student_secret),
    ):
        assert client.get(f"/{portal}/login").status_code == 200
        response = post(client, f"/{portal}/login", identifier=identifier, password=password, role="student")
        assert response.status_code == 401 and b"correct" in response.data
    assert client.post("/student/login", data={"identifier": "DEMO-101", "password": student_secret}).status_code == 400
    assert client.get("/workspace/student").status_code == 302


def test_password_rotation_revokes_current_demo_session(build_app):
    app = build_app()
    client = app.test_client()
    assert login(client).status_code == 303
    reset = app.test_cli_runner().invoke(args=["demo-init", "--reset-passwords"])
    assert reset.exit_code == 0 and "DEMO-101" in reset.output
    assert client.get("/workspace/student").status_code == 302
    assert login(client).status_code == 401  # previous credentials


def test_demo_is_unavailable_under_production_config(build_app):
    app = build_app()
    client = app.test_client()
    assert login(client).status_code == 303
    app.config["ENVIRONMENT"] = "production"
    for portal in ("student", "faculty", "hod"):
        response = client.get(f"/{portal}/login")
        assert response.status_code == 200 and b'name="password"' not in response.data
        assert client.post(f"/{portal}/login", data={"identifier": "DEMO-101"}).status_code == 404
    assert client.get("/workspace/student").status_code == 404


def test_authenticated_student_submission_and_staff_approval(build_app):
    app = build_app()
    student, advisor, hod = [app.test_client() for _ in range(3)]
    assert login(student).status_code == 303
    assert login(advisor, "faculty").status_code == 303
    assert login(hod, "hod").status_code == 303
    for client in (advisor, hod):
        assert upload_signature(client).status_code == 303
    day = datetime.now(COLLEGE_TIME).date().isoformat()
    assert post(student, "/workspace/student/applications/od", description="Synthetic portal verification",
                from_date=day, to_date=day, mentor_informed="yes", advisor_informed="yes").status_code == 303
    assert post(student, "/workspace/logout").status_code == 303
    with app.app_context():
        application_id = db.session.scalar(select(Application.id))
    assert b"Synthetic portal verification" in advisor.get(f"/workspace/reviews/mentor/{application_id}").data
    assert decide(advisor, "advisor", application_id).status_code == 409
    assert decide(advisor, "mentor", application_id).status_code == 303
    assert decide(advisor, "advisor", application_id).status_code == 303
    assert decide(hod, "hod", application_id).status_code == 303
    assert snapshot(app, application_id)[0] == "approved"
    assert login(student).status_code == 303
    for path in ("apply", "applications", "payments", "semester", "profile"):
        assert student.get(f"/workspace/student/{path}").status_code == 200
    detail = student.get(f"/workspace/student/applications/{application_id}").data
    assert detail.count(b">Signed</span>") == 3


def test_tzdata_supplies_kolkata_without_system_zoneinfo(monkeypatch):
    monkeypatch.setenv("PYTHONTZPATH", "")
    reset_tzpath()
    try:
        assert ZoneInfo.no_cache("Asia/Kolkata").key == "Asia/Kolkata"
    finally:
        monkeypatch.delenv("PYTHONTZPATH")
        reset_tzpath()
