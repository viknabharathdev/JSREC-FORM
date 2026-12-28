from flask import Blueprint, abort, redirect, render_template, request, url_for

from .demo import authenticate, check_csrf, csrf_token, enabled


pages = Blueprint("pages", __name__)
PORTALS = {"student": "Student", "faculty": "Faculty", "hod": "HOD"}


@pages.get("/")
def home():
    return render_template("home.html", portals=PORTALS)


@pages.route("/student/login", methods=["GET", "POST"], defaults={"role": "student"})
@pages.route("/faculty/login", methods=["GET", "POST"], defaults={"role": "faculty"})
@pages.route("/hod/login", methods=["GET", "POST"], defaults={"role": "hod"})
def login(role):
    if not enabled():
        if request.method == "POST":
            abort(404)
        return render_template("login.html", role=role, label=PORTALS[role], available=False)
    error = None
    code = ""
    if request.method == "POST":
        check_csrf()
        code = request.form.get("identifier", "").strip()[:48]
        if authenticate(role, code, request.form.get("password", "")):
            return redirect(url_for(f"workspace.{role}"), code=303)
        error = "Enter the correct register number and password." if role == "student" else "Enter the correct staff code and password."
    response = render_template("login.html", role=role, label=PORTALS[role], available=True,
                               csrf=csrf_token(), error=error, code=code)
    return response, 401 if error else 200


@pages.get("/health")
def health():
    return {"status": "ok"}
