import { Router } from 'express';
import { z } from 'zod';
import { authenticated } from '../auth/http.js';
import { lockedAccount } from '../auth/service.js';
import { one, rows, transaction } from '../db/mysql.js';
import { applicationDetails, applicationSelect, applicationSummary, currentStudent, like, ownedApplication,
  reviewStage, scopedReview, semesterLimits, settings, stages, timestampFields } from '../domain/queries.js';
import { assignFine, decide, ownedFine, paymentHistory, recordPayment, reviewBlock, submitApplication, verifyPayment } from '../domain/workflow.js';
import { recordedVersion, semester, semesterList, sheetEntries } from '../domain/records.js';
import { readStoredSignature } from '../domain/signatures.js';
import { date, id, notFound, pageQuery, paginated, respond } from './contracts.js';

const kind = z.enum(['leave', 'od']);
const stage = z.enum(stages);
const payable = z.enum(['mentor', 'advisor']);
const pagination = pageQuery.extend({ kind: kind.optional() });
const remarks = z.string().trim().max(1000).default('');
const searchable = "(s.registration_number LIKE ? ESCAPE '!' OR s.name LIKE ? ESCAPE '!')";

export function studentRoutes(pool, config) {
  const router = Router();
  router.use(authenticated('student'));
  router.get('/dashboard', async (req, res) => {
    const policy = await settings(pool, config);
    const { studentId: student } = req.actor;
    const [current, stats, fineStats, last, notices] = await Promise.all([
      currentStudent(pool, student, policy),
      one(pool, `SELECT COUNT(*) AS total, COALESCE(SUM(a.status LIKE 'pending%'),0) AS pending,
        COALESCE(SUM(a.status='approved'),0) AS approved, COALESCE(SUM(a.status='rejected'),0) AS rejected
        FROM application a JOIN semester_sheet sh ON sh.id=a.sheet_id WHERE sh.student_id=?`, [student]),
      one(pool, `SELECT COALESCE(SUM(IF(f.status='verified',0,f.amount)),0) AS outstanding,
        COALESCE(SUM(IF(f.status='verified',f.amount,0)),0) AS verified
        FROM fine f JOIN application a ON a.id=f.application_id JOIN semester_sheet sh ON sh.id=a.sheet_id
        WHERE sh.student_id=?`, [student]),
      rows(pool, applicationSelect + ' WHERE sh.student_id=? ORDER BY a.submitted_at DESC,a.id DESC LIMIT 5', [student]),
      one(pool, 'SELECT COUNT(*) AS unread FROM notification WHERE account_id=? AND read_at IS NULL', [req.actor.id]),
    ]);
    const term = current.length === 1 ? current[0] : null;
    const usage = term?.sheet_id ? await rows(pool, 'SELECT kind,COUNT(*) AS used FROM application WHERE sheet_id=? GROUP BY kind', [term.sheet_id]) : [];
    const used = Object.fromEntries(usage.map(row => [row.kind, row.used]));
    const remaining = Object.fromEntries(Object.entries(semesterLimits)
      .map(([type, limit]) => [type, Math.max(0, limit - (used[type] ?? 0))]));
    respond(res, {
      profile: { name: req.actor.name, registerNumber: req.actor.identifier },
      term, stats, fines: fineStats, recent: last.map(applicationSummary), remaining, unread: notices.unread,
      canApply: Boolean(term?.sheet_id && term.class_folder_id && !term.archived_at && term.mentor_id && term.advisor_id),
    });
  });
  router.get('/applications', async (req, res) => {
    const params = pagination.parse(req.query);
    const results = await rows(pool, applicationSelect + `
      WHERE sh.student_id=? AND (? IS NULL OR a.kind=?) ORDER BY a.submitted_at DESC,a.id DESC LIMIT 31 OFFSET ?
    `, [req.actor.studentId, params.kind ?? null, params.kind ?? null, (params.page - 1) * 30]);
    paginated(res, results.map(applicationSummary), params.page);
  });
  router.get('/applications/:id', async (req, res) => {
    const item = await ownedApplication(pool, req.actor.studentId, id.parse(req.params.id));
    respond(res, await applicationDetails(pool, item));
  });
  router.post('/applications', async (req, res) => {
    const input = z.object({ kind, date, description: z.string().trim().min(1).max(500) }).strict().parse(req.body);
    respond(res, await submitApplication(pool, config, req.actor, input), 201);
  });
  router.get('/semesters', async (req,res) => {
    const { page } = pageQuery.parse(req.query);
    paginated(res,await semesterList(pool,req.actor.studentId,(page-1)*30),page);
  });
  router.get('/semesters/:id', async (req,res) => {
    const record=await semester(pool,id.parse(req.params.id));
    if (record.student_id!==req.actor.studentId) throw notFound();
    respond(res,{ ...record,applications:await sheetEntries(pool,record.id) });
  });
  router.get('/applications/:id/signatures/:stage', async (req,res) => {
    const applicationId=id.parse(req.params.id);
    await ownedApplication(pool,req.actor.studentId,applicationId);
    const version=await recordedVersion(pool,applicationId,stage.parse(req.params.stage));
    try { res.type('image/png').set('Cache-Control','private, no-store').send(await readStoredSignature(pool,version)); }
    catch { throw notFound(); }
  });
  router.get('/fines', async (req, res) => {
    const { page } = pageQuery.parse(req.query);
    const items = await rows(pool, `SELECT f.id,f.application_id,f.stage,f.amount,f.reason,f.status,f.assigned_at
      FROM fine f JOIN application a ON a.id=f.application_id JOIN semester_sheet sh ON sh.id=a.sheet_id
      WHERE sh.student_id=? ORDER BY f.id DESC LIMIT 31 OFFSET ?`, [req.actor.studentId, (page - 1) * 30]);
    paginated(res, items.map(item => timestampFields(item, ['assigned_at'])), page);
  });
  router.get('/fines/:id', async (req, res) => {
    await fineDetails(pool, req, res);
  });
  router.post('/fines/:id/payment', async (req, res) => {
    const input = z.object({ method: z.enum(['cash', 'bank_transfer', 'other']), reference: z.string().trim().max(120).default(''),
      paymentDate: date, remarks }).strict().refine(value => value.method !== 'bank_transfer' || value.reference,
      { path: ['reference'], message: 'Enter a reference for a bank transfer.' }).parse(req.body);
    respond(res, await recordPayment(pool, req.actor, id.parse(req.params.id), input), 201);
  });
  return router;
}

