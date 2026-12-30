from datetime import datetime, timezone
from decimal import Decimal
import re

from flask import Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy import func, null, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import contains_eager, joinedload, selectinload

from . import auth, demo, notifications
from .applications import SubmissionError, add_enrollment_sheets, college_today, current_sheet, display_ist, submit
from .approvals import (
    STAGE_LABELS, DecisionConflict, InvalidDecision, can_view_review, pending_reviews,
    record_decision, review_block, review_scope,
)
from .extensions import begin_write, db
from .fines import FineConflict, FineError, assign_fine, record_payment, stage_fine, unresolved_fine, verify_payment
from .institutional import policy, record_event
from .registration import verified_email
from .models import (
    Account, AccountContact, AcademicYear, Application, ApprovalDecision, ClassAdvisorAssignment, ClassEnrollment, ClassFolder, Department, DepartmentArchive,
    DepartmentHod, Faculty, Fine, HodAssignmentResolution,
    MentorAssignment, MentorGroup, Notification, PaymentDeclaration, Section, Semester, SemesterPdfEvent, SemesterSheet,
    SignatureVersion, Student, StudentAcademicYear, StudentRegistration, YearLevel,
)
from .semester_documents import (
    SemesterDocumentError, academic_details, begin_document_read, ordered_applications,
    semester_folder, snapshot_semester,
)
from .semester_pdf import generate_semester_pdf
from .signatures import (
    MAX_UPLOAD_BYTES, SignatureError, active_signature, normalize_signature, read_signature, replace_signature,
)


workspace = Blueprint("workspace", __name__, url_prefix="/workspace")


@workspace.before_request
def limit_signature_upload():
    if request.endpoint == "workspace.signature_settings" and request.method == "POST":
        request.max_content_length = MAX_UPLOAD_BYTES + 64 * 1024


@workspace.before_request
def load_identity():
    if auth.enabled():
        identity = auth.authenticated_identity()
    elif demo.enabled():
        identity = demo.authenticated_identity()
    else:
        abort(404)
    if identity is None:
        session.clear()
        if request.method in ("GET", "HEAD"):
            return redirect(url_for("pages.home"))
        abort(401)
    if identity.workspace == "admin" and request.endpoint not in {
        "workspace.index", "workspace.logout", "workspace.password_settings", "workspace.contact_settings",
        "workspace.notification_inbox", "workspace.notification_summary",
        "workspace.mark_notification", "workspace.mark_all_notifications",
    }:
        abort(404)
    g.identity = identity
    if request.method == "POST":
        auth.check_csrf()
    if g.get("staff_setup_required") and request.endpoint != "workspace.logout":
        if request.method in ("GET", "HEAD"):
            return redirect(url_for("pages.staff_department"))
        abort(403, "Confirm your institutional department before continuing.")
    policy("SEMESTER_ALLOWANCE")


@workspace.context_processor
def ui_context():
    return {
        "csrf": auth.csrf_token() if current_app.secret_key else None,
        "application_kinds": Application.KINDS, "application_stages": Application.STAGES,
        "display_ist": display_ist, "review_stages": STAGE_LABELS,
        "payment_methods": PaymentDeclaration.METHODS,
        "academic_details": academic_details, "ordered_applications": ordered_applications,
        "can_preview_semester": can_preview_semester,
        "faculty_navigation": faculty_navigation,
    }


@workspace.post("/logout")
def logout():
    if auth.enabled():
        auth.logout()
    session.clear()
    return redirect(url_for("pages.home"), code=303)


@workspace.get("/notifications")
def notification_inbox():
    if not auth.enabled():
        abort(404)
    unread_only = request.args.get("status") == "unread"
    query = notifications.owned_notices()
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    inbox = db.paginate(query.order_by(Notification.id.desc()), per_page=30, max_per_page=30, error_out=False)
    return render_template("workspace/notifications.html", inbox=inbox, unread_only=unread_only,
                           labels=notifications.LABELS, notice_link=notifications.notice_link)


@workspace.get("/notifications/summary")
def notification_summary():
    if not auth.enabled():
        abort(404)
    return {"account": g.auth_account_id, "unread": notifications.unread_count()}


@workspace.post("/notifications/<int:notice_id>")
def mark_notification(notice_id):
    if not auth.enabled():
        abort(404)
    action = request.form.get("action")
    if action not in {"read", "unread"}:
        abort(400)
    begin_write()
    notice = db.first_or_404(notifications.owned_notices().where(Notification.id == notice_id).with_for_update())
    notice.read_at = (notice.read_at or auth.utc_now()) if action == "read" else None
    db.session.commit()
    return redirect(url_for("workspace.notification_inbox"), code=303)


@workspace.post("/notifications/read-all")
def mark_all_notifications():
    if not auth.enabled():
        abort(404)
    begin_write()
    db.session.execute(update(Notification).where(
        Notification.account_id == g.auth_account_id, Notification.read_at.is_(None),
    ).values(read_at=auth.utc_now()))
    db.session.commit()
    return redirect(url_for("workspace.notification_inbox"), code=303)


@workspace.route("/account/password", methods=["GET", "POST"])
def password_settings():
    if not auth.enabled():
        abort(404)
    error, retry = None, None
    if request.method == "POST":
        password = request.form.get("replacement", "")
        if password != request.form.get("confirmation"):
            error = "The new password and confirmation must match."
        else:
            error, retry = auth.change_password(request.form.get("current", ""), password)
        if error is None:
            return result("workspace.password_settings", "Password changed. Other sessions were signed out.")
    if retry:
        return render_template("workspace/password.html", error=error), 429, {"Retry-After": str(retry)}
    return render_template("workspace/password.html", error=error), 422 if error else 200


def account_phone():
    if not g.get("auth_account_id"):
        return ""
    contact = db.session.get(AccountContact, g.auth_account_id)
    return contact.phone if contact else ""


@workspace.post("/account/contact")
def contact_settings():
    if not auth.enabled() or not g.get("auth_account_id"):
        abort(404)
    role = g.identity.workspace
    endpoint = "admin.profile" if role == "admin" else f"workspace.{role}_section"
    values = {} if role == "admin" else {"page": "profile"}
    number = request.form.get("phone", "").strip()
    if number and (not re.fullmatch(r"\+?[0-9][0-9 ()-]{3,30}[0-9]", number)
                   or not 5 <= sum(char.isdigit() for char in number) <= 20):
        return result(endpoint, "Enter a valid contact phone number.", "danger", **values)
    begin_write()
    account = auth.lock_session_account()
    contact = db.session.get(AccountContact, account.id, with_for_update=True)
    changed = number != (contact.phone if contact else "")
    if number and contact:
        contact.phone = number
    elif number:
        db.session.add(AccountContact(account_id=account.id, phone=number))
    elif contact:
        db.session.delete(contact)
    if changed:
        auth.audit("contact_updated", role, account.id, auth.network_key())
        notifications.for_account(account.id, "contact_changed")
    db.session.commit()
    return result(endpoint, "Contact details saved.", **values)


@workspace.get("/")
def index():
    return redirect(url_for("admin.dashboard" if g.identity.workspace == "admin" else f"workspace.{g.identity.workspace}"))


def require(role):
    if g.identity.workspace != role:
        abort(404)


