from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal
from threading import Barrier

import pytest
from flask_migrate import downgrade, upgrade
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError

from demo_clients import login, restore_demo_accounts

from jsrec_form.applications import COLLEGE_TIME
from jsrec_form.extensions import db
from jsrec_form.models import Application, ApprovalDecision, Fine, PaymentDeclaration, PaymentVerification, SemesterSheet, Student
from test_approvals import build_app, decide, post, seeded, snapshot, switch, unsigned_seeded  # noqa: F401


def fine_path(fine_id):
    return f"/workspace/student/fines/{fine_id}"


def verification_path(stage, fine_id):
    return f"/workspace/payments/{stage}/{fine_id}"


def assign(client, app_id, stage="mentor", amount="125.50", reason="Synthetic sample fine"):
    return post(client, f"/workspace/reviews/{stage}/{app_id}/fine", amount=amount, reason=reason)


def current_fine(app, stage):
    with app.app_context():
        fine = db.session.scalar(select(Fine).where(Fine.stage == stage))
        latest = fine.latest_declaration
        return fine.id, latest.id if latest else None


def declare(client, fine_id, **overrides):
    fields = {
        "method": "bank_transfer", "reference": "SYNTHETIC-RECEIPT",
        "payment_date": datetime.now(COLLEGE_TIME).date().isoformat(), "remarks": "Synthetic payment",
    }
    return post(client, fine_path(fine_id), **{**fields, **overrides})


def verify(client, stage, fine_id, declaration_id, decision="verified", reason=""):
    return post(client, verification_path(stage, fine_id), declaration_id=declaration_id,
                decision=decision, reason=reason)


def test_sequential_independent_fines_and_hod_history(seeded):
    app, client, identifier, _ = seeded
    switch(client, "faculty")
    assert assign(client, identifier, "advisor").status_code == 409
    assert assign(client, identifier).status_code == 303
    assert assign(client, identifier).status_code == 409
    assert b"Approval is on hold" in client.get(f"/workspace/reviews/mentor/{identifier}").data
    assert decide(client, "mentor", identifier).status_code == 409
    mentor_fine, _ = current_fine(app, "mentor")

    switch(client, "student")
    assert "₹125.50".encode() in client.get("/workspace/student").data
    assert declare(client, mentor_fine, amount="0.01", status="verified").status_code == 303
    assert declare(client, mentor_fine).status_code == 409
    assert b"Verification pending" in client.get("/workspace/student/payments").data
    assert verify(client, "mentor", mentor_fine, 1).status_code == 404

    switch(client, "faculty")
    assert b"1 awaiting verification" in client.get("/workspace/payments/mentor").data
    assert b"0 awaiting verification" in client.get("/workspace/payments/advisor").data
    assert decide(client, "mentor", identifier).status_code == 409
    _, declaration = current_fine(app, "mentor")
    assert verify(client, "advisor", mentor_fine, declaration).status_code == 404
    assert verify(client, "mentor", mentor_fine, declaration).status_code == 303
    assert verify(client, "mentor", mentor_fine, declaration).status_code == 409
    assert snapshot(app, identifier) == ("pending_mentor", [])
    assert decide(client, "mentor", identifier).status_code == 303
    assert assign(client, identifier, "advisor", amount="20.05").status_code == 303
    assert decide(client, "advisor", identifier).status_code == 409
    advisor_fine, _ = current_fine(app, "advisor")

    switch(client, "student")
    page = client.get("/workspace/student").data.decode()
    assert "Outstanding fines</dt><dd>₹20.05" in page and "Verified paid</dt><dd>₹125.50" in page
    assert declare(client, advisor_fine, method="cash", reference="").status_code == 303
    switch(client, "faculty")
    _, declaration = current_fine(app, "advisor")
    assert verify(client, "advisor", advisor_fine, declaration).status_code == 303
    assert snapshot(app, identifier) == ("pending_advisor", [("mentor", "approve")])
    assert decide(client, "advisor", identifier).status_code == 303

    switch(client, "hod-ece")
    assert client.get(f"/workspace/reviews/hod/{identifier}").status_code == 404
    switch(client, "hod")
    assert verify(client, "advisor", advisor_fine, declaration).status_code == 404
    assert assign(client, identifier, "hod").status_code == 404
    page = client.get(f"/workspace/reviews/hod/{identifier}").data
    assert b"Mentor fine" in page and b"Class Advisor fine" in page
    assert page.count(b"Payment verified") == 2
    assert b"Verified by Sam Rivera" in page and b"IST" in page
    assert b"SYNTHETIC-RECEIPT" not in page
    assert decide(client, "hod", identifier).status_code == 303
    with app.app_context():
        record = db.session.get(Application, identifier)
        assert len(record.sheet.applications) == 1
        assert {fine.reviewer_id for fine in record.fines} == {record.mentor_id}
        assert [fine.amount for fine in record.fines] == [Decimal("125.50"), Decimal("20.05")]
        assert len(record.decisions) == 3


