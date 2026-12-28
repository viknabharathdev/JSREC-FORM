from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import re
from datetime import datetime, timedelta, timezone
from threading import Barrier

from PIL import Image, ImageDraw
import pytest
from flask_migrate import downgrade, upgrade
from sqlalchemy import Date, DateTime, URL, bindparam, delete, func, select, text, update
from sqlalchemy.exc import DBAPIError

import jsrec_form
from demo_clients import initialize_demo, login, restore_demo_accounts

from jsrec_form.applications import COLLEGE_TIME, display_ist
from jsrec_form.config import load_config
from jsrec_form.demo import seed_hods
from jsrec_form.extensions import db
from jsrec_form.models import (
    Application, ApprovalDecision, ClassAdvisorAssignment, DepartmentHod, Faculty,
    HodAssignmentResolution, MentorAssignment, MentorGroup, SemesterSheet, Student,
)


@pytest.fixture
def build_app(monkeypatch, tmp_path):
    def build(legacy=False):
        monkeypatch.setenv("JSREC_DEMO", "1")
        monkeypatch.setenv("JSREC_ENV", "testing")
        monkeypatch.setenv("JSREC_SEMESTER_ALLOWANCE", "6")
        # Separate connections against one file are required for the race test.
        url = URL.create("sqlite", database=str(tmp_path / "approvals.sqlite"))
        monkeypatch.setattr(jsrec_form, "load_config", lambda: {**load_config(), "SQLALCHEMY_DATABASE_URI": url})
        if legacy:
            monkeypatch.setattr("jsrec_form.demo.upgrade", lambda: upgrade(revision="0003"))
        app = jsrec_form.create_app()
        app.config["SIGNATURE_DIRECTORY"] = tmp_path / "signatures"
        initialize_demo(app)
        return app
    return build


@pytest.fixture
def unsigned_seeded(build_app):
    app = build_app()
    client = app.test_client()
    assert login(client).status_code == 303
    day = datetime.now(COLLEGE_TIME).date().isoformat()
    response = post(client, "/workspace/student/applications/leave", from_date=day, to_date=day,
                    description="Synthetic approval request", mentor_informed="no", advisor_informed="yes")
    assert response.status_code == 303
    with app.app_context():
        record = db.session.scalar(select(Application))
        return app, client, record.id, record.class_folder_id



def synthetic_signature(color="navy", format="PNG"):
    image = Image.new("RGB", (120, 35), "white")
    ImageDraw.Draw(image).line([(5, 25), (30, 8), (54, 24), (90, 12), (115, 18)], fill=color, width=3)
    data = BytesIO()
    image.save(data, format)
    return BytesIO(data.getvalue())


def upload_signature(client, color="navy", filename="synthetic.png", format="PNG"):
    return post(client, "/workspace/signature-settings",
                signature=(synthetic_signature(color, format), filename))


def enroll_test_signatures(client):
    assert login(client).status_code == 303
    for index, role in enumerate(("faculty", "mentor", "hod", "hod-ece")):
        switch(client, role)
        assert upload_signature(client, ["navy", "green", "black", "purple"][index]).status_code == 303
    switch(client, "student")


@pytest.fixture
def seeded(unsigned_seeded):
    _, client, _, _ = unsigned_seeded
    enroll_test_signatures(client)
    return unsigned_seeded


def post(client, path, **fields):
    if fields.get("decision") == "approve" and "signature_version_id" not in fields:
        match = re.search(rb'name="signature_version_id" value="([0-9]+)"', client.get(path).data)
        if match:
            fields["signature_version_id"] = match.group(1).decode()
    with client.session_transaction() as session:
        token = session["demo_csrf"]
    return client.post(path, data={"csrf": token, **fields})


def switch(client, identity):
    assert login(client, identity).status_code == 303


def review_url(stage, identifier):
    return f"/workspace/reviews/{stage}/{identifier}"


def decide(client, stage, identifier, decision="approve", remarks=""):
    return post(client, review_url(stage, identifier), decision=decision, remarks=remarks)


