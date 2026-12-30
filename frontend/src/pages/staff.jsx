import { useState } from 'react';
import { Link, Navigate, useNavigate, useParams } from 'react-router-dom';
import { Archive, CalendarClock, CheckCircle2, ClipboardList, CreditCard, FolderPlus, LayoutGrid, List, PenLine, UserPlus, UsersRound } from 'lucide-react';
import { api, apiPath, calendarDate, eventDate, money, useResource } from '../api.js';
import { useSession } from '../session.jsx';
import { BentoCard, BentoGrid, DataTable, Dialog, Empty, Field, FolderCard, Metric, Notice, PageHeader, Pager,
  SearchForm, Skeleton, Status, usePager, useToast } from '../components/ui.jsx';
import { ApprovalTimeline, dates, kindLabel, PaymentHistory, RecordPanel, stageLabels, SubmittedDetails } from './student.jsx';
import { Welcome } from './shared.jsx';

function useWrite(after) {
  const [error,setError]=useState();
  const [busy,setBusy]=useState(false);
  const toast=useToast();
  async function save(path,body,message,method='POST') {
    setError(null);setBusy(true);
    try {
      const response=await api(path,{method,body});
      if(message)toast(message);
      after?.(response.data);
      return response.data;
    } catch(failure){setError(failure);return undefined;}
    finally{setBusy(false);}
  }
  return {save,error,busy};
}
function values(event){event.preventDefault();return Object.fromEntries(new FormData(event.currentTarget));}

function Select({label,name,options,selected='',required=false}) {
  return <Field label={label} required={required}>{attributes=><select {...attributes} name={name} defaultValue={selected}>
    <option value="">{required?'Choose '+label.toLowerCase():'All '+label.toLowerCase()}</option>
    {options?.map(item=><option key={item.id} value={item.id}>{item.code?item.code+' · ':''}{item.name}</option>)}
  </select>}</Field>;
}

function Actions({ onClose,busy,label='Save' }) {
  return <div className="form-actions full"><button className="btn" type="button" onClick={onClose}>Cancel</button>
    <button className="btn primary" disabled={busy}>{label}</button></div>;
}

export function StaffDashboard() {
  const {actor}=useSession();
  const result=useResource(`/${actor.role}/dashboard`);
  if(result.pending)return <Skeleton/>;
  if(result.error)return <Notice error={result.error}/>;
  const data=result.data;
  const head=actor.role==='hod';
  const counts=head?data.counts:data.queue;
  return <>
    <Welcome title={`Welcome, ${actor.name}`} description={[actor.identifier,actor.departmentName].filter(Boolean).join(' · ')}>
      <div className="actions mt-4">{head?<Link className="btn primary" to="/hod/reviews/hod">Final approvals</Link>:<>
        {data.roles.mentor&&<Link className="btn primary" to="/faculty/reviews/mentor">Mentor inbox</Link>}
        {data.roles.advisor&&<Link className="btn" to="/faculty/reviews/advisor">Class advisor inbox</Link>}</>}</div>
    </Welcome>
    <BentoGrid>
      <Metric icon={UsersRound} label={head?'Department students':'Assigned students'} value={(head?data.directory?.students:data.stats.students)??'—'}/>
      <Metric icon={CalendarClock} label="Pending approvals" value={head?counts.pending:Number(counts.mentor??0)+Number(counts.advisor??0)} tone="violet"/>
      <Metric icon={CheckCircle2} label="Approvals recorded" value={head?counts.approved:data.history.filter(item=>item.decision==='approve').reduce((sum,item)=>sum+item.count,0)} tone="green"/>
      <Metric icon={head?ClipboardList:CreditCard} label={head?'Rejected applications':'Payments awaiting verification'}
        value={head?counts.rejected:data.payments} tone="amber"/>
    </BentoGrid>
    {!head&&<div className="student-panels">
      <BentoCard className="panel"><div className="section-heading"><h2>My Class</h2><Link className="inline-link" to="/faculty/classes">Open folders</Link></div>
        {data.classes.length?<ul className="record-list">{data.classes.map(item=><li key={item.id}>
          <Link className="inline-link" to={`/faculty/classes/${item.id}`}>{item.name}</Link><span>{item.students} students</span></li>)}</ul>:<Empty title="No class folders assigned"/>}</BentoCard>
      <BentoCard className="panel"><div className="section-heading"><h2>My Mentees</h2><Link className="inline-link" to="/faculty/groups">Open groups</Link></div>
        {data.groups.length?<ul className="record-list">{data.groups.map(item=><li key={item.id}>
          <Link className="inline-link" to={`/faculty/groups/${item.id}`}>{item.name}</Link><span>{item.students} students</span></li>)}</ul>:<Empty title="No mentee groups"/>}</BentoCard>
    </div>}
    {head&&data.directory&&<BentoGrid>{[['Department classes','classes',data.directory.classes],['Student directory','students',data.directory.students],
      ['Faculty assignments','faculty',data.directory.faculty],['Unassigned reviews','unassigned',null]].map(([label,path,total])=>
      <FolderCard key={path} to={'/hod/'+path} title={label} detail={total===null?undefined:String(total)}/>)}</BentoGrid>}
  </>;
}