def faculty_member():
    require("faculty")
    if "faculty_member" not in g:
        g.faculty_member = db.first_or_404(select(Faculty).where(Faculty.staff_code == g.identity.code))
    return g.faculty_member


def active(model, today=None):
    return (model.ends_on.is_(None), model.starts_on <= (today or college_today()))


def current_year(year):
    today = college_today()
    return year.starts_on <= today < year.ends_on and year.id != policy("PAUSED_YEAR")


def folder_query():
    if g.identity.workspace == "hod":
        if not g.identity.current_hod:
            abort(404)
        return select(ClassFolder).join(Department).where(Department.code == g.identity.code)
    faculty = faculty_member()
    return select(ClassFolder).join(ClassAdvisorAssignment).where(
        ClassAdvisorAssignment.advisor_id == faculty.id, *active(ClassAdvisorAssignment)
    )


def group_query():
    faculty = faculty_member()
    return select(MentorGroup).where(MentorGroup.mentor_id == faculty.id)


FILTERS = (
    ("academic_year_id", "Academic year", AcademicYear),
    ("department_id", "Department", Department),
    ("year_level_id", "Year", YearLevel),
    ("section_id", "Section", Section),
)


def filter_choices():
    return [
        (key, label, db.session.scalars(select(model).order_by(model.name)).all())
        for key, label, model in FILTERS
    ]


def filter_folders(query):
    for key, _, _ in FILTERS:
        value = request.args.get(key, type=int)
        if value is not None:
            query = query.where(getattr(ClassFolder, key) == value)
    return query


def search_students(query, field="q"):
    term = request.args.get(field, "").strip()[:160]
    if term:
        query = query.where(or_(
            Student.name.icontains(term, autoescape=True),
            Student.registration_number.icontains(term, autoescape=True),
        ))
    return query.order_by(Student.name, Student.id)


def folder_roster(folder):
    return select(StudentAcademicYear).join(Student).join(ClassEnrollment).where(
        ClassEnrollment.class_folder_id == folder.id, *active(ClassEnrollment)
    )


def group_roster(group):
    return select(StudentAcademicYear).join(Student).join(MentorAssignment).where(
        MentorAssignment.mentor_group_id == group.id, *active(MentorAssignment)
    )


def enrollment_count(query):
    return db.session.scalar(select(func.count()).select_from(query.subquery()))


def today_enrollment(record, today=None):
    today = today or college_today()
    return next((e for e in record.enrollments if e.ends_on is None and e.starts_on <= today), None)


def student_context():
    profile = db.first_or_404(select(Student).where(Student.registration_number == g.identity.code))
    today = college_today()
    records = sorted(profile.academic_year_records, key=lambda r: r.academic_year.starts_on, reverse=True)
    record = next((
        r for r in records if r.academic_year.starts_on <= today < r.academic_year.ends_on
        and r.academic_year_id != policy("PAUSED_YEAR")
    ), None)
    enrollment = today_enrollment(record, today) if record else None
    advisor = None
    mentor = None
    if enrollment:
        advisor = db.session.scalar(select(Faculty).join(ClassAdvisorAssignment).where(
            ClassAdvisorAssignment.class_folder_id == enrollment.class_folder_id,
            *active(ClassAdvisorAssignment, today),
        ))
    if record:
        mentor = db.session.scalar(select(Faculty).join(MentorGroup).join(MentorAssignment).where(
            MentorAssignment.student_id == record.student_id,
            MentorAssignment.academic_year_id == record.academic_year_id,
            *active(MentorAssignment, today),
        ))
    return dict(profile=profile, records=records, enrollment=enrollment, advisor=advisor,
                mentor=mentor, sheet=current_sheet(record, today))


def render_student(error=None, dialog=None, page="dashboard", error_field=None):
    context = student_context()
    sheet = context["sheet"]
    allowance = policy("SEMESTER_ALLOWANCE")
    history = sorted(
        (app for record in context["records"] for term in record.semester_sheets for app in term.applications),
        key=lambda app: (app.submitted_at, app.id), reverse=True,
    )
    counts = {kind: sum(app.kind == kind for app in history) for kind in Application.KINDS}
    counts.update({status: sum(app.status == status for app in history)
                   for status in ("approved", "rejected")})
    counts["pending"] = sum(app.status.startswith("pending_") for app in history)
    counts["total"] = len(history)
    fines = [fine for application in history for fine in application.fines]
    paid = sum((fine.amount for fine in fines if fine.status == "verified"), Decimal("0"))
    outstanding = sum((fine.amount for fine in fines if fine.status != "verified"), Decimal("0"))
    used = len(sheet.applications) if sheet else 0
    type_limits = current_app.config["SEMESTER_TYPE_ALLOWANCES"]
    allowance_by_kind = None
    if type_limits is not None and sheet is not None:
        allowance_by_kind = {
            kind: (limit, sum(item.kind == kind for item in sheet.applications))
            for kind, limit in type_limits.items()
        }
    available = bool(sheet and context["mentor"] and context["advisor"] and context["enrollment"]
                     and not context["enrollment"].class_folder.archived_at)
    return render_template(
        "workspace/student.html", **context, error=error, error_field=error_field, open_dialog=dialog,
        available=available, remaining=max(0, allowance - used), used=used, allowance=allowance,
        allowance_by_kind=allowance_by_kind, counts=counts, history=history,
        recent=history[:5], fines=fines, paid=paid, outstanding=outstanding, student_page=page,
    ), 422 if error else 200


@workspace.get("/student")
def student():
    require("student")
    return render_student()


@workspace.get("/student/<page>")
def student_section(page):
    require("student")
    if page not in ("apply", "applications", "payments", "semester", "profile"):
        abort(404)
    return render_student(page=page)


@workspace.post("/student/applications/<kind>")
def submit_application(kind):
    require("student")
    if kind not in Application.KINDS:
        abort(404)
    begin_write()
    context = student_context()
    sheet, enrollment = context["sheet"], context["enrollment"]
    mentor, advisor = context["mentor"], context["advisor"]
    if sheet is None or enrollment is None or enrollment.class_folder.archived_at:
        db.session.rollback()
        return render_student("An active semester sheet and class enrollment are required.", page="apply")
    if mentor is None or advisor is None:
        db.session.rollback()
        return render_student("A mentor and class advisor must be assigned before you can submit.", page="apply")
    try:
        application = submit(request.form, sheet, kind, enrollment, mentor, advisor,
                             policy("SEMESTER_ALLOWANCE"), current_app.config["SEMESTER_TYPE_ALLOWANCES"])
        notifications.for_reviewer(application, "mentor")
        db.session.commit()
    except SubmissionError as error:
        db.session.rollback()
        return render_student(str(error), kind, page="apply", error_field=error.field_name)
    except IntegrityError:
        db.session.rollback()
        return render_student("The submission conflicts with an existing record. Review your application history.", kind, page="apply")
    return result("workspace.student", "Application submitted.")


@workspace.get("/student/applications/<int:application_id>")
def application_detail(application_id):
    require("student")
    application = db.first_or_404(
        select(Application).join(SemesterSheet).join(Student, Student.id == SemesterSheet.student_id)
        .where(Application.id == application_id, Student.registration_number == g.identity.code)
    )
    return render_template("workspace/application.html", application=application)


