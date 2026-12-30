import { createContext, useContext, useState } from 'react';
import { Link, Outlet, useNavigate, useParams } from 'react-router-dom';
import { Archive, CalendarDays, FolderPlus, LayoutGrid, List, ShieldCheck, UsersRound } from 'lucide-react';
import { api, apiPath, calendarDate, eventDate, useResource } from '../api.js';
import { useSession } from '../session.jsx';
import { BentoCard, BentoGrid, Breadcrumbs, DataTable, Dialog, Empty, Field, FolderCard, Metric, Notice,
  PageHeader, Pager, SearchForm, Skeleton, Status, usePager, useToast } from '../components/ui.jsx';
import { RecordPanel } from './student.jsx';
import { Welcome } from './shared.jsx';

const AdminContext = createContext(null);
const titles = { department:'Department', year:'Academic year', semester:'Semester', level:'Year of study', class:'Class folder',
  student:'Student', staff:'Staff profile', section:'Section' };
const standards = ['CSE','AIDS','IT','ECE','EEE','FT','CIVIL','MECH'];

export function AdminLayout() {
  const session = useSession();
  const [queued, setQueued] = useState(null);
  const [error, setError] = useState();
  const [busy, setBusy] = useState(false);

  function cancel() { queued?.resolve(false); setQueued(null); setError(null); }
  async function fresh() {
    const current = await session.reload();
    if (current?.fresh) return true;
    return new Promise(resolve => { setQueued({ resolve }); });
  }
  async function mutate(path, body, method = 'POST') {
    if (!await fresh()) throw new Error('Confirm your identity to save this change.');
    return api('/admin' + path, { method, body });
  }
  async function confirm(event) {
    event.preventDefault();
    setError(null); setBusy(true);
    try {
      await api('/auth/confirm', { method:'POST', body:{ password:new FormData(event.currentTarget).get('password') } });
      queued.resolve(true); setQueued(null);
    } catch (failure) { setError(failure); }
    finally { setBusy(false); }
  }

  return <AdminContext.Provider value={mutate}><Outlet />
    <Dialog title="Confirm your identity" open={Boolean(queued)} onClose={cancel}>
      {queued && <form className="stack-form" onSubmit={confirm}>
        <p className="muted">Enter your administrator password to authorize this change.</p>
        <Notice error={error} />
        <Field label="Administrator password" required>{attributes => <input {...attributes} type="password" autoComplete="current-password" name="password" />}</Field>
        <div className="form-actions"><button className="btn" type="button" onClick={cancel}>Cancel</button><button className="btn primary" disabled={busy}>Confirm</button></div>
      </form>}
    </Dialog>
  </AdminContext.Provider>;
}

function useActions(onSuccess) {
  const mutate = useContext(AdminContext);
  const toast = useToast();
  const [error, setError] = useState();
  const [busy, setBusy] = useState(false);
  async function save(path, body, message, method) {
    setError(null); setBusy(true);
    try {
      const result = await mutate(path, body, method);
      if (message) toast(message);
      onSuccess?.(result.data);
      return result.data;
    } catch (failure) { setError(failure); return undefined; }
    finally { setBusy(false); }
  }
  return { save, error, busy };
}

function Choice({ field, name, label, initial, required = true, hint, endpoint, optionalLabel = 'Choose an option' }) {
  const [q, setQuery] = useState('');
  const resource = useResource(`${endpoint}?${new URLSearchParams({ q })}`);
  const items = resource.data ?? [];
  return <div className="field">
    {endpoint.includes('/lookup/') && <label>Search {label.toLowerCase()}<input type="search" value={q} maxLength={120} onChange={event => setQuery(event.target.value)} /></label>}
    <Field label={label} required={required} hint={hint} error={field}>{attributes =>
      <select {...attributes} name={name} defaultValue={initial ?? ''}>
        <option value="">{optionalLabel}</option>
        {initial && !items.some(item => item.id === Number(initial)) && <option value={initial}>Current selection</option>}
        {items.map(item => <option key={item.id} value={item.id}>{(item.code || item.staff_code) ? `${item.code || item.staff_code} · ` : ''}{item.name}</option>)}
      </select>}</Field>
  </div>;
}

function Input({ name, label, error, type = 'text', initial = '', max, required = true }) {
  return <Field label={label} error={error} required={required}>{attributes =>
    <input {...attributes} name={name} type={type} maxLength={max} defaultValue={initial} />}</Field>;
}