@pytest.mark.parametrize("amount", ["0", "-1", "1.001", "1e2", "NaN", "100000000.00", ""])
def test_invalid_fine_amounts(seeded, amount):
    app, client, identifier, _ = seeded
    switch(client, "faculty")
    assert assign(client, identifier, amount=amount).status_code == 422
    with app.app_context():
        assert db.session.scalar(select(Fine.id)) is None


def test_fine_policy_and_authorization(seeded):
    app, client, identifier, _ = seeded
    app.config["FINE_MAX_AMOUNT"] = Decimal("35")
    assert assign(client, identifier).status_code == 404
    switch(client, "mentor")
    assert assign(client, identifier).status_code == 404
    switch(client, "faculty")
    assert client.post(f"/workspace/reviews/mentor/{identifier}/fine", data={"amount": "20"}).status_code == 400
    assert assign(client, identifier, amount="36").status_code == 422
    assert assign(client, identifier, amount="35", reason=" \t ").status_code == 422
    assert assign(client, identifier, amount="35").status_code == 303
    fine_id, _ = current_fine(app, "mentor")
    switch(client, "mentor")
    assert client.get(verification_path("mentor", fine_id)).status_code == 404
    assert verify(client, "mentor", fine_id, 1).status_code == 404
    with app.app_context():
        own = db.session.get(Fine, fine_id)
        original = own.application
        other_sheet = db.session.scalar(select(SemesterSheet.id).join(
            Student, Student.id == SemesterSheet.student_id
        ).where(Student.registration_number == "DEMO-103"))
        foreign = Application(
            sheet_id=other_sheet, kind="od", from_date=original.from_date, to_date=original.to_date,
            description="Other synthetic student", mentor_informed=False, advisor_informed=False,
            submitted_at=original.submitted_at, mentor_id=original.mentor_id,
            advisor_id=original.advisor_id, request_digest="other-payment-test",
        )
        foreign_fine = Fine(
            application=foreign, stage="mentor", reviewer_id=own.reviewer_id,
            amount=Decimal("10.00"), reason="Synthetic example", assigned_at=own.assigned_at,
        )
        db.session.add(foreign_fine)
        db.session.commit()
        other_id = foreign_fine.id
    switch(client, "student")
    assert client.get(fine_path(other_id)).status_code == 404
    assert declare(client, other_id).status_code == 404


