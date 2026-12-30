"""Administrative catalog, roster review, and change confirmation screens."""

from datetime import timedelta
import csv
from hashlib import sha256
import json
from io import StringIO
import re

from flask import Response, abort, current_app, flash, g, redirect, render_template, request, url_for
from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from . import auth, notifications
from .academic_changes import change_student, pending, replace_advisor, replace_hod, reviewer_replacement, set_group, today
from .academic_cli import (
    CATALOG, FOREIGN, CatalogFieldError, academic_year_range, add_catalog, add_roster_student, field, lookup, roster_rows,
)
from .account_cli import stage_institutional_account
from .admin import admin, lock_actor, protected, require_scope
from .extensions import begin_write, db
from .institutional import record_event
from .models import (
    AcademicYear, AcademicYearArchive, Account, Application, ClassAdvisorAssignment, ClassEnrollment, ClassFolder, Department,
    DepartmentArchive, DepartmentHod, Faculty, InstitutionalSetting, MentorAssignment, MentorGroup,
    RosterImportDraft, Section, Semester, SemesterArchive, SemesterNumber, StaffDepartmentSetup, Student, StudentRegistration,
    YearLevel,
)
from .registration import verified_email


CREATE = {
    "departments": ("department",), "years": ("year",),
    "semesters": ("semester",), "classes": ("level", "section", "class"),
    "faculty": ("staff",), "assignments": ("group",),
}
TITLES = {
    "department": "Department", "year": "Academic year", "semester": "Semester",
    "level": "Year level", "section": "Section", "class": "Class", "staff": "Staff profile",
    "group": "Mentor group",
}
LABELS = {
    "academic_year_id": "Academic year", "department_id": "Department", "year_level_id": "Year level",
    "section_id": "Section", "mentor_id": "Mentor", "starts_on": "Start date",
    "ends_on": "Exclusive end date", "staff_code": "Staff code",
}


def options(model, query=None):
    statement = query if query is not None else select(model)
    if model is Department:
        statement = statement.where(~Department.id.in_(select(DepartmentArchive.department_id)))
    if model is ClassFolder:
        statement = statement.where(ClassFolder.archived_at.is_(None))
    label = model.registration_number if model is Student else model.name
    items = db.session.scalars(statement.order_by(label, model.id)).all()
    return [(item.id, option_label(item)) for item in items]


def option_label(item):
    if isinstance(item, Student):
        return f"{item.registration_number} · {item.name}"
    if isinstance(item, Faculty):
        return f"{item.staff_code} · {item.name}"
    if isinstance(item, ClassFolder):
        return f"{item.name} · {item.academic_year.name} · {item.department.code}"
    if isinstance(item, MentorGroup):
        return f"{item.name} · {item.mentor.name} · {item.academic_year.name}"
    if isinstance(item, Semester):
        return f"{item.name} · {item.academic_year.name}"
    return item.name


def select_field(name, label, model, optional=False, query=None):
    return (name, label, "select", options(model, query), optional)


def text_field(name, label, kind="text", optional=False):
    return (name, label, kind, (), optional)


def form(title, fields, values=None, error=None, **context):
    return render_template("admin/form.html", title=title, fields=fields, values=values or {},
                           error=error, **context)


def commit_change(action, subject, actor):
    record_event(action, subject, actor.id)
    db.session.commit()


def explorer_return():
    trail = request.args.get("browse")
    if trail is not None and re.fullmatch(r"(?:[1-9][0-9]{0,9}(?:/[1-9][0-9]{0,9}){0,4})?", trail):
        return url_for("admin.explorer", trail=trail, view=request.args.get("browse_view", "grid"),
                       archived=request.args.get("archived"))
    return None


def changed(section, message, fallback=None):
    flash(message, "success")
    return redirect(explorer_return() or fallback or url_for("admin.section", section=section), code=303)


def form_error(error):
    return str(error) if isinstance(error, ValueError) else "This change conflicts with saved records."


