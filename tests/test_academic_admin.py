from datetime import date
from io import BytesIO
import re
from secrets import token_urlsafe

from sqlalchemy import select

from jsrec_form.academic_changes import today
from jsrec_form.extensions import db
from jsrec_form.models import (
    AcademicYear, AdministrativeEvent, Application, ClassEnrollment, ClassFolder, DepartmentArchive,
    RosterImportDraft, Section, Semester, Student,
)
from test_admin import confirm_operator, operator, provision_admin  # noqa: F401
from test_approvals import post
from test_institutional_auth import institution, sign_in, unlock  # noqa: F401


def confirmed(operator):
    app, client, password = operator
    assert confirm_operator(client, password).status_code == 303
    return app, client


def test_semester_creation_uses_selected_year_and_exclusive_boundaries(operator):
    app, client = confirmed(operator)
    with app.app_context():
        year = db.session.scalar(select(AcademicYear))
        year.starts_on, year.ends_on = date(2026, 6, 1), date(2027, 6, 1)
        odd = db.session.scalar(select(Semester))
        odd.starts_on, odd.ends_on = year.starts_on, date(2026, 12, 30)
        department_id = db.session.scalar(select(ClassFolder.department_id))
        next_year = AcademicYear(name="2027–2028", starts_on=year.ends_on, ends_on=date(2028, 6, 1))
        db.session.add(next_year)
        db.session.flush()
        year_id, next_id = year.id, next_year.id
        db.session.commit()

    path = f"/admin/academic/add/semester?browse={department_id}/{year_id}"
    allowed = b"01 Jun 2026 to 01 Jun 2027 (exclusive end)"
    page = client.get(f"{path}&academic_year_id={next_id}")
    assert page.status_code == 200 and allowed in page.data
    assert f'<option value="{year_id}" selected'.encode() in page.data
    assert b"01 Jun 2028" not in page.data
    values = dict(academic_year_id=year_id, name="Even Semester", starts_on="2026-12-30", ends_on="2027-04-30")
    wrong_year = post(client, path, **dict(values, academic_year_id=next_id))
    assert wrong_year.status_code == 422
    assert b'id="edit-academic_year_id-error">Select the academic year for this folder.' in wrong_year.data
    for key, value, message in [
        ("starts_on", "2026-05-31", b"Start date 31 May 2026 is outside"),
        ("starts_on", "2027-06-01", b"Start date 01 Jun 2027 is outside"),
        ("ends_on", "2027-06-02", b"Exclusive end date 02 Jun 2027 is outside"),
    ]:
        invalid = post(client, path, **dict(values, **{key: value}))
        assert invalid.status_code == 422 and allowed in invalid.data
        assert f'id="edit-{key}-error">'.encode() + message in invalid.data
    assert post(client, path, **values).status_code == 303
    assert post(client, path, **dict(values, name="Final term", starts_on="2027-04-30",
                                     ends_on="2027-06-01")).status_code == 303
    with app.app_context():
        semester = db.session.scalar(select(Semester).where(Semester.name == "Even Semester"))
        assert (semester.academic_year_id, semester.starts_on, semester.ends_on) == (
            year_id, date(2026, 12, 30), date(2027, 4, 30),
        )


def test_academic_management_and_roster_preview(operator):
    app, client = confirmed(operator)
    assert post(client, "/admin/academic/add/department", code="BIO", name="Biotechnology").status_code == 303
    with app.app_context():
        folder = db.session.scalar(select(ClassFolder))
        folder_id = folder.id
        bio_id = db.session.scalar(select(DepartmentArchive.department_id))
        assert bio_id is None
    assert client.get("/admin/academic/roster/template.csv").data.startswith(b"registration_number,name")
    rows = "registration_number,name,college_email,class_id,starts_on\n"
    row = f"REG-300,Synthetic roster,roster@college.example,{folder_id},{today()}\n"
    invalid = post(client, "/admin/academic/roster",
                   roster=(BytesIO((rows + row + row).encode()), "test.csv"))
    assert invalid.status_code == 422 and b"Duplicate" in invalid.data
    preview = post(client, "/admin/academic/roster", roster=(BytesIO((rows + row).encode()), "test.csv"))
    assert preview.status_code == 200 and b"Confirm import" in preview.data
    with app.app_context():
        draft_id = db.session.scalar(select(RosterImportDraft.id))
        assert db.session.scalar(select(Student).where(Student.registration_number == "REG-300")) is None
    other = app.test_client()
    password = provision_admin(app, code="ADMIN-102")
    assert sign_in(other, "admin", "ADMIN-102", password).status_code == 303
    assert confirm_operator(other, password).status_code == 303
    assert post(other, f"/admin/academic/roster/{draft_id}", action="import").status_code == 404
    assert post(client, f"/admin/academic/roster/{draft_id}", action="import").status_code == 303
    with app.app_context():
        student = db.session.scalar(select(Student).where(Student.registration_number == "REG-300"))
        assert len(student.academic_year_records[0].semester_sheets) == 1
        assert db.session.get(RosterImportDraft, draft_id) is None
        assert db.session.scalar(select(AdministrativeEvent).where(AdministrativeEvent.action == "roster_imported"))
        student_id = student.id
    assert b"Synthetic roster" in client.get("/admin/students?q=REG-300&account_status=unregistered").data
    assert b"Semester record history" in client.get(f"/admin/academic/students/{student_id}").data