def test_payment_rejection_and_resubmission_preserve_history(seeded):
    app, client, identifier, _ = seeded
    switch(client, "faculty")
    assert assign(client, identifier).status_code == 303
    fine_id, _ = current_fine(app, "mentor")
    switch(client, "student")
    assert declare(client, fine_id, reference="").status_code == 422
    assert declare(client, fine_id, payment_date="9999-01-01").status_code == 422
    assert declare(client, fine_id, reference="SYNTHETIC-OLD").status_code == 303
    _, old = current_fine(app, "mentor")
    switch(client, "faculty")
    assert verify(client, "mentor", fine_id, old, decision="rejected", reason="  ").status_code == 422
    assert verify(client, "mentor", fine_id, old, decision="rejected", reason="Unreadable receipt").status_code == 303
    assert decide(client, "mentor", identifier).status_code == 409
    switch(client, "student")
    assert b"Unreadable receipt" in client.get(fine_path(fine_id)).data
    assert declare(client, fine_id, reference="SYNTHETIC-CORRECTED").status_code == 303
    switch(client, "faculty")
    _, new = current_fine(app, "mentor")
    assert old != new and verify(client, "mentor", fine_id, old).status_code == 409
    assert verify(client, "mentor", fine_id, new).status_code == 303
    switch(client, "student")
    page = client.get(fine_path(fine_id)).data
    assert b"SYNTHETIC-OLD" in page and b"SYNTHETIC-CORRECTED" in page
    with app.app_context():
        fine = db.session.get(Fine, fine_id)
        assert [entry.verification.decision for entry in fine.declarations] == ["rejected", "verified"]
        for statement in (update(PaymentDeclaration).values(reference="Edited"), delete(PaymentVerification)):
            with pytest.raises(DBAPIError, match="Payment history is append-only"):
                db.session.execute(statement)
            db.session.rollback()


def test_concurrent_payment_decisions_are_serialized(seeded):
    app, client, identifier, _ = seeded
    switch(client, "faculty")
    assert assign(client, identifier).status_code == 303
    fine_id, _ = current_fine(app, "mentor")
    switch(client, "student")
    assert declare(client, fine_id).status_code == 303
    _, declaration = current_fine(app, "mentor")
    barrier = Barrier(2)

    def compete(choice):
        actor = app.test_client()
        assert login(actor).status_code == 303
        switch(actor, "faculty")
        barrier.wait(timeout=10)
        return verify(actor, "mentor", fine_id, declaration, choice, "Synthetic verification").status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(compete, ("verified", "rejected"))) == [303, 409]
    with app.app_context():
        verification, = db.session.scalars(select(PaymentVerification)).all()
        assert verification.declaration.fine.status == ("verified" if verification.decision == "verified" else "outstanding")
    assert snapshot(app, identifier) == ("pending_mentor", [])


def test_fine_migration_preserves_approvals_and_guards_history(unsigned_seeded):
    app, client, identifier, _ = unsigned_seeded
    switch(client, "faculty")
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
        downgrade(revision="0004")
        upgrade()
    restore_demo_accounts(app)
    switch(client, "faculty")
    assert snapshot(app, identifier) == ("pending_advisor", [("mentor", "approve")])
    assert assign(client, identifier, "advisor").status_code == 303
    with app.app_context():
        downgrade(revision="0005")
    blocked = app.test_cli_runner().invoke(args=["db", "downgrade", "0004"])
    assert blocked.exit_code == 1
    with app.app_context():
        assert db.session.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0005"
        assert db.session.scalar(select(Fine.id)) is not None


def test_official_banner_in_shared_layout_and_pdf_stays_private(seeded):
    _, client, _, _ = seeded
    marker = b'/static/images/college-logo.svg'
    assert marker in client.get("/").data
    assert marker in client.get("/workspace/student").data
    for role in ("faculty", "hod"):
        switch(client, role)
        html = client.get(f"/workspace/{role}").data
        assert 0 < html.index(marker) < html.index(b'aria-label="Workspace navigation"')
    with client.get(marker.decode()) as image:
        assert image.status_code == 200 and image.mimetype == "image/svg+xml"
    with client.get("/static/images/college-header.webp") as original:
        assert original.status_code == 200
    assert client.get("/static/references/official-semester-template.pdf").status_code == 404
