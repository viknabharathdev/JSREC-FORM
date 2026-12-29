from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from threading import Event

import pytest
from flask_migrate import downgrade, upgrade
from PIL import Image
from pypdf import PdfReader
from sqlalchemy import delete, select, text
from sqlalchemy.exc import DBAPIError

from demo_clients import login, restore_demo_accounts

from jsrec_form.applications import COLLEGE_TIME
from jsrec_form.config import load_config
from jsrec_form.extensions import db
from jsrec_form.models import Application, Semester, SemesterNumber, SemesterPdfEvent, SemesterSheet, Student
from jsrec_form.semester_documents import (
    AcademicDetails, SemesterDocument, SemesterDocumentError, semester_folder,
)
from jsrec_form.semester_pdf import generate_semester_pdf
from test_approvals import build_app, decide, post, seeded, switch, unsigned_seeded, upload_signature


def sheet_id(app, register="DEMO-101"):
    with app.app_context():
        return db.session.scalar(
            select(SemesterSheet.id).join(Student, Student.id == SemesterSheet.student_id)
            .where(Student.registration_number == register)
        )


def pdf_url(identifier):
    return f"/workspace/semester-sheets/{identifier}/preview.pdf"


def read_pdf(client, identifier):
    with client.get(pdf_url(identifier)) as response:
        assert response.status_code == 200, response.data[:500]
        assert response.mimetype == "application/pdf"
        assert response.headers["Content-Disposition"] == f'inline; filename="semester-{identifier}-preview.pdf"'
        assert response.headers["Cache-Control"] == "private, no-store"
        return PdfReader(BytesIO(response.data))


def submit(client, kind, description, date=None):
    day = (date or datetime.now(COLLEGE_TIME).date()).isoformat()
    return post(client, f"/workspace/student/applications/{kind}", from_date=day, to_date=day,
                description=description, mentor_informed="yes", advisor_informed="yes")


def read_application(description):
    return db.session.scalar(select(Application).where(Application.description == description))


def test_empty_official_sheet_keeps_both_vector_pages_and_dynamic_fields(build_app):
    app = build_app()
    identifier = sheet_id(app)
    with app.app_context():
        sheet = db.session.get(SemesterSheet, identifier)
        folder = semester_folder(sheet)
        folder.department.name = "Biomedical Engineering"
        folder.academic_year.name = "2031–32"
        folder.year_level.name = "Third year"
        folder.section.name = "Section Delta"
        sheet.semester.name = "Spring term"
        sheet.student_year.student.name = "Zoë Núñez மாணவி"
        db.session.add(SemesterNumber(semester_id=sheet.semester_id, year_level_id=folder.year_level_id, number=6))
        db.session.commit()
    client = app.test_client()
    assert login(client).status_code == 303
    pdf = read_pdf(client, identifier)
    assert len(pdf.pages) == 2
    for page, heading in zip(pdf.pages, ("LEAVE DETAILS", "ON-DUTY DETAILS"), strict=True):
        values = page.extract_text()
        assert tuple(page.mediabox) == (0, 0, 612, 792)
        assert heading in values and "JAI SHRIRAM ENGINEERING COLLEGE" in values
        assert "Recognized by UGC" in values and len(page.images) == 1
        assert "COMPUTER SCIENCE" not in values and "2026" not in values and "III CSE B" not in values
        assert "BIOMEDICAL ENGINEERING" in values and "2031–32 (EVEN)" in values
        assert "Zoë Núñez" in values and "Semester 6" in values and "Section Delta" in values
        assert "NON-FINAL SYNTHETIC PREVIEW" in values
        assert "INCOMPLETE" not in values
        assert any(
            operator == b"BDC" and isinstance(operands[1], dict)
            and operands[1].get("/ActualText") == "Zoë Núñez மாணவி"
            for operands, operator in page.get_contents().operations
        )