export function StaffFolders({ group=false }) {
  const {actor}=useSession();
  const directory=group?'groups':'classes';
  const {search,page,update}=usePager();
  const [version,refresh]=useState(0);
  const [open,setOpen]=useState(false);
  const result=useResource(`/${actor.role}/${directory}?${search}`,version);
  const options=useResource('/'+actor.role+'/options');
  const list=search.get('view')==='list';
  const action=useWrite(()=>{setOpen(false);refresh(version+1);});
  const create=actor.role==='faculty'&&(group?actor.mentor:actor.departmentCode);
  return <>
    <PageHeader title={group?'My Mentees':actor.role==='hod'?'Department classes':'My Class'}
      description={group?'Manage separate mentor groups across eligible departments.':undefined}>
      {create&&<button className="btn primary" onClick={()=>setOpen(true)}><FolderPlus size={18}/>{group?'New group':'New class folder'}</button>}
    </PageHeader>
    <Notice error={result.error??options.error}/>
    <BentoCard className="panel">
      <div className="explorer-controls"><SearchForm key={search.toString()} label="Folder name" initial={search.get('q')??''} onSearch={update}>
        <Select label="Academic year" name="year" options={options.data?.years} selected={search.get('year')??''}/>
        {!group&&<><Select label="Year of study" name="level" options={options.data?.levels} selected={search.get('level')??''}/>
          <Select label="Section" name="section" options={options.data?.sections} selected={search.get('section')??''}/></>}
      </SearchForm><div className="actions">
        <button className="btn" aria-label="Grid view" aria-pressed={!list} onClick={()=>update({view:'grid'})}><LayoutGrid size={19}/></button>
        <button className="btn" aria-label="List view" aria-pressed={list} onClick={()=>update({view:'list'})}><List size={19}/></button>
        {!group&&actor.role==='faculty'&&<label className="checkbox"><input type="checkbox" checked={search.get('archived')==='1'}
          onChange={event=>update({archived:event.target.checked?'1':''})}/>Archived</label>}
      </div></div>
      {result.pending?<Skeleton/>:list?<DataTable title="Folders" rows={result.data??[]} columns={[
        {key:'name',label:'Folder',render:row=><Link to={`/${actor.role}/${directory}/${row.id}`}>{row.name}</Link>},
        {key:'academic_year',label:'Academic year'},{key:'department_code',label:'Department'},{key:'students',label:'Students'},
      ]}/>:result.data?.length?<BentoGrid>{result.data.map(row=><FolderCard key={row.id}
        to={`/${actor.role}/${directory}/${row.id}`} title={row.name}
        subtitle={[row.department_code,row.academic_year,row.year_level,row.section].filter(Boolean).join(' · ')}
        detail={`${row.students} students${row.pending?` · ${row.pending} pending`:''}`}/>)}</BentoGrid>:<Empty title="No folders match this view"/>}
      <Pager page={page} hasNext={result.pagination?.hasNext} onPage={value=>update({page:value})}/>
    </BentoCard>
    <Dialog title={group?'Create mentor group':'Create class folder'} open={open} onClose={()=>setOpen(false)}>
      {open&&<form className="form-grid" onSubmit={event=>action.save('/faculty/'+directory,values(event),group?'Mentor group created.':'Class folder created.')}>
        <div className="full"><Notice error={action.error}/></div>
        <Field label="Folder name" required>{attributes=><input {...attributes} name="name" maxLength={160}/>}</Field>
        <Select label="Academic year" name="academicYearId" options={options.data?.years} required/>
        {!group&&<><Select label="Department" name="departmentId" options={options.data?.departments} selected={options.data?.departments[0]?.id} required/>
          <Select label="Year of study" name="yearLevelId" options={options.data?.levels} required/>
          <Select label="Section" name="sectionId" options={options.data?.sections} required/></>}
        <Actions onClose={()=>setOpen(false)} busy={action.busy} label="Create folder"/>
      </form>}
    </Dialog>
  </>;
}

