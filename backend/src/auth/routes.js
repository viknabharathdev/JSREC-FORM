import { Router } from 'express';
import { z } from 'zod';
import { one, rows, transaction } from '../db/mysql.js';
import { notify } from '../domain/events.js';
import { ApiError, forbidden, id, respond, roles, unauthorized } from '../http/contracts.js';
import { authenticated } from './http.js';
import { tokenPattern, verifyPassword } from './crypto.js';
import * as repo from './repository.js';
import { changePassword, confirmDepartment, recover, register, verifyInvitation } from './lifecycle.js';
import { clearAttempts, limit, lockedAccount, login, logout, networkKey, publicIdentity } from './service.js';

export const password = z.string().refine(value => {
  const length = Array.from(value).length;
  return length >= 12 && length <= 256 && Boolean(value.trim());
}, 'Use a password of 12–256 characters.');
const knownPassword = z.string().max(1024);
const identifier = z.string().trim().max(128);
const matching = {
  password, confirmation: z.string().max(1024),
};
const checkMatch = ({ password: value, confirmation }) => value === confirmation;
const matchIssue = { path: ['confirmation'], message: 'The passwords must match.' };

export function authRoutes(pool, config, security) {
  const router = Router();
  const network = req => networkKey(config, req.ip);

  router.get('/csrf', (req, res) => respond(res, { csrf: security.csrfToken(req, res) }));
  router.get('/session', (req, res) => {
    if (!req.actor) throw unauthorized();
    respond(res, { ...publicIdentity(req.actor), fresh: security.claim(req, 'fresh') === req.actor.digest });
  });
  router.post('/login/:role', async (req, res) => {
    const role = roles.parse(req.params.role);
    const credentials = z.object({ identifier, password: knownPassword }).strict().parse(req.body);
    const result = await login(pool, config, { role, ...credentials }, network(req), req.cookieValue('session'));
    security.issueSession(res, result.next, role);
    respond(res, publicIdentity(result.identity));
  });
  router.post('/logout', async (req, res) => {
    await logout(pool, req.actor, network(req));
    security.clearSession(res);
    respond(res, { signedOut: true });
  });
  router.post('/confirm', authenticated('admin'), async (req, res) => {
    const { password: supplied } = z.object({ password: knownPassword }).strict().parse(req.body);
    const actor = req.actor;
    const client = network(req);
    await limit(pool, config, 'confirm', actor.role, String(actor.id), client);
    const before = await repo.accountById(pool, actor.id);
    if (!(await verifyPassword(before?.password_hash, supplied)).matched) {
      await repo.audit(pool, 'confirmation_failed', actor.role, actor.id, client);
      throw forbidden('The password could not be verified.');
    }
    await transaction(pool, async db => {
      const account = await lockedAccount(db, actor);
      if (account.password_hash !== before.password_hash) throw unauthorized();
      await clearAttempts(db, config, 'confirm', String(actor.id));
      await repo.audit(db, 'admin_confirmed', 'admin', actor.id, client);
    });
    security.issueClaim(res, 'fresh', actor.digest, 300_000);
    respond(res, { fresh: true });
  });
  router.post('/activate/verify', async (req, res) => {
    const { invitation, email } = z.object({ invitation: z.string().trim().regex(tokenPattern),
      email: z.email().max(254) }).strict().parse(req.body);
    const client = network(req);
    await limit(pool, config, 'register', 'student', null, client);
    security.clear(res, 'invitation');
    try {
      const result = await verifyInvitation(pool, invitation, email);
      security.issueClaim(res, 'invitation', result.claim, 600_000);
      respond(res, result.profile);
    } catch (error) {
      if (error instanceof ApiError) await repo.audit(pool, 'registration_failed', 'student', null, client);
      throw error;
    }
  });
  router.post('/activate', async (req, res) => {
    const input = z.object({ ...matching, departmentId: id, yearLevelId: id, sectionId: id })
      .strict().refine(checkMatch, matchIssue).parse(req.body);
    const client = network(req);
    await limit(pool, config, 'register', 'student', null, client);
    try {
      const result = await register(pool, security.claim(req, 'invitation'), input, client);
      security.clear(res, 'invitation');
      respond(res, result, 201);
    } catch (error) {
      if (error instanceof ApiError) await repo.audit(pool, 'registration_failed', 'student', null, client);
      throw error;
    }
  });
  router.post('/recover', async (req, res) => {
    const input = z.object({ identifier, code: z.string().trim().regex(tokenPattern), ...matching })
      .strict().refine(checkMatch, matchIssue).parse(req.body);
    const client = network(req);
    await limit(pool, config, 'recovery', 'account', repo.normalize(input.identifier), client);
    try {
      const result = await recover(pool, config, input.identifier, input.code, input.password, client);
      security.clearSession(res);
      respond(res, result);
    } catch (error) {
      if (error instanceof ApiError) await repo.audit(pool, 'recovery_failed', 'account', null, client);
      throw error;
    }
  });
  function needsStaff(req, _res, next) {
    if (!req.actor) throw unauthorized();
    if (!['faculty', 'hod'].includes(req.actor.role)) throw forbidden();
    next();
  }
  router.get('/department', needsStaff, async (req, res) => {
    const actor = req.actor;
    const choices = await rows(pool, `SELECT d.id,d.code,d.name FROM department d
      LEFT JOIN department_archive a ON a.department_id=d.id WHERE a.department_id IS NULL
      AND (? IS NULL OR d.id=?) ORDER BY d.code`, [actor.departmentId, actor.departmentId]);
    respond(res, { choices, assigned: actor.departmentId, requested: actor.setupDepartmentId, required: actor.setupRequired });
  });
  router.post('/department', needsStaff, async (req, res) => {
    const { departmentId } = z.object({ departmentId: id, confirmed: z.literal(true) }).strict().parse(req.body);
    respond(res, await confirmDepartment(pool, req.actor, departmentId));
  });
  return router;
}

export function accountRoutes(pool, config, security) {
  const router = Router();
  router.use(authenticated());
  router.get('/', async (req, res) => {
    const contact = await one(pool, 'SELECT phone FROM account_contact WHERE account_id=?', [req.actor.id]);
    respond(res, { ...publicIdentity(req.actor), phone: contact?.phone ?? '' });
  });
  router.patch('/contact', async (req, res) => {
    const { phone } = z.object({ phone: z.string().trim().regex(/^(?:\+?[0-9][0-9 ()-]{5,30}[0-9])?$/) }).strict().parse(req.body);
    await transaction(pool, async db => {
      await lockedAccount(db, req.actor);
      if (phone) {
        await rows(db, `INSERT INTO account_contact (account_id,phone) VALUES (?,?)
          ON DUPLICATE KEY UPDATE phone=?`, [req.actor.id, phone, phone]);
      } else await rows(db, 'DELETE FROM account_contact WHERE account_id=?', [req.actor.id]);
      await notify(db, req.actor.id, 'contact_changed');
    });
    respond(res, { phone });
  });
  router.post('/password', async (req, res) => {
    const input = z.object({ current: knownPassword, ...matching }).strict().refine(checkMatch, matchIssue).parse(req.body);
    const client = networkKey(config, req.ip);
    await limit(pool, config, 'password', req.actor.role, String(req.actor.id), client);
    const next = await changePassword(pool, config, req.actor, input.current, input.password, client);
    security.issueSession(res, next, req.actor.role);
    respond(res, { changed: true });
  });
  return router;
}
