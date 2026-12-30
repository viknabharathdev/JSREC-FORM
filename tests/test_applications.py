from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from demo_clients import initialize_demo, login

from jsrec_form import create_app
from jsrec_form.extensions import db
from jsrec_form.models import (
    Application, ClassEnrollment, Faculty, MentorAssignment,
    MentorGroup, Semester, SemesterSheet, Student,
)


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("JSREC_DEMO", "1")
    monkeypatch.setenv("JSREC_ENV", "testing")
    monkeypatch.setenv("JSREC_SEMESTER_ALLOWANCE", "6")
    app = create_app()
    initialize_demo(app)
    return app


@pytest.fixture
def client(app):
    client = app.test_client()
    assert login(client).status_code == 303
    return client


def csrf(client):
    with client.session_transaction() as session:
        return session["csrf"]


def send(client, kind="leave", **overrides):
    fields = dict(
        csrf=csrf(client), from_date=f"{date.today().year}-02-01",
        to_date=f"{date.today().year}-02-02", description="Synthetic application",
        mentor_informed="no", advisor_informed="yes",
    )
    fields.update(overrides)
    return client.post(f"/workspace/student/applications/{kind}", data=fields)


def switch(client, role):
    return login(client, role)


def stored_apps():
    return db.session.scalars(select(Application).order_by(Application.id)).all()


def test_leave_and_od_share_sheet_and_dashboard_statistics(app, client):
    with app.app_context():
        sheet_count = db.session.scalar(select(func.count(SemesterSheet.id)))

    before = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    first = send(client, sheet_id="999999", student_id="999999")
    assert first.status_code == 303 and first.location == "/workspace/student"
    assert b"Application submitted." in client.get(first.location).data
    assert send(client, "od", description="Synthetic robotics event").status_code == 303

    with app.app_context():
        leave, od = stored_apps()
        assert leave.kind == "leave" and od.kind == "od"
        assert leave.mentor_informed is False and leave.advisor_informed is True
        assert leave.sheet_id == od.sheet_id
        assert leave.sheet.student_year.student.registration_number == "DEMO-101"
        assert db.session.scalar(select(func.count(SemesterSheet.id))) == sheet_count
        assert {leave.status, od.status} == {"pending_mentor"}
        assert before <= leave.submitted_at <= datetime.now(timezone.utc).replace(tzinfo=None)
        application_id = leave.id

    page = client.get("/workspace/student").data
    assert b"2 of 6 entries used" in page
    assert b"<dt>Total submitted</dt><dd>2</dd>" in page
    assert b"<dt>Leave</dt><dd>1</dd>" in page and b"<dt>OD</dt><dd>1</dd>" in page
    assert b"<dt>Pending</dt><dd>2</dd>" in page
    assert b"<dt>Approved</dt><dd>0</dd>" in page and b"<dt>Rejected</dt><dd>0</dd>" in page
    semester = client.get("/workspace/student/semester").data
    assert semester.count(b'<td class="signature-cell"></td>') == 6
    assert b"Synthetic robotics event" in semester
    detail = client.get(f"/workspace/student/applications/{application_id}").data
    assert b"Pending Mentor Approval" in detail and b"IST" in detail
    assert b"Informed mentor</dt><dd>No</dd>" in detail


@pytest.mark.parametrize(("overrides", "message"), [
    ({"from_date": ""}, b"valid from and to dates"),
    ({"description": " "}, b"Enter a reason or description"),
    ({"mentor_informed": ""}, b"Select Yes or No"),
    ({"advisor_informed": "invalid"}, b"Select Yes or No"),
    ({"to_date": "2000-01-01"}, b"To date must be on or after"),
    ({"from_date": "2000-01-01"}, b"within the current semester"),
])
def test_invalid_applications_are_not_saved(app, client, overrides, message):
    response = send(client, **overrides)
    assert response.status_code == 422 and message in response.data
    assert b"data-reopen" in response.data
    field = next(iter(overrides))
    if field in ("from_date", "to_date", "description"):
        assert f'aria-describedby="leave-{field}-error"'.encode() in response.data
    with app.app_context():
        assert stored_apps() == []


def test_requires_active_semester_and_reviewers(app, client):
    with app.app_context():
        mentor = db.session.scalar(select(MentorAssignment).join(Student, Student.id == MentorAssignment.student_id)
                                   .where(Student.registration_number == "DEMO-101"))
        mentor.ends_on = date.today()
        db.session.commit()
    assert b"mentor and class advisor must be assigned" in send(client).data
    with app.app_context():
        semester = db.session.scalar(select(Semester))
        semester.starts_on = date.today() - timedelta(days=2)
        semester.ends_on = date.today() - timedelta(days=1)
        db.session.commit()
    assert b"active semester sheet and class enrollment" in send(client).data


