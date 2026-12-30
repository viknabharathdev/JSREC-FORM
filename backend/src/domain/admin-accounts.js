import { one, rows } from '../db/mysql.js';
import { digest, token } from '../auth/crypto.js';
import { accountById, audit, normalize, revokeAccountSessions } from '../auth/repository.js';
import { conflict, invalid, notFound } from '../http/contracts.js';
import { auditAdmin, notify } from './events.js';
import { today } from './time.js';

export async function provision(db, actor, input, hashed) {
  const { role, departmentId, mentor } = input;
  const code = normalize(input.identifier);
  if (!code) throw invalid('Use a verified institutional identifier.');
  if (await one(db, 'SELECT id FROM account WHERE identifier=? FOR UPDATE', [code])) throw conflict('An account already exists for this identifier.');
  let student = null;
  let faculty = null;
  if (role === 'student') {
    student = await one(db, 'SELECT id FROM student WHERE registration_number=? FOR UPDATE', [code]);
    if (!student) throw notFound();
  } else {
    faculty = await one(db, 'SELECT id FROM faculty WHERE staff_code=? FOR UPDATE', [code]);
    if (!faculty) throw notFound();
    if (departmentId && !(await one(db, `SELECT d.id FROM department d LEFT JOIN department_archive ar ON ar.department_id=d.id
      WHERE d.id=? AND ar.department_id IS NULL`, [departmentId]))) throw invalid('Choose an available department.');
    if (role === 'hod' && !(await one(db, 'SELECT department_id FROM department_hod WHERE department_id=? AND faculty_id=?',
      [departmentId ?? null, faculty.id]))) throw invalid('Assign the HOD to this department before provisioning the account.');
  }
  const result = await rows(db, `INSERT INTO account (identifier,password_hash,role,student_id,faculty_id,department_id,mentor_enabled)
    VALUES (?,?,?,?,?,?,?)`, [code, hashed, role, student?.id ?? null, faculty?.id ?? null,
    role === 'student' ? null : departmentId ?? null, role === 'faculty' && mentor]);
  await auditAdmin(db, 'account_provisioned', `account:${result.insertId}`, actor.id);
  await audit(db, 'account_provisioned', role, result.insertId);
  return { id: result.insertId, identifier: code, active: false };
}

export async function accountStatus(db, actor, id, active, { operator = false } = {}) {
  const account = await accountById(db, id, true);
  if (!account || (account.role === 'admin' && !operator)) throw notFound();
  if (Boolean(account.active) === active) return { id, active };
  await rows(db, 'UPDATE account SET active=? WHERE id=?', [active, id]);
  const event = active ? 'account_activated' : 'account_deactivated';
  if (!active) {
    await revokeAccountSessions(db, id);
    await rows(db, 'DELETE FROM account_recovery WHERE account_id=?', [id]);
  }
  await audit(db, event, account.role, id);
  await auditAdmin(db, event, `account:${id}`, actor?.id ?? null);
  await notify(db, id, event);
  return { id, active };
}

export async function facultyPermissions(db, actor, id, assigned, mentor) {
  const account = await accountById(db, id, true);
  if (!account || !['faculty','hod'].includes(account.role)) throw notFound();
  if (assigned && !(await one(db, `SELECT d.id FROM department d LEFT JOIN department_archive x ON x.department_id=d.id
    WHERE d.id=? AND x.department_id IS NULL`, [assigned]))) throw invalid('Choose an available department.');
  if (account.role === 'hod' && !(await one(db, 'SELECT department_id FROM department_hod WHERE department_id=? AND faculty_id=?',
    [assigned, account.faculty_id]))) throw invalid('The selected department must have this staff member as its HOD.');
  const enabled = account.role === 'faculty' && mentor;
  await rows(db, 'UPDATE account SET department_id=?,mentor_enabled=? WHERE id=?', [assigned, enabled, id]);
  if (assigned !== account.department_id) {
    await rows(db, 'DELETE FROM staff_department_setup WHERE account_id=?', [id]);
  }
  await revokeAccountSessions(db, id);
  await auditAdmin(db, 'staff_permissions_changed', `account:${id}:department:${assigned ?? 'none'}`, actor.id);
  return { id, departmentId: assigned, mentor: enabled };
}

