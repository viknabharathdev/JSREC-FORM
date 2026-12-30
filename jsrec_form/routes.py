from datetime import datetime, timezone

from flask import Blueprint, abort, current_app, flash, g, make_response, redirect, render_template, request, session, url_for
from sqlalchemy import select

from . import auth, demo, recovery, registration
from .extensions import begin_write, db
from .institutional import record_event
from .models import AcademicYear, Department, DepartmentArchive, Section, StaffDepartmentSetup, YearLevel


pages = Blueprint("pages", __name__)
PORTALS = {"student": "Student", "faculty": "Faculty", "hod": "HOD", "admin": "Admin"}


@pages.get("/")
def home():
    return render_template("home.html", portals=PORTALS, registration_enabled=auth.enabled())


@pages.route("/student/login", methods=["GET", "POST"], defaults={"role": "student"})
@pages.route("/faculty/login", methods=["GET", "POST"], defaults={"role": "faculty"})
@pages.route("/hod/login", methods=["GET", "POST"], defaults={"role": "hod"})
@pages.route("/admin/login", methods=["GET", "POST"], defaults={"role": "admin"})
def login(role):
    demo_mode = role != "admin" and demo.enabled()
    if not demo_mode and not auth.enabled():
        if request.method == "POST":
            abort(404)
        return render_template("login.html", role=role, label=PORTALS[role], available=False)
    cookie = f"jsrec_user_{role}"
    remembered = (auth.normalize_identifier(request.cookies.get(cookie, ""))
                  if not demo_mode and request.args.get("switch") != "1" else None)
    cookie_options = {"secure": current_app.config["SESSION_COOKIE_SECURE"], "httponly": True, "samesite": "Lax"}
    error = None
    code = remembered or ""
    retry = None
    if request.method == "POST":
        auth.check_csrf()
        if request.form.get("action") == "forget":
            response = redirect(url_for("pages.login", role=role, switch=1), code=303)
            response.delete_cookie(cookie, **cookie_options)
            return response
        entered = request.form.get("identifier", "").strip()
        code = entered[:48]
        password = request.form.get("password", "")
        if demo_mode:
            signed_in = demo.authenticate(role, entered, password)
        else:
            signed_in, retry = auth.authenticate(role, entered, password)
        if signed_in:
            endpoint = "admin.dashboard" if role == "admin" else f"workspace.{role}"
            if not demo_mode and role in {"faculty", "hod"}:
                auth.authenticated_identity()
                if g.get("staff_setup_required"):
                    endpoint = "pages.staff_department"
            response = redirect(url_for(endpoint), code=303)
            if not demo_mode and request.form.get("remember") == "yes":
                response.set_cookie(cookie, auth.normalize_identifier(entered), max_age=90 * 86400, **cookie_options)
            elif not demo_mode and cookie in request.cookies:
                response.delete_cookie(cookie, **cookie_options)
            return response
        error = ("Sign-in temporarily unavailable. Try again later." if retry
                 else "Enter the correct sign-in identifier and password.")
    response = make_response(render_template("login.html", role=role, label=PORTALS[role], available=True,
                             csrf=auth.csrf_token(), error=error, code=code, demo=demo_mode,
                             remembered=remembered if not error or code == remembered else None),
                             429 if retry else 401 if error else 200)
    if retry:
        response.headers["Retry-After"] = str(retry)
    return response