function formValues(event) {
  event.preventDefault();
  return Object.fromEntries(new FormData(event.currentTarget));
}

export function AdminHome() {
  const { actor } = useSession();
  const result = useResource('/admin/dashboard');
  return <>
    <Welcome title="Institution administration" description={actor.name + ' · Institutional operator'} />
    <Notice error={result.error} />
    {result.pending ? <Skeleton /> : result.data && <BentoGrid>
      {Object.entries(result.data).map(([key,value]) => <Metric key={key} value={value} icon={key==='student' ? UsersRound : FolderPlus}
        label={{ department:'Departments',class_folder:'Class folders',student:'Student profiles',account:'Accounts',administrative_event:'Audit events' }[key]} />)}
    </BentoGrid>}
    {actor.scopes.includes('academic') && <BentoCard className="panel"><h2>Academic setup</h2>
      <p className="muted">Open CSE, configure an academic year and its semesters, then create the A and B class folders.</p>
      <div className="actions mt-4"><Link to="/admin/explorer" className="btn primary">Open institution folders</Link>
        <Link to="/admin/assignments" className="btn">Faculty and reviewer assignments</Link></div>
    </BentoCard>}
  </>;
}

function newFields(kind, nodes) {
  const [department,year,,level,folder] = nodes;
  const dates = [['startsOn','Start date','date'],['endsOn','Exclusive end date','date']];
  if (kind === 'student') return [['identifier','Register number'],['name','Verified student name'],['email','Verified college email','email'],
    ['startsOn','Enrollment start','date',year?.starts_on]];
  if (kind === 'semester' || kind === 'year') return [['name',kind==='semester'?'Semester name':'Academic year name'],...dates];
  if (kind === 'department' || kind === 'staff') return [['code',kind==='staff'?'Staff code':'Department code'],['name',titles[kind]+' name']];
  if (kind === 'class') return [['name','Folder name'],['sectionId','Section','select','/admin/catalog/section']];
  return [['name',titles[kind]+' name']];
}

function ExplorerEditor({ kind, nodes, trail, onClose, onSave }) {
  const [,year,,,folder] = nodes;
  const action = useActions(onSave);
  async function submit(event) {
    const values = formValues(event);
    if (kind === 'student') {
      await action.save('/roster/student', { ...values, classId: folder.id }, 'Student saved in this class.');
      return;
    }
    if (kind === 'semester') values.academicYearId=year.id;
    if (kind === 'class') Object.assign(values,{ departmentId:nodes[0].id, academicYearId:year.id, yearLevelId:nodes[3].id });
    await action.save('/catalog/' + kind, { trail, values }, `${titles[kind]} created.`);
  }
  return <form className="form-grid" onSubmit={submit}>
    <div className="full"><Notice error={action.error} /></div>
    {kind === 'semester' && <div className="field full"><label>Academic year</label><p><strong>{year.name}</strong></p>
      <small>Permitted dates {calendarDate(year.starts_on)} to {calendarDate(year.ends_on)} (exclusive end)</small></div>}
    {newFields(kind,nodes).map(([name,label,type,initial]) => type === 'select'
      ? <Choice key={name} name={name} label={label} endpoint={initial} field={action.error?.fields[name]} />
      : <Input key={name} name={name} label={label} type={type} initial={initial} error={action.error?.fields[name]} />)}
    <div className="form-actions full"><button className="btn" type="button" onClick={onClose}>Cancel</button>
      <button className="btn primary" disabled={action.busy}>{action.busy ? 'Saving…' : `Save ${titles[kind].toLowerCase()}`}</button></div>
  </form>;
}

