"""Table-backed academic folder navigation and institutional department setup."""

from datetime import date
import re

import click
from flask import abort, render_template, request, url_for
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from . import auth
from .academic_changes import today
from .academic_cli import academic, add_roster_student, field
from .admin import admin, fresh_confirmation, lock_actor, protected, require_scope
from .admin_academics import changed, commit_change, form, form_error, text_field
from .extensions import begin_write, db
from .institutional import record_event
from .models import (
    Account, AcademicYear, AcademicYearArchive, ClassAdvisorAssignment, ClassEnrollment, ClassFolder, Department,
    DepartmentArchive, DepartmentHod, Semester, SemesterArchive, StaffDepartmentSetup, Student, YearLevel,
)
from .registration import verified_email
from .semester_documents import semester_parity


DEFAULT_DEPARTMENTS = {
    "CSE": "Computer Science and Engineering",
    "AIDS": "Artificial Intelligence and Data Science",
    "IT": "Information Technology",
    "ECE": "Electronics and Communication Engineering",
    "EEE": "Electrical and Electronics Engineering",
    "FT": "Fashion Technology",
    "CIVIL": "Civil Engineering",
    "MECH": "Mechanical Engineering",
}


def initialize_departments():
    existing = {code.upper() for code in db.session.scalars(select(Department.code))}
    missing = [Department(code=code, name=name) for code, name in DEFAULT_DEPARTMENTS.items() if code not in existing]
    db.session.add_all(missing)
    return len(missing)


@academic.command("initialize-departments")
def initialize_department_command():
    """Create missing standard departments and retain existing department records."""
    begin_write()
    try:
        added = initialize_departments()
        if added:
            record_event("departments_initialized", f"created:{added}")
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise click.ClickException("The catalog changed during initialization. Run the command again.") from None
    click.echo(f"Created {added} institutional departments.")


@admin.post("/explorer/initialize")
@protected("academic", fresh=True)
def initialize():
    begin_write()
    actor = lock_actor("academic")
    try:
        added = initialize_departments()
        if added:
            commit_change("departments_initialized", f"created:{added}", actor)
    except IntegrityError:
        db.session.rollback()
        abort(409, "The department catalog changed. Try again.")
    return changed("departments", f"Created {added} institutional departments.",
                   fallback=url_for("admin.explorer"))


@admin.route("/explorer/reconcile/<int:department_id>", methods=["GET", "POST"])
@protected("academic")
def reconcile(department_id):
    fields = [
        ("code", "Standard department", "select", list(DEFAULT_DEPARTMENTS.items()), False),
        ("confirm", "I verified that both codes represent the same department", "checkbox", (), False),
    ]
    if request.method == "GET":
        department = db.get_or_404(Department, department_id)
        return form(f"Reconcile {department.code}", fields)
    require_scope("academic", fresh=True)
    begin_write()
    actor = lock_actor("academic")
    department = db.first_or_404(select(Department).where(Department.id == department_id).with_for_update())
    code = request.form.get("code")
    if code not in DEFAULT_DEPARTMENTS or request.form.get("confirm") != "on":
        abort(422, "Select a standard department and confirm the reconciliation.")
    if db.session.get(DepartmentArchive, department.id):
        abort(409, "Activate the existing department before reconciling its code.")
    current = db.session.scalar(select(Department).where(Department.code == code).with_for_update())
    if current and current.id == department.id:
        return changed("departments", "This department already uses the selected code.")
    old_code = department.code
    try:
        if current:
            # A populated department needs an explicit institutional transfer, not a merge.
            for model in (ClassFolder, Account, DepartmentHod, StaffDepartmentSetup):
                if db.session.scalar(select(model.department_id).where(model.department_id == current.id).limit(1)):
                    abort(409, "The standard code belongs to a department with linked records. Review those records first.")
            current.code = f"ARCHIVED-{current.id}"
            if db.session.get(DepartmentArchive, current.id) is None:
                db.session.add(DepartmentArchive(department_id=current.id, archived_at=auth.utc_now()))
            db.session.flush()
        department.code = code
        commit_change("department_reconciled", f"department:{department.id}:{old_code}->{code}", actor)
    except IntegrityError:
        db.session.rollback()
        abort(409, "Department codes changed during reconciliation. Review them again.")
    return changed("departments", "The department code was reconciled. Linked records were retained.")


