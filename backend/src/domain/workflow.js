import { caseFold } from 'unicode-case-folding';
import { digest } from '../auth/crypto.js';
import { lockedAccount } from '../auth/service.js';
import { one, rows, transaction } from '../db/mysql.js';
import { conflict, forbidden, invalid, notFound } from '../http/contracts.js';
import { auditAdmin, notifyReviewer, notifyStudent } from './events.js';
import { applicationSelect, currentStudent, scopedReview, semesterLimits, settings } from './queries.js';
import { readStoredSignature } from './signatures.js';
import { today } from './time.js';

const nextStatus = { mentor: 'pending_advisor', advisor: 'pending_hod', hod: 'approved' };
const previousStages = { mentor: [], advisor: ['mentor'], hod: ['mentor', 'advisor'] };

export function requestDigest(kind, fromDate, toDate, description) {
  // Python's V1 JSON encoder used ASCII escapes and a space after each separator.
  const normalized = caseFold(description.split(/[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/)
    .filter(Boolean).join(' '));
  const values = [kind, fromDate, toDate, normalized].map(value =>
    JSON.stringify(value).replace(/[\u007f-\uffff]/g, character =>
      '\\u' + character.charCodeAt(0).toString(16).padStart(4, '0')));
  return digest('[' + values.join(', ') + ']');
}

export async function submitApplication(pool, config, actor, input) {
  return transaction(pool, async db => {
    const account = await lockedAccount(db, actor);
    await one(db, 'SELECT id FROM student WHERE id=? FOR UPDATE', [account.student_id]);
    const policy = await settings(db, config);
    const candidates = await currentStudent(db, account.student_id, policy);
    const current = candidates.length === 1 ? candidates[0] : null;
    if (!current?.sheet_id || !current.class_folder_id || current.archived_at) {
      throw conflict('An active semester sheet and class enrollment are required.');
    }
    if (!current.mentor_id || !current.advisor_id) {
      throw conflict('A mentor and class advisor must be assigned before you can submit.');
    }
    if (input.date < current.starts_on || input.date >= current.ends_on) {
      throw invalid('Review the application date.', { date: 'The date must fall within the current semester.' });
    }
    await one(db, 'SELECT id FROM semester_sheet WHERE id=? FOR UPDATE', [current.sheet_id]);
    const fingerprint = requestDigest(input.kind, input.date, input.date, input.description);
    const matching = await one(db, 'SELECT id FROM application WHERE sheet_id=? AND request_digest=?', [current.sheet_id, fingerprint]);
    if (matching) throw conflict('This application has already been submitted.');
    const { used } = await one(db, 'SELECT COUNT(*) AS used FROM application WHERE sheet_id=? AND kind=?',
      [current.sheet_id, input.kind]);
    if (used >= semesterLimits[input.kind]) throw conflict('You have used all six entries for this application type.');
    const result = await rows(db, `INSERT INTO application
      (sheet_id,kind,from_date,to_date,description,mentor_informed,advisor_informed,submitted_at,
       mentor_id,advisor_id,class_folder_id,hod_id,request_digest)
      VALUES (?,?,?,?,?,?,?,UTC_TIMESTAMP(),?,?,?,?,?)`,
    [current.sheet_id, input.kind, input.date, input.date, input.description,
      false, false, current.mentor_id, current.advisor_id, current.class_folder_id,
      current.hod_id, fingerprint]);
    await notifyReviewer(db, { ...current, id: result.insertId }, 'mentor');
    return { id: result.insertId, status: 'pending_mentor' };
  });
}

export async function reviewBlock(db, application, stage) {
  const decisions = await rows(db, 'SELECT stage,decision FROM approval_decision WHERE application_id=?', [application.id]);
  if (application.status !== `pending_${stage}` || decisions.some(decision => decision.stage === stage)) {
    return 'This application is no longer awaiting a decision at this stage.';
  }
  if (previousStages[stage].some(previous => !decisions.some(decision => decision.stage === previous && decision.decision === 'approve'))) {
    return 'The previous reviewers must approve before this stage can begin.';
  }
  if (stage === 'hod' && await one(db, "SELECT id FROM fine WHERE application_id=? AND status<>'verified' LIMIT 1", [application.id])) {
    return 'Resolve all fines before the HOD can review.';
  }
  return null;
}

export async function decide(pool, actor, stage, applicationId, input) {
  return transaction(pool, async db => {
    await lockedAccount(db, actor);
    const application = await scopedReview(db, actor, stage, applicationId, { lock: true });
    const blocked = await reviewBlock(db, application, stage);
    if (blocked) throw conflict(blocked);
    let signature = null;
    if (input.decision === 'approve') {
      if (await one(db, "SELECT id FROM fine WHERE application_id=? AND stage=? AND status<>'verified'", [application.id, stage])) {
        throw conflict('Resolve the fine and verify payment before approving.');
      }
      await one(db, 'SELECT id FROM faculty WHERE id=? FOR UPDATE', [actor.facultyId]);
      signature = await one(db, 'SELECT * FROM signature_version WHERE reviewer_id=? AND active_slot=1', [actor.facultyId]);
      if (!signature || signature.id !== input.signatureVersionId) {
        throw invalid('Confirm approval with the current signature shown on the review.');
      }
      try {
        await readStoredSignature(db, signature);
      } catch {
        throw invalid('The active signature image is unavailable. Replace it in Signature Settings.');
      }
    }
    if (stage === 'advisor' && input.decision === 'approve') {
      const fine = await one(db, "SELECT id FROM fine WHERE application_id=? AND stage='advisor'", [applicationId]);
      if (!fine && input.advisorInformed !== true) {
        throw invalid('Mark the student informed, or record a fine for an uninformed application.', { advisorInformed: 'Select whether the student informed you.' });
      }
      if (!await one(db, 'SELECT application_id FROM advisor_intake WHERE application_id=?', [applicationId])) {
        await rows(db, `INSERT INTO advisor_intake (application_id,advisor_id,informed,recorded_at)
          VALUES (?,?,?,UTC_TIMESTAMP())`, [applicationId, actor.facultyId, !fine]);
      }
    }
    const status = input.decision === 'approve' ? nextStatus[stage] : 'rejected';
    await rows(db, `INSERT INTO approval_decision
      (application_id,stage,reviewer_id,signature_version_id,decision,previous_status,resulting_status,remarks,decided_at)
      VALUES (?,?,?,?,?,?,?,?,UTC_TIMESTAMP())`,
    [application.id, stage, actor.facultyId, signature?.id ?? null, input.decision, application.status, status, input.remarks || null]);
    await rows(db, 'UPDATE application SET status=? WHERE id=?', [status, application.id]);
    if (status.startsWith('pending_')) {
      await notifyReviewer(db, application, status.slice(8));
      await notifyStudent(db, application.student_id, 'stage_approved', application.id, stage);
    } else await notifyStudent(db, application.student_id, `application_${status}`, application.id, stage);
    return { status };
  });
}

export async function assignFine(pool, config, actor, stage, applicationId, { amount, reason }) {
  if (stage !== 'advisor') throw forbidden('Only class advisors can assign a fine.');
  return transaction(pool, async db => {
    await lockedAccount(db, actor);
    const application = await scopedReview(db, actor, stage, applicationId, { lock: true });
    const blocked = await reviewBlock(db, application, stage);
    if (blocked) throw conflict(blocked);
    const { fineMax } = await settings(db, config);
    if (Number(amount) <= 0 || Number(amount) > Number(fineMax)) throw invalid(`Enter a positive fine amount up to ₹${fineMax}.`);
    if (await one(db, 'SELECT id FROM fine WHERE application_id=? AND stage=?', [applicationId, stage])) {
      throw conflict('A fine already exists for this approval stage.');
    }
    const result = await rows(db, `INSERT INTO fine (application_id,stage,reviewer_id,amount,reason,assigned_at)
      VALUES (?,?,?,?,?,UTC_TIMESTAMP())`, [applicationId, stage, actor.facultyId, amount, reason]);
    await rows(db, `INSERT INTO advisor_intake (application_id,advisor_id,informed,recorded_at)
      VALUES (?,?,0,UTC_TIMESTAMP())`, [applicationId, actor.facultyId]);
    await notifyStudent(db, application.student_id, 'fine_assigned', application.id, stage);
    return { id: result.insertId, status: 'outstanding' };
  });
}

export async function ownedFine(db, actor, fineId, stage, lock = false) {
  const student = actor.role === 'student';
  const filter = student ? 'sh.student_id=?' : "a.advisor_id=? AND f.stage=?";
  const args = student ? [actor.studentId] : [actor.facultyId, stage];
  const sql = `SELECT f.id,f.application_id,f.amount,f.reason,f.status,f.stage,f.assigned_at,
     s.name AS student_name,s.registration_number,sh.student_id
    FROM fine f JOIN application a ON a.id=f.application_id JOIN semester_sheet sh ON sh.id=a.sheet_id
    JOIN student s ON s.id=sh.student_id WHERE f.id=? AND ${filter}`;
  const found = await one(db, sql, [fineId, ...args]);
  if (!found) throw notFound();
  if (!lock) return found;
  await one(db, 'SELECT id FROM application WHERE id=? FOR UPDATE', [found.application_id]);
  const current = await one(db, sql, [fineId, ...args]);
  if (!current) throw notFound();
  return current;
}

export function paymentHistory(db, fineId) {
  return rows(db, `SELECT p.id,p.method,p.reference,p.payment_date,p.remarks,p.recorded_at,
    v.decision,v.reason,v.decided_at,r.name AS reviewer FROM payment_declaration p
    LEFT JOIN payment_verification v ON v.declaration_id=p.id LEFT JOIN faculty r ON r.id=v.reviewer_id
    WHERE p.fine_id=? ORDER BY p.id DESC`, [fineId]);
}

export async function recordPayment(pool, actor, fineId, input) {
  return transaction(pool, async db => {
    await lockedAccount(db, actor);
    const fine = await ownedFine(db, actor, fineId, null, true);
    if (fine.status !== 'outstanding') throw conflict('This fine is already paid or awaiting verification.');
    if (input.paymentDate > today()) throw invalid('Payment date cannot be in the future.');
    await rows(db, `INSERT INTO payment_declaration (fine_id,method,reference,payment_date,remarks,recorded_at)
      VALUES (?,?,?,?,?,UTC_TIMESTAMP())`,
    [fineId, input.method, input.reference || null, input.paymentDate, input.remarks || null]);
    await rows(db, "UPDATE fine SET status='pending_verification' WHERE id=?", [fineId]);
    const application = await one(db, applicationSelect + ' WHERE a.id=?', [fine.application_id]);
    await notifyReviewer(db, application, 'advisor', 'payment_recorded');
    return { status: 'pending_verification' };
  });
}

export async function verifyPayment(pool, actor, stage, fineId, input) {
  return transaction(pool, async db => {
    await lockedAccount(db, actor);
    const fine = await ownedFine(db, actor, fineId, stage, true);
    const pending = await rows(db, `SELECT p.id FROM payment_declaration p
      LEFT JOIN payment_verification v ON v.declaration_id=p.id WHERE p.fine_id=? AND v.declaration_id IS NULL LIMIT 2`, [fineId]);
    if (fine.status !== 'pending_verification' || pending.length !== 1 || pending[0].id !== input.declarationId) {
      throw conflict('This payment declaration is no longer awaiting verification.');
    }
    await rows(db, `INSERT INTO payment_verification (declaration_id,reviewer_id,decision,reason,decided_at)
      VALUES (?,?,?,?,UTC_TIMESTAMP())`, [input.declarationId, actor.facultyId, input.decision, input.reason || null]);
    const status = input.decision === 'verified' ? 'verified' : 'outstanding';
    await rows(db, 'UPDATE fine SET status=? WHERE id=?', [status, fineId]);
    await notifyStudent(db, fine.student_id, `payment_${input.decision}`, fine.application_id, stage);
    return { status };
  });
}

export async function claimHod(pool, actor, applicationId, reason) {
  return transaction(pool, async db => {
    await lockedAccount(db, actor);
    const parent = await one(db, 'SELECT id FROM application WHERE id=? FOR UPDATE', [applicationId]);
    if (!parent) throw notFound();
    const app = await one(db, applicationSelect + ' WHERE a.id=? AND c.department_id=?', [applicationId, actor.departmentId]);
    const assignment = await one(db, 'SELECT faculty_id FROM department_hod WHERE department_id=? FOR UPDATE', [actor.departmentId]);
    if (!app || assignment?.faculty_id !== actor.facultyId) throw notFound();
    if (app.hod_id || await reviewBlock(db, app, 'hod')) throw conflict('This application is not eligible for HOD assignment.');
    await rows(db, `INSERT INTO hod_assignment_resolution (application_id,department_id,reviewer_id,reason,resolved_at)
      VALUES (?,?,?,?,UTC_TIMESTAMP())`, [applicationId, actor.departmentId, actor.facultyId, reason]);
    await rows(db, 'UPDATE application SET hod_id=? WHERE id=?', [actor.facultyId, applicationId]);
    await notifyReviewer(db, { ...app, hod_id: actor.facultyId }, 'hod');
    await auditAdmin(db, 'hod_resolved', `application:${applicationId}`, actor.id);
    return { status: 'pending_hod' };
  });
}
