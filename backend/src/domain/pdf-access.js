import { lockedAccount } from '../auth/service.js';
import { one, rows, transaction } from '../db/mysql.js';
import { conflict, invalid, notFound } from '../http/contracts.js';
import { PdfError, renderSemester } from './pdf.js';
import { semester, sheetEntries } from './records.js';
import { readStoredSignature } from './signatures.js';
import { canReadSheet, permittedClass } from './staff.js';
import { today, utc } from './time.js';

const asDocument=error=>invalid(error instanceof PdfError?error.message:'The semester document could not be prepared.');

async function snapshot(pool, actor, id, final, headersOnly) {
  return transaction(pool,async db=>{
    const record=await semester(db,id);
    if(final ? actor.role!=='student'||record.student_id!==actor.studentId||!record.download_enabled
      : !await canReadSheet(db,actor,record)) throw notFound();
    if(headersOnly)return null;
    const entries=await sheetEntries(db,id,{internal:true});
    const images=new Map();
    for(const entry of entries){
      for(const signed of entry.decisions){
        const version=signed.signature_version_id;
        if(!version)continue;
        if(!images.has(version)){
          try{images.set(version,await readStoredSignature(db,{id:version,sha256:signed.sha256}));}
          catch{throw invalid(`The recorded ${signed.stage} signature on application #${entry.id} could not be verified.`);}
        }
        signed.image=images.get(version);
      }
    }
    return {record,entries};
  },{snapshot:true});
}

export async function documentFor(pool,actor,id,{final=false,headersOnly=false}={}){
  const content=await snapshot(pool,actor,id,final,headersOnly);
  if(headersOnly)return null;
  let result;
  try{ result=await renderSemester(content.record,content.entries,{preview:!final}); }
  catch(error){throw asDocument(error);}
  if(final){
    await transaction(pool,async db=>{
      await lockedAccount(db,actor);
      const access=await one(db,'SELECT id FROM semester_sheet WHERE id=? AND student_id=? AND download_enabled=1 FOR UPDATE',
        [id,actor.studentId]);
      if(!access)throw notFound();
      await rows(db,`INSERT INTO semester_pdf_event (sheet_id,action,occurred_at) VALUES (?,'download',UTC_TIMESTAMP())`,[id]);
    });
  }
  return result;
}

const belongs=`(SELECT e.class_folder_id FROM class_enrollment e WHERE e.student_id=sh.student_id
  AND e.academic_year_id=sh.academic_year_id AND e.starts_on<t.ends_on AND (e.ends_on IS NULL OR e.ends_on>t.starts_on)
  ORDER BY e.starts_on DESC,e.id DESC LIMIT 1)=?`;

export async function permissionList(db,actor,folderId,termId,page) {
  const folder=await permittedClass(db,actor,folderId);
  const terms=await rows(db,'SELECT id,name,starts_on,ends_on FROM semester WHERE academic_year_id=? ORDER BY starts_on DESC,id DESC',
    [folder.academic_year_id]);
  const chosen=termId?terms.find(term=>term.id===termId):terms.find(term=>term.starts_on<=today())??terms.at(-1);
  if(termId&&!chosen)throw notFound();
  if(!chosen)return {folder,terms,record:null,students:[],history:[],pagination:{page,hasNext:false}};
  const [students,history]=await Promise.all([
    rows(db,`SELECT sh.id,sh.student_id,sh.download_enabled,s.name,s.registration_number,
       EXISTS(SELECT 1 FROM application a WHERE a.sheet_id=sh.id AND a.status LIKE 'pending%') AS pending,
       EXISTS(SELECT 1 FROM fine f JOIN application a ON a.id=f.application_id WHERE a.sheet_id=sh.id AND f.status<>'verified') AS held,
       EXISTS(SELECT 1 FROM approval_decision ad JOIN application a ON a.id=ad.application_id
         LEFT JOIN signature_version_image i ON i.version_id=ad.signature_version_id
         WHERE a.sheet_id=sh.id AND ad.decision='approve' AND i.version_id IS NULL) AS missing_signature
       FROM semester_sheet sh JOIN semester t ON t.id=sh.semester_id JOIN student s ON s.id=sh.student_id
       WHERE t.id=? AND ${belongs} ORDER BY s.name,sh.id LIMIT 31 OFFSET ?`,[chosen.id,folder.id,(page-1)*30]),
    rows(db,`SELECT e.id,e.action,e.occurred_at,s.name,f.name AS advisor FROM semester_pdf_event e
      JOIN faculty f ON f.id=e.advisor_id JOIN semester_sheet sh ON sh.id=e.sheet_id
      JOIN semester t ON t.id=sh.semester_id JOIN student s ON s.id=sh.student_id
      WHERE e.class_folder_id=? AND t.id=? AND ${belongs} ORDER BY e.id DESC LIMIT 30`,[folder.id,chosen.id,folder.id]),
  ]);
  return {folder,terms,record:chosen,mayEnable:chosen.ends_on<=today(),students:students.slice(0,30),
    history:history.map(item=>({...item,occurred_at:utc(item.occurred_at)})),pagination:{page,hasNext:students.length>30}};
}

export async function changePermissions(pool,actor,folderId,input) {
  return transaction(pool,async db=>{
    await lockedAccount(db,actor);
    const folder=await permittedClass(db,actor,folderId,true);
    const term=await one(db,'SELECT id,ends_on FROM semester WHERE id=? AND academic_year_id=?',[input.termId,folder.academic_year_id]);
    if(!term)throw notFound();
    if(input.enabled&&term.ends_on>today())throw conflict('Enable final downloads after the semester has ended.');
    const ids=[...new Set(input.sheetIds??[])];
    const constraint=ids.length&&input.scope==='selected'?` AND sh.id IN (${ids.map(()=>'?').join(',')})`:'';
    const selected=await rows(db,`SELECT sh.id,sh.student_id,sh.download_enabled FROM semester_sheet sh
      JOIN semester t ON t.id=sh.semester_id WHERE t.id=? AND ${belongs}${constraint} ORDER BY sh.id FOR UPDATE`,
    [term.id,folder.id,...(constraint?ids:[])]);
    if(input.scope==='selected'&&selected.length!==ids.length)throw notFound();
    if(!selected.length)throw invalid('Choose at least one semester record.');
    const changed=selected.filter(record=>Boolean(record.download_enabled)!==input.enabled);
    for(let index=0;index<changed.length;index+=200){
      const batch=changed.slice(index,index+200);
      const values=batch.map(row=>row.id);
      await rows(db,`UPDATE semester_sheet SET download_enabled=? WHERE id IN (${values.map(()=>'?').join(',')})`,[input.enabled,...values]);
      await rows(db,`INSERT INTO semester_pdf_event (sheet_id,class_folder_id,advisor_id,action,occurred_at)
        VALUES ${values.map(()=>'(?,?,?,?,UTC_TIMESTAMP())').join(',')}`,
      values.flatMap(id=>[id,folder.id,actor.facultyId,input.enabled?'enable':'disable']));
      const students=batch.map(record=>record.student_id);
      await rows(db,`INSERT INTO notification (account_id,kind,created_at)
        SELECT id,?,UTC_TIMESTAMP() FROM account WHERE role='student' AND student_id IN (${students.map(()=>'?').join(',')})`,
      [input.enabled?'pdf_enabled':'pdf_disabled',...students]);
    }
    return {changed:changed.length};
  });
}
