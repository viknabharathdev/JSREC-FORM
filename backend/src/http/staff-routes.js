import express, { Router } from 'express';
import { z } from 'zod';
import { authenticated } from '../auth/http.js';
import { lockedAccount } from '../auth/service.js';
import { one, rows, transaction } from '../db/mysql.js';
import { createClass, enroll, setArchive } from '../domain/academic.js';
import { auditAdmin } from '../domain/events.js';
import { applicationSelect, applicationSummary, like, reviewStage, scopedReview, stages, timestampFields } from '../domain/queries.js';
import { recordedVersion, semester, sheetEntries } from '../domain/records.js';
import { imageTypes, normalizeSignature, ownSignature, readStoredSignature, replaceSignature } from '../domain/signatures.js';
import { activeYear, addMentee, candidate, canReadSheet, directory, folders, groups, live, permittedClass,
  permittedGroup, removeMentee, visibleStudent } from '../domain/staff.js';
import { today } from '../domain/time.js';
import { claimHod } from '../domain/workflow.js';
import { forbidden, id, notFound, pageQuery, paginated, respond } from './contracts.js';

const name=z.string().trim().min(1).max(160);
const foldersQuery=pageQuery.extend({ year:id.optional(),level:id.optional(),section:id.optional(),archived:z.literal('1').optional() });
const groupQuery=pageQuery.extend({ year:id.optional() });
const requestedId=req=>id.parse(req.params.id);
const tx=(pool,req,run)=>transaction(pool,async db=>run(db,await lockedAccount(db,req.actor)));

async function staffOptions(pool, actor) {
  const [years,levels,sections,departments]=await Promise.all([
    rows(pool,`SELECT y.id,y.name,y.starts_on,y.ends_on FROM academic_year y LEFT JOIN academic_year_archive a
      ON a.academic_year_id=y.id WHERE a.academic_year_id IS NULL ORDER BY y.starts_on DESC`),
    rows(pool,'SELECT id,name FROM year_level ORDER BY id'),
    rows(pool,'SELECT id,name FROM section ORDER BY name'),
    actor.departmentId?rows(pool,'SELECT id,name,code FROM department WHERE id=?',[actor.departmentId]):[],
  ]);
  return { years,levels,sections,departments };
}

