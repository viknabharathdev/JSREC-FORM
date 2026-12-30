from datetime import date, datetime, time, timedelta, timezone
from io import BytesIO
from secrets import token_urlsafe

import pytest
from flask_migrate import upgrade
from PIL import Image
from pypdf import PdfReader
from sqlalchemy import URL, select, update
from werkzeug.security import check_password_hash

import jsrec_form
from jsrec_form.applications import COLLEGE_TIME
from jsrec_form.auth import utc_now
from jsrec_form.config import load_config
from jsrec_form.extensions import db
from jsrec_form.models import (
    AcademicYear, Account, AccountSession, Application, AuthEvent, ClassAdvisorAssignment, ClassEnrollment,
    ClassFolder, Department, DepartmentHod, Faculty, MentorAssignment, MentorGroup, Notification, Section, Semester,
    SemesterPdfEvent, SemesterSheet, Student, StudentAcademicYear, YearLevel,
)
from jsrec_form.signatures import read_signature
from test_approvals import decide, post, upload_signature
from test_fines import assign, current_fine, declare, verify


@pytest.fixture
def institution(monkeypatch, tmp_path):
    monkeypatch.setenv("JSREC_ENV", "production")
    monkeypatch.setenv("JSREC_DEMO", "1")
    monkeypatch.setenv("SECRET_KEY", token_urlsafe(40))
    url = URL.create("sqlite", database=str(tmp_path / "institution.sqlite"))
    monkeypatch.setattr(jsrec_form, "load_config", lambda: {**load_config(), "SQLALCHEMY_DATABASE_URI": url})
    app = jsrec_form.create_app()
    app.config["SIGNATURE_DIRECTORY"] = tmp_path / "signatures"
    with app.app_context():
        upgrade()
        today = utc_now().replace(tzinfo=timezone.utc).astimezone(COLLEGE_TIME).date()
        starts, ends = today - timedelta(days=30), today + timedelta(days=30)
        year = AcademicYear(name="Synthetic institutional period", starts_on=starts, ends_on=ends)
        semester = Semester(academic_year=year, name="Semester 1", starts_on=starts, ends_on=ends)
        department = Department(code="CSE", name="Computing")
        section = Section(name="A")
        folder = ClassFolder(name="Synthetic class", academic_year=year, department=department,
                             year_level=YearLevel(name="Year 1"), section=section)
        advisor = Faculty(name="Test advisor", staff_code="STAFF-901")
        hod = Faculty(name="Test HOD", staff_code="STAFF-902")
        other_hod = Faculty(name="Test HOD replacement", staff_code="STAFF-903")
        student = Student(name="Test student", registration_number="REG-999")
        student_year = StudentAcademicYear(student=student, academic_year=year)
        group = MentorGroup(academic_year=year, mentor=advisor, name="Synthetic mentees")
        db.session.add_all([folder, hod, group, other_hod, semester])
        db.session.flush()
        db.session.add_all([
            SemesterSheet(student_year=student_year, semester_id=semester.id),
            ClassEnrollment(student_year=student_year, class_folder_id=folder.id, starts_on=starts),
            ClassAdvisorAssignment(class_folder=folder, advisor=advisor, starts_on=starts),
            MentorAssignment(student_year=student_year, mentor_group_id=group.id, starts_on=starts),
            DepartmentHod(department_id=department.id, faculty=hod),
        ])
        db.session.commit()
    passwords = {code: token_urlsafe(22) for code in ("REG-999", "STAFF-901", "STAFF-902")}
    runner = app.test_cli_runner()
    for role, code, params in (
        ("student", "REG-999", []), ("faculty", "STAFF-901", ["--department", "CSE", "--mentor"]),
        ("hod", "STAFF-902", ["--department", "CSE"]),
    ):
        answer = passwords[code] + "\n"
        result = runner.invoke(args=["accounts", "create", role, code, *params], input=answer * 2)
        assert result.exit_code == 0, (result.output, result.exception)
        assert passwords[code] not in result.output
    return app, passwords


def sign_in(client, role, identifier, password, *, confirm_department=True):
    target = f"/{role}/login"
    client.get(target)
    result = post(client, target, identifier=identifier, password=password)
    if confirm_department and result.location == "/staff/department":
        with client.application.app_context():
            department = db.session.scalar(select(Account.department_id).where(Account.identifier == identifier))
        if department is not None:
            assert post(client, result.location, department_id=department, confirm="yes").status_code == 303
    return result


def unlock(app, identifier):
    result = app.test_cli_runner().invoke(args=["accounts", "set-active", identifier, "active"])
    assert result.exit_code == 0, result.output


