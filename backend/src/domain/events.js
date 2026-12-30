import { rows } from '../db/mysql.js';

export function notify(db, accountId, kind, applicationId = null, stage = null) {
  return rows(db, `INSERT INTO notification (account_id,kind,application_id,stage,created_at)
    VALUES (?,?,?,?,UTC_TIMESTAMP())`, [accountId, kind, applicationId, stage]);
}

export function notifyStudent(db, studentId, kind, applicationId = null, stage = null) {
  return rows(db, `INSERT INTO notification (account_id,kind,application_id,stage,created_at)
    SELECT id,?,?,?,UTC_TIMESTAMP() FROM account WHERE student_id=? AND role='student'`,
  [kind, applicationId, stage, studentId]);
}

export function notifyReviewer(db, application, stage, kind = 'application_received') {
  const reviewerId = { mentor: application.mentor_id, advisor: application.advisor_id, hod: application.hod_id }[stage];
  if (!reviewerId) return;
  return rows(db, `INSERT INTO notification (account_id,kind,application_id,stage,created_at)
    SELECT a.id,?,?,?,UTC_TIMESTAMP() FROM account a
    WHERE a.faculty_id=? AND a.role=? AND (?<>'hod' OR a.department_id=?)`,
  [kind, application.id, stage, reviewerId, stage === 'hod' ? 'hod' : 'faculty', stage, application.department_id]);
}

export function auditAdmin(db, action, subject, actorId = null) {
  return rows(db, `INSERT INTO administrative_event (actor_id,action,subject,occurred_at)
    VALUES (?,?,?,UTC_TIMESTAMP())`, [actorId, action, subject]);
}
