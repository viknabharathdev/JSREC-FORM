import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { CalendarCheck, CalendarClock, CheckCircle2, CircleDollarSign, ClipboardList, Download, FileText, Send } from 'lucide-react';
import { api, apiPath, calendarDate, eventDate, money, useResource } from '../api.js';
import { BentoCard, BentoGrid, DataTable, Dialog, Empty, Field, Metric, Notice, PageHeader, Pager, Skeleton, Status, usePager, useToast } from '../components/ui.jsx';
import { Welcome } from './shared.jsx';

export const kindLabel = kind => kind === 'od' ? 'On-Duty' : 'Leave';
export const stageLabels = { mentor:'Mentor',advisor:'Class advisor',hod:'HOD' };
export const dates = item => item.from_date===item.to_date ? calendarDate(item.from_date) : `${calendarDate(item.from_date)} – ${calendarDate(item.to_date)}`;

function StudentApply({ data, kind, close, submitted }) {
  const [error,setError]=useState();
  const [busy,setBusy]=useState(false);
  const navigate=useNavigate();
  const toast=useToast();
  async function apply(event) {
    event.preventDefault();
    const fields=Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true); setError(null);
    try {
      const result=await api('/student/applications',{ method:'POST',body:{ kind,...fields } });
      toast(`${kindLabel(kind)} application submitted for mentor review.`);
      submitted(); navigate('/student/applications/'+result.data.id);
    } catch(failure){setError(failure);}
    finally {setBusy(false);}
  }
  return <form className="form-grid" onSubmit={apply}>
    <dl className="verified-profile full"><div><dt>Student name</dt><dd>{data.profile.name}</dd></div>
      <div><dt>Register number</dt><dd>{data.profile.registerNumber}</dd></div></dl>
    <div className="full"><Notice error={error}/></div>
    <Field label={kindLabel(kind)+' date'} hint={data.term?.semester} error={error?.fields.date} required>{attributes=>
      <input {...attributes} type="date" name="date" min={data.term?.starts_on}/>}</Field>
    <Field className="field full" label="Description" error={error?.fields.description} required>{attributes=>
      <textarea {...attributes} name="description" rows={4} maxLength={500}/>}</Field>
    <div className="form-actions full"><button className="btn" type="button" onClick={close}>Cancel</button>
      <button className="btn primary" disabled={busy}><Send size={17}/>{busy?'Submitting…':'Submit application'}</button></div>
  </form>;
}

export function StudentDashboard() {
  const [version,refresh]=useState(0);
  const [apply,setApply]=useState(null);
  const state=useResource('/student/dashboard',version);
  if(state.pending)return <Skeleton/>;
  if(state.error)return <Notice error={state.error}/>;
  const data=state.data;
  const term=data.term;
  return <>
    <Welcome title={`Welcome, ${data.profile.name}`} description={[data.profile.registerNumber,term?.department_code,term?.class_name].filter(Boolean).join(' · ')}>
      <div className="actions mt-4">
        <button className="btn primary" disabled={!data.canApply||data.remaining.leave===0} onClick={()=>setApply('leave')}><CalendarCheck size={18}/>Apply Leave</button>
        <button className="btn" disabled={!data.canApply||data.remaining.od===0} onClick={()=>setApply('od')}><ClipboardList size={18}/>Apply On-Duty</button>
      </div>
    </Welcome>
    {!data.canApply&&<BentoCard className="panel"><p className="muted">Leave and On-Duty submissions require an active semester and assigned reviewers. Contact the college office for help.</p></BentoCard>}
    <BentoGrid>
      <Metric icon={CalendarClock} label="Leave entries remaining" value={term?.sheet_id?data.remaining.leave:'—'} detail="Of 6 this semester"/>
      <Metric icon={ClipboardList} label="On-Duty entries remaining" value={term?.sheet_id?data.remaining.od:'—'} detail="Of 6 this semester" tone="violet"/>
      <Metric icon={CheckCircle2} label="Pending requests" value={data.stats.pending} detail={`${data.stats.approved} approved · ${data.stats.rejected} rejected`} tone="green"/>
      <Metric icon={CircleDollarSign} label="Outstanding fines" value={money(data.fines.outstanding)} tone="amber"/>
    </BentoGrid>
    <div className="student-panels">
      <BentoCard className="panel"><h2>Current semester</h2><dl className="record-facts">
        {Object.entries({ 'Academic year':term?.academic_year, Semester:term?.semester, Mentor:term?.mentor,
          'Class advisor':term?.advisor }).map(([key,value])=><div key={key}><dt>{key}</dt><dd>{value??'—'}</dd></div>)}
      </dl>{term?.sheet_id&&<Link className="btn mt-4" to={'/student/semesters/'+term.sheet_id}><FileText size={17}/>Open semester record</Link>}</BentoCard>
      <BentoCard className="panel"><div className="section-heading"><h2>Recent applications</h2>
        <Link className="inline-link" to="/student/applications">View history</Link></div>
        {data.recent.length?<ul className="record-list">{data.recent.map(row=><li key={row.id}><div>
          <Link className="inline-link" to={'/student/applications/'+row.id}>{kindLabel(row.kind)} #{row.id}</Link>
          <p className="muted">{dates(row)}</p></div><Status value={row.status}/></li>)}</ul>:<Empty title="No applications yet"/>}
      </BentoCard>
    </div>
    <Dialog title={`Apply for ${kindLabel(apply)}`} open={Boolean(apply)} onClose={()=>setApply(null)}>
      {apply&&<StudentApply data={data} kind={apply} close={()=>setApply(null)} submitted={()=>{setApply(null);refresh(version+1);}}/>}
    </Dialog>
  </>;
}

