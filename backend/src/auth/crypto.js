import { createHash, createHmac, pbkdf2, randomBytes, scrypt, timingSafeEqual } from 'node:crypto';
import { promisify } from 'node:util';

const runScrypt = promisify(scrypt);
const runPbkdf2 = promisify(pbkdf2);
const current = 'scrypt:32768:8:1';
const scryptOptions = { N: 32768, r: 8, p: 1, maxmem: 96 * 1024 * 1024 };
const safeSalt = /^[A-Za-z0-9]{1,64}$/;
const dummy = `${current}$notAnAccountSalt$${'0'.repeat(128)}`;
export const tokenPattern = /^[A-Za-z0-9_-]{43}$/;
export const token = () => randomBytes(32).toString('base64url');
export const digest = value => createHash('sha256').update(value).digest('hex');
export const purposeKey = (secret, purpose, value) => createHmac('sha256', secret).update(`${purpose}:${value}`).digest('hex');

export function equal(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') return false;
  const left = Buffer.from(a);
  const right = Buffer.from(b);
  return left.length === right.length && timingSafeEqual(left, right);
}

export async function hashPassword(password) {
  const salt = randomBytes(12).toString('hex');
  const hash = await runScrypt(password, salt, 64, scryptOptions);
  return `${current}$${salt}$${hash.toString('hex')}`;
}

export async function verifyPassword(stored, password) {
  const candidate = typeof password === 'string' && Array.from(password).length <= 256 ? password : '';
  const [format, salt, expected, extra] = typeof stored === 'string' ? stored.split('$') : [];
  if (extra === undefined && salt && safeSalt.test(salt) && expected) {
    if (format === current && /^[0-9a-f]{128}$/.test(expected)) {
      const actual = await runScrypt(candidate, salt, 64, scryptOptions);
      return { matched: equal(actual.toString('hex'), expected), upgrade: false };
    }
    const pbkdf = /^pbkdf2:(sha256|sha512):([1-9][0-9]{0,6})$/.exec(format);
    if (pbkdf && Number(pbkdf[2]) <= 2_000_000 &&
        (pbkdf[1] === 'sha256' ? /^[0-9a-f]{64}$/ : /^[0-9a-f]{128}$/).test(expected)) {
      const actual = await runPbkdf2(candidate, salt, Number(pbkdf[2]), expected.length / 2, pbkdf[1]);
      const matched = equal(actual.toString('hex'), expected);
      return { matched, upgrade: matched };
    }
  }
  await runScrypt(candidate, dummy.split('$')[1], 64, scryptOptions);
  return { matched: false, upgrade: false };
}

export function sign(secret, purpose, value, expires) {
  const encoded = Buffer.from(JSON.stringify([value, expires])).toString('base64url');
  return `${encoded}.${purposeKey(secret, purpose, encoded)}`;
}

export function unsign(secret, purpose, signed) {
  if (!/^[A-Za-z0-9_-]{1,512}\.[0-9a-f]{64}$/.test(signed ?? '')) return null;
  const [encoded, mac] = signed.split('.');
  if (!equal(mac, purposeKey(secret, purpose, encoded))) return null;
  const [value, expires] = JSON.parse(Buffer.from(encoded, 'base64url').toString());
  return expires > Date.now() ? value : null;
}
