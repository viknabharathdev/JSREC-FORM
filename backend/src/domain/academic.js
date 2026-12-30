import { rows, one, transaction } from '../db/mysql.js';
import { normalize } from '../auth/repository.js';
import { lockedAccount } from '../auth/service.js';
import { conflict, invalid, notFound } from '../http/contracts.js';
import { auditAdmin } from './events.js';
import { like, timestampFields } from './queries.js';
import { today } from './time.js';

export const departments = {
  CSE: 'Computer Science and Engineering',
  AIDS: 'Artificial Intelligence and Data Science',
  IT: 'Information Technology',
  ECE: 'Electronics and Communication Engineering',
  EEE: 'Electrical and Electronics Engineering',
  FT: 'Fashion Technology',
  CIVIL: 'Civil Engineering',
  MECH: 'Mechanical Engineering',
};

const depthKinds = ['department', 'year', 'semester', 'level', 'class'];
export const catalog = {
  department: ['department', 'department_archive', 'department_id'],
  year: ['academic_year', 'academic_year_archive', 'academic_year_id'],
  semester: ['semester', 'semester_archive', 'semester_id'],
  level: ['year_level'],
  class: ['class_folder'],
  section: ['section'],
  staff: ['faculty'],
};

export async function getCatalog(db, kind, identifier, lock = false) {
  if (!Object.hasOwn(catalog, kind)) throw notFound();
  const [table] = catalog[kind];
  const record = await one(db, `SELECT * FROM ${table} WHERE id=?${lock ? ' FOR UPDATE' : ''}`, [identifier]);
  if (!record) throw notFound();
  return record;
}

async function archived(db, kind, row) {
  if (kind === 'class') return Boolean(row.archived_at);
  const [, table, key] = catalog[kind];
  return table && Boolean(await one(db, `SELECT ${key} FROM ${table} WHERE ${key}=?`, [row.id]));
}

export async function resolveTrail(db, trail) {
  const nodes = [];
  for (let index = 0; index < trail.length; index++) {
    const kind = depthKinds[index];
    if (!kind) throw notFound();
    const record = await getCatalog(db, kind, trail[index]);
    if (kind === 'semester' && record.academic_year_id !== nodes[1].id) throw notFound();
    if (kind === 'class' && (record.department_id !== nodes[0].id || record.academic_year_id !== nodes[1].id ||
      record.year_level_id !== nodes[3].id)) throw notFound();
    nodes.push({ ...record, kind, archived: Boolean(await archived(db, kind, record)) });
  }
  return nodes;
}

