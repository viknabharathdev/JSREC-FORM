import { readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import * as fontkit from 'fontkit';
import { beginText, decodePDFRawStream, endText, PDFDict, PDFDocument, PDFHexString, PDFName, PDFOperator,
  rgb, setFillingRgbColor, setFontAndSize, setTextMatrix, showText, StandardFonts } from 'pdf-lib';

const root = new URL('../../../', import.meta.url);
const expectedTemplate = '1858af3b131d619e90a387438943f5cee666a1ad8c6efcd40ae6118f6a0b9709';
const size = [612,792];
// These positions are measured against the original college PDF in points from the top.
const layouts = {
  leave: { page:0,title:'Leave Details',header:[211.08,241.33,271.83],
    serial:[356.10,306.10,255.58,205.08,154.55,104.28],
    rows:[[408.12,456.40],[458.65,506.65],[508.90,556.92],[559.17,607.45],[609.70,657.70],[659.95,708.22]],
    columns:[[70.78,113.56],[115.80,340.15],[342.40,397.40],[399.67,468.47],[470.70,529.20]] },
  od: { page:1,title:'On-Duty Details',header:[226.33,256.83,286.85],
    serial:[355.60,308.85,262.58,215.82,169.05,122.28],
    rows:[[410.62,455.15],[457.40,501.65],[503.90,548.42],[550.67,594.95],[597.20,641.70],[643.95,688.23]],
    columns:[[70.78,114.05],[116.30,341.88],[344.13,400.18],[402.43,471.45],[473.70,532.22]] },
};
const faceNames = ['NotoSerif','NotoSerifTamil','NotoSerifDevanagari'];
const segment = new Intl.Segmenter(undefined,{granularity:'grapheme'});
const joiner = /^[\u200c\u200d]$/u;
const controls = /[\p{Cc}\p{Cf}]/u;
const chunks = value => [...segment.segment(value)].map(item=>item.segment);
const date = value => value.split('-').reverse().join('/');
const isIndian = /[\p{Script=Tamil}\p{Script=Devanagari}]/u;
const istDate = new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Kolkata',day:'2-digit',month:'2-digit',year:'numeric'});

export class PdfError extends Error {}

let template;
async function templateBytes() {
  if (!template) {
    const original=await readFile(new URL('references/official-semester-template.pdf',root));
    if (createHash('sha256').update(original).digest('hex')!==expectedTemplate) {
      throw new PdfError('The official semester PDF differs from the approved edition.');
    }
    template=original;
  }
  return template;
}

function background(page, layout, continuation) {
  const box=page.getMediaBox();
  if(box.x||box.y||box.width!==size[0]||box.height!==size[1]||page.getRotation().angle) throw new PdfError('The official page geometry changed.');
  const contents=page.node.Contents();
  const streams=typeof contents.asArray==='function'?contents.asArray().map(reference=>page.doc.context.lookup(reference)):[contents];
  let x=0,y=0;
  let headings=0, samples=0, serials=0;
  const transformed=streams.map(stream=>Buffer.from(decodePDFRawStream(stream).decode()).toString('latin1').split(/\r?\n/).filter(line=>{
    const matrix=/^\s*(?:[-.\d]+\s+){4}([-.\d]+)\s+([-.\d]+)\s+Tm\s*$/.exec(line);
    if(matrix){ x=Number(matrix[1]);y=Number(matrix[2]); }
    if(!/\sT[Jj]\s*$/.test(line))return true;
    if(Math.abs(y-638.70)<.04||Math.abs(y-625.95)<.04){ headings++;return false; }
    if(Math.abs(y-(size[1]-layout.header[2]))<.04&&x>=144){ samples++;return false; }
    if(continuation&&x>50&&x<62&&layout.serial.some(target=>Math.abs(y-target)<.04)){ serials++;return false; }
    return true;
  }).join('\n')).join('\n');
  if(!headings||!samples||(continuation&&serials!==12))throw new PdfError('The official template fields could not be located.');
  for(const key of ['Annots','StructParents','Metadata'])page.node.delete(PDFName.of(key));
  const stream=page.doc.context.flateStream(Buffer.from(transformed,'latin1'));
  page.node.set(PDFName.of('Contents'),page.doc.context.register(stream));
}

let sourceFonts;
async function typesetter(doc) {
  doc.registerFontkit(fontkit);
  sourceFonts??=Promise.all(faceNames.map(name=>readFile(new URL(`jsrec_form/pdf_fonts/${name}-Regular.ttf`,root))));
  const fonts=await Promise.all((await sourceFonts).map(async bytes=>({ face:fontkit.create(bytes),embedded:await doc.embedFont(bytes,{subset:false}) })));
  const regular=await doc.embedFont(StandardFonts.TimesRoman);
  const bold=await doc.embedFont(StandardFonts.TimesRomanBold);
  const cache=new Map();
  const fontKeys=new WeakMap();

  function runs(value) {
    const normalized=value.normalize('NFC');
    if(cache.has(normalized))return cache.get(normalized);
    const pieces=[];
    for(const grapheme of chunks(normalized)){
      if([...grapheme].some(char=>controls.test(char)&&!joiner.test(char)))throw new PdfError('The semester contains unsupported control characters.');
      const selected=fonts.find(face=>[...grapheme].every(char=>joiner.test(char)||face.face.hasGlyphForCodePoint(char.codePointAt(0))));
      if(!selected)throw new PdfError('The semester contains characters unsupported by the embedded fonts ('+
        [...grapheme].map(char=>'U+'+char.codePointAt(0).toString(16).toUpperCase().padStart(4,'0')).join(', ')+').');
      if(pieces.at(-1)?.font===selected)pieces.at(-1).text+=grapheme;
      else pieces.push({font:selected,text:grapheme});
    }
    const result=pieces.map(piece=>{
      const layout=piece.font.face.layout(piece.text);
      return {...piece,layout,width:layout.positions.reduce((sum,position)=>sum+position.xAdvance,0)/piece.font.face.unitsPerEm};
    });
    if(cache.size<3000)cache.set(normalized,result);
    return result;
  }
  const width=(value,points)=>runs(value).reduce((sum,run)=>sum+points*run.width,0);
  function wrap(value,max,points) {
    const lines=[];
    for(const paragraph of value.split(/\r\n|[\n\r]/)){
      let line='';
      for(const word of paragraph.trim().split(/\s+/u).filter(Boolean)){
        const candidate=line?line+' '+word:word;
        if(width(candidate,points)<=max){line=candidate;continue;}
        if(line){lines.push(line);line='';}
        for(const grapheme of chunks(word)){
          if(width(line+grapheme,points)>max){
            if(!line)throw new PdfError('A character is too wide for the printed layout.');
            lines.push(line);line=grapheme;
          }else line+=grapheme;
        }
      }
      if(line)lines.push(line);
    }
    return lines;
  }
  function draw(page,value,x,top,points,centered=false) {
    if(centered)x-=width(value,points)/2;
    const y=size[1]-top;
    const shaped=isIndian.test(value);
    if(shaped){
      const prop=PDFDict.withContext(doc.context);
      prop.set(PDFName.of('ActualText'),PDFHexString.fromText(value.normalize('NFC')));
      page.pushOperators(PDFOperator.of('BDC',[PDFName.of('Span'),prop]));
    }
    for(const run of runs(value)){
      const {font,layout}=run;
      if(!shaped){
        page.drawText(run.text,{x,y,size:points,font:font.embedded});
      }else{
        // Register glyph-to-Unicode mappings, then position each glyph using its GPOS offsets.
        font.embedded.encodeText(run.text);
        const scale=points/font.face.unitsPerEm;
        if(!fontKeys.has(page))fontKeys.set(page,new Map());
        const map=fontKeys.get(page);
        if(!map.has(font))map.set(font,page.node.newFontDictionary(font.embedded.name,font.embedded.ref));
        let gx=x,gy=y;
        page.pushOperators(beginText(),setFillingRgbColor(0,0,0),setFontAndSize(map.get(font),points));
        for(let index=0;index<layout.glyphs.length;index++){
          const glyph=layout.glyphs[index];
          const pos=layout.positions[index];
          page.pushOperators(setTextMatrix(1,0,0,1,gx+pos.xOffset*scale,gy+pos.yOffset*scale),
            showText(PDFHexString.of(glyph.id.toString(16).padStart(4,'0'))));
          gx+=pos.xAdvance*scale;gy+=pos.yAdvance*scale;
        }
        page.pushOperators(endText());
      }
      x+=run.width*points;
    }
    if(shaped)page.pushOperators(PDFOperator.of('EMC',[]));
  }
  function fixed(page,text,x,top,points,{centered=false,heavy=false,color=rgb(0,0,0)}={}) {
    const font=heavy?bold:regular;
    page.drawText(text,{x:centered?x-font.widthOfTextAtSize(text,points)/2:x,y:size[1]-top,font,size:points,color});
  }
  return {width,wrap,draw,fixed};
}

function numericSemester(semester,number){
  if(number)return number;
  const text=semester.trim().replace(/^semester\s+/i,'');
  if(/^[1-9][0-9]*$/.test(text))return Number(text);
  if(text&&/^M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})$/i.test(text)){
    const symbols={I:1,V:5,X:10,L:50,C:100,D:500,M:1000};
    const nums=[...text.toUpperCase()].map(letter=>symbols[letter]);
    return nums.reduce((sum,value,i)=>sum+(nums[i+1]>value?-value:value),0);
  }
  return null;
}