def test_duplicate_and_combined_allowance(app, client):
    app.config["SEMESTER_ALLOWANCE"] = 1
    assert send(client).status_code == 303
    duplicate = send(client, description="  synthetic   application ", advisor_informed="no")
    assert duplicate.status_code == 422 and b"already been submitted" in duplicate.data
    od = send(client, "od")
    assert od.status_code == 422 and b"allowance has been used" in od.data
    assert b"0</strong> remaining" in client.get("/workspace/student").data
    with app.app_context():
        assert len(stored_apps()) == 1


def test_reviewers_are_snapshotted_on_submission(app, client):
    with app.app_context():
        replacement = db.session.scalar(select(Faculty).where(Faculty.staff_code == "DEMO-F2"))
        mentor = db.session.scalar(select(MentorAssignment).join(Student, Student.id == MentorAssignment.student_id)
                                   .where(Student.registration_number == "DEMO-101"))
        new_group = MentorGroup(
            name="New reviewers", academic_year_id=mentor.academic_year_id, mentor=replacement
        )
        db.session.add(new_group)
        db.session.commit()
    assert send(client).status_code == 303
    with app.app_context():
        original = stored_apps()[0]
        group = db.session.scalar(select(MentorGroup).where(MentorGroup.name == "New reviewers"))
        old_mentor = db.session.scalar(select(MentorAssignment).where(
            MentorAssignment.student_id == original.sheet.student_id
        ))
        old_mentor.ends_on = date.today()
        db.session.flush()
        db.session.add(MentorAssignment(
            student_year=original.sheet.student_year, mentor_group_id=group.id, starts_on=date.today()
        ))
        db.session.commit()
    assert send(client, "od").status_code == 303
    with app.app_context():
        first, second = stored_apps()
        assert first.mentor.staff_code == "DEMO-F1" and second.mentor.staff_code == "DEMO-F2"
        assert first.advisor.staff_code == second.advisor.staff_code == "DEMO-F1"


def test_application_ownership_and_scoped_previews(app, client):
    assert send(client, description="Avery-only application").status_code == 303
    with app.app_context():
        original = stored_apps()[0]
        other_sheet = db.session.scalar(select(SemesterSheet).join(Student, Student.id == SemesterSheet.student_id)
                                       .where(Student.registration_number == "DEMO-103"))
        foreign = Application(
            sheet=other_sheet, kind="od", from_date=original.from_date, to_date=original.to_date,
            description="Other department application", mentor_informed=False, advisor_informed=False,
            submitted_at=original.submitted_at, mentor_id=original.mentor_id,
            advisor_id=original.advisor_id, request_digest="synthetic-test",
        )
        db.session.add(foreign)
        db.session.commit()
        avery_id, other_id = original.sheet.student_id, other_sheet.student_id
        foreign_id, original_id = foreign.id, original.id
        folder = db.session.scalar(select(ClassEnrollment.class_folder_id).where(ClassEnrollment.student_id == avery_id))
        other_folder = db.session.scalar(select(ClassEnrollment.class_folder_id).where(ClassEnrollment.student_id == other_id))
        group = db.session.scalar(select(MentorAssignment.mentor_group_id).where(MentorAssignment.student_id == avery_id))

    assert client.get(f"/workspace/student/applications/{foreign_id}").status_code == 404
    assert client.post("/workspace/student/applications/leave", data={}).status_code == 400
    assert switch(client, "faculty").status_code == 303
    assert send(client).status_code == 404
    assert client.get(f"/workspace/student/applications/{original_id}").status_code == 404
    assert b"Avery-only application" in client.get(f"/workspace/classes/{folder}/students/{avery_id}").data
    assert b"Other department application" in client.get(f"/workspace/groups/{group}/students/{other_id}").data
    assert client.get(f"/workspace/classes/{other_folder}/students/{other_id}").status_code == 404
    assert switch(client, "mentor").status_code == 303
    assert client.get(f"/workspace/groups/{group}/students/{avery_id}").status_code == 404
    assert switch(client, "hod").status_code == 303
    assert b"Avery-only application" in client.get(f"/workspace/classes/{folder}/students/{avery_id}").data
    assert client.get(f"/workspace/classes/{other_folder}/students/{other_id}").status_code == 404