def test_signed_rows_use_saved_images_and_actual_ist_dates(seeded, monkeypatch):
    app, client, leave_id, folder_id = seeded
    assert submit(client, "od", "Synthetic OD, conference").status_code == 303
    assert submit(client, "leave", "Synthetic rejected leave").status_code == 303
    with app.app_context():
        rejected_id = read_application("Synthetic rejected leave").id
    switch(client, "faculty")

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 2, 17, 21, 15, tzinfo=timezone.utc)

    monkeypatch.setattr("jsrec_form.approvals.datetime", FixedClock)
    assert decide(client, "mentor", leave_id).status_code == 303
    assert upload_signature(client, color="orange").status_code == 303
    assert decide(client, "advisor", leave_id).status_code == 303
    assert decide(client, "mentor", rejected_id).status_code == 303
    assert decide(client, "advisor", rejected_id, "reject", "Synthetic reason").status_code == 303
    switch(client, "hod")
    assert decide(client, "hod", leave_id).status_code == 303
    switch(client, "student")
    from jsrec_form.signatures import read_signature
    with app.app_context():
        source = db.session.get(Application, leave_id)
        assert source.decision_at("mentor").signature_version_id != source.decision_at("advisor").signature_version_id
        expected = [read_signature(item.signature_version) for item in source.decisions]
    pdf = read_pdf(client, sheet_id(app))
    assert len(pdf.pages) == 2
    leave, od = [page.extract_text() for page in pdf.pages]
    assert "Synthetic approval request" in leave and "Synthetic rejected leave" in leave
    assert "Synthetic OD, conference" not in leave and "Synthetic OD, conference" in od
    assert leave.count("18/02/2027") == 4  # three signed approvals, plus the rejected row's mentor
    assert "REJECTED" in leave and "INCOMPLETE - Pending mentor approval" in od
    assert "18/02/2027" not in od and len(pdf.pages[1].images) == 1

    def pixels(data):
        with Image.open(BytesIO(data)) as image:
            return image.convert("RGBA").tobytes()

    rendered = {im.image.convert("RGBA").tobytes() for im in pdf.pages[0].images if im.image.size == (120, 35)}
    assert rendered == {pixels(image) for image in expected}

    identifier = sheet_id(app)
    with app.app_context():
        semester_id = db.session.get(SemesterSheet, identifier).semester_id
    switch(client, "faculty")
    permissions = f"/workspace/classes/{folder_id}/pdf-permissions"
    assert b"Unfinished applications" in client.get(permissions).data
    assert post(client, permissions, semester=semester_id, sheet_id=identifier, action="enable",
                scope="selected", confirm="yes").status_code == 303
    switch(client, "student")
    download = client.get(f"/workspace/semester-sheets/{identifier}/download")
    assert download.status_code == 200
    assert download.headers["Cache-Control"] == "private, no-store"
    assert download.headers["Content-Disposition"] == f'attachment; filename="semester-{identifier}.pdf"'
    final_pdf = PdfReader(BytesIO(download.data))
    final_leave, final_od = (page.extract_text() for page in final_pdf.pages)
    assert all("NON-FINAL" not in page for page in (final_leave, final_od))
    assert final_leave.count("18/02/2027") == 4 and "Synthetic approval request" in final_leave
    assert "REJECTED" in final_leave and "INCOMPLETE - Pending mentor approval" in final_od
    final_rendered = {im.image.convert("RGBA").tobytes() for im in final_pdf.pages[0].images if im.image.size == (120, 35)}
    assert final_rendered == rendered


def test_advisor_pdf_permissions_are_scoped_audited_and_revocable(unsigned_seeded):
    app, client, _, folder_id = unsigned_seeded
    own, peer, other = [sheet_id(app, f"DEMO-{number}") for number in (101, 102, 103)]
    with app.app_context():
        sheet = db.session.get(SemesterSheet, own)
        semester_id = sheet.semester_id
        second = Semester(
            academic_year_id=sheet.academic_year_id, name="Second term",
            starts_on=sheet.semester.starts_on, ends_on=sheet.semester.ends_on,
        )
        db.session.add(second)
        db.session.flush()
        new_sheet = SemesterSheet(student_year=sheet.student_year, semester_id=second.id)
        db.session.add(new_sheet)
        db.session.commit()
        second_sheet = new_sheet.id
    manage = f"/workspace/classes/{folder_id}/pdf-permissions"
    download = f"/workspace/semester-sheets/{own}/download"
    options = dict(semester=semester_id, action="enable", scope="selected", confirm="yes")
    assert client.get(download).status_code == 404
    for role in ("student", "mentor", "hod"):
        switch(client, role)
        assert client.get(manage).status_code == 404
        assert post(client, manage, sheet_id=own, **options).status_code == 404

    switch(client, "faculty")
    assert post(client, manage, sheet_id=[own, other], **options).status_code == 404
    assert post(client, manage, sheet_id=[own, second_sheet], **options).status_code == 404
    assert post(client, manage, sheet_id=[own, peer], **{**options, "confirm": ""}).status_code == 303
    with app.app_context():
        assert db.session.get(SemesterSheet, own).download_enabled is False
    assert post(client, manage, sheet_id=[own, peer], **options).status_code == 303
    assert b"Enabled by Sam Rivera" in client.get(f"{manage}?semester={semester_id}").data
    assert client.get(download).status_code == 404
    switch(client, "student")
    assert b"Download semester PDF" in client.get("/workspace/student/semester").data
    assert client.get(f"/workspace/semester-sheets/{peer}/download").status_code == 404
    assert client.get(f"/workspace/semester-sheets/{second_sheet}/download").status_code == 404
    assert client.head(download).status_code == 200
    assert client.get(download).status_code == 200
    switch(client, "faculty")
    assert post(client, manage, **{**options, "action": "disable", "scope": "class"}).status_code == 303
    assert b"Disabled by Sam Rivera" in client.get(f"{manage}?semester={semester_id}").data
    switch(client, "student")
    assert client.get(download).status_code == 404
    with app.app_context():
        history = db.session.scalars(select(SemesterPdfEvent)
            .where(SemesterPdfEvent.sheet_id == own).order_by(SemesterPdfEvent.id)).all()
        assert [event.action for event in history] == ["enable", "download", "disable"]
        assert all(not db.session.get(SemesterSheet, sheet).download_enabled
                   for sheet in (own, peer, other, second_sheet))
        with pytest.raises(DBAPIError, match="history is append-only"):
            db.session.execute(delete(SemesterPdfEvent))
        db.session.rollback()
    assert app.test_cli_runner().invoke(args=["db", "downgrade", "0009"]).exit_code != 0


