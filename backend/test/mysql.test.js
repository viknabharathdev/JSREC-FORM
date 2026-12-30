import assert from 'node:assert/strict';
import { createHash, pbkdf2Sync, randomBytes } from 'node:crypto';
import { mkdtemp, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { createApp } from '../src/app.js';
import { loadConfig } from '../src/config.js';
import { database, one, rows, schemaReady } from '../src/db/mysql.js';
import { today } from '../src/domain/time.js';

const schema = process.env.JSREC_V2_TEST_SCHEMA;
if (schema && !/^jsrec_v2_test_[a-z0-9_]+$/.test(schema)) {
  throw new Error('Use a disposable restore named jsrec_v2_test_* for V2 MySQL tests.');
}

test('restored MySQL 8.4 enforces sessions, concurrent submission, fine holds and all three signatures',
  { skip: !schema, timeout: 60_000 }, async t => {
    const signatureDirectory = await mkdtemp(join(tmpdir(), 'jsrec-v2-signatures-'));
    const config = loadConfig({
      ...process.env, SECRET_KEY: randomBytes(48).toString('hex'), JSREC_ENV: 'testing',
      MYSQL_DATABASE: schema, JSREC_SIGNATURE_DIRECTORY: signatureDirectory,
    });
    const pool = database(config.database);
    t.after(() => pool.end());
    t.after(() => rm(signatureDirectory, { force: true, recursive: true }));
    assert.equal(await schemaReady(pool), true);
    const suffix = randomBytes(5).toString('hex').toUpperCase();
    const password = randomBytes(20).toString('hex');
    const salt = 'SyntheticLegacySalt';
    const old = 'pbkdf2:sha256:300000$' + salt + '$' + pbkdf2Sync(password, salt, 300000, 32, 'sha256').toString('hex');
    const day = today();
    const calendar = await one(pool, `SELECT y.id AS year,se.id AS semester
      FROM academic_year y JOIN semester se ON se.academic_year_id=y.id
      WHERE y.starts_on<=? AND y.ends_on>? AND se.starts_on<=? AND se.ends_on>? LIMIT 1`, [day, day, day, day]);
    assert.ok(calendar, 'Restore a synthetic V1 fixture with an active semester');
    const add = async (sql, values) => (await rows(pool, sql, values)).insertId;
    const department = await add('INSERT INTO department (code,name) VALUES (?,?)', ['T' + suffix, 'Synthetic testing department']);
    const otherDepartment = await add('INSERT INTO department (code,name) VALUES (?,?)', ['X' + suffix, 'Synthetic separate department']);
    const level = (await one(pool, 'SELECT id FROM year_level LIMIT 1')).id;
    const section = (await one(pool, 'SELECT id FROM section LIMIT 1')).id;
    const folder = await add(`INSERT INTO class_folder (academic_year_id,department_id,year_level_id,section_id,name)
      VALUES (?,?,?,?,?)`, [calendar.year, department, level, section, 'Synthetic test class']);
    const staff = async (role, prefix, departmentId) => {
      const code = prefix + suffix;
      const faculty = await add('INSERT INTO faculty (staff_code,name) VALUES (?,?)', [code, 'Synthetic ' + prefix]);
      const account = await add(`INSERT INTO account (identifier,password_hash,role,faculty_id,department_id,active,mentor_enabled)
        VALUES (?,?,?,?,?,1,?)`, [code, old, role, faculty, departmentId, role === 'faculty']);
      if (role === 'hod') await rows(pool, 'INSERT INTO department_hod (department_id,faculty_id) VALUES (?,?)', [departmentId, faculty]);
      return { role, code, faculty, account, departmentId };
    };
    const adviser = await staff('faculty', 'FAC', department);
    const head = await staff('hod', 'HOD', department);
    const otherHead = await staff('hod', 'OTHOD', otherDepartment);
    const group = await add('INSERT INTO mentor_group (academic_year_id,mentor_id,name) VALUES (?,?,?)',
      [calendar.year, adviser.faculty, 'Synthetic test group']);
    await rows(pool, 'INSERT INTO class_advisor_assignment (class_folder_id,advisor_id,starts_on) VALUES (?,?,?)',
      [folder, adviser.faculty, day]);
    const student = async prefix => {
      const code = prefix + suffix;
      const studentId = await add('INSERT INTO student (registration_number,name) VALUES (?,?)', [code, 'Synthetic test student']);
      const account = await add("INSERT INTO account (identifier,password_hash,role,student_id,active) VALUES (?,?,'student',?,1)",
        [code, old, studentId]);
      await rows(pool, 'INSERT INTO student_academic_year (student_id,academic_year_id) VALUES (?,?)', [studentId, calendar.year]);
      await rows(pool, 'INSERT INTO class_enrollment (student_id,academic_year_id,class_folder_id,starts_on) VALUES (?,?,?,?)',
        [studentId, calendar.year, folder, day]);
      await rows(pool, 'INSERT INTO mentor_assignment (student_id,academic_year_id,mentor_group_id,starts_on) VALUES (?,?,?,?)',
        [studentId, calendar.year, group, day]);
      await rows(pool, 'INSERT INTO semester_sheet (student_id,academic_year_id,semester_id) VALUES (?,?,?)',
        [studentId, calendar.year, calendar.semester]);
      return { role: 'student', code, account, studentId };
    };
    const author = await student('REG');
    const other = await student('ALT');

    for (const reviewer of [adviser, head]) {
      const key = randomBytes(16).toString('hex');
      const bytes = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRFwAAAAASUVORK5CYII=', 'base64');
      await writeFile(join(signatureDirectory, key + '.png'), bytes);
      reviewer.signature = await add(`INSERT INTO signature_version (reviewer_id,storage_key,sha256,created_at,activated_at,active_slot)
        VALUES (?,?,?,UTC_TIMESTAMP(),UTC_TIMESTAMP(),1)`, [reviewer.faculty, key, createHash('sha256').update(bytes).digest('hex')]);
    }

    const server = createApp(config, pool, () => {}).listen(0, '127.0.0.1');
    await new Promise((resolve, reject) => server.once('listening', resolve).once('error', reject));
    t.after(() => new Promise(resolve => server.close(resolve)));
    const base = `http://127.0.0.1:${server.address().port}/api/v1`;

    function browser() {
      const cookies = new Map();
      let csrf;
      const request = async (path, data, headers = {}) => {
        const response = await fetch(base + path, {
          method: data === undefined ? 'GET' : 'POST',
          headers: { Cookie: [...cookies].map(([key, value]) => `${key}=${value}`).join('; '),
            ...(data === undefined ? {} : { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf }), ...headers },
          body: data === undefined ? undefined : JSON.stringify(data),
        });
        for (const item of response.headers.getSetCookie()) {
          const [key, value] = item.split(';', 1)[0].split('=');
          if (value) cookies.set(key, value);
          else cookies.delete(key);
        }
        return { status: response.status, ...(await response.json()) };
      };
      const refresh = async () => { csrf = (await request('/auth/csrf')).data.csrf; };
      const login = async identity => {
        await refresh();
        assert.equal((await request('/auth/login/' + identity.role, { identifier: identity.code, password })).status, 200);
        await refresh();
      };
      return { request, refresh, login };
    }

    const studentSession = browser();
    await studentSession.refresh();
    assert.equal((await studentSession.request('/auth/login/student', { identifier: author.code, password },
      { 'X-CSRF-Token': 'incorrect' })).status, 403);
    assert.equal((await studentSession.request('/auth/login/faculty', { identifier: author.code, password })).status, 401);
    await studentSession.login(author);
    assert.match((await one(pool, 'SELECT password_hash FROM account WHERE id=?', [author.account])).password_hash, /^scrypt:/);
    const foreignStudent = browser();
    await foreignStudent.login(other);
    const staffSession = browser();
    const hodSession = browser();
    const wrongHod = browser();
    for (const [session, actor] of [[staffSession, adviser], [hodSession, head], [wrongHod, otherHead]]) {
      await session.login(actor);
      assert.equal((await session.request('/notifications')).status, 403);
      assert.equal((await session.request('/auth/department', { departmentId: actor.departmentId, confirmed: true })).status, 200);
    }
    const input = { kind: 'leave', fromDate: day, toDate: day, description: 'Synthetic test leave',
      mentorInformed: false, advisorInformed: true };
    const attempts = await Promise.all([studentSession.request('/student/applications', input),
      studentSession.request('/student/applications', input)]);
    assert.deepEqual(attempts.map(result => result.status).sort(), [201, 409]);
    const application = attempts.find(result => result.status === 201).data.id;
    assert.equal((await foreignStudent.request('/student/applications/' + application)).status, 404);
    assert.equal((await wrongHod.request('/reviews/hod/' + application)).status, 404);
    assert.equal((await hodSession.request(`/reviews/hod/${application}/decision`,
      { decision: 'approve', signatureVersionId: head.signature })).status, 409);
    const fine = await staffSession.request(`/reviews/mentor/${application}/fine`, { amount: '125', reason: 'Offline review' });
    assert.equal(fine.status, 201, JSON.stringify(fine.error));
    assert.equal((await staffSession.request(`/reviews/mentor/${application}/decision`,
      { decision: 'approve', signatureVersionId: adviser.signature })).status, 409);
    assert.equal((await studentSession.request(`/student/fines/${fine.data.id}/payment`,
      { method: 'cash', paymentDate: day })).status, 201);
    const payment = (await staffSession.request(`/payments/mentor/${fine.data.id}`)).data.payments[0].id;
    assert.equal((await staffSession.request(`/payments/mentor/${fine.data.id}/verification`,
      { decision: 'verified', declarationId: payment })).status, 200);
    assert.equal((await studentSession.request('/student/applications/' + application)).data.status, 'pending_mentor');
    for (const role of ['mentor', 'advisor', 'hod']) {
      const session = role === 'hod' ? hodSession : staffSession;
      const signatureVersionId = role === 'hod' ? head.signature : adviser.signature;
      const decide = () => session.request(`/reviews/${role}/${application}/decision`, { decision: 'approve', signatureVersionId });
      if (role === 'mentor') assert.deepEqual((await Promise.all([decide(), decide()])).map(result => result.status).sort(), [200, 409]);
      else assert.equal((await decide()).status, 200);
    }
    const result = (await studentSession.request('/student/applications/' + application)).data;
    assert.equal(result.status, 'approved');
    assert.deepEqual(result.decisions.map(decision => decision.stage), ['mentor', 'advisor', 'hod']);
    assert.ok(result.decisions.every(decision => decision.signature_version_id && /Z$/.test(decision.decided_at)));
    await rows(pool, 'UPDATE account SET active=0 WHERE id=?', [author.account]);
    assert.equal((await studentSession.request('/student/dashboard')).status, 401);
  });
