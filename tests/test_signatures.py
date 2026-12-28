from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Barrier

import pytest
from flask_migrate import downgrade, upgrade
from PIL import Image
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError

from demo_clients import login, restore_demo_accounts

from jsrec_form.applications import display_ist
from jsrec_form.extensions import db
from jsrec_form.models import Application, ApprovalDecision, Faculty, SemesterSheet, SignatureVersion, Student
from jsrec_form.signatures import MAX_UPLOAD_BYTES
from test_approvals import (
    build_app, decide, post, review_url, seeded, snapshot, switch, synthetic_signature,
    unsigned_seeded, upload_signature,
)
from test_fines import assign, current_fine, declare, verify


def image_url(application_id, stage):
    return f"/workspace/applications/{application_id}/signatures/{stage}"


def own_image(version_id):
    return f"/workspace/signature-settings/{version_id}/image"


def active_id(app, staff_code="DEMO-F1"):
    with app.app_context():
        return db.session.scalar(select(SignatureVersion.id).join(
            Faculty, Faculty.id == SignatureVersion.reviewer_id
        ).where(SignatureVersion.active_slot == 1, Faculty.staff_code == staff_code))


@pytest.mark.parametrize(("filename", "image_format"), [
    ("synthetic.png", "PNG"), ("synthetic.jpeg", "JPEG"), ("synthetic.webp", "WEBP"),
])
def test_upload_normalizes_and_keeps_private_storage(unsigned_seeded, filename, image_format):
    app, client, _, _ = unsigned_seeded
    assert post(client, "/workspace/signature-settings",
                signature=(synthetic_signature(), "student.png")).status_code == 404
    switch(client, "faculty")
    assert upload_signature(client, filename=filename, format=image_format).status_code == 303
    version_id = active_id(app)
    with client.get(own_image(version_id)) as preview:
        assert preview.status_code == 200 and preview.mimetype == "image/png"
        assert "no-store" in preview.headers["Cache-Control"]
        assert preview.headers["X-Content-Type-Options"] == "nosniff"
        payload = preview.data
    with Image.open(BytesIO(payload)) as image:
        assert image.format == "PNG" and image.size == (120, 35)
    with app.app_context():
        version = db.session.get(SignatureVersion, version_id)
        path = Path(app.config["SIGNATURE_DIRECTORY"], f"{version.storage_key}.png")
        assert path.read_bytes() == payload
        assert path.stat().st_mode & 0o777 == 0o600
        assert sha256(payload).hexdigest() == version.sha256
    assert b"Activated" in client.get("/workspace/signature-settings").data
    assert client.get(f"/static/signatures/{path.name}").status_code == 404
    assert client.get("/workspace/signature-settings/../image").status_code == 404
    assert client.get(f"/workspace/signature-settings/{path.name}/image").status_code == 404
    switch(client, "hod")
    assert client.get(own_image(version_id)).status_code == 404
    switch(client, "student")
    assert client.get(own_image(version_id)).status_code == 404


def test_invalid_uploads_sizes_dimensions_and_csrf(unsigned_seeded):
    app, client, _, _ = unsigned_seeded
    switch(client, "faculty")
    static_fake = [
        ("bad.svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>"),
        ("invalid.png", b"MZ executable data"), ("bad.jpg", synthetic_signature().read()),
        ("truncated.png", synthetic_signature().read()[:35]),
    ]
    wide = BytesIO()
    Image.new("RGBA", (2001, 12)).save(wide, "PNG")
    static_fake.append(("too-wide.png", wide.getvalue()))
    for name, content in static_fake:
        assert post(client, "/workspace/signature-settings", signature=(BytesIO(content), name)).status_code == 422
    with client.session_transaction() as session:
        token = session["demo_csrf"]
    # Pass a byte body so the Werkzeug test builder does not spool a temporary
    # WSGI input file for these intentionally oversized requests.
    boundary = "synthetic-signature-test"
    multipart = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="csrf"\r\n\r\n{token}\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="signature"; filename="large.png"\r\n'
        'Content-Type: image/png\r\n\r\n'
    ).encode()
    for extra, expected in ((1, 422), (100_000, 413)):
        response = client.post(
            "/workspace/signature-settings",
            data=multipart + b"z" * (MAX_UPLOAD_BYTES + extra) + f"\r\n--{boundary}--\r\n".encode(),
            content_type=f"multipart/form-data; boundary={boundary}",
        )
        assert response.status_code == expected
    assert client.post("/workspace/signature-settings", data={
        "signature": (synthetic_signature(), "synthetic.png"),
    }).status_code == 400
    assert active_id(app) is None
    assert not Path(app.config["SIGNATURE_DIRECTORY"]).exists()


