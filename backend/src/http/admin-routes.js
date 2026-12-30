import { Router } from 'express';
import { parse } from 'csv-parse/sync';
import { z } from 'zod';
import { hashPassword, sign, unsign } from '../auth/crypto.js';
import { adminScope, authenticated } from '../auth/http.js';
import { password } from '../auth/routes.js';
import { one, rows } from '../db/mysql.js';
import { academicWrite, calendarPeriod, catalog, createClass, departments, enroll, explore, getCatalog,
  initialize, reconcileDepartment, resolveTrail, setArchive, setupCse, withCalendarLock } from '../domain/academic.js';
import { accountStatus, facultyPermissions, invitationState, issueInvitation, issueRecovery, provision, revokeInvitation } from '../domain/admin-accounts.js';
import { applyAssignment, assignmentSnapshot, reroute, rerouteSnapshot } from '../domain/assignments.js';
import { auditAdmin } from '../domain/events.js';
import { like, settings, timestampFields } from '../domain/queries.js';
import { semester, sheetEntries } from '../domain/records.js';
import { today } from '../domain/time.js';
import { conflict, date, id, invalid, notFound, pageQuery, paginated, respond } from './contracts.js';

const field = length => z.string().trim().min(1).max(length);
const year = z.object({ name: field(32), startsOn: date, endsOn: date }).strict();
const period = year.extend({ name: field(48), academicYearId: id });
const placement = z.object({ name: field(160), academicYearId: id, departmentId: id,
  yearLevelId: id, sectionId: id }).strict();
const roster = z.object({ identifier: field(48), name: field(160), email: z.email().max(254),
  classId: id, startsOn: date, mentorGroupId: id.optional() }).strict();
const operation = z.enum(['placement','advisor','mentor','hod']);
const assignmentInput = {
  placement: z.object({ studentId: id, classId: id, groupId: id.nullish() }).strict(),
  mentor: z.object({ studentId: id, groupId: id }).strict(),
  advisor: z.object({ classId: id, facultyId: id }).strict(),
  hod: z.object({ departmentId: id, facultyId: id }).strict(),
};
const statementFilter = "(s.name LIKE ? ESCAPE '!' OR s.registration_number LIKE ? ESCAPE '!')";
const trailInput = z.array(id).max(5).default([]);

function rosterRows(csv, folder, decoded) {
  try {
    const lines = decoded ?? parse(csv, { bom: true, skip_empty_lines: true, trim: true, columns: headers => {
      const required = ['registration_number','name','college_email','class_id','starts_on'];
      if (new Set(headers).size !== headers.length || !required.every(field => headers.includes(field)) ||
        headers.some(header => !required.includes(header) && header !== 'mentor_group_id')) throw invalid('Use the approved CSV column names.');
      return headers;
    } });
    if (!lines.length) throw invalid('The CSV must include at least one student.');
    const seen = new Set();
    return lines.map((entry, index) => {
      const data = roster.safeParse(decoded ? entry : {
        identifier: entry.registration_number, name: entry.name, email: entry.college_email,
        classId: entry.class_id, startsOn: entry.starts_on,
        ...(entry.mentor_group_id ? { mentorGroupId: entry.mentor_group_id } : {}),
      });
      if (!data.success) throw invalid(`Check the fields in roster row ${index + 2}.`);
      const item = data.data;
      if (folder && item.classId !== folder) throw invalid(`Roster row ${index + 2} must use this class ID.`);
      if (seen.has(item.identifier.toUpperCase())) throw invalid(`Duplicate register number in roster row ${index + 2}.`);
      seen.add(item.identifier.toUpperCase());
      return item;
    });
  } catch (error) {
    if (error.status) throw error;
    throw invalid('Use a valid UTF-8 roster CSV.');
  }
}