def explorer_nodes(trail):
    if not trail:
        return ()
    if not re.fullmatch(r"[1-9][0-9]{0,9}(?:/[1-9][0-9]{0,9}){0,4}", trail):
        abort(404)
    ids = [int(item) for item in trail.split("/")]
    if any(item > 2147483647 for item in ids):
        abort(404)
    nodes = tuple(db.get_or_404(model, key) for model, key in
                  zip((Department, AcademicYear, Semester, YearLevel, ClassFolder), ids))
    if len(nodes) >= 3 and nodes[2].academic_year_id != nodes[1].id:
        abort(404)
    if len(nodes) == 5 and (
        nodes[4].department_id, nodes[4].academic_year_id, nodes[4].year_level_id
    ) != (nodes[0].id, nodes[1].id, nodes[3].id):
        abort(404)
    return nodes


def node_name(node):
    if isinstance(node, Semester) and (parity := semester_parity(node.name)):
        label = f"{parity.title()} Semester"
        return label if node.name.casefold() == label.casefold() else f"{label} · {node.name}"
    return node.name


def browser_url(trail="", **params):
    return url_for("admin.explorer", trail=trail, view=request.args.get("view", "grid"),
                   archived=request.args.get("archived"), **params)


def folder_cards(nodes, archived):
    depth = len(nodes)
    classes = select(ClassFolder)
    if not archived:
        classes = classes.where(ClassFolder.archived_at.is_(None))
    if depth:
        classes = classes.where(ClassFolder.department_id == nodes[0].id)
    if depth >= 2:
        classes = classes.where(ClassFolder.academic_year_id == nodes[1].id)
    if depth == 4:
        classes = classes.where(ClassFolder.year_level_id == nodes[3].id)
    base = classes.subquery()
    if depth == 0:
        model = Department
        query = select(model)
        if not archived:
            query = query.where(~Department.id.in_(select(DepartmentArchive.department_id)))
        counts = select(base.c.department_id, func.count()).group_by(base.c.department_id)
        subtitle = lambda item: item.code
        noun = "class"
    elif depth == 1:
        model = AcademicYear
        query = select(model)
        if not archived:
            query = query.where(~AcademicYear.id.in_(select(AcademicYearArchive.academic_year_id)))
        counts = select(base.c.academic_year_id, func.count()).group_by(base.c.academic_year_id)
        subtitle = lambda item: f"{item.starts_on:%d %b %Y} – {item.ends_on:%d %b %Y}"
        noun = "class"
    elif depth == 2:
        model = Semester
        query = select(model).where(Semester.academic_year_id == nodes[1].id)
        if not archived:
            query = query.where(~Semester.id.in_(select(SemesterArchive.semester_id)))
        counts = select(Semester.id, func.count()).where(
            Semester.academic_year_id == nodes[1].id
        ).select_from(Semester).join(base, base.c.academic_year_id == Semester.academic_year_id).group_by(Semester.id)
        subtitle = lambda item: f"{item.starts_on:%d %b %Y} – {item.ends_on:%d %b %Y}"
        noun = "class"
    elif depth == 3:
        model = YearLevel
        query = select(model)
        counts = select(base.c.year_level_id, func.count()).group_by(base.c.year_level_id)
        subtitle = lambda item: "Year of study"
        noun = "class"
    else:
        model = ClassFolder
        query = classes
        counts = select(ClassEnrollment.class_folder_id, func.count(func.distinct(ClassEnrollment.student_id))).where(
            ClassEnrollment.class_folder_id.in_(select(base.c.id)), *enrollment_in_term(nodes[2]),
        ).group_by(ClassEnrollment.class_folder_id)
        subtitle = lambda item: f"Section {item.section.name}"
        noun = "student"
    totals = dict(db.session.execute(counts).all())
    term = request.args.get("q", "").strip()[:160].casefold()
    return [(item, node_name(item), subtitle(item), totals.get(item.id, 0), noun)
            for item in db.session.scalars(query.order_by(model.name, model.id))
            if not term or term in f"{node_name(item)} {subtitle(item)}".casefold()]


def enrollment_in_term(semester):
    return (ClassEnrollment.starts_on < semester.ends_on,
            or_(ClassEnrollment.ends_on.is_(None), ClassEnrollment.ends_on > semester.starts_on))


