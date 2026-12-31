import assert from 'node:assert/strict';
import { pbkdf2Sync, randomBytes, scryptSync } from 'node:crypto';
import test from 'node:test';
import { hashPassword, sign, unsign, verifyPassword } from '../src/auth/crypto.js';
import { loadConfig } from '../src/config.js';
import { requestDigest } from '../src/domain/workflow.js';

test('TiDB requires verified TLS and student sessions default to ten days', () => {
  const env = { JSREC_DB_ENGINE: 'tidb', MYSQL_HOST: 'cluster.example.test', MYSQL_USER: 'qa',
    MYSQL_DATABASE: 'qa', MYSQL_PASSWORD: '', SECRET_KEY: randomBytes(32).toString('hex') };
  const config = loadConfig(env);
  assert.equal(config.studentSessionMinutes, 14400);
  assert.equal(config.sessionMinutes, 480);
  assert.equal(config.database.port, 4000);
  assert.equal(config.database.ssl.rejectUnauthorized, true);
  assert.equal(config.database.ssl.verifyIdentity, true);
  assert.throws(() => loadConfig({ ...env, MYSQL_HOST: '127.0.0.1' }), /hostname/);
  assert.throws(() => loadConfig({ ...env, JSREC_STUDENT_SESSION_MINUTES: '14401' }), /JSREC_STUDENT_SESSION_MINUTES/);
});

test('checks Werkzeug scrypt and PBKDF2 and upgrades the older hash on successful verification', async () => {
  const password = randomBytes(24).toString('hex') + 'தமிழ்';
  const salt = 'SyntheticWerkzeugSalt';
  const legacy = pbkdf2Sync(password, salt, 600000, 32, 'sha256').toString('hex');
  const scrypt = scryptSync(password, salt, 64, { N: 32768, r: 8, p: 1, maxmem: 64 * 1024 * 1024 }).toString('hex');
  assert.deepEqual(await verifyPassword('pbkdf2:sha256:600000$' + salt + '$' + legacy, password),
    { matched: true, upgrade: true });
  assert.deepEqual(await verifyPassword('scrypt:32768:8:1$' + salt + '$' + scrypt, password),
    { matched: true, upgrade: false });
  assert.equal((await verifyPassword('pbkdf2:sha256:99999999$' + salt + '$' + legacy, password)).matched, false);
  const updated = await hashPassword(password);
  assert.equal((await verifyPassword(updated, password + 'x')).matched, false);
  assert.equal((await verifyPassword(updated, password)).matched, true);
});

test('authentication claims are purpose-bound, expire, and reject modifications', () => {
  const secret = randomBytes(48).toString('hex');
  const fresh = sign(secret, 'fresh', 'test-session', Date.now() + 10000);
  assert.equal(unsign(secret, 'fresh', fresh), 'test-session');
  assert.equal(unsign(secret, 'invitation', fresh), null);
  assert.equal(unsign(secret, 'fresh', fresh.slice(1)), null);
  assert.equal(unsign(secret, 'fresh', sign(secret, 'fresh', 'test-session', Date.now() - 500)), null);
});

test('existing V1 duplicate fingerprints survive case folding and Unicode', () => {
  // Recorded using Python's json.dumps, str.split, str.casefold and hashlib.sha256.
  assert.equal(requestDigest('od', '2026-12-01', '2026-12-02', 'அரங்கு ß'),
    'e367762239d3607dac0098e794a995c4fc323604f4e6c4e3fd59ca2931d8dfea');
  assert.equal(requestDigest('od', '2026-12-01', '2026-12-02', 'அரங்கு\u0085SS'),
    'e367762239d3607dac0098e794a995c4fc323604f4e6c4e3fd59ca2931d8dfea');
});
