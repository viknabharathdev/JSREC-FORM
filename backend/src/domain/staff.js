import { normalize } from '../auth/repository.js';
import { one, rows } from '../db/mysql.js';
import { conflict, invalid, notFound } from '../http/contracts.js';
import { getCatalog } from './academic.js';
import { setGroup } from './assignments.js';
import { like } from './queries.js';
import { semesterList } from './records.js';
import { today } from './time.js';

export const live = alias => `${alias}.ends_on IS NULL AND ${alias}.starts_on<=DATE(UTC_TIMESTAMP()+INTERVAL 330 MINUTE)`;
const ownership = `EXISTS (SELECT 1 FROM class_advisor_assignment ca WHERE ca.class_folder_id=c.id AND ca.advisor_id=? AND ${live('ca')})`;

export async function permittedClass(db, actor, folderId, lock = false) {
  const folder = await one(db, `SELECT c.*,d.code AS department_code,y.name AS academic_year,l.name AS year_level,s.name AS section
    FROM class_folder c JOIN department d ON d.id=c.department_id JOIN academic_year y ON y.id=c.academic_year_id
    JOIN year_level l ON l.id=c.year_level_id JOIN section s ON s.id=c.section_id WHERE c.id=?
      AND ${actor.role==='hod'?'c.department_id=? AND c.archived_at IS NULL':ownership}
    ${lock?'FOR UPDATE':''}`,[folderId,actor.role==='hod'?actor.departmentId:actor.facultyId]);
  if (!folder || (actor.role==='hod'&&!actor.currentHod)) throw notFound();
  return folder;
}

export async function permittedGroup(db, actor, id, lock = false) {
  const group = await one(db, `SELECT g.*,y.name AS academic_year,y.starts_on,y.ends_on FROM mentor_group g
    JOIN academic_year y ON y.id=g.academic_year_id WHERE g.id=? AND g.mentor_id=?${lock?' FOR UPDATE':''}`,[id,actor.facultyId]);
  if (!group) throw notFound();
  return group;
}

export function folders(db, actor, input) {
  const filter=actor.role==='hod'?'c.department_id=?':ownership;
  if (actor.role==='hod'&&!actor.currentHod) throw notFound();
  return rows(db,`SELECT c.id,c.name,c.archived_at,d.code AS department_code,y.name AS academic_year,l.name AS year_level,s.name AS section,
      (SELECT COUNT(*) FROM class_enrollment e WHERE e.class_folder_id=c.id AND ${live('e')}) AS students,
      (SELECT COUNT(*) FROM application ap WHERE ap.class_folder_id=c.id AND ap.advisor_id=? AND ap.status='pending_advisor') AS pending
    FROM class_folder c JOIN department d ON d.id=c.department_id JOIN academic_year y ON y.id=c.academic_year_id
    JOIN year_level l ON l.id=c.year_level_id JOIN section s ON s.id=c.section_id
    WHERE ${filter} AND ${input.archived&&actor.role==='faculty'?'c.archived_at IS NOT NULL':'c.archived_at IS NULL'}
      AND (? IS NULL OR c.academic_year_id=?) AND (? IS NULL OR c.year_level_id=?)
      AND (? IS NULL OR c.section_id=?) AND (c.name LIKE ? ESCAPE '!' OR d.code LIKE ? ESCAPE '!')
    ORDER BY y.starts_on DESC,c.name,c.id LIMIT 31 OFFSET ?`,
  [actor.facultyId,actor.role==='hod'?actor.departmentId:actor.facultyId,input.year??null,input.year??null,input.level??null,input.level??null,
    input.section??null,input.section??null,like(input.q),like(input.q),(input.page-1)*30]);
}

export function groups(db, actor, input) {
  return rows(db,`SELECT g.id,g.name,y.name AS academic_year,
      (SELECT COUNT(*) FROM mentor_assignment m WHERE m.mentor_group_id=g.id AND ${live('m')}) AS students
    FROM mentor_group g JOIN academic_year y ON y.id=g.academic_year_id WHERE g.mentor_id=? AND g.name LIKE ? ESCAPE '!'
      AND (? IS NULL OR g.academic_year_id=?) ORDER BY y.starts_on DESC,g.name,g.id LIMIT 31 OFFSET ?`,
  [actor.facultyId,like(input.q),input.year??null,input.year??null,(input.page-1)*30]);
}

