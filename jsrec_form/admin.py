"""Institutional administration, isolated from academic reviewer actions."""

from datetime import datetime, timezone
from functools import wraps

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy import func, or_, select
from sqlalchemy.orm import joinedload
from werkzeug.security import check_password_hash

from . import auth, notifications
from .applications import COLLEGE_TIME, display_ist
from .extensions import begin_write, db
from .institutional import SETTINGS, parse_setting, policy, record_event
from .models import (
    AcademicYear, Account, AccountSession, AdministrativeEvent, Administrator, Application, AuthEvent,
    ClassAdvisorAssignment, ClassEnrollment, ClassFolder, Department, DepartmentArchive, DepartmentHod, Faculty,
    Fine, InstitutionalSetting, MentorGroup, Section, Semester, StaffDepartmentSetup, Student, StudentAcademicYear, StudentRegistration, YearLevel,
)


admin = Blueprint("admin", __name__, url_prefix="/admin")
SECTIONS = {
    "departments": ("Departments", "academic"),
    "years": ("Academic Years", "academic"),
    "semesters": ("Semesters", "academic"),
    "classes": ("Classes", "academic"),
    "students": ("Students", "academic"),
    "faculty": ("Faculty", "academic"),
    "hods": ("HOD Management", "academic"),
    "assignments": ("Assignments", "academic"),
    "invitations": ("Registration Invitations", "invitations"),
    "accounts": ("Account Management", "accounts"),
    "settings": ("System Settings", "settings"),
    "audit": ("Audit Logs", "audit"),
}


@admin.before_request
def require_admin():
    if not auth.enabled():
        abort(404)
    identity = auth.authenticated_identity()
    if identity is None:
        session.clear()
        if request.method in {"GET", "HEAD"}:
            return redirect(url_for("pages.login", role="admin"))
        abort(401)
    if identity.workspace != "admin":
        abort(404)
    g.identity = identity
    if request.method == "POST":
        auth.check_csrf()


@admin.context_processor
def admin_context():
    return {"csrf": auth.csrf_token() if g.get("identity") else None, "display_ist": display_ist}


def fresh_confirmation():
    timestamp = session.get("admin_confirmation", 0)
    return 0 <= datetime.now(timezone.utc).timestamp() - timestamp < 300


def require_scope(scope, fresh=False):
    if scope not in g.admin_scopes:
        abort(403)
    if fresh and not fresh_confirmation():
        abort(403, "Confirm your password before making sensitive changes.")


def protected(scope, fresh=False):
    def decorate(handler):
        @wraps(handler)
        def checked(*args, **kwargs):
            require_scope(scope, fresh)
            return handler(*args, **kwargs)
        return checked
    return decorate


def lock_actor(scope=None):
    """Recheck the account, privilege, and session before a privileged write."""
    account = db.session.execute(
        select(Account, Administrator).join(Administrator, Account.id == Administrator.account_id)
        .join(AccountSession, Account.id == AccountSession.account_id).where(
            Account.id == g.auth_account_id, Account.active.is_(True), Account.role == "admin",
            AccountSession.token_digest == auth.token_digest(), AccountSession.revoked_at.is_(None),
            AccountSession.expires_at > auth.utc_now(),
        ).with_for_update()
    ).first()
    if account is None or (scope and scope not in account.Administrator.scopes.split(",")):
        abort(403)
    return account.Account


def dashboard_count(model, *conditions):
    return db.session.scalar(select(func.count()).select_from(model).where(*conditions))


@admin.get("/")
def dashboard():
    today = datetime.now(COLLEGE_TIME).date()
    year = db.session.scalars(select(AcademicYear).where(
        AcademicYear.starts_on <= today, AcademicYear.ends_on > today, AcademicYear.id != (policy("PAUSED_YEAR") or 0)
    ).order_by(AcademicYear.starts_on.desc(), AcademicYear.id)).first()
    semesters = db.session.scalars(select(Semester).where(
        Semester.academic_year_id == year.id, Semester.starts_on <= today, Semester.ends_on > today,
        Semester.id != (policy("PAUSED_SEMESTER") or 0)
    ).order_by(Semester.name)).all() if year else []
    pending = dict(db.session.execute(select(Application.kind, func.count()).where(
        Application.status.in_(("pending_mentor", "pending_advisor", "pending_hod"))
    ).group_by(Application.kind)).all())
    stats = [
        ("Students", dashboard_count(Student)),
        ("Active student accounts", dashboard_count(Account, Account.role == "student", Account.active.is_(True))),
        ("Faculty profiles", dashboard_count(Faculty)),
        ("HODs", db.session.scalar(select(func.count(func.distinct(DepartmentHod.faculty_id))))),
        ("Available departments", dashboard_count(Department, ~Department.id.in_(select(DepartmentArchive.department_id)))),
        ("Active classes", dashboard_count(ClassFolder, ClassFolder.archived_at.is_(None))),
        ("Pending registrations", dashboard_count(StudentRegistration,
            StudentRegistration.invitation_digest.is_not(None), StudentRegistration.consumed_at.is_(None),
            StudentRegistration.revoked_at.is_(None), StudentRegistration.expires_at > auth.utc_now())),
        ("Pending Leave", pending.get("leave", 0)),
        ("Pending OD", pending.get("od", 0)),
        ("Outstanding fines", dashboard_count(Fine, Fine.status.in_(("outstanding", "pending_verification")))),
        ("Completed approvals", dashboard_count(Application, Application.status == "approved")),
    ]
    return render_template("admin/dashboard.html", sections=SECTIONS, stats=stats, year=year, semesters=semesters)