export function facultyRoutes(pool) {
  const router=Router();
  router.use(authenticated('faculty'));
  router.get('/dashboard',async(req,res)=>{
    const faculty=req.actor.facultyId;
    const [stats,classes,mentees,queue,history,payments]=await Promise.all([
      one(pool,`SELECT (SELECT COUNT(*) FROM class_advisor_assignment ca WHERE ca.advisor_id=? AND ${live('ca')}) AS classes,
        (SELECT COUNT(*) FROM mentor_group WHERE mentor_id=?) AS mentor_groups,
        (SELECT COUNT(DISTINCT student_id) FROM
          (SELECT e.student_id FROM class_enrollment e JOIN class_advisor_assignment ca ON ca.class_folder_id=e.class_folder_id
           WHERE ca.advisor_id=? AND ${live('ca')} AND ${live('e')}
           UNION SELECT m.student_id FROM mentor_assignment m JOIN mentor_group g ON g.id=m.mentor_group_id
           WHERE g.mentor_id=? AND ${live('m')}) members) AS students`,[faculty,faculty,faculty,faculty]),
      folders(pool,req.actor,{q:'',page:1}),
      groups(pool,req.actor,{q:'',page:1}),
      one(pool,`SELECT SUM(status='pending_mentor' AND mentor_id=?) AS mentor,
        SUM(status='pending_advisor' AND advisor_id=?) AS advisor FROM application
        WHERE (mentor_id=? AND status='pending_mentor') OR (advisor_id=? AND status='pending_advisor')`,[faculty,faculty,faculty,faculty]),
      rows(pool,'SELECT stage,decision,COUNT(*) AS count FROM approval_decision WHERE reviewer_id=? GROUP BY stage,decision',[faculty]),
      one(pool,`SELECT COUNT(*) AS pending FROM fine f JOIN application a ON a.id=f.application_id
        WHERE a.advisor_id=? AND f.status='pending_verification'`,[faculty]),
    ]);
    respond(res,{ stats,classes:classes.slice(0,4),groups:mentees.slice(0,4),queue,history,payments:payments.pending,
      roles:{ advisor:stats.classes>0||queue.advisor>0||history.some(entry=>entry.stage==='advisor'),
        mentor:req.actor.mentor||stats.mentor_groups>0||queue.mentor>0||history.some(entry=>entry.stage==='mentor') } });
  });
  router.get('/capabilities',async(req,res)=>{
    const faculty=req.actor.facultyId;
    const flags=await one(pool,`SELECT EXISTS(SELECT 1 FROM class_advisor_assignment ca WHERE ca.advisor_id=? AND ${live('ca')})
      OR EXISTS(SELECT 1 FROM application WHERE advisor_id=?) AS advisor,
      EXISTS(SELECT 1 FROM mentor_group WHERE mentor_id=?) OR EXISTS(SELECT 1 FROM application WHERE mentor_id=?) AS mentor`,
      [faculty,faculty,faculty,faculty]);
    respond(res,{advisor:!!flags.advisor,mentor:!!flags.mentor||req.actor.mentor});
  });
  router.get('/records',async(req,res)=>{
    const {q,page}=pageQuery.parse(req.query);
    const escaped='%'+q.replace(/[!%_]/g,'!$&')+'%';
    const records=await rows(pool,`SELECT s.id,s.name,s.registration_number FROM student s WHERE
      (EXISTS(SELECT 1 FROM class_enrollment e JOIN class_advisor_assignment ca ON ca.class_folder_id=e.class_folder_id
        WHERE e.student_id=s.id AND ca.advisor_id=? AND ${live('ca')} AND ${live('e')}) OR
       EXISTS(SELECT 1 FROM mentor_assignment m JOIN mentor_group g ON g.id=m.mentor_group_id
        WHERE m.student_id=s.id AND g.mentor_id=? AND ${live('m')}))
      AND (s.name LIKE ? ESCAPE '!' OR s.registration_number LIKE ? ESCAPE '!')
      ORDER BY s.name,s.id LIMIT 31 OFFSET ?`,[req.actor.facultyId,req.actor.facultyId,escaped,escaped,(page-1)*30]);
    paginated(res,records,page);
  });
  router.get('/records/:id',async(req,res)=>respond(res,await visibleStudent(pool,req.actor,requestedId(req))));
  router.get('/options',async(req,res)=>respond(res,await staffOptions(pool,req.actor)));
  router.get('/classes',async(req,res)=>{
    const input=foldersQuery.parse(req.query);
    paginated(res,await folders(pool,req.actor,input),input.page);
  });
  router.post('/classes',async(req,res)=>{
    const input=z.object({ name,academicYearId:id,departmentId:id,yearLevelId:id,sectionId:id }).strict().parse(req.body);
    const key=await tx(pool,req,async(db,account)=>{
      if(!account.department_id)throw forbidden();
      return createClass(db,input,account);
    });
    respond(res,{id:key},201);
  });
  router.get('/classes/:id',async(req,res)=>{
    const folder=await permittedClass(pool,req.actor,requestedId(req));
    const {q,page}=pageQuery.parse(req.query);
    const items=await directory(pool,{folder:folder.id,q,page});
    respond(res,{folder,items:items.slice(0,30),pagination:{page,hasNext:items.length>30}});
  });
  router.patch('/classes/:id',async(req,res)=>{
    const folderId=requestedId(req);
    const input=z.object({ name:name.optional(),archived:z.boolean().optional() }).strict().refine(value=>
      Boolean(value.name)!==(value.archived!==undefined),'Choose one folder change.').parse(req.body);
    const result=await tx(pool,req,async db=>{
      const folder=await permittedClass(db,req.actor,folderId,true);
      if(input.archived!==undefined)return setArchive(db,req.actor,'class',folder.id,!input.archived);
      await rows(db,'UPDATE class_folder SET name=? WHERE id=?',[input.name,folder.id]);
      return {id:folder.id,name:input.name};
    });
    respond(res,result);
  });
  router.post('/classes/:id/students',async(req,res)=>{
    const folder=requestedId(req);
    const input=z.object({ identifier:z.string().trim().min(1).max(48),name:name.optional(),email:z.email().max(254).optional() }).strict().parse(req.body);
    const result=await tx(pool,req,async db=>{
      const room=await permittedClass(db,req.actor,folder);
      await activeYear(db,room.academic_year_id);
      const student=await enroll(db,{...input,classId:folder,startsOn:today()},
        {faculty:req.actor.facultyId,newOnly:!!input.name,existingOnly:!input.name});
      await auditAdmin(db,'student_added',`student:${student.id}:class:${folder}`,req.actor.id);
      return student;
    });
    respond(res,result,201);
  });
  router.get('/classes/:id/students/:student',async(req,res)=>respond(res,
    await visibleStudent(pool,req.actor,id.parse(req.params.student),{folder:requestedId(req)})));
  router.get('/groups',async(req,res)=>{
    const input=groupQuery.parse(req.query);
    paginated(res,await groups(pool,req.actor,input),input.page);
  });
  router.post('/groups',async(req,res)=>{
    const input=z.object({name,academicYearId:id}).strict().parse(req.body);
    const key=await tx(pool,req,async(db,account)=>{
      if(!account.mentor_enabled)throw forbidden('This account is not authorized to create mentor groups.');
      await activeYear(db,input.academicYearId);
      return (await rows(db,'INSERT INTO mentor_group (name,academic_year_id,mentor_id) VALUES (?,?,?)',
        [input.name,input.academicYearId,account.faculty_id])).insertId;
    });
    respond(res,{id:key},201);
  });
  router.get('/groups/:id',async(req,res)=>{
    const group=await permittedGroup(pool,req.actor,requestedId(req));
    const {q,page}=pageQuery.parse(req.query);
    const items=await directory(pool,{group:group.id,q,page});
    respond(res,{group,items:items.slice(0,30),pagination:{page,hasNext:items.length>30}});
  });
  router.get('/groups/:id/lookup',async(req,res)=>{
    if(!req.actor.mentor)throw forbidden();
    const group=await permittedGroup(pool,req.actor,requestedId(req));
    const { identifier }=z.object({ identifier:z.string().trim().min(1).max(48) }).parse(req.query);
    respond(res,await candidate(pool,group,identifier));
  });
  router.post('/groups/:id/students',async(req,res)=>{
    const groupId=requestedId(req);
    const {identifier}=z.object({identifier:z.string().trim().min(1).max(48)}).strict().parse(req.body);
    const result=await tx(pool,req,async(db,account)=>{
      if(!account.mentor_enabled)throw forbidden();
      return addMentee(db,req.actor,groupId,identifier);
    });
    respond(res,result,201);
  });
  router.delete('/groups/:id/students/:student',async(req,res)=>{
    const result=await tx(pool,req,async(db,account)=>{
      if(!account.mentor_enabled)throw forbidden();
      return removeMentee(db,req.actor,requestedId(req),id.parse(req.params.student));
    });
    respond(res,result);
  });
  router.get('/groups/:id/students/:student',async(req,res)=>respond(res,
    await visibleStudent(pool,req.actor,id.parse(req.params.student),{group:requestedId(req)})));
  return router;
}

