import { one } from './mysql.js';

const insert = [
  'academic_year', 'academic_year_archive', 'account', 'account_contact', 'account_recovery', 'account_session',
  'administrative_event', 'advisor_intake', 'application', 'auth_event', 'auth_throttle',
  'class_advisor_assignment', 'class_enrollment', 'class_folder', 'department', 'department_archive', 'department_hod',
  'faculty', 'fine', 'hod_assignment_resolution', 'institutional_setting', 'mentor_assignment', 'mentor_group',
  'notification', 'payment_declaration', 'payment_verification', 'roster_import_draft', 'section', 'semester',
  'semester_archive', 'semester_number', 'semester_pdf_event', 'semester_sheet', 'signature_version',
  'signature_version_image', 'staff_department_setup', 'student', 'student_academic_year', 'student_registration',
  'year_level',
];
const update = {
  academic_year_archive: ['archived_at'], account: ['active', 'department_id', 'mentor_enabled', 'password_hash'],
  account_contact: ['phone'], account_recovery: ['digest', 'expires_at'], account_session: ['revoked_at'],
  application: ['status', 'mentor_id', 'advisor_id', 'hod_id'], auth_throttle: ['attempts', 'bucket'],
  class_advisor_assignment: ['ends_on'], class_enrollment: ['ends_on'], class_folder: ['archived_at', 'name'],
  department: ['code', 'id', 'name'], department_archive: ['archived_at', 'department_id'], department_hod: ['faculty_id'],
  faculty: ['name'], fine: ['status'], institutional_setting: ['value'], mentor_assignment: ['ends_on'],
  notification: ['read_at'], section: ['id', 'name'], semester: ['name'], semester_archive: ['archived_at'],
  semester_number: ['number'], semester_sheet: ['download_enabled'], signature_version: ['active_slot'],
  staff_department_setup: ['confirmed_at', 'department_id'], student_academic_year: ['student_id'],
  student_registration: ['consumed_at', 'enrollment_id', 'expires_at', 'invitation_digest', 'revoked_at'],
  academic_year: ['name'], year_level: ['name'],
};
const remove = [
  'academic_year_archive', 'account_contact', 'account_recovery', 'auth_throttle', 'department_archive',
  'institutional_setting', 'roster_import_draft', 'semester_archive', 'staff_department_setup',
];
const approvalFields = [
  'application_id', 'decision', 'decided_at', 'previous_status', 'remarks', 'resulting_status',
  'reviewer_id', 'signature_version_id', 'stage',
];
const privilege = (verb, columns) => columns ? verb + '(' + [...columns].sort().join(',') + ')' : verb;
const object = (database, table) => '`' + database + '`.`' + table + '`';

function expectedGrants(database) {
  // TiDB database-wide grants treat underscores as patterns. Table grants match the exact database and table.
  const readable = [...insert, 'administrator', 'alembic_version', 'approval_decision', 'jsrec_v2_revision'];
  const statements = readable.map(table => [object(database, table), 'SELECT']);
  statements.push([object(database, 'approval_decision'), privilege('INSERT', approvalFields)]);
  for (const table of insert) statements.push([object(database, table), 'INSERT']);
  for (const [table, columns] of Object.entries(update)) statements.push([object(database, table), privilege('UPDATE', columns)]);
  for (const table of remove) statements.push([object(database, table), 'DELETE']);
  return statements;
}

async function checkGrants(db, suffix, expected) {
  const [grants] = await db.query('SHOW GRANTS' + suffix);
  const found = new Set();
  const allowed = new Set(expected.map(([scope, action]) => scope + ' ' + action));
  for (const record of grants) {
    const statement = Object.values(record)[0];
    const grant = /^GRANT (.+) ON (\S+) TO (.+)$/i.exec(statement);
    if (!grant || / WITH GRANT OPTION$/i.test(statement)) {
      throw new Error('The TiDB runtime account must have direct JSREC privileges only, with no roles or grant option.');
    }
    const [, actions, scope] = grant;
    if (scope === '*.*' && actions === 'USAGE') continue;
    for (const action of actions.split(/,\s*(?![^()]*\))/)) {
      const [, verb, columns] = /^([A-Z]+)\s*(?:\((.*)\))?$/.exec(action.trim()) ?? [];
      const normalized = privilege(verb, columns?.split(',').map(column => column.trim().replaceAll('`', '')));
      const key = scope + ' ' + normalized;
      if (!allowed.has(key)) throw new Error('The TiDB runtime account has a grant outside the JSREC privilege policy.');
      found.add(key);
    }
  }
  return found;
}

async function databaseName(db) {
  const { name } = await one(db, 'SELECT DATABASE() AS name');
  if (!/^[A-Za-z0-9_]+$/.test(name ?? '')) throw new Error('Use a TiDB database name containing letters, digits or underscores.');
  return name;
}

export async function grantTidbRuntime(db, user, host = '%') {
  if (!/^[A-Za-z0-9_.-]{1,128}$/.test(user ?? '') || !/^[A-Za-z0-9_.:%-]{1,255}$/.test(host)) {
    throw new Error('Supply the pre-created SQL account in JSREC_TIDB_RUNTIME_USER and optionally JSREC_TIDB_RUNTIME_HOST.');
  }
  const { operator } = await one(db, 'SELECT CURRENT_USER() AS operator');
  if (operator.split('@')[0] === user) throw new Error('Use a separate TiDB operator and runtime account.');
  const account = "'" + user + "'@'" + host + "'";
  const expected = expectedGrants(await databaseName(db));
  const existing = await checkGrants(db, ' FOR ' + account, expected);
  for (const [scope, action] of expected) {
    if (!existing.has(scope + ' ' + action)) await db.query('GRANT ' + action + ' ON ' + scope + ' TO ' + account);
  }
  if ((await checkGrants(db, ' FOR ' + account, expected)).size !== expected.length) {
    throw new Error('The TiDB runtime grants are incomplete.');
  }
}

export async function verifyTidbRuntime(db) {
  const expected = expectedGrants(await databaseName(db));
  if ((await checkGrants(db, '', expected)).size !== expected.length) {
    throw new Error('The TiDB runtime account is missing its JSREC grants. Apply db:tidb grant with the operator account.');
  }
}
