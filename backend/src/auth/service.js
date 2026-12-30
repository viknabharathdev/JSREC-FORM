import { transaction, one, rows } from '../db/mysql.js';
import { ApiError, forbidden, unauthorized } from '../http/contracts.js';
import { digest, hashPassword, purposeKey, token, tokenPattern, verifyPassword } from './crypto.js';
import * as repo from './repository.js';

const windowSeconds = 900;
const fail = () => new ApiError(401, 'invalid_credentials', 'The sign-in details could not be verified.');

export const sessionMinutes = (config, role) => role === 'student' ? config.studentSessionMinutes : config.sessionMinutes;

export const networkKey = (config, address) => purposeKey(config.secret, 'network', address ?? 'unknown');
const identifierKey = (config, purpose, identifier) =>
  purposeKey(config.secret, `${purpose}-identifier`, identifier);

export async function limit(pool, config, purpose, role, identifier, network) {
  const now = Math.floor(Date.now() / 1000);
  const bucket = Math.floor(now / windowSeconds);
  const limited = await transaction(pool, async db => {
    let attempts = await repo.incrementThrottle(db, purposeKey(config.secret, purpose, network), bucket);
    let maximum = config.networkAttempts;
    if (attempts <= maximum && identifier) {
      attempts = await repo.incrementThrottle(db, identifierKey(config, purpose, identifier), bucket);
      maximum = 5;
    }
    if (attempts === maximum + 1) await repo.audit(db, 'rate_limited', role, null, network);
    return attempts > maximum;
  });
  if (limited) {
    const error = new ApiError(429, 'rate_limited', 'Try again in a few minutes.');
    error.retryAfter = windowSeconds - now % windowSeconds;
    throw error;
  }
}

export function clearAttempts(db, config, purpose, identifier) {
  return rows(db, 'DELETE FROM auth_throttle WHERE `key`=?', [identifierKey(config, purpose, identifier)]);
}

export async function readIdentity(pool, rawToken) {
  if (!tokenPattern.test(rawToken ?? '')) return null;
  const row = await repo.identity(pool, digest(rawToken));
  if (!row || repo.normalize(row.identifier) !== row.identifier) return null;
  const base = { id: row.id, identifier: row.identifier, role: row.role, digest: digest(rawToken) };
  if (row.role === 'student' && repo.normalize(row.registration_number) === row.identifier) {
    return { ...base, name: row.student_name, studentId: row.student_id };
  }
  if (row.role === 'admin' && row.admin_name) {
    return { ...base, name: row.admin_name, scopes: row.scopes.split(',').filter(Boolean) };
  }
  if (['faculty', 'hod'].includes(row.role) && repo.normalize(row.staff_code) === row.identifier) {
    return {
      ...base, name: row.faculty_name, facultyId: row.faculty_id,
      departmentId: row.department_id, departmentCode: row.department_code, departmentName: row.department_name,
      setupDepartmentId: row.setup_department_id,
      setupRequired: !(row.confirmed_at && row.setup_department_id === row.department_id),
      currentHod: row.role === 'hod' && row.current_hod_id === row.faculty_id, mentor: Boolean(row.mentor_enabled),
    };
  }
  return null;
}

export function publicIdentity({ id, identifier, role, name, scopes, departmentCode, departmentName, setupRequired, currentHod, mentor }) {
  return { id, identifier, role, name, scopes, departmentCode, departmentName, setupRequired, currentHod, mentor };
}

export async function login(pool, config, { role, identifier, password }, network, previousToken) {
  const code = repo.normalize(identifier);
  await limit(pool, config, 'login', role, code, network);
  const account = code ? await repo.loginCandidate(pool, code, role) : null;
  const verified = await verifyPassword(account?.password_hash, password);
  if (!verified.matched) {
    await repo.audit(pool, 'login_failed', role, account?.id, network);
    throw fail();
  }
  const replacement = verified.upgrade ? await hashPassword(password) : null;
  const next = token();
  const previous = await readIdentity(pool, previousToken);
  await transaction(pool, async db => {
    // Lock both owners in a stable order if sign-in replaces another portal session.
    const ids = [...new Set([account.id, previous?.id].filter(Boolean))].sort((a, b) => a - b);
    const locked = new Map();
    for (const id of ids) locked.set(id, await repo.accountById(db, id, true));
    const current = locked.get(account.id);
    if (!current?.active || current.role !== role || current.password_hash !== account.password_hash) throw fail();
    if (replacement) await rows(db, 'UPDATE account SET password_hash=? WHERE id=?', [replacement, current.id]);
    if (previous) await repo.revokeSession(db, previous.digest);
    await repo.createSession(db, current.id, digest(next), sessionMinutes(config, role));
    await repo.audit(db, 'login', role, current.id, network);
    await clearAttempts(db, config, 'login', code);
  });
  const identity = await readIdentity(pool, next);
  if (!identity) throw fail();
  return { next, identity };
}

export async function lockedAccount(db, actor, scope = null, permitSetup = false) {
  const account = await repo.accountById(db, actor.id, true);
  const session = account?.active && account.role === actor.role && await repo.lockLiveSession(db, actor.id, actor.digest);
  if (!session) throw unauthorized();
  if (account.role === 'admin') {
    const record = await one(db, 'SELECT scopes FROM administrator WHERE account_id=? FOR UPDATE', [actor.id]);
    if (!record || (scope && !record.scopes.split(',').includes(scope))) throw forbidden();
  }
  if (!permitSetup && ['faculty', 'hod'].includes(account.role)) {
    const setup = await one(db, 'SELECT department_id,confirmed_at FROM staff_department_setup WHERE account_id=? FOR UPDATE', [actor.id]);
    if (!setup?.confirmed_at || setup.department_id !== account.department_id) {
      throw forbidden('Confirm your department before continuing.');
    }
  }
  return account;
}

export async function logout(pool, actor, network) {
  if (!actor) return;
  await transaction(pool, async db => {
    await repo.accountById(db, actor.id, true);
    await repo.revokeSession(db, actor.digest);
    await repo.audit(db, 'logout', actor.role, actor.id, network);
  });
}