function academicDetail(record) {
  const number=numericSemester(record.semester,record.semester_number);
  const parity=number?(number%2?'ODD':'EVEN'):/^(odd|even)\b/i.exec(record.semester.trim())?.[1].toUpperCase();
  const term=number?`Semester ${number}`:record.semester;
  const department=(record.department??'Department unavailable').toUpperCase();
  return { department:department.startsWith('DEPARTMENT')?department:'DEPARTMENT OF '+department,
    year:`ACADEMIC YEAR ${record.academic_year}`+(parity?` (${parity})`:` — ${term}`),
    register:record.registration_number, name:record.student_name,
    placement:`${record.year_level??'Year unavailable'} / ${record.section??'Section unavailable'} / ${term}` };
}

function overflowText(writer,total){
  const pages=[];
  const seen=new Map();
  return { pages, add(title,value) {
    const key=title+'\0'+value;
    if(seen.has(key))return seen.get(key);
    let lines=writer.wrap(value,475,11);
    while(lines.length){
      if(!pages.length||pages.at(-1).used>=36)pages.push({used:0,items:[]});
      const current=pages.at(-1);
      const heading=seen.has(key)?title+' (continued)':title;
      if(!seen.has(key))seen.set(key,total+pages.length);
      const take=lines.slice(0,40-current.used-2);
      current.items.push({heading,lines:take});
      current.used+=take.length+2;
      lines=lines.slice(take.length);
    }
    return seen.get(key);
  } };
}