function FolderOptions({ node, nodes, mode, onClose, onSave }) {
  const action = useActions(onSave);
  const suffix = `/catalog/${node.kind}/${node.id}`;
  const year = nodes[1];
  async function submit(event) {
    const values = formValues(event);
    const args = {
      rename:[suffix,{ name:values.name },'Folder renamed.','PATCH'],
      archive:[suffix+'/archive',{ restore:!!node.archived },node.archived?'Folder restored.':'Folder archived.'],
      reconcile:[`/explorer/reconcile/${node.id}`,{ code:values.code,confirmed:true },'Department code reconciled.'],
      pause:[suffix+'/availability',{ pause:true },'Period paused.'],
      activate:[suffix+'/availability',{ pause:false },'Period activated.'],
      cse:['/explorer/setup-cse',{ yearId:year?.id??values.yearId },'CSE class setup checked.'],
    }[mode];
    if (args) await action.save(...args);
  }
  return <form className="stack-form" onSubmit={submit}>
    <Notice error={action.error} />
    {mode==='rename' && <Input label="Folder name" name="name" initial={node.name} />}
    {mode==='cse' && (year ? <p>Create missing A and B classes for Second Year, Third Year, and Final Year in {year.name}.</p>
      : <Choice label="Academic year" name="yearId" endpoint="/admin/catalog/year" />)}
    {mode==='archive' && <p>{node.archived ? 'Restore' : 'Archive'} <strong>{node.name}</strong>?</p>}
    {mode==='reconcile' && <><Field label="Standard department code" required>{attributes =>
      <select {...attributes} name="code" defaultValue=""><option value="">Choose a code</option>{standards.map(code=><option key={code}>{code}</option>)}</select>}</Field>
      <label className="checkbox"><input type="checkbox" required />These codes represent the same department.</label></>}
    {['pause','activate'].includes(mode) && <p>{mode === 'pause' ? 'Pause' : 'Activate'} submissions for {node.name}?</p>}
    <div className="form-actions"><button className="btn" type="button" onClick={onClose}>Cancel</button>
      <button className="btn primary" disabled={action.busy}>Confirm change</button></div>
  </form>;
}

function RosterImport({ folder, onClose, onSave }) {
  const [draft, setDraft] = useState();
  const first = useActions(setDraft);
  const last = useActions(onSave);
  async function preview(event) {
    const values = formValues(event);
    if (values.csv?.size) await first.save('/roster/preview',{ csv:await values.csv.text(), classId:folder.id });
  }
  return <div className="stack-form"><Notice error={first.error ?? last.error} />
    <p>Use the <a className="inline-link" href={apiPath('/admin/roster/template.csv')}>CSV template</a> with class ID <strong>{folder.id}</strong>.</p>
    {draft ? <><p><strong>{draft.count}</strong> verified roster rows are ready for import.</p>
      <DataTable title="Roster preview" columns={[{ key:'identifier',label:'Register number' },{ key:'name',label:'Name' },
        { key:'startsOn',label:'Start date' }]} rows={draft.sample.map(item=>({...item,id:item.identifier}))} />
      <div className="form-actions"><button className="btn" onClick={()=>last.save(`/roster/${draft.draft}/confirm`,{ confirm:false },'Draft discarded.')}>Discard draft</button>
        <button className="btn primary" disabled={last.busy} onClick={()=>last.save(`/roster/${draft.draft}/confirm`,{ confirm:true },'Roster imported.')}>Confirm import</button></div></>
      : <form className="stack-form" onSubmit={preview}><Field label="Roster CSV" hint="UTF-8 CSV, up to 1 MiB." required>{attributes =>
        <input {...attributes} type="file" name="csv" accept=".csv,text/csv" />}</Field>
        <div className="form-actions"><button className="btn" type="button" onClick={onClose}>Cancel</button>
          <button className="btn primary" disabled={first.busy}>Review roster</button></div></form>}
  </div>;
}