@admin.get("/explorer", defaults={"trail": ""})
@admin.get("/explorer/<path:trail>")
@protected("academic")
def explorer(trail):
    nodes = explorer_nodes(trail)
    view = request.args.get("view", "grid")
    if view not in {"grid", "list"}:
        abort(400)
    breadcrumbs = [(node_name(node), browser_url("/".join(str(item.id) for item in nodes[:index + 1])))
                   for index, node in enumerate(nodes)]
    context = dict(nodes=nodes, trail=trail, breadcrumbs=breadcrumbs, view=view,
                   archived=request.args.get("archived") == "1", defaults=DEFAULT_DEPARTMENTS,
                   browser_url=browser_url, current_date=today(), fresh=fresh_confirmation())
    if len(nodes) < 5:
        context["cards"] = folder_cards(nodes, context["archived"])
    else:
        term, folder = nodes[2], nodes[4]
        students = select(Student).where(select(ClassEnrollment.id).where(
            ClassEnrollment.student_id == Student.id, ClassEnrollment.class_folder_id == folder.id,
            *enrollment_in_term(term),
        ).exists())
        term_search = request.args.get("q", "").strip()[:160]
        if term_search:
            students = students.where(Student.name.icontains(term_search, autoescape=True)
                                      | Student.registration_number.icontains(term_search, autoescape=True))
        roster = db.paginate(students.order_by(Student.name, Student.id), per_page=30, max_per_page=30)
        statuses = dict(db.session.execute(select(Account.student_id, Account.active).where(
            Account.student_id.in_([student.id for student in roster.items])
        )).all())
        advisor = db.session.scalar(select(ClassAdvisorAssignment).where(
            ClassAdvisorAssignment.class_folder_id == folder.id, *advisor_in_term(term),
        ).order_by(ClassAdvisorAssignment.starts_on.desc(), ClassAdvisorAssignment.id.desc()).limit(1))
        context.update(roster=roster, statuses=statuses, advisor=advisor)
    if nodes:
        context["department_archived"] = db.session.get(DepartmentArchive, nodes[0].id) is not None
        context["hod"] = db.session.get(DepartmentHod, nodes[0].id)
    if len(nodes) > 1:
        context["year_archived"] = db.session.get(AcademicYearArchive, nodes[1].id) is not None
    if len(nodes) > 2:
        context["semester_archived"] = db.session.get(SemesterArchive, nodes[2].id) is not None
    return render_template("admin/explorer.html", **context)


def advisor_in_term(semester):
    return (ClassAdvisorAssignment.starts_on < semester.ends_on,
            or_(ClassAdvisorAssignment.ends_on.is_(None), ClassAdvisorAssignment.ends_on > semester.starts_on))


@admin.route("/explorer/students/<int:folder_id>/add", methods=["GET", "POST"])
@protected("academic")
def add_student(folder_id):
    context = {
        "description": "Add a student to this class using their verified register number and college email.",
        "submit_label": "Save student",
    }
    fields = [text_field("identifier", "Register number"), text_field("name", "Student name"),
              text_field("email", "Verified college email", "email"), text_field("starts_on", "Enrollment start", "date")]
    if request.method == "GET":
        folder = db.get_or_404(ClassFolder, folder_id)
        return form(f"Add student to {folder.name}", fields, {"starts_on": max(today(), folder.academic_year.starts_on)},
                    **context)
    require_scope("academic", fresh=True)
    begin_write()
    actor = lock_actor("academic")
    folder = db.get_or_404(ClassFolder, folder_id)
    try:
        code = auth.normalize_identifier(request.form.get("identifier", ""))
        if not code:
            raise ValueError("Enter a valid institutional register number.")
        add_roster_student(code, field(request.form.get("name", ""), 160),
                           verified_email(request.form.get("email", "")),
                           str(folder.id), date.fromisoformat(request.form["starts_on"]), None)
        commit_change("student_added", f"student:{code}:class:{folder.id}", actor)
    except (ValueError, IntegrityError) as error:
        db.session.rollback()
        return form(f"Add student to {folder.name}", fields, request.form, form_error(error), **context), 422
    return changed("students", "Student added to the class roster.")