def dashboard_folders():
    query = folder_query().where(ClassFolder.archived_at.is_(None))
    if g.identity.workspace == "faculty" and request.args.get("archive") == "1":
        query = folder_query().where(ClassFolder.archived_at.is_not(None))
    query = filter_folders(query)
    term = request.args.get("q", "").strip()[:160]
    if term:
        query = query.where(ClassFolder.name.icontains(term, autoescape=True))
    return db.session.scalars(query.options(
        joinedload(ClassFolder.academic_year), joinedload(ClassFolder.department),
        joinedload(ClassFolder.year_level), joinedload(ClassFolder.section),
    ).order_by(ClassFolder.name, ClassFolder.id)).all()


def dashboard_groups():
    return db.session.scalars(group_query().options(joinedload(MentorGroup.academic_year))
                              .order_by(MentorGroup.name, MentorGroup.id)).all()


def roster_entries(items, owner_column, assignment):
    if not items:
        return []
    counts = dict(db.session.execute(select(owner_column, func.count()).where(
        owner_column.in_([item.id for item in items]), *active(assignment),
    ).group_by(owner_column)).all())
    return [(item, counts.get(item.id, 0)) for item in items]


def record_page(query):
    page = request.args.get("page_num", 1, type=int)
    if not 1 <= page <= 2147483647:
        abort(404)
    size = 30
    rows = db.session.execute(search_students(query).order_by(StudentAcademicYear.academic_year_id)
                              .limit(size + 1).offset((page - 1) * size)).all()
    return {"records": rows[:size], "directory_page": page, "has_next": len(rows) > size}


def faculty_navigation():
    if "faculty_navigation" not in g:
        member = faculty_member()
        responsibilities = {
            "advisor": bool(g.identity.advisor_department or db.session.scalar(folder_query().limit(1))),
            "mentor": bool(g.identity.mentor or db.session.scalar(group_query().limit(1))),
        }
        stages = {
            stage: assigned or bool(
                db.session.scalar(can_view_review(review_scope(stage, member.id), stage).limit(1))
                or db.session.scalar(reviewer_fines(stage, member.id).limit(1))
            )
            for stage, assigned in responsibilities.items()
        }
        g.faculty_navigation = responsibilities, stages
    return g.faculty_navigation


def faculty_folders(page):
    responsibilities, _ = faculty_navigation()
    stage = "advisor" if page == "classes" else "mentor"
    if not responsibilities[stage]:
        abort(404)
    member = faculty_member()
    pending = pending_reviews(review_scope("advisor", member.id), "advisor").subquery()
    advisor_counts = dict(db.session.execute(
        select(pending.c.class_folder_id, func.count()).group_by(pending.c.class_folder_id)
    ).all())
    return render_template(
        "workspace/faculty.html", page=page, filters=filter_choices(), advisor_counts=advisor_counts,
        folders=roster_entries(dashboard_folders(), ClassEnrollment.class_folder_id, ClassEnrollment)
        if page == "classes" else [],
        groups=roster_entries(dashboard_groups(), MentorAssignment.mentor_group_id, MentorAssignment)
        if page == "mentees" else [],
    )


@workspace.get("/faculty")
def faculty():
    member = faculty_member()
    if any(key in request.args for key in ("archive", "q", "view", *(item[0] for item in FILTERS))):
        return faculty_folders("classes")

    folders = dashboard_folders()
    groups = dashboard_groups()
    enrolled = select(ClassEnrollment.student_id).where(
        ClassEnrollment.class_folder_id.in_([folder.id for folder in folders]), *active(ClassEnrollment))
    mentored = select(MentorAssignment.student_id).where(
        MentorAssignment.mentor_group_id.in_([group.id for group in groups]), *active(MentorAssignment))
    student_total = db.session.scalar(select(func.count()).select_from(enrolled.union(mentored).subquery()))
    review_sets = {
        stage: can_view_review(review_scope(stage, member.id), stage) for stage in ("mentor", "advisor")
    }
    reviewed = review_sets["mentor"].with_only_columns(Application.id).union(
        review_sets["advisor"].with_only_columns(Application.id)
    )
    counts = dict(db.session.execute(
        select(Application.status, func.count()).where(Application.id.in_(reviewed)).group_by(Application.status)
    ).all())
    pending = {
        stage: enrollment_count(pending_reviews(review_scope(stage, member.id), stage))
        for stage in review_sets
    }
    activities = db.session.scalars(select(ApprovalDecision).options(joinedload(ApprovalDecision.application)).where(
        ApprovalDecision.reviewer_id == member.id, ApprovalDecision.stage.in_(("mentor", "advisor"))
    ).order_by(ApprovalDecision.decided_at.desc(), ApprovalDecision.id.desc()).limit(6)).all()
    return render_template(
        "workspace/faculty.html", page="dashboard", member=member, counts=counts,
        student_total=student_total, pending=pending, activities=activities,
        folders=roster_entries(folders[:4], ClassEnrollment.class_folder_id, ClassEnrollment),
        groups=roster_entries(groups[:4], MentorAssignment.mentor_group_id, MentorAssignment),
        payment_counts={stage: enrollment_count(
            reviewer_fines(stage, member.id).where(Fine.status == "pending_verification")
        ) for stage in review_sets},
    )


@workspace.get("/faculty/<page>")
def faculty_section(page):
    member = faculty_member()
    if page in ("classes", "mentees"):
        return faculty_folders(page)
    if page == "profile":
        return render_template("workspace/faculty.html", page=page, member=member)
    if page != "records":
        abort(404)
    folders = folder_query().where(ClassFolder.archived_at.is_(None)).with_only_columns(ClassFolder.id)
    enrolled = select(
        ClassEnrollment.student_id, ClassEnrollment.academic_year_id, ClassEnrollment.class_folder_id,
    ).where(ClassEnrollment.class_folder_id.in_(folders), *active(ClassEnrollment)).cte()
    has_enrollment = select(enrolled.c.student_id).where(
        enrolled.c.student_id == MentorAssignment.student_id,
        enrolled.c.academic_year_id == MentorAssignment.academic_year_id,
    ).exists()
    mentored = select(MentorAssignment.student_id, MentorAssignment.academic_year_id,
                      null(), MentorAssignment.mentor_group_id).where(
        MentorAssignment.mentor_group_id.in_(group_query().with_only_columns(MentorGroup.id)),
        *active(MentorAssignment), ~has_enrollment,
    )
    placements = select(enrolled, null().label("group_id")).union_all(mentored).subquery()
    query = select(StudentAcademicYear, ClassFolder, MentorGroup).join_from(
        StudentAcademicYear, placements,
        (StudentAcademicYear.student_id == placements.c.student_id)
        & (StudentAcademicYear.academic_year_id == placements.c.academic_year_id),
    ).outerjoin(ClassFolder, ClassFolder.id == placements.c.class_folder_id).outerjoin(
        MentorGroup, MentorGroup.id == placements.c.group_id
    ).join(Student, Student.id == StudentAcademicYear.student_id).options(
        contains_eager(StudentAcademicYear.student), joinedload(StudentAcademicYear.academic_year),
    )
    return render_template("workspace/faculty.html", page=page, **record_page(query))