def snapshot(app, identifier):
    with app.app_context():
        application = db.session.get(Application, identifier)
        return application.status, [(d.stage, d.decision) for d in application.decisions]


def test_sequence_inboxes_and_student_timeline(seeded):
    app, client, identifier, folder_id = seeded
    with app.app_context():
        original_sheet = db.session.get(Application, identifier).sheet_id
        sheet_count = db.session.scalar(select(func.count(SemesterSheet.id)))
    initial = client.get(f"/workspace/student/applications/{identifier}").data
    assert b"Application submitted" in initial and b"Pending" in initial
    assert initial.count(b"Not yet reached") == 2

    switch(client, "faculty")
    assert f"Leave #{identifier}".encode() in client.get("/workspace/reviews/mentor").data
    assert b"0 pending" in client.get("/workspace/reviews/advisor").data
    assert b"Informed mentor</dt><dd>No" in client.get(review_url("mentor", identifier)).data
    assert decide(client, "advisor", identifier).status_code == 409
    before = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    assert decide(client, "mentor", identifier, remarks="Mentor checked the request.").status_code == 303
    assert snapshot(app, identifier) == ("pending_advisor", [("mentor", "approve")])
    assert b"0 pending" in client.get("/workspace/reviews/mentor").data
    assert b"1 pending" in client.get("/workspace/faculty").data
    class_page = client.get(f"/workspace/classes/{folder_id}").data
    assert b"Pending class advisor approvals (1)" in class_page
    assert f"Leave #{identifier}".encode() in class_page
    advisor = client.get(review_url("advisor", identifier)).data
    assert b"Mentor checked the request." in advisor
    assert b"Confirm approval" in advisor

    switch(client, "hod")
    assert decide(client, "hod", identifier).status_code == 409
    assert b"0 pending" in client.get("/workspace/reviews/hod").data
    switch(client, "faculty")
    assert decide(client, "mentor", identifier).status_code == 409
    assert decide(client, "advisor", identifier, remarks="Advisor checked the request.").status_code == 303
    assert b"Pending class advisor approvals (0)" in client.get(f"/workspace/classes/{folder_id}").data
    assert snapshot(app, identifier)[0] == "pending_hod"

    switch(client, "hod")
    assert b"1 pending" in client.get("/workspace/reviews/hod").data
    page = client.get(review_url("hod", identifier)).data
    assert b"Mentor checked the request." in page and b"Advisor checked the request." in page
    assert decide(client, "hod", identifier).status_code == 303
    assert decide(client, "hod", identifier, "reject", "Too late").status_code == 409
    assert b"0 pending" in client.get("/workspace/reviews/hod").data

    switch(client, "student")
    timeline = client.get(f"/workspace/student/applications/{identifier}").data
    assert timeline.count(b'class="badge-status positive">Approved') == 3
    assert b"Not yet reached" not in timeline
    assert b"<dt>Approved</dt><dd>1</dd>" in client.get("/workspace/student").data
    assert b"<dt>Pending</dt><dd>0</dd>" in client.get("/workspace/student").data
    with app.app_context():
        application = db.session.get(Application, identifier)
        mentor, advisor, hod = application.decisions
        assert application.sheet_id == original_sheet
        assert db.session.scalar(select(func.count(SemesterSheet.id))) == sheet_count
        assert len(application.sheet.applications) == 1
        assert mentor.reviewer_id == advisor.reviewer_id != hod.reviewer_id
        assert all(before <= review.decided_at <= datetime.now(timezone.utc).replace(tzinfo=None)
                   for review in application.decisions)
        assert mentor.decided_at <= advisor.decided_at <= hod.decided_at
        assert display_ist(hod.decided_at, seconds=True).encode() in timeline
        assert [(r.previous_status, r.resulting_status) for r in application.decisions] == [
            ("pending_mentor", "pending_advisor"), ("pending_advisor", "pending_hod"),
            ("pending_hod", "approved"),
        ]


