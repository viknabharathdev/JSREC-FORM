import { parse } from 'cookie';
import { forbidden, unauthorized } from '../http/contracts.js';
import { equal, sign, token, unsign } from './crypto.js';
import { readIdentity, sessionMinutes } from './service.js';

const path = '/api/v1';

export function security(config, pool) {
  const prefix = config.secure ? '__Secure-' : '';
  const origins = new Set([config.origin]);
  if (!config.secure) origins.add('http://127.0.0.1:' + config.port);
  const base = { path, httpOnly: true, secure: config.secure, sameSite: 'lax' };
  const name = key => prefix + 'jsrec-v2-' + key;
  const set = (res, key, value, maxAge) => res.cookie(name(key), value, { ...base, maxAge });
  const clear = (res, key) => res.clearCookie(name(key), base);

  return {
    async context(req, res, next) {
      const cookies = parse(req.get('cookie') ?? '');
      req.cookieValue = key => cookies[name(key)];
      req.actor = await readIdentity(pool, req.cookieValue('session'));
      res.set('Cache-Control', 'no-store');
      next();
    },
    csrfToken(req, res) {
      const existing = req.cookieValue('csrf');
      const subject = req.actor?.digest ?? 'anonymous';
      if (unsign(config.secret, 'csrf', existing)?.[0] === subject) return existing;
      const age = sessionMinutes(config, req.actor?.role) * 60_000;
      const value = sign(config.secret, 'csrf', [subject, token()], Date.now() + age);
      set(res, 'csrf', value, age);
      return value;
    },
    csrf(req, _res, next) {
      if (['GET', 'HEAD', 'OPTIONS'].includes(req.method)) return next();
      const submitted = req.get('X-CSRF-Token');
      const origin = req.get('origin');
      if ((origin && !origins.has(origin)) || !equal(submitted, req.cookieValue('csrf')) ||
          unsign(config.secret, 'csrf', submitted)?.[0] !== (req.actor?.digest ?? 'anonymous')) {
        throw forbidden('The form session expired. Refresh and try again.');
      }
      next();
    },
    issueSession(res, raw, role) {
      clear(res, 'csrf');
      clear(res, 'fresh');
      clear(res, 'invitation');
      set(res, 'session', raw, sessionMinutes(config, role) * 60_000);
    },
    clearSession(res) {
      for (const key of ['session', 'csrf', 'fresh', 'invitation']) clear(res, key);
    },
    claim(req, key) { return unsign(config.secret, key, req.cookieValue(key)); },
    issueClaim(res, key, value, age) {
      set(res, key, sign(config.secret, key, value, Date.now() + age), age);
    },
    clear,
  };
}

export function authenticated(...roles) {
  return (req, _res, next) => {
    if (!req.actor) throw unauthorized();
    if (roles.length && !roles.includes(req.actor.role)) throw forbidden();
    if (req.actor.setupRequired) throw forbidden('Confirm your department before continuing.');
    next();
  };
}

export function adminScope(scope, security, fresh = false) {
  return (req, _res, next) => {
    if (!req.actor) throw unauthorized();
    if (req.actor.role !== 'admin' || !req.actor.scopes.includes(scope)) throw forbidden();
    if (fresh && security.claim(req, 'fresh') !== req.actor.digest) {
      throw forbidden('Confirm your password before making sensitive changes.');
    }
    next();
  };
}