export function hodRoutes(pool) {
  const router=Router();
  router.use(authenticated('hod'));
  router.get('/dashboard',async(req,res)=>{
    const actor=req.actor;
    const [counts,directoryTotals]=await Promise.all([
      one(pool,`SELECT COALESCE(SUM(a.status='pending_hod'),0) AS pending,
        COALESCE(SUM(a.status='approved'),0) AS approved,COALESCE(SUM(a.status='rejected'),0) AS rejected
        FROM application a JOIN class_folder c ON c.id=a.class_folder_id WHERE c.department_id=? AND a.hod_id=?`,
      [actor.departmentId,actor.facultyId]),
      actor.currentHod?one(pool,`SELECT (SELECT COUNT(*) FROM class_folder WHERE department_id=? AND archived_at IS NULL) AS classes,
          (SELECT COUNT(DISTINCT e.student_id) FROM class_enrollment e JOIN class_folder c ON c.id=e.class_folder_id
            WHERE c.department_id=? AND c.archived_at IS NULL AND ${live('e')}) AS students,
          (SELECT COUNT(*) FROM account WHERE department_id=? AND role='faculty' AND active=1) AS faculty`,
      [actor.departmentId,actor.departmentId,actor.departmentId]):null,
    ]);
    respond(res,{counts,directory:directoryTotals});
  });
  router.use((req,_res,next)=>{
    if(!req.actor.currentHod)throw notFound();
    next();
  });
  router.get('/options',async(req,res)=>respond(res,await staffOptions(pool,req.actor)));
  router.get('/classes',async(req,res)=>{
    const input=foldersQuery.parse(req.query);
    paginated(res,await folders(pool,req.actor,input),input.page);
  });
  router.get('/classes/:id',async(req,res)=>{
    const folder=await permittedClass(pool,req.actor,requestedId(req));
    const {q,page}=pageQuery.parse(req.query);
    const items=await directory(pool,{folder:folder.id,q,page});
    respond(res,{folder,items:items.slice(0,30),pagination:{page,hasNext:items.length>30}});
  });
  router.get('/classes/:id/students/:student',async(req,res)=>respond(res,
    await visibleStudent(pool,req.actor,id.parse(req.params.student),{folder:requestedId(req)})));
  router.get('/students',async(req,res)=>{
    const {q,page}=pageQuery.parse(req.query);
    paginated(res,await directory(pool,{department:req.actor.departmentId,q,page}),page);
  });
  router.get('/students/:id',async(req,res)=>respond(res,await visibleStudent(pool,req.actor,requestedId(req))));
  router.get('/faculty',async(req,res)=>{
    const {page,q}=pageQuery.parse(req.query);
    const records=await rows(pool,`SELECT f.id,f.name,f.staff_code,a.mentor_enabled,
      (SELECT COUNT(*) FROM class_advisor_assignment ca JOIN class_folder c ON c.id=ca.class_folder_id
       WHERE ca.advisor_id=f.id AND c.department_id=? AND ${live('ca')}) AS advisor_classes
      FROM faculty f JOIN account a ON a.faculty_id=f.id WHERE a.department_id=? AND a.role='faculty' AND a.active=1
      AND (f.name LIKE ? ESCAPE '!' OR f.staff_code LIKE ? ESCAPE '!')
      ORDER BY f.name,f.id LIMIT 31 OFFSET ?`,[req.actor.departmentId,req.actor.departmentId,like(q),like(q),(page-1)*30]);
    paginated(res,records,page);
  });
  router.get('/unassigned',async(req,res)=>{
    const {page}=pageQuery.parse(req.query);
    const records=await rows(pool,applicationSelect+` WHERE c.department_id=? AND a.status='pending_hod' AND a.hod_id IS NULL
      ORDER BY a.submitted_at DESC,a.id DESC LIMIT 31 OFFSET ?`,[req.actor.departmentId,(page-1)*30]);
    paginated(res,records.map(applicationSummary),page);
  });
  router.post('/unassigned/:id',async(req,res)=>{
    const {reason}=z.object({reason:z.string().trim().min(1).max(1000)}).strict().parse(req.body);
    respond(res,await claimHod(pool,req.actor,requestedId(req),reason));
  });
  return router;
}