export function AdminExplorer() {
  const params=useParams();
  const trail=(params['*']??'').split('/').filter(Boolean);
  const { search,page,update }=usePager();
  const query=new URLSearchParams(search);
  query.set('trail',trail.join('/'));
  const [version,refresh]=useState(0);
  const [dialog,setDialog]=useState();
  const result=useResource(`/admin/explorer?${query}`,version);
  const data=result.data;
  const close=()=>setDialog(null);
  const saved=()=>{ close(); refresh(version+1); };
  const toolbar=useActions(saved);
  const navigate=useNavigate();
  const list=search.get('view')==='list';
  if (result.pending) return <Skeleton />;
  if (result.error) return <Notice error={result.error} />;
  const { nodes,kind,items,pagination }=data;
  const node=nodes.at(-1);
  const crumbs=[{ to:'/admin/explorer',label:'Institution' },...nodes.map((item,index)=>({
    to:index===nodes.length-1?undefined:'/admin/explorer/'+trail.slice(0,index+1).join('/'),label:item.code??item.name,
  }))];
  const folderPath=(id)=>'/admin/explorer/'+[...trail,id].join('/');
  const create=kind==='level'?'level':kind;
  const optionTitle={ rename:'Rename folder',archive:node?.archived?'Restore folder':'Archive folder',reconcile:'Reconcile department',
    cse:'Create missing CSE classes',pause:'Pause period',activate:'Activate period',import:'Import student roster' };

  return <>
    <Breadcrumbs items={crumbs} />
    <PageHeader title={node ? node.code??node.name : 'Institution folders'} description={node?.code ? node.name : undefined}>
      {nodes.length===0 && <button className="btn" onClick={()=>toolbar.save('/explorer/initialize',{},'Standard departments checked.')}>Initialize departments</button>}
      {nodes[0]?.code==='CSE' && nodes.length<=2 && <button className="btn" onClick={()=>setDialog({ option:'cse' })}>Create CSE classes</button>}
      {node?.kind==='class' && <button className="btn" onClick={()=>setDialog({ option:'import' })}>Import roster</button>}
      {kind==='class' && <button className="btn" onClick={()=>setDialog({ create:'section' })}>New section</button>}
      <button className="btn primary" onClick={()=>setDialog({ create })}><FolderPlus size={18} />{kind==='student'?'Add student':`New ${titles[create].toLowerCase()}`}</button>
    </PageHeader>
    <Notice error={toolbar.error} />
    {node && <div className="actions">
      <button className="btn" onClick={()=>setDialog({ option:'rename' })}>Rename</button>
      {['class','semester','year','department'].includes(node.kind) &&
        <button className="btn" onClick={()=>setDialog({ option:'archive' })}><Archive size={17} />{node.archived?'Restore':'Archive'}</button>}
      {node.kind==='department' && <button className="btn" onClick={()=>setDialog({ option:'reconcile' })}>Reconcile code</button>}
      {['year','semester'].includes(node.kind) && <>
        <button className="btn" onClick={()=>setDialog({ option:'pause' })}>Pause</button>
        <button className="btn" onClick={()=>setDialog({ option:'activate' })}>Activate</button>
      </>}
      {node.kind==='class' && <Link className="btn" to={`/admin/assignments?classId=${node.id}`}>Assign class advisor</Link>}
    </div>}
    <BentoCard className="panel">
      <div className="explorer-controls">
        <SearchForm key={search.get('q')} initial={search.get('q')??''} onSearch={update} label={kind==='student'?'Search name or register number':'Search folders'} />
        {kind!=='student' && <div className="actions" aria-label="Folder display">
          <button className="btn" aria-pressed={!list} aria-label="Grid view" onClick={()=>update({ view:'grid' })}><LayoutGrid size={19} /></button>
          <button className="btn" aria-pressed={list} aria-label="List view" onClick={()=>update({ view:'list' })}><List size={19} /></button>
          <label className="checkbox"><input type="checkbox" checked={search.get('archived')==='1'} onChange={event=>update({ archived:event.target.checked?'1':'' })}/>Show archived</label>
        </div>}
      </div>
      {kind==='student' || list ? <DataTable title={kind==='student'?'Student roster':'Institution folders'} rows={items} columns={kind==='student'
        ? [{ key:'name',label:'Student',render:row=><Link to={`/admin/students/${row.id}`}>{row.name}</Link> },
          { key:'registration_number',label:'Register number' },{ key:'starts_on',label:'Enrollment start',render:row=>calendarDate(row.starts_on) },
          { key:'active',label:'Account',render:row=>row.account_id?<Status value={row.active?'active':'inactive'}/>:<span>Awaiting activation</span> }]
        : [{ key:'name',label:'Folder',render:row=><Link to={folderPath(row.id)}>{row.code ? row.code+' · ' : ''}{row.name}</Link> },
          { key:'detail',label:'Details',render:row=>row.students!==undefined?`${row.students} students`:row.starts_on?`${calendarDate(row.starts_on)} – ${calendarDate(row.ends_on)}`:'—' },
          { key:'archived_at',label:'Status',render:row=>row.archived_at?<Status value="archived"/>:'—' }]} />
        : items.length ? <BentoGrid>{items.map(item=><FolderCard key={item.id} to={folderPath(item.id)}
          title={item.code??item.name} subtitle={item.code?item.name:item.section?`Section ${item.section}`:undefined}
          detail={item.archived_at?'Archived':item.students!==undefined?`${item.students} students`
            :item.starts_on?`${calendarDate(item.starts_on)} – ${calendarDate(item.ends_on)}`:undefined} />)}</BentoGrid>
          : <Empty title="No folders match this view" />}
      <Pager page={page} hasNext={pagination.hasNext} onPage={value=>update({ page:value })} />
    </BentoCard>
    <Dialog open={Boolean(dialog)} onClose={close} title={dialog?.create?`Create ${titles[dialog.create].toLowerCase()}`:optionTitle[dialog?.option]??'Folder settings'}>
      {dialog?.create && <ExplorerEditor kind={dialog.create} nodes={nodes} trail={trail} onClose={close}
        onSave={data=>{ saved(); if (dialog.create==='student') navigate(`/admin/students/${data.id}`); }} />}
      {dialog?.option==='import' && <RosterImport folder={node} onSave={saved} onClose={close} />}
      {dialog?.option && dialog.option!=='import' && <FolderOptions node={node} nodes={nodes} mode={dialog.option} onSave={saved} onClose={close} />}
    </Dialog>
  </>;
}