@admin.route("/academic/add/<kind>", methods=["GET", "POST"])
@protected("academic")
def add_record(kind):
    destination = next((section for section, kinds in CREATE.items() if kind in kinds), None)
    if not destination:
        abort(404)
    values = request.form if request.method == "POST" else request.args
    context = dict(
        submit_label=f"Save {TITLES[kind].lower()}",
        cancel_url=explorer_return() or url_for("admin.section", section=destination),
        description={
            "year": "Set the dates shared by every department for this academic year.",
            "semester": "Choose an academic year and enter the semester dates within that period.",
            "class": "Choose where the class belongs and give its folder a name.",
            "staff": "Add the staff profile before provisioning a sign-in account.",
        }.get(kind, f"Enter the details for the new {TITLES[kind].lower()}."),
    )
    year_query = None
    owning_year = None
    labels = LABELS
    if kind == "semester":
        from .admin_explorer import explorer_nodes

        labels = {**LABELS, "name": "Semester name"}
        nodes = explorer_nodes(request.args.get("browse")) if explorer_return() else ()
        if len(nodes) >= 2:
            owning_year = nodes[1]
            year_query = select(AcademicYear).where(AcademicYear.id == owning_year.id)
            if request.method == "GET":
                values = dict(request.args, academic_year_id=str(owning_year.id))
        years = db.session.scalars(year_query if year_query is not None else select(AcademicYear)).all()
        context["year_ranges"] = {str(year.id): academic_year_range(year) for year in years}
    names = CATALOG[kind][1]
    fields = [
        select_field(key, labels.get(key, key), FOREIGN[key], query=year_query if key == "academic_year_id" else None)
        if key in FOREIGN
        else text_field(key, labels.get(key, key.capitalize()), "date" if key.endswith("_on") else "text")
        for key in names
    ]
    title = f"Create {TITLES[kind].lower()}"
    if request.method == "POST":
        require_scope("academic", fresh=True)
        db.session.rollback()
        begin_write()
        actor = lock_actor("academic")
        try:
            if owning_year and values.get("academic_year_id") != str(owning_year.id):
                raise CatalogFieldError("academic_year_id", "Select the academic year for this folder.")
            row = add_catalog(kind, [values.get(key, "") for key in names])
            db.session.flush()
            commit_change("academic_created", f"{kind}:{row.id}", actor)
        except (ValueError, IntegrityError) as error:
            db.session.rollback()
            if isinstance(error, CatalogFieldError):
                return form(title, fields, values, field_errors={error.field_name: str(error)}, **context), 422
            return form(title, fields, values, form_error(error), **context), 422
        return changed(destination, f"{TITLES[kind]} added.")
    return form(title, fields, values, **context)


@admin.route("/academic/<kind>/<int:record_id>/edit", methods=["GET", "POST"])
@protected("academic")
def edit_record(kind, record_id):
    editable = {
        "department": (Department, "departments", 120), "class": (ClassFolder, "classes", 160),
        "staff": (Faculty, "faculty", 160), "student": (Student, "students", 160),
        "year": (AcademicYear, "years", 32), "semester": (Semester, "semesters", 48),
        "level": (YearLevel, "classes", 32), "section": (Section, "classes", 32),
    }
    if kind not in editable:
        abort(404)
    model, destination, limit = editable[kind]
    fields = [text_field("name", "Name")]
    if kind == "student":
        fields.append(text_field("email", "Verified college email", "email", optional=True))
    if request.method == "POST":
        require_scope("academic", fresh=True)
        begin_write()
        actor = lock_actor("academic")
        row = db.first_or_404(select(model).where(model.id == record_id).with_for_update())
        try:
            row.name = field(request.form.get("name", ""), limit)
            if kind == "student" and request.form.get("email", "").strip():
                email = verified_email(request.form["email"])
                contact = db.session.get(StudentRegistration, row.id, with_for_update=True)
                if contact is None:
                    db.session.add(StudentRegistration(student_id=row.id, college_email=email))
                elif contact.college_email != email:
                    if contact.invitation_digest and not contact.consumed_at:
                        contact.revoked_at = auth.utc_now()
                        record_event("invitation_revoked", f"student:{row.id}", actor.id)
                    contact.college_email = email
                    contact.invitation_digest = None
                    contact.expires_at = None
                    contact.enrollment_id = None
            commit_change("academic_updated", f"{kind}:{record_id}", actor)
        except (ValueError, IntegrityError) as error:
            db.session.rollback()
            return form("Edit record", fields, request.form, form_error(error)), 422
        return changed(destination, "Record updated.")
    row = db.get_or_404(model, record_id)
    values = {"name": row.name}
    if kind == "student":
        contact = db.session.get(StudentRegistration, row.id)
        values["email"] = contact.college_email if contact else ""
    return form("Edit record", fields, values)