def test_production_provisioning_auth_and_session_revocation(institution):
    app, passwords = institution
    assert not app.config["DEMO_ENABLED"] and app.config["SESSION_COOKIE_SECURE"]
    assert app.test_cli_runner().invoke(args=["demo-init"]).exit_code != 0
    client = app.test_client()
    expected = passwords["REG-999"]
    assert sign_in(client, "student", "REG-999", expected).status_code == 401
    unlock(app, "REG-999")
    assert sign_in(client, "student", "DEMO-101", expected).status_code == 401
    assert sign_in(client, "faculty", "REG-999", expected).status_code == 401
    with client.session_transaction() as prior:
        prior_csrf = prior["csrf"]
    result = sign_in(client, "student", "reg-999", expected)
    assert result.status_code == 303
    cookie = result.headers["Set-Cookie"]
    assert all(flag in cookie for flag in ("__Host-jsrec=", "Secure", "HttpOnly", "SameSite=Lax"))
    with client.session_transaction() as current:
        assert current["csrf"] != prior_csrf and "demo_account_id" not in current
        token = current["account_token"]
    with app.app_context():
        account = db.session.scalar(select(Account).where(Account.identifier == "REG-999"))
        stored = db.session.scalar(select(AccountSession).where(AccountSession.account_id == account.id))
        assert stored.token_digest != token and check_password_hash(account.password_hash, expected)
    assert b"Test student" in client.get("/workspace/student?role=hod").data
    assert client.get("/workspace/faculty").status_code == 404
    assert client.post("/workspace/logout", data={"csrf": prior_csrf}).status_code == 400
    stolen = client.get_cookie("__Host-jsrec").value
    assert post(client, "/workspace/logout").status_code == 303
    client.set_cookie("__Host-jsrec", stolen)
    assert client.get("/workspace/student").status_code == 302
    with app.app_context():
        assert {"provisioned", "activated", "login_failed", "login", "logout"} <= set(
            db.session.scalars(select(AuthEvent.action)))
        assert db.session.scalar(select(AccountSession.revoked_at)) is not None


def test_production_password_change_reset_deactivation_and_expiration(institution):
    app, passwords = institution
    code = "REG-999"
    unlock(app, code)
    client, other = app.test_client(), app.test_client()
    for browser in (client, other):
        assert sign_in(browser, "student", code, passwords[code]).status_code == 303
    new = token_urlsafe(22)
    assert post(client, "/workspace/account/password", current="incorrect", replacement=new,
                confirmation=new).status_code == 422
    assert post(client, "/workspace/account/password", current=passwords[code], replacement=new,
                confirmation=new).status_code == 303
    assert client.get("/workspace/student").status_code == 200
    assert other.get("/workspace/student").status_code == 302
    with app.app_context():
        db.session.execute(update(AccountSession).values(expires_at=utc_now() - timedelta(seconds=1)))
        db.session.commit()
    assert client.get("/workspace/student").status_code == 302
    assert sign_in(client, "student", code, new).status_code == 303
    reset = token_urlsafe(21)
    runner = app.test_cli_runner()
    assert runner.invoke(args=["accounts", "reset-password", code], input=(reset + "\n")*2).exit_code == 0
    assert client.get("/workspace/student").status_code == 302
    assert sign_in(client, "student", code, new).status_code == 401
    assert sign_in(client, "student", code, reset).status_code == 303
    assert runner.invoke(args=["accounts", "set-active", code, "inactive"]).exit_code == 0
    assert client.get("/workspace/student").status_code == 302


def test_production_rate_limit_has_generic_failure_and_retry_after(institution):
    app, passwords = institution
    client = app.test_client()
    unlock(app, "REG-999")
    unknown = sign_in(client, "student", "REG-100", passwords["REG-999"])
    assert b"Enter the correct sign-in identifier and password." in unknown.data
    for _ in range(5):
        result = sign_in(client, "student", "REG-999", "incorrect")
        assert result.status_code == 401
        assert b"Enter the correct sign-in identifier and password." in result.data
    limited = sign_in(client, "student", "REG-999", passwords["REG-999"])
    assert limited.status_code == 429 and 1 <= int(limited.headers["Retry-After"]) <= 900
    assert client.get("/workspace/student").status_code == 302