@pages.route("/staff/department", methods=["GET", "POST"])
def staff_department():
    identity = auth.authenticated_identity() if auth.enabled() else None
    if identity is None or identity.workspace not in {"faculty", "hod"}:
        abort(404)
    g.identity = identity
    destination = url_for(f"workspace.{identity.workspace}")
    if not g.staff_setup_required:
        if request.method == "POST":
            auth.check_csrf()
            abort(409, "Ask an administrator to change your verified department.")
        return redirect(destination)
    if request.method == "POST":
        auth.check_csrf()
        if request.form.get("confirm") != "yes":
            abort(400, "Confirm the selected department to continue.")
        begin_write()
        account = auth.lock_session_account()
        department_id = request.form.get("department_id", type=int)
        department = db.session.get(Department, department_id) if department_id else None
        if (department is None or db.session.get(DepartmentArchive, department.id)
                or (account.department_id is not None and account.department_id != department.id)):
            abort(403, "This department is unavailable or outside your authorized assignment.")
        setup = db.session.get(StaffDepartmentSetup, account.id, with_for_update=True)
        if setup and setup.confirmed_at and setup.department_id == account.department_id:
            abort(409)
        if setup and account.department_id is None:
            if setup.department_id != department.id:
                abort(409, "Your request is pending. Contact the administrator to change it.")
            db.session.rollback()
            return redirect(url_for("pages.staff_department"), code=303)
        if setup is None:
            setup = StaffDepartmentSetup(account_id=account.id, department_id=department.id)
            db.session.add(setup)
        if account.department_id:
            setup.department_id = department.id
            setup.confirmed_at = auth.utc_now()
            action = "staff_department_confirmed"
        else:
            action = "staff_department_requested"
        record_event(action, f"account:{account.id}:department:{department.id}", account.id)
        db.session.commit()
        return redirect(destination if account.department_id else url_for("pages.staff_department"), code=303)
    departments = db.session.scalars(select(Department).where(
        ~Department.id.in_(select(DepartmentArchive.department_id))
    ).order_by(Department.code)).all()
    setup = db.session.get(StaffDepartmentSetup, g.auth_account_id)
    return render_template("staff_department.html", departments=departments, setup=setup,
                           assigned_id=g.staff_department_id, csrf=auth.csrf_token())


@pages.get("/health")
def health():
    return {"status": "ok"}


def limited_response(retry, purpose):
    return render_template("error.html", title="Too many requests",
                           message=f"{purpose} temporarily unavailable. Try again later."), 429, {"Retry-After": str(retry)}


def signup_claim():
    claim = session.get("signup_claim")
    now = int(datetime.now(timezone.utc).timestamp())
    return claim["digest"] if claim and now < claim["expires"] else None


@pages.route("/student/signup", methods=["GET", "POST"])
def signup():
    if not auth.enabled():
        abort(404)
    error = None
    status = 200
    if request.method == "POST":
        auth.check_csrf()
        phase = request.form.get("phase")
        identifier = auth.normalize_identifier(request.form.get("identifier", ""))
        retry = auth.rate_limited("register", identifier, "student")
        if retry:
            return limited_response(retry, "Registration")
        try:
            if phase == "verify":
                session.pop("signup_claim", None)
                digest = registration.verify_invitation(
                    request.form.get("invitation", "").strip(), request.form.get("email", "")
                )
                session["signup_claim"] = {
                    "digest": digest, "expires": int(datetime.now(timezone.utc).timestamp()) + 600,
                }
                return redirect(url_for("pages.signup"), code=303)
            if phase == "register":
                digest = signup_claim()
                if not digest:
                    raise ValueError(registration.INVALID_INVITATION)
                registration.register(request.form, verified_digest=digest)
            else:
                registration.register(request.form, identifier)
        except ValueError as exc:
            db.session.rollback()
            auth.audit("registration_failed", "student", network=auth.network_key())
            db.session.commit()
            error = str(exc)
            status = 422
        else:
            session.pop("signup_claim", None)
            flash("Your account is active. Sign in with your register number and password.", "success")
            return redirect(url_for("pages.login", role="student"), code=303)

    contact = folder = None
    digest = signup_claim()
    if digest:
        try:
            contact, enrollment = registration.verified_contact(digest)
            folder = enrollment.class_folder
        except ValueError:
            session.pop("signup_claim", None)
    configured = all(db.session.scalar(select(model.id).limit(1)) is not None
                     for model in (Department, AcademicYear, Section, YearLevel))
    return render_template("signup.html", csrf=auth.csrf_token(), contact=contact, folder=folder,
                           configured=configured, error=error), status


@pages.route("/account/recover", methods=["GET", "POST"])
def recover_account():
    if not auth.enabled():
        abort(404)
    error = None
    if request.method == "POST":
        auth.check_csrf()
        identifier = auth.normalize_identifier(request.form.get("identifier", ""))
        retry = auth.rate_limited("recovery", identifier, "account")
        if retry:
            return limited_response(retry, "Recovery")
        try:
            role = recovery.recover(identifier, request.form.get("code", "").strip(),
                                    request.form.get("password", ""), request.form.get("confirmation", ""))
        except ValueError as exc:
            db.session.rollback()
            auth.audit("recovery_failed", "account", network=auth.network_key())
            db.session.commit()
            error = str(exc)
        else:
            session.clear()
            flash("Password changed. Sign in with your new password.", "success")
            return redirect(url_for("pages.login", role=role), code=303)
    return render_template("recovery.html", csrf=auth.csrf_token(), error=error), 422 if error else 200