def test_no_signature_blocks_approval_but_rejection_still_works(unsigned_seeded):
    app, client, identifier, _ = unsigned_seeded
    switch(client, "faculty")
    page = client.get(review_url("mentor", identifier)).data
    assert b"Upload an active signature" in page and b"Approve &amp; Sign" not in page
    response = decide(client, "mentor", identifier)
    assert response.status_code == 422 and b"Signature Settings" in response.data
    assert snapshot(app, identifier) == ("pending_mentor", [])
    assert decide(client, "mentor", identifier, "reject", "Synthetic rejection").status_code == 303
    with app.app_context():
        entry = db.session.scalar(select(ApprovalDecision))
        assert entry.signature_version_id is None
    assert client.get(image_url(identifier, "mentor")).status_code == 404


def test_signed_sequence_keeps_versions_and_immutable_times(seeded):
    app, client, identifier, folder_id = seeded
    switch(client, "faculty")
    mentor_id = active_id(app)
    with client.get(own_image(mentor_id)) as preview:
        original = preview.data
    prior = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    assert post(client, review_url("mentor", identifier), decision="approve", signature_version_id=active_id(app, "DEMO-H1")).status_code == 422
    assert decide(client, "mentor", identifier).status_code == 303
    assert upload_signature(client, "red").status_code == 303
    replacement_id = active_id(app)
    assert replacement_id != mentor_id
    assert post(client, review_url("advisor", identifier), decision="approve", signature_version_id=mentor_id).status_code == 422
    with client.get(own_image(mentor_id)) as preview:
        assert preview.data == original
    assert post(client, review_url("advisor", identifier), decision="approve",
                signature_version_id=replacement_id, decided_at="1900-01-01").status_code == 303

    switch(client, "hod-ece")
    assert client.get(image_url(identifier, "mentor")).status_code == 404
    switch(client, "hod")
    assert client.get(image_url(identifier, "mentor")).status_code == 200
    assert decide(client, "hod", identifier).status_code == 303
    with app.app_context():
        application = db.session.get(Application, identifier)
        mentor, advisor, hod = application.decisions
        assert len(application.sheet.applications) == 1
        assert mentor.reviewer_id == advisor.reviewer_id != hod.reviewer_id
        assert [item.signature_version_id for item in (mentor, advisor)] == [mentor_id, replacement_id]
        assert hod.signature_version.reviewer_id == application.hod_id
        assert all(prior <= row.decided_at <= datetime.now(timezone.utc).replace(tzinfo=None)
                   for row in application.decisions)
        timestamp = display_ist(mentor.decided_at, seconds=True)
        for statement in (
            update(ApprovalDecision).values(signature_version_id=replacement_id),
            update(ApprovalDecision).values(decided_at=prior - timedelta(days=1)),
            update(SignatureVersion).values(sha256="0" * 64),
            delete(SignatureVersion).where(SignatureVersion.id == mentor_id),
        ):
            with pytest.raises(DBAPIError):
                db.session.execute(statement)
            db.session.rollback()

    switch(client, "student")
    with client.get(image_url(identifier, "mentor")) as recorded:
        assert recorded.data == original
    assert client.get(own_image(mentor_id)).status_code == 404
    details = client.get(f"/workspace/student/applications/{identifier}").data
    assert timestamp.encode() in details and details.count(b">Signed</span>") == 3
    sheet = client.get("/workspace/student/semester").data
    assert b"Leave Details" in sheet and b"On-Duty Details" in sheet
    assert sheet.count(b'class="cell-signature"') == 3
    for stage in ("mentor", "advisor", "hod"):
        assert image_url(identifier, stage).encode() in sheet
    switch(client, "mentor")
    assert client.get(image_url(identifier, "mentor")).status_code == 404


