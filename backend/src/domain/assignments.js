import { digest } from '../auth/crypto.js';
import { one, rows } from '../db/mysql.js';
import { conflict, invalid, notFound } from '../http/contracts.js';
import { getCatalog } from './academic.js';
import { auditAdmin, notifyReviewer } from './events.js';
import { applicationSelect, reviewerColumn } from './queries.js';
import { today } from './time.js';

export async function assignmentSnapshot(db, operation, input, lock = false) {
  let history;
  let where;
  let value;
  if (operation === 'placement' || operation === 'mentor') {
    const person = await one(db, 'SELECT id FROM student WHERE id=?' + (lock ? ' FOR UPDATE' : ''), [input.studentId]);
    if (!person) throw notFound();
    history = await Promise.all([
      rows(db, 'SELECT id,class_folder_id,starts_on,ends_on FROM class_enrollment WHERE student_id=? ORDER BY id', [person.id]),
      rows(db, 'SELECT id,mentor_group_id,starts_on,ends_on FROM mentor_assignment WHERE student_id=? ORDER BY id', [person.id]),
    ]);
    where = 'sh.student_id=?';
    value = person.id;
  } else if (operation === 'advisor') {
    await getCatalog(db, 'class', input.classId, lock);
    history = await rows(db, 'SELECT id,advisor_id,starts_on FROM class_advisor_assignment WHERE class_folder_id=? AND ends_on IS NULL', [input.classId]);
    where = 'a.class_folder_id=?';
    value = input.classId;
  } else {
    await getCatalog(db, 'department', input.departmentId, lock);
    history = await one(db, 'SELECT faculty_id FROM department_hod WHERE department_id=?', [input.departmentId]);
    where = 'c.department_id=?';
    value = input.departmentId;
  }
  const requests = await rows(db, `SELECT a.id,a.status,a.mentor_id,a.advisor_id,a.hod_id FROM application a
    JOIN semester_sheet sh ON sh.id=a.sheet_id LEFT JOIN class_folder c ON c.id=a.class_folder_id
    WHERE ${where} AND a.status IN ('pending_mentor','pending_advisor','pending_hod') ORDER BY a.id${lock ? ' FOR UPDATE' : ''}`, [value]);
  return { affected: requests.length, requests: requests.slice(0, 20), fingerprint: digest(JSON.stringify([history, requests])) };
}

async function eligibleClass(db, classId) {
  const folder = await getCatalog(db, 'class', classId);
  const year = await getCatalog(db, 'year', folder.academic_year_id);
  if (folder.archived_at || year.ends_on <= today() ||
      await one(db, `SELECT department_id FROM department_archive WHERE department_id=?`, [folder.department_id])) {
    throw invalid('Choose a class in an available department and a current or future year.');
  }
  return { folder, year };
}

export async function setGroup(db, student, groupId, start, permitReplacement) {
  const group = await one(db, `SELECT g.*,y.starts_on,y.ends_on FROM mentor_group g
    JOIN academic_year y ON y.id=g.academic_year_id WHERE g.id=?`, [groupId]);
  if (!group || group.starts_on > start || group.ends_on <= start) throw invalid('Choose a group in the applicable academic year.');
  const eligible = await one(db, `SELECT e.id FROM class_enrollment e JOIN class_folder c ON c.id=e.class_folder_id
    LEFT JOIN department_archive ar ON ar.department_id=c.department_id WHERE e.student_id=? AND e.academic_year_id=?
    AND e.starts_on<=? AND (e.ends_on IS NULL OR e.ends_on>?) AND c.archived_at IS NULL AND ar.department_id IS NULL LIMIT 1`,
  [student, group.academic_year_id, start, start]);
  if (!eligible) throw invalid('The student does not have an eligible enrollment for this group.');
  const history = await rows(db, 'SELECT id,mentor_group_id,starts_on,ends_on FROM mentor_assignment WHERE student_id=? AND academic_year_id=? FOR UPDATE',
    [student, group.academic_year_id]);
  const current = history.find(record => !record.ends_on);
  if ((current && (!permitReplacement || current.mentor_group_id === group.id || current.starts_on > start)) ||
    history.some(record => record.ends_on && record.ends_on > start)) throw conflict('This change would overlap an existing mentor assignment.');
  if (current) await rows(db, 'UPDATE mentor_assignment SET ends_on=? WHERE id=?', [start, current.id]);
  await rows(db, 'INSERT INTO mentor_assignment (student_id,academic_year_id,mentor_group_id,starts_on) VALUES (?,?,?,?)',
    [student, group.academic_year_id, group.id, start]);
  return `student:${student}:group:${current?.mentor_group_id ?? 'new'}->${group.id}`;
}

