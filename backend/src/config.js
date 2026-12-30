import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { z } from 'zod';

const root = fileURLToPath(new URL('../../', import.meta.url));
const integer = (fallback, min, max) => z.coerce.number().int().min(min).max(max).default(fallback);
const environment = z.object({
  JSREC_ENV: z.enum(['development', 'testing', 'production']).default('development'),
  SECRET_KEY: z.string().min(32),
  MYSQL_HOST: z.string().min(1),
  MYSQL_PORT: integer(3306, 1, 65535),
  MYSQL_USER: z.string().min(1),
  MYSQL_PASSWORD: z.string(),
  MYSQL_DATABASE: z.string().min(1),
  MYSQL_SSL_CA: z.string().optional(),
  JSREC_HOST: z.string().default('127.0.0.1'),
  JSREC_PORT: integer(5000, 1, 65535),
  JSREC_PUBLIC_ORIGIN: z.url().optional(),
  JSREC_TRUSTED_PROXY_HOPS: integer(0, 0, 5),
  JSREC_AUTH_SESSION_MINUTES: integer(480, 5, 1440),
  JSREC_AUTH_NETWORK_ATTEMPTS: integer(120, 10, 10000),
  JSREC_SEMESTER_ALLOWANCE: integer(6, 0, 999999999),
  JSREC_LEAVE_ALLOWANCE: integer(undefined, 0, 999999999).optional(),
  JSREC_OD_ALLOWANCE: integer(undefined, 0, 999999999).optional(),
  JSREC_FINE_MAX_AMOUNT: z.string().regex(/^[0-9]{1,8}(?:\.[0-9]{1,2})?$/).refine(value => Number(value) > 0).default('99999999.99'),
  JSREC_SIGNATURE_DIRECTORY: z.string().min(1).optional(),
});

export function loadConfig(env = process.env) {
  const parsed = environment.safeParse(env);
  if (!parsed.success) {
    const keys = [...new Set(parsed.error.issues.map(issue => issue.path.join('.')))];
    throw new Error(`Check these environment variables in .env: ${keys.join(', ')}.`);
  }
  const e = parsed.data;
  const secure = e.JSREC_ENV === 'production';
  const origin = new URL(e.JSREC_PUBLIC_ORIGIN ?? 'http://127.0.0.1:5173');
  if (origin.href !== origin.origin + '/' || (secure && origin.protocol !== 'https:')) {
    throw new Error('Set JSREC_PUBLIC_ORIGIN to the website origin. Production requires an HTTPS origin.');
  }
  if (secure && !['localhost', '127.0.0.1', '::1'].includes(e.MYSQL_HOST) && !e.MYSQL_SSL_CA) {
    throw new Error('Set MYSQL_SSL_CA for a remote production MySQL server.');
  }
  if (secure && !e.JSREC_SIGNATURE_DIRECTORY) {
    throw new Error('Set JSREC_SIGNATURE_DIRECTORY to the private persistent signature directory.');
  }
  if ((e.JSREC_LEAVE_ALLOWANCE === undefined) !== (e.JSREC_OD_ALLOWANCE === undefined)) {
    throw new Error('Set both JSREC_LEAVE_ALLOWANCE and JSREC_OD_ALLOWANCE or omit both.');
  }

  return {
    secure, secret: e.SECRET_KEY, host: e.JSREC_HOST, port: e.JSREC_PORT,
    origin: origin.origin, trustedHops: e.JSREC_TRUSTED_PROXY_HOPS,
    sessionMinutes: e.JSREC_AUTH_SESSION_MINUTES, networkAttempts: e.JSREC_AUTH_NETWORK_ATTEMPTS,
    allowance: e.JSREC_SEMESTER_ALLOWANCE, fineMax: e.JSREC_FINE_MAX_AMOUNT,
    typeAllowance: e.JSREC_LEAVE_ALLOWANCE === undefined ? null : { leave: e.JSREC_LEAVE_ALLOWANCE, od: e.JSREC_OD_ALLOWANCE },
    signatureDirectory: resolve(root, e.JSREC_SIGNATURE_DIRECTORY ?? 'instance/signatures'),
    staticDirectory: resolve(root, 'frontend/dist'),
    database: {
      host: e.MYSQL_HOST, port: e.MYSQL_PORT, user: e.MYSQL_USER,
      database: e.MYSQL_DATABASE, password: e.MYSQL_PASSWORD,
      ssl: e.MYSQL_SSL_CA ? { ca: readFileSync(e.MYSQL_SSL_CA), rejectUnauthorized: true, verifyIdentity: true } : undefined,
    },
  };
}
