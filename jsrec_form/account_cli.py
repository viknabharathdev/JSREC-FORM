"""Account provisioning for authorized database operators."""

import click
from flask.cli import AppGroup, with_appcontext
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from .auth import audit, enabled, invalidate_recovery, normalize_identifier, revoke_sessions, validate_password
from .extensions import begin_write, db
from .institutional import record_event
from .models import Account, Department, DepartmentHod, Faculty, Student


@click.group(cls=AppGroup)
@with_appcontext
def accounts():
    """Provision and manage institutional accounts."""
    if not enabled():
        raise click.ClickException("Configure institutional authentication before managing accounts.")


def identifier_or_error(value):
    code = normalize_identifier(value)
    if not code:
        raise click.ClickException("Enter an institutional register number or staff code.")
    return code


def prompted_hash():
    password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    try:
        validate_password(password)
    except ValueError as error:
        raise click.ClickException(str(error)) from None
    return generate_password_hash(password)


@accounts.command("create")
@click.argument("role", type=click.Choice(["student", "faculty", "hod"]))
@click.argument("identifier")
@click.option("--department", help="HOD assignment or faculty permission to create folders in this department.")
@click.option("--mentor", is_flag=True, help="Permit a faculty member to create mentor groups.")
def create_account(role, identifier, department, mentor):
    """Link an inactive account to an existing student or staff record."""
    code = identifier_or_error(identifier)
    password_hash = prompted_hash()
    begin_write()
    try:
        account = stage_institutional_account(role, code, password_hash, department, mentor)
        db.session.flush()
        audit("provisioned", role, account.id)
        db.session.commit()
    except ValueError as error:
        db.session.rollback()
        raise click.ClickException(str(error)) from None
    except IntegrityError:
        db.session.rollback()
        raise click.ClickException("An account already exists for that identifier or profile.") from None
    click.echo("Account created. Activate it after verifying its assignment.")


def stage_institutional_account(role, code, password_hash, department, mentor):
    if role not in {"student", "faculty", "hod"}:
        raise ValueError("Select a student, faculty or HOD account.")
    if (role == "student" and department) or (mentor and role != "faculty") or (role == "hod" and not department):
        raise ValueError("Supply staff permissions appropriate for the account role.")
    scope = None
    if department:
        scope = db.session.scalar(select(Department).where(func.upper(Department.code) == department.upper()))
        if scope is None:
            raise ValueError("Department was not found.")
    student = faculty = None
    if role == "student":
        student = db.session.scalar(select(Student).where(func.upper(Student.registration_number) == code))
        if student is None:
            raise ValueError("Create or import the authorized student profile first.")
    else:
        faculty = db.session.scalar(select(Faculty).where(func.upper(Faculty.staff_code) == code))
        if faculty is None:
            raise ValueError("Create or import the authorized staff profile first.")
        if role == "hod":
            assignment = db.session.get(DepartmentHod, scope.id)
            if assignment is None or assignment.faculty_id != faculty.id:
                raise ValueError("The staff member is not configured as HOD of that department.")
    account = Account(
        identifier=code, role=role, password_hash=password_hash,
        student_id=student.id if student else None, faculty_id=faculty.id if faculty else None,
        department_id=scope.id if scope else None, mentor_enabled=mentor,
    )
    db.session.add(account)
    return account


def locked_account(code):
    account = db.session.scalar(select(Account).where(Account.identifier == code).with_for_update())
    if account is None:
        raise click.ClickException("Account was not found.")
    return account


@accounts.command("set-active")
@click.argument("identifier")
@click.argument("state", type=click.Choice(["active", "inactive"]))
def set_active(identifier, state):
    """Activate an account or deactivate it and revoke its sessions."""
    code = identifier_or_error(identifier)
    begin_write()
    account = locked_account(code)
    active = state == "active"
    if account.active != active:
        account.active = active
        revoke_sessions(account.id)
        invalidate_recovery(account.id)
        audit("activated" if active else "deactivated", account.role, account.id)
        record_event("account_activated" if active else "account_deactivated", f"account:{account.id}")
    db.session.commit()
    click.echo(f"Account is {state}.")


@accounts.command("reset-password")
@click.argument("identifier")
def reset_password(identifier):
    """Set a replacement password and invalidate all existing sessions."""
    code = identifier_or_error(identifier)
    password_hash = prompted_hash()
    begin_write()
    account = locked_account(code)
    account.password_hash = password_hash
    revoke_sessions(account.id)
    invalidate_recovery(account.id)
    record_event("password_reset", f"account:{account.id}")
    audit("password_reset", account.role, account.id)
    db.session.commit()
    click.echo("Password reset. Existing sessions were revoked.")


@accounts.command("invite-student")
@click.argument("identifier")
def invite_student(identifier):
    """Issue a single-use code for delivery to the verified college email."""
    from .registration import issue_invitation

    token = issue_invitation(identifier_or_error(identifier))
    click.echo("Deliver privately to the verified roster contact. Expires in 24 hours.")
    click.echo(token)


@accounts.command("create-admin")
@click.argument("identifier")
@click.argument("name")
@click.option("--scope", type=click.Choice(["academic", "accounts", "invitations", "settings", "audit"]), multiple=True)
def create_admin(identifier, name, scope):
    """Provision an inactive administrator from the operator console."""
    from .institutional import SCOPES
    from .models import Administrator

    code = identifier_or_error(identifier)
    name = " ".join(name.split())
    if not name or len(name) > 160 or not name.isprintable():
        raise click.ClickException("Enter a printable administrator name of up to 160 characters.")
    password_hash = prompted_hash()
    begin_write()
    account = Account(identifier=code, role="admin", password_hash=password_hash, active=False)
    db.session.add(account)
    try:
        db.session.flush()
        db.session.add(Administrator(account_id=account.id, name=name, scopes=",".join(sorted(set(scope or SCOPES)))))
        audit("provisioned", "admin", account.id)
        record_event("admin_provisioned", f"account:{account.id}")
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise click.ClickException("An account already exists for that identifier.") from None
    click.echo("Administrator created. Activate it after verifying the operator's authorization.")



@accounts.command("issue-recovery")
@click.argument("identifier")
def issue_recovery(identifier):
    """Print one expiring recovery code after operator identity verification."""
    from .recovery import stage_recovery

    code = identifier_or_error(identifier)
    begin_write()
    account = locked_account(code)
    try:
        token = stage_recovery(account)
    except ValueError as error:
        raise click.ClickException(str(error)) from None
    db.session.commit()
    click.echo("Deliver privately after verifying the account owner. Expires in 30 minutes.")
    click.echo(token)