@admin.post("/academic/<kind>/<int:record_id>/archive")
@protected("academic", fresh=True)
def archive(kind, record_id):
    models = {"department": (Department, "departments"), "class": (ClassFolder, "classes"),
              "year": (AcademicYear, "years"), "semester": (Semester, "semesters")}
    if kind not in models:
        abort(404)
    begin_write()
    actor = lock_actor("academic")
    model, destination = models[kind]
    row = db.first_or_404(select(model).where(model.id == record_id).with_for_update())
    archive_model, foreign_key = {"department": (DepartmentArchive, "department_id"),
                                  "semester": (SemesterArchive, "semester_id"),
                                  "year": (AcademicYearArchive, "academic_year_id")}.get(kind, (None, None))
    if request.form.get("action") == "restore":
        if kind in {"class", "semester"} and db.session.get(AcademicYearArchive, row.academic_year_id):
            abort(409, "Restore the parent academic year first.")
        if kind == "class":
            if db.session.get(DepartmentArchive, row.department_id):
                abort(409, "Restore the parent department first.")
            row.archived_at = None
        else:
            archive_record = db.session.get(archive_model, row.id)
            if archive_record:
                db.session.delete(archive_record)
        commit_change("academic_restored", f"{kind}:{record_id}", actor)
        return changed(destination, "Folder restored.")
    if kind == "department":
        linked_classes = select(ClassFolder.id).join(AcademicYear).where(
            ClassFolder.department_id == row.id, ClassFolder.archived_at.is_(None), AcademicYear.ends_on > today()
        )
        if db.session.scalar(linked_classes.limit(1)):
            return changed("departments", "Archive the department's current and future classes first.")
    elif kind == "class":
        active_students = db.session.scalar(select(ClassEnrollment.id)
            .join(AcademicYear, ClassEnrollment.academic_year_id == AcademicYear.id).where(
            ClassEnrollment.class_folder_id == row.id, AcademicYear.ends_on > today(),
            ClassEnrollment.ends_on.is_(None) | (ClassEnrollment.ends_on > today()),
        ).limit(1))
        if active_students:
            return changed("classes", "Transfer current or future enrollments before archiving this class.")
        row.archived_at = row.archived_at or auth.utc_now()
    else:
        if row.ends_on > today():
            abort(409, "Only completed academic years and semesters can be archived.")
    if archive_model and db.session.get(archive_model, row.id) is None:
        db.session.add(archive_model(**{foreign_key: row.id}, archived_at=auth.utc_now()))
    commit_change("academic_archived", f"{kind}:{record_id}", actor)
    return changed(destination, "Record archived.")


@admin.route("/academic/cohort", methods=["GET", "POST"])
@protected("academic")
def cohort_number():
    fields = [select_field("semester", "Semester", Semester), select_field("level", "Year level", YearLevel),
              text_field("number", "Semester number", "number")]
    if request.method == "POST":
        require_scope("academic", fresh=True)
        db.session.rollback()
        begin_write()
        actor = lock_actor("academic")
        try:
            semester = lookup(Semester, request.form.get("semester", ""))
            level = lookup(YearLevel, request.form.get("level", ""))
            number = int(request.form.get("number", ""))
            if not 1 <= number <= 2147483647:
                raise ValueError("Enter a positive semester number.")
            row = db.session.get(SemesterNumber, (semester.id, level.id), with_for_update=True)
            if row:
                row.number = number
            else:
                db.session.add(SemesterNumber(semester_id=semester.id, year_level_id=level.id, number=number))
            commit_change("cohort_number_set", f"semester:{semester.id}:level:{level.id}", actor)
        except (ValueError, IntegrityError) as error:
            db.session.rollback()
            return form("Set cohort semester number", fields, request.form, form_error(error)), 422
        return changed("semesters", "Cohort semester number saved.")
    return form("Set cohort semester number", fields)