export async function explore(db, trail, { q, includeArchived, page }) {
  const nodes = await resolveTrail(db, trail);
  const [department, year, semester, level, folder] = nodes;
  const kind = depthKinds[nodes.length] ?? 'student';
  let list;
  let sql;
  let args = [];
  if (kind === 'department') {
    sql = `SELECT d.id,d.name,d.code,a.archived_at FROM department d LEFT JOIN department_archive a ON a.department_id=d.id
      WHERE (? OR a.archived_at IS NULL) AND (d.name LIKE ? ESCAPE '!' OR d.code LIKE ? ESCAPE '!') ORDER BY d.code`;
    args = [includeArchived, like(q), like(q)];
  } else if (kind === 'year') {
    sql = `SELECT y.id,y.name,y.starts_on,y.ends_on,a.archived_at FROM academic_year y
      LEFT JOIN academic_year_archive a ON a.academic_year_id=y.id
      WHERE (? OR a.archived_at IS NULL) AND y.name LIKE ? ESCAPE '!' ORDER BY y.starts_on DESC`;
    args = [includeArchived, like(q)];
  } else if (kind === 'semester') {
    sql = `SELECT s.id,s.name,s.starts_on,s.ends_on,a.archived_at FROM semester s
      LEFT JOIN semester_archive a ON a.semester_id=s.id
      WHERE s.academic_year_id=? AND (? OR a.archived_at IS NULL) AND s.name LIKE ? ESCAPE '!' ORDER BY s.starts_on`;
    args = [year.id, includeArchived, like(q)];
  } else if (kind === 'level') {
    sql = "SELECT id,name FROM year_level WHERE name LIKE ? ESCAPE '!' ORDER BY id";
    args = [like(q)];
  } else if (kind === 'class') {
    sql = `SELECT c.id,c.name,c.archived_at,s.name AS section,COALESCE(e.students,0) AS students
      FROM class_folder c JOIN section s ON s.id=c.section_id
      LEFT JOIN (SELECT class_folder_id,COUNT(*) AS students FROM class_enrollment WHERE academic_year_id=?
        AND starts_on<? AND (ends_on IS NULL OR ends_on>?) GROUP BY class_folder_id) e ON e.class_folder_id=c.id
      WHERE c.academic_year_id=? AND c.department_id=? AND c.year_level_id=?
      AND (? OR c.archived_at IS NULL) AND (c.name LIKE ? ESCAPE '!' OR s.name LIKE ? ESCAPE '!') ORDER BY c.name,c.id`;
    args = [year.id, semester.ends_on, semester.starts_on, year.id, department.id, level.id, includeArchived, like(q), like(q)];
  } else {
    sql = `SELECT s.id,s.name,s.registration_number,e.starts_on,e.ends_on,a.id AS account_id, a.active
      FROM student s JOIN class_enrollment e ON e.student_id=s.id LEFT JOIN account a ON a.student_id=s.id
      WHERE e.class_folder_id=? AND e.starts_on<? AND (e.ends_on IS NULL OR e.ends_on>?)
        AND (s.name LIKE ? ESCAPE '!' OR s.registration_number LIKE ? ESCAPE '!')
      GROUP BY s.id,s.name,s.registration_number,e.starts_on,e.ends_on,a.id,a.active ORDER BY s.name,s.id`;
    args = [folder.id, semester.ends_on, semester.starts_on, like(q), like(q)];
  }
  list = await rows(db, sql + ' LIMIT 31 OFFSET ?', [...args, (page - 1) * 30]);
  return { nodes, kind, items: list.slice(0, 30).map(row => timestampFields(row, ['archived_at'])),
    pagination: { page, hasNext: list.length > 30 } };
}

export async function initialize(db, actor) {
  const existing = new Set((await rows(db, 'SELECT code FROM department')).map(row => row.code.toUpperCase()));
  let added = 0;
  for (const [code, name] of Object.entries(departments)) {
    if (existing.has(code)) continue;
    const inserted = await rows(db, 'INSERT INTO department (code,name) VALUES (?,?) ON DUPLICATE KEY UPDATE id=id', [code, name]);
    added += inserted.affectedRows === 1 && inserted.insertId > 0 ? 1 : 0;
  }
  if (added) await auditAdmin(db, 'departments_initialized', `created:${added}`, actor.id);
  return { added };
}

export async function reconcileDepartment(db, actor, id, code) {
  if (!Object.hasOwn(departments, code)) throw invalid('Choose a standard department code.');
  const department = await getCatalog(db, 'department', id, true);
  if (await archived(db, 'department', department)) throw conflict('Restore this department before reconciling its code.');
  const existing = await one(db, 'SELECT id FROM department WHERE code=? FOR UPDATE', [code]);
  if (existing?.id === department.id) return { id, code };
  if (existing) {
    const linked = await one(db, `SELECT (EXISTS(SELECT 1 FROM class_folder WHERE department_id=?)
      OR EXISTS(SELECT 1 FROM account WHERE department_id=?) OR EXISTS(SELECT 1 FROM department_hod WHERE department_id=?)
      OR EXISTS(SELECT 1 FROM staff_department_setup WHERE department_id=?)) AS linked`,
    [existing.id, existing.id, existing.id, existing.id]);
    if (linked.linked) throw conflict('The standard department has linked records. Review its assignments before changing either code.');
    await rows(db, 'UPDATE department SET code=? WHERE id=?', [`ARCHIVED-${existing.id}`, existing.id]);
    await rows(db, `INSERT INTO department_archive (department_id,archived_at) VALUES (?,UTC_TIMESTAMP())
      ON DUPLICATE KEY UPDATE department_id=department_id`, [existing.id]);
  }
  await rows(db, 'UPDATE department SET code=? WHERE id=?', [code, id]);
  await auditAdmin(db, 'department_reconciled', `department:${id}:${department.code}->${code}`, actor.id);
  return { id, code };
}

