import assert from 'node:assert/strict';
import { createHash, pbkdf2Sync, randomBytes } from 'node:crypto';
import test from 'node:test';
import sharp from 'sharp';
import { createApp } from '../src/app.js';
import { loadConfig } from '../src/config.js';
import { database, one, revisionFor, rows, schemaReady } from '../src/db/mysql.js';
import { verifyTidbRuntime } from '../src/db/tidb-grants.js';
import { today } from '../src/domain/time.js';

const schema = process.env.JSREC_V2_TEST_SCHEMA;
if (schema && !/^jsrec_v2_test_[a-z0-9_]+$/.test(schema)) {
  throw new Error('Use a disposable restore named jsrec_v2_test_* for V2 MySQL tests.');
}

test('restored MySQL or TiDB enforces sessions, concurrent submission, fine holds and all three signatures',
  { skip: !schema, timeout: 120_000 }, async t => {
    const config = loadConfig({
      ...process.env, SECRET_KEY: randomBytes(48).toString('hex'), JSREC_ENV: 'testing',
      MYSQL_DATABASE: schema,
    });
    const pool = database(config.database);
    t.after(() => pool.end());
    assert.equal(await schemaReady(pool), true);
    const tidb = config.database.engine === 'tidb';
    const runtimeUser = process.env.JSREC_V2_TEST_RUNTIME_USER;
    const runtimePassword = process.env.JSREC_V2_TEST_RUNTIME_PASSWORD;
    if (tidb) assert.ok(runtimeUser && runtimePassword !== undefined, 'Provide the restricted TiDB test runtime identity.');
    const runtime = tidb ? database({ ...config.database, user: runtimeUser, password: runtimePassword }) : pool;
    if (tidb) {
      t.after(() => runtime.end());
      await verifyTidbRuntime(runtime);
    }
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
    const adminCode = 'ADMIN' + suffix;
    const adminId = await add("INSERT INTO account (identifier,password_hash,role,active) VALUES (?,?,'admin',1)",[adminCode,old]);
    await rows(pool,'INSERT INTO administrator (account_id,name,scopes) VALUES (?,?,?)',
      [adminId,'Synthetic operator','academic,accounts,invitations,settings,audit']);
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

    await assert.rejects(rows(pool, `INSERT INTO mentor_assignment
      (student_id,academic_year_id,mentor_group_id,starts_on) VALUES (?,?,?,?)`,
    [author.studentId, calendar.year, group, day]), { code: 'ER_DUP_ENTRY' });
    await assert.rejects(rows(pool, `INSERT INTO semester_sheet
      (student_id,academic_year_id,semester_id) VALUES (?,?,?)`,
    [author.studentId, calendar.year, calendar.semester]), { code: 'ER_DUP_ENTRY' });

    for (const reviewer of [adviser, head]) {
      const key = randomBytes(16).toString('hex');
      const bytes = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRFwAAAAASUVORK5CYII=', 'base64');
      reviewer.signature = await add(`INSERT INTO signature_version (reviewer_id,storage_key,sha256,created_at,activated_at,active_slot)
        VALUES (?,?,?,UTC_TIMESTAMP(),UTC_TIMESTAMP(),1)`, [reviewer.faculty, key, createHash('sha256').update(bytes).digest('hex')]);
      await rows(pool,'INSERT INTO signature_version_image (version_id,content) VALUES (?,?)',[reviewer.signature,bytes]);
    }

    const server = createApp(config, runtime, () => {}).listen(0, '127.0.0.1');
    await new Promise((resolve, reject) => server.once('listening', resolve).once('error', reject));
    t.after(() => new Promise(resolve => server.close(resolve)));
    const base = `http://127.0.0.1:${server.address().port}/api/v1`;

    function browser() {
      const cookies = new Map();
      let csrf;
      const request = async (path, data, headers = {}, method = data === undefined ? 'GET' : 'POST') => {
        const binary=Buffer.isBuffer(data);
        const response = await fetch(base + path, {
          method,
          headers: { Cookie: [...cookies].map(([key, value]) => `${key}=${value}`).join('; '),
            ...(data === undefined ? {} : { 'Content-Type': binary?'image/png':'application/json', 'X-CSRF-Token': csrf }), ...headers },
          body: data === undefined ? undefined : binary?data:JSON.stringify(data),
        });
        for (const item of response.headers.getSetCookie()) {
          const [key, value] = item.split(';', 1)[0].split('=');
          if (value) cookies.set(key, value);
          else cookies.delete(key);
        }
        const mime=response.headers.get('content-type');
        if(mime?.startsWith('image/')||mime?.startsWith('application/pdf')||mime?.startsWith('text/csv')) {
          return {status:response.status,bytes:Buffer.from(await response.arrayBuffer())};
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

    const guest = browser();
    assert.equal((await guest.request('/ready')).data.v2Revision, revisionFor(pool));
    for (const path of ['/auth/session', '/account', '/admin/explorer', '/faculty/classes', '/hod/students',
      '/student/dashboard', '/reviews/mentor', '/payments/advisor', '/signatures', '/notifications',
      '/records/1', '/semesters/1/download']) {
      assert.equal((await guest.request(path)).status, 401, path);
    }
    assert.equal((await guest.request('/nonexistent')).status, 404);
    const administrator = browser();
    await administrator.login({ role:'admin',code:adminCode });
    assert.equal((await administrator.request('/admin/explorer/initialize',{})).status,403);
    assert.equal((await administrator.request('/auth/confirm',{ password })).status,200);
    for (const path of ['/admin/dashboard', '/admin/explorer', '/admin/catalog/department',
      '/admin/lookup/student', '/admin/accounts', '/admin/invitations', '/admin/settings',
      '/admin/audit', '/admin/audit?kind=authentication', '/admin/roster/template.csv']) {
      assert.equal((await administrator.request(path)).status, 200, path);
    }
    const { next_year: nextYear } = await one(pool,
      'SELECT GREATEST(2100, COALESCE(YEAR(MAX(ends_on)) + 1, 2100)) AS next_year FROM academic_year');
    const future = String(nextYear);
    const academic = await administrator.request('/admin/catalog/year',
      { values:{name:'Synthetic '+suffix,startsOn:future+'-06-01',endsOn:String(Number(future)+1)+'-06-01'} });
    assert.equal(academic.status,201,JSON.stringify(academic.error));
    const category = await administrator.request('/admin/explorer/setup-cse',{yearId:academic.data.id});
    assert.equal(category.status,200,JSON.stringify(category.error));
    assert.equal(category.data.added,6);
    assert.equal((await administrator.request('/admin/explorer/setup-cse',{yearId:academic.data.id})).data.added,0);
    const values = { name:'Even Semester',academicYearId:academic.data.id,startsOn:future+'-12-30',endsOn:String(Number(future)+1)+'-04-30' };
    const trail=[category.data.departmentId,academic.data.id];
    const rejected=await administrator.request('/admin/catalog/semester',{ trail,values:{...values,endsOn:String(Number(future)+1)+'-06-02'} });
    assert.equal(rejected.status,422);
    assert.match(rejected.error.fields.endsOn,/exclusive end/);
    const term=await administrator.request('/admin/catalog/semester',{ trail,values });
    assert.equal(term.status,201,JSON.stringify(term.error));
    assert.equal((await administrator.request('/admin/cohort',
      { semesterId:term.data.id, yearLevelId:level, number:4 },{},'PUT')).status,200);
    assert.equal((await one(pool,'SELECT number FROM semester_number WHERE semester_id=? AND year_level_id=?',
      [term.data.id,level])).number,4);
    const target = await one(pool,'SELECT id FROM class_folder WHERE academic_year_id=? ORDER BY id LIMIT 1',[academic.data.id]);
    const code='ROSTER'+suffix;
    const csv='registration_number,name,college_email,class_id,starts_on,mentor_group_id\n'+
      [code,'Synthetic roster student',code+'@institution.example',target.id,future+'-07-01',''].join(',')+'\n';
    const preview=await administrator.request('/admin/roster/preview',{ csv,classId:target.id });
    assert.equal(preview.status,201,JSON.stringify(preview.error));
    assert.equal(await one(pool,'SELECT id FROM student WHERE registration_number=?',[code]),null);
    assert.equal((await administrator.request(`/admin/roster/${preview.data.draft}/confirm`,{ confirm:true })).status,200);
    assert.equal((await administrator.request(`/admin/roster/${preview.data.draft}/confirm`,{ confirm:true })).status,404);
    assert.ok(await one(pool,'SELECT id FROM student WHERE registration_number=?',[code]));
    assert.equal((await administrator.request('/admin/roster/preview',{ csv:csv+csv.split('\n')[1]+'\n',classId:target.id })).status,422);
    const reviewerChange=await administrator.request('/admin/assignments/advisor/preview',
      { classId:target.id, facultyId:adviser.faculty });
    assert.equal(reviewerChange.status,200);
    assert.equal((await administrator.request('/admin/assignments/advisor/confirm',
      { stamp:reviewerChange.data.stamp })).status,200);
    assert.equal((await one(pool,'SELECT advisor_id FROM class_advisor_assignment WHERE class_folder_id=?',
      [target.id])).advisor_id,adviser.faculty);
    assert.equal((await administrator.request('/admin/assignments/advisor/confirm',
      { stamp:reviewerChange.data.stamp })).status,409);

    const studentSession = browser();
    await studentSession.refresh();
    assert.equal((await studentSession.request('/auth/login/student', { identifier: author.code, password },
      { 'X-CSRF-Token': 'incorrect' })).status, 403);
    assert.equal((await studentSession.request('/auth/login/faculty', { identifier: author.code, password })).status, 401);
    await studentSession.login(author);
    const session = await one(pool, `SELECT TIMESTAMPDIFF(MINUTE,created_at,expires_at) AS minutes
      FROM account_session WHERE account_id=? AND revoked_at IS NULL`, [author.account]);
    assert.equal(Number(session.minutes), config.studentSessionMinutes);
    assert.equal((await studentSession.request('/admin/explorer')).status,403);
    assert.equal((await studentSession.request('/hod/students')).status,403);
    assert.equal((await studentSession.request('/account/contact',{phone:'123'},{},'PATCH')).status,422);
    assert.equal((await studentSession.request('/account/contact',{phone:'+91 90000 00000'},{},'PATCH')).status,200);
    assert.equal((await studentSession.request('/account')).data.phone,'+91 90000 00000');
    assert.equal((await administrator.request(`/admin/catalog/semester/${calendar.semester}/availability`, {pause:true})).status,200);
    assert.equal((await studentSession.request('/student/dashboard')).data.canApply,false);
    assert.equal((await administrator.request(`/admin/catalog/semester/${calendar.semester}/availability`, {pause:false})).status,200);
    assert.equal((await studentSession.request('/student/dashboard')).data.canApply,true);
    assert.match((await one(pool, 'SELECT password_hash FROM account WHERE id=?', [author.account])).password_hash, /^scrypt:/);
    const randomLogin=browser();
    await randomLogin.refresh();
    for(let attempt=0;attempt<5;attempt++) {
      assert.equal((await randomLogin.request('/auth/login/student',{identifier:'UNKNOWN'+suffix,password})).status,401);
    }
    assert.equal((await randomLogin.request('/auth/login/student',{identifier:'UNKNOWN'+suffix,password})).status,429);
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
    assert.equal((await staffSession.request('/faculty/dashboard')).status,200);
    assert.equal((await staffSession.request('/faculty/classes/'+folder)).status,200);
    assert.equal((await hodSession.request('/hod/classes/'+folder)).status,200);
    assert.equal((await wrongHod.request('/hod/classes/'+folder)).status,404);
    for (const [client,paths] of [
      [staffSession, ['/faculty/capabilities','/faculty/options','/faculty/classes','/faculty/groups',
        `/faculty/groups/${group}`,`/faculty/groups/${group}/students/${author.studentId}`,
        '/faculty/records',`/faculty/records/${author.studentId}`,'/reviews/mentor','/payments/advisor','/signatures']],
      [hodSession,['/hod/dashboard','/hod/options','/hod/classes','/hod/students',
        `/hod/classes/${folder}/students/${author.studentId}`,`/hod/students/${author.studentId}`,
        '/hod/faculty','/hod/unassigned','/reviews/hod']],
    ]) {
      for (const path of paths) assert.equal((await client.request(path)).status,200,path);
    }
    const remoteFolder=await add(`INSERT INTO class_folder (academic_year_id,department_id,year_level_id,section_id,name)
      VALUES (?,?,?,?,?)`,[calendar.year,otherDepartment,level,section,'Synthetic cross-department class']);
    const crossCode='CROSS'+suffix;
    const crossStudent=await add('INSERT INTO student (registration_number,name) VALUES (?,?)',[crossCode,'Synthetic cross-department mentee']);
    await rows(pool,'INSERT INTO student_academic_year (student_id,academic_year_id) VALUES (?,?)',[crossStudent,calendar.year]);
    await rows(pool,'INSERT INTO class_enrollment (student_id,academic_year_id,class_folder_id,starts_on) VALUES (?,?,?,?)',
      [crossStudent,calendar.year,remoteFolder,day]);
    assert.equal((await staffSession.request(`/faculty/groups/${group}/lookup?identifier=${crossCode}`)).data.id,crossStudent);
    const assignment=await staffSession.request(`/faculty/groups/${group}/students`,{identifier:crossCode});
    assert.equal(assignment.status,201,JSON.stringify(assignment.error));
    assert.equal((await staffSession.request(`/faculty/groups/${group}/lookup?identifier=${crossCode}`)).status,404);
    const email=crossCode.toLowerCase()+'@institution.example';
    await rows(pool,'INSERT INTO student_registration (student_id,college_email) VALUES (?,?)',[crossStudent,email]);
    const invites=await administrator.request('/admin/invitations',{studentIds:[crossStudent]});
    assert.equal(invites.status,201);
    const invitation=invites.data[0].code;
    const unregistered=browser();
    await unregistered.refresh();
    assert.equal((await unregistered.request('/auth/activate/verify',{invitation,email:'unverified@institution.example'})).status,422);
    const placement=(await unregistered.request('/auth/activate/verify',{invitation,email})).data;
    assert.equal(placement.department_id,otherDepartment);
    const activate={password,confirmation:password,departmentId:otherDepartment,yearLevelId:level,sectionId:section};
    assert.equal((await unregistered.request('/auth/activate',{...activate,departmentId:department})).status,422);
    assert.equal(await one(pool,'SELECT id FROM account WHERE student_id=?',[crossStudent]),null);
    assert.equal((await unregistered.request('/auth/activate',activate)).status,201);
    assert.equal((await unregistered.request('/auth/activate/verify',{invitation,email})).status,422);
    assert.equal((await staffSession.request(`/faculty/groups/${group}/students/${crossStudent}`,{},{},'DELETE')).status,200);
    assert.equal((await one(pool,`SELECT COUNT(*) AS count FROM mentor_assignment
      WHERE student_id=? AND mentor_group_id=? AND ends_on IS NOT NULL`,[crossStudent,group])).count,1);
    assert.equal((await staffSession.request(`/faculty/groups/${group}/lookup?identifier=${crossCode}`)).data.id,crossStudent);
    const input = { kind: 'leave', date: day, description: 'Synthetic test leave' };
    const rejectedApplication=await foreignStudent.request('/student/applications',
      { ...input, description:'Synthetic terminal rejection' });
    assert.equal(rejectedApplication.status,201);
    const rejectedPath=`/reviews/mentor/${rejectedApplication.data.id}/decision`;
    assert.equal((await staffSession.request(rejectedPath,{decision:'reject',remarks:'Synthetic test reason'})).status,200);
    assert.equal((await foreignStudent.request('/student/applications/'+rejectedApplication.data.id)).data.status,'rejected');
    assert.equal((await staffSession.request(rejectedPath,{decision:'approve',signatureVersionId:adviser.signature})).status,409);
    const attempts = await Promise.all([studentSession.request('/student/applications', input),
      studentSession.request('/student/applications', input)]);
    assert.deepEqual(attempts.map(result => result.status).sort(), [201, 409]);
    const application = attempts.find(result => result.status === 201).data.id;
    if (tidb) {
      const insertUnsigned = `INSERT INTO approval_decision
        (application_id,stage,reviewer_id,decision,previous_status,resulting_status,decided_at)
        VALUES (?,'mentor',?,'approve','pending_mentor','pending_advisor',UTC_TIMESTAMP())`;
      await assert.rejects(rows(runtime, insertUnsigned, [application, adviser.faculty]), {code:'ER_CHECK_CONSTRAINT_VIOLATED'});
      await assert.rejects(rows(runtime, insertUnsigned.replace('decided_at)', 'decided_at,legacy_unsigned)')
        .replace('UTC_TIMESTAMP())', 'UTC_TIMESTAMP(),1)'), [application, adviser.faculty]), {code:'ER_COLUMNACCESS_DENIED_ERROR'});
    }
    assert.equal((await foreignStudent.request('/student/applications/' + application)).status, 404);
    const currentSheet=(await studentSession.request('/student/semesters')).data.find(item=>item.semester_id===calendar.semester);
    assert.ok(currentSheet);
    assert.equal((await foreignStudent.request('/student/semesters/'+currentSheet.id)).status,404);
    const record=await studentSession.request('/student/semesters/'+currentSheet.id);
    assert.equal(record.status,200,JSON.stringify(record.error));
    assert.equal(record.data.applications[0].description,input.description);
    assert.equal((await administrator.request('/admin/semesters/'+currentSheet.id)).status,200);
    assert.equal((await staffSession.request('/records/'+currentSheet.id)).status,200);
    assert.equal((await wrongHod.request('/records/'+currentSheet.id)).status,404);
    assert.equal((await wrongHod.request('/reviews/hod/' + application)).status, 404);
    assert.equal((await hodSession.request(`/reviews/hod/${application}/decision`,
      { decision: 'approve', signatureVersionId: head.signature })).status, 409);
    const fineInput={ amount:'125',reason:'Student did not inform the advisor' };
    assert.equal((await staffSession.request(`/reviews/mentor/${application}/fine`,fineInput)).status,403);
    assert.equal((await staffSession.request(`/reviews/mentor/${application}/decision`,
      { decision:'reject',remarks:'' })).status,422);
    const approveMentor=()=>staffSession.request(`/reviews/mentor/${application}/decision`,{ decision:'approve',signatureVersionId:adviser.signature });
    assert.deepEqual((await Promise.all([approveMentor(),approveMentor()])).map(result=>result.status).sort(),[200,409]);
    const fine=await staffSession.request(`/reviews/advisor/${application}/fine`,fineInput);
    assert.equal(fine.status,201,JSON.stringify(fine.error));
    const approveAdvisor=()=>staffSession.request(`/reviews/advisor/${application}/decision`,{ decision:'approve',signatureVersionId:adviser.signature });
    assert.equal((await approveAdvisor()).status,409);
    const declare = () => studentSession.request(`/student/fines/${fine.data.id}/payment`, { method:'cash',paymentDate:day });
    assert.deepEqual((await Promise.all([declare(), declare()])).map(result=>result.status).sort(),[201,409]);
    const payment=(await staffSession.request(`/payments/advisor/${fine.data.id}`)).data.payments[0].id;
    const verify = () => staffSession.request(`/payments/advisor/${fine.data.id}/verification`, { decision:'verified',declarationId:payment });
    assert.deepEqual((await Promise.all([verify(), verify()])).map(result=>result.status).sort(),[200,409]);
    assert.equal((await studentSession.request('/student/applications/'+application)).data.status,'pending_advisor');
    assert.equal((await approveAdvisor()).status,200);
    assert.equal((await hodSession.request(`/reviews/hod/${application}/decision`,{ decision:'approve',signatureVersionId:head.signature })).status,200);
    const result = (await studentSession.request('/student/applications/' + application)).data;
    assert.equal(result.status, 'approved');
    assert.deepEqual(result.decisions.map(decision => decision.stage), ['mentor', 'advisor', 'hod']);
    assert.ok(result.decisions.every(decision => decision.signature_version_id && /Z$/.test(decision.decided_at)));
    const before=(await studentSession.request(`/student/applications/${application}/signatures/mentor`)).bytes;
    const png=await sharp({create:{width:80,height:32,channels:3,background:'navy'}}).png().toBuffer();
    const updated=await staffSession.request('/signatures',png);
    assert.equal(updated.status,201,JSON.stringify(updated.error));
    assert.notEqual(updated.data.id,adviser.signature);
    const after=(await studentSession.request(`/student/applications/${application}/signatures/mentor`)).bytes;
    assert.deepEqual(before,after);
    const immutableError = error => (tidb ? ['ER_TABLEACCESS_DENIED_ERROR', 'ER_COLUMNACCESS_DENIED_ERROR']
      : ['ER_SIGNAL_EXCEPTION']).includes(error.code);
    await assert.rejects(rows(runtime,'UPDATE signature_version_image SET content=content WHERE version_id=?',[adviser.signature]),
      immutableError);
    await assert.rejects(rows(runtime,'UPDATE approval_decision SET remarks=remarks WHERE application_id=?',[application]),
      immutableError);
    if (tidb) {
      await assert.rejects(rows(runtime, 'UPDATE signature_version SET sha256=sha256 WHERE id=?', [adviser.signature]),
        {code:'ER_COLUMNACCESS_DENIED_ERROR'});
      await assert.rejects(rows(runtime, 'DELETE FROM payment_verification WHERE declaration_id=?', [payment]),
        immutableError);
    }
    assert.equal((await foreignStudent.request(`/student/applications/${application}/signatures/mentor`)).status,404);
    assert.equal((await wrongHod.request(`/signatures/review/hod/${application}/mentor`)).status,404);
    const notices = (await studentSession.request('/notifications')).data;
    assert.ok(notices.length);
    assert.equal((await foreignStudent.request(`/notifications/${notices[0].id}/read`,{})).status,404);
    assert.equal((await studentSession.request(`/notifications/${notices[0].id}/read`,{})).status,200);
    assert.equal((await studentSession.request('/notifications/read-all',{})).status,200);
    assert.equal((await studentSession.request('/notifications/summary')).data.unread,0);

    const previewPdf=await studentSession.request(`/semesters/${currentSheet.id}/preview`);
    assert.equal(previewPdf.status,200,JSON.stringify(previewPdf.error));
    assert.equal(previewPdf.bytes.subarray(0,4).toString(),'%PDF');
    assert.equal((await foreignStudent.request(`/semesters/${currentSheet.id}/preview`)).status,404);
    assert.equal((await wrongHod.request(`/semesters/${currentSheet.id}/preview`)).status,404);
    assert.equal((await studentSession.request(`/semesters/${currentSheet.id}/download`)).status,404);
    const enable=await staffSession.request(`/faculty/classes/${folder}/pdf-permissions`,
      { scope:'selected',termId:calendar.semester,enabled:true,confirmed:true,sheetIds:[currentSheet.id] });
    assert.equal(enable.status,409);
    const previousYear=await add('INSERT INTO academic_year (name,starts_on,ends_on) VALUES (?,?,?)',
      ['Archived sample '+suffix,'2000-06-01','2001-06-01']);
    const previousTerm=await add('INSERT INTO semester (academic_year_id,name,starts_on,ends_on) VALUES (?,?,?,?)',
      [previousYear,'Odd Semester','2000-06-01','2000-12-01']);
    const archiveFolder=await add('INSERT INTO class_folder (academic_year_id,department_id,year_level_id,section_id,name) VALUES (?,?,?,?,?)',
      [previousYear,department,level,section,'Historical test class']);
    await rows(pool,'INSERT INTO class_advisor_assignment (class_folder_id,advisor_id,starts_on) VALUES (?,?,?)',[archiveFolder,adviser.faculty,'2000-06-01']);
    await rows(pool,'INSERT INTO student_academic_year (student_id,academic_year_id) VALUES (?,?)',[author.studentId,previousYear]);
    await rows(pool,'INSERT INTO class_enrollment (student_id,academic_year_id,class_folder_id,starts_on) VALUES (?,?,?,?)',
      [author.studentId,previousYear,archiveFolder,'2000-06-01']);
    const archivedSheet=await add('INSERT INTO semester_sheet (student_id,academic_year_id,semester_id) VALUES (?,?,?)',
      [author.studentId,previousYear,previousTerm]);
    const permissionPath=`/faculty/classes/${archiveFolder}/pdf-permissions`;
    assert.equal((await staffSession.request(permissionPath)).status,200);
    const setPermission=async enabled=>staffSession.request(permissionPath,
      {scope:'selected',termId:previousTerm,enabled,confirmed:true,sheetIds:[archivedSheet]});
    assert.equal((await setPermission(true)).status,200);
    assert.equal((await studentSession.request(`/semesters/${archivedSheet}/download`)).status,200);
    assert.equal((await setPermission(false)).status,200);
    assert.equal((await studentSession.request(`/semesters/${archivedSheet}/download`)).status,404);
    const actions=await rows(pool,'SELECT action FROM semester_pdf_event WHERE sheet_id=? ORDER BY id',[archivedSheet]);
    assert.deepEqual(actions.map(event=>event.action),['enable','download','disable']);

    for (const kind of ['leave','od']) {
      const more = await Promise.all(Array.from({length:7},(_,index)=>studentSession.request('/student/applications',
        { kind,date:day,description:'Synthetic separate allowance '+index })));
      assert.equal(more.filter(item=>item.status===201).length,kind==='leave'?5:6);
      assert.equal(more.filter(item=>item.status===409).length,kind==='leave'?2:1);
    }
    const recovered=await administrator.request(`/admin/accounts/${other.account}/recovery`,{});
    assert.equal(recovered.status,201);
    await rows(pool,'UPDATE account_recovery SET expires_at=UTC_TIMESTAMP()-INTERVAL 1 MINUTE WHERE account_id=?',[other.account]);
    const reset=browser();
    await reset.refresh();
    const replacement=randomBytes(20).toString('hex');
    const change={identifier:other.code,code:recovered.data.code,password:replacement,confirmation:replacement};
    assert.equal((await reset.request('/auth/recover',change)).status,422);
    const reissued=await administrator.request(`/admin/accounts/${other.account}/recovery`,{});
    assert.equal((await reset.request('/auth/recover',{...change,code:reissued.data.code})).status,200);
    assert.equal((await foreignStudent.request('/auth/session')).status,401);
    await reset.refresh();
    assert.equal((await reset.request('/auth/recover',{...change,code:reissued.data.code})).status,422);
    await rows(pool, 'UPDATE account SET active=0 WHERE id=?', [author.account]);
    assert.equal((await studentSession.request('/student/dashboard')).status, 401);
  });