export function adminRoutes(pool, config, security) {
  const router = Router();
  const scope = (name, fresh = false) => adminScope(name, security, fresh);
  const write = (req, name, callback) => academicWrite(pool, req.actor, name, callback);
  router.use(authenticated('admin'));
  router.get('/dashboard', async (req, res) => {
    const cards = { academic: ['department','class_folder','student'], accounts: ['account'], audit: ['administrative_event'] };
    const totals = {};
    await Promise.all(Object.entries(cards).filter(([role]) => req.actor.scopes.includes(role)).flatMap(([, tables]) =>
      tables.map(async table => { totals[table] = (await one(pool, `SELECT COUNT(*) AS count FROM ${table}`)).count; })));
    respond(res, totals);
  });
  router.get('/explorer', scope('academic'), async (req, res) => {
    const input = pageQuery.extend({ trail: z.string().max(54).default(''), archived: z.literal('1').optional() }).parse(req.query);
    const trail = trailInput.parse(input.trail ? input.trail.split('/') : []);
    respond(res, await explore(pool, trail, { ...input, includeArchived: Boolean(input.archived) }));
  });
  router.post('/explorer/initialize', scope('academic', true), async (req, res) => {
    respond(res, await write(req, 'academic', db => initialize(db, req.actor)));
  });
  router.post('/explorer/setup-cse', scope('academic', true), async (req, res) => {
    const { yearId } = z.object({ yearId: id }).strict().parse(req.body);
    respond(res, await write(req, 'academic', db => setupCse(db, req.actor, yearId)));
  });
  router.post('/explorer/reconcile/:id', scope('academic', true), async (req, res) => {
    const key = id.parse(req.params.id);
    const input = z.object({ code: z.enum(Object.keys(departments)), confirmed: z.literal(true) }).strict().parse(req.body);
    respond(res, await write(req, 'academic', db => reconcileDepartment(db, req.actor, key, input.code)));
  });
  router.get('/catalog/:kind', async (req, res) => {
    const kind = z.enum(Object.keys(catalog)).parse(req.params.kind);
    const grants = req.actor.scopes;
    if (!grants.includes('academic') && !(grants.includes('accounts') && ['department','staff'].includes(kind))) throw notFound();
    const [table, archiveTable, key] = catalog[kind];
    const { page, q } = pageQuery.parse(req.query);
    const selected = await rows(pool, `SELECT t.* FROM ${table} t ${archiveTable ? `LEFT JOIN ${archiveTable} ar ON ar.${key}=t.id` : ''}
      WHERE t.name LIKE ? ESCAPE '!' ${archiveTable ? `AND ar.${key} IS NULL` : ''} ORDER BY t.name,t.id LIMIT 31 OFFSET ?`,
    [like(q), (page - 1) * 30]);
    paginated(res, selected, page);
  });
  router.get('/lookup/:kind', scope('academic'), async (req, res) => {
    const kind = z.enum(['student','group','class','staff','department']).parse(req.params.kind);
    const table = { student:'student',group:'mentor_group',class:'class_folder',staff:'faculty',department:'department' }[kind];
    const { page,q } = pageQuery.parse(req.query);
    const extra = { student:'registration_number',staff:'staff_code',department:'code' }[kind];
    const result = await rows(pool, `SELECT id,name${extra ? ',' + extra + ' AS code' : ''} FROM ${table}
      WHERE name LIKE ? ESCAPE '!' ${extra ? `OR ${extra} LIKE ? ESCAPE '!'` : ''} ORDER BY name,id LIMIT 31 OFFSET ?`,
    [like(q), ...(extra ? [like(q)] : []), (page - 1) * 30]);
    paginated(res, result, page);
  });
  router.post('/catalog/:kind', scope('academic', true), async (req, res) => {
    const kind = z.enum(Object.keys(catalog)).parse(req.params.kind);
    const { trail, values } = z.object({ trail: trailInput, values: z.record(z.string(), z.unknown()) }).strict().parse(req.body);
    const schema = {
      year, semester: period, class: placement, level: z.object({ name: field(32) }).strict(),
      section: z.object({ name: field(32) }).strict(),
      department: z.object({ name: field(120), code: field(32) }).strict(),
      staff: z.object({ name: field(160), code: field(48).regex(/^[A-Za-z0-9][A-Za-z0-9._/-]{0,47}$/).refine(code => !/^DEMO-/i.test(code)) }).strict(),
    }[kind];
    const input = schema.parse(values);
    const perform = async db => {
      const [department, academicYear, , level] = await resolveTrail(db, trail);
      const matches = [
        (kind === 'class' || kind === 'semester') && academicYear && academicYear.id !== input.academicYearId,
        kind === 'class' && department && department.id !== input.departmentId,
        kind === 'class' && level && level.id !== input.yearLevelId,
      ];
      if (matches.some(Boolean)) throw invalid('Select the academic coordinates of the current folder.');
      let identifier;
      if (kind === 'class') identifier = await createClass(db, input);
      else if (['year','semester'].includes(kind)) identifier = await calendarPeriod(db, kind, input);
      else {
        const [table] = catalog[kind];
        const code = kind === 'staff' ? 'staff_code' : kind === 'department' ? 'code' : null;
        const saved = await rows(db, `INSERT INTO ${table} (name${code ? ',' + code : ''}) VALUES (?${code ? ',?' : ''})`,
          [input.name, ...(code ? [input.code.toUpperCase()] : [])]);
        identifier = saved.insertId;
      }
      await auditAdmin(db, 'academic_created', `${kind}:${identifier}`, req.actor.id);
      return { id: identifier };
    };
    const data = kind === 'year' ? await withCalendarLock(pool,
      connection => academicWrite(pool, req.actor, 'academic', perform, connection)) : await write(req, 'academic', perform);
    respond(res, data, 201);
  });
  router.patch('/catalog/:kind/:id', scope('academic', true), async (req, res) => {
    const kind = z.enum(Object.keys(catalog)).parse(req.params.kind);
    const record = id.parse(req.params.id);
    const maximum = { year:32, semester:48, class:160, staff:160, department:120, level:32, section:32 }[kind];
    const { name } = z.object({ name:field(maximum) }).strict().parse(req.body);
    await write(req, 'academic', async db => {
      await getCatalog(db, kind, record, true);
      await rows(db, `UPDATE ${catalog[kind][0]} SET name=? WHERE id=?`, [name,record]);
      await auditAdmin(db, 'academic_updated', `${kind}:${record}`, req.actor.id);
    });
    respond(res, { id: record, name });
  });
  router.post('/catalog/:kind/:id/archive', scope('academic', true), async (req, res) => {
    const kind = z.enum(['department','year','semester','class']).parse(req.params.kind);
    const { restore } = z.object({ restore:z.boolean() }).strict().parse(req.body);
    respond(res, await write(req, 'academic', db => setArchive(db, req.actor, kind, id.parse(req.params.id), restore)));
  });
  router.post('/catalog/:kind/:id/availability', scope('academic', true), async (req, res) => {
    const kind = z.enum(['year','semester']).parse(req.params.kind);
    const key = 'PAUSED_' + kind.toUpperCase();
    const record = id.parse(req.params.id);
    const { pause } = z.object({ pause:z.boolean() }).strict().parse(req.body);
    await write(req, 'academic', async db => {
      const dates = await getCatalog(db, kind, record, true);
      if (dates.starts_on > today() || dates.ends_on <= today()) throw conflict('Pause or activate a period within its effective dates.');
      if (pause) await rows(db, "INSERT INTO institutional_setting (`key`,value) VALUES (?,?) ON DUPLICATE KEY UPDATE value=?", [key,String(record),String(record)]);
      else await rows(db, "DELETE FROM institutional_setting WHERE `key`=? AND value=?", [key,String(record)]);
      await auditAdmin(db, pause ? 'academic_pause' : 'academic_activate', `${kind}:${record}`, req.actor.id);
    });
    respond(res, { id:record, paused:pause });
  });
  router.put('/cohort', scope('academic', true), async (req, res) => {
    const input = z.object({ semesterId:id, yearLevelId:id, number:z.number().int().min(1).max(20) }).strict().parse(req.body);
    await write(req, 'academic', async db => {
      await getCatalog(db, 'semester', input.semesterId, true);
      await getCatalog(db, 'level', input.yearLevelId);
      await rows(db, `INSERT INTO semester_number (semester_id,year_level_id,number) VALUES (?,?,?)
        ON DUPLICATE KEY UPDATE number=?`, [input.semesterId,input.yearLevelId,input.number,input.number]);
      await auditAdmin(db, 'cohort_semester_set', `semester:${input.semesterId}:level:${input.yearLevelId}`, req.actor.id);
    });
    respond(res, { saved:true });
  });
  router.post('/roster/student', scope('academic', true), async (req, res) => {
    const input = roster.parse(req.body);
    const result = await write(req, 'academic', async db => {
      const student = await enroll(db, input);
      await auditAdmin(db, 'student_added', `student:${student.id}:class:${student.classId}`, req.actor.id);
      return student;
    });
    respond(res, result, 201);
  });
  router.get('/roster/template.csv', scope('academic'), (_req, res) => {
    res.type('text/csv').attachment('jsrec-roster.csv')
      .send('registration_number,name,college_email,class_id,starts_on,mentor_group_id\r\n');
  });
  router.post('/roster/preview', scope('academic', true), async (req, res) => {
    const { csv, classId } = z.object({ csv:z.string().min(1).refine(value => Buffer.byteLength(value) <= 1048576),
      classId:id.nullish() }).strict().parse(req.body);
    const items = rosterRows(csv, classId).sort((a,b) => a.classId - b.classId || a.identifier.localeCompare(b.identifier));
    const draft = await write(req, 'academic', async db => {
      await db.query('SAVEPOINT preview');
      for (const item of items) await enroll(db, item, { allowIdentical: true });
      await db.query('ROLLBACK TO SAVEPOINT preview');
      await rows(db, 'DELETE FROM roster_import_draft WHERE actor_id=? AND expires_at<=UTC_TIMESTAMP()', [req.actor.id]);
      const saved = await rows(db, `INSERT INTO roster_import_draft (actor_id,content,expires_at)
        VALUES (?,?,UTC_TIMESTAMP()+INTERVAL 15 MINUTE)`, [req.actor.id, JSON.stringify({ classId, items })]);
      return saved.insertId;
    });
    respond(res, { draft, count:items.length, sample:items.slice(0,20) }, 201);
  });
  router.post('/roster/:id/confirm', scope('academic', true), async (req, res) => {
    const draft = id.parse(req.params.id);
    const { confirm } = z.object({ confirm:z.boolean() }).strict().parse(req.body);
    const result = await write(req, 'academic', async db => {
      const record = await one(db, `SELECT content FROM roster_import_draft WHERE id=? AND actor_id=? AND expires_at>UTC_TIMESTAMP()
        FOR UPDATE`, [draft, req.actor.id]);
      if (!record) throw notFound();
      let count = 0;
      if (confirm) {
        const data = JSON.parse(record.content);
        const items = rosterRows(null, data.classId, data.items);
        for (const item of items) await enroll(db, item, { allowIdentical:true });
        count = items.length;
        await auditAdmin(db, 'roster_imported', `students:${count}`, req.actor.id);
      }
      await rows(db, 'DELETE FROM roster_import_draft WHERE id=?', [draft]);
      return { imported:count };
    });
    respond(res, result);
  });
  router.get('/students/:id', scope('academic'), async (req, res) => {
    const student = id.parse(req.params.id);
    const profile = await one(pool, 'SELECT id,name,registration_number FROM student WHERE id=?', [student]);
    if (!profile) throw notFound();
    const classes = await rows(pool, `SELECT e.id,c.name AS class_name,d.code,y.name AS year_name,e.starts_on,e.ends_on
      FROM class_enrollment e JOIN class_folder c ON c.id=e.class_folder_id JOIN department d ON d.id=c.department_id
      JOIN academic_year y ON y.id=e.academic_year_id WHERE e.student_id=? ORDER BY e.starts_on DESC,e.id DESC`, [student]);
    const terms = await rows(pool, `SELECT s.id,t.name,t.starts_on,t.ends_on,s.download_enabled FROM semester_sheet s
      JOIN semester t ON t.id=s.semester_id WHERE s.student_id=? ORDER BY t.starts_on DESC`, [student]);
    respond(res, { profile, classes, terms });
  });
  router.get('/semesters/:id', scope('academic'), async (req, res) => {
    const record = await semester(pool, id.parse(req.params.id));
    respond(res, { ...record, applications: await sheetEntries(pool, record.id) });
  });
  router.post('/assignments/:operation/preview', scope('academic', true), async (req, res) => {
    const kind = operation.parse(req.params.operation);
    const input = assignmentInput[kind].parse(req.body);
    const current = await assignmentSnapshot(pool, kind, input);
    respond(res, { ...current, stamp: sign(config.secret, 'academic-change', [req.actor.id,kind,input,current.fingerprint], Date.now()+600000) });
  });
  router.post('/assignments/:operation/confirm', scope('academic', true), async (req, res) => {
    const kind = operation.parse(req.params.operation);
    const proof = unsign(config.secret, 'academic-change', z.object({ stamp:field(600) }).strict().parse(req.body).stamp);
    if (!proof || proof[0] !== req.actor.id || proof[1] !== kind) throw conflict('Review the academic change again.');
    const input = assignmentInput[kind].parse(proof[2]);
    const result = await write(req, 'academic', async db => {
      const current = await assignmentSnapshot(db, kind, input, true);
      if (current.fingerprint !== proof[3]) throw conflict('Records changed since preview. Review the latest assignments.');
      return applyAssignment(db, req.actor, kind, input);
    });
    respond(res, result);
  });
  router.get('/reroute/:id', scope('academic'), async (req, res) => {
    const { application, stage, before, after, replacementName } = await rerouteSnapshot(pool,id.parse(req.params.id));
    const stamp = sign(config.secret, 'reroute', [req.actor.id,application.id,stage,before,after], Date.now()+600000);
    respond(res, { id:application.id,status:application.status,stage,before,after,replacementName,stamp });
  });
  router.post('/reroute/:id', scope('academic', true), async (req, res) => {
    const key = id.parse(req.params.id);
    const input = z.object({ stamp:field(600),reason:field(45) }).strict().parse(req.body);
    const stamp = unsign(config.secret, 'reroute', input.stamp);
    const result = await write(req, 'academic', async db => {
      const snapshot = await rerouteSnapshot(db,key,true);
      if (JSON.stringify(stamp) !== JSON.stringify([req.actor.id,key,snapshot.stage,snapshot.before,snapshot.after])) {
        throw conflict('The proposed reviewer changed. Review the latest assignment.');
      }
      return reroute(db,req.actor,snapshot,input.reason);
    });
    respond(res,result);
  });
  return addAccountRoutes(router,pool,config,scope,write);
}