@admin.post("/academic/<kind>/<int:record_id>/availability")
@protected("academic", fresh=True)
def period_availability(kind, record_id):
    if kind not in {"year", "semester"} or request.form.get("action") not in {"pause", "activate"}:
        abort(400)
    begin_write()
    actor = lock_actor("academic")
    period = db.get_or_404(AcademicYear if kind == "year" else Semester, record_id)
    destination = "years" if kind == "year" else "semesters"
    if not period.starts_on <= today() < period.ends_on:
        return changed(destination, "Only a period within its effective dates can be paused or activated.")
    key = f"PAUSED_{kind.upper()}"
    row = db.session.get(InstitutionalSetting, key, with_for_update=True)
    action = request.form["action"]
    if action == "pause":
        if row:
            row.value = str(record_id)
        else:
            db.session.add(InstitutionalSetting(key=key, value=str(record_id)))
    elif row and row.value == str(record_id):
        db.session.delete(row)
    commit_change("academic_" + action, f"{kind}:{record_id}", actor)
    return changed(destination, "Academic availability updated.")


@admin.get("/academic/students/<int:student_id>")
@protected("academic")
def student_history(student_id):
    student = db.get_or_404(Student, student_id)
    return render_template("admin/student.html", student=student)


@admin.get("/academic/departments/<int:department_id>")
@protected("academic")
def department_detail(department_id):
    department = db.get_or_404(Department, department_id)
    folders = select(ClassFolder.id).where(ClassFolder.department_id == department.id)
    faculty = db.session.scalars(select(Faculty).where(
        Faculty.id.in_(select(Account.faculty_id).where(Account.department_id == department.id))
        | Faculty.id.in_(select(ClassAdvisorAssignment.advisor_id).where(
            ClassAdvisorAssignment.class_folder_id.in_(folders), ClassAdvisorAssignment.ends_on.is_(None)))
        | Faculty.id.in_(select(DepartmentHod.faculty_id).where(DepartmentHod.department_id == department.id))
    ).order_by(Faculty.name).limit(30)).all()
    classes = db.paginate(select(ClassFolder).where(ClassFolder.department_id == department.id)
                         .order_by(ClassFolder.name, ClassFolder.id), per_page=30, max_per_page=30)
    return render_template("admin/department.html", department=department, classes=classes, faculty=faculty)


@admin.route("/accounts/provision", methods=["GET", "POST"])
@protected("accounts")
def provision_account():
    fields = [
        ("role", "Role", "select", [("student", "Student"), ("faculty", "Faculty"), ("hod", "HOD")], False),
        text_field("identifier", "Register number or staff code"), select_field("department", "Department", Department, True),
        text_field("mentor", "Allow mentor group management", "checkbox", True),
        text_field("password", "Initial password", "password"), text_field("confirmation", "Confirm password", "password"),
    ]
    if request.method == "POST":
        require_scope("accounts", fresh=True)
        try:
            code = auth.normalize_identifier(request.form.get("identifier", ""))
            password = request.form.get("password", "")
            auth.validate_password(password)
            if not code or password != request.form.get("confirmation"):
                raise ValueError("Enter a valid identifier and matching passwords.")
            hashed = generate_password_hash(password)
            db.session.rollback()
            begin_write()
            actor = lock_actor("accounts")
            department_id = request.form.get("department", "")
            department = lookup(Department, department_id).code if department_id else None
            role = request.form.get("role", "")
            account = stage_institutional_account(role, code, hashed, department, request.form.get("mentor") == "on")
            db.session.flush()
            auth.audit("provisioned", role, account.id)
            commit_change("account_provisioned", f"account:{account.id}", actor)
        except (ValueError, IntegrityError) as error:
            db.session.rollback()
            return form("Provision account", fields, request.form, form_error(error)), 422
        return changed("accounts", "Inactive account created. Activate it after verifying the assignment.")
    return form("Provision account", fields, request.args)