def test_production_workflow_uses_stored_roles_and_department(institution):
    app, passwords = institution
    student, staff, hod = [app.test_client() for _ in range(3)]
    for browser, role, code in ((student, "student", "REG-999"), (staff, "faculty", "STAFF-901"),
                                (hod, "hod", "STAFF-902")):
        unlock(app, code)
        assert sign_in(browser, role, code, passwords[code]).status_code == 303
    assert upload_signature(staff).status_code == 303
    assert upload_signature(hod).status_code == 303
    day = date.today().isoformat()
    assert post(student, "/workspace/student/applications/leave", from_date=day, to_date=day,
                description="Synthetic production submission", mentor_informed="yes",
                advisor_informed="yes", student_id="1234").status_code == 303
    with app.app_context():
        application = db.session.scalar(select(Application))
        identifier, sheet_id = application.id, application.sheet_id
    assert hod.get(f"/workspace/reviews/hod/{identifier}").status_code == 404
    assert decide(staff, "mentor", identifier).status_code == 303
    assert decide(staff, "advisor", identifier).status_code == 303
    with app.app_context():
        replacement = db.session.scalar(select(Faculty).where(Faculty.staff_code == "STAFF-903"))
        db.session.scalar(select(DepartmentHod)).faculty_id = replacement.id
        db.session.commit()
    assert hod.get("/workspace/hod/students").status_code == 404
    assert decide(hod, "hod", identifier).status_code == 303
    assert student.get(f"/workspace/semester-sheets/{sheet_id}/preview.pdf").mimetype == "application/pdf"


def test_production_requires_a_secret(monkeypatch):
    monkeypatch.setenv("JSREC_ENV", "production")
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(ValueError, match="Production requires"):
        load_config()


def test_staff_directories_paginate_and_preserve_workspace_scope(institution):
    app, passwords = institution
    with app.app_context():
        folder = db.session.scalar(select(ClassFolder))
        second = ClassFolder(name="Other class", academic_year_id=folder.academic_year_id,
                             department_id=folder.department_id, year_level_id=folder.year_level_id,
                             section=Section(name="B"))
        group = db.session.scalar(select(MentorGroup))
        db.session.add(second)
        db.session.flush()
        for index in range(36):
            record = StudentAcademicYear(academic_year_id=folder.academic_year_id,
                student=Student(registration_number=f"LAB-{index:02}", name=f"Lab student {index:02}"))
            db.session.add(ClassEnrollment(student_year=record,
                class_folder_id=folder.id if index < 34 else second.id, starts_on=folder.academic_year.starts_on))
            if index in (0, 34):
                db.session.add(MentorAssignment(student_year=record, mentor_group_id=group.id,
                                                 starts_on=folder.academic_year.starts_on))
        db.session.commit()
    for role, code, directory in (
        ("faculty", "STAFF-901", "/workspace/faculty/records"),
        ("hod", "STAFF-902", "/workspace/hod/students"),
    ):
        client = app.test_client()
        unlock(app, code)
        assert sign_in(client, role, code, passwords[code]).status_code == 303
        first = client.get(directory, query_string={"q": "Lab student"})
        assert first.data.count(b"Open semester record") == 30
        assert first.data.count(b"Lab student 00") == 1 and b"Lab student 30" not in first.data
        assert b"page_num=2" in first.data
        second = client.get(directory, query_string={"q": "Lab student", "page_num": 2})
        assert b"Lab student 30" in second.data and b"Lab student 34" in second.data
        assert (b"Lab student 35" in second.data) == (role == "hod")
        assert b"Lab student 00" not in second.data