function printField(w,overflow,page,title,value,x,top,max,options={}){
  const {centered=false,points=10.5,maxLines=2}=options;
  let lines=w.wrap(value,max,points);
  if(lines.length>maxLines){const n=overflow.add(title,value);lines=[centered?`${title}: see page ${n}`:`See page ${n} for full text`];}
  for(let index=0;index<lines.length;index++)w.draw(page,lines[index],x,top+index*11.5,points,centered);
  return lines.length;
}

async function drawApplication(doc,w,overflow,page,layout,bounds,entry,number,continuation,images) {
  const [top,bottom]=bounds;
  const [dates,reasons,...columns]=layout.columns;
  if(continuation)w.fixed(page,String(number),52.7,(top+bottom)/2+3,10,{centered:true,heavy:true});
  const values=entry.from_date===entry.to_date?[date(entry.from_date)]:[date(entry.from_date),'to',date(entry.to_date)];
  for(let i=0;i<values.length;i++)w.fixed(page,values[i],(dates[0]+dates[1])/2,(top+bottom)/2+2+(i-(values.length-1)/2)*10,7.5,{centered:true});
  const [left,right]=reasons;
  const marker={ pending_mentor:'INCOMPLETE - Pending mentor approval',pending_advisor:'INCOMPLETE - Pending class advisor approval',
    pending_hod:'INCOMPLETE - Pending HOD approval',rejected:'REJECTED',approved:'' }[entry.status];
  const approvals=entry.decisions.filter(decision=>decision.decision==='approve');
  let baseline=top+11;
  for(const label of [marker,approvals.some(decision=>!decision.signature_version_id)?'LEGACY UNSIGNED APPROVAL':'']){
    if(label){ w.fixed(page,label,left+4,baseline,8,{heavy:true});baseline+=9; }
  }
  let lines=w.wrap(entry.description,right-left-8,9.5);
  if(baseline+(lines.length-1)*11>bottom-4){
    const note=overflow.add(`${layout.title} · row ${number} · application #${entry.id}`,entry.description);
    lines=[`Full reason on page ${note}`];
  }
  for(const line of lines){w.draw(page,line,left+4,baseline,9.5);baseline+=11;}
  for(const [i,stage] of ['mentor','advisor','hod'].entries()){
    const decision=approvals.find(item=>item.stage===stage);
    if(!decision)continue;
    const [start,end]=columns[i];
    const midpoint=(start+end)/2;
    if(decision.signature_version_id){
      const key=decision.signature_version_id;
      if(!images.has(key)){
        try {images.set(key,await doc.embedPng(decision.image));}
        catch {throw new PdfError(`The saved ${stage} signature for application #${entry.id} could not be rendered.`);}
      }
      const image=images.get(key);
      const height=bottom-top-17;
      const scale=Math.min((end-start-8)/image.width,height/image.height);
      const w=image.width*scale,h=image.height*scale;
      page.drawImage(image,{x:midpoint-w/2,y:size[1]-(top+4+(height+h)/2),width:w,height:h});
    }
    w.fixed(page,istDate.format(new Date(decision.decided_at)),midpoint,bottom-4,8,{centered:true});
  }
}