function StudentDirectory({ items, href, onRemove }) {
  return <DataTable title="Student directory" rows={items} columns={[
    {key:'name',label:'Student',render:row=><Link to={href(row.id)}>{row.name}</Link>},
    {key:'registration_number',label:'Register number'},{key:'department_code',label:'Department'},{key:'class_name',label:'Class'},
    ...(onRemove?[{key:'remove',label:'Actions',render:row=><button className="btn" onClick={()=>onRemove(row)}>Remove</button>}]:[]),
  ]}/>;
}

export function StaffFolder({ group=false }) {
  const {id}=useParams();
  const {actor}=useSession();
  const {search,page,update}=usePager();
  const [version,refresh]=useState(0);
  const [modal,setModal]=useState();
  const [lookup,setLookup]=useState();
  const base=`/${actor.role}/${group?'groups':'classes'}/${id}`;
  const state=useResource(base+'?'+search,version);
  const found=useResource(lookup?`${base}/lookup?${new URLSearchParams({identifier:lookup})}`:null);
  const close=()=>{setLookup(null);setModal(null);};
  const action=useWrite(()=>{close();refresh(version+1);});
  if(state.pending)return <Skeleton/>;
  if(state.error)return <Notice error={state.error}/>;
  const folder=group?state.data.group:state.data.folder;
  const advisor=actor.role==='faculty'&&!group;
  return <>
    <PageHeader title={folder.name} description={[folder.department_code,folder.academic_year,folder.year_level,folder.section].filter(Boolean).join(' · ')}>
      {group&&actor.mentor&&<button className="btn primary" onClick={()=>setModal('lookup')}><UserPlus size={18}/>Find by register number</button>}
      {advisor&&!folder.archived_at&&<>
        <button className="btn primary" onClick={()=>setModal('enroll')}><UserPlus size={18}/>Add student</button>
        <button className="btn" onClick={()=>setModal('rename')}>Rename folder</button>
      </>}
      {advisor&&<Link className="btn" to={base+'/pdf-permissions'}>PDF permissions</Link>}
      {advisor&&<button className="btn" onClick={()=>setModal('archive')}><Archive size={18}/>{folder.archived_at?'Restore':'Archive'}</button>}
    </PageHeader>
    <BentoCard className="panel"><h2>Student directory</h2>
      <SearchForm key={search.get('q')} initial={search.get('q')??''} label="Name or register number" onSearch={update}/>
      <StudentDirectory items={state.data.items} href={student=>`${base}/students/${student}`} onRemove={group&&actor.mentor?setModal:undefined}/>
      <Pager page={page} hasNext={state.data.pagination.hasNext} onPage={value=>update({page:value})}/>
    </BentoCard>
    <Dialog title={modal==='lookup'?'Find an eligible student':modal==='enroll'?'Enroll a student':modal==='rename'?'Rename folder':
      modal==='archive'?'Change archive status':'Remove mentee'} open={Boolean(modal)} onClose={close}>
      <Notice error={action.error}/>
      {modal==='lookup'&&<><form className="filter-form" onSubmit={event=>setLookup(values(event).identifier)}>
        <Field label="Exact register number" required>{attributes=><input {...attributes} name="identifier" maxLength={48}/>}</Field>
        <button className="btn">Look up student</button></form>
        {found.pending?<Skeleton/>:found.error?<Empty title="No eligible student matches that register number"/>:found.data&&<div className="stack-form">
          <p><strong>{found.data.name}</strong> · {found.data.registration_number} · {found.data.department_code}</p>
          <div className="actions"><button className="btn primary" disabled={action.busy}
            onClick={()=>action.save(base+'/students',{identifier:lookup},'Mentee added.')}>Confirm mentorship</button></div>
        </div>}</>}
      {modal==='enroll'&&<form className="stack-form" onSubmit={event=>{const form=values(event);
        action.save(base+'/students',Object.fromEntries(Object.entries(form).filter(([,value])=>value)),'Student enrolled.');}}>
        <Field label="Register number" required>{attributes=><input {...attributes} name="identifier" maxLength={48}/>}</Field>
        <Field label="Name for a new verified profile" hint="Leave blank when enrolling an existing student.">{attributes=><input {...attributes} name="name" maxLength={160}/>}</Field>
        <Field label="Verified college email">{attributes=><input {...attributes} name="email" type="email" maxLength={254}/>}</Field>
        <Actions onClose={close} busy={action.busy} label="Enroll student"/>
      </form>}
      {modal==='rename'&&<form className="stack-form" onSubmit={event=>action.save(base,values(event),'Folder renamed.','PATCH')}>
        <Field label="Folder name" required>{attributes=><input {...attributes} name="name" defaultValue={folder.name} maxLength={160}/>}</Field>
        <Actions onClose={close} busy={action.busy} label="Save name"/>
      </form>}
      {modal==='archive'&&<><p>{folder.archived_at?'Restore':'Archive'} <strong>{folder.name}</strong>?</p>
        <div className="actions mt-4"><button className="btn" onClick={close}>Cancel</button><button className="btn primary" disabled={action.busy}
          onClick={()=>action.save(base,{archived:!folder.archived_at},'Folder updated.','PATCH')}>Confirm</button></div></>}
      {modal?.registration_number&&<><p>Remove <strong>{modal.name}</strong> from this mentor group?</p>
        <div className="actions mt-4"><button className="btn" onClick={close}>Cancel</button><button className="btn danger" disabled={action.busy}
          onClick={()=>action.save(base+'/students/'+modal.id,{},'Mentee removed.','DELETE')}>Remove mentee</button></div></>}
    </Dialog>
  </>;
}