def test_advisor_workspace_opens_on_the_effective_ist_date(institution, monkeypatch):
    app, passwords = institution
    setup_day = datetime.now(COLLEGE_TIME).date()
    with app.app_context():
        assignment = db.session.scalar(select(ClassAdvisorAssignment))
        assignment.starts_on = setup_day + timedelta(days=1)
        folder_url = f"/workspace/classes/{assignment.class_folder_id}"
        db.session.commit()
    staff = app.test_client()
    unlock(app, "STAFF-901")
    assert sign_in(staff, "faculty", "STAFF-901", passwords["STAFF-901"]).status_code == 303
    assert staff.get(folder_url).status_code == 404

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.combine(setup_day, time(hour=19), tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr("jsrec_form.applications.datetime", FixedClock)
    assert staff.get(folder_url).status_code == 200


def test_production_fines_through_signed_download_and_revocation(institution):
    app, passwords = institution
    student, staff, hod = [app.test_client() for _ in range(3)]
    for browser, role, code in ((student, "student", "REG-999"), (staff, "faculty", "STAFF-901"),
                                (hod, "hod", "STAFF-902")):
        unlock(app, code)
        assert sign_in(browser, role, code, passwords[code]).status_code == 303
    assert upload_signature(staff, color="navy").status_code == 303
    assert upload_signature(hod, color="black").status_code == 303
    day = date.today().isoformat()
    description = "Project workshop — மாணவி <em>text</em>"
    assert post(student, "/workspace/student/applications/od", from_date=day, to_date=day,
                description=description, mentor_informed="yes", advisor_informed="yes").status_code == 303
    with app.app_context():
        application = db.session.scalar(select(Application))
        identifier, sheet_id, folder_id = application.id, application.sheet_id, application.class_folder_id
        term_id = application.sheet.semester_id
        mentor_notice = db.session.scalar(select(Notification.id).where(
            Notification.application_id == identifier, Notification.stage == "mentor",
        ))
    inbox = "/workspace/notifications"
    assert b"ready for your review" in staff.get(inbox + "?status=unread").data
    assert b"ready for your review" not in hod.get(inbox).data
    assert b"ready for your review" not in student.get(inbox).data
    assert post(student, f"{inbox}/{mentor_notice}", action="read").status_code == 404
    assert staff.post(f"{inbox}/{mentor_notice}", data={"action": "read"}).status_code == 400
    assert post(staff, f"{inbox}/{mentor_notice}", action="read").status_code == 303
    assert b"ready for your review" not in staff.get(inbox + "?status=unread").data
    assert post(staff, f"{inbox}/{mentor_notice}", action="unread").status_code == 303
    assert b"ready for your review" in staff.get(inbox + "?status=unread").data
    detail = student.get(f"/workspace/student/applications/{identifier}")
    assert b"&lt;em&gt;text&lt;/em&gt;" in detail.data and b"<em>text</em>" not in detail.data
    assert "script-src 'self'" in detail.headers["Content-Security-Policy"]
    assert detail.headers["Cache-Control"] == "private, no-store"
    assert decide(hod, "hod", identifier).status_code == 409
    assert decide(staff, "advisor", identifier).status_code == 409
    for stage, amount in (("mentor", "75.00"), ("advisor", "100.00")):
        assert assign(staff, identifier, stage, amount=amount).status_code == 303
        fine_id, _ = current_fine(app, stage)
        assert decide(staff, stage, identifier).status_code == 409
        assert declare(student, fine_id).status_code == 303
        _, declaration_id = current_fine(app, stage)
        assert verify(staff, stage, fine_id, declaration_id).status_code == 303
        with app.app_context():
            assert db.session.get(Application, identifier).decision_at(stage) is None
        assert decide(staff, stage, identifier).status_code == 303
        assert upload_signature(staff, color="orange" if stage == "mentor" else "green").status_code == 303
    assert decide(hod, "hod", identifier).status_code == 303
    assert upload_signature(hod, color="purple").status_code == 303

    manage = f"/workspace/classes/{folder_id}/pdf-permissions"
    download = f"/workspace/semester-sheets/{sheet_id}/download"
    assert student.get(download).status_code == 404
    assert post(hod, manage, semester=term_id, scope="class", action="enable", confirm="yes").status_code == 404
    edit = dict(semester=term_id, scope="selected", sheet_id=sheet_id, confirm="yes")
    assert post(staff, manage, action="enable", **edit).status_code == 303
    response = student.get(download)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "private, no-store"
    pdf = PdfReader(BytesIO(response.data))
    assert len(pdf.pages) == 2
    leave, od = (page.extract_text() for page in pdf.pages)
    assert "LEAVE DETAILS" in leave and "ON-DUTY DETAILS" in od
    assert "JAI SHRIRAM ENGINEERING COLLEGE" in od and "REG-999" in od and "Test student" in od
    assert "Project workshop" in od and any("\u0b80" <= letter <= "\u0bff" for letter in od)
    assert "NON-FINAL" not in leave + od
    with app.app_context():
        saved = db.session.get(Application, identifier)
        assert saved.status == "approved" and {fine.status for fine in saved.fines} == {"verified"}
        assert len(saved.fines) == 2
        days = [decision.decided_at.replace(tzinfo=timezone.utc).astimezone(COLLEGE_TIME).strftime("%d/%m/%Y")
                for decision in saved.decisions]
        images = [read_signature(decision.signature_version) for decision in saved.decisions]
        assert len(set(images)) == 3
    assert all(od.count(day) >= days.count(day) for day in days)
    expected_pixels = set()
    for image in images:
        with Image.open(BytesIO(image)) as signature:
            expected_pixels.add(signature.convert("RGBA").tobytes())
    assert {item.image.convert("RGBA").tobytes() for item in pdf.pages[1].images
            if item.image.size == (120, 35)} == expected_pixels
    assert post(staff, manage, action="disable", **edit).status_code == 303
    response = student.get(inbox + "?status=unread")
    assert response.headers["Cache-Control"] == "private, no-store"
    for phrase in (b"fine was assigned", b"payment was verified", b"cleared an approval stage",
                   b"received final approval", b"access was enabled", b"access was revoked"):
        assert phrase in response.data
    assert description.encode() not in response.data
    assert post(student, inbox + "/read-all").status_code == 303
    assert b"no unread notifications" in student.get(inbox + "?status=unread").data
    assert b"ready for your review" in hod.get(inbox + "?status=unread").data
    assert student.get(download).status_code == 404
    with app.app_context():
        assert db.session.scalars(select(SemesterPdfEvent.action).order_by(SemesterPdfEvent.id)).all() == [
            "enable", "download", "disable",
        ]
