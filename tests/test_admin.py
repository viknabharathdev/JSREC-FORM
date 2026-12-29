from secrets import token_urlsafe

import pytest
from flask_migrate import downgrade, upgrade
from sqlalchemy import select, text

from jsrec_form.extensions import db
from jsrec_form.models import Account, AdministrativeEvent, InstitutionalSetting
from test_approvals import post
from test_institutional_auth import institution, sign_in, unlock  # noqa: F401


def provision_admin(app, scopes=(), code="ADMIN-101"):
    password = token_urlsafe(24)
    args = ["accounts", "create-admin", code, "Synthetic operator"]
    for scope in scopes:
        args.extend(["--scope", scope])
    result = app.test_cli_runner().invoke(args=args, input=f"{password}\n{password}\n")
    assert result.exit_code == 0, result.output
    assert password not in result.output
    unlock(app, code)
    return password


@pytest.fixture
def operator(institution):
    app, _ = institution
    password = provision_admin(app)
    client = app.test_client()
    assert sign_in(client, "admin", "ADMIN-101", password).status_code == 303
    return app, client, password


def confirm_operator(client, password):
    return post(client, "/admin/confirm", password=password)


def test_admin_authentication_and_workspace_separation(institution, operator):
    app, client, password = operator
    _, passwords = institution
    assert b"Institutional overview" in client.get("/admin/").data
    assert client.get("/workspace/student").status_code == 404
    assert client.get("/workspace/signature-settings").status_code == 404
    assert client.get("/workspace/semester-sheets/1/preview.pdf").status_code == 404
    assert post(client, "/workspace/reviews/mentor/1", decision="approve").status_code == 404
    assert client.get("/admin/profile").status_code == 200
    assert sign_in(app.test_client(), "faculty", "ADMIN-101", password).status_code == 401
    for role, code in (("student", "REG-999"), ("faculty", "STAFF-901"), ("hod", "STAFF-902")):
        member = app.test_client()
        unlock(app, code)
        assert sign_in(member, role, code, passwords[code]).status_code == 303
        assert member.get("/admin/").status_code == 404
        assert post(member, "/admin/settings", key="POLL_SECONDS", value="0").status_code == 404


def test_admin_confirmation_lifecycle_and_audit(institution, operator):
    app, admin, password = operator
    _, passwords = institution
    unlock(app, "REG-999")
    member = app.test_client()
    assert sign_in(member, "student", "REG-999", passwords["REG-999"]).status_code == 303
    with app.app_context():
        account = db.session.scalar(select(Account).where(Account.identifier == "REG-999"))
        account_url = f"/admin/accounts/{account.id}"
    assert post(admin, account_url, state="inactive").status_code == 403
    assert confirm_operator(admin, "invalid").status_code == 401
    assert confirm_operator(admin, password).status_code == 303
    assert admin.post(account_url, data={"state": "inactive"}).status_code == 400
    assert post(admin, account_url, state="inactive").status_code == 303
    assert member.get("/workspace/student").status_code == 302
    assert post(admin, "/admin/settings", key="POLL_SECONDS", value="0").status_code == 303
    with app.app_context():
        assert db.session.get(InstitutionalSetting, "POLL_SECONDS").value == "0"
        events = db.session.scalars(select(AdministrativeEvent.action)).all()
        assert {"account_deactivated", "setting_updated"} <= set(events)
    assert post(admin, "/workspace/logout").status_code == 303
    assert admin.get("/admin/").status_code == 302


def test_scoped_admin_and_migration_with_existing_accounts(institution):
    app, _ = institution
    # The 0013 rebuild must preserve pre-existing child authentication events.
    with app.app_context():
        downgrade(revision="0012")
        before = db.session.execute(text("SELECT id, account_id FROM auth_event ORDER BY id")).all()
        db.session.remove()
        upgrade()
        assert db.session.execute(text("SELECT id, account_id FROM auth_event ORDER BY id")).all() == before
    password = provision_admin(app, ("audit",))
    client = app.test_client()
    assert sign_in(client, "admin", "ADMIN-101", password).status_code == 303
    assert client.get("/admin/audit").status_code == 200
    assert client.get("/admin/students").status_code == 403
    assert confirm_operator(client, password).status_code == 303
    assert post(client, "/admin/settings", key="POLL_SECONDS", value="0").status_code == 403