@admin.route("/confirm", methods=["GET", "POST"])
def confirm():
    error = None
    if request.method == "POST":
        retry = auth.rate_limited("admin_confirmation", g.identity.code, "admin")
        if retry:
            return render_template("admin/profile.html", confirm=True,
                                   error="Try again later."), 429, {"Retry-After": str(retry)}
        begin_write()
        actor = lock_actor()
        password = request.form.get("password", "")
        if len(password) <= 256 and check_password_hash(actor.password_hash, password):
            auth.clear_failed_attempts("admin_confirmation", g.identity.code)
            auth.audit("confirmed", "admin", actor.id, auth.network_key())
            db.session.commit()
            session["admin_confirmation"] = datetime.now(timezone.utc).timestamp()
            flash("Identity confirmed for five minutes.", "success")
            from .admin_academics import explorer_return

            return redirect(explorer_return() or url_for("admin.dashboard"), code=303)
        session.pop("admin_confirmation", None)
        auth.audit("confirmation_failed", "admin", actor.id, auth.network_key())
        db.session.commit()
        error = "The password was incorrect."
    return render_template("admin/profile.html", confirm=True, error=error), 401 if error else 200


@admin.get("/profile")
def profile():
    return render_template("admin/profile.html", confirm=False)


@admin.post("/accounts/<int:account_id>")
@protected("accounts", fresh=True)
def set_account_status(account_id):
    state = request.form.get("state")
    if state not in {"active", "inactive"}:
        abort(400)
    begin_write()
    actor = lock_actor("accounts")
    account = db.first_or_404(select(Account).where(
        Account.id == account_id, Account.role.in_(("student", "faculty", "hod"))
    ).with_for_update())
    active = state == "active"
    if account.active != active:
        account.active = active
        auth.revoke_sessions(account.id)
        auth.invalidate_recovery(account.id)
        action = "activated" if active else "deactivated"
        record_event("account_" + action, f"account:{account.id}", actor.id)
        auth.audit(action, account.role, account.id)
        notifications.for_account(account.id, "account_" + action)
    db.session.commit()
    flash(f"Account is {state}.", "success")
    return redirect(url_for("admin.section", section="accounts"), code=303)


@admin.post("/settings")
@protected("settings", fresh=True)
def save_setting():
    key = request.form.get("key")
    if key not in SETTINGS:
        abort(400)
    raw = request.form.get("value", "").strip()
    try:
        value = parse_setting(key, raw) if raw else None
    except ValueError as error:
        flash(str(error), "danger")
        return redirect(url_for("admin.section", section="settings"), code=303)
    begin_write()
    actor = lock_actor("settings")
    saved = db.session.get(InstitutionalSetting, key, with_for_update=True)
    if value is None:
        if saved:
            db.session.delete(saved)
    elif saved is None:
        db.session.add(InstitutionalSetting(key=key, value=str(value)))
    else:
        saved.value = str(value)
    record_event("setting_updated", key, actor.id)
    db.session.commit()
    flash("System setting saved.", "success")
    return redirect(url_for("admin.section", section="settings"), code=303)


CATALOG = {
    "departments": (Department, ("code", "name"), ("Code", "Department")),
    "years": (AcademicYear, ("name", "starts_on", "ends_on"), ("Academic year", "Starts", "Ends")),
    "semesters": (Semester, ("name", "starts_on", "ends_on"), ("Semester", "Starts", "Ends")),
    "classes": (ClassFolder, ("name", "archived_at"), ("Class", "Archived")),
    "students": (Student, ("registration_number", "name"), ("Register number", "Student")),
    "faculty": (Faculty, ("staff_code", "name"), ("Staff code", "Faculty")),
    "hods": (DepartmentHod, ("department_id", "faculty_id"), ("Department ID", "Faculty ID")),
    "assignments": (ClassAdvisorAssignment, ("class_folder_id", "advisor_id", "starts_on", "ends_on"),
                    ("Class ID", "Advisor ID", "Starts", "Ends")),
    "invitations": (StudentRegistration, ("student_id", "expires_at", "consumed_at"),
                    ("Student ID", "Expires (UTC)", "Redeemed (UTC)")),
}