def test_revocation_is_rechecked_after_rendering_has_started(unsigned_seeded, monkeypatch):
    app, student, _, folder_id = unsigned_seeded
    advisor = app.test_client()
    switch(advisor, "faculty")
    own = sheet_id(app)
    with app.app_context():
        semester = db.session.get(SemesterSheet, own).semester_id
    manage = f"/workspace/classes/{folder_id}/pdf-permissions"
    options = dict(semester=semester, sheet_id=own, scope="selected", confirm="yes")
    assert post(advisor, manage, action="enable", **options).status_code == 303

    starting, released = Event(), Event()

    def render(document, **options):
        starting.set()
        assert released.wait(10)
        return generate_semester_pdf(document, **options)

    monkeypatch.setattr("jsrec_form.workspaces.generate_semester_pdf", render)
    with ThreadPoolExecutor(max_workers=1) as executor:
        request = executor.submit(student.get, f"/workspace/semester-sheets/{own}/download")
        try:
            assert starting.wait(10)
            assert post(advisor, manage, action="disable", **options).status_code == 303
        finally:
            released.set()
        assert request.result(timeout=10).status_code == 404
    with app.app_context():
        assert db.session.scalars(select(SemesterPdfEvent.action).order_by(SemesterPdfEvent.id)).all() == [
            "enable", "disable",
        ]


def test_separate_allowances_and_continuation_keep_all_rows(unsigned_seeded):
    app, client, _, _ = unsigned_seeded
    app.config["SEMESTER_TYPE_ALLOWANCES"] = {"leave": 8, "od": 7}
    today = datetime.now(COLLEGE_TIME).date()
    for kind, count in (("leave", 7), ("od", 7)):
        for i in range(count):
            assert submit(client, kind, f"Synthetic {kind} marker-{i:02d}", date=today).status_code == 303
    assert submit(client, "od", "OD limit exceeded").status_code == 422
    assert submit(client, "leave", "Leave limit exceeded").status_code == 422
    page = client.get("/workspace/student").data
    assert b"8 of 8 used" in page and b"7 of 7 used" in page
    pdf = read_pdf(client, sheet_id(app))
    assert len(pdf.pages) == 4
    leave, od, leave_more, od_more = [page.extract_text() for page in pdf.pages]
    assert "LEAVE DETAILS CONTINUATION 1" in leave_more and "ON-DUTY DETAILS CONTINUATION 1" in od_more
    assert "Synthetic leave marker-06" in leave_more and "Synthetic od marker-06" in od_more
    assert "Synthetic leave marker-06" not in leave and "Synthetic od marker-06" not in od
    assert "Synthetic approval request" in leave and "Synthetic approval request" not in leave_more
    assert all(remainder.count("NON-FINAL SYNTHETIC PREVIEW") >= 1 for remainder in (leave_more, od_more))
    for kind, joined in (("leave", leave + leave_more), ("od", od + od_more)):
        assert all(joined.count(f"Synthetic {kind} marker-{i:02d}") == 1 for i in range(7))
    serials = {line.split()[0] for line in leave_more.splitlines() if line.strip()}
    assert {"7", "8"} <= serials


def test_allowance_config_keeps_combined_default(monkeypatch):
    for name in ("JSREC_LEAVE_ALLOWANCE", "JSREC_OD_ALLOWANCE", "JSREC_SEMESTER_ALLOWANCE"):
        monkeypatch.delenv(name, raising=False)
    assert load_config()["SEMESTER_ALLOWANCE"] == 6 and load_config()["SEMESTER_TYPE_ALLOWANCES"] is None
    monkeypatch.setenv("JSREC_LEAVE_ALLOWANCE", "9")
    with pytest.raises(ValueError, match="Configure both"):
        load_config()
    monkeypatch.setenv("JSREC_OD_ALLOWANCE", "0")
    assert load_config()["SEMESTER_TYPE_ALLOWANCES"] == {"leave": 9, "od": 0}


