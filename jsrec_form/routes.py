from flask import Blueprint, abort, make_response, redirect, render_template, request, url_for

from . import auth, demo


pages = Blueprint("pages", __name__)
PORTALS = {"student": "Student", "faculty": "Faculty", "hod": "HOD"}


@pages.get("/")
def home():
    return render_template("home.html", portals=PORTALS)


@pages.route("/student/login", methods=["GET", "POST"], defaults={"role": "student"})
@pages.route("/faculty/login", methods=["GET", "POST"], defaults={"role": "faculty"})
@pages.route("/hod/login", methods=["GET", "POST"], defaults={"role": "hod"})
def login(role):
    demo_mode = demo.enabled()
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
            return redirect(url_for(f"workspace.{role}"), code=303)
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