export function StudentApplications() {
  const { search,page,update }=usePager();
  const result=useResource('/student/applications?'+search);
  return <><PageHeader title="My applications" description="Track Leave and On-Duty requests"><Link className="btn" to="/student">Apply from dashboard</Link></PageHeader>
    <Notice error={result.error}/><BentoCard className="panel">
      <form className="filter-form" onSubmit={event=>{event.preventDefault();update(Object.fromEntries(new FormData(event.currentTarget)));}}>
        <Field label="Application type">{attributes=><select {...attributes} name="kind" defaultValue={search.get('kind')??''}>
          <option value="">All applications</option><option value="leave">Leave</option><option value="od">On-Duty</option></select>}</Field>
        <button className="btn">Filter</button>
      </form>
      {result.pending?<Skeleton/>:<DataTable title="Student applications" rows={result.data??[]} columns={[
        { key:'kind',label:'Application',render:row=><Link to={'/student/applications/'+row.id}>{kindLabel(row.kind)} #{row.id}</Link> },
        { key:'dates',label:'Date',render:dates },{ key:'description',label:'Description' },
        { key:'status',label:'Status',render:row=><Status value={row.status}/> },
      ]}/>}
      <Pager page={page} hasNext={result.pagination?.hasNext} onPage={value=>update({page:value})}/>
    </BentoCard></>;
}

export function ApprovalTimeline({ entry, signature }) {
  return <ol className="approval-timeline">{Object.entries(stageLabels).map(([stage,label])=>{
    const decision=entry.decisions.find(value=>value.stage===stage);
    const active=entry.status==='pending_'+stage;
    return <li key={stage} className={decision?.decision??(active?'current':'waiting')}>
      <span className="timeline-dot" aria-hidden="true"/>
      <div><strong>{label}</strong><p className="muted">{decision?.reviewer??entry[stage]??'Pending assignment'}</p>
        {decision?.remarks&&<p>{decision.remarks}</p>}
        {decision?.signature_version_id&&signature&&<img className="signature-image" src={signature(entry,stage)} alt={label+' electronic signature'}/>}
        {decision&&<p className="muted">{eventDate(decision.decided_at)}</p>}</div>
      <Status value={decision?decision.decision==='approve'?'approved':'rejected':active?'pending':'waiting'}/>
    </li>;
  })}</ol>;
}

export function SubmittedDetails({ entry }) {
  return <><dl className="record-facts">
    {Object.entries({ Student:entry.student_name,'Register number':entry.registration_number,'Application date':dates(entry),
      Submitted:eventDate(entry.submitted_at) }).map(([key,value])=><div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}
  </dl><p className="application-description">{entry.description}</p></>;
}
const studentSignature=(entry,stage)=>apiPath(`/student/applications/${entry.id}/signatures/${stage}`);

export function StudentApplication() {
  const { id }=useParams();
  const result=useResource('/student/applications/'+id);
  if(result.pending)return <Skeleton/>;
  if(result.error)return <Notice error={result.error}/>;
  const entry=result.data;
  return <><PageHeader title={`${kindLabel(entry.kind)} application #${id}`}><Status value={entry.status}/></PageHeader>
    <BentoCard className="panel"><h2>Submitted details</h2><SubmittedDetails entry={entry}/></BentoCard>
    <BentoCard className="panel"><h2>Approval timeline</h2><ApprovalTimeline entry={entry} signature={studentSignature}/></BentoCard>
    <BentoCard className="panel"><h2>Fines and payments</h2>{entry.fines.length?<ul className="record-list">{entry.fines.map(fine=>
      <li key={fine.id}><div><strong>{money(fine.amount)} · {stageLabels[fine.stage]}</strong><p>{fine.reason}</p></div>
        <Status value={fine.status}/><Link className="btn" to={'/student/payments/'+fine.id}>Payment details</Link></li>)}</ul>:<Empty title="No fines assigned"/>}</BentoCard>
  </>;
}

export function StudentFines() {
  const { search,page,update }=usePager();
  const result=useResource('/student/fines?'+search);
  return <><PageHeader title="Fines and payments"/><Notice error={result.error}/>
    <BentoCard className="panel">{result.pending?<Skeleton/>:<DataTable title="Fines and payments" rows={result.data??[]} columns={[
      { key:'application_id',label:'Application',render:row=><Link to={'/student/applications/'+row.application_id}>#{row.application_id}</Link> },
      { key:'reason',label:'Fine reason' },{ key:'amount',label:'Amount',render:row=>money(row.amount) },
      { key:'status',label:'Status',render:row=><Status value={row.status}/> },
      { key:'open',label:'Details',render:row=><Link to={'/student/payments/'+row.id}>{row.status==='outstanding'?'Record payment':'View payment'}</Link> },
    ]}/>}<Pager page={page} hasNext={result.pagination?.hasNext} onPage={value=>update({page:value})}/></BentoCard></>;
}

export function PaymentHistory({ fine }) {
  return <DataTable title="Payment history" rows={fine.payments} columns={[
    { key:'payment_date',label:'Date',render:row=>calendarDate(row.payment_date) },
    { key:'method',label:'Method',render:row=>({ cash:'Cash',bank_transfer:'Bank transfer',other:'Other offline payment' })[row.method] },
    { key:'reference',label:'Reference' },{ key:'remarks',label:'Remarks' },
    { key:'decision',label:'Verification',render:row=><><Status value={row.decision??'pending_verification'}/>
      {row.reason&&<div>{row.reason}</div>}{row.reviewer&&<small className="muted">{row.reviewer} · {eventDate(row.decided_at)}</small>}</> },
  ]}/>;
}

export function StudentFine() {
  const { id }=useParams();
  const [version,refresh]=useState(0);
  const [error,setError]=useState();
  const [busy,setBusy]=useState(false);
  const toast=useToast();
  const result=useResource('/student/fines/'+id,version);
  async function submit(event) {
    event.preventDefault();setBusy(true);setError(null);
    try {
      await api(`/student/fines/${id}/payment`,{ method:'POST',body:Object.fromEntries(new FormData(event.currentTarget)) });
      toast('Payment recorded for verification.');refresh(version+1);
    } catch(failure){setError(failure);}
    finally {setBusy(false);}
  }
  if(result.pending)return <Skeleton/>;
  if(result.error)return <Notice error={result.error}/>;
  const fine=result.data;
  return <><PageHeader title="Fine payment" description={`${money(fine.amount)} · Application #${fine.application_id}`}><Status value={fine.status}/></PageHeader>
    <BentoCard className="panel"><h2>Fine details</h2><p>{fine.reason}</p>
      <Link className="inline-link" to={'/student/applications/'+fine.application_id}>Open application</Link></BentoCard>
    {fine.status==='outstanding'&&<BentoCard className="panel"><h2>Record offline payment</h2><Notice error={error}/>
      <form className="form-grid" onSubmit={submit}>
        <Field label="Payment method" required>{attributes=><select {...attributes} name="method" defaultValue="">
          <option value="">Choose method</option><option value="cash">Cash</option><option value="bank_transfer">Bank transfer</option><option value="other">Other offline method</option></select>}</Field>
        <Field label="Payment date" error={error?.fields.paymentDate} required>{attributes=><input {...attributes} type="date" name="paymentDate"/>}</Field>
        <Field label="Reference" hint="Required for bank transfers." error={error?.fields.reference}>{attributes=><input {...attributes} name="reference" maxLength={120}/>}</Field>
        <Field label="Remarks">{attributes=><textarea {...attributes} name="remarks" maxLength={1000} rows={2}/>}</Field>
        <div className="form-actions full"><Link className="btn" to="/student/payments">Cancel</Link><button className="btn primary" disabled={busy}>Record payment</button></div>
      </form></BentoCard>}
    <BentoCard className="panel"><h2>Payment history</h2><PaymentHistory fine={fine}/></BentoCard>
  </>;
}

export function StudentSemesters() {
  const { search,page,update }=usePager();
  const result=useResource('/student/semesters?'+search);
  return <><PageHeader title="Semester records"/><Notice error={result.error}/>
    <BentoCard className="panel">{result.pending?<Skeleton/>:<DataTable title="Semester records" rows={result.data??[]} columns={[
      { key:'semester',label:'Semester',render:row=><Link to={'/student/semesters/'+row.id}>{row.semester}</Link> },
      { key:'academic_year',label:'Academic year' },{ key:'class_name',label:'Class' },
      { key:'download_enabled',label:'PDF download',render:row=><Status value={row.download_enabled?'enabled':'disabled'}/> },
    ]}/>}<Pager page={page} hasNext={result.pagination?.hasNext} onPage={value=>update({page:value})}/></BentoCard></>;
}

export function RecordPanel({ record, signature, student=false, preview, download }) {
  return <><PageHeader title={record.semester} description={record.academic_year}>
    {preview&&<a className="btn" href={preview} target="_blank" rel="noreferrer"><FileText size={17}/>Preview PDF</a>}
    {download&&<a className="btn primary" href={download}><Download size={17}/>Download PDF</a>}</PageHeader>
    <BentoCard className="panel"><h2>Semester details</h2><dl className="record-facts">
      {Object.entries({ Student:record.student_name,'Register number':record.registration_number,Department:record.department_code,
        Class:record.class_name,'Year and section':[record.year_level,record.section].filter(Boolean).join(' · ') }).map(([key,value])=>
        <div key={key}><dt>{key}</dt><dd>{value??'—'}</dd></div>)}</dl>
      {student&&<p className="record-note"><Status value={record.download_enabled?'enabled':'disabled'}/>{record.download_enabled
        ?'Print the final PDF and submit it to your class advisor.':'Your class advisor controls final PDF download access.'}</p>}
    </BentoCard>
    {['leave','od'].map(kind=><BentoCard className="panel" key={kind}><h2>{kindLabel(kind)} records</h2>
      <DataTable title={kindLabel(kind)+' semester records'} rows={record.applications.filter(entry=>entry.kind===kind)} columns={[
        { key:'dates',label:'Date',render:dates },{ key:'description',label:'Description' },
        { key:'status',label:'Status',render:entry=><Status value={entry.status}/> },
        ...Object.entries(stageLabels).map(([stage,label])=>({ key:stage,label,render:entry=>{
          const decision=entry.decisions.find(row=>row.stage===stage);
          return decision?.decision==='approve'?<div className="record-signature">
            {decision.signature_version_id&&signature?<img src={signature(entry,stage)} className="signature-image" alt={label+' signature'}/>:!decision.signature_version_id&&<small>Historical unsigned approval</small>}
            <small>{eventDate(decision.decided_at)}</small></div>:decision?.decision==='reject'?<Status value="rejected"/>:'—';
        }})),
      ]}/></BentoCard>)}
  </>;
}

export function StudentSemester() {
  const { id }=useParams();
  const result=useResource('/student/semesters/'+id);
  return result.pending?<Skeleton/>:result.error?<Notice error={result.error}/>:<RecordPanel record={result.data} signature={studentSignature} student
    preview={apiPath(`/semesters/${id}/preview`)} download={result.data.download_enabled?apiPath(`/semesters/${id}/download`):undefined}/>;
}
