import { one, rows, transaction } from '../db/mysql.js';
import { auditAdmin, notify } from '../domain/events.js';
import { today } from '../domain/time.js';
import { conflict, forbidden, invalid } from '../http/contracts.js';
import { digest, equal, hashPassword, token, verifyPassword } from './crypto.js';
import * as repo from './repository.js';
import { clearAttempts, lockedAccount, sessionMinutes } from './service.js';

const invalidInvitation = () => invalid('Registration could not be verified. Check the invitation and roster details or contact the college office.');
const invalidRecovery = () => invalid('Recovery could not be verified. Check your details or contact the college office.');

export async function invitations(db, invitationDigest, lock = false) {
  const contact = invitationDigest && await one(db, `
    SELECT student_id, college_email, enrollment_id FROM student_registration WHERE invitation_digest=?
      AND revoked_at IS NULL AND consumed_at IS NULL AND expires_at>UTC_TIMESTAMP()${lock ? ' FOR UPDATE' : ''}
  `, [invitationDigest]);
  if (!contact) throw invalidInvitation();
  const day = today();
  const enrollment = await one(db, `
    SELECT s.id AS student_id, s.registration_number, s.name, d.name AS department,
      c.name AS class_name, y.name AS academic_year, lvl.name AS year_level, sec.name AS section,
      c.department_id, c.year_level_id, c.section_id
    FROM class_enrollment e JOIN student s ON s.id=e.student_id
    JOIN class_folder c ON c.id=e.class_folder_id JOIN academic_year y ON y.id=c.academic_year_id
    JOIN department d ON d.id=c.department_id JOIN year_level lvl ON lvl.id=c.year_level_id
    JOIN section sec ON sec.id=c.section_id LEFT JOIN department_archive da ON da.department_id=d.id
    LEFT JOIN institutional_setting p ON p.\`key\`='PAUSED_YEAR' AND CAST(p.value AS UNSIGNED)=y.id
    WHERE e.id=? AND e.student_id=? AND e.starts_on<=? AND e.ends_on IS NULL
      AND c.archived_at IS NULL AND y.starts_on<=? AND y.ends_on>? AND da.department_id IS NULL AND p.value IS NULL
    ${lock ? ' FOR UPDATE' : ''}
  `, [contact.enrollment_id, contact.student_id, day, day, day]);
  if (!enrollment || repo.normalize(enrollment.registration_number) !== enrollment.registration_number) throw invalidInvitation();
  return { contact, enrollment };
}

export async function verifyInvitation(db, code, email) {
  const claim = digest(code);
  const { contact, enrollment } = await invitations(db, claim);
  if (!equal(contact.college_email, email.trim().toLowerCase())) throw invalidInvitation();
  const { student_id: _, ...profile } = enrollment;
  return { claim, profile };
}

export async function register(pool, claim, input, network) {
  await invitations(pool, claim);
  const hashed = await hashPassword(input.password);
  return transaction(pool, async db => {
    const { enrollment } = await invitations(db, claim, true);
    if (enrollment.department_id !== input.departmentId || enrollment.year_level_id !== input.yearLevelId ||
        enrollment.section_id !== input.sectionId) {
      throw invalid('Select the department, year of study, and section authorized by your verified roster.');
    }
    const existing = await one(db, 'SELECT id FROM account WHERE identifier=? OR student_id=?',
      [enrollment.registration_number, enrollment.student_id]);
    if (existing) throw invalidInvitation();
    const created = await rows(db, `INSERT INTO account (identifier,password_hash,role,active,student_id)
      VALUES (?,?,'student',1,?)`, [enrollment.registration_number, hashed, enrollment.student_id]);
    await rows(db, 'UPDATE student_registration SET consumed_at=UTC_TIMESTAMP() WHERE student_id=?', [enrollment.student_id]);
    await repo.audit(db, 'registered', 'student', created.insertId, network);
    await notify(db, created.insertId, 'account_registered');
    return { role: 'student' };
  });
}