@workspace.get("/hod")
def hod():
    reviewer = stage_reviewer("hod")
    department = db.first_or_404(select(Department).where(Department.code == g.identity.code))
    if any(key in request.args for key in ("q", "view", *(item[0] for item in FILTERS))):
        return hod_section("classes")
    folders = dashboard_folders() if g.identity.current_hod else []
    total_students = 0
    if g.identity.current_hod:
        roster = department_roster(department)
        total_students = db.session.scalar(roster.with_only_columns(func.count(func.distinct(ClassEnrollment.student_id))))
    reviews = can_view_review(review_scope("hod", reviewer.id, department.code), "hod")
    counts = dict(db.session.execute(
        reviews.with_only_columns(Application.status, func.count()).group_by(Application.status)
    ).all())
    recent = db.session.scalars(reviews.options(selectinload(Application.decisions))
        .where(Application.status.in_(("approved", "rejected")))
        .join(Application.decisions).where(ApprovalDecision.stage == "hod")
        .order_by(ApprovalDecision.decided_at.desc(), ApprovalDecision.id.desc()).limit(5)).all()
    return render_template(
        "workspace/overview.html", page="dashboard", department=department, counts=counts, recent=recent,
        folders=roster_entries(folders[:4], ClassEnrollment.class_folder_id, ClassEnrollment),
        total_students=total_students, total_classes=len(folders),
        unassigned=enrollment_count(unassigned_hod_reviews(department)) if configured_hod(department, reviewer) else 0,
    )


def department_roster(department):
    return select(StudentAcademicYear, ClassFolder).select_from(StudentAcademicYear).join(Student).join(
        ClassEnrollment, (ClassEnrollment.student_id == StudentAcademicYear.student_id)
        & (ClassEnrollment.academic_year_id == StudentAcademicYear.academic_year_id)
    ).join(ClassEnrollment.class_folder).where(
        ClassFolder.department_id == department.id, ClassFolder.archived_at.is_(None), *active(ClassEnrollment)
    )


def configured_hod(department, reviewer, lock=False):
    query = select(DepartmentHod).where(DepartmentHod.department_id == department.id)
    mapping = db.session.scalar(query.with_for_update() if lock else query)
    return mapping is not None and mapping.faculty_id == reviewer.id


def unassigned_hod_reviews(department):
    return pending_reviews(select(Application).join(Application.class_folder), "hod").where(
        ClassFolder.department_id == department.id, Application.hod_id.is_(None)
    )


@workspace.get("/hod/<page>")
def hod_section(page):
    reviewer = stage_reviewer("hod")
    if page != "profile" and not g.identity.current_hod:
        abort(404)
    department = db.first_or_404(select(Department).where(Department.code == g.identity.code))
    context = {"page": page, "department": department, "reviewer": reviewer}
    if page == "classes":
        context["folders"] = roster_entries(dashboard_folders(), ClassEnrollment.class_folder_id, ClassEnrollment)
        context["filters"] = [item for item in filter_choices() if item[0] != "department_id"]
    elif page == "students":
        query = filter_folders(department_roster(department)).options(
            contains_eager(StudentAcademicYear.student), joinedload(StudentAcademicYear.academic_year),
        )
        context.update(record_page(query))
        context["filters"] = [item for item in filter_choices() if item[0] != "department_id"]
    elif page == "faculty":
        folders = folder_query().where(ClassFolder.archived_at.is_(None)).with_only_columns(ClassFolder.id)
        context["advisors"] = db.session.scalars(select(ClassAdvisorAssignment).join(ClassAdvisorAssignment.class_folder)
            .where(ClassFolder.id.in_(folders), *active(ClassAdvisorAssignment)).order_by(ClassFolder.name)).all()
        roster = department_roster(department).with_only_columns(
            StudentAcademicYear.student_id, StudentAcademicYear.academic_year_id
        ).subquery()
        mentees = func.count(MentorAssignment.student_id)
        context["mentors"] = db.session.execute(select(Faculty, MentorGroup, mentees)
            .join_from(Faculty, MentorGroup, MentorGroup.mentor_id == Faculty.id)
            .join(MentorAssignment, MentorAssignment.mentor_group_id == MentorGroup.id)
            .join(roster, (roster.c.student_id == MentorAssignment.student_id)
                  & (roster.c.academic_year_id == MentorAssignment.academic_year_id))
            .where(*active(MentorAssignment)).group_by(Faculty.id, MentorGroup.id)
            .order_by(Faculty.name, MentorGroup.name)).all()
    elif page == "unassigned":
        if not configured_hod(department, reviewer):
            abort(404)
        context["applications"] = db.session.scalars(
            unassigned_hod_reviews(department).order_by(Application.submitted_at, Application.id)
        ).all()
        context["review_block"] = review_block
    elif page != "profile":
        abort(404)
    return render_template("workspace/overview.html", **context)


@workspace.post("/hod/unassigned/<int:application_id>")
def resolve_hod_assignment(application_id):
    begin_write()
    reviewer = stage_reviewer("hod")
    department = db.first_or_404(select(Department).where(Department.code == g.identity.code))
    if not configured_hod(department, reviewer, lock=True):
        abort(404)
    application = db.first_or_404(unassigned_hod_reviews(department)
        .where(Application.id == application_id).with_for_update())
    if (blocker := review_block(application, "hod")) is not None:
        abort(409, description=blocker)
    reason = request.form.get("reason", "").strip()
    if request.form.get("confirm") != "yes" or not reason or len(reason) > 1000:
        return result("workspace.hod_section", "Confirm the assignment and enter a reason of 1–1,000 characters.",
                      "danger", page="unassigned")
    application.hod_id = reviewer.id
    db.session.add(HodAssignmentResolution(
        application=application, department_id=department.id, reviewer=reviewer, reason=reason,
        resolved_at=datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0),
    ))
    notifications.for_reviewer(application, "hod")
    commit()
    return result("workspace.review_detail", "HOD assignment recorded. The application awaits your decision.",
                  stage="hod", application_id=application.id)


def form_name(field="name", limit=160):
    value = request.form.get(field, "").strip()
    if not value or len(value) > limit:
        raise ValueError(f"Enter {field.replace('_', ' ')} using 1–{limit} characters.")
    return value


def form_object(model, field):
    identifier = request.form.get(field, type=int)
    obj = db.session.get(model, identifier) if identifier is not None else None
    if obj is None:
        raise ValueError("Choose a valid academic option.")
    return obj


def commit():
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ValueError("That record already exists or conflicts with an active assignment.") from None


def result(endpoint, message, category="success", **values):
    flash(message, category)
    return redirect(url_for(endpoint, **values), code=303)


@workspace.post("/classes")
def create_folder():
    faculty = faculty_member()
    if not g.identity.advisor_department:
        abort(404)
    try:
        department = form_object(Department, "department_id")
        if department.code != g.identity.advisor_department:
            abort(404)
        if auth.enabled() and db.session.get(DepartmentArchive, department.id):
            raise ValueError("Choose an available department.")
        year = form_object(AcademicYear, "academic_year_id")
        if not current_year(year):
            raise ValueError("Choose the current academic year.")
        folder = ClassFolder(
            name=form_name(), department=department, academic_year=year,
            year_level=form_object(YearLevel, "year_level_id"), section=form_object(Section, "section_id"),
        )
        db.session.add(ClassAdvisorAssignment(class_folder=folder, advisor=faculty, starts_on=college_today()))
        commit()
    except ValueError as error:
        return result("workspace.faculty", str(error), "danger")
    return result("workspace.class_detail", "Class folder created.", folder_id=folder.id)