export async function withCalendarLock(pool, operation) {
  const connection = await pool.getConnection();
  try {
    const name = (await one(connection, "SELECT CONCAT('jsrec-year:',MD5(DATABASE())) AS name")).name;
    const { acquired } = await one(connection, 'SELECT GET_LOCK(?,5) AS acquired', [name]);
    if (!acquired) throw conflict('The academic calendar is busy. Try again shortly.');
    try { return await operation(connection); }
    finally {
      try { await one(connection, 'SELECT RELEASE_LOCK(?)', [name]); } catch { connection.destroy(); }
    }
  } finally { connection.release(); }
}

export async function academicWrite(pool, actor, scope, operation, connection = null) {
  if (!connection) return transaction(pool, async db => {
    await lockedAccount(db, actor, scope);
    return operation(db);
  });
  await connection.query('SET TRANSACTION ISOLATION LEVEL READ COMMITTED');
  await connection.beginTransaction();
  try {
    await lockedAccount(connection, actor, scope);
    const result = await operation(connection);
    await connection.commit();
    return result;
  } catch (error) {
    try { await connection.rollback(); } catch { connection.destroy(); }
    throw error;
  }
}

export async function calendarPeriod(db, kind, input) {
  const table = catalog[kind][0];
  if (input.startsOn >= input.endsOn) throw invalid('Review the period dates.', { endsOn: 'The exclusive end must be after the start.' });
  const year = kind === 'semester' ? await getCatalog(db, 'year', input.academicYearId, true) : null;
  if (year) {
    if (await archived(db, 'year', year)) throw conflict('Restore the academic year before adding a semester.');
    const permitted = `${year.name} permits dates from ${year.starts_on} to ${year.ends_on} (exclusive end).`;
    if (input.startsOn < year.starts_on || input.startsOn >= year.ends_on) {
      throw invalid('Review the semester start date.', { startsOn: `Start date ${input.startsOn} is outside the academic year. ${permitted}` });
    }
    if (input.endsOn > year.ends_on || input.endsOn <= year.starts_on) {
      throw invalid('Review the semester end date.', { endsOn: `Exclusive end date ${input.endsOn} is outside the academic year. ${permitted}` });
    }
  }
  const clash = await one(db, `SELECT id FROM ${table} WHERE starts_on<? AND ends_on>?${year ? ' AND academic_year_id=?' : ''} LIMIT 1`,
    [input.endsOn, input.startsOn, ...(year ? [year.id] : [])]);
  if (clash) throw conflict('Academic periods of the same type cannot overlap.');
  const inserted = await rows(db, `INSERT INTO ${table} (name,starts_on,ends_on${year ? ',academic_year_id' : ''})
    VALUES (?,?,?${year ? ',?' : ''})`, [input.name, input.startsOn, input.endsOn, ...(year ? [year.id] : [])]);
  if (year) {
    await rows(db, `INSERT INTO semester_sheet (student_id,academic_year_id,semester_id)
      SELECT DISTINCT student_id,academic_year_id,? FROM class_enrollment
      WHERE academic_year_id=? AND starts_on<? AND (ends_on IS NULL OR ends_on>?)`,
    [inserted.insertId, year.id, input.endsOn, input.startsOn]);
  }
  return inserted.insertId;
}

export async function createClass(db, input, teacher = null) {
  const year = await getCatalog(db, 'year', input.academicYearId, true);
  const department = await getCatalog(db, 'department', input.departmentId, true);
  if (await archived(db, 'year', year) || await archived(db, 'department', department)) {
    throw conflict('Choose an available department and academic year.');
  }
  await getCatalog(db, 'level', input.yearLevelId);
  await getCatalog(db, 'section', input.sectionId);
  if (teacher && (year.starts_on > today() || year.ends_on <= today() || teacher.department_id !== department.id ||
      await one(db, "SELECT value FROM institutional_setting WHERE `key`='PAUSED_YEAR' AND CAST(value AS UNSIGNED)=?", [year.id]))) {
    throw conflict('Class creation requires your department and the current academic year.');
  }
  const inserted = await rows(db, `INSERT INTO class_folder (academic_year_id,department_id,year_level_id,section_id,name)
    VALUES (?,?,?,?,?)`, [year.id, department.id, input.yearLevelId, input.sectionId, input.name]);
  if (teacher) await rows(db, 'INSERT INTO class_advisor_assignment (class_folder_id,advisor_id,starts_on) VALUES (?,?,?)',
    [inserted.insertId, teacher.faculty_id, today()]);
  return inserted.insertId;
}