@admin.get("/<section>")
def section(section):
    item = SECTIONS.get(section)
    if not item:
        abort(404)
    title, scope = item
    require_scope(scope)
    from .admin_academics import CREATE, TITLES

    context = dict(section=section, title=title, fresh=fresh_confirmation(),
                   create=CREATE.get(section, ()), titles=TITLES, today=datetime.now(COLLEGE_TIME).date())

    if section == "invitations":
        from .admin_academics import options
        from .registration import invitation_state

        term = request.args.get("q", "").strip()[:100]
        statement = select(StudentRegistration).join(StudentRegistration.student)
        if term:
            statement = statement.where(Student.registration_number.icontains(term, autoescape=True)
                                        | Student.name.icontains(term, autoescape=True))
        page = db.paginate(statement.order_by(Student.registration_number), per_page=30, max_per_page=30)
        context.update(invitations=page, classes=options(ClassFolder), invitation_state=invitation_state)
    elif section == "settings":
        context["settings"] = [(key, label, policy(key)) for key, label in SETTINGS.items()]
    elif section == "accounts":
        statement = select(Account).options(joinedload(Account.department_setup).joinedload(StaffDepartmentSetup.department))
        term = request.args.get("q", "").strip()[:48]
        if term:
            statement = statement.where(Account.identifier.icontains(term, autoescape=True))
        department_id = request.args.get("department_id", type=int)
        if department_id:
            statement = statement.where(or_(Account.department_id == department_id, Account.department_setup.has(
                (StaffDepartmentSetup.department_id == department_id) & StaffDepartmentSetup.confirmed_at.is_(None),
            )))
        context["accounts"] = db.paginate(statement.order_by(Account.identifier), per_page=30, max_per_page=30)
    elif section == "audit":
        source = request.args.get("source", "institutional")
        term = request.args.get("q", "").strip()[:120]
        if source == "institutional":
            event_model = AdministrativeEvent
            statement = select(event_model).options(joinedload(AdministrativeEvent.actor))
            query_terms = [AdministrativeEvent.subject.icontains(term, autoescape=True),
                           AdministrativeEvent.actor.has(Account.identifier.icontains(term, autoescape=True))]
        elif source == "authentication":
            event_model = AuthEvent
            statement = select(event_model).options(joinedload(AuthEvent.account))
            query_terms = [AuthEvent.role.icontains(term, autoescape=True),
                           AuthEvent.account.has(Account.identifier.icontains(term, autoescape=True))]
        else:
            abort(400)
        if term:
            statement = statement.where(or_(
                event_model.action.icontains(term.replace(" ", "_"), autoescape=True), *query_terms,
            ))
        context.update(audit_source=source, audit_search=term, events=db.paginate(
            statement.order_by(event_model.occurred_at.desc(), event_model.id.desc()),
            per_page=30, max_per_page=30,
        ))
    else:
        model, fields, labels = CATALOG[section]
        statement = select(model)
        if section == "students":
            context["filters"] = [
                (name, label, db.session.scalars(select(entity).order_by(entity.name)).all())
                for name, label, entity in (("department_id", "Department", Department),
                    ("academic_year_id", "Academic year", AcademicYear), ("section_id", "Section", Section))
            ]
            filters = {key: request.args.get(key, type=int) for key in
                       ("department_id", "academic_year_id", "section_id")}
            if any(filters.values()):
                enrollment = select(ClassEnrollment.id).join(ClassFolder, ClassEnrollment.class_folder_id == ClassFolder.id).where(
                    ClassEnrollment.student_id == Student.id,
                    ClassEnrollment.ends_on.is_(None) | (ClassEnrollment.ends_on > datetime.now(COLLEGE_TIME).date()),
                )
                for key, value in filters.items():
                    if value:
                        enrollment = enrollment.where(getattr(ClassFolder, key) == value)
                statement = statement.where(enrollment.exists())
            status = request.args.get("account_status")
            account = select(Account.id).where(Account.student_id == Student.id)
            if status == "unregistered":
                statement = statement.where(~account.exists())
            elif status in {"active", "inactive"}:
                statement = statement.where(account.where(Account.active.is_(status == "active")).exists())
            term = request.args.get("q", "").strip()[:160]
            if term:
                statement = statement.where(Student.name.icontains(term, autoescape=True)
                                            | Student.registration_number.icontains(term, autoescape=True))
        if section == "departments":
            context["archived"] = set(db.session.scalars(select(DepartmentArchive.department_id)))
        if section == "classes":
            context["coordinates"] = [
                ("level", "Year levels", db.session.scalars(select(YearLevel).order_by(YearLevel.name)).all()),
                ("section", "Sections", db.session.scalars(select(Section).order_by(Section.name)).all()),
            ]
        if section in {"years", "semesters"}:
            context["paused_id"] = policy("PAUSED_YEAR" if section == "years" else "PAUSED_SEMESTER")
        if section == "assignments":
            context["groups"] = db.session.scalars(select(MentorGroup).order_by(MentorGroup.name).limit(30)).all()
            context["pending"] = db.session.scalars(select(Application).where(
                Application.status.in_(("pending_mentor", "pending_advisor", "pending_hod"))
            ).order_by(Application.id.desc()).limit(30)).all()
        page = db.paginate(statement.order_by(*model.__table__.primary_key.columns), per_page=30, max_per_page=30)
        context.update(fields=fields, labels=labels, page=page)

    return render_template("admin/section.html", **context)