export async function issueRecovery(db, actor, id, allowAdmin = false) {
  const account = await accountById(db, id, true);
  if (!account?.active || (account.role === 'admin' && !allowAdmin)) throw notFound();
  const code = token();
  const hash = digest(code);
  await rows(db, `INSERT INTO account_recovery (account_id,digest,expires_at) VALUES (?,?,UTC_TIMESTAMP()+INTERVAL 30 MINUTE)
    ON DUPLICATE KEY UPDATE digest=?,expires_at=UTC_TIMESTAMP()+INTERVAL 30 MINUTE`, [id, hash, hash]);
  await audit(db, 'recovery_issued', account.role, id);
  await auditAdmin(db, 'recovery_issued', `account:${id}`, actor?.id ?? null);
  return { identifier: account.identifier, code, expiresInMinutes: 30 };
}

export const invitationState = `CASE WHEN sr.consumed_at IS NOT NULL THEN 'redeemed'
  WHEN sr.revoked_at IS NOT NULL THEN 'revoked' WHEN sr.invitation_digest IS NULL OR sr.expires_at IS NULL THEN 'not_issued'
  WHEN sr.expires_at>UTC_TIMESTAMP() THEN 'pending' ELSE 'expired' END`;

export async function issueInvitation(db, actor, studentId, allowedFolder = null) {
  const contact = await one(db, `SELECT sr.student_id,sr.college_email,s.registration_number,${invitationState} AS state
    FROM student_registration sr JOIN student s ON s.id=sr.student_id WHERE sr.student_id=? FOR UPDATE`, [studentId]);
  if (!contact || normalize(contact.registration_number) !== contact.registration_number ||
      await one(db, 'SELECT id FROM account WHERE student_id=? OR identifier=?', [studentId, contact.registration_number])) {
    throw conflict('Choose an eligible verified roster contact without an account.');
  }
  if (contact.state === 'pending') throw conflict('Revoke the current invitation before reissuing.');
  const day = today();
  const enrollments = await rows(db, `SELECT e.id,e.class_folder_id FROM class_enrollment e
    JOIN class_folder c ON c.id=e.class_folder_id JOIN academic_year y ON y.id=c.academic_year_id
    LEFT JOIN department_archive da ON da.department_id=c.department_id
    LEFT JOIN institutional_setting p ON p.\`key\`='PAUSED_YEAR' AND CAST(p.value AS UNSIGNED)=y.id
    WHERE e.student_id=? AND e.starts_on<=? AND e.ends_on IS NULL AND c.archived_at IS NULL AND da.department_id IS NULL
      AND y.starts_on<=? AND y.ends_on>? AND p.value IS NULL LIMIT 2 FOR UPDATE`, [studentId, day, day, day]);
  if (enrollments.length !== 1 || (allowedFolder && enrollments[0].class_folder_id !== allowedFolder)) {
    throw conflict('Exactly one current eligible enrollment is required.');
  }
  const code = token();
  await rows(db, `UPDATE student_registration SET enrollment_id=?,invitation_digest=?,expires_at=UTC_TIMESTAMP()+INTERVAL 24 HOUR,
    consumed_at=NULL,revoked_at=NULL WHERE student_id=?`, [enrollments[0].id, digest(code), studentId]);
  await audit(db, 'invitation_issued', 'student');
  await auditAdmin(db, 'invitation_issued', `student:${studentId}`, actor?.id ?? null);
  return { identifier: contact.registration_number, email: contact.college_email, code, expiresInHours: 24 };
}

export async function revokeInvitation(db, actor, studentId) {
  const state = await one(db, `SELECT ${invitationState} AS state FROM student_registration sr WHERE student_id=? FOR UPDATE`, [studentId]);
  if (state?.state !== 'pending') throw conflict('This invitation is no longer pending.');
  await rows(db, 'UPDATE student_registration SET revoked_at=UTC_TIMESTAMP() WHERE student_id=?', [studentId]);
  await auditAdmin(db, 'invitation_revoked', `student:${studentId}`, actor.id);
  return { id: studentId, state: 'revoked' };
}