@pytest.mark.parametrize("stage", ("mentor", "advisor", "hod"))
def test_rejection_is_terminal_and_reason_is_required(seeded, stage):
    app, client, identifier, _ = seeded
    switch(client, "faculty")
    if stage != "mentor":
        assert decide(client, "mentor", identifier).status_code == 303
    if stage == "hod":
        assert decide(client, "advisor", identifier).status_code == 303
        switch(client, "hod")

    invalid = decide(client, stage, identifier, "reject", " \t ")
    assert invalid.status_code == 422 and b"A rejection reason is required." in invalid.data
    assert decide(client, stage, identifier, "approve", "a" * 1001).status_code == 422
    assert snapshot(app, identifier)[0] == f"pending_{stage}"
    assert decide(client, stage, identifier, "reject", "Synthetic rejection reason").status_code == 303
    assert snapshot(app, identifier)[0] == "rejected"
    assert snapshot(app, identifier)[1][-1] == (stage, "reject")
    assert decide(client, stage, identifier).status_code == 409
    assert b"0 pending" in client.get(f"/workspace/reviews/{stage}").data

    switch(client, "student")
    page = client.get(f"/workspace/student/applications/{identifier}").data
    assert b"Synthetic rejection reason" in page
    assert page.count(b"Not reached") == {"mentor": 2, "advisor": 1, "hod": 0}[stage]
    assert b"<dt>Rejected</dt><dd>1</dd>" in client.get("/workspace/student").data


def test_reviewer_and_department_scope_csrf_and_tampered_input(seeded):
    app, client, identifier, folder_id = seeded
    assert decide(client, "mentor", identifier).status_code == 404
    switch(client, "mentor")
    assert client.get(review_url("mentor", identifier)).status_code == 404
    assert b"0 pending" in client.get("/workspace/reviews/mentor").data
    assert decide(client, "mentor", identifier).status_code == 404
    switch(client, "faculty")
    assert client.post(review_url("mentor", identifier), data={"decision": "approve"}).status_code == 400
    assert post(client, review_url("mentor", identifier), decision="approve",
                reviewer_id=999, status="approved", stage="hod").status_code == 303
    assert snapshot(app, identifier)[0] == "pending_advisor"
    assert decide(client, "advisor", identifier).status_code == 303
    switch(client, "hod-ece")
    assert decide(client, "hod", identifier).status_code == 404
    assert client.get(review_url("hod", identifier)).status_code == 404
    assert client.get(f"/workspace/classes/{folder_id}").status_code == 404
    assert b"0 pending" in client.get("/workspace/reviews/hod").data

    # Matching the stored reviewer alone must never grant cross-department access.
    with app.app_context():
        application = db.session.get(Application, identifier)
        application.hod_id = db.session.scalar(select(Faculty.id).where(Faculty.staff_code == "DEMO-H2"))
        db.session.commit()
    assert decide(client, "hod", identifier).status_code == 404
    assert b"0 pending" in client.get("/workspace/reviews/hod").data
    assert snapshot(app, identifier)[0] == "pending_hod"


def test_reassignment_does_not_replace_saved_reviewers(seeded):
    app, client, identifier, _ = seeded
    with app.app_context():
        application = db.session.get(Application, identifier)
        replacement = db.session.scalar(select(Faculty).where(Faculty.staff_code == "DEMO-F2"))
        mentor = db.session.scalar(select(MentorAssignment).where(
            MentorAssignment.student_id == application.sheet.student_id
        ))
        advisor = db.session.scalar(select(ClassAdvisorAssignment).where(
            ClassAdvisorAssignment.class_folder_id == application.class_folder_id
        ))
        today = datetime.now(COLLEGE_TIME).date()
        advisor.starts_on = min(advisor.starts_on, today - timedelta(days=1))
        mentor.ends_on = advisor.ends_on = today
        department = db.session.get(DepartmentHod, application.class_folder.department_id)
        department.faculty_id = replacement.id
        group = MentorGroup(mentor=replacement, academic_year_id=mentor.academic_year_id, name="New mentors")
        db.session.add(group)
        db.session.flush()
        db.session.add_all([
            MentorAssignment(student_year=mentor.student_year, mentor_group_id=group.id, starts_on=today),
            ClassAdvisorAssignment(class_folder_id=advisor.class_folder_id, advisor=replacement, starts_on=today),
        ])
        db.session.commit()

    switch(client, "mentor")
    assert decide(client, "mentor", identifier).status_code == 404
    assert decide(client, "advisor", identifier).status_code == 404
    switch(client, "faculty")
    assert decide(client, "mentor", identifier).status_code == 303
    assert decide(client, "advisor", identifier).status_code == 303
    switch(client, "hod")
    assert decide(client, "hod", identifier).status_code == 303
    with app.app_context():
        reviewers = [row.reviewer.staff_code for row in db.session.get(Application, identifier).decisions]
        assert reviewers == ["DEMO-F1", "DEMO-F1", "DEMO-H1"]