export function directory(db, { folder,group,department,advisor,q='',page=1 }) {
  let join='JOIN class_enrollment e ON e.student_id=s.id';
  let filter=`c.department_id=? AND c.archived_at IS NULL AND ${live('e')}`;
  let owner=department;
  if (folder) { filter=`e.class_folder_id=? AND ${live('e')}`; owner=folder; }
  if (advisor) {
    filter=`${live('e')} AND EXISTS(SELECT 1 FROM class_advisor_assignment ca WHERE ca.class_folder_id=c.id
      AND ca.advisor_id=? AND ${live('ca')})`;
    owner=advisor;
  }
  if (group) {
    join=`JOIN mentor_assignment m ON m.student_id=s.id JOIN class_enrollment e ON e.student_id=s.id
      AND e.academic_year_id=m.academic_year_id`;
    filter=`m.mentor_group_id=? AND ${live('m')} AND ${live('e')}`;
    owner=group;
  }
  return rows(db,`SELECT id,name,registration_number,class_name,department_code,academic_year,academic_year_id,active,account_id
    FROM (SELECT s.id,s.name,s.registration_number,c.name AS class_name,d.code AS department_code,
      year.name AS academic_year,e.academic_year_id,a.active,a.id AS account_id,
      ROW_NUMBER() OVER (PARTITION BY s.id ORDER BY year.starts_on DESC,e.id DESC) AS latest
    FROM student s ${join} JOIN class_folder c ON c.id=e.class_folder_id JOIN department d ON d.id=c.department_id
    JOIN academic_year year ON year.id=e.academic_year_id LEFT JOIN account a ON a.student_id=s.id
    WHERE ${filter} AND (s.name LIKE ? ESCAPE '!' OR s.registration_number LIKE ? ESCAPE '!')) directory
    WHERE latest=1 ORDER BY name,id LIMIT 31 OFFSET ?`,[owner,like(q),like(q),(page-1)*30]);
}

export async function canReadSheet(db, actor, sheet, { whole = true } = {}) {
  if (actor.role==='student') return actor.studentId===sheet.student_id;
  if (actor.role==='admin') return false;
  if (actor.role==='faculty' && await one(db,`SELECT m.id FROM mentor_assignment m JOIN mentor_group g ON g.id=m.mentor_group_id
    WHERE m.student_id=? AND m.academic_year_id=? AND g.mentor_id=? AND ${live('m')} LIMIT 1`,
  [sheet.student_id,sheet.academic_year_id,actor.facultyId])) return true;
  if (actor.role==='hod'&&(!actor.currentHod||sheet.department_id!==actor.departmentId)) return false;
  const faculty=actor.role==='faculty';
  const roster=await one(db,`SELECT e.id FROM class_enrollment e JOIN class_folder c ON c.id=e.class_folder_id
    WHERE e.student_id=? AND e.academic_year_id=? AND ${live('e')}
    AND ${faculty?ownership:'c.department_id=? AND c.archived_at IS NULL'} LIMIT 1`,
  [sheet.student_id,sheet.academic_year_id,faculty?actor.facultyId:actor.departmentId]);
  if (!roster) return false;
  if (actor.role!=='hod'||!whole) return true;
  return !await one(db,`SELECT a.id FROM application a LEFT JOIN class_folder c ON c.id=a.class_folder_id
     WHERE a.sheet_id=? AND (c.department_id IS NULL OR c.department_id<>?) LIMIT 1`,[sheet.id,actor.departmentId]);
}

