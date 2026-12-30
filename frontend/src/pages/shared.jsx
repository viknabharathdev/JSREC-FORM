import { useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Bell, CalendarClock, CheckCheck, CheckCircle2, CircleDollarSign, ClipboardList, PencilLine } from 'lucide-react';
import { api, eventDate, money, useResource } from '../api.js';
import { useSession } from '../session.jsx';
import { BentoCard, BentoGrid, Empty, Field, Metric, Notice, PageHeader, Pager, Skeleton, Status, usePager, useToast } from '../components/ui.jsx';
import welcome from '../../../jsrec_form/static/images/dashboard-welcome.svg';

export function Welcome({ title, description, children }) {
  return <BentoCard as="section" className="welcome"><div>
    <span className="hero-kicker"><ClipboardList size={16} /> Academic workspace</span>
    <h1>{title}</h1>{description && <p>{description}</p>}{children}</div><img alt="" src={welcome} /></BentoCard>;
}

export function HomeWorkspace() {
  const { actor } = useSession();
  const state = useResource(actor.role === 'student' ? '/student/dashboard' : null);
  const data = state.data;
  return <>
    <Welcome title={`Welcome, ${actor.name}`} description={data?.term
      ? [data.profile.registerNumber, data.term.department_code, data.term.class_name, data.term.semester].filter(Boolean).join(' · ')
      : [actor.identifier, actor.departmentName].filter(Boolean).join(' · ')} />
    {state.pending && <Skeleton />}
    <Notice error={state.error} />
    {data && <>
      <BentoGrid>
        <Metric label="Pending requests" icon={CalendarClock} value={data.stats.pending} />
        <Metric label="Approved requests" icon={CheckCircle2} tone="green" value={data.stats.approved} />
        <Metric label="Outstanding fines" icon={CircleDollarSign} tone="amber" value={money(data.fines.outstanding)} />
        <Metric label="Remaining semester allowance" icon={ClipboardList} tone="violet" value={typeof data.remaining === 'number'
          ? data.remaining : Object.values(data.remaining).join(' / ')} detail={typeof data.remaining === 'object' ? 'Leave / On-Duty' : undefined} />
      </BentoGrid>
      <BentoCard className="panel"><h2>Recent applications</h2>
        {data.recent.length ? <ul className="record-list">{data.recent.map(item => <li key={item.id}>
          <Link className="inline-link" to={`/student/applications/${item.id}`}>Application #{item.id}</Link>
          <span>{item.kind === 'leave' ? 'Leave' : 'On-Duty'} · {eventDate(item.submitted_at)}</span><Status value={item.status} />
        </li>)}</ul> : <Empty title="No applications yet" />}
      </BentoCard>
    </>}
  </>;
}

const notificationLabels = {
  application_received: 'An application is ready for your review.',
  stage_approved: 'Your application cleared an approval stage.',
  application_approved: 'Your application received final approval.',
  application_rejected: 'Your application was rejected.',
  fine_assigned: 'A fine was assigned to your application.',
  payment_recorded: 'A payment is awaiting your verification.',
  payment_verified: 'Your payment was verified.',
  payment_rejected: 'Your payment declaration was rejected.',
  pdf_enabled: 'Download access was enabled for a semester record.',
  pdf_disabled: 'Download access was revoked for a semester record.',
  account_registered: 'Your student account is active.',
  account_activated: 'Your account was activated.',
  account_deactivated: 'Your account was deactivated.',
  password_changed: 'Your account password was changed.',
  password_recovered: 'Your account password was reset with a recovery code.',
  contact_changed: 'Your profile contact details were updated.',
};