export async function setArchive(db, actor, kind, id, restore) {
  if (!['class', 'department', 'year', 'semester'].includes(kind)) throw notFound();
  const record = await getCatalog(db, kind, id, true);
  const [, table, key] = catalog[kind];
  if (restore) {
    if (record.academic_year_id && await one(db, 'SELECT academic_year_id FROM academic_year_archive WHERE academic_year_id=?', [record.academic_year_id])) {
      throw conflict('Restore the parent academic year first.');
    }
    if (record.department_id && await one(db, 'SELECT department_id FROM department_archive WHERE department_id=?', [record.department_id])) {
      throw conflict('Restore the parent department first.');
    }
    if (kind === 'class') await rows(db, 'UPDATE class_folder SET archived_at=NULL WHERE id=?', [id]);
    else await rows(db, `DELETE FROM ${table} WHERE ${key}=?`, [id]);
  } else {
    const day = today();
    if (kind === 'department' && await one(db, `SELECT c.id FROM class_folder c JOIN academic_year y ON y.id=c.academic_year_id
      WHERE c.department_id=? AND c.archived_at IS NULL AND y.ends_on>? LIMIT 1`, [id, day])) {
      throw conflict('Archive the department’s current and future classes first.');
    }
    if (kind === 'class') {
      if (await one(db, `SELECT e.id FROM class_enrollment e JOIN academic_year y ON y.id=e.academic_year_id
        WHERE e.class_folder_id=? AND y.ends_on>? AND (e.ends_on IS NULL OR e.ends_on>?) LIMIT 1`, [id, day, day])) {
        throw conflict('Transfer current or future enrollments before archiving this class.');
      }
      await rows(db, 'UPDATE class_folder SET archived_at=COALESCE(archived_at,UTC_TIMESTAMP()) WHERE id=?', [id]);
    } else {
      if (record.ends_on > day) throw conflict('Only completed academic periods can be archived.');
      await rows(db, `INSERT INTO ${table} (${key},archived_at) VALUES (?,UTC_TIMESTAMP()) ON DUPLICATE KEY UPDATE archived_at=archived_at`, [id]);
    }
  }
  await auditAdmin(db, restore ? 'academic_restored' : 'academic_archived', `${kind}:${id}`, actor.id);
  return { id, archived: !restore };
}

export async function enroll(db, input, options = {}) {
  const identifier = normalize(input.identifier);
  if (!identifier) throw invalid('Enter a valid institutional register number.', { identifier: 'Use the verified register number.' });
  const preliminary = await getCatalog(db, 'class', input.classId);
  const year = await getCatalog(db, 'year', preliminary.academic_year_id, true);
  const classroom = await getCatalog(db, 'class', input.classId, true);
  const department = await getCatalog(db, 'department', classroom.department_id, true);
  if (classroom.archived_at || await archived(db, 'year', year) || await archived(db, 'department', department) ||
      input.startsOn < year.starts_on || input.startsOn >= year.ends_on) {
    throw invalid('Choose an active class and a start date within its academic year.', { startsOn: `${year.starts_on} to ${year.ends_on} (exclusive end)` });
  }
  if (options.faculty && !(await one(db, `SELECT id FROM class_advisor_assignment WHERE class_folder_id=?
      AND advisor_id=? AND ends_on IS NULL AND starts_on<=? FOR UPDATE`, [classroom.id, options.faculty, today()]))) throw notFound();
  let student = await one(db, 'SELECT * FROM student WHERE registration_number=? FOR UPDATE', [identifier]);
  if (student && options.newOnly) throw conflict('That register number already exists. Add the existing student instead.');
  if (!student && options.existingOnly) throw notFound();
  if (student && input.name && student.name !== input.name) throw conflict('The register number has a different verified student name.');
  if (!student) {
    if (!input.name) throw invalid('Enter the verified student name.');
    const result = await rows(db, 'INSERT INTO student (registration_number,name) VALUES (?,?)', [identifier, input.name]);
    student = { id: result.insertId, name: input.name };
  }
  if (input.email) {
    const found = await one(db, 'SELECT college_email FROM student_registration WHERE student_id=? FOR UPDATE', [student.id]);
    if (found && found.college_email !== input.email.toLowerCase()) throw conflict('The college email differs from the verified roster.');
    if (!found) await rows(db, 'INSERT INTO student_registration (student_id,college_email) VALUES (?,?)', [student.id, input.email.toLowerCase()]);
  }
  const history = await one(db, 'SELECT id,class_folder_id,starts_on,ends_on FROM class_enrollment WHERE student_id=? AND academic_year_id=? ORDER BY id DESC LIMIT 1',
    [student.id, year.id]);
  if (history) {
    if (!options.allowIdentical || history.ends_on || history.class_folder_id !== classroom.id || history.starts_on !== input.startsOn) {
      throw conflict('This student has existing enrollment history for the year. Use the transfer process.');
    }
  } else {
    await rows(db, `INSERT INTO student_academic_year (student_id,academic_year_id) VALUES (?,?)
      ON DUPLICATE KEY UPDATE student_id=student_id`, [student.id, year.id]);
    await rows(db, 'INSERT INTO class_enrollment (student_id,academic_year_id,class_folder_id,starts_on) VALUES (?,?,?,?)',
      [student.id, year.id, classroom.id, input.startsOn]);
  }
  await rows(db, `INSERT INTO semester_sheet (student_id,academic_year_id,semester_id)
    SELECT ?,academic_year_id,id FROM semester WHERE academic_year_id=? AND ends_on>? AND NOT EXISTS
      (SELECT 1 FROM semester_sheet sh WHERE sh.student_id=? AND sh.semester_id=semester.id)`,
  [student.id, year.id, input.startsOn, student.id]);
  if (input.mentorGroupId) {
    const group = await one(db, 'SELECT id FROM mentor_group WHERE id=? AND academic_year_id=?', [input.mentorGroupId, year.id]);
    if (!group) throw invalid('Choose a mentor group for the same academic year.');
    const assigned = await one(db, 'SELECT mentor_group_id FROM mentor_assignment WHERE student_id=? AND academic_year_id=? AND ends_on IS NULL FOR UPDATE',
      [student.id, year.id]);
    if (assigned && assigned.mentor_group_id !== group.id) throw conflict('This student already has an open mentor assignment.');
    if (!assigned) await rows(db, `INSERT INTO mentor_assignment (student_id,academic_year_id,mentor_group_id,starts_on)
      VALUES (?,?,?,?)`, [student.id, year.id, group.id, input.startsOn]);
  }
  return { id: student.id, identifier, classId: classroom.id };
}