def test_student_cannot_open_another_students_signed_record(seeded):
    app, client, _, _ = seeded
    signature_id = active_id(app)
    with app.app_context():
        template = db.session.scalar(select(Application))
        sheet = db.session.scalar(select(SemesterSheet).join(
            Student, Student.id == SemesterSheet.student_id
        ).where(Student.registration_number == "DEMO-103"))
        different = Application(
            sheet=sheet, kind="od", from_date=template.from_date, to_date=template.to_date,
            description="Synthetic second student", mentor_id=template.mentor_id, advisor_id=template.advisor_id,
            mentor_informed=True, advisor_informed=True, submitted_at=template.submitted_at,
            request_digest="synthetic-other-signature", status="pending_advisor",
        )
        db.session.add(ApprovalDecision(
            application=different, stage="mentor", reviewer_id=template.mentor_id, decision="approve",
            signature_version_id=signature_id, previous_status="pending_mentor",
            resulting_status="pending_advisor", decided_at=template.submitted_at,
        ))
        db.session.commit()
        different_id = different.id
    assert client.get(image_url(different_id, "mentor")).status_code == 404


def test_fine_and_payment_never_sign_and_rejected_row_keeps_earlier_signature(seeded):
    app, client, identifier, _ = seeded
    switch(client, "faculty")
    assert assign(client, identifier).status_code == 303
    assert decide(client, "mentor", identifier).status_code == 409
    fine_id, _ = current_fine(app, "mentor")
    switch(client, "student")
    assert b"Fine-related hold" in client.get(f"/workspace/student/applications/{identifier}").data
    assert declare(client, fine_id).status_code == 303
    switch(client, "faculty")
    _, declaration_id = current_fine(app, "mentor")
    assert verify(client, "mentor", fine_id, declaration_id).status_code == 303
    assert snapshot(app, identifier) == ("pending_mentor", [])
    assert client.get(image_url(identifier, "mentor")).status_code == 404
    assert decide(client, "mentor", identifier).status_code == 303
    assert decide(client, "advisor", identifier, "reject", "Synthetic rejection").status_code == 303
    switch(client, "student")
    sheet = client.get("/workspace/student/semester").data
    assert b">Rejected</span>" in sheet and sheet.count(b'class="cell-signature"') == 1
    assert client.get(image_url(identifier, "mentor")).status_code == 200
    assert client.get(image_url(identifier, "advisor")).status_code == 404
    with app.app_context():
        assert db.session.get(Application, identifier).decision_at("advisor").signature_version_id is None


def test_legacy_unsigned_approval_preserved_across_migration(unsigned_seeded):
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
        application = db.session.get(Application, identifier)
        record = application.decision_at("mentor")
        assert record.signature_version_id is None and record.decided_at == application.submitted_at
        with pytest.raises(DBAPIError):
            db.session.execute(update(ApprovalDecision).values(remarks="Edited legacy history"))
        db.session.rollback()
    restore_demo_accounts(app)
    assert login(client).status_code == 303
    assert b"Legacy unsigned approval" in client.get(f"/workspace/student/applications/{identifier}").data
    assert client.get(image_url(identifier, "mentor")).status_code == 404
    switch(client, "faculty")
    assert upload_signature(client).status_code == 303
    assert decide(client, "advisor", identifier).status_code == 303
    blocked = app.test_cli_runner().invoke(args=["db", "downgrade", "0005"])
    assert blocked.exit_code == 1
    with app.app_context():
        assert db.session.get(Application, identifier).decision_at("mentor").signature_version_id is None


def test_concurrent_signed_approvals_record_exactly_one_version(seeded):
    app, _, identifier, _ = seeded
    signature_id = active_id(app)
    barrier = Barrier(2)

    def approve(_index):
        client = app.test_client()
        assert login(client).status_code == 303
        switch(client, "faculty")
        barrier.wait(timeout=10)
        return post(client, review_url("mentor", identifier), decision="approve",
                    signature_version_id=signature_id).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(approve, range(2))) == [303, 409]
    with app.app_context():
        entry, = db.session.scalars(select(ApprovalDecision)).all()
        assert entry.signature_version_id == signature_id and entry.resulting_status == "pending_advisor"


def test_missing_or_modified_file_cannot_be_signed(seeded):
    app, client, identifier, _ = seeded
    switch(client, "faculty")
    signature_id = active_id(app)
    with app.app_context():
        key = db.session.get(SignatureVersion, signature_id).storage_key
        path = Path(app.config["SIGNATURE_DIRECTORY"], f"{key}.png")
    path.write_bytes(b"untrusted synthetic replacement")
    assert client.get(own_image(signature_id)).status_code == 404
    response = decide(client, "mentor", identifier)
    assert response.status_code == 422 and b"active image is unavailable" in response.data
    assert snapshot(app, identifier) == ("pending_mentor", [])
