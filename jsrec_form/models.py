from .extensions import db


class Department(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(32), nullable=False, unique=True)
    name = db.Column(db.String(120), nullable=False)


class AcademicYear(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(32), nullable=False, unique=True)
    starts_on = db.Column(db.Date, nullable=False)
    ends_on = db.Column(db.Date, nullable=False)

    __table_args__ = (
        db.CheckConstraint("starts_on < ends_on", name="ck_academic_year_dates"),
    )


class YearLevel(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(32), nullable=False, unique=True)


class Section(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(32), nullable=False, unique=True)


class ClassFolder(db.Model):
    """A class and its virtual folder share the same identity."""

    id = db.Column(db.Integer, primary_key=True)
    academic_year_id = db.Column(
        db.ForeignKey("academic_year.id"), nullable=False, index=True
    )
    department_id = db.Column(
        db.ForeignKey("department.id"), nullable=False, index=True
    )
    year_level_id = db.Column(
        db.ForeignKey("year_level.id"), nullable=False, index=True
    )
    section_id = db.Column(db.ForeignKey("section.id"), nullable=False, index=True)
    name = db.Column(db.String(160), nullable=False)
    archived_at = db.Column(db.DateTime)

    academic_year = db.relationship(AcademicYear)
    department = db.relationship(Department)
    year_level = db.relationship(YearLevel)
    section = db.relationship(Section)

    __table_args__ = (
        db.UniqueConstraint(
            "academic_year_id", "department_id", "year_level_id", "section_id",
            name="uq_class_folder_coordinates",
        ),
        db.UniqueConstraint("id", "academic_year_id", name="uq_class_folder_id_year"),
    )