export async function setupCse(db, actor, yearId) {
  const year = await getCatalog(db, 'year', yearId, true);
  await rows(db, "INSERT INTO department (code,name) VALUES ('CSE',?) ON DUPLICATE KEY UPDATE id=id", [departments.CSE]);
  const department = await one(db, "SELECT id FROM department WHERE code='CSE' FOR UPDATE");
  if (await archived(db, 'department', department) || await archived(db, 'year', year)) {
    throw conflict('Restore CSE and the chosen academic year before creating classes.');
  }
  const levels = [
    ['Second Year', ['second year','year 2','2nd year','year ii','ii year']],
    ['Third Year', ['third year','year 3','3rd year','year iii','iii year']],
    ['Final Year', ['final year','fourth year','year 4','4th year','year iv','iv year']],
  ];
  const current = await rows(db, 'SELECT id,name FROM year_level ORDER BY id');
  let added = 0;
  for (const [name, aliases] of levels) {
    const matches = current.filter(record => aliases.includes(record.name.trim().toLowerCase()));
    if (matches.length > 1) throw conflict(`Several existing levels represent ${name}. Use the correct saved level from the explorer.`);
    const level = matches[0]?.id ?? (await rows(db, 'INSERT INTO year_level (name) VALUES (?)', [name])).insertId;
    for (const sectionName of ['A','B']) {
      await rows(db, 'INSERT INTO section (name) VALUES (?) ON DUPLICATE KEY UPDATE id=id', [sectionName]);
      const section = await one(db, 'SELECT id FROM section WHERE name=?', [sectionName]);
      const existing = await one(db, `SELECT id FROM class_folder WHERE academic_year_id=? AND department_id=?
        AND year_level_id=? AND section_id=?`, [yearId, department.id, level, section.id]);
      if (!existing) {
        await rows(db, `INSERT INTO class_folder (academic_year_id,department_id,year_level_id,section_id,name)
          VALUES (?,?,?,?,?)`, [yearId, department.id, level, section.id, sectionName]);
        added++;
      }
    }
  }
  if (added) await auditAdmin(db, 'cse_classes_initialized', `year:${yearId}:created:${added}`, actor.id);
  return { added, departmentId: department.id };
}