function AdminTable({ title, description, path, columns, actions, filters }) {
  const { search,page,update }=usePager();
  const query=new URLSearchParams(search);
  const version=actions?.version??0;
  const result=useResource('/admin'+path+'?'+query,version);
  return <><PageHeader title={title} description={description}>{actions?.content}</PageHeader><Notice error={result.error} />
    <BentoCard className="panel"><SearchForm key={query.toString()} initial={search.get('q')??''}
      label="Search records" onSearch={update}>{filters?.(search)}</SearchForm>
      {result.pending?<Skeleton />:<DataTable title={title} rows={result.data??[]} columns={columns} />}
      <Pager page={page} hasNext={result.pagination?.hasNext} onPage={value=>update({ page:value })} />
    </BentoCard></>;
}

export function AdminAccounts() {
  const [version,refresh]=useState(0);
  const [editing,setEditing]=useState(null);
  const [secret,setSecret]=useState(null);
  const [role,setRole]=useState('faculty');
  const clear=()=>{setEditing(null);refresh(version+1);};
  const action=useActions(clear);
  const recovery=useActions(value=>{setSecret(value);clear();});
  function submit(event) {
    const values=formValues(event);
    if (editing==='provision') {
      return action.save('/accounts',{ ...values, role, departmentId:values.departmentId||null, mentor:values.mentor==='on' },'Inactive account provisioned.');
    }
    if (editing.mode==='permissions') return action.save(`/accounts/${editing.id}/permissions`,
      { departmentId:values.departmentId||null,mentor:values.mentor==='on' },'Account permissions saved.','PATCH');
    if (editing.mode==='status') return action.save(`/accounts/${editing.id}/status`,{ active:!editing.active },'Account status updated.');
    if (editing.mode==='recovery') return recovery.save(`/accounts/${editing.id}/recovery`,{},null);
  }
  return <>
    <AdminTable title="Account management" path="/accounts" actions={{ version,content:<>
      <Link className="btn" to="/admin/staff">Staff profiles</Link><button className="btn primary" onClick={()=>setEditing('provision')}>Provision account</button></> }}
      columns={[
        { key:'identifier',label:'Identifier',render:row=><><strong>{row.identifier}</strong><div className="muted">{row.name}</div></> },
        { key:'role',label:'Role' },{ key:'department',label:'Department' },
        { key:'active',label:'Status',render:row=><Status value={row.active?'active':'inactive'}/> },
        { key:'actions',label:'Actions',render:row=>row.role!=='admin'&&<div className="actions">
          {row.role!=='student'&&<button className="btn" onClick={()=>setEditing({...row,mode:'permissions'})}>Permissions</button>}
          <button className="btn" onClick={()=>setEditing({...row,mode:'status'})}>{row.active?'Deactivate':'Activate'}</button>
          {row.active===1&&<button className="btn" onClick={()=>setEditing({...row,mode:'recovery'})}>Recovery</button>}
        </div> },
      ]} />
    <Dialog open={Boolean(editing)} onClose={()=>setEditing(null)} title={editing==='provision'?'Provision account':
      { permissions:'Staff permissions',status:'Account status',recovery:'Issue recovery code' }[editing?.mode]??'Account'}>
      {editing&&<form className="stack-form" onSubmit={submit}>
        <Notice error={action.error??recovery.error}/>
        {editing==='provision'&&<>
          <Field label="Role" required>{attributes=><select {...attributes} value={role} onChange={event=>setRole(event.target.value)}>
            <option value="faculty">Faculty</option><option value="hod">HOD</option><option value="student">Student</option></select>}</Field>
          <Input label={role==='student'?'Verified register number':'Institutional staff code'} name="identifier" max={48}/>
          <Input label="Initial password" name="password" type="password" max={256} error={action.error?.fields.password}/>
        </>}
        {((editing==='provision'&&role!=='student')||editing.mode==='permissions')&&<>
          <Choice label="Authorized department" name="departmentId" endpoint="/admin/catalog/department" initial={editing.department_id??editing.requested_department}
            required={(editing.role??role)==='hod'} optionalLabel="Unassigned"/>
          {(editing.role??role)==='faculty'&&<label className="checkbox"><input type="checkbox" name="mentor" defaultChecked={Boolean(editing.mentor_enabled)} />Authorize mentor group management</label>}
        </>}
        {editing.mode==='status'&&<p>{editing.active?'Deactivate':'Activate'} <strong>{editing.identifier}</strong>?</p>}
        {editing.mode==='recovery'&&<p>Confirm that the college office verified the account owner's identity before issuing a code.</p>}
        <div className="form-actions"><button className="btn" type="button" onClick={()=>setEditing(null)}>Cancel</button>
          <button className="btn primary" disabled={action.busy||recovery.busy}>Confirm</button></div>
      </form>}
    </Dialog>
    <Dialog open={Boolean(secret)} title="Private recovery code" onClose={()=>setSecret(null)}>
      {secret&&<div className="stack-form"><p>Deliver this code privately to {secret.identifier}. It expires in {secret.expiresInMinutes} minutes.</p>
        <code className="break-all">{secret.code}</code></div>}
    </Dialog>
  </>;
}

export function AdminStaff() {
  const [version,refresh]=useState(0);
  const [open,show]=useState(false);
  const result=useResource('/admin/catalog/staff',version);
  return <><PageHeader title="Staff profiles"><button className="btn primary" onClick={()=>show(true)}>Add staff profile</button></PageHeader>
    <Notice error={result.error}/><BentoCard className="panel">{result.pending?<Skeleton/>:<DataTable title="Staff profiles"
      columns={[{ key:'name',label:'Name' },{ key:'staff_code',label:'Staff code' }]} rows={result.data??[]}/>}</BentoCard>
    <Dialog title="Create staff profile" open={open} onClose={()=>show(false)}>
      {open&&<ExplorerEditor kind="staff" nodes={[]} trail={[]} onClose={()=>show(false)} onSave={()=>{show(false);refresh(version+1);}}/>}
    </Dialog></>;
}

export function AdminInvitations() {
  const [version,refresh]=useState(0);
  const [task,setTask]=useState(null);
  const [entries,setEntries]=useState([]);
  const [selected,setSelected]=useState([]);
  const action=useActions(value=>{if(Array.isArray(value))setEntries(value);setTask(null);setSelected([]);refresh(version+1);});
  function toggle(idValue){setSelected(items=>items.includes(idValue)?items.filter(item=>item!==idValue):[...items,idValue]);}
  function submit(event) {
    const values=formValues(event);
    if(task==='class') return action.save('/invitations',{ classId:values.classId },null);
    if(task==='selected') return action.save('/invitations',{ studentIds:selected },null);
    if(task?.state==='pending')return action.save(`/invitations/${task.id}/revoke`,{},'Invitation revoked.');
    return action.save('/invitations',{ studentIds:[task.id] },null);
  }
  return <>
    <AdminTable title="Student invitations" description="Deliver each code privately to the verified college email." path="/invitations"
      actions={{ version, content:<><button className="btn" onClick={()=>setTask('class')}>Issue for class</button>
        <button className="btn primary" disabled={!selected.length} onClick={()=>setTask('selected')}>Issue selected ({selected.length})</button></> }}
      columns={[
        { key:'select',label:'Select',render:row=>!['pending','redeemed'].includes(row.state)&&<input type="checkbox" checked={selected.includes(row.id)}
          aria-label={`Select ${row.registration_number}`} onChange={()=>toggle(row.id)} /> },
        { key:'name',label:'Student' },{ key:'registration_number',label:'Register number' },
        { key:'state',label:'Status',render:row=><Status value={row.state}/> },
        { key:'expires_at',label:'Expires',render:row=>eventDate(row.expires_at) },
        { key:'action',label:'Actions',render:row=>row.state!=='redeemed'&&<button className="btn" onClick={()=>setTask(row)}>
          {row.state==='pending'?'Revoke':'Issue'}</button> },
      ]}/>
    <Dialog title="Confirm invitation changes" open={Boolean(task)} onClose={()=>setTask(null)}>
      {task&&<form className="stack-form" onSubmit={submit}><Notice error={action.error}/>
        {task==='class'?<Choice label="Class folder" name="classId" endpoint="/admin/lookup/class"/>
          :<p>{task==='selected'?`Issue invitations for ${selected.length} verified students.`
            :`${task.state==='pending'?'Revoke the invitation for':'Issue an invitation to'} ${task.name}?`}</p>}
        <div className="form-actions"><button className="btn" type="button" onClick={()=>setTask(null)}>Cancel</button>
          <button className="btn primary" disabled={action.busy}>Confirm</button></div></form>}
    </Dialog>
    <Dialog title="New invitation codes" open={entries.length>0} onClose={()=>setEntries([])}>
      <p>Send each code privately. Codes are valid for 24 hours.</p>
      <DataTable title="Private codes" rows={entries.map(item=>({...item,id:item.identifier}))}
        columns={[{key:'identifier',label:'Register number'},{key:'email',label:'Verified email'},{key:'code',label:'Invitation code'}]}/>
    </Dialog>
  </>;
}

export function AdminAudit() {
  return <AdminTable title="Audit history" path="/audit" filters={search=><Field label="Event source">{attributes=>
    <select {...attributes} name="kind" defaultValue={search.get('kind')??'institution'}><option value="institution">Institution</option>
      <option value="authentication">Authentication</option></select>}</Field>}
    columns={[{ key:'action',label:'Event' },{ key:'identifier',label:'Actor' },{ key:'context',label:'Context' },
      { key:'occurred_at',label:'Recorded',render:row=>eventDate(row.occurred_at) }]}/>;
}

export function AdminSettings() {
  const [version,refresh]=useState(0);
  const result=useResource('/admin/settings',version);
  const action=useActions(()=>refresh(version+1));
  return <><PageHeader title="System settings" /><Notice error={result.error??action.error}/>
    {result.pending?<Skeleton/>:result.data&&<BentoCard className="panel"><h2>Institutional policy</h2>
      <p className="muted">Each semester allows six Leave and six On-Duty applications.</p>
      {[['FINE_MAX_AMOUNT','Maximum advisor fine (INR)',result.data.fineMax],['POLL_SECONDS','Refresh interval in seconds',result.data.poll]].map(([key,label,current])=>
        <form className="filter-form mt-4" key={key+current} onSubmit={event=>action.save('/settings',{ key,value:formValues(event).value },'Setting saved.','PATCH')}>
          <Input label={label} name="value" initial={current} max={32} required={false}/><button className="btn primary" disabled={action.busy}>Save</button>
        </form>)}
    </BentoCard>}
  </>;
}

export function AdminAssignments() {
  const { search }=usePager();
  const [kind,setKind]=useState(search.has('classId')?'advisor':'placement');
  const [preview,setPreview]=useState();
  const [rerouteId,setRerouteId]=useState('');
  const [requested,setRequested]=useState('');
  const previewReroute=useResource(requested?`/admin/reroute/${requested}`:null);
  const [confirmed,setConfirmed]=useState('');
  const review=useActions(setPreview);
  const changes=useActions(()=>{setPreview(null);setConfirmed('Assignment saved.');});
  const rerouting=useActions(()=>{setRequested('');setConfirmed('Pending reviewer updated.');});
  const labels={ placement:'Placement or promotion',advisor:'Class advisor',mentor:'Mentor assignment',hod:'Department HOD' };
  return <><PageHeader title="Academic assignments" description="Review pending requests before confirming assignment changes." />
    <Notice error={review.error??changes.error??previewReroute.error??rerouting.error}/>
    <Notice positive>{confirmed}</Notice>
    <BentoCard className="panel"><h2>Review an assignment change</h2>
      <form className="form-grid" key={kind} onSubmit={event=>{const data=formValues(event);review.save(`/assignments/${kind}/preview`,
        Object.fromEntries(Object.entries(data).filter(([,value])=>value)),null);}}>
        <Field label="Change type" className="field full">{attributes=><select {...attributes} value={kind}
          onChange={event=>{setKind(event.target.value);setPreview(null);}}>{Object.entries(labels).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select>}</Field>
        {['placement','mentor'].includes(kind)&&<Choice label="Student" name="studentId" endpoint="/admin/lookup/student"/>}
        {['placement','advisor'].includes(kind)&&<Choice label="Class folder" name="classId" endpoint="/admin/lookup/class" initial={search.get('classId')}/>}
        {['placement','mentor'].includes(kind)&&<Choice label="Mentor group" name="groupId" endpoint="/admin/lookup/group" required={kind==='mentor'}/>}
        {kind==='hod'&&<Choice label="Department" name="departmentId" endpoint="/admin/lookup/department"/>}
        {['advisor','hod'].includes(kind)&&<Choice label="Staff member" name="facultyId" endpoint="/admin/lookup/staff"/>}
        <div className="form-actions full"><button className="btn primary" disabled={review.busy}>Review change</button></div>
      </form>
      {preview&&<div className="stack-form mt-4"><p>{preview.affected} pending applications are affected. Saved reviewers and prior decisions are retained.</p>
        <DataTable title="Affected applications" rows={preview.requests} columns={[{key:'id',label:'Application'},{key:'status',label:'Status',render:row=><Status value={row.status}/>}]}/>
        <div className="form-actions"><button className="btn" onClick={()=>setPreview(null)}>Cancel</button>
          <button className="btn primary" disabled={changes.busy} onClick={()=>changes.save(`/assignments/${kind}/confirm`,{ stamp:preview.stamp },null)}>Confirm change</button></div></div>}
    </BentoCard>
    <BentoCard className="panel"><h2>Resolve a pending reviewer assignment</h2>
      <form className="filter-form" onSubmit={event=>{event.preventDefault();setRequested(rerouteId);}}>
        <Field label="Application ID" required>{attributes=><input {...attributes} type="number" min="1" value={rerouteId} onChange={event=>setRerouteId(event.target.value)} />}</Field>
        <button className="btn">Look up application</button>
      </form>
      {previewReroute.pending?<Skeleton/>:previewReroute.data&&(previewReroute.data.after&&previewReroute.data.after!==previewReroute.data.before
        ?<form className="stack-form" onSubmit={event=>rerouting.save(`/reroute/${requested}`,{ ...formValues(event),stamp:previewReroute.data.stamp },null)}>
          <p>Proposed replacement <strong>{previewReroute.data.replacementName}</strong></p><Input label="Reason" name="reason" max={45}/>
          <div className="form-actions"><button className="btn primary" disabled={rerouting.busy}>Confirm reviewer change</button></div></form>
        :<Empty title="No eligible replacement for this application" />)}
    </BentoCard>
  </>;
}

export function AdminStudent() {
  const { id }=useParams();
  const result=useResource('/admin/students/'+id);
  return result.pending?<Skeleton/>:result.error?<Notice error={result.error}/>:<>
    <PageHeader title={result.data.profile.name} description={result.data.profile.registration_number}/>
    <BentoCard className="panel"><h2>Class enrollment history</h2><DataTable title="Class enrollment history" rows={result.data.classes}
      columns={[{key:'class_name',label:'Class'},{key:'code',label:'Department'},{key:'year_name',label:'Academic year'},
        {key:'starts_on',label:'Start',render:row=>calendarDate(row.starts_on)},{key:'ends_on',label:'End',render:row=>calendarDate(row.ends_on)}]}/></BentoCard>
    <BentoCard className="panel"><h2>Semester records</h2><DataTable title="Semester records" rows={result.data.terms}
      columns={[{key:'name',label:'Semester',render:row=><Link to={'/admin/semesters/'+row.id}>{row.name}</Link>},{key:'starts_on',label:'From',render:row=>calendarDate(row.starts_on)},
        {key:'download_enabled',label:'Student downloads',render:row=><Status value={row.download_enabled?'enabled':'disabled'}/>} ]}/></BentoCard>
  </>;
}

export function AdminSemester() {
  const { id } = useParams();
  const result = useResource('/admin/semesters/' + id);
  return result.pending ? <Skeleton /> : result.error ? <Notice error={result.error} /> : <RecordPanel record={result.data} />;
}
