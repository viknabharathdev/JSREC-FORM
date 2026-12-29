from flask import Blueprint, abort, flash, make_response, redirect, render_template, request, url_for
from sqlalchemy import select

from . import auth, demo, registration
from .extensions import db
from .models import AcademicYear, Department, DepartmentArchive, Section, YearLevel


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
    error = None
    code = ""
    retry = None
    if request.method == "POST":
        auth.check_csrf()
        entered = request.form.get("identifier", "").strip()
        code = entered[:48]
        password = request.form.get("password", "")
        if demo_mode:
            signed_in = demo.authenticate(role, entered, password)
        else:
            signed_in, retry = auth.authenticate(role, entered, password)
        if signed_in:
            return redirect(url_for("admin.dashboard" if role == "admin" else f"workspace.{role}"), code=303)
        error = ("Sign-in temporarily unavailable. Try again later." if retry
                 else "Enter the correct sign-in identifier and password.")
    response = make_response(render_template("login.html", role=role, label=PORTALS[role], available=True,
                             csrf=auth.csrf_token(), error=error, code=code, demo=demo_mode),
                             429 if retry else 401 if error else 200)
    if retry:
        response.headers["Retry-After"] = str(retry)
    return response


@pages.get("/health")
def health():
    return {"status": "ok"}


@pages.route("/student/signup", methods=["GET", "POST"])
def signup():
    if not auth.enabled():
        abort(404)
    error = None
    status = 200
    if request.method == "POST":
        auth.check_csrf()
        identifier = auth.normalize_identifier(request.form.get("identifier", ""))
        retry = auth.rate_limited("register", identifier, "student")
        if retry:
            return "Registration temporarily unavailable. Try again later.", 429, {"Retry-After": str(retry)}
        try:
            registration.register(request.form, identifier)
        except ValueError as exc:
            db.session.rollback()
            auth.audit("registration_failed", "student", network=auth.network_key())
            db.session.commit()
            error = str(exc)
            status = 422
        else:
            flash("Your account is active. Sign in with your register number and password.", "success")
            return redirect(url_for("pages.login", role="student"), code=303)
    fields = [
        (field, label, db.session.scalars(select(model).where(
            ~Department.id.in_(select(DepartmentArchive.department_id)) if model is Department else True
        ).order_by(model.name)).all())
        for field, label, model in zip(registration.PLACEMENT, ("Department", "Academic year", "Year level", "Section"),
                                       (Department, AcademicYear, YearLevel, Section), strict=True)
    ]
    return render_template("signup.html", csrf=auth.csrf_token(), fields=fields, error=error), status