export async function applyAssignment(db, actor, operation, input) {
  let subject;
  if (operation === 'placement') {
    const { folder, year } = await eligibleClass(db, input.classId);
    const start = year.starts_on > today() ? year.starts_on : today();
    const current = await one(db, 'SELECT * FROM class_enrollment WHERE student_id=? AND academic_year_id=? AND ends_on IS NULL FOR UPDATE',
      [input.studentId, year.id]);
    if (current && (current.class_folder_id === folder.id || current.starts_on >= start)) throw conflict('The current enrollment cannot be replaced on this date.');
    if (await one(db, `SELECT e.id FROM class_enrollment e JOIN academic_year y ON y.id=e.academic_year_id
      WHERE e.student_id=? AND (y.starts_on>? OR (y.id=? AND e.ends_on>?)) LIMIT 1`,
    [input.studentId, year.starts_on, year.id, start])) throw conflict('The placement would overlap academic history.');
    await rows(db, `INSERT INTO student_academic_year (student_id,academic_year_id) VALUES (?,?)
      ON DUPLICATE KEY UPDATE student_id=student_id`, [input.studentId, year.id]);
    if (current) await rows(db, 'UPDATE class_enrollment SET ends_on=? WHERE id=?', [start, current.id]);
    await rows(db, 'INSERT INTO class_enrollment (student_id,academic_year_id,class_folder_id,starts_on) VALUES (?,?,?,?)',
      [input.studentId, year.id, folder.id, start]);
    await rows(db, `INSERT INTO semester_sheet (student_id,academic_year_id,semester_id)
      SELECT ?,s.academic_year_id,s.id FROM semester s WHERE s.academic_year_id=? AND s.ends_on>? AND NOT EXISTS
       (SELECT 1 FROM semester_sheet sh WHERE sh.student_id=? AND sh.semester_id=s.id)`,
    [input.studentId, year.id, start, input.studentId]);
    if (input.groupId) await setGroup(db, input.studentId, input.groupId, start, true);
    subject = `student:${input.studentId}:class:${current?.class_folder_id ?? 'new'}->${folder.id}`;
  } else if (operation === 'mentor') {
    subject = await setGroup(db, input.studentId, input.groupId, today(), true);
  } else if (operation === 'advisor') {
    const { folder, year } = await eligibleClass(db, input.classId);
    await getCatalog(db, 'staff', input.facultyId);
    const start = year.starts_on > today() ? year.starts_on : today();
    const history = await rows(db, 'SELECT * FROM class_advisor_assignment WHERE class_folder_id=? FOR UPDATE', [folder.id]);
    const current = history.find(record => !record.ends_on);
    if ((current && (current.advisor_id === input.facultyId || current.starts_on >= start)) ||
      history.some(record => record.ends_on && record.ends_on > start)) throw conflict('This would overlap an existing advisor assignment.');
    if (current) await rows(db, 'UPDATE class_advisor_assignment SET ends_on=? WHERE id=?', [start, current.id]);
    await rows(db, 'INSERT INTO class_advisor_assignment (class_folder_id,advisor_id,starts_on) VALUES (?,?,?)', [folder.id, input.facultyId, start]);
    subject = `class:${folder.id}:advisor:${current?.advisor_id ?? 'new'}->${input.facultyId}`;
  } else {
    if (await one(db, 'SELECT department_id FROM department_archive WHERE department_id=?', [input.departmentId])) {
      throw invalid('Restore this department first.');
    }
    await getCatalog(db, 'staff', input.facultyId);
    const current = await one(db, 'SELECT faculty_id FROM department_hod WHERE department_id=? FOR UPDATE', [input.departmentId]);
    if (current?.faculty_id === input.facultyId) throw conflict('This staff member is already the department HOD.');
    await rows(db, `INSERT INTO department_hod (department_id,faculty_id) VALUES (?,?)
      ON DUPLICATE KEY UPDATE faculty_id=?`, [input.departmentId, input.facultyId, input.facultyId]);
    subject = `department:${input.departmentId}:hod:${current?.faculty_id ?? 'new'}->${input.facultyId}`;
  }
  await auditAdmin(db, `academic_${operation}`, subject, actor.id);
  return { subject };
}