@admin.route("/accounts/<int:account_id>/permissions", methods=["GET", "POST"])
@protected("accounts")
def faculty_permissions(account_id):
    account = db.first_or_404(select(Account).where(
        Account.id == account_id, Account.role.in_(("faculty", "hod"))))
    fields = [select_field("department", "Authorized department", Department, account.role == "faculty")]
    if account.role == "faculty":
        fields.append(text_field("mentor", "Allow mentor group management", "checkbox", True))
    if request.method == "POST":
        require_scope("accounts", fresh=True)
        db.session.rollback()
        begin_write()
        actor = lock_actor("accounts")
        account = db.first_or_404(select(Account).where(
            Account.id == account_id, Account.role.in_(("faculty", "hod"))).with_for_update())
        try:
            department_id = request.form.get("department", "")
            department = lookup(Department, department_id) if department_id else None
            if department and db.session.get(DepartmentArchive, department.id):
                raise ValueError("Choose an available department.")
            if account.role == "hod":
                mapped = db.session.get(DepartmentHod, department.id) if department else None
                if not mapped or mapped.faculty_id != account.faculty_id:
                    raise ValueError("Assign this staff profile as HOD of the department first.")
            previous = account.department_id
            account.department_id = department.id if department else None
            account.mentor_enabled = account.role == "faculty" and request.form.get("mentor") == "on"
            if previous != account.department_id:
                setup = db.session.get(StaffDepartmentSetup, account.id)
                if setup:
                    db.session.delete(setup)
                record_event("staff_department_assigned",
                             f"account:{account.id}:{previous}->{account.department_id}", actor.id)
            auth.revoke_sessions(account.id)
            commit_change("faculty_permissions_set", f"account:{account.id}", actor)
        except (ValueError, IntegrityError) as error:
            db.session.rollback()
            return form("Faculty permissions", fields, request.form, form_error(error)), 422
        return changed("accounts", "Faculty permissions updated. Existing sessions were revoked.")
    setup = db.session.get(StaffDepartmentSetup, account.id)
    return form("Faculty permissions", fields, {
        "department": account.department_id or (setup.department_id if setup else None),
        "mentor": "on" if account.mentor_enabled else "",
    })


ROSTER_HEADER = "registration_number,name,college_email,class_id,starts_on,mentor_group_id\r\n"
CSV_LIMIT = 1024 * 1024