async function fineDetails(pool, req, res, selected) {
  const fine = await ownedFine(pool, req.actor, id.parse(req.params.id), selected);
  const payments = await paymentHistory(pool, fine.id);
  respond(res, { ...timestampFields(fine, ['assigned_at']),
    payments: payments.map(item => timestampFields(item, ['recorded_at', 'decided_at'])) });
}

export function reviewRoutes(pool, config) {
  const router = Router();
  router.use(authenticated('faculty', 'hod'));
  router.get('/:stage', async (req, res) => {
    const selected = stage.parse(req.params.stage);
    const reviewer = reviewStage(req.actor, selected);
    const params = pagination.extend({
      status: z.enum(['pending', 'approved', 'rejected']).default('pending'), classId: id.optional(),
    }).parse(req.query);
    if (params.classId) {
      if (selected !== 'advisor' || !(await one(pool, `SELECT id FROM class_advisor_assignment
        WHERE class_folder_id=? AND advisor_id=? AND ends_on IS NULL
        AND starts_on<=DATE(UTC_TIMESTAMP()+INTERVAL 330 MINUTE)`, [params.classId, req.actor.facultyId]))) throw notFound();
    }
    const decisionFilter = params.status !== 'pending';
    const state = decisionFilter ? `EXISTS (SELECT 1 FROM approval_decision ad
      WHERE ad.application_id=a.id AND ad.stage=? AND ad.decision=?)` : 'a.status=?';
    const results = await rows(pool, applicationSelect + `
      WHERE a.${reviewer}=? AND (?<>'hod' OR c.department_id=?) AND ${state}
        AND (? IS NULL OR a.class_folder_id=?) AND (? IS NULL OR a.kind=?) AND ${searchable}
      ORDER BY a.submitted_at DESC,a.id DESC LIMIT 31 OFFSET ?
    `, [req.actor.facultyId, selected, req.actor.departmentId ?? null,
      ...(decisionFilter ? [selected, params.status === 'approved' ? 'approve' : 'reject'] : [`pending_${selected}`]),
      params.classId ?? null, params.classId ?? null, params.kind ?? null, params.kind ?? null,
      like(params.q), like(params.q), (params.page - 1) * 30]);
    paginated(res, results.map(applicationSummary), params.page);
  });
  router.get('/:stage/:id', async (req, res) => {
    const selected = stage.parse(req.params.stage);
    const application = await scopedReview(pool, req.actor, selected, id.parse(req.params.id), { visible: true });
    const data = await applicationDetails(pool, application);
    const blocker = await reviewBlock(pool, application, selected);
    const signature = await one(pool, 'SELECT id FROM signature_version WHERE reviewer_id=? AND active_slot=1', [req.actor.facultyId]);
    respond(res, { ...data, stage: selected, blocker, signatureVersionId: signature?.id ?? null });
  });
  router.post('/:stage/:id/decision', async (req, res) => {
    const input = z.object({ decision: z.enum(['approve', 'reject']), remarks, signatureVersionId: id.nullish(), advisorInformed: z.literal(true).optional() })
      .strict().refine(value => value.decision !== 'reject' || value.remarks, { path: ['remarks'], message: 'Enter a rejection reason.' })
      .parse(req.body);
    respond(res, await decide(pool, req.actor, stage.parse(req.params.stage), id.parse(req.params.id), input));
  });
  router.post('/:stage/:id/fine', authenticated('faculty'), async (req, res) => {
    const input = z.object({ amount: z.string().trim().regex(/^[0-9]{1,8}(?:\.[0-9]{1,2})?$/),
      reason: z.string().trim().min(1).max(1000) }).strict().parse(req.body);
    respond(res, await assignFine(pool, config, req.actor, payable.parse(req.params.stage), id.parse(req.params.id), input), 201);
  });
  return router;
}

