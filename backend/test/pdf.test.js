import assert from 'node:assert/strict';
import test from 'node:test';
import { PDFDocument } from 'pdf-lib';
import { renderSemester } from '../src/domain/pdf.js';

const record={
  semester:'Semester IV',academic_year:'2026–2027',student_name:'தமிழ் மாணவர்',
  registration_number:'SYNTHETIC-1',department:'Computer Science and Engineering',year_level:'Second Year',section:'A',
};
const entry={ id:1,kind:'od',from_date:'2027-01-10',to_date:'2027-01-10',description:'மாணவர் கருத்தரங்கம் / research workshop',
  status:'pending_hod',decisions:[] };

test('official PDF preserves two letter pages and appends numbered continuations and extended Tamil text',async()=>{
  const base=await PDFDocument.load(await renderSemester(record,[entry]));
  assert.equal(base.getPageCount(),2);
  assert.ok(base.getPages().every(page=>page.getWidth()===612&&page.getHeight()===792));
  const many=Array.from({length:7},(_,i)=>({...entry,id:i+1,description:i===6?entry.description.repeat(12):entry.description}));
  const extended=await PDFDocument.load(await renderSemester(record,many,{preview:false}));
  assert.equal(extended.getPageCount(),4);
  assert.equal(extended.getTitle(),'Semester Sheet');
});

test('PDF reports unsupported characters explicitly',async()=>{
  await assert.rejects(renderSemester(record,[{...entry,description:'Unsupported 🎯'}]),/unsupported.*U\+1F3AF/i);
});
