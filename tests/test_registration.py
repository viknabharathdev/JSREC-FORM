from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from secrets import token_urlsafe

from flask_migrate import upgrade
from sqlalchemy import func, select

import jsrec_form
from jsrec_form.auth import utc_now
from jsrec_form.extensions import db
from jsrec_form.models import (
    Account, Application, ClassEnrollment, ClassFolder, MentorGroup, Student, StudentRegistration,
)
from test_approvals import post
from test_institutional_auth import institution, sign_in, unlock  # noqa: F401


def roster(app, path, records=("REG-212",)):
    with app.app_context():
        folder = db.session.scalar(select(ClassFolder))
        group = db.session.scalar(select(MentorGroup))
        row = f"{folder.id},{folder.academic_year.starts_on},{group.id}"
    path.write_text(
        "registration_number,name,college_email,class_id,starts_on,mentor_group_id\n"
        + "".join(f"{code},Student {code},{code.lower()}@college.example,{row}\n" for code in records),
        encoding="utf-8",
    )
    return path


def import_roster(app, file, apply=False):
    args = ["academic", "import-roster", str(file)]
    return app.test_cli_runner().invoke(args=args + (["--apply"] if apply else []), input="y\n")


def invitation(app, code):
    result = app.test_cli_runner().invoke(args=["accounts", "invite-student", code])
    assert result.exit_code == 0, result.output
    return result.output.splitlines()[-1]


def signup_fields(app, code="REG-212"):
    with app.app_context():
        folder = db.session.scalar(select(ClassFolder))
        placement = {name: str(getattr(folder, name)) for name in
                     ("department_id", "academic_year_id", "year_level_id", "section_id")}
    password = token_urlsafe(22)
    return dict(identifier=code, name=f"Student {code}", email=f"{code.lower()}@college.example",
                **placement, password=password, confirmation=password)


def test_roster_review_invitation_and_persistent_authentication(institution, tmp_path):
    app, passwords = institution
    file = roster(app, tmp_path / "roster.csv")
    review = import_roster(app, file)
    assert review.exit_code == 0 and "No changes saved" in review.output
    with app.app_context():
        assert db.session.scalar(select(Student.id).where(Student.registration_number == "REG-212")) is None
    assert import_roster(app, file, apply=True).exit_code == 0
    assert import_roster(app, file, apply=True).exit_code != 0
    form = signup_fields(app)
    token = invitation(app, "REG-212")
    client = app.test_client()
    assert client.get("/student/signup").status_code == 200
    assert client.post("/student/signup", data={**form, "invitation": token}).status_code == 400
    assert post(client, "/student/signup", **{**form, "email": "another@college.example",
                "invitation": token}).status_code == 422
    assert post(client, "/student/signup", **{**form, "section_id": "999", "invitation": token}).status_code == 422
    assert post(client, "/student/signup", **{**form, "identifier": "REG-999", "invitation": token}).status_code == 422
    assert post(client, "/student/signup", **form, invitation=token, role="hod").status_code == 303
    assert post(client, "/student/signup", **form, invitation=token).status_code == 422
    with app.app_context():
        account = db.session.scalar(select(Account).where(Account.identifier == "REG-212"))
        contact = db.session.get(StudentRegistration, account.student_id)
        assert account.active and account.role == "student" and account.password_hash != form["password"]
        assert contact.consumed_at and contact.invitation_digest != token
        assert db.session.scalar(select(func.count()).select_from(ClassEnrollment)) == 2

    restarted = jsrec_form.create_app()
    student = restarted.test_client()
    assert sign_in(student, "student", "REG-212", "incorrect").status_code == 401
    assert sign_in(student, "student", "REG-212", form["password"]).status_code == 303
    assert student.get("/workspace/faculty").status_code == 404
    assert b"Student REG-212" in student.get("/workspace/student").data
    mentor = restarted.test_client()
    unlock(restarted, "STAFF-901")
    assert sign_in(mentor, "faculty", "STAFF-901", passwords["STAFF-901"]).status_code == 303
    inbox = "/workspace/reviews/mentor"
    assert b"0 pending" in mentor.get(inbox).data
    day = utc_now().date().isoformat()
    assert post(student, "/workspace/student/applications/leave", from_date=day, to_date=day,
                description="Synthetic registered student request", mentor_informed="yes",
                advisor_informed="yes").status_code == 303
    assert b"1 pending" in mentor.get(inbox).data
    with restarted.app_context():
        application = db.session.scalar(select(Application))
        assert application.mentor.staff_code == "STAFF-901"


def test_concurrent_registration_and_expired_invitation(institution, tmp_path):
    app, _ = institution
    assert import_roster(app, roster(app, tmp_path / "roster.csv"), apply=True).exit_code == 0
    old = invitation(app, "REG-212")
    with app.app_context():
        contact = db.session.scalar(select(StudentRegistration))
        contact.expires_at = utc_now() - timedelta(seconds=1)
        db.session.commit()
    form = signup_fields(app)
    client = app.test_client()
    client.get("/student/signup")
    assert post(client, "/student/signup", **form, invitation=old).status_code == 422
    token = invitation(app, "REG-212")
    assert token != old
    assert post(client, "/student/signup", **form, invitation=old).status_code == 422

    def register():
        client = app.test_client()
        client.get("/student/signup")
        return post(client, "/student/signup", **form, invitation=token).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: register(), range(2))) == [303, 422]


def test_bad_roster_rolls_back_all_rows(institution, tmp_path):
    app, _ = institution
    for records in (("REG-212", "REG-212"), ("REG-212", "DEMO-123")):
        result = import_roster(app, roster(app, tmp_path / "bad.csv", records), apply=True)
        assert result.exit_code != 0
        with app.app_context():
            assert db.session.scalar(select(func.count()).select_from(Student)) == 1
            assert db.session.scalar(select(func.count()).select_from(StudentRegistration)) == 0


def test_empty_catalog_and_authorized_setup(monkeypatch):
    monkeypatch.setenv("JSREC_ENV", "testing")
    monkeypatch.setenv("JSREC_DEMO", "0")
    monkeypatch.setenv("SECRET_KEY", token_urlsafe(40))
    app = jsrec_form.create_app()
    with app.app_context():
        upgrade()
    client = app.test_client()
    page = client.get("/student/signup")
    assert page.status_code == 200
    assert b"Account activation will open" in page.data and b'name="invitation"' not in page.data
    assert app.test_cli_runner().invoke(args=["academic", "add", "department", "BIO", "Biotechnology"]).exit_code == 0
    for kind, values in (("year", ["2026", "2026-01-01", "2027-01-01"]), ("level", ["First year"]), ("section", ["A"])):
        assert app.test_cli_runner().invoke(args=["academic", "add", kind, *values]).exit_code == 0
    assert b"Verify invitation" in client.get("/student/signup").data
    assert b"Biotechnology" not in client.get("/student/signup").data
