import { one, rows } from '../db/mysql.js';
import { notFound } from '../http/contracts.js';
import { today, utc } from './time.js';

export const semesterLimits = Object.freeze({ leave: 6, od: 6 });
export const stages = ['mentor', 'advisor', 'hod'];
export const reviewerColumn = stage => {
  if (!stages.includes(stage)) throw notFound();
  return stage + '_id';
};
export const like = search => '%' + search.replace(/[!%_]/g, '!$&') + '%';
export const timestampFields = (row, keys) =>
  Object.fromEntries(Object.entries(row).map(([key, value]) => [key, keys.includes(key) ? utc(value) : value]));

export async function settings(db, config) {
  const entries = await rows(db, `SELECT \`key\`,value FROM institutional_setting
    WHERE \`key\` IN ('FINE_MAX_AMOUNT','POLL_SECONDS','PAUSED_YEAR','PAUSED_SEMESTER')`);
  const stored = Object.fromEntries(entries.map(record => [record.key, record.value]));
  return {
    fineMax: stored.FINE_MAX_AMOUNT ?? config.fineMax, poll: Number(stored.POLL_SECONDS ?? config.pollSeconds ?? 30),
    pausedYear: Number(stored.PAUSED_YEAR ?? 0), pausedSemester: Number(stored.PAUSED_SEMESTER ?? 0),
  };
}

export function currentStudent(db, studentId, policy) {
  const day = today();
  return rows(db, `
    SELECT sy.student_id, sy.academic_year_id, y.name AS academic_year, e.class_folder_id, c.name AS class_name,
      c.archived_at, d.id AS department_id, d.name AS department, d.code AS department_code, l.name AS year_level,
      sec.name AS section, sh.id AS sheet_id, se.id AS semester_id, se.name AS semester,
      se.starts_on, se.ends_on, m.id AS mentor_id, m.name AS mentor,
      a.id AS advisor_id, a.name AS advisor, hod.faculty_id AS hod_id
    FROM student_academic_year sy JOIN academic_year y ON y.id=sy.academic_year_id
    LEFT JOIN class_enrollment e ON e.student_id=sy.student_id AND e.academic_year_id=y.id
      AND e.ends_on IS NULL AND e.starts_on<=?
    LEFT JOIN class_folder c ON c.id=e.class_folder_id LEFT JOIN department d ON d.id=c.department_id
    LEFT JOIN section sec ON sec.id=c.section_id LEFT JOIN year_level l ON l.id=c.year_level_id
    LEFT JOIN class_advisor_assignment ca ON ca.class_folder_id=c.id AND ca.ends_on IS NULL AND ca.starts_on<=?
    LEFT JOIN faculty a ON a.id=ca.advisor_id
    LEFT JOIN mentor_assignment ma ON ma.student_id=sy.student_id AND ma.academic_year_id=y.id
      AND ma.ends_on IS NULL AND ma.starts_on<=?
    LEFT JOIN mentor_group mg ON mg.id=ma.mentor_group_id LEFT JOIN faculty m ON m.id=mg.mentor_id
    LEFT JOIN department_hod hod ON hod.department_id=c.department_id
    LEFT JOIN (semester_sheet sh JOIN semester se ON se.id=sh.semester_id
      AND se.starts_on<=? AND se.ends_on>? AND se.id<>?)
      ON sy.student_id=sh.student_id AND sy.academic_year_id=sh.academic_year_id
    WHERE sy.student_id=? AND y.starts_on<=? AND y.ends_on>? AND y.id<>? LIMIT 2
  `, [day, day, day, day, day, policy.pausedSemester, studentId, day, day, policy.pausedYear]);
}

export const applicationSelect = `SELECT a.id,a.sheet_id,a.kind,a.from_date,a.to_date,a.description,
    a.mentor_informed,a.advisor_informed,a.submitted_at,a.status,a.mentor_id,a.advisor_id,a.hod_id,a.class_folder_id,
    sh.student_id, s.name AS student_name, s.registration_number, c.department_id,
    m.name AS mentor, ca.name AS advisor, h.name AS hod
  FROM application a JOIN semester_sheet sh ON sh.id=a.sheet_id JOIN student s ON s.id=sh.student_id
  LEFT JOIN class_folder c ON c.id=a.class_folder_id JOIN faculty m ON m.id=a.mentor_id
  JOIN faculty ca ON ca.id=a.advisor_id LEFT JOIN faculty h ON h.id=a.hod_id`;
export const applicationSummary = row => timestampFields(row, ['submitted_at']);

export async function applicationDetails(db, application) {
  const decisions = await rows(db, `SELECT d.stage,d.decision,d.remarks,d.decided_at,
    f.name AS reviewer,d.signature_version_id FROM approval_decision d JOIN faculty f ON f.id=d.reviewer_id
    WHERE d.application_id=? ORDER BY FIELD(d.stage,'mentor','advisor','hod')`, [application.id]);
  const fines = await rows(db, `SELECT id,stage,amount,reason,status,assigned_at FROM fine
    WHERE application_id=? ORDER BY id`, [application.id]);
  const evidence = fines.length ? await rows(db, `SELECT p.id,p.fine_id,p.method,p.reference,p.payment_date,p.remarks,
      p.recorded_at,v.decision,v.reason,v.decided_at,staff.name AS reviewer
      FROM payment_declaration p JOIN fine f ON f.id=p.fine_id LEFT JOIN payment_verification v ON v.declaration_id=p.id
      LEFT JOIN faculty staff ON staff.id=v.reviewer_id WHERE f.application_id=? ORDER BY p.id DESC`, [application.id]) : [];
  const byFine = Map.groupBy(evidence, row => row.fine_id);
  return {
    ...applicationSummary(application),
    decisions: decisions.map(row => timestampFields(row, ['decided_at'])),
    fines: fines.map(row => ({ ...timestampFields(row, ['assigned_at']),
      payments: (byFine.get(row.id) ?? []).map(item => timestampFields(item, ['recorded_at', 'decided_at'])) })),
  };
}

export async function ownedApplication(db, studentId, applicationId) {
  const application = await one(db, applicationSelect + ' WHERE a.id=? AND sh.student_id=?', [applicationId, studentId]);
  if (!application) throw notFound();
  return application;
}

export function reviewStage(actor, stage) {
  if ((stage === 'hod' && actor.role !== 'hod') || (stage !== 'hod' && actor.role !== 'faculty')) throw notFound();
  return reviewerColumn(stage);
}

export async function scopedReview(db, actor, stage, applicationId, { lock = false, visible = false } = {}) {
  const column = reviewStage(actor, stage);
  if (lock) {
    const parent = await one(db, `SELECT id FROM application WHERE id=? AND ${column}=? FOR UPDATE`,
      [applicationId, actor.facultyId]);
    if (!parent) throw notFound();
  }
  const application = await one(db, applicationSelect + `
    WHERE a.id=? AND a.${column}=? AND (?<>'hod' OR c.department_id=?)
    ${visible ? 'AND (a.status=? OR EXISTS(SELECT 1 FROM approval_decision WHERE application_id=a.id AND stage=?))' : ''}
  `, [applicationId, actor.facultyId, stage, actor.departmentId ?? null, ...(visible ? [`pending_${stage}`, stage] : [])]);
  if (!application) throw notFound();
  return application;
}