def scoped_folder(folder_id):
    query = folder_query().where(ClassFolder.id == folder_id)
    if g.identity.workspace == "hod":
        query = query.where(ClassFolder.archived_at.is_(None))
    return db.first_or_404(query)


@workspace.get("/classes/<int:folder_id>")
def class_detail(folder_id):
    folder = scoped_folder(folder_id)
    members = db.session.scalars(search_students(folder_roster(folder))).all()
    pending, statuses = [], {}
    advisor = db.session.scalar(select(ClassAdvisorAssignment).where(
        ClassAdvisorAssignment.class_folder_id == folder.id, *active(ClassAdvisorAssignment),
    ))
    if g.identity.workspace == "faculty":
        pending = db.session.scalars(pending_reviews(
            review_scope("advisor", faculty_member().id), "advisor"
        ).where(Application.class_folder_id == folder.id).order_by(Application.submitted_at, Application.id)).all()
        statuses = dict(db.session.execute(select(Account.student_id, Account.active).where(
            Account.student_id.in_([record.student_id for record in members])
        )).all())
    return render_template("workspace/directory.html", folder=folder, members=members, advisor_pending=pending,
                           class_advisor=advisor, statuses=statuses,
                           editable=g.identity.workspace == "faculty" and folder.archived_at is None
                           and current_year(folder.academic_year))


def class_semester_sheets(folder, semester, lock=False):
    query = select(SemesterSheet).where(
        SemesterSheet.semester_id == semester.id,
        select(ClassEnrollment.id).where(
            ClassEnrollment.class_folder_id == folder.id,
            ClassEnrollment.student_id == SemesterSheet.student_id,
            ClassEnrollment.academic_year_id == SemesterSheet.academic_year_id,
            ClassEnrollment.starts_on < semester.ends_on,
            or_(ClassEnrollment.ends_on.is_(None), ClassEnrollment.ends_on > semester.starts_on),
        ).exists(),
    ).order_by(SemesterSheet.id)
    if lock:
        query = query.with_for_update()
    return [sheet for sheet in db.session.scalars(query) if semester_folder(sheet) == folder]


def sheet_warnings(sheet):
    warnings = []
    if any(app.status.startswith("pending_") for app in sheet.applications):
        warnings.append("Unfinished applications")
    if any(fine.status != "verified" for app in sheet.applications for fine in app.fines):
        warnings.append("Unresolved fines")
    for app in sheet.applications:
        stages = STAGE_LABELS if app.status == "approved" else [
            decision.stage for decision in app.decisions if decision.decision == "approve"
        ]
        for stage in stages:
            decision = app.decision_at(stage)
            if decision is None or decision.signature_version_id is None:
                return warnings + ["Missing signatures"]
            try:
                read_signature(decision.signature_version)
            except SignatureError:
                return warnings + ["Missing or unavailable signatures"]
    return warnings


@workspace.route("/classes/<int:folder_id>/pdf-permissions", methods=["GET", "POST"])
def pdf_permissions(folder_id):
    require("faculty")
    changing = request.method == "POST"
    if changing:
        begin_write()
    folder_query_for_advisor = folder_query().where(ClassFolder.id == folder_id)
    folder = db.first_or_404(folder_query_for_advisor.with_for_update() if changing else folder_query_for_advisor)
    terms = db.session.scalars(select(Semester).where(
        Semester.academic_year_id == folder.academic_year_id
    ).order_by(Semester.starts_on.desc(), Semester.id.desc())).all()
    if changing or "semester" in request.args:
        term_id = (request.form if changing else request.args).get("semester", type=int)
        term = next((value for value in terms if value.id == term_id), None)
        if term is None:
            abort(404)
    else:
        today = college_today()
        term = next((value for value in terms if value.starts_on <= today), terms[-1] if terms else None)

    sheets = class_semester_sheets(folder, term, lock=changing) if term else []
    if changing:
        form = request.form
        action, scope = form.get("action"), form.get("scope")
        if action not in ("enable", "disable") or scope not in ("selected", "class") or form.get("confirm") != "yes":
            return result("workspace.pdf_permissions", "Choose and confirm a permission change.", "danger",
                          folder_id=folder.id, semester=term.id)
        selected_ids = set(form.getlist("sheet_id"))
        scoped_sheets = {str(sheet.id): sheet for sheet in sheets}
        if not selected_ids <= scoped_sheets.keys():
            abort(404)
        selected = sheets if scope == "class" else [sheet for sheet in sheets if str(sheet.id) in selected_ids]
        if not selected:
            return result("workspace.pdf_permissions", "Select at least one student with a semester sheet.", "danger",
                          folder_id=folder.id, semester=term.id)
        advisor = faculty_member()
        enabled = action == "enable"
        now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
        changed_students = []
        for sheet in selected:
            if sheet.download_enabled == enabled:
                continue
            sheet.download_enabled = enabled
            db.session.add(SemesterPdfEvent(
                sheet_id=sheet.id, class_folder_id=folder.id, advisor_id=advisor.id, action=action, occurred_at=now,
            ))
            changed_students.append(sheet.student_id)
        notifications.for_pdf_students(changed_students, enabled)
        db.session.commit()
        message = (f"Download permission updated for {len(changed_students)} semester records."
                   if changed_students else "Permissions already match.")
        return result("workspace.pdf_permissions", message, folder_id=folder.id, semester=term.id)

    entries = sorted(sheets, key=lambda sheet: (sheet.student_year.student.name.casefold(), sheet.id))
    history = db.session.scalars(select(SemesterPdfEvent).where(
        SemesterPdfEvent.sheet_id.in_([sheet.id for sheet in sheets]),
        SemesterPdfEvent.class_folder_id == folder.id,
    ).order_by(SemesterPdfEvent.id.desc())).all()
    return render_template("workspace/pdf_permissions.html", folder=folder, terms=terms, term=term,
                           entries=[(sheet, sheet_warnings(sheet)) for sheet in entries], history=history)


@workspace.post("/classes/<int:folder_id>")
def edit_folder(folder_id):
    require("faculty")
    begin_write()
    folder = scoped_folder(folder_id)
    if folder.archived_at is not None:
        abort(404)
    action = request.form.get("action")
    try:
        if action == "rename":
            folder.name = form_name()
        elif action == "archive":
            folder.archived_at = datetime.now(timezone.utc).replace(tzinfo=None)
        elif action in {"enroll", "create_student"}:
            if not current_year(folder.academic_year):
                raise ValueError("Enrollment requires the current academic year.")
            enroll_student(folder, action == "create_student")
        else:
            abort(400)
        commit()
    except ValueError as error:
        db.session.rollback()
        return result("workspace.class_detail", str(error), "danger", folder_id=folder_id)
    return result("workspace.class_detail", "Class folder updated.", folder_id=folder_id)