def test_transfer_preview_preserves_request_and_assignment_history(operator, institution):
    app, admin = confirmed(operator)
    _, passwords = institution
    unlock(app, "REG-999")
    student = app.test_client()
    assert sign_in(student, "student", "REG-999", passwords["REG-999"]).status_code == 303
    day = today().isoformat()
    assert post(student, "/workspace/student/applications/leave", from_date=day, to_date=day,
                description="Synthetic concurrent enrollment", mentor_informed="yes",
                advisor_informed="yes").status_code == 303
    with app.app_context():
        original = db.session.scalar(select(ClassFolder))
        db.session.add(Section(name="B"))
        db.session.commit()
        section = db.session.scalar(select(Section).where(Section.name == "B"))
        values = dict(academic_year_id=original.academic_year_id, department_id=original.department_id,
                      year_level_id=original.year_level_id, section_id=section.id, name="New synthetic section")
    assert post(admin, "/admin/academic/add/class", **values).status_code == 303
    with app.app_context():
        application = db.session.scalar(select(Application))
        student_id = application.sheet.student_id
        original_id, mentor_id, advisor_id = application.class_folder_id, application.mentor_id, application.advisor_id
        new_id = db.session.scalar(select(ClassFolder.id).where(ClassFolder.name == "New synthetic section"))
    path = "/admin/academic/change/placement"
    review = post(admin, path, phase="preview", student=student_id, destination=new_id, group="")
    assert review.status_code == 200, review.data[:300]
    assert b"1 pending applications affected" in review.data
    token, = re.findall(rb'name="stamp" value="([^"]+)"', review.data)
    assert post(admin, path, stamp=token.decode()).status_code == 303
    with app.app_context():
        records = db.session.scalars(select(ClassEnrollment).where(
            ClassEnrollment.student_id == student_id).order_by(ClassEnrollment.id)).all()
        assert [(x.class_folder_id, x.ends_on) for x in records] == [(original_id, today()), (new_id, None)]
        application = db.session.scalar(select(Application))
        assert (application.class_folder_id, application.mentor_id, application.advisor_id) == (original_id, mentor_id, advisor_id)
    assert b"New synthetic section" in admin.get(f"/admin/academic/students/{student_id}").data


def test_admin_provisions_staff_account(operator):
    app, client = confirmed(operator)
    assert post(client, "/admin/academic/add/staff", staff_code="STAFF-310", name="Synthetic staff").status_code == 303
    password = token_urlsafe(24)
    assert post(client, "/admin/accounts/provision", role="faculty", identifier="STAFF-310",
                password=password, confirmation=password, department="", mentor="on").status_code == 303
    member = app.test_client()
    assert sign_in(member, "faculty", "STAFF-310", password).status_code == 401
    unlock(app, "STAFF-310")
    assert sign_in(member, "faculty", "STAFF-310", password).status_code == 303
    assert member.get("/admin/").status_code == 404


def test_promotion_preserves_previous_year_and_creates_new_sheet(operator):
    from datetime import timedelta
    from jsrec_form.models import AcademicYear, Semester, SemesterSheet

    app, client = confirmed(operator)
    with app.app_context():
        old = db.session.scalar(select(ClassFolder))
        student = db.session.scalar(select(Student))
        student_id = student.id
        start = old.academic_year.ends_on
        year = AcademicYear(name="Synthetic next year", starts_on=start, ends_on=start + timedelta(days=90))
        folder = ClassFolder(name="Synthetic next cohort", academic_year=year, department=old.department,
                             year_level=old.year_level, section=old.section)
        semester = Semester(name="Next semester", academic_year=year, starts_on=start, ends_on=year.ends_on)
        db.session.add_all([folder, semester])
        db.session.commit()
        next_folder, semester_id = folder.id, semester.id
    path = "/admin/academic/change/placement"
    review = post(client, path, phase="preview", student=student_id, destination=next_folder, group="")
    stamp, = re.findall(rb'name="stamp" value="([^"]+)"', review.data)
    assert post(client, path, stamp=stamp.decode()).status_code == 303
    with app.app_context():
        student = db.session.get(Student, student_id)
        assert len(student.academic_year_records) == 2
        assert db.session.scalar(select(SemesterSheet.id).where(
            SemesterSheet.student_id == student_id, SemesterSheet.semester_id == semester_id,
        ))
