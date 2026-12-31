import { readFileSync } from 'node:fs';
import { isIP } from 'node:net';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { z } from 'zod';

const root = fileURLToPath(new URL('../../', import.meta.url));
const integer = (fallback, min, max) => z.coerce.number().int().min(min).max(max).default(fallback);
const environment = z.object({
  JSREC_ENV: z.enum(['development', 'testing', 'production']).default('development'),
  SECRET_KEY: z.string().min(32),
  JSREC_DB_ENGINE: z.enum(['mysql', 'tidb']).default('mysql'),
  MYSQL_HOST: z.string().min(1),
  MYSQL_PORT: integer(undefined, 1, 65535).optional(),
  MYSQL_USER: z.string().min(1),
  MYSQL_PASSWORD: z.string(),
  MYSQL_DATABASE: z.string().min(1),
  MYSQL_SSL_CA: z.string().optional(),
  MYSQL_POOL_SIZE: integer(10, 1, 50),
  JSREC_HOST: z.string().default('127.0.0.1'),
  JSREC_PORT: integer(5000, 1, 65535),
  JSREC_PUBLIC_ORIGIN: z.url().optional(),
  JSREC_TRUSTED_PROXY_HOPS: integer(0, 0, 5),
  JSREC_AUTH_SESSION_MINUTES: integer(480, 5, 1440),
  JSREC_STUDENT_SESSION_MINUTES: integer(14400, 5, 14400),
  JSREC_AUTH_NETWORK_ATTEMPTS: integer(120, 10, 10000),
  JSREC_POLL_SECONDS: integer(30, 0, 300).refine(value => value === 0 || value >= 5),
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
  const tidb = e.JSREC_DB_ENGINE === 'tidb';
  if (tidb && isIP(e.MYSQL_HOST)) {
    throw new Error('Set MYSQL_HOST to the TiDB endpoint hostname for TLS identity verification.');
  }
  if (!tidb && secure && !['localhost', '127.0.0.1', '::1'].includes(e.MYSQL_HOST) && !e.MYSQL_SSL_CA) {
    throw new Error('Set MYSQL_SSL_CA for a remote production MySQL server.');
  }
  const ca = e.MYSQL_SSL_CA ? readFileSync(e.MYSQL_SSL_CA) : undefined;
  const ssl = tidb || ca ? { ca, rejectUnauthorized: true, verifyIdentity: true, minVersion: 'TLSv1.2' } : undefined;

  return {
    secure, secret: e.SECRET_KEY, host: e.JSREC_HOST, port: e.JSREC_PORT,
    origin: origin.origin, trustedHops: e.JSREC_TRUSTED_PROXY_HOPS,
    sessionMinutes: e.JSREC_AUTH_SESSION_MINUTES, networkAttempts: e.JSREC_AUTH_NETWORK_ATTEMPTS,
    studentSessionMinutes: e.JSREC_STUDENT_SESSION_MINUTES,
    fineMax: e.JSREC_FINE_MAX_AMOUNT, pollSeconds: e.JSREC_POLL_SECONDS,
    signatureDirectory: resolve(root, e.JSREC_SIGNATURE_DIRECTORY ?? 'instance/signatures'),
    staticDirectory: resolve(root, 'frontend/dist'),
    database: {
      engine: e.JSREC_DB_ENGINE, host: e.MYSQL_HOST, port: e.MYSQL_PORT ?? (tidb ? 4000 : 3306),
      user: e.MYSQL_USER, database: e.MYSQL_DATABASE, password: e.MYSQL_PASSWORD,
      connectionLimit: e.MYSQL_POOL_SIZE, ssl,
    },
  };
}