function addAccountRoutes(router, pool, config, scope, write) {
  router.get('/accounts', scope('accounts'), async (req, res) => {
    const { page,q } = pageQuery.parse(req.query);
    const result = await rows(pool, `SELECT a.id,a.identifier,a.role,a.active,a.mentor_enabled,a.department_id,
      d.code AS department,d.name AS department_name,ds.department_id AS requested_department,ds.confirmed_at,
      COALESCE(f.name,s.name,adm.name) AS name
      FROM account a LEFT JOIN department d ON d.id=a.department_id LEFT JOIN staff_department_setup ds ON ds.account_id=a.id
      LEFT JOIN faculty f ON f.id=a.faculty_id LEFT JOIN student s ON s.id=a.student_id LEFT JOIN administrator adm ON adm.account_id=a.id
      WHERE a.identifier LIKE ? ESCAPE '!' OR COALESCE(f.name,s.name,adm.name,'') LIKE ? ESCAPE '!'
      ORDER BY a.identifier LIMIT 31 OFFSET ?`, [like(q),like(q),(page-1)*30]);
    paginated(res,result.map(row => timestampFields(row,['confirmed_at'])),page);
  });
  router.post('/accounts', scope('accounts',true), async (req, res) => {
    const input = z.object({ role:z.enum(['student','faculty','hod']), identifier:field(48), password,
      departmentId:id.nullish(), mentor:z.boolean().default(false) }).strict().parse(req.body);
    const hashed = await hashPassword(input.password);
    respond(res,await write(req,'accounts',db => provision(db,req.actor,input,hashed)),201);
  });
  router.post('/accounts/:id/status', scope('accounts',true), async (req,res) => {
    const { active } = z.object({ active:z.boolean() }).strict().parse(req.body);
    respond(res,await write(req,'accounts',db => accountStatus(db,req.actor,id.parse(req.params.id),active)));
  });
  router.patch('/accounts/:id/permissions', scope('accounts',true), async (req,res) => {
    const input = z.object({ departmentId:id.nullable(), mentor:z.boolean() }).strict().parse(req.body);
    respond(res,await write(req,'accounts',db => facultyPermissions(db,req.actor,id.parse(req.params.id),input.departmentId,input.mentor)));
  });
  router.post('/accounts/:id/recovery', scope('accounts',true), async (req,res) =>
    respond(res,await write(req,'accounts',db => issueRecovery(db,req.actor,id.parse(req.params.id))),201));
  router.get('/invitations', scope('invitations'), async (req,res) => {
    const { page,q } = pageQuery.parse(req.query);
    const result = await rows(pool, `SELECT s.id,s.name,s.registration_number,sr.expires_at,${invitationState} AS state
      FROM student_registration sr JOIN student s ON s.id=sr.student_id WHERE ${statementFilter}
      ORDER BY s.name,s.id LIMIT 31 OFFSET ?`, [like(q),like(q),(page-1)*30]);
    paginated(res,result.map(row => timestampFields(row,['expires_at'])),page);
  });
  router.post('/invitations', scope('invitations',true), async (req,res) => {
    const input = z.object({ studentIds:z.array(id).min(1).max(250).optional(), classId:id.optional() }).strict()
      .refine(value => Boolean(value.studentIds) !== Boolean(value.classId), 'Select students or an entire class.').parse(req.body);
    const result = await write(req,'invitations',async db => {
      const ids = input.studentIds ?? (await rows(db,`SELECT DISTINCT e.student_id FROM class_enrollment e
        JOIN student_registration sr ON sr.student_id=e.student_id LEFT JOIN account a ON a.student_id=e.student_id
        WHERE e.class_folder_id=? AND e.starts_on<=? AND e.ends_on IS NULL AND a.id IS NULL
        AND ${invitationState}<>'pending' ORDER BY e.student_id`, [input.classId,today()])).map(row=>row.student_id);
      const entries=[];
      for (const studentId of [...new Set(ids)].sort((a,b)=>a-b)) entries.push(await issueInvitation(db,req.actor,studentId,input.classId));
      return entries;
    });
    respond(res,result,201);
  });
  router.post('/invitations/:id/revoke', scope('invitations',true),async (req,res) =>
    respond(res,await write(req,'invitations',db => revokeInvitation(db,req.actor,id.parse(req.params.id)))));
  router.get('/settings',scope('settings'),async (_req,res) => respond(res,await settings(pool,config)));
  router.patch('/settings',scope('settings',true),async (req,res) => {
    const { key, value } = z.object({ key:z.enum(['FINE_MAX_AMOUNT','POLL_SECONDS']),value:z.string().trim().max(32) }).strict().parse(req.body);
    if (value && (key==='FINE_MAX_AMOUNT' ? !/^\d{1,8}(?:\.\d{1,2})?$/.test(value) || Number(value)<=0
      : !/^\d{1,3}$/.test(value) || (Number(value)!==0 && (Number(value)<5 || Number(value)>300)))) {
      throw invalid('Enter a valid institution setting.');
    }
    await write(req,'settings',async db => {
      if (value) await rows(db,"INSERT INTO institutional_setting (`key`,value) VALUES (?,?) ON DUPLICATE KEY UPDATE value=?",[key,value,value]);
      else await rows(db,"DELETE FROM institutional_setting WHERE `key`=?",[key]);
      await auditAdmin(db,'setting_updated',key,req.actor.id);
    });
    respond(res,{ saved:true });
  });
  router.get('/audit',scope('audit'),async (req,res) => {
    const { page,q,kind } = pageQuery.extend({ kind:z.enum(['institution','authentication']).default('institution') }).parse(req.query);
    const institution = kind==='institution';
    const filter = institution ? "e.subject LIKE ? ESCAPE '!'" : "e.role LIKE ? ESCAPE '!'";
    const result = await rows(pool,`SELECT e.id,e.action,e.occurred_at,a.identifier,
      ${institution ? 'e.subject' : 'e.role'} AS context FROM ${institution ? 'administrative_event' : 'auth_event'} e
      LEFT JOIN account a ON a.id=e.${institution?'actor_id':'account_id'}
      WHERE e.action LIKE ? ESCAPE '!' OR ${filter} OR a.identifier LIKE ? ESCAPE '!'
      ORDER BY e.occurred_at DESC,e.id DESC LIMIT 31 OFFSET ?`,[like(q),like(q),like(q),(page-1)*30]);
    paginated(res,result.map(row => timestampFields(row,['occurred_at'])),page);
  });
  return router;
}