@admin.get("/academic/roster/template.csv")
@protected("academic")
def roster_template():
    return Response(ROSTER_HEADER, mimetype="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="student-roster-template.csv"'})


def validate_roster(content, folder_id=None):
    rows = list(roster_rows(StringIO(content)))
    if not rows:
        raise ValueError("Add at least one student row.")
    errors = []
    for index, row in enumerate(rows, start=2):
        try:
            with db.session.begin_nested():
                if folder_id is not None and int(row[3]) != folder_id:
                    raise ValueError(f"Use class ID {folder_id} for this import.")
                add_roster_student(*row)
                db.session.flush()
        except (ValueError, IntegrityError) as error:
            errors.append(f"Student row {index}: {form_error(error)}")
            if len(errors) == 25:
                errors.append("Correct these rows and review the file again.")
                break
    return rows, errors


@admin.route("/academic/roster", methods=["GET", "POST"])
@protected("academic")
def roster_import():
    from .admin_explorer import explorer_nodes

    nodes = explorer_nodes(request.args.get("browse")) if explorer_return() else ()
    folder = nodes[4] if len(nodes) == 5 else None
    if request.method == "GET":
        return render_template("admin/import.html", folder=folder)
    require_scope("academic", fresh=True)
    upload = request.files.get("roster")
    if upload is None or not upload.filename.lower().endswith(".csv"):
        return render_template("admin/import.html", folder=folder, errors=["Choose a UTF-8 CSV file."]), 422
    payload = upload.stream.read(CSV_LIMIT + 1)
    if len(payload) > CSV_LIMIT:
        return render_template("admin/import.html", folder=folder, errors=["Choose a CSV of at most 1 MiB."]), 422
    try:
        content = payload.decode("utf-8-sig")
        if "\x00" in content:
            raise ValueError("Choose a plain-text CSV.")
        begin_write()
        lock_actor("academic")
        rows, errors = validate_roster(content, folder.id if folder else None)
    except (ValueError, csv.Error, UnicodeError) as error:
        errors = [str(error)]
    finally:
        db.session.rollback()
    if errors:
        return render_template("admin/import.html", folder=folder, errors=errors), 422
    begin_write()
    actor = lock_actor("academic")
    db.session.execute(delete(RosterImportDraft).where(RosterImportDraft.expires_at <= auth.utc_now()))
    db.session.execute(delete(RosterImportDraft).where(RosterImportDraft.actor_id == actor.id))
    draft = RosterImportDraft(actor_id=actor.id, content=content, expires_at=auth.utc_now() + timedelta(minutes=15))
    db.session.add(draft)
    db.session.flush()
    draft_id = draft.id
    db.session.commit()
    return render_template("admin/import.html", draft=draft_id, count=len(rows), sample=rows[:25], folder=folder)


@admin.post("/academic/roster/<int:draft_id>")
@protected("academic", fresh=True)
def confirm_roster(draft_id):
    begin_write()
    actor = lock_actor("academic")
    draft = db.first_or_404(select(RosterImportDraft).where(
        RosterImportDraft.id == draft_id, RosterImportDraft.actor_id == actor.id,
        RosterImportDraft.expires_at > auth.utc_now(),
    ).with_for_update())
    if request.form.get("action") == "cancel":
        db.session.delete(draft)
        db.session.commit()
        return redirect(explorer_return() or url_for("admin.roster_import"), code=303)
    if request.form.get("action") != "import":
        abort(400)
    try:
        rows, errors = validate_roster(draft.content)
        if errors:
            db.session.rollback()
            return render_template("admin/import.html", errors=errors), 409
        db.session.delete(draft)
        commit_change("roster_imported", f"students:{len(rows)}", actor)
    except (ValueError, csv.Error, IntegrityError) as error:
        db.session.rollback()
        return render_template("admin/import.html", errors=[form_error(error)]), 409
    return changed("students", f"Imported {len(rows)} roster entries.")


CHANGES = {
    "placement": ("Transfer or promote a student", "students", (
        ("student", "Student", Student, False), ("destination", "Destination class", ClassFolder, False),
        ("group", "New mentor group", MentorGroup, True),
    )),
    "mentor": ("Reassign a mentor", "assignments", (
        ("student", "Student", Student, False), ("group", "Destination group", MentorGroup, False),
    )),
    "advisor": ("Replace a class advisor", "assignments", (
        ("folder", "Class", ClassFolder, False), ("faculty", "Class advisor", Faculty, False),
    )),
    "hod": ("Assign or replace a department HOD", "hods", (
        ("department", "Department", Department, False), ("faculty", "HOD", Faculty, False),
    )),
}


def change_snapshot(operation, inputs):
    if operation in {"placement", "mentor"}:
        student = lookup(Student, inputs["student"])
        affected = pending(student_id=student.id)
        rows = [(entry.id, entry.class_folder_id, entry.ends_on.isoformat() if entry.ends_on else None)
                for record in student.academic_year_records for entry in record.enrollments]
        mentors = [(entry.id, entry.mentor_group_id, entry.ends_on.isoformat() if entry.ends_on else None)
                   for record in student.academic_year_records for entry in record.mentor_assignments]
        current = [rows, mentors]
    elif operation == "advisor":
        folder = lookup(ClassFolder, inputs["folder"])
        current = [[entry.id, entry.advisor_id] for entry in folder.advisor_assignments if entry.ends_on is None]
        affected = pending(folder_id=folder.id)
    else:
        department = lookup(Department, inputs["department"])
        assignment = db.session.get(DepartmentHod, department.id)
        current = assignment.faculty_id if assignment else None
        affected = pending(department_id=department.id)
    return current, [(item.id, item.status, item.mentor_id, item.advisor_id, item.hod_id)
                     for item in db.session.scalars(affected)]


def snapshot_digest(current, affected):
    return sha256(json.dumps([current, affected], sort_keys=True).encode()).hexdigest()


def confirm_token():
    return URLSafeTimedSerializer(current_app.secret_key, salt="jsrec-academic-change")


@admin.route("/academic/change/<operation>", methods=["GET", "POST"])
@protected("academic")
def academic_change(operation):
    definition = CHANGES.get(operation)
    if definition is None:
        abort(404)
    title, destination, definitions = definition
    fields = [select_field(*item) for item in definitions]
    if request.method == "GET":
        return form(title, fields, request.args, preview=True)
    require_scope("academic", fresh=True)
    inputs = {name: request.form.get(name, "") for name, *_ in definitions}
    try:
        if request.form.get("phase") == "preview":
            descriptions = [(label, dict(choices).get(int(inputs[name]), "") if inputs[name] else "—")
                            for name, label, _, choices, _ in fields]
            current, affected = change_snapshot(operation, inputs)
            stamp = confirm_token().dumps([g.auth_account_id, operation, inputs, snapshot_digest(current, affected)])
            return render_template("admin/confirm_change.html", title=title, stamp=stamp,
                                   descriptions=descriptions, affected=affected, current=current)
        approved = confirm_token().loads(request.form.get("stamp", ""), max_age=600)
        actor_id, saved_operation, inputs, previous = approved
        if actor_id != g.auth_account_id or saved_operation != operation:
            abort(403)
        db.session.rollback()
        begin_write()
        actor = lock_actor("academic")
        # Lock the controlling entity before rechecking the reviewed state.
        name, entity = {"placement": ("student", Student), "mentor": ("student", Student),
                        "advisor": ("folder", ClassFolder), "hod": ("department", Department)}[operation]
        db.first_or_404(select(entity).where(entity.id == int(inputs[name])).with_for_update())
        current, affected = change_snapshot(operation, inputs)
        if previous != snapshot_digest(current, affected):
            raise ValueError("Records changed since the preview. Review this change again.")
        if operation == "placement":
            subject = change_student(inputs["student"], inputs["destination"], inputs["group"])
        elif operation == "mentor":
            subject = set_group(inputs["student"], inputs["group"])
        elif operation == "advisor":
            subject = replace_advisor(inputs["folder"], inputs["faculty"])
        else:
            subject = replace_hod(inputs["department"], inputs["faculty"])
        commit_change("assignment_changed", subject, actor)
    except (BadData, ValueError, IntegrityError) as error:
        db.session.rollback()
        message = "Review the change again before confirming." if isinstance(error, BadData) else form_error(error)
        return form(title, fields, inputs, message, preview=True), 422
    return changed(destination, "Assignment updated. Existing requests retained their reviewers.")


@admin.route("/academic/reviews/<int:application_id>/reroute", methods=["GET", "POST"])
@protected("academic")
def reroute(application_id):
    if request.method == "POST":
        require_scope("academic", fresh=True)
        begin_write()
        actor = lock_actor("academic")
        application = db.first_or_404(select(Application).where(
            Application.id == application_id).with_for_update())
        before, after = reviewer_replacement(application)
        try:
            stamp = confirm_token().loads(request.form.get("stamp", ""), max_age=600)
            reason = field(request.form.get("reason", ""), 45)
        except (BadData, ValueError):
            abort(422, "Review the proposed reviewer again and enter a short reason.")
        if not after or after == before or stamp != [actor.id, application.id, application.status, before, after]:
            abort(409, "The proposed reviewer changed. Review the application again.")
        stage = application.status.removeprefix("pending_")
        setattr(application, f"{stage}_id", after)
        notifications.for_reviewer(application, stage)
        commit_change("reviewer_rerouted", f"application:{application.id}:{stage}:{before}->{after} {reason}", actor)
        return changed("assignments", "Current reviewer updated and recorded. The approval stage is unchanged.")
    application = db.get_or_404(Application, application_id)
    before, after = reviewer_replacement(application)
    stamp = confirm_token().dumps([g.auth_account_id, application.id, application.status, before, after])
    return render_template("admin/reroute.html", application=application, stamp=stamp,
                           before=db.session.get(Faculty, before) if before else None,
                           after=db.session.get(Faculty, after) if after else None)