def enroll_student(folder, create):
    db.session.execute(select(AcademicYear.id).where(
        AcademicYear.id == folder.academic_year_id
    ).with_for_update())
    registration = form_name("registration_number", 48).upper()
    profile = db.session.scalar(select(Student).where(Student.registration_number == registration))
    if create:
        if demo.enabled() and (not registration.startswith("DEMO-") or len(registration) <= 5):
            raise ValueError("Use a synthetic register number starting with DEMO-.")
        if auth.enabled() and auth.normalize_identifier(registration) is None:
            raise ValueError("Enter a valid institutional register number.")
        if profile:
            raise ValueError("That register number already exists. Use Add existing student.")
        profile = Student(registration_number=registration, name=form_name("student_name"))
        db.session.add(profile)
        if auth.enabled() and request.form.get("email", "").strip():
            db.session.add(StudentRegistration(student=profile, college_email=verified_email(request.form["email"])))
    elif profile is None:
        raise ValueError("No eligible student was found for that register number.")

    record = next((r for r in profile.academic_year_records
                   if r.academic_year_id == folder.academic_year_id), None)
    if record is None:
        record = StudentAcademicYear(student=profile, academic_year=folder.academic_year)
    elif record.enrollments:
        raise ValueError("This student already has enrollment history for this year. Transfers are handled separately.")
    starts_on = college_today()
    db.session.add(ClassEnrollment(student_year=record, class_folder_id=folder.id, starts_on=starts_on))
    add_enrollment_sheets(record, folder.academic_year_id, starts_on)


@workspace.post("/groups")
def create_group():
    faculty = faculty_member()
    if not g.identity.mentor:
        abort(404)
    try:
        year = form_object(AcademicYear, "academic_year_id")
        if not current_year(year):
            raise ValueError("Choose the current academic year.")
        group = MentorGroup(name=form_name(), academic_year=year, mentor=faculty)
        db.session.add(group)
        commit()
    except ValueError as error:
        return result("workspace.faculty", str(error), "danger")
    return result("workspace.group_detail", "Mentor group created.", group_id=group.id)


def candidates(group):
    assigned = select(MentorAssignment.student_id).where(
        MentorAssignment.academic_year_id == group.academic_year_id, MentorAssignment.ends_on.is_(None)
    )
    return select(StudentAcademicYear).join(Student).join(ClassEnrollment).join(ClassFolder).where(
        StudentAcademicYear.academic_year_id == group.academic_year_id,
        ClassFolder.archived_at.is_(None), *active(ClassEnrollment),
        ~ClassFolder.department_id.in_(select(DepartmentArchive.department_id)),
        StudentAcademicYear.student_id.not_in(assigned),
    )


def scoped_group(group_id):
    return db.first_or_404(group_query().where(MentorGroup.id == group_id))


@workspace.get("/groups/<int:group_id>")
def group_detail(group_id):
    group = scoped_group(group_id)
    picker = request.args.get("pick") == "1" and current_year(group.academic_year)
    eligible = []
    if picker and (demo.enabled() or g.identity.mentor):
        if demo.enabled():
            eligible = db.session.scalars(search_students(filter_folders(candidates(group)))).all()
        elif code := auth.normalize_identifier(request.args.get("q", "")):
            eligible = db.session.scalars(candidates(group).where(Student.registration_number == code)).all()
    query = group_roster(group)
    if any(request.args.get(key) for key, _, _ in FILTERS):
        enrollment = select(ClassEnrollment.id).join(ClassFolder).where(
            ClassEnrollment.student_id == StudentAcademicYear.student_id,
            ClassEnrollment.academic_year_id == StudentAcademicYear.academic_year_id, *active(ClassEnrollment),
        )
        query = query.where(filter_folders(enrollment).exists())
    members = db.session.scalars(search_students(query, "member_q")).all()
    return render_template(
        "workspace/directory.html", group=group, members=members, picker=picker, eligible=eligible,
        filters=filter_choices(), editable=current_year(group.academic_year), current_enrollment=today_enrollment,
        can_add=demo.enabled() or g.identity.mentor, demo_picker=demo.enabled(),
    )


@workspace.post("/groups/<int:group_id>")
def edit_group(group_id):
    begin_write()
    group = scoped_group(group_id)
    if not current_year(group.academic_year):
        abort(404)
    action = request.form.get("action")
    try:
        if action == "add":
            if demo.enabled():
                identifiers = {int(item) for item in request.form.getlist("students")}
                if not identifiers:
                    raise ValueError("Select at least one student.")
                records = db.session.scalars(candidates(group).where(
                    StudentAcademicYear.student_id.in_(identifiers)
                )).all()
                if len(records) != len(identifiers):
                    raise ValueError("One or more students are already assigned or outside this academic year.")
            else:
                if not auth.lock_session_account().mentor_enabled:
                    abort(403)
                code = auth.normalize_identifier(request.form.get("register_number", ""))
                key = db.session.scalar(select(Student.id).where(
                    Student.registration_number == code,
                ).with_for_update()) if code else None
                record = db.session.scalar(candidates(group).where(Student.id == key)) if key else None
                if record is None:
                    raise ValueError("No eligible student matches that register number.")
                records = [record]
                record_event("mentee_enrolled", f"student:{record.student_id}:group:{group.id}", g.auth_account_id)
            starts_on = college_today()
            db.session.add_all([
                MentorAssignment(student_year=record, mentor_group_id=group.id, starts_on=starts_on)
                for record in records
            ])
        elif action == "remove":
            assignment = db.first_or_404(select(MentorAssignment).where(
                MentorAssignment.mentor_group_id == group.id,
                MentorAssignment.student_id == request.form.get("student_id", type=int),
                *active(MentorAssignment),
            ))
            assignment.ends_on = college_today()
            if auth.enabled():
                record_event("mentee_removed", f"student:{assignment.student_id}:group:{group.id}", g.auth_account_id)
        else:
            abort(400)
        commit()
    except ValueError as error:
        db.session.rollback()
        return result("workspace.group_detail", str(error), "danger", group_id=group_id)
    return result("workspace.group_detail", "Mentor assignments updated.", group_id=group_id)


@workspace.get("/classes/<int:folder_id>/students/<int:student_id>")
def class_student(folder_id, student_id):
    folder = scoped_folder(folder_id)
    record = db.first_or_404(folder_roster(folder).where(StudentAcademicYear.student_id == student_id))
    return render_template(
        "workspace/record.html", folder=folder, record=record,
        department_scope=folder.department_id if g.identity.workspace == "hod" else None,
    )


@workspace.get("/groups/<int:group_id>/students/<int:student_id>")
def group_student(group_id, student_id):
    group = scoped_group(group_id)
    record = db.first_or_404(group_roster(group).where(StudentAcademicYear.student_id == student_id))
    return render_template("workspace/record.html", group=group, record=record)


def stage_reviewer(stage):
    if stage in ("mentor", "advisor"):
        return faculty_member()
    if stage != "hod":
        abort(404)
    require("hod")
    return db.first_or_404(select(Faculty).where(Faculty.staff_code == g.identity.hod_staff_code))


