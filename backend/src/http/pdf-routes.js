import { Router } from 'express';
import { z } from 'zod';
import { authenticated } from '../auth/http.js';
import { changePermissions, documentFor, permissionList } from '../domain/pdf-access.js';
import { id, pageQuery, respond } from './contracts.js';

export function pdfRoutes(pool) {
  const router=Router();
  router.get('/:id/preview',authenticated('student','faculty','hod'),(req,res)=>send(req,res,pool,false));
  router.get('/:id/download',authenticated('student'),(req,res)=>send(req,res,pool,true));
  return router;
}

async function send(req,res,pool,final){
  const key=id.parse(req.params.id);
  const data=await documentFor(pool,req.actor,key,{final,headersOnly:req.method==='HEAD'});
  const name=`semester-${key}${final?'':'-preview'}.pdf`;
  res.type('application/pdf').set({
    'Content-Disposition':`${final?'attachment':'inline'}; filename="${name}"`,
    'Cache-Control':'private, no-store','X-Robots-Tag':'noindex, nofollow','X-Content-Type-Options':'nosniff',
  });
  return data?res.send(data):res.end();
}

export function pdfPermissionRoutes(pool) {
  const router=Router({mergeParams:true});
  router.use(authenticated('faculty'));
  router.get('/',async(req,res)=>{
    const {page,term}=pageQuery.extend({term:id.optional()}).parse(req.query);
    respond(res,await permissionList(pool,req.actor,id.parse(req.params.classId),term,page));
  });
  router.post('/',async(req,res)=>{
    const selection=z.object({scope:z.enum(['class','selected']),termId:id,enabled:z.boolean(),confirmed:z.literal(true),
      sheetIds:z.array(id).max(500).optional()}).strict()
      .refine(input=>input.scope==='class'?!input.sheetIds?.length:!!input.sheetIds?.length,
      {path:['sheetIds'],message:'Choose students or apply to the whole class.'}).parse(req.body);
    respond(res,await changePermissions(pool,req.actor,id.parse(req.params.classId),selection));
  });
  return router;
}
