import { one, rows } from '../db/mysql.js';
import { notFound } from '../http/contracts.js';
import { applicationSummary, timestampFields } from './queries.js';

const sheetSelect = predicate => `SELECT sh.id,sh.student_id,sh.academic_year_id,sh.semester_id,sh.download_enabled,
  student.name AS student_name,student.registration_number,y.name AS academic_year,
  term.name AS semester,term.starts_on,term.ends_on,dept.id AS department_id,dept.code AS department_code,
  dept.name AS department,level.name AS year_level,sec.name AS section,cl.name AS class_name,num.number AS semester_number
  FROM (
    SELECT s.id,s.student_id,s.academic_year_id,s.semester_id,s.download_enabled,
      (SELECT e.class_folder_id FROM class_enrollment e WHERE e.student_id=s.student_id
        AND e.academic_year_id=s.academic_year_id AND e.starts_on<t.ends_on
        AND (e.ends_on IS NULL OR e.ends_on>t.starts_on) ORDER BY e.starts_on DESC,e.id DESC LIMIT 1) AS class_folder_id
    FROM semester_sheet s JOIN semester t ON t.id=s.semester_id WHERE ${predicate}
  ) sh JOIN student ON student.id=sh.student_id JOIN academic_year y ON y.id=sh.academic_year_id
  JOIN semester term ON term.id=sh.semester_id
  LEFT JOIN class_folder cl ON cl.id=sh.class_folder_id LEFT JOIN department dept ON dept.id=cl.department_id
  LEFT JOIN year_level level ON level.id=cl.year_level_id LEFT JOIN section sec ON sec.id=cl.section_id
  LEFT JOIN semester_number num ON num.semester_id=term.id AND num.year_level_id=cl.year_level_id`;

export function semesterList(db, student, offset = 0) {
  return rows(db, sheetSelect('s.student_id=?') + ' ORDER BY term.starts_on DESC,sh.id DESC LIMIT 31 OFFSET ?', [student,offset]);
}
export async function semester(db, id) {
  const row = await one(db, sheetSelect('s.id=?'), [id]);
  if (!row) throw notFound();
  return row;
}

export async function sheetEntries(db, sheetId, filter = {}) {
  const restriction = filter.department ? ' AND owner.department_id=?' : '';
  const applications = await rows(db, `SELECT a.id,a.kind,a.from_date,a.to_date,a.description,a.status,a.submitted_at,
     a.mentor_informed,a.advisor_informed,owner.department_id FROM application a
    LEFT JOIN class_folder owner ON owner.id=a.class_folder_id WHERE a.sheet_id=?${restriction}
    ORDER BY a.from_date,a.to_date,a.id`, [sheetId,...(filter.department?[filter.department]:[])]);
  const decisions = await rows(db, `SELECT ad.application_id,ad.stage,ad.decision,ad.remarks,ad.decided_at,
    ad.signature_version_id,sv.sha256,sv.storage_key,fac.name AS reviewer
    FROM approval_decision ad JOIN application a ON a.id=ad.application_id JOIN faculty fac ON fac.id=ad.reviewer_id
    LEFT JOIN signature_version sv ON sv.id=ad.signature_version_id
    LEFT JOIN class_folder owner ON owner.id=a.class_folder_id WHERE a.sheet_id=?${restriction}
    ORDER BY FIELD(ad.stage,'mentor','advisor','hod')`,
  [sheetId,...(filter.department?[filter.department]:[])]);
  const keyed = Map.groupBy(decisions, row => row.application_id);
  return applications.map(item => ({ ...applicationSummary(item),
    decisions: (keyed.get(item.id)??[]).map(({ sha256,storage_key,...row }) => ({
      ...timestampFields(row,['decided_at']),
      ...(filter.internal ? { sha256,storage_key } : {}),
    })),
  }));
}

export async function recordedVersion(db, applicationId, stage) {
  const version = await one(db, `SELECT sv.id,sv.sha256,sv.storage_key FROM approval_decision d
    JOIN signature_version sv ON sv.id=d.signature_version_id AND sv.reviewer_id=d.reviewer_id
    WHERE d.application_id=? AND d.stage=? AND d.decision='approve'`,[applicationId,stage]);
  if (!version) throw notFound();
  return version;
}