def test_missing_hod_keeps_application_pending(seeded):
    app, client, identifier, _ = seeded
    with app.app_context():
        application = db.session.get(Application, identifier)
        db.session.delete(db.session.get(DepartmentHod, application.class_folder.department_id))
        application.hod_id = None
        db.session.commit()
    switch(client, "faculty")
    assert decide(client, "mentor", identifier).status_code == 303
    assert decide(client, "advisor", identifier).status_code == 303
    assert snapshot(app, identifier) == ("pending_hod", [("mentor", "approve"), ("advisor", "approve")])
    switch(client, "hod")
    assert decide(client, "hod", identifier).status_code == 404
    switch(client, "student")
    assert b"HOD assignment unavailable" in client.get(f"/workspace/student/applications/{identifier}").data
    resolution = f"/workspace/hod/unassigned/{identifier}"
    switch(client, "hod")
    assert post(client, resolution, reason="No department assignment yet", confirm="yes").status_code == 404
    with app.app_context():
        seed_hods()
    switch(client, "hod-ece")
    assert post(client, resolution, reason="Other department", confirm="yes").status_code == 404
    switch(client, "hod")
    assert f"Application #{identifier}".encode() in client.get("/workspace/hod/unassigned").data
    assert post(client, resolution, reason="Missing confirmation").status_code == 303
    assert decide(client, "hod", identifier).status_code == 404
    assert post(client, resolution, reason="Assigned by the department HOD", confirm="yes").status_code == 303
    assert post(client, resolution, reason="Already has an owner", confirm="yes").status_code == 404
    assert snapshot(app, identifier)[0] == "pending_hod"
    with app.app_context():
        audit = db.session.get(HodAssignmentResolution, identifier)
        assert audit.reviewer.staff_code == "DEMO-H1"
        assert audit.application.hod_id == audit.reviewer_id
        for statement in (update(HodAssignmentResolution).values(reason="Edited"), delete(HodAssignmentResolution)):
            with pytest.raises(DBAPIError, match="HOD resolution history is append-only"):
                db.session.execute(statement)
            db.session.rollback()
    assert b"Assigned by the department HOD" in client.get(review_url("hod", identifier)).data
    assert decide(client, "hod", identifier).status_code == 303
    blocked = app.test_cli_runner().invoke(args=["db", "downgrade", "0008"])
    assert blocked.exit_code != 0
    with app.app_context():
        assert db.session.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0009"
        assert db.session.get(HodAssignmentResolution, identifier) is not None


def test_hod_directory_and_history_are_department_scoped(seeded):
    _, client, identifier, folder_id = seeded
    switch(client, "hod-ece")
    assert client.get(f"/workspace/classes/{folder_id}").status_code == 404
    assert b"DEMO-101" not in client.get("/workspace/hod/students").data
    ece_faculty = client.get("/workspace/hod/faculty").data
    assert b"1 department student" in ece_faculty and b"Computing" not in ece_faculty
    assert client.get("/workspace/faculty").status_code == 404
    switch(client, "faculty")
    assert decide(client, "mentor", identifier).status_code == 303
    assert decide(client, "advisor", identifier).status_code == 303
    switch(client, "hod")
    assert b"DEMO-101" in client.get("/workspace/hod/students?q=DEMO-101").data
    assert b"Sam Rivera" in client.get("/workspace/hod/faculty").data
    assert decide(client, "hod", identifier).status_code == 303
    assert f"Leave #{identifier}".encode() in client.get("/workspace/reviews/hod?status=approved").data
    switch(client, "hod-ece")
    assert b"DEMO-101" not in client.get("/workspace/reviews/hod?status=approved").data
    assert client.get(review_url("hod", identifier)).status_code == 404