function sendImage(res,bytes){
  return res.type('image/png').set({'Cache-Control':'private, no-store','X-Robots-Tag':'noindex, nofollow'}).send(bytes);
}

export function signatureRoutes(pool) {
  const router=Router();
  router.use(authenticated('faculty','hod'));
  router.get('/',async(req,res)=>{
    const versions=await rows(pool,`SELECT id,created_at,activated_at,active_slot FROM signature_version WHERE reviewer_id=? ORDER BY id DESC`,[req.actor.facultyId]);
    respond(res,versions.map(row=>timestampFields(row,['created_at','activated_at'])));
  });
  router.post('/',express.raw({type:imageTypes,limit:'1mb'}),async(req,res)=>{
    const image=await normalizeSignature(req.body,req.get('content-type'));
    respond(res,await replaceSignature(pool,req.actor,image),201);
  });
  router.get('/:id',async(req,res)=>{
    try { sendImage(res,await ownSignature(pool,req.actor,requestedId(req))); }
    catch { throw notFound(); }
  });
  router.get('/review/:stage/:id/:recorded',async(req,res)=>{
    const stage=z.enum(stages).parse(req.params.stage);
    reviewStage(req.actor,stage);
    await scopedReview(pool,req.actor,stage,requestedId(req),{visible:true});
    const version=await recordedVersion(pool,requestedId(req),z.enum(stages).parse(req.params.recorded));
    try { sendImage(res,await readStoredSignature(pool,version)); }
    catch { throw notFound(); }
  });
  return router;
}

export function staffRecords(pool) {
  const router=Router();
  router.use(authenticated('faculty','hod'));
  router.get('/:id',async(req,res)=>{
    const record=await semester(pool,requestedId(req));
    if(!await canReadSheet(pool,req.actor,record,{whole:false}))throw notFound();
    respond(res,{...record,previewAllowed:await canReadSheet(pool,req.actor,record),
      applications:await sheetEntries(pool,record.id,{department:req.actor.role==='hod'?req.actor.departmentId:null})});
  });
  router.get('/:id/signatures/:application/:recorded',async(req,res)=>{
    const record=await semester(pool,requestedId(req));
    if(!await canReadSheet(pool,req.actor,record,{whole:false}))throw notFound();
    const application=await one(pool,`SELECT a.id FROM application a LEFT JOIN class_folder c ON c.id=a.class_folder_id
      WHERE a.id=? AND a.sheet_id=? AND (?<>'hod' OR c.department_id=?)`,
    [id.parse(req.params.application),record.id,req.actor.role,req.actor.departmentId??null]);
    if(!application)throw notFound();
    const version=await recordedVersion(pool,application.id,z.enum(stages).parse(req.params.recorded));
    try { sendImage(res,await readStoredSignature(pool,version)); }
    catch { throw notFound(); }
  });
  return router;
}
