from datetime import date

import pytest
from flask_migrate import upgrade
from sqlalchemy import select

from jsrec_form import create_app
from jsrec_form.extensions import db
from jsrec_form.models import (
    AcademicYear, ClassFolder, Department, MentorAssignment, MentorGroup, Section,
    SemesterSheet, Student, YearLevel,
)


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("JSREC_DEMO", "1")
    monkeypatch.setenv("JSREC_ENV", "testing")
    app = create_app()
    seed = app.test_cli_runner().invoke(args=["demo-init"])
    assert seed.exit_code == 0, seed.output
    return app


def post(client, path, **fields):
    with client.session_transaction() as session:
        csrf = session["demo_csrf"]
    return client.post(path, data={"csrf": csrf, **fields}, follow_redirects=True)


def switch(client, identity):
    assert client.get("/workspace/student").status_code in {200, 404}
    return post(client, "/workspace/identity", identity=identity)


def test_role_dashboards_and_scope(app):
    client = app.test_client()
    assert b"Avery Rao" in client.get("/workspace/student").data
    assert b"PDF permission disabled" in client.get("/workspace/student").data
    assert client.get("/workspace/faculty").status_code == 404

    faculty = switch(client, "faculty")
    assert b"Computing" in faculty.data and "Electronics · Section B".encode() not in faculty.data
    assert b"2 students" in faculty.data
    with app.app_context():
        folder = db.session.scalar(select(ClassFolder).where(ClassFolder.name.like("Computing%")))
        other = db.session.scalar(select(ClassFolder).where(ClassFolder.name.like("Electronics%")))
        computing, electronics = folder.id, other.id
        avery, reese = [db.session.scalar(select(Student.id).where(
            Student.registration_number == registration
        )) for registration in ("DEMO-101", "DEMO-103")]
    assert client.get(f"/workspace/classes/{electronics}").status_code == 404
    assert client.get(f"/workspace/classes/{computing}/students/{reese}").status_code == 404
    assert b"Semester 1" in client.get(f"/workspace/classes/{computing}/students/{avery}").data

    hod = switch(client, "hod")
    assert b"Computer Science and Engineering" in hod.data
    assert "Electronics · Section B".encode() not in hod.data
    assert client.get(f"/workspace/classes/{electronics}/students/{reese}").status_code == 404
    assert client.post(f"/workspace/classes/{computing}").status_code == 400
    assert post(client, f"/workspace/classes/{computing}", action="archive").status_code == 404


def test_demo_opt_in_and_identity_validation(app, monkeypatch):
    client = app.test_client()
    assert client.get("/workspace/student?student_id=3").status_code == 200
    assert b"Avery Rao" in client.get("/workspace/student?student_id=3").data
    assert client.post("/workspace/identity", data={"identity": "hod"}).status_code == 400
    assert post(client, "/workspace/identity", identity="arbitrary-role").status_code == 400
    app.config["ENVIRONMENT"] = "production"
    assert client.get("/workspace/student").status_code == 404
    monkeypatch.delenv("JSREC_DEMO")
    assert create_app().test_client().get("/workspace/").status_code == 404


def test_advisor_creates_enrolls_renames_and_archives(app):
    client = app.test_client()
    switch(client, "faculty")
    with app.app_context():
        year = db.session.scalar(select(AcademicYear.id))
        dept = db.session.scalar(select(Department.id).where(Department.code == "CSE"))
        level = db.session.scalar(select(YearLevel.id))
        section = db.session.scalar(select(Section.id).where(Section.name == "Section B"))
        db.session.add(Student(name="Casey Demo", registration_number="DEMO-998"))
        db.session.commit()
    values = dict(name="New computing cohort", academic_year_id=year, department_id=dept,
                  year_level_id=level, section_id=section)
    page = post(client, "/workspace/classes", **values)
    assert page.status_code == 200 and b"New computing cohort" in page.data
    path = page.request.path
    assert b"already exists" in post(client, "/workspace/classes", **values).data
    assert b"Casey Demo" in post(client, path, action="enroll", registration_number="DEMO-998").data
    assert b"Demo Student" in post(client, path, action="create_student",
                                   student_name="Demo Student", registration_number="DEMO-999").data
    assert b"already has enrollment" in post(client, path, action="enroll",
                                             registration_number="DEMO-998").data
    assert b"2 students" in client.get("/workspace/faculty?q=New+computing&view=list").data
    assert b"Casey Demo" not in client.get(path + "?q=999").data
    assert b"Renamed computing" in post(client, path, action="rename", name="Renamed computing").data
    assert b"Archived" in post(client, path, action="archive").data
    assert b"Renamed computing" not in client.get("/workspace/faculty").data
    assert b"Renamed computing" in client.get("/workspace/faculty?archive=1").data
    switch(client, "hod")
    assert client.get(path).status_code == 404


def test_mentor_selection_cross_department_and_history(app):
    client = app.test_client()
    switch(client, "faculty")
    with app.app_context():
        year = db.session.scalar(select(AcademicYear.id))
        ece = db.session.scalar(select(Department.id).where(Department.code == "ECE"))
        student = db.session.scalar(select(Student.id).where(Student.registration_number == "DEMO-104"))
        sheet = db.session.scalar(select(SemesterSheet.id).where(SemesterSheet.student_id == student))
    response = post(client, "/workspace/groups", academic_year_id=year, name="New mentor group")
    assert b"New mentor group" in response.data
    path = response.request.path
    assert b"Taylor Das" in client.get(f"{path}?pick=1&department_id={ece}&q=104").data
    assert b"Morgan Shah" not in client.get(f"{path}?pick=1&department_id={ece}").data
    assert b"Taylor Das" in post(client, path, action="add", students=[student]).data
    assert b"already assigned" in post(client, path, action="add", students=[student]).data
    assert b"Semester 1" in client.get(f"{path}/students/{student}").data
    assert b"Taylor Das" not in post(client, path, action="remove", student_id=student).data
    assert b"Taylor Das" in post(client, path, action="add", students=[student]).data
    with app.app_context():
        group = db.session.scalar(select(MentorGroup).where(MentorGroup.name == "New mentor group"))
        history = db.session.scalars(select(MentorAssignment).where(
            MentorAssignment.mentor_group_id == group.id
        ).order_by(MentorAssignment.id)).all()
        assert [record.ends_on for record in history] == [date.today(), None]
        assert db.session.scalar(select(SemesterSheet.id).where(SemesterSheet.student_id == student)) == sheet
    switch(client, "mentor")
    assert client.get(path).status_code == 404


def test_cp002_mentor_data_survives_migration(monkeypatch):
    monkeypatch.setenv("JSREC_DEMO", "1")
    monkeypatch.setenv("JSREC_ENV", "testing")
    monkeypatch.setattr("jsrec_form.demo.upgrade", lambda: upgrade(revision="0001"))
    app = create_app()
    seed = app.test_cli_runner().invoke(args=["demo-init"])
    assert seed.exit_code == 0, seed.output
    with app.app_context():
        previous = db.session.scalars(select(MentorAssignment.id).order_by(MentorAssignment.id)).all()
        db.session.remove()
        upgrade()
        preserved = db.session.scalars(select(MentorAssignment).order_by(MentorAssignment.id)).all()
        assert len(previous) == 2
        assert [assignment.id for assignment in preserved] == previous
        assert all(assignment.active_slot == 1 for assignment in preserved)