def test_concurrent_approval_and_rejection_record_one_decision(seeded):
    app, _, identifier, _ = seeded
    barrier = Barrier(2)

    def compete(choice):
        client = app.test_client()
        assert login(client).status_code == 303
        switch(client, "faculty")
        barrier.wait(timeout=10)
        return decide(client, "mentor", identifier, choice, "Synthetic decision").status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(compete, ("approve", "reject"))) == [303, 409]
    assert snapshot(app, identifier) in [
        ("pending_advisor", [("mentor", "approve")]), ("rejected", [("mentor", "reject")]),
    ]


def test_database_history_is_immutable_and_blocks_unsafe_downgrade(seeded):
    app, client, identifier, _ = seeded
    switch(client, "faculty")
    assert decide(client, "mentor", identifier).status_code == 303
    with app.app_context():
        for statement in (update(ApprovalDecision).values(remarks="Edited"), delete(ApprovalDecision)):
            with pytest.raises(DBAPIError, match="Approval history is append-only"):
                db.session.execute(statement)
            db.session.rollback()
    blocked = app.test_cli_runner().invoke(args=["db", "downgrade", "0003"])
    assert blocked.exit_code == 1
    with app.app_context():
        assert db.session.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0006"
    assert snapshot(app, identifier) == ("pending_advisor", [("mentor", "approve")])


def test_legacy_application_migration_and_safe_downgrade(build_app):
    app = build_app(legacy=True)
    with app.app_context():
        student_id = db.session.scalar(select(Student.id).where(Student.registration_number == "DEMO-101"))
        sheet_id = db.session.scalar(select(SemesterSheet.id).where(SemesterSheet.student_id == student_id))
        reviewer_id = db.session.scalar(select(Faculty.id).where(Faculty.staff_code == "DEMO-F1"))
        day = datetime.now(COLLEGE_TIME).date()
        db.session.execute(text("""
            INSERT INTO application
              (sheet_id, kind, from_date, to_date, description, mentor_informed, advisor_informed,
               submitted_at, mentor_id, advisor_id, request_digest)
            VALUES (:sheet, 'leave', :day, :day, 'CP-004 row', 0, 1, :now, :reviewer, :reviewer, 'legacy-test')
        """).bindparams(bindparam("day", type_=Date), bindparam("now", type_=DateTime)),
            dict(sheet=sheet_id, day=day, now=datetime.now(timezone.utc).replace(tzinfo=None), reviewer=reviewer_id))
        db.session.commit()
        upgrade()
        legacy = db.session.scalar(select(Application))
        assert legacy.hod_id is None and legacy.class_folder.department.code == "CSE"
        assert legacy.mentor_id == legacy.advisor_id == reviewer_id
        identifier = legacy.id
        db.session.remove()
        downgrade(revision="0003")
        assert db.session.execute(text("SELECT description FROM application")).scalar_one() == "CP-004 row"
        db.session.remove()
        upgrade()
        seed_hods()
    restore_demo_accounts(app)
    client = app.test_client()
    enroll_test_signatures(client)
    switch(client, "faculty")
    assert decide(client, "mentor", identifier).status_code == 303
    assert decide(client, "advisor", identifier).status_code == 303
    switch(client, "hod")
    assert decide(client, "hod", identifier).status_code == 404
    assert post(client, f"/workspace/hod/unassigned/{identifier}", reason="Resolve legacy HOD routing",
                confirm="yes").status_code == 303
    assert decide(client, "hod", identifier).status_code == 303