export function StaffDirectory({faculty=false}) {
  const {actor}=useSession();
  const {search,page,update}=usePager();
  const path=faculty?'/hod/faculty':actor.role==='hod'?'/hod/students':'/faculty/records';
  const result=useResource(path+'?'+search);
  return <><PageHeader title={faculty?'Department faculty':actor.role==='hod'?'Department student directory':'Student semester records'}/><Notice error={result.error}/>
    <BentoCard className="panel"><SearchForm key={search.get('q')} label="Name or institutional identifier" initial={search.get('q')??''} onSearch={update}/>
      {result.pending?<Skeleton/>:faculty?<DataTable title="Faculty responsibilities" rows={result.data??[]} columns={[
        {key:'name',label:'Faculty member'},{key:'staff_code',label:'Staff code'},{key:'advisor_classes',label:'Advisor classes'},
        {key:'mentor_enabled',label:'Mentor access',render:row=><Status value={row.mentor_enabled?'enabled':'disabled'}/>},
      ]}/>:<StudentDirectory items={result.data??[]} href={id=>path+'/'+id}/>}
      <Pager page={page} hasNext={result.pagination?.hasNext} onPage={value=>update({page:value})}/></BentoCard></>;
}

export function StaffStudent({scope}) {
  const {id,student}=useParams();
  const {actor}=useSession();
  const path=scope?`/${actor.role}/${scope}/${id}/students/${student}`:
    actor.role==='hod'?'/hod/students/'+id:'/faculty/records/'+id;
  const result=useResource(path);
  if(result.pending)return <Skeleton/>;
  if(result.error)return <Notice error={result.error}/>;
  return <><PageHeader title={result.data.profile.name} description={result.data.profile.registration_number}/>
    <BentoCard className="panel"><h2>Semester records</h2><DataTable title="Authorized semester records" rows={result.data.terms} columns={[
      {key:'semester',label:'Semester',render:row=><Link to={`/${actor.role}/semesters/${row.id}`}>{row.semester}</Link>},
      {key:'academic_year',label:'Academic year'},{key:'department_code',label:'Department'},{key:'class_name',label:'Class'},
    ]}/></BentoCard></>;
}

export function StaffSemester() {
  const {id}=useParams();
  const result=useResource('/records/'+id);
  const signature=(entry,stage)=>apiPath(`/records/${id}/signatures/${entry.id}/${stage}`);
  return result.pending?<Skeleton/>:result.error?<Notice error={result.error}/>:<RecordPanel record={result.data} signature={signature}
    preview={result.data.previewAllowed?apiPath(`/semesters/${id}/preview`):undefined}/>;
}

export function ReviewIndex() {
  const {actor}=useSession();
  const caps=useResource(actor.role==='faculty'?'/faculty/capabilities':null);
  if(caps.pending)return <Skeleton/>;
  if(caps.error)return <Notice error={caps.error}/>;
  const target=actor.role==='hod'?'hod':caps.data?.mentor?'mentor':caps.data?.advisor?'advisor':null;
  return target?<Navigate to={`/${actor.role}/reviews/${target}`} replace/>:<Empty title="There are no assigned review responsibilities"/>;
}