export async function visibleStudent(db, actor, studentId, bound = {}) {
  if (bound.folder) await permittedClass(db,actor,bound.folder);
  if (bound.group) await permittedGroup(db,actor,bound.group);
  const isHod=actor.role==='hod';
  const owner=isHod?actor.departmentId:actor.facultyId;
  const enrollment=`EXISTS(SELECT 1 FROM class_enrollment e JOIN class_folder c ON c.id=e.class_folder_id
    WHERE e.student_id=sh.student_id AND e.academic_year_id=sh.academic_year_id AND ${live('e')}
    AND ${isHod?'c.department_id=? AND c.archived_at IS NULL':ownership} AND (? IS NULL OR c.id=?))`;
  const membership=`EXISTS(SELECT 1 FROM mentor_assignment m JOIN mentor_group g ON g.id=m.mentor_group_id
    WHERE m.student_id=sh.student_id AND m.academic_year_id=sh.academic_year_id AND g.mentor_id=?
    AND (? IS NULL OR g.id=?) AND ${live('m')})`;
  const permitted=bound.folder||isHod?enrollment:bound.group?membership:`(${enrollment} OR ${membership})`;
  const classArgs=[owner,bound.folder??null,bound.folder??null];
  const groupArgs=[actor.facultyId,bound.group??null,bound.group??null];
  const args=bound.folder||isHod?classArgs:bound.group?groupArgs:[...classArgs,...groupArgs];
  const records=await rows(db,`SELECT sh.id FROM semester_sheet sh WHERE sh.student_id=? AND ${permitted}`,[studentId,...args]);
  const allowed=new Set(records.map(row=>row.id));
  const terms=(await semesterList(db,studentId)).filter(row=>allowed.has(row.id)&&(!isHod||row.department_id===actor.departmentId));
  if (!terms.length) throw notFound();
  return { profile:{ id:studentId,name:terms[0].student_name,registration_number:terms[0].registration_number },terms };
}

export async function candidate(db, group, registration, lock = false) {
  const code=normalize(registration);
  if (!code) throw notFound();
  const day=today();
  if (day<group.starts_on||day>=group.ends_on||await one(db,"SELECT value FROM institutional_setting WHERE `key`='PAUSED_YEAR' AND CAST(value AS UNSIGNED)=?",[group.academic_year_id])) {
    throw conflict('Only the current academic year accepts new mentees.');
  }
  const student=await one(db,`SELECT s.id,s.name,s.registration_number,d.code AS department_code,c.name AS class_name
    FROM student s JOIN class_enrollment e ON e.student_id=s.id JOIN class_folder c ON c.id=e.class_folder_id
    JOIN department d ON d.id=c.department_id LEFT JOIN department_archive ar ON ar.department_id=d.id
    WHERE s.registration_number=? AND e.academic_year_id=? AND ${live('e')} AND c.archived_at IS NULL
    AND ar.department_id IS NULL AND NOT EXISTS(SELECT 1 FROM mentor_assignment m WHERE m.student_id=s.id
      AND m.academic_year_id=e.academic_year_id AND m.ends_on IS NULL)${lock?' FOR UPDATE':''}`,
  [code,group.academic_year_id]);
  if (!student) throw notFound();
  return student;
}

export async function addMentee(db, actor, groupId, identifier) {
  const group=await permittedGroup(db,actor,groupId,true);
  const student=await candidate(db,group,identifier,true);
  await setGroup(db,student.id,group.id,today(),false);
  return { id:student.id };
}

export async function removeMentee(db, actor, groupId, id) {
  const group=await permittedGroup(db,actor,groupId,true);
  const student=await one(db,'SELECT id FROM student WHERE id=? FOR UPDATE',[id]);
  const membership=student&&await one(db,`SELECT id FROM mentor_assignment m WHERE mentor_group_id=? AND student_id=? AND ${live('m')} FOR UPDATE`,[group.id,id]);
  if (!membership) throw notFound();
  const date=today();
  if(date<group.starts_on||date>=group.ends_on) throw conflict('Historical assignments cannot be removed.');
  await rows(db,'UPDATE mentor_assignment SET ends_on=? WHERE id=?',[date,membership.id]);
  return { id };
}

export async function activeYear(db, id) {
  const year=await getCatalog(db,'year',id,true);
  if(year.starts_on>today()||year.ends_on<=today()||await one(db,"SELECT value FROM institutional_setting WHERE `key`='PAUSED_YEAR' AND CAST(value AS UNSIGNED)=?",[id])) {
    throw invalid('Choose the current academic year.');
  }
  return year;
}