export function Notifications() {
  const { actor } = useSession();
  const [version, refresh] = useState(0);
  const [error, setError] = useState();
  const { search, page, update } = usePager();
  const unread = search.get('unread') === '1';
  const state = useResource(`/notifications?${search}`, version);
  async function mark(path) {
    try { await api(path, { method: 'POST' }); refresh(version + 1); }
    catch (failure) { setError(failure); }
  }
  function destination(notice) {
    if (notice.kind === 'application_received') return `/${actor.role}/reviews/${notice.stage}/${notice.application_id}`;
    if (notice.kind === 'payment_recorded') return `/${actor.role}/payments/${notice.stage}`;
    if (notice.kind?.startsWith('pdf_')) return '/student/semesters';
    if (notice.application_id && actor.role === 'student') return '/student/applications/' + notice.application_id;
    return null;
  }
  return <>
    <PageHeader title="Notifications" description="Updates from your institutional workspace">
      <button className="btn" onClick={() => mark('/notifications/read-all')}><CheckCheck size={18} />Mark all read</button>
    </PageHeader>
    <Notice error={error ?? state.error} />
    <BentoCard className="panel">
      <div className="actions"><button aria-pressed={!unread} className={`btn ${unread ? '' : 'primary'}`} onClick={() => update({ unread: '' })}>All</button>
        <button aria-pressed={unread} className={`btn ${unread ? 'primary' : ''}`} onClick={() => update({ unread: 1 })}>Unread</button></div>
      {state.pending ? <Skeleton /> : state.data?.length ? <ul className="record-list">{state.data.map(notice =>
        <li key={notice.id}>
          <Bell size={19} aria-hidden="true" />
          <div><strong>{notificationLabels[notice.kind] ?? 'Your account has a new update.'}</strong>
            <p className="muted">{eventDate(notice.created_at)}</p></div>
          {destination(notice) && <Link className="btn" to={destination(notice)}>Open</Link>}
          {!notice.read_at && <button className="btn" onClick={() => mark(`/notifications/${notice.id}/read`)}>Mark read</button>}
        </li>)}</ul> : <Empty title="No notifications in this view" />}
      <Pager page={page} hasNext={state.pagination?.hasNext} onPage={value => update({ page: value })} />
    </BentoCard>
  </>;
}

export function Profile() {
  const { actor, reload } = useSession();
  const resource = useResource('/account');
  const [error, setError] = useState();
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  async function submit(event, path, method, message) {
    event.preventDefault();
    const form = event.currentTarget;
    setError(null); setBusy(true);
    try {
      await api(path, { method, body: Object.fromEntries(new FormData(form)) });
      if (method === 'POST') { form.reset(); await reload(); }
      toast(message);
    } catch (failure) { setError(failure); }
    finally { setBusy(false); }
  }
  return <>
    <PageHeader title="Profile" description={actor.name + ' · ' + actor.identifier} />
    <Notice error={error ?? resource.error} />
    <BentoCard className="panel"><h2>Contact details</h2>
      {resource.pending ? <Skeleton /> : <form className="stack-form" onSubmit={event => submit(event, '/account/contact', 'PATCH', 'Contact details saved.')}>
        <Field label="Phone number" hint="Optional institutional contact number." error={error?.fields.phone}>{attributes =>
          <input {...attributes} name="phone" type="tel" autoComplete="tel" maxLength={32} defaultValue={resource.data?.phone} />}</Field>
        <div className="form-actions"><button className="btn primary" disabled={busy}>Save contact details</button></div>
      </form>}
    </BentoCard>
    <BentoCard className="panel"><h2>Change password</h2>
      <form className="form-grid" onSubmit={event => submit(event, '/account/password', 'POST', 'Password changed.')}>
        <Field label="Current password" className="field full" required>{attributes =>
          <input {...attributes} name="current" type="password" autoComplete="current-password" maxLength={256} />}</Field>
        {[['password', 'New password'], ['confirmation', 'Confirm new password']].map(([name, label]) =>
          <Field key={name} label={label} error={error?.fields[name]} required>{attributes =>
            <input {...attributes} name={name} type="password" autoComplete="new-password" minLength={12} maxLength={256} />}</Field>)}
        <div className="form-actions full"><button className="btn primary" disabled={busy}><PencilLine size={17} />Save password</button></div>
      </form>
    </BentoCard>
  </>;
}

export function MissingWorkspacePage() {
  const { actor } = useSession();
  const location = useLocation();
  return <BentoCard className="panel">
    <Empty title="Page unavailable"><Link className="inline-link" to={actor ? '/' + actor.role : '/'} state={{ from: location.pathname }}>Return to your portal</Link></Empty>
  </BentoCard>;
}