export function StaffReviews() {
  const {stage}=useParams();
  const {actor}=useSession();
  const {search,page,update}=usePager();
  const result=useResource(`/reviews/${stage}?${search}`);
  const caps=useResource(actor.role==='faculty'?'/faculty/capabilities':null);
  return <><PageHeader title={stage==='hod'?'Final approvals':stageLabels[stage]+' applications'}>
    {actor.role==='faculty'&&<>{caps.data?.mentor&&<Link className={`btn ${stage==='mentor'?'primary':''}`} to="/faculty/reviews/mentor">Mentor</Link>}
      {caps.data?.advisor&&<Link className={`btn ${stage==='advisor'?'primary':''}`} to="/faculty/reviews/advisor">Class advisor</Link>}</>}
  </PageHeader><Notice error={result.error??caps.error}/>
  <BentoCard className="panel"><SearchForm key={stage+search.toString()} initial={search.get('q')??''} label="Student or register number" onSearch={update}>
    <Field label="Status">{attributes=><select {...attributes} name="status" defaultValue={search.get('status')??'pending'}>
      <option value="pending">Pending</option><option value="approved">Approved</option><option value="rejected">Rejected</option></select>}</Field>
    <Field label="Application type">{attributes=><select {...attributes} name="kind" defaultValue={search.get('kind')??''}>
      <option value="">All</option><option value="leave">Leave</option><option value="od">On-Duty</option></select>}</Field>
  </SearchForm>
  {result.pending?<Skeleton/>:<DataTable title={stageLabels[stage]+' application inbox'} rows={result.data??[]} columns={[
    {key:'student_name',label:'Student',render:row=><><strong>{row.student_name}</strong><div className="muted">{row.registration_number}</div></>},
    {key:'kind',label:'Application',render:row=><Link to={`/${actor.role}/reviews/${stage}/${row.id}`}>{kindLabel(row.kind)} #{row.id}</Link>},
    {key:'dates',label:'Dates',render:dates},{key:'status',label:'Status',render:row=><Status value={row.status}/>},
    {key:'submitted_at',label:'Submitted',render:row=>eventDate(row.submitted_at)},
  ]}/>}<Pager page={page} hasNext={result.pagination?.hasNext} onPage={value=>update({page:value})}/>
  </BentoCard></>;
}

export function StaffReview() {
  const {stage,id}=useParams();
  const {actor}=useSession();
  const [version,refresh]=useState(0);
  const [modal,setModal]=useState(null);
  const [informed,choose]=useState('');
  const endpoint=`/reviews/${stage}/${id}`;
  const result=useResource(endpoint,version);
  const close=()=>setModal(null);
  const action=useWrite(()=>{close();refresh(version+1);});
  if(result.pending)return <Skeleton/>;
  if(result.error)return <Notice error={result.error}/>;
  const entry=result.data;
  const fine=entry.fines.find(value=>value.stage===stage);
  const hold=fine&&fine.status!=='verified';
  const needsChoice=stage==='advisor'&&!fine;
  const signature=(item,recorded)=>apiPath(`/signatures/review/${stage}/${item.id}/${recorded}`);
  function submit(event) {
    const input=values(event);
    if(modal==='fine')return action.save(endpoint+'/fine',input,'Advisor fine assigned.');
    const decision=modal==='approve'?'approve':'reject';
    return action.save(endpoint+'/decision',{ ...input,decision,
      ...(decision==='approve'?{ signatureVersionId:entry.signatureVersionId }:{}),
      ...(decision==='approve'&&needsChoice?{ advisorInformed:true }:{}) },'Decision recorded.');
  }
  return <>
    <PageHeader title={`${kindLabel(entry.kind)} application #${id}`} description={stageLabels[stage]+' review'}><Status value={entry.status}/></PageHeader>
    <BentoCard className="panel"><h2>Submitted details</h2><SubmittedDetails entry={entry}/></BentoCard>
    <BentoCard className="panel"><h2>Review actions</h2>
      {entry.blocker?<p className="muted">{entry.blocker}</p>:<>
        {hold&&<Notice error="Payment verification is required before approval."/>}
        {!entry.signatureVersionId&&<p>Upload an active image in <Link className="inline-link" to={`/${actor.role}/signature`}>Signature settings</Link> before approving.</p>}
        {needsChoice&&<fieldset className="mb-4 mt-4"><legend className="font-semibold">Was the class advisor informed?</legend>
          {[['yes','Informed'],['no','Not informed']].map(([value,label])=><label key={value} className="radio">
            <input type="radio" name="advisor-informed" checked={informed===value} onChange={()=>choose(value)}/>{label}</label>)}</fieldset>}
        <div className="actions mt-4">
          <button className="btn primary" disabled={hold||!entry.signatureVersionId||(needsChoice&&informed!=='yes')} onClick={()=>setModal('approve')}><PenLine size={18}/>Approve &amp; Sign</button>
          {needsChoice&&informed==='no'&&<button className="btn" onClick={()=>setModal('fine')}>Assign advisor fine</button>}
          <button className="btn danger" onClick={()=>setModal('reject')}>Reject</button>
        </div>
      </>}
    </BentoCard>
    <BentoCard className="panel"><h2>Approval timeline</h2><ApprovalTimeline entry={entry} signature={signature}/></BentoCard>
    <BentoCard className="panel"><h2>Fines and verification</h2>{entry.fines.length?<ul className="record-list">{entry.fines.map(item=>
      <li key={item.id}><div><strong>{money(item.amount)} · {stageLabels[item.stage]}</strong><p>{item.reason}</p></div><Status value={item.status}/>
        {actor.role==='faculty'&&actor.id&&stage==='advisor'&&<Link className="btn" to={`/faculty/payments/${item.stage}/${item.id}`}>Payment history</Link>}</li>)
    }</ul>:<Empty title="No fines assigned"/>}
      {stage==='hod'&&entry.fines.filter(fine=>fine.payments?.length).map(fine=>
        <div className="mt-4" key={fine.id}><h3>{stageLabels[fine.stage]} fine payment history</h3><PaymentHistory fine={fine}/></div>)}
    </BentoCard>
    <Dialog title={modal==='approve'?'Confirm approval':modal==='fine'?'Assign advisor fine':'Reject application'} open={Boolean(modal)} onClose={close}>
      {modal&&<form className="stack-form" onSubmit={submit}><Notice error={action.error}/>
        {modal==='approve'&&<><img className="signature-image" src={apiPath('/signatures/'+entry.signatureVersionId)} alt="Current electronic signature"/>
          <p className="muted">Confirm to record the current signature version and approval time.</p></>}
        {modal==='fine'?<><Field label="Fine amount (INR)" error={action.error?.fields.amount} required>{attributes=>
          <input {...attributes} name="amount" inputMode="decimal" pattern="[0-9]{1,8}(\.[0-9]{1,2})?" maxLength={11}/>}</Field>
          <Field label="Fine reason" error={action.error?.fields.reason} required>{attributes=><textarea {...attributes} name="reason" maxLength={1000}/>}</Field></>
          :<Field label={modal==='reject'?'Rejection reason':'Remarks'} error={action.error?.fields.remarks} required={modal==='reject'}>{attributes=>
            <textarea {...attributes} name="remarks" maxLength={1000}/>}</Field>}
        <Actions onClose={close} busy={action.busy} label={modal==='approve'?'Confirm approval and sign':modal==='fine'?'Confirm fine':'Confirm rejection'}/>
      </form>}
    </Dialog>
  </>;
}

export function StaffPayments() {
  const {stage}=useParams();
  const {search,page,update}=usePager();
  const result=useResource(`/payments/${stage}?${search}`);
  return <><PageHeader title="Class advisor fine verification"><Link className={`btn ${stage==='advisor'?'primary':''}`} to="/faculty/payments/advisor">Advisor fines</Link>
    <Link className={`btn ${stage==='mentor'?'primary':''}`} to="/faculty/payments/mentor">Historical mentor fines</Link></PageHeader>
    <Notice error={result.error}/><BentoCard className="panel"><SearchForm key={stage+search.toString()} initial={search.get('q')??''} label="Name or register number" onSearch={update}>
      <Field label="Payment status">{attributes=><select {...attributes} name="status" defaultValue={search.get('status')??'pending_verification'}>
        <option value="pending_verification">Pending verification</option><option value="verified">Verified</option><option value="outstanding">Outstanding</option></select>}</Field>
    </SearchForm>
    {result.pending?<Skeleton/>:<DataTable title="Payments" rows={result.data??[]} columns={[
      {key:'student_name',label:'Student'},{key:'registration_number',label:'Register number'},
      {key:'application_id',label:'Application'},{key:'amount',label:'Fine',render:row=>money(row.amount)},
      {key:'status',label:'Status',render:row=><Status value={row.status}/>},
      {key:'open',label:'Details',render:row=><Link to={`/faculty/payments/${stage}/${row.id}`}>View payment</Link>},
    ]}/>}<Pager page={page} hasNext={result.pagination?.hasNext} onPage={value=>update({page:value})}/></BentoCard></>;
}

export function StaffPayment() {
  const {id,stage}=useParams();
  const path=`/payments/${stage}/${id}`;
  const [version,refresh]=useState(0);
  const [choice,setChoice]=useState(null);
  const result=useResource(path,version);
  const action=useWrite(()=>{setChoice(null);refresh(version+1);});
  if(result.pending)return <Skeleton/>;
  if(result.error)return <Notice error={result.error}/>;
  const fine=result.data;
  return <><PageHeader title="Verify fine payment" description={`${fine.student_name} · ${fine.registration_number}`}><Status value={fine.status}/></PageHeader>
    <BentoCard className="panel"><h2>{money(fine.amount)} · Application #{fine.application_id}</h2><p>{fine.reason}</p>
      {fine.status==='pending_verification'&&<div className="actions mt-4">
        <button className="btn primary" onClick={()=>setChoice('verified')}>Verify payment</button>
        <button className="btn danger" onClick={()=>setChoice('rejected')}>Reject evidence</button>
      </div>}
    </BentoCard><BentoCard className="panel"><h2>Payment history</h2><PaymentHistory fine={fine}/></BentoCard>
    <Dialog title={choice==='verified'?'Confirm verification':'Reject payment evidence'} open={Boolean(choice)} onClose={()=>setChoice(null)}>
      {choice&&<form className="stack-form" onSubmit={event=>action.save(path+'/verification',
        {...values(event),decision:choice,declarationId:fine.payments[0].id},'Payment decision recorded.')}>
        <p className="muted">Verification clears the fine hold. Review the application separately to approve or reject it.</p><Notice error={action.error}/>
        <Field label={choice==='rejected'?'Rejection reason':'Remarks'} required={choice==='rejected'}>{attributes=><textarea {...attributes} name="reason" maxLength={1000}/>}</Field>
        <Actions onClose={()=>setChoice(null)} busy={action.busy} label="Confirm decision"/>
      </form>}
    </Dialog></>;
}

export function SignatureSettings() {
  const [version,refresh]=useState(0);
  const result=useResource('/signatures',version);
  const action=useWrite(()=>refresh(version+1));
  const active=result.data?.find(item=>item.active_slot===1);
  return <><PageHeader title="Signature settings" description="Your approved image is attached to each signed decision."/>
    <Notice error={result.error??action.error}/>
    <BentoCard className="panel"><h2>Current signature</h2>
      {result.pending?<Skeleton/>:active?<div className="stack-form">
        <img className="signature-image" src={apiPath('/signatures/'+active.id)} alt="Current electronic signature"/>
        <p className="muted">Active since {eventDate(active.activated_at)}</p></div>:<Empty title="No active signature"/>}
      <form className="stack-form mt-4" onSubmit={event=>{const data=values(event);if(data.image?.size)action.save('/signatures',data.image,'Signature version activated.');}}>
        <Field label="Signature image" hint="PNG, JPEG, or WebP up to 1 MiB and 2000 × 1000 pixels." required>{attributes=>
          <input {...attributes} name="image" type="file" accept="image/png,image/webp,image/jpeg"/>}</Field>
        <div className="form-actions"><button className="btn primary" disabled={action.busy}>{active?'Replace active signature':'Upload signature'}</button></div>
      </form>
    </BentoCard>
    <BentoCard className="panel"><h2>Signature version history</h2><DataTable title="Signature versions" rows={result.data??[]} columns={[
      {key:'id',label:'Version',render:row=><a href={apiPath('/signatures/'+row.id)} target="_blank" rel="noreferrer">Version {row.id}</a>},
      {key:'activated_at',label:'Activated',render:row=>eventDate(row.activated_at)},{key:'active_slot',label:'Status',render:row=><Status value={row.active_slot===1?'active':'historical'}/>},
    ]}/></BentoCard>
  </>;
}

export function UnassignedReviews() {
  const [version,refresh]=useState(0);
  const [editing,setEditing]=useState(null);
  const {search,page,update}=usePager();
  const navigate=useNavigate();
  const result=useResource('/hod/unassigned?'+search,version);
  const action=useWrite(()=>{navigate('/hod/reviews/hod/'+editing.id);setEditing(null);refresh(version+1);});
  return <><PageHeader title="Unassigned final reviews" description="Explicitly claim an eligible application assigned to your department."/>
    <Notice error={result.error}/><BentoCard className="panel">
      {result.pending?<Skeleton/>:<DataTable title="Unassigned reviews" rows={result.data??[]} columns={[
        {key:'student_name',label:'Student'},{key:'kind',label:'Application',render:row=>kindLabel(row.kind)+' #'+row.id},
        {key:'date',label:'Date',render:dates},{key:'actions',label:'Actions',render:row=><button className="btn" onClick={()=>setEditing(row)}>Review assignment</button>},
      ]}/>}<Pager page={page} hasNext={result.pagination?.hasNext} onPage={value=>update({page:value})}/>
    </BentoCard>
    <Dialog title="Confirm HOD assignment" open={Boolean(editing)} onClose={()=>setEditing(null)}>
      {editing&&<form className="stack-form" onSubmit={event=>action.save('/hod/unassigned/'+editing.id,values(event),'HOD assignment recorded.')}>
        <p>Assign application #{editing.id} for {editing.student_name} to your HOD account.</p><Notice error={action.error}/>
        <Field label="Reason for assignment" required>{attributes=><textarea {...attributes} name="reason" maxLength={1000}/>}</Field>
        <Actions onClose={()=>setEditing(null)} busy={action.busy} label="Confirm assignment"/>
      </form>}
    </Dialog></>;
}

export function PdfPermissions() {
  const {id}=useParams();
  const {search,page,update}=usePager();
  const [version,refresh]=useState(0);
  const [selected,setSelected]=useState([]);
  const [scope,setScope]=useState('selected');
  const [intent,setIntent]=useState(null);
  const endpoint=`/faculty/classes/${id}/pdf-permissions`;
  const result=useResource(endpoint+'?'+search,version);
  const action=useWrite(()=>{setIntent(null);setSelected([]);refresh(version+1);});
  function switchTerm(event){setSelected([]);setIntent(null);update({term:event.target.value});}
  function toggle(id){setSelected(values=>values.includes(id)?values.filter(value=>value!==id):[...values,id]);}
  if(result.pending)return <Skeleton/>;
  if(result.error)return <Notice error={result.error}/>;
  const {folder,terms,record,students,history,pagination,mayEnable}=result.data;
  return <><PageHeader title="Student PDF permissions" description={folder.name}/>
    <BentoCard className="panel"><h2>Semester sheets</h2>
      {terms.length?<Field label="Semester">{attributes=><select {...attributes} value={record?.id??''} onChange={switchTerm}>
        {terms.map(term=><option value={term.id} key={term.id}>{term.name}</option>)}</select>}</Field>:<Empty title="No semesters configured"/>}
      {record&&<><p className="muted my-4">{mayEnable?'Choose which students can download the official semester PDF.':
        `Final PDF access can be enabled on or after ${calendarDate(record.ends_on)}.`}</p>
        <DataTable title="Student download permissions" rows={students} columns={[
          {key:'selected',label:'Select',render:row=><input type="checkbox" disabled={scope==='class'} checked={selected.includes(row.id)}
            aria-label={`Select ${row.registration_number}`} onChange={()=>toggle(row.id)}/>},
          {key:'name',label:'Student'},{key:'registration_number',label:'Register number'},
          {key:'download_enabled',label:'Download',render:row=><Status value={row.download_enabled?'enabled':'disabled'}/>},
          {key:'warnings',label:'Warnings',render:row=>[row.pending?'Unfinished applications':null,row.held?'Unresolved fines':null,
            row.missing_signature?'Missing historical signature':null].filter(Boolean).join(' · ')||'—'},
        ]}/>
        <Pager page={page} hasNext={pagination.hasNext} onPage={value=>update({page:value})}/>
        <div className="actions mt-4"><Field label="Apply changes to">{attributes=><select {...attributes} value={scope} onChange={event=>setScope(event.target.value)}>
          <option value="selected">Selected students ({selected.length})</option><option value="class">Entire class</option></select>}</Field>
          <button className="btn primary" disabled={!mayEnable||(scope==='selected'&&!selected.length)} onClick={()=>setIntent('enable')}>Enable downloads</button>
          <button className="btn danger" disabled={scope==='selected'&&!selected.length} onClick={()=>setIntent('disable')}>Revoke downloads</button>
        </div></>}
    </BentoCard>
    <BentoCard className="panel"><h2>Permission history</h2><DataTable title="Recent semester permission changes" rows={history} columns={[
      {key:'name',label:'Student'},{key:'action',label:'Permission',render:row=><Status value={row.action==='enable'?'enabled':'disabled'}/>},
      {key:'advisor',label:'Advisor'},{key:'occurred_at',label:'Changed',render:row=>eventDate(row.occurred_at)},
    ]}/></BentoCard>
    <Dialog open={Boolean(intent)} title={intent==='enable'?'Enable final downloads':'Revoke final downloads'} onClose={()=>setIntent(null)}>
      {intent&&<form className="stack-form" onSubmit={event=>{
        event.preventDefault();action.save(endpoint,{scope,termId:record.id,enabled:intent==='enable',confirmed:true,
          ...(scope==='selected'?{sheetIds:selected}:{})},'Download permissions updated.');
      }}><Notice error={action.error}/>
        <label className="checkbox"><input type="checkbox" required/>Confirm this change for {scope==='class'?'the entire class':`${selected.length} selected students`} in {record.name}.</label>
        <Actions onClose={()=>setIntent(null)} busy={action.busy} label="Confirm permission change"/></form>}
    </Dialog>
  </>;
}