export function paymentRoutes(pool) {
  const router = Router();
  router.use(authenticated('faculty'));
  router.get('/:stage', async (req, res) => {
    const selected = payable.parse(req.params.stage);
    const { page, q, status } = pageQuery.extend({ status: z.enum(['pending_verification', 'outstanding', 'verified']).default('pending_verification') }).parse(req.query);
    const items = await rows(pool, `SELECT f.id,f.application_id,f.amount,f.reason,f.status,f.stage,s.registration_number,s.name AS student_name
      FROM fine f JOIN application a ON a.id=f.application_id JOIN semester_sheet sh ON sh.id=a.sheet_id
      JOIN student s ON s.id=sh.student_id WHERE a.advisor_id=? AND f.stage=? AND f.status=? AND ${searchable}
      ORDER BY f.id DESC LIMIT 31 OFFSET ?`, [req.actor.facultyId, selected, status, like(q), like(q), (page - 1) * 30]);
    paginated(res, items, page);
  });
  router.get('/:stage/:id', (req, res) => fineDetails(pool, req, res, payable.parse(req.params.stage)));
  router.post('/:stage/:id/verification', async (req, res) => {
    const input = z.object({ decision: z.enum(['verified', 'rejected']), declarationId: id, reason: remarks })
      .strict().refine(value => value.decision !== 'rejected' || value.reason, { path: ['reason'], message: 'Enter a rejection reason.' })
      .parse(req.body);
    respond(res, await verifyPayment(pool, req.actor, payable.parse(req.params.stage), id.parse(req.params.id), input));
  });
  return router;
}

export function notificationRoutes(pool, config) {
  const router = Router();
  router.use(authenticated());
  router.get('/', async (req, res) => {
    const { page, unread } = pageQuery.extend({ unread: z.literal('1').optional() }).parse(req.query);
    const notices = await rows(pool, `SELECT id,kind,application_id,stage,created_at,read_at FROM notification
      WHERE account_id=? AND (?=0 OR read_at IS NULL) ORDER BY id DESC LIMIT 31 OFFSET ?`,
    [req.actor.id, Boolean(unread), (page - 1) * 30]);
    paginated(res, notices.map(notice => timestampFields(notice, ['created_at', 'read_at'])), page);
  });
  router.get('/summary', async (req,res) => {
    const [count,policy]=await Promise.all([
      one(pool,'SELECT COUNT(*) AS unread FROM notification WHERE account_id=? AND read_at IS NULL',[req.actor.id]),
      settings(pool,config),
    ]);
    respond(res,{...count,pollSeconds:policy.poll});
  });
  router.post('/read-all', async (req, res) => {
    await transaction(pool, async db => {
      await lockedAccount(db, req.actor);
      await rows(db, 'UPDATE notification SET read_at=UTC_TIMESTAMP() WHERE account_id=? AND read_at IS NULL', [req.actor.id]);
    });
    respond(res, { read: true });
  });
  router.post('/:id/read', async (req, res) => {
    const notice = id.parse(req.params.id);
    await transaction(pool, async db => {
      await lockedAccount(db, req.actor);
      if (!await one(db, 'SELECT id FROM notification WHERE account_id=? AND id=?', [req.actor.id, notice])) throw notFound();
      await rows(db, 'UPDATE notification SET read_at=COALESCE(read_at,UTC_TIMESTAMP()) WHERE account_id=? AND id=?', [req.actor.id, notice]);
    });
    respond(res, { read: true });
  });
  return router;
}