def test_long_name_and_reason_referenced_without_losing_text(unsigned_seeded):
    app, client, identifier, _ = unsigned_seeded
    name = "W" * 150 + " López"
    reason = "Synthetic reason " + " ".join(f"extension-{i:02d}" for i in range(35))
    with app.app_context():
        application = db.session.get(Application, identifier)
        application.sheet.student_year.student.name = name
        application.description = reason
        db.session.commit()
    pdf = read_pdf(client, sheet_id(app))
    assert len(pdf.pages) == 3
    sheet, _, appendix = [page.extract_text() for page in pdf.pages]
    assert "Full reason on page 3" in sheet and "See page 3 for full text" in sheet
    compressed = "".join(appendix.split())
    assert "".join(name.split()) in compressed
    assert "".join(reason.split()) in compressed


def test_legacy_approval_appears_unsigned_without_signature_image(unsigned_seeded):
    app, client, identifier, _ = unsigned_seeded
    with app.app_context():
        downgrade(revision="0005")
        db.session.execute(text("""
            INSERT INTO approval_decision
                (application_id, stage, reviewer_id, decision, previous_status, resulting_status, decided_at)
            SELECT id, 'mentor', mentor_id, 'approve', 'pending_mentor', 'pending_advisor', submitted_at
            FROM application WHERE id = :identifier
        """), {"identifier": identifier})
        db.session.execute(text("UPDATE application SET status = 'pending_advisor' WHERE id = :identifier"),
                           {"identifier": identifier})
        db.session.commit()
        upgrade()
    restore_demo_accounts(app)
    assert login(client).status_code == 303
    pdf = read_pdf(client, sheet_id(app))
    assert "LEGACY UNSIGNED APPROVAL" in pdf.pages[0].extract_text()
    assert len(pdf.pages[0].images) == 1  # institutional logo only
    with app.app_context():
        app_record = db.session.get(Application, identifier)
        decision = app_record.decision_at("mentor")
        assert decision.signature_version_id is None and decision.decided_at == app_record.submitted_at
        date = decision.decided_at.replace(tzinfo=timezone.utc).astimezone(COLLEGE_TIME).strftime("%d/%m/%Y")
        assert date in pdf.pages[0].extract_text()


@pytest.mark.parametrize("corrupt", [False, True])
def test_missing_or_corrupted_signature_fails_closed(seeded, corrupt):
    app, client, identifier, _ = seeded
    switch(client, "faculty")
    assert decide(client, "mentor", identifier).status_code == 303
    with app.app_context():
        signature = db.session.get(Application, identifier).decision_at("mentor").signature_version
        private = Path(app.config["SIGNATURE_DIRECTORY"]) / f"{signature.storage_key}.png"
    if corrupt:
        private.write_bytes(b"invalid image")
    else:
        private.unlink()
    switch(client, "student")
    with client.get(pdf_url(sheet_id(app))) as response:
        assert response.status_code == 422 and response.mimetype == "text/html"
        assert b"could not be verified" in response.data and str(private).encode() not in response.data


def test_scoped_preview_never_returns_final_bytes(unsigned_seeded):
    app, client, identifier, _ = unsigned_seeded
    own, other = sheet_id(app), sheet_id(app, "DEMO-103")
    assert client.get(pdf_url(other)).status_code == 404
    assert client.get(f"/workspace/semester-sheets/{own}/download").status_code == 404
    assert "NON-FINAL" in PdfReader(BytesIO(
        client.get(pdf_url(own) + "?download=1&final=true").data
    )).pages[0].extract_text()
    switch(client, "mentor")
    assert client.get(pdf_url(own)).status_code == 404
    switch(client, "faculty")
    assert read_pdf(client, own) and read_pdf(client, other)  # advisor and mentor roster access
    switch(client, "hod")
    assert read_pdf(client, own)
    assert client.get(pdf_url(other)).status_code == 404
    with app.app_context():
        application = db.session.get(Application, identifier)
        application.class_folder_id = semester_folder(db.session.get(SemesterSheet, other)).id
        db.session.commit()
    assert client.get(pdf_url(own)).status_code == 404  # whole-document access would disclose another department
    app.config["DEMO_ENABLED"] = False
    assert client.get(pdf_url(other)).status_code == 404


def test_unsupported_text_fails_explicitly():
    details = AcademicDetails("DEMO-001", "Unsupported 😀", "Engineering", "2034–35",
                              "Second year", "B", "Semester 3", "ODD")
    with pytest.raises(SemesterDocumentError, match=r"unsupported by the embedded PDF fonts \(U\+1F600\)"):
        generate_semester_pdf(SemesterDocument(details, ()))