@workspace.get("/reviews/<stage>")
def review_inbox(stage):
    reviewer = stage_reviewer(stage)
    query = review_scope(stage, reviewer.id, g.identity.code)
    if stage != "hod" and not faculty_navigation()[1][stage]:
        abort(404)
    if "class_id" in request.args:
        if stage != "advisor":
            abort(404)
        folder = scoped_folder(request.args.get("class_id", type=int))
        query = query.where(Application.class_folder_id == folder.id)
    status = request.args.get("status", "pending")
    kind = request.args.get("kind", "")
    if status not in ("pending", "approved", "rejected") or kind not in ("", *Application.KINDS):
        abort(400)
    if status == "pending":
        query = pending_reviews(query, stage)
    else:
        query = query.where(Application.decisions.any(
            (ApprovalDecision.stage == stage)
            & (ApprovalDecision.decision == {"approved": "approve", "rejected": "reject"}[status])
        ))
    if kind:
        query = query.where(Application.kind == kind)
    query = query.join(Application.sheet).join(Student, Student.id == SemesterSheet.student_id)
    applications = db.session.scalars(search_students(query).order_by(
        Application.submitted_at.desc(), Application.id.desc()
    )).all()
    return render_template("workspace/review_inbox.html", applications=applications, stage=stage,
                           status=status, kind=kind)


def render_review(application, stage, query, error=None, fine_error=None):
    signature = active_signature(getattr(application, f"{stage}_id"))
    visible_rows = db.session.scalars(
        can_view_review(query, stage).where(Application.sheet_id == application.sheet_id)
        .order_by(Application.submitted_at, Application.id)
    ).all()
    return render_template(
        "workspace/review.html", application=application, stage=stage, visible_rows=visible_rows,
        blocker=review_block(application, stage), error=error, fine_error=fine_error,
        assigned_fine=stage_fine(application, stage), held=unresolved_fine(application, stage),
        signature=signature,
    )


@workspace.get("/reviews/<stage>/<int:application_id>")
def review_detail(stage, application_id):
    reviewer = stage_reviewer(stage)
    query = review_scope(stage, reviewer.id, g.identity.code)
    application = db.first_or_404(can_view_review(query, stage).where(Application.id == application_id))
    return render_review(application, stage, query)


@workspace.post("/reviews/<stage>/<int:application_id>")
def decide_application(stage, application_id):
    begin_write()
    reviewer = stage_reviewer(stage)
    query = review_scope(stage, reviewer.id, g.identity.code)
    application = db.first_or_404(query.where(Application.id == application_id).with_for_update())
    try:
        record_decision(application, stage, reviewer, request.form.get("decision", ""),
                        request.form.get("remarks", ""), request.form.get("signature_version_id", type=int))
        if application.status.startswith("pending_"):
            notifications.for_reviewer(application, application.status.removeprefix("pending_"))
            notifications.for_student(application, "stage_approved", stage)
        else:
            notifications.for_student(application, "application_" + application.status, stage)
        db.session.commit()
    except InvalidDecision as error:
        db.session.rollback()
        return render_review(application, stage, query, str(error)), 422
    except DecisionConflict as error:
        db.session.rollback()
        abort(409, description=str(error))
    except IntegrityError:
        db.session.rollback()
        abort(409, description="The decision conflicts with an existing review record.")
    return result("workspace.review_detail", "Decision recorded.", stage=stage, application_id=application_id)


@workspace.post("/reviews/<stage>/<int:application_id>/fine")
def create_fine(stage, application_id):
    if stage not in ("mentor", "advisor"):
        abort(404)
    begin_write()
    reviewer = stage_reviewer(stage)
    query = review_scope(stage, reviewer.id)
    application = db.first_or_404(query.where(Application.id == application_id).with_for_update())
    blocker = review_block(application, stage)
    if blocker:
        abort(409, description=blocker)
    try:
        assign_fine(application, stage, reviewer, request.form.get("amount", ""),
                    request.form.get("reason", ""), policy("FINE_MAX_AMOUNT"))
        notifications.for_student(application, "fine_assigned", stage)
        db.session.commit()
    except (FineConflict, IntegrityError):
        db.session.rollback()
        abort(409, description="A fine already exists for this approval stage.")
    except FineError as error:
        db.session.rollback()
        return render_review(application, stage, query, fine_error=str(error)), 422
    return result("workspace.review_detail", "Fine assigned. Approval is on hold.",
                  stage=stage, application_id=application_id)


def reviewer_fines(stage, reviewer_id):
    return select(Fine).where(Fine.stage == stage, Fine.reviewer_id == reviewer_id)


@workspace.get("/payments/<stage>")
def payment_inbox(stage):
    if stage not in ("mentor", "advisor"):
        abort(404)
    reviewer = stage_reviewer(stage)
    if not faculty_navigation()[1][stage]:
        abort(404)
    status = request.args.get("status", "pending_verification")
    if status not in ("pending_verification", "outstanding", "verified", "all"):
        abort(400)
    query = reviewer_fines(stage, reviewer.id)
    if "class_id" in request.args:
        if stage != "advisor":
            abort(404)
        folder = scoped_folder(request.args.get("class_id", type=int))
        query = query.where(Fine.application.has(class_folder_id=folder.id))
    if status != "all":
        query = query.where(Fine.status == status)
    fines = db.session.scalars(query.order_by(Fine.assigned_at, Fine.id)).all()
    return render_template("workspace/payment_inbox.html", fines=fines, stage=stage, status=status)


def scoped_fine(query, fine_id):
    query = query.where(Fine.id == fine_id)
    if request.method == "POST":
        # All changes including approval take this parent lock first.
        application_id = db.first_or_404(query.with_only_columns(Fine.application_id))
        db.session.execute(select(Application.id).where(
            Application.id == application_id
        ).with_for_update()).scalar_one()
    return db.first_or_404(query)


@workspace.route("/student/fines/<int:fine_id>", methods=["GET", "POST"])
def student_fine(fine_id):
    require("student")
    if request.method == "POST":
        begin_write()
    fine = scoped_fine(
        select(Fine).join(Fine.application).join(Application.sheet)
        .join(Student, Student.id == SemesterSheet.student_id)
        .where(Student.registration_number == g.identity.code), fine_id,
    )
    if request.method == "GET":
        return render_template("workspace/payment.html", fine=fine, student_view=True)
    try:
        record_payment(fine, request.form.get("method", ""), request.form.get("reference", ""),
                       request.form.get("payment_date", ""), request.form.get("remarks", ""))
        notifications.for_reviewer(fine.application, fine.stage, "payment_recorded")
        db.session.commit()
    except (FineConflict, IntegrityError):
        db.session.rollback()
        abort(409, description="This fine is already paid or awaiting verification.")
    except FineError as error:
        db.session.rollback()
        return render_template("workspace/payment.html", fine=fine, student_view=True, error=str(error)), 422
    return result("workspace.student_fine", "Payment recorded. Awaiting verification.", fine_id=fine_id)