class Student(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    registration_number = db.Column(db.String(48), nullable=False, unique=True)
    name = db.Column(db.String(160), nullable=False, index=True)


class Faculty(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    staff_code = db.Column(db.String(48), nullable=False, unique=True)
    name = db.Column(db.String(160), nullable=False)


class DepartmentHod(db.Model):
    department_id = db.Column(db.ForeignKey("department.id"), primary_key=True)
    faculty_id = db.Column(db.ForeignKey("faculty.id"), nullable=False, index=True)

    faculty = db.relationship(Faculty)


class StudentAcademicYear(db.Model):
    """The shared student reference for both workspaces within an academic year."""

    student_id = db.Column(db.ForeignKey("student.id"), primary_key=True)
    academic_year_id = db.Column(
        db.ForeignKey("academic_year.id"), primary_key=True, index=True
    )

    student = db.relationship(Student, backref="academic_year_records")
    academic_year = db.relationship(AcademicYear)


class EffectiveAssignment:
    starts_on = db.Column(db.Date, nullable=False)
    ends_on = db.Column(db.Date)

    # Unique indexes permit multiple NULL entries for closed assignments.
    active_slot = db.Column(
        db.Integer,
        db.Computed("CASE WHEN ends_on IS NULL THEN 1 ELSE NULL END", persisted=True),
    )


class ClassEnrollment(EffectiveAssignment, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, nullable=False)
    academic_year_id = db.Column(db.Integer, nullable=False)
    class_folder_id = db.Column(db.Integer, nullable=False)

    student_year = db.relationship(StudentAcademicYear, backref="enrollments")
    class_folder = db.relationship(ClassFolder, backref="enrollments", viewonly=True)

    __table_args__ = (
        db.ForeignKeyConstraint(
            ["student_id", "academic_year_id"],
            ["student_academic_year.student_id", "student_academic_year.academic_year_id"],
            name="fk_class_enrollment_student_year",
        ),
        db.ForeignKeyConstraint(
            ["class_folder_id", "academic_year_id"],
            ["class_folder.id", "class_folder.academic_year_id"],
            name="fk_class_enrollment_folder_year",
        ),
        db.Index("ix_class_enrollment_folder_year", "class_folder_id", "academic_year_id"),
        db.UniqueConstraint(
            "student_id", "academic_year_id", "active_slot", name="uq_class_enrollment_active"
        ),
        db.UniqueConstraint(
            "student_id", "academic_year_id", "starts_on", name="uq_class_enrollment_start"
        ),
        db.CheckConstraint(
            "ends_on IS NULL OR starts_on < ends_on", name="ck_class_enrollment_dates"
        ),
    )


class ClassAdvisorAssignment(EffectiveAssignment, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    class_folder_id = db.Column(db.ForeignKey("class_folder.id"), nullable=False)
    advisor_id = db.Column(db.ForeignKey("faculty.id"), nullable=False, index=True)

    class_folder = db.relationship(ClassFolder, backref="advisor_assignments")
    advisor = db.relationship(Faculty, backref="advisor_assignments")

    __table_args__ = (
        db.UniqueConstraint("class_folder_id", "active_slot", name="uq_class_advisor_active"),
        db.UniqueConstraint("class_folder_id", "starts_on", name="uq_class_advisor_start"),
        db.CheckConstraint("ends_on IS NULL OR starts_on < ends_on", name="ck_class_advisor_dates"),
    )


class MentorGroup(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    academic_year_id = db.Column(
        db.ForeignKey("academic_year.id"), nullable=False, index=True
    )
    mentor_id = db.Column(db.ForeignKey("faculty.id"), nullable=False)
    name = db.Column(db.String(160), nullable=False)

    academic_year = db.relationship(AcademicYear)
    mentor = db.relationship(Faculty, backref="mentor_groups")

    __table_args__ = (
        db.UniqueConstraint("id", "academic_year_id", name="uq_mentor_group_id_year"),
        db.UniqueConstraint(
            "mentor_id", "academic_year_id", "name", name="uq_mentor_group_owner_year_name"
        ),
    )


class MentorAssignment(EffectiveAssignment, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, nullable=False)
    academic_year_id = db.Column(db.Integer, nullable=False)
    mentor_group_id = db.Column(db.Integer, nullable=False)

    student_year = db.relationship(StudentAcademicYear, backref="mentor_assignments")
    group = db.relationship(MentorGroup, backref="assignments", viewonly=True)

    __table_args__ = (
        db.ForeignKeyConstraint(
            ["student_id", "academic_year_id"],
            ["student_academic_year.student_id", "student_academic_year.academic_year_id"],
            name="fk_mentor_assignment_student_year",
        ),
        db.ForeignKeyConstraint(
            ["mentor_group_id", "academic_year_id"],
            ["mentor_group.id", "mentor_group.academic_year_id"],
            name="fk_mentor_assignment_group_year",
        ),
        db.Index("ix_mentor_assignment_group_year", "mentor_group_id", "academic_year_id"),
        db.UniqueConstraint(
            "student_id", "academic_year_id", "active_slot", name="uq_mentor_assignment_active"
        ),
        db.CheckConstraint(
            "ends_on IS NULL OR starts_on <= ends_on", name="ck_mentor_assignment_dates"
        ),
    )


class Semester(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    academic_year_id = db.Column(db.ForeignKey("academic_year.id"), nullable=False)
    name = db.Column(db.String(48), nullable=False)
    starts_on = db.Column(db.Date, nullable=False)
    ends_on = db.Column(db.Date, nullable=False)

    academic_year = db.relationship(AcademicYear)

    __table_args__ = (
        db.UniqueConstraint("id", "academic_year_id", name="uq_semester_id_year"),
        db.UniqueConstraint("academic_year_id", "name", name="uq_semester_year_name"),
        db.CheckConstraint("starts_on < ends_on", name="ck_semester_dates"),
    )


class SemesterNumber(db.Model):
    """The numbered semester for a year level in this academic period."""

    semester_id = db.Column(db.ForeignKey("semester.id"), primary_key=True)
    year_level_id = db.Column(db.ForeignKey("year_level.id"), primary_key=True, index=True)
    number = db.Column(db.Integer, nullable=False)

    __table_args__ = (db.CheckConstraint("number > 0", name="ck_semester_number_positive"),)


class SemesterSheet(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, nullable=False)
    academic_year_id = db.Column(db.Integer, nullable=False)
    semester_id = db.Column(db.Integer, nullable=False)
    download_enabled = db.Column(db.Boolean, nullable=False, server_default=db.false())

    student_year = db.relationship(StudentAcademicYear, backref="semester_sheets")
    semester = db.relationship(Semester, viewonly=True)

    __table_args__ = (
        db.ForeignKeyConstraint(
            ["student_id", "academic_year_id"],
            ["student_academic_year.student_id", "student_academic_year.academic_year_id"],
            name="fk_semester_sheet_student_year",
        ),
        db.ForeignKeyConstraint(
            ["semester_id", "academic_year_id"],
            ["semester.id", "semester.academic_year_id"],
            name="fk_semester_sheet_semester_year",
        ),
        db.Index("ix_semester_sheet_student_year", "student_id", "academic_year_id"),
        db.Index("ix_semester_sheet_semester_year", "semester_id", "academic_year_id"),
        db.UniqueConstraint("student_id", "semester_id", name="uq_semester_sheet_student_term"),
    )


class SemesterPdfEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    sheet_id = db.Column(db.ForeignKey("semester_sheet.id"), nullable=False, index=True)
    class_folder_id = db.Column(db.ForeignKey("class_folder.id"))
    advisor_id = db.Column(db.ForeignKey("faculty.id"))
    action = db.Column(db.String(12), nullable=False)
    occurred_at = db.Column(db.DateTime, nullable=False)

    sheet = db.relationship(SemesterSheet)
    advisor = db.relationship(Faculty)

    __table_args__ = (
        db.CheckConstraint(
            "(action IN ('enable', 'disable') AND advisor_id IS NOT NULL AND class_folder_id IS NOT NULL) OR "
            "(action = 'download' AND advisor_id IS NULL AND class_folder_id IS NULL)",
            name="ck_semester_pdf_event_action",
        ),
    )


class Application(db.Model):
    """One Leave or On-Duty row on a student's existing semester sheet."""

    KINDS = {"leave": "Leave", "od": "On-Duty (OD)"}
    STAGES = {
        "pending_mentor": "Pending Mentor Approval",
        "pending_advisor": "Pending Class Advisor Approval",
        "pending_hod": "Pending HOD Approval",
        "approved": "Approved",
        "rejected": "Rejected",
    }

    id = db.Column(db.Integer, primary_key=True)
    sheet_id = db.Column(db.ForeignKey("semester_sheet.id"), nullable=False)
    kind = db.Column(db.String(8), nullable=False)
    from_date = db.Column(db.Date, nullable=False)
    to_date = db.Column(db.Date, nullable=False)
    description = db.Column(db.String(500), nullable=False)
    mentor_informed = db.Column(db.Boolean, nullable=False)
    advisor_informed = db.Column(db.Boolean, nullable=False)
    submitted_at = db.Column(db.DateTime, nullable=False)
    status = db.Column(db.String(24), nullable=False, server_default="pending_mentor")
    mentor_id = db.Column(db.ForeignKey("faculty.id"), nullable=False, index=True)
    advisor_id = db.Column(db.ForeignKey("faculty.id"), nullable=False, index=True)
    class_folder_id = db.Column(
        db.ForeignKey("class_folder.id", name="fk_application_class_folder"), index=True
    )
    hod_id = db.Column(db.ForeignKey("faculty.id", name="fk_application_hod"), index=True)
    request_digest = db.Column(db.String(64), nullable=False)

    sheet = db.relationship(SemesterSheet, backref=db.backref("applications", order_by="Application.id"))
    mentor = db.relationship(Faculty, foreign_keys=[mentor_id])
    advisor = db.relationship(Faculty, foreign_keys=[advisor_id])
    hod = db.relationship(Faculty, foreign_keys=[hod_id])
    class_folder = db.relationship(ClassFolder)

    def decision_at(self, stage):
        return next((decision for decision in self.decisions if decision.stage == stage), None)

    __table_args__ = (
        db.UniqueConstraint("sheet_id", "request_digest", name="uq_application_sheet_request"),
        db.CheckConstraint("from_date <= to_date", name="ck_application_dates"),
        db.CheckConstraint("kind IN ('leave', 'od')", name="ck_application_kind"),
        db.CheckConstraint(
            "status IN ('pending_mentor', 'pending_advisor', 'pending_hod', 'approved', 'rejected')",
            name="ck_application_status",
        ),
    )


class HodAssignmentResolution(db.Model):
    """A previously unassigned application was claimed by its configured HOD."""

    application_id = db.Column(db.ForeignKey("application.id"), primary_key=True)
    department_id = db.Column(db.ForeignKey("department.id"), nullable=False)
    reviewer_id = db.Column(db.ForeignKey("faculty.id"), nullable=False)
    reason = db.Column(db.String(1000), nullable=False)
    resolved_at = db.Column(db.DateTime, nullable=False)

    application = db.relationship(Application, backref=db.backref("hod_resolution", uselist=False))
    reviewer = db.relationship(Faculty)

    __table_args__ = (
        db.CheckConstraint("LENGTH(TRIM(reason)) > 0", name="ck_hod_resolution_reason"),
    )


class SignatureVersion(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    reviewer_id = db.Column(db.ForeignKey("faculty.id"), nullable=False)
    storage_key = db.Column(db.String(32), nullable=False, unique=True)
    sha256 = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False)
    activated_at = db.Column(db.DateTime, nullable=False)
    active_slot = db.Column(db.Integer)

    __table_args__ = (
        db.UniqueConstraint("id", "reviewer_id", name="uq_signature_version_owner"),
        db.UniqueConstraint("reviewer_id", "active_slot", name="uq_signature_version_active"),
        db.CheckConstraint("active_slot IS NULL OR active_slot = 1", name="ck_signature_version_active"),
    )

    @property
    def is_active(self):
        return self.active_slot == 1


class ApprovalDecision(db.Model):
    """An append-only record of one review responsibility."""

    id = db.Column(db.Integer, primary_key=True)
    application_id = db.Column(db.ForeignKey("application.id"), nullable=False)
    stage = db.Column(db.String(8), nullable=False)
    reviewer_id = db.Column(db.ForeignKey("faculty.id"), nullable=False, index=True)
    signature_version_id = db.Column(db.Integer)
    decision = db.Column(db.String(8), nullable=False)
    previous_status = db.Column(db.String(24), nullable=False)
    resulting_status = db.Column(db.String(24), nullable=False)
    remarks = db.Column(db.String(1000))
    decided_at = db.Column(db.DateTime, nullable=False)

    application = db.relationship(Application, backref=db.backref("decisions", order_by="ApprovalDecision.id"))
    reviewer = db.relationship(Faculty)

    signature_version = db.relationship(SignatureVersion, viewonly=True)

    __table_args__ = (
        db.ForeignKeyConstraint(
            ["signature_version_id", "reviewer_id"], ["signature_version.id", "signature_version.reviewer_id"],
            name="fk_approval_decision_signature_owner",
        ),
        db.Index("ix_approval_decision_signature_owner", "signature_version_id", "reviewer_id"),
        db.CheckConstraint("decision = 'approve' OR signature_version_id IS NULL", name="ck_approval_decision_signature"),
        db.UniqueConstraint("application_id", "stage", name="uq_approval_decision_application_stage"),
        db.CheckConstraint("decision IN ('approve', 'reject')", name="ck_approval_decision_choice"),
        db.CheckConstraint(
            "decision <> 'reject' OR (resulting_status = 'rejected' "
            "AND remarks IS NOT NULL AND LENGTH(TRIM(remarks)) > 0)",
            name="ck_approval_decision_rejection",
        ),
        db.CheckConstraint(
            "(stage = 'mentor' AND previous_status = 'pending_mentor' "
            "AND (decision = 'reject' OR resulting_status = 'pending_advisor')) OR "
            "(stage = 'advisor' AND previous_status = 'pending_advisor' "
            "AND (decision = 'reject' OR resulting_status = 'pending_hod')) OR "
            "(stage = 'hod' AND previous_status = 'pending_hod' "
            "AND (decision = 'reject' OR resulting_status = 'approved'))",
            name="ck_approval_decision_transition",
        ),
    )


class Fine(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    application_id = db.Column(db.ForeignKey("application.id"), nullable=False)
    stage = db.Column(db.String(8), nullable=False)
    reviewer_id = db.Column(db.ForeignKey("faculty.id"), nullable=False, index=True)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    reason = db.Column(db.String(1000), nullable=False)
    assigned_at = db.Column(db.DateTime, nullable=False)
    status = db.Column(db.String(24), nullable=False, server_default="outstanding", index=True)

    application = db.relationship(Application, backref=db.backref("fines", order_by="Fine.id"))
    reviewer = db.relationship(Faculty)

    __table_args__ = (
        db.UniqueConstraint("application_id", "stage", name="uq_fine_application_stage"),
        db.CheckConstraint("stage IN ('mentor', 'advisor')", name="ck_fine_stage"),
        db.CheckConstraint("amount > 0", name="ck_fine_amount"),
        db.CheckConstraint("LENGTH(TRIM(reason)) > 0", name="ck_fine_reason"),
        db.CheckConstraint(
            "status IN ('outstanding', 'pending_verification', 'verified')", name="ck_fine_status"
        ),
    )

    @property
    def latest_declaration(self):
        return self.declarations[-1] if self.declarations else None


class PaymentDeclaration(db.Model):
    METHODS = {"cash": "Cash", "bank_transfer": "Bank transfer", "other": "Other offline method"}

    id = db.Column(db.Integer, primary_key=True)
    fine_id = db.Column(db.ForeignKey("fine.id"), nullable=False, index=True)
    method = db.Column(db.String(16), nullable=False)
    reference = db.Column(db.String(120))
    payment_date = db.Column(db.Date, nullable=False)
    remarks = db.Column(db.String(1000))
    recorded_at = db.Column(db.DateTime, nullable=False)

    fine = db.relationship(Fine, backref=db.backref("declarations", order_by="PaymentDeclaration.id"))

    __table_args__ = (
        db.CheckConstraint(
            "method IN ('cash', 'bank_transfer', 'other')", name="ck_payment_declaration_method"
        ),
        db.CheckConstraint(
            "method <> 'bank_transfer' OR (reference IS NOT NULL AND LENGTH(TRIM(reference)) > 0)",
            name="ck_payment_declaration_reference",
        ),
    )


class PaymentVerification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    declaration_id = db.Column(db.ForeignKey("payment_declaration.id"), nullable=False, unique=True)
    reviewer_id = db.Column(db.ForeignKey("faculty.id"), nullable=False, index=True)
    decision = db.Column(db.String(8), nullable=False)
    reason = db.Column(db.String(1000))
    decided_at = db.Column(db.DateTime, nullable=False)

    declaration = db.relationship(PaymentDeclaration, backref=db.backref("verification", uselist=False))
    reviewer = db.relationship(Faculty)

    __table_args__ = (
        db.CheckConstraint(
            "decision IN ('verified', 'rejected')", name="ck_payment_verification_decision"
        ),
        db.CheckConstraint(
            "decision <> 'rejected' OR (reason IS NOT NULL AND LENGTH(TRIM(reason)) > 0)",
            name="ck_payment_verification_reason",
        ),
    )


class Account(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    identifier = db.Column(db.String(48), nullable=False, unique=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(10), nullable=False)
    active = db.Column(db.Boolean, nullable=False, server_default=db.false())
    student_id = db.Column(db.ForeignKey("student.id"), unique=True)
    faculty_id = db.Column(db.ForeignKey("faculty.id"), unique=True)
    department_id = db.Column(db.ForeignKey("department.id"))
    mentor_enabled = db.Column(db.Boolean, nullable=False, server_default=db.false())

    __table_args__ = (
        db.CheckConstraint(
            "(role = 'student' AND student_id IS NOT NULL AND faculty_id IS NULL "
            "AND department_id IS NULL AND mentor_enabled = FALSE) OR "
            "(role = 'faculty' AND student_id IS NULL AND faculty_id IS NOT NULL) OR "
            "(role = 'hod' AND student_id IS NULL AND faculty_id IS NOT NULL "
            "AND department_id IS NOT NULL AND mentor_enabled = FALSE) OR "
            "(role = 'admin' AND student_id IS NULL AND faculty_id IS NULL "
            "AND department_id IS NULL AND mentor_enabled = FALSE)",
            name="ck_account_role_profile",
        ),
    )


class StaffDepartmentSetup(db.Model):
    account_id = db.Column(db.ForeignKey("account.id"), primary_key=True)
    department_id = db.Column(db.ForeignKey("department.id"), nullable=False)
    confirmed_at = db.Column(db.DateTime)

    department = db.relationship(Department)
    account = db.relationship(Account, backref=db.backref("department_setup", uselist=False))


class AccountSession(db.Model):
    token_digest = db.Column(db.String(64), primary_key=True)
    account_id = db.Column(db.ForeignKey("account.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    revoked_at = db.Column(db.DateTime)


class AuthThrottle(db.Model):
    key = db.Column(db.String(64), primary_key=True)
    bucket = db.Column(db.Integer, nullable=False)
    attempts = db.Column(db.Integer, nullable=False)


class AuthEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    account_id = db.Column(db.ForeignKey("account.id"), index=True)
    role = db.Column(db.String(10), nullable=False)
    action = db.Column(db.String(24), nullable=False)
    network_key = db.Column(db.String(64))
    occurred_at = db.Column(db.DateTime, nullable=False, index=True)
    account = db.relationship(Account)


class DemoAccount(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    identity_key = db.Column(db.String(24), nullable=False, unique=True)
    password_hash = db.Column(db.String(255), nullable=False)
    session_version = db.Column(db.String(32), nullable=False)


class StudentRegistration(db.Model):
    """Operator-verified college contact and its current invitation."""

    student_id = db.Column(db.ForeignKey("student.id"), primary_key=True)
    college_email = db.Column(db.String(254), nullable=False, unique=True)
    enrollment_id = db.Column(db.ForeignKey("class_enrollment.id"))
    invitation_digest = db.Column(db.String(64), unique=True)
    expires_at = db.Column(db.DateTime)
    consumed_at = db.Column(db.DateTime)
    revoked_at = db.Column(db.DateTime)

    student = db.relationship(Student)
    enrollment = db.relationship(ClassEnrollment)



class Administrator(db.Model):
    account_id = db.Column(db.ForeignKey("account.id"), primary_key=True)
    name = db.Column(db.String(160), nullable=False)
    scopes = db.Column(db.String(100), nullable=False)


class AdministrativeEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.ForeignKey("account.id"), index=True)
    action = db.Column(db.String(40), nullable=False)
    subject = db.Column(db.String(120), nullable=False)
    occurred_at = db.Column(db.DateTime, nullable=False, index=True)
    actor = db.relationship(Account)


class InstitutionalSetting(db.Model):
    key = db.Column(db.String(32), primary_key=True)
    value = db.Column(db.String(32), nullable=False)


class DepartmentArchive(db.Model):
    department_id = db.Column(db.ForeignKey("department.id"), primary_key=True)
    archived_at = db.Column(db.DateTime, nullable=False)


class AcademicYearArchive(db.Model):
    academic_year_id = db.Column(db.ForeignKey("academic_year.id"), primary_key=True)
    archived_at = db.Column(db.DateTime, nullable=False)


class SemesterArchive(db.Model):
    semester_id = db.Column(db.ForeignKey("semester.id"), primary_key=True)
    archived_at = db.Column(db.DateTime, nullable=False)


class RosterImportDraft(db.Model):
    from sqlalchemy.dialects.mysql import MEDIUMTEXT

    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.ForeignKey("account.id"), nullable=False, index=True)
    content = db.Column(db.Text().with_variant(MEDIUMTEXT(), "mysql"), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)



class AccountRecovery(db.Model):
    account_id = db.Column(db.ForeignKey("account.id"), primary_key=True)
    digest = db.Column(db.String(64), nullable=False, unique=True)
    expires_at = db.Column(db.DateTime, nullable=False)


class AccountContact(db.Model):
    account_id = db.Column(db.ForeignKey("account.id"), primary_key=True)
    phone = db.Column(db.String(32), nullable=False)


class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    account_id = db.Column(db.ForeignKey("account.id"), nullable=False)
    kind = db.Column(db.String(32), nullable=False)
    application_id = db.Column(db.ForeignKey("application.id"), index=True)
    stage = db.Column(db.String(10))
    created_at = db.Column(db.DateTime, nullable=False)
    read_at = db.Column(db.DateTime)

    __table_args__ = (db.Index("ix_notification_inbox", "account_id", "read_at", "id"),)
