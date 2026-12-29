import re
from secrets import token_urlsafe

from sqlalchemy import select

from jsrec_form.extensions import db
from jsrec_form.models import Account, AccountContact, AccountRecovery, ClassFolder, StudentRegistration
from test_admin import confirm_operator, operator  # noqa: F401
from test_approvals import post
from test_institutional_auth import institution, sign_in, unlock  # noqa: F401
from test_registration import import_roster, roster, signup_fields


def displayed_codes(page):
    return [value.decode() for value in re.findall(rb"<code(?: [^>]+)?>([A-Za-z0-9_-]{43})</code>", page.data)]


def test_invitation_management_and_verified_signup(operator, tmp_path):
    app, admin, password = operator
    assert import_roster(app, roster(app, tmp_path / "roster.csv", ("REG-212", "REG-213")), apply=True).exit_code == 0
    with app.app_context():
        contacts = db.session.scalars(select(StudentRegistration).order_by(StudentRegistration.student_id)).all()
        first, second = [contact.student_id for contact in contacts]
        folder = db.session.scalar(select(ClassFolder.id))
    assert post(admin, "/admin/invitations/issue", mode="selected", selected=[first, second]).status_code == 403
    assert confirm_operator(admin, password).status_code == 303
    delivery = post(admin, "/admin/invitations/issue", mode="selected", selected=[first, second])
    assert delivery.status_code == 200 and "no-store" in delivery.headers["Cache-Control"]
    one, two = displayed_codes(delivery)
    assert one != two
    assert post(admin, f"/admin/invitations/{first}/revoke").status_code == 303
    listing = admin.get("/admin/invitations")
    assert b"Revoked" in listing.data and one.encode() not in listing.data and two.encode() not in listing.data
    again = post(admin, "/admin/invitations/issue", mode="class", folder_id=folder)
    replacement, = displayed_codes(again)
    assert replacement not in (one, two)
    student = app.test_client()
    assert b"REG-212" not in student.get("/student/signup").data
    assert post(student, "/student/signup", phase="verify", email="reg-212@college.example", invitation=one).status_code == 422
    assert post(student, "/student/signup", phase="verify", email="reg-213@college.example", invitation=replacement).status_code == 422
    assert post(student, "/student/signup", phase="verify", email="reg-212@college.example", invitation=replacement).status_code == 303
    result = student.get("/student/signup")
    assert b"Verified student details" in result.data and b"REG-212" in result.data
    fields = signup_fields(app)
    assert post(student, "/student/signup", phase="register", password=fields["password"],
                confirmation=fields["password"], role="admin", identifier="REG-213").status_code == 303
    assert sign_in(student, "student", "REG-212", fields["password"]).status_code == 303
    assert b"Redeemed" in admin.get("/admin/invitations").data
    assert post(student, "/student/signup", phase="verify", email="reg-212@college.example",
                invitation=replacement).status_code == 422


def test_operator_recovery_revokes_existing_sessions_and_cannot_be_replayed(operator, institution):
    app, admin, password = operator
    _, credentials = institution
    unlock(app, "STAFF-901")
    member = app.test_client()
    assert sign_in(member, "faculty", "STAFF-901", credentials["STAFF-901"]).status_code == 303
    with app.app_context():
        identifier = db.session.scalar(select(Account.id).where(Account.identifier == "STAFF-901"))
    assert confirm_operator(admin, password).status_code == 303
    issue = post(admin, f"/admin/accounts/{identifier}/recovery")
    code, = displayed_codes(issue)
    with app.app_context():
        assert db.session.get(AccountRecovery, identifier).digest != code
    recovered = app.test_client()
    assert recovered.get("/account/recover").status_code == 200
    new = token_urlsafe(24)
    values = dict(identifier="STAFF-901", code=code, password=new, confirmation=new)
    assert post(recovered, "/account/recover", **{**values, "identifier": "STAFF-902"}).status_code == 422
    assert post(recovered, "/account/recover", **values).status_code == 303
    assert member.get("/workspace/faculty").status_code == 302
    assert sign_in(recovered, "faculty", "STAFF-901", new).status_code == 303
    assert post(recovered, "/account/recover", **values).status_code == 422
    assert post(recovered, "/workspace/account/contact", phone="+91 00000 00123", account_id=999).status_code == 303
    with app.app_context():
        assert db.session.get(AccountContact, identifier).phone == "+91 00000 00123"