@workspace.route("/payments/<stage>/<int:fine_id>", methods=["GET", "POST"])
def reviewer_payment(stage, fine_id):
    if stage not in ("mentor", "advisor"):
        abort(404)
    if request.method == "POST":
        begin_write()
    reviewer = stage_reviewer(stage)
    fine = scoped_fine(reviewer_fines(stage, reviewer.id), fine_id)
    if request.method == "GET":
        return render_template("workspace/payment.html", fine=fine)
    try:
        verify_payment(fine, request.form.get("declaration_id", type=int), reviewer,
                       request.form.get("decision", ""), request.form.get("reason", ""))
        notifications.for_student(fine.application, "payment_" + request.form["decision"], stage)
        db.session.commit()
    except (FineConflict, IntegrityError):
        db.session.rollback()
        abort(409, description="This payment declaration is no longer awaiting verification.")
    except FineError as error:
        db.session.rollback()
        return render_template("workspace/payment.html", fine=fine, error=str(error)), 422
    return result("workspace.reviewer_payment", "Payment decision recorded.", stage=stage, fine_id=fine_id)


def signature_owner():
    return stage_reviewer("hod") if g.identity.workspace == "hod" else faculty_member()


def render_signature_settings(reviewer, error=None):
    versions = db.session.scalars(select(SignatureVersion).where(
        SignatureVersion.reviewer_id == reviewer.id
    ).order_by(SignatureVersion.id.desc())).all()
    return render_template("workspace/signature_settings.html", versions=versions, error=error)


@workspace.route("/signature-settings", methods=["GET", "POST"])
def signature_settings():
    if g.identity.workspace not in ("faculty", "hod"):
        abort(404)
    if request.method == "GET":
        return render_signature_settings(signature_owner())
    try:
        data = normalize_signature(request.files.get("signature"))
    except SignatureError as error:
        return render_signature_settings(signature_owner(), str(error)), 422
    begin_write()
    reviewer = signature_owner()
    try:
        replace_signature(reviewer.id, data)
    except (OSError, IntegrityError):
        db.session.rollback()
        abort(503, description="Signature storage is unavailable. Try again later.")
    return result("workspace.signature_settings", "Signature version activated.")


def signature_image(version):
    try:
        payload = read_signature(version)
    except SignatureError:
        abort(404)
    return Response(payload, mimetype="image/png", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "inline",
    })


@workspace.get("/signature-settings/<int:version_id>/image")
def own_signature_image(version_id):
    reviewer = signature_owner()
    version = db.first_or_404(select(SignatureVersion).where(
        SignatureVersion.id == version_id, SignatureVersion.reviewer_id == reviewer.id
    ))
    return signature_image(version)


def semester_roster_access(sheet):
    if g.identity.workspace == "student":
        return sheet.student_year.student.registration_number == g.identity.code
    if g.identity.workspace == "faculty":
        group_ids = group_query().with_only_columns(MentorGroup.id)
        if db.session.scalar(select(MentorAssignment.id).where(
            MentorAssignment.mentor_group_id.in_(group_ids),
            MentorAssignment.student_id == sheet.student_id,
            MentorAssignment.academic_year_id == sheet.academic_year_id,
            *active(MentorAssignment),
        ).limit(1)):
            return True
    elif g.identity.workspace != "hod" or not g.identity.current_hod:
        return False
    folder_ids = folder_query().with_only_columns(ClassFolder.id)
    if g.identity.workspace == "hod":
        folder_ids = folder_ids.where(ClassFolder.archived_at.is_(None))
    return db.session.scalar(select(ClassEnrollment.id).where(
        ClassEnrollment.class_folder_id.in_(folder_ids),
        ClassEnrollment.student_id == sheet.student_id,
        ClassEnrollment.academic_year_id == sheet.academic_year_id,
        *active(ClassEnrollment),
    ).limit(1)) is not None


def can_see_signed_record(application):
    if g.identity.workspace == "hod":
        folder = application.class_folder
        if not folder or folder.department.code != g.identity.code:
            return False
        reviewer = stage_reviewer("hod")
        if db.session.scalar(can_view_review(
            review_scope("hod", reviewer.id, g.identity.code), "hod"
        ).where(Application.id == application.id)):
            return True
    elif g.identity.workspace == "faculty":
        reviewer = faculty_member()
        if any(db.session.scalar(can_view_review(
            review_scope(stage, reviewer.id), stage
        ).where(Application.id == application.id)) for stage in ("mentor", "advisor")):
            return True
    return semester_roster_access(application.sheet)


def can_preview_semester(sheet):
    if demo.enabled() and not sheet.student_year.student.registration_number.startswith("DEMO-"):
        return False
    if not semester_roster_access(sheet):
        return False
    if g.identity.workspace == "hod":
        folder = semester_folder(sheet)
        if not folder or folder.department.code != g.identity.code:
            return False
        if any(not row.class_folder or row.class_folder.department_id != folder.department_id
               for row in sheet.applications):
            return False
    return True


@workspace.get("/semester-sheets/<int:sheet_id>/preview.pdf")
def semester_pdf_preview(sheet_id):
    begin_document_read()
    sheet = db.get_or_404(SemesterSheet, sheet_id)
    if not can_preview_semester(sheet):
        abort(404)
    try:
        document = snapshot_semester(sheet)
        db.session.rollback()  # Only verified plain data and image bytes cross the render boundary.
        pdf = generate_semester_pdf(document, preview=True, synthetic=demo.enabled())
    except SemesterDocumentError as error:
        db.session.rollback()
        return render_template("workspace/pdf_error.html", message=str(error)), 422
    return Response(pdf, mimetype="application/pdf", headers={
        "Content-Disposition": f'inline; filename="semester-{sheet_id}-preview.pdf"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "X-Robots-Tag": "noindex, nofollow",
    })


@workspace.get("/semester-sheets/<int:sheet_id>/download")
def download_semester_pdf(sheet_id):
    require("student")
    permitted = select(SemesterSheet).join(Student, Student.id == SemesterSheet.student_id).where(
        SemesterSheet.id == sheet_id, SemesterSheet.download_enabled.is_(True),
        Student.registration_number == g.identity.code,
    )
    headers = {
        "Content-Disposition": f'attachment; filename="semester-{sheet_id}.pdf"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "X-Robots-Tag": "noindex, nofollow",
    }
    begin_document_read()
    sheet = db.first_or_404(permitted)
    if request.method == "HEAD":
        return Response(mimetype="application/pdf", headers=headers)
    try:
        document = snapshot_semester(sheet)
        db.session.rollback()
        pdf = generate_semester_pdf(document, preview=False)
    except SemesterDocumentError as error:
        db.session.rollback()
        return render_template("workspace/pdf_error.html", message=str(error)), 422

    # Rendering can take time. Serialize the final permission check and audit with revocation.
    begin_write()
    db.first_or_404(permitted.with_for_update())
    db.session.add(SemesterPdfEvent(sheet_id=sheet_id, action="download",
                                  occurred_at=datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)))
    db.session.commit()
    return Response(pdf, mimetype="application/pdf", headers=headers)


@workspace.get("/applications/<int:application_id>/signatures/<stage>")
def recorded_signature_image(application_id, stage):
    entry = db.first_or_404(select(ApprovalDecision).where(
        ApprovalDecision.application_id == application_id, ApprovalDecision.stage == stage,
        ApprovalDecision.decision == "approve", ApprovalDecision.signature_version_id.is_not(None),
    ))
    if not can_see_signed_record(entry.application):
        abort(404)
    return signature_image(entry.signature_version)