export async function recover(pool, config, code, rawToken, password, network) {
  const identifier = repo.normalize(code);
  const proof = digest(rawToken);
  const account = identifier && await one(pool, `SELECT a.id FROM account a JOIN account_recovery r ON r.account_id=a.id
    WHERE a.identifier=? AND a.active=1 AND r.digest=? AND r.expires_at>UTC_TIMESTAMP()`, [identifier, proof]);
  if (!account) throw invalidRecovery();
  const hashed = await hashPassword(password);
  return transaction(pool, async db => {
    const locked = await repo.accountById(db, account.id, true);
    const recovery = await one(db, `SELECT account_id FROM account_recovery
      WHERE account_id=? AND digest=? AND expires_at>UTC_TIMESTAMP() FOR UPDATE`, [account.id, proof]);
    if (!locked?.active || !recovery) throw invalidRecovery();
    await rows(db, 'UPDATE account SET password_hash=? WHERE id=?', [hashed, locked.id]);
    await repo.revokeAccountSessions(db, locked.id);
    await rows(db, 'DELETE FROM account_recovery WHERE account_id=?', [locked.id]);
    await clearAttempts(db, config, 'recovery', identifier);
    await repo.audit(db, 'password_recovered', locked.role, locked.id, network);
    await auditAdmin(db, 'password_recovered', `account:${locked.id}`, locked.id);
    await notify(db, locked.id, 'password_recovered');
    return { role: locked.role };
  });
}

export async function changePassword(pool, config, actor, current, replacement, network) {
  const before = await repo.accountById(pool, actor.id);
  if (!(await verifyPassword(before?.password_hash, current)).matched) {
    await repo.audit(pool, 'password_failed', actor.role, actor.id, network);
    throw invalid('The current password could not be verified.');
  }
  if (equal(current, replacement)) throw invalid('Choose a different password.');
  const hashed = await hashPassword(replacement);
  const next = token();
  await transaction(pool, async db => {
    const account = await lockedAccount(db, actor);
    if (account.password_hash !== before.password_hash) throw conflict('Sign in again before changing your password.');
    await rows(db, 'UPDATE account SET password_hash=? WHERE id=?', [hashed, actor.id]);
    await repo.revokeAccountSessions(db, actor.id);
    await rows(db, 'DELETE FROM account_recovery WHERE account_id=?', [actor.id]);
    await repo.createSession(db, actor.id, digest(next), sessionMinutes(config, actor.role));
    await clearAttempts(db, config, 'password', String(actor.id));
    await repo.audit(db, 'password_changed', actor.role, actor.id, network);
    await notify(db, actor.id, 'password_changed');
  });
  return next;
}

export async function confirmDepartment(pool, actor, departmentId) {
  return transaction(pool, async db => {
    const account = await lockedAccount(db, actor, null, true);
    if (account.department_id && account.department_id !== departmentId) {
      throw forbidden('Choose the department authorized for this account.');
    }
    const configured = await one(db, `SELECT d.id FROM department d LEFT JOIN department_archive a
      ON a.department_id=d.id WHERE d.id=? AND a.department_id IS NULL FOR UPDATE`, [departmentId]);
    if (!configured) throw forbidden('This department is unavailable.');
    const setup = await one(db, 'SELECT department_id,confirmed_at FROM staff_department_setup WHERE account_id=? FOR UPDATE', [account.id]);
    if (setup?.confirmed_at && setup.department_id === account.department_id) {
      throw conflict('Ask an administrator to change your verified department.');
    }
    if (setup && !account.department_id) {
      if (setup.department_id !== departmentId) throw conflict('Your request is pending. Contact the administrator.');
      return { confirmed: false };
    }
    await rows(db, `INSERT INTO staff_department_setup (account_id,department_id,confirmed_at)
      VALUES (?,?,IF(?,UTC_TIMESTAMP(),NULL)) ON DUPLICATE KEY UPDATE department_id=?,confirmed_at=UTC_TIMESTAMP()`,
    [account.id, departmentId, Boolean(account.department_id), departmentId]);
    await auditAdmin(db, account.department_id ? 'staff_department_confirmed' : 'staff_department_requested',
      `account:${account.id}:department:${departmentId}`, account.id);
    return { confirmed: Boolean(account.department_id) };
  });
}