export async function renderSemester(record,entries,{preview=true}={}) {
  const source=await PDFDocument.load(await templateBytes(),{updateMetadata:false});
  if(source.getPageCount()!==2)throw new PdfError('The official semester PDF must have two source pages.');
  const doc=await PDFDocument.create();
  const writer=await typesetter(doc);
  doc.setTitle(preview?'Semester Sheet - Non-final Preview':'Semester Sheet');
  const groups={leave:entries.filter(item=>item.kind==='leave'),od:entries.filter(item=>item.kind==='od')};
  const order=[['leave',0],['od',0]];
  for(const [kind,items] of Object.entries(groups))for(let start=6;start<items.length;start+=6)order.push([kind,start]);
  const details=academicDetail(record);
  const overflow=overflowText(writer,order.length);
  const images=new Map();
  function marks(page,number){
    writer.fixed(page,String(number),568,758,9);
    if(preview){
      const style={centered:true,heavy:true,color:rgb(.52,.12,.12)};
      writer.fixed(page,'NON-FINAL PREVIEW - NOT FOR SUBMISSION',306,44,11,style);
      writer.fixed(page,'NON-FINAL PREVIEW',306,758,10,style);
    }
  }
  for(const [index,[kind,offset]] of order.entries()){
    const layout=layouts[kind];
    const [page]=await doc.copyPages(source,[layout.page]);
    doc.addPage(page);
    background(page,layout,offset>0);
    marks(page,index+1);
    const heading={centered:true,points:11};
    const lines=printField(writer,overflow,page,'Department',details.department,281.5,153.3,490,heading);
    printField(writer,overflow,page,'Academic year and semester',details.year,281.5,lines===1?166.05:177.5,490,heading);
    for(const [i,[name,value,x]] of [ ['Register number',details.register,207],
      ['Student name',details.name,121],['Year, section and semester',details.placement,147] ].entries()){
      printField(writer,overflow,page,name,value,x,layout.header[i],525-x);
    }
    if(offset)writer.fixed(page,`${layout.title.toUpperCase()} CONTINUATION ${offset/6}`,281.5,730,11,{centered:true,heavy:true});
    for(const [slot,entry] of groups[kind].slice(offset,offset+6).entries()){
      await drawApplication(doc,writer,overflow,page,layout,layout.rows[slot],entry,offset+slot+1,offset>0,images);
    }
  }
  for(const [index,appendix] of overflow.pages.entries()){
    const page=doc.addPage(size);
    marks(page,order.length+index+1);
    writer.fixed(page,'JAI SHRIRAM ENGINEERING COLLEGE',306,85,13,{centered:true,heavy:true});
    writer.fixed(page,'SEMESTER SHEET - EXTENDED TEXT',306,108,13,{centered:true,heavy:true});
    let top=140;
    for(const item of appendix.items){
      writer.draw(page,item.heading,68,top,11);top+=17;
      for(const line of item.lines){writer.draw(page,line,68,top,11);top+=13;}
      top+=9;
    }
  }
  return Buffer.from(await doc.save());
}
