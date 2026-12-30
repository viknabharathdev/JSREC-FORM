import { one, rows } from '../db/mysql.js';

export const normalize = value => {
  const text = value?.trim();
  return /^[A-Za-z0-9][A-Za-z0-9._/-]{0,47}$/.test(text ?? '') && !/^DEMO-/i.test(text)
    ? text.toUpperCase() : null;
};

export function identity(db, digest) {
  return one(db, `
    SELECT a.id, a.identifier, a.role, a.student_id, a.faculty_id, a.department_id, a.mentor_enabled,
      s.name AS student_name, s.registration_number, f.name AS faculty_name, f.staff_code,
      d.name AS department_name, d.code AS department_code, h.faculty_id AS current_hod_id,
      adm.name AS admin_name, adm.scopes, setup.department_id AS setup_department_id, setup.confirmed_at
    FROM account_session sess JOIN account a ON a.id=sess.account_id
    LEFT JOIN student s ON s.id=a.student_id LEFT JOIN faculty f ON f.id=a.faculty_id
    LEFT JOIN department d ON d.id=a.department_id LEFT JOIN department_hod h ON h.department_id=a.department_id
    LEFT JOIN administrator adm ON adm.account_id=a.id LEFT JOIN staff_department_setup setup ON setup.account_id=a.id
    WHERE sess.token_digest=? AND sess.revoked_at IS NULL AND sess.expires_at>UTC_TIMESTAMP() AND a.active=1
  `, [digest]);
}

export function accountById(db, accountId, lock = false) {
  return one(db, `SELECT * FROM account WHERE id=?${lock ? ' FOR UPDATE' : ''}`, [accountId]);
}

export function loginCandidate(db, identifier, role) {
  return one(db, 'SELECT id,password_hash FROM account WHERE identifier=? AND role=? AND active=1', [identifier, role]);
}

export function lockLiveSession(db, accountId, sessionDigest) {
  return one(db, `
    SELECT account_id FROM account_session WHERE account_id=? AND token_digest=?
    AND revoked_at IS NULL AND expires_at>UTC_TIMESTAMP() FOR UPDATE
  `, [accountId, sessionDigest]);
}

export function createSession(db, accountId, digest, minutes) {
  return rows(db, `INSERT INTO account_session (account_id,token_digest,created_at,expires_at)
    VALUES (?,?,UTC_TIMESTAMP(),TIMESTAMPADD(MINUTE,?,UTC_TIMESTAMP()))`, [accountId, digest, minutes]);
}

export function revokeSession(db, sessionDigest) {
  return rows(db, 'UPDATE account_session SET revoked_at=UTC_TIMESTAMP() WHERE token_digest=? AND revoked_at IS NULL', [sessionDigest]);
}

export function revokeAccountSessions(db, accountId) {
  return rows(db, 'UPDATE account_session SET revoked_at=UTC_TIMESTAMP() WHERE account_id=? AND revoked_at IS NULL', [accountId]);
}

export function audit(db, action, role, accountId = null, network = null) {
  return rows(db, `INSERT INTO auth_event (account_id,action,role,network_key,occurred_at)
    VALUES (?,?,?,?,UTC_TIMESTAMP())`, [accountId, action, role, network]);
}

export async function incrementThrottle(db, key, bucket) {
  await rows(db, `INSERT INTO auth_throttle (\`key\`,bucket,attempts) VALUES (?,?,1)
    ON DUPLICATE KEY UPDATE attempts=IF(bucket=?,attempts+1,1), bucket=?`, [key, bucket, bucket, bucket]);
  return (await one(db, 'SELECT attempts FROM auth_throttle WHERE `key`=?', [key])).attempts;
}
