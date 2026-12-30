from sqlalchemy import func, select

from jsrec_form.applications import college_today
from jsrec_form.extensions import db
from jsrec_form.models import (
    Account, AdministrativeEvent, ClassEnrollment, ClassFolder,
    Department, DepartmentArchive, MentorAssignment, MentorGroup, Section, Semester, StaffDepartmentSetup,
    Student, StudentAcademicYear,
)
from test_admin import confirm_operator, operator  # noqa: F401
from test_approvals import post
from test_institutional_auth import institution, sign_in, unlock  # noqa: F401


def test_department_initialization_and_safe_code_reconciliation(operator):
    app, client, secret = operator
    with app.app_context():
        original = db.session.scalar(select(Department).where(Department.code == "CSE"))
        original_id, original_name = original.id, original.name
        alias = Department(code="FASH", name="Institutional Fashion")
        db.session.add(alias)
        db.session.commit()
        alias_id = alias.id
    assert post(client, "/admin/explorer/initialize").status_code == 403
    assert confirm_operator(client, secret).status_code == 303
    for _ in range(2):
        assert post(client, "/admin/explorer/initialize?browse=").status_code == 303
    with app.app_context():
        departments = dict(db.session.execute(select(Department.code, Department.name)).all())
        assert set(departments) == {"CSE", "AIDS", "IT", "ECE", "EEE", "FT", "CIVIL", "MECH", "FASH"}
        assert departments["CSE"] == original_name
        placeholder_id = db.session.scalar(select(Department.id).where(Department.code == "FT"))
    assert post(client, f"/admin/explorer/reconcile/{alias_id}", code="CSE", confirm="on").status_code == 409
    assert post(client, f"/admin/explorer/reconcile/{alias_id}", code="FT", confirm="on").status_code == 303
    with app.app_context():
        assert db.session.get(Department, original_id).name == original_name
        assert db.session.get(Department, alias_id).code == "FT"
        assert db.session.get(DepartmentArchive, placeholder_id)
        assert db.session.scalar(select(func.count(AdministrativeEvent.id)).where(
            AdministrativeEvent.action == "departments_initialized"
        )) == 1


def test_explorer_hierarchy_class_creation_and_roster_activation(operator):
    app, client, secret = operator
    with app.app_context():
        actual = db.session.scalar(select(ClassFolder))
        other = Department(code="ECE", name="Electronics")
        section = Section(name="B")
        db.session.add_all([other, section])
        db.session.flush()
        semester = db.session.scalar(select(Semester))
        ids = [actual.department_id, actual.academic_year_id, semester.id, actual.year_level_id, actual.id]
        other_id, new_section = other.id, section.id
        db.session.commit()
    anchor = "/admin/explorer"
    for level in range(6):
        trail = "/".join(str(value) for value in ids[:level])
        page = client.get(f"{anchor}/{trail}" if trail else anchor)
        assert page.status_code == 200 and b"Institution" in page.data
    assert client.get(f"{anchor}/{other_id}/" + "/".join(map(str, ids[1:]))).status_code == 404
    assert b"explorer-list" in client.get(f"{anchor}?view=list").data
    assert b"Odd Semester" in client.get(f"{anchor}/{ids[0]}/{ids[1]}").data
    assert confirm_operator(client, secret).status_code == 303
    parent = "/".join(map(str, ids[:4]))
    made = post(client, f"/admin/academic/add/class?browse={parent}", academic_year_id=ids[1],
                department_id=ids[0], year_level_id=ids[3], section_id=new_section, name="Test section B")
    assert made.status_code == 303 and made.location == f"{anchor}/{parent}?view=grid"
    with app.app_context():
        folder = db.session.scalar(select(ClassFolder).where(ClassFolder.name == "Test section B"))
        folder_id = folder.id
    base = f"{anchor}/{parent}/{folder_id}"
    added = post(client, f"{anchor}/students/{folder_id}/add?browse={parent}/{folder_id}", identifier="REG-642",
                 name="Test roster student", email="test642@college.example", starts_on=college_today().isoformat())
    assert added.status_code == 303
    roster = client.get(base + "?q=REG-642")
    assert b"REG-642" in roster.data and b"Awaiting activation" in roster.data
    guest = app.test_client()
    guest.get("/student/signup")
    for code in ("REG-642", "UNKNOWN-001"):
        assert post(guest, "/student/signup", identifier=code, email="test642@college.example",
                    password="long synthetic passphrase", confirmation="long synthetic passphrase").status_code == 422
    with app.app_context():
        assert db.session.scalar(select(Account).where(Account.identifier == "REG-642")) is None