export async function rerouteSnapshot(db, id, lock = false) {
  if (lock) await one(db, 'SELECT id FROM application WHERE id=? FOR UPDATE', [id]);
  const application = await one(db, applicationSelect + ' WHERE a.id=?', [id]);
  if (!application) throw notFound();
  const stage = application.status.startsWith('pending_') ? application.status.slice(8) : null;
  let candidate;
  if (stage && !(await one(db, 'SELECT id FROM fine WHERE application_id=? AND stage=?', [id, stage]))) {
    const day = today();
    if (stage === 'mentor') candidate = await one(db, `SELECT g.mentor_id AS id FROM mentor_assignment m
      JOIN mentor_group g ON g.id=m.mentor_group_id JOIN semester_sheet sh ON sh.academic_year_id=m.academic_year_id
      WHERE m.student_id=? AND sh.id=? AND m.starts_on<=? AND (m.ends_on IS NULL OR m.ends_on>?) LIMIT 1`,
    [application.student_id, application.sheet_id, day, day]);
    else if (stage === 'advisor') candidate = await one(db, `SELECT ca.advisor_id AS id FROM class_enrollment e
      JOIN class_advisor_assignment ca ON ca.class_folder_id=e.class_folder_id
      JOIN semester_sheet sh ON sh.academic_year_id=e.academic_year_id WHERE sh.id=? AND e.student_id=?
      AND e.starts_on<=? AND (e.ends_on IS NULL OR e.ends_on>?) AND ca.starts_on<=?
      AND (ca.ends_on IS NULL OR ca.ends_on>?) LIMIT 1`,
    [application.sheet_id, application.student_id, day, day, day, day]);
    else candidate = await one(db, 'SELECT faculty_id AS id FROM department_hod WHERE department_id=?', [application.department_id]);
  }
  const active = candidate && await one(db, `SELECT f.id,f.name FROM account a JOIN faculty f ON f.id=a.faculty_id
      WHERE a.faculty_id=? AND a.active=1 AND a.role=? AND (?<>'hod' OR a.department_id=?)`,
  [candidate.id, stage === 'hod' ? 'hod' : 'faculty', stage, application.department_id]);
  return { application, stage, before: stage ? application[reviewerColumn(stage)] : null,
    after: active?.id ?? null, replacementName: active?.name ?? null };
}

export async function reroute(db, actor, snapshot, reason) {
  const { application, stage, before, after } = snapshot;
  if (!after || !stage || before === after) throw conflict('There is no eligible replacement for the current reviewer.');
  const field = reviewerColumn(stage);
  await rows(db, `UPDATE application SET ${field}=? WHERE id=?`, [after, application.id]);
  await notifyReviewer(db, { ...application, [field]: after }, stage);
  await auditAdmin(db, 'reviewer_rerouted', `application:${application.id}:${stage}:${before}->${after} ${reason}`, actor.id);
  return { id: application.id, stage, reviewer: after };
}