def test_staff_department_binding_and_remembered_user_id(institution):
    app, passwords = institution
    unlock(app, "STAFF-901")
    with app.app_context():
        code = db.session.scalar(select(Department.id).where(Department.code == "CSE"))
        other = Department(code="ECE", name="Electronics")
        db.session.add(other)
        db.session.flush()
        foreign = other.id
        db.session.commit()
    client = app.test_client()
    client.get("/faculty/login")
    response = post(client, "/faculty/login", identifier="STAFF-901", password=passwords["STAFF-901"], remember="yes")
    assert response.location == "/staff/department"
    assert client.get("/workspace/faculty").location == "/staff/department"
    assert post(client, "/staff/department", department_id=foreign, confirm="yes").status_code == 403
    assert post(client, "/staff/department", department_id=code, confirm="yes").location == "/workspace/faculty"
    assert post(client, "/staff/department", department_id=foreign, confirm="yes").status_code == 409
    assert client.get("/workspace/faculty").status_code == 200
    assert post(client, "/workspace/logout").status_code == 303
    assert client.get("/workspace/faculty").status_code == 302
    login = client.get("/faculty/login")
    assert b"Remembered User ID" in login.data and b"STAFF-901" in login.data
    assert passwords["STAFF-901"].encode() not in login.data
    assert client.get_cookie("jsrec_user_faculty").http_only
    assert post(client, "/faculty/login", action="forget").status_code == 303
    assert client.get_cookie("jsrec_user_faculty") is None


def test_staff_request_needs_admin_assignment(operator, institution):
    app, admin, secret = operator
    _, passwords = institution
    unlock(app, "STAFF-901")
    with app.app_context():
        staff = db.session.scalar(select(Account).where(Account.identifier == "STAFF-901"))
        account_id, department_id = staff.id, staff.department_id
        staff.department_id = None
        db.session.commit()
    client = app.test_client()
    assert sign_in(client, "faculty", "STAFF-901", passwords["STAFF-901"], confirm_department=False).status_code == 303
    assert post(client, "/staff/department", department_id=department_id, confirm="yes").location == "/staff/department"
    with app.app_context():
        assert db.session.get(Account, account_id).department_id is None
        assert db.session.get(StaffDepartmentSetup, account_id).confirmed_at is None
    assert client.get("/workspace/faculty").location == "/staff/department"
    assert confirm_operator(admin, secret).status_code == 303
    assert post(admin, f"/admin/accounts/{account_id}/permissions", department=department_id, mentor="on").status_code == 303
    assert client.get("/workspace/faculty").location == "/"
    assert sign_in(client, "faculty", "STAFF-901", passwords["STAFF-901"]).status_code == 303
    assert client.get("/workspace/faculty").status_code == 200


def test_mentor_register_number_lookup_and_department_isolation(institution):
    app, passwords = institution
    with app.app_context():
        source = db.session.scalar(select(ClassFolder))
        group_id = db.session.scalar(select(MentorGroup.id))
        branch = Department(code="ECE", name="Electronics")
        foreign = ClassFolder(name="Other department", department=branch, academic_year=source.academic_year,
                             year_level=source.year_level, section=source.section)
        db.session.add(foreign)
        db.session.flush()
        other = Student(name="Cross-department student", registration_number="REG-710")
        entry = StudentAcademicYear(student=other, academic_year=source.academic_year)
        db.session.add(ClassEnrollment(student_year=entry, class_folder_id=foreign.id, starts_on=college_today()))
        db.session.commit()
        foreign_id, student_id = foreign.id, other.id
    mentor, hod = app.test_client(), app.test_client()
    for client, role, code in ((mentor, "faculty", "STAFF-901"), (hod, "hod", "STAFF-902")):
        unlock(app, code)
        sign_in(client, role, code, passwords[code])
        assert client.get(f"/workspace/classes/{foreign_id}").status_code == 404
    url = f"/workspace/groups/{group_id}"
    assert mentor.get(f"{url}/students/{student_id}").status_code == 404
    assert b"Cross-department student" not in mentor.get(f"{url}?pick=1&q=REG").data
    assert b"Cross-department student" in mentor.get(f"{url}?pick=1&q=REG-710").data
    assert hod.get(f"{url}?pick=1&q=REG-710").status_code == 404
    for _ in range(2):
        assert post(mentor, url, action="add", register_number="REG-710").status_code == 303
    assert mentor.get(f"{url}/students/{student_id}").status_code == 200
    with app.app_context():
        assert db.session.scalar(select(func.count(MentorAssignment.id)).where(
            MentorAssignment.student_id == student_id
        )) == 1
