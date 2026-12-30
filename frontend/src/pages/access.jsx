import { useState } from 'react';
import { ArrowDownRight, ArrowLeft, ArrowRight, Eye, EyeOff, LockKeyhole, ShieldCheck } from 'lucide-react';
import { Link, Navigate, useNavigate, useParams } from 'react-router-dom';
import { motion } from 'motion/react';
import { api, useResource } from '../api.js';
import { useSession } from '../session.jsx';
import { BentoCard, BentoGrid, Empty, Field, Notice, Skeleton, useToast } from '../components/ui.jsx';
import { portals } from '../components/shell.jsx';
import campus from '../assets/campus-placeholder.webp';

const headings = {
  student: 'Sign in with your college register number.',
  faculty: 'Sign in with your authorized staff code.',
  hod: 'Sign in with your department’s authorized HOD account.',
  admin: 'Sign in with your institutional administrator ID.',
};

const homeFor = actor => actor.setupRequired ? '/staff/department' : '/' + actor.role;
const idLabel = role => role === 'student' ? 'Register number' : role === 'admin' ? 'Administrator ID' : 'Staff code';

export function Home() {
  const { actor } = useSession();
  return <main className="entry-page" id="main-content">
    <section className="entry-hero">
      <div className="entry-copy">
        <span className="hero-kicker"><ShieldCheck size={17} /> Institutional access</span>
        <h1>College services,<br />in one place.</h1>
        <p>Submit Leave and On-Duty requests, review approvals, and access semester records.</p>
        {actor ? <Link className="btn primary" to={homeFor(actor)}>Open my workspace<ArrowRight size={18} /></Link>
          : <a className="btn primary" href="#portals">Choose your portal<ArrowDownRight size={18} /></a>}
      </div>
      <figure className="entry-photo"><img src={campus} alt="" fetchPriority="high" /><figcaption>Illustrative campus image</figcaption></figure>
    </section>
    <section id="portals" className="entry-portals"><h2>Sign in to your portal</h2>
      <BentoGrid>{Object.entries(portals).map(([role, { title, icon: Icon, caption }]) =>
        <BentoCard key={role} as={Link} to={`/login/${role}`} className="portal-card">
          <span className={`icon-box tone-${role === 'student' ? 'indigo' : role === 'faculty' ? 'violet' : role === 'hod' ? 'cyan' : 'slate'}`}><Icon size={23} /></span>
          <strong>{title}</strong><small>{caption}</small><ArrowRight size={19} className="portal-arrow" />
        </BentoCard>)}</BentoGrid>
    </section>
  </main>;
}

function AccessLayout({ title, description, children, sideTitle = 'Academic services', role }) {
  return <main className="access-page" id="main-content">
    <section className="access-card">
      <aside className="access-cover" style={{ '--campus': `url("${campus}")` }}>
        <Link to="/" className="cover-link"><ArrowLeft size={16} />All portals</Link>
        <div><span className="hero-kicker"><ShieldCheck size={17} /> Institutional access</span>
          <h2>{sideTitle}</h2>
          <p>{role ? portals[role].caption : 'Jai Shriram Engineering College'}</p>
        </div>
        <small>Illustrative campus image</small>
      </aside>
      <motion.section className="access-form" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.2 }}>
        <Link to="/" className="mobile-back"><ArrowLeft size={16} />All portals</Link>
        {role && <nav className="login-roles" aria-label="Sign-in portal">{Object.entries(portals).map(([key, portal]) =>
          <Link key={key} to={`/login/${key}`} aria-current={role === key ? 'page' : undefined}>{portal.title}</Link>)}</nav>}
        <h1>{title}</h1><p className="form-description">{description}</p>
        {children}
      </motion.section>
    </section>
  </main>;
}

function PasswordField({ name = 'password', label = 'Password', error, hint, isNew = false, toggle = true }) {
  const [show, setShow] = useState(false);
  return <Field label={label} error={error} hint={hint} required>{attributes =>
    <div className="password-field">
      <input {...attributes} name={name} type={show ? 'text' : 'password'} minLength={isNew ? 12 : undefined}
        maxLength={256} autoComplete={isNew ? 'new-password' : 'current-password'} />
      {toggle && <button type="button" className="icon-button" aria-label={show ? 'Hide password' : 'Show password'}
        aria-pressed={show} onClick={() => setShow(!show)}>{show ? <EyeOff size={19} /> : <Eye size={19} />}</button>}
    </div>}</Field>;
}

export function LoginRoute() {
  const { role } = useParams();
  if (!Object.hasOwn(portals, role)) return <Navigate to="/" replace />;
  return <Login key={role} role={role} />;
}

function Login({ role }) {
  const { actor, login } = useSession();
  const navigate = useNavigate();
  const storeKey = 'jsrec-v2-user-' + role;
  const [remembered, setRemembered] = useState(() => localStorage.getItem(storeKey) || '');
  const [error, setError] = useState();
  const [working, setWorking] = useState(false);
  if (actor?.role === role) return <Navigate to={homeFor(actor)} replace />;

  async function submit(event) {
    event.preventDefault();
    const inputs = new FormData(event.currentTarget);
    const identifier = remembered || inputs.get('identifier');
    setWorking(true);
    setError(null);
    try {
      const profile = await login(role, { identifier, password: inputs.get('password') });
      if (inputs.get('remember')) localStorage.setItem(storeKey, profile.identifier);
      else localStorage.removeItem(storeKey);
      navigate(homeFor(profile), { replace: true });
    } catch (failure) { setError(failure); }
    finally { setWorking(false); }
  }

  return <AccessLayout title={portals[role].title + ' sign in'} description={headings[role]} role={role}
    sideTitle={role === 'admin' ? 'Institution administration' : portals[role].title + ' workspace'}>
    <Notice error={error} />
    <form className="stack-form" onSubmit={submit}>
      {remembered ? <div className="remembered"><UserAccount label={remembered} />
        <button className="text-button" type="button" onClick={() => {
          localStorage.removeItem(storeKey); setRemembered('');
        }}>Switch or forget account</button></div>
        : <Field label={idLabel(role)} error={error?.fields.identifier} required>{attributes =>
          <input {...attributes} id={attributes.id} name="identifier" maxLength={48} autoComplete="username"
            autoCapitalize="characters" spellCheck={false} />}</Field>}
      <PasswordField error={error?.fields.password} />
      <label className="checkbox"><input type="checkbox" name="remember" defaultChecked={Boolean(remembered)} />Remember my User ID on this device</label>
      <button className="btn primary wide" disabled={working}>{working ? 'Signing in…' : 'Sign in'}<ArrowRight size={18} /></button>
    </form>
    <div className="login-assistance">{role === 'student' && <Link to="/activate">First-time activation</Link>}
      <Link to="/recover">Account assistance</Link></div>
  </AccessLayout>;
}

function UserAccount({ label }) {
  return <span className="remembered-label"><LockKeyhole size={19} /><strong>{label}</strong></span>;
}

export function Activation() {
  const [profile, setProfile] = useState();
  const [error, setError] = useState();
  const [pending, setPending] = useState(false);
  const navigate = useNavigate();
  const toast = useToast();
  async function submit(event) {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(event.currentTarget));
    setError(null); setPending(true);
    try {
      const { data } = await api(profile ? '/auth/activate' : '/auth/activate/verify', { method: 'POST', body });
      if (profile) { toast('Your account is active. Sign in to continue.'); navigate('/login/student'); }
      else setProfile(data);
    } catch (failure) { setError(failure); }
    finally { setPending(false); }
  }
  return <AccessLayout title="First-time activation" description={profile
    ? 'Check your verified roster details and create a password.'
    : 'Use the invitation and college email provided by the college office.'}>
    <Notice error={error} />
    <form key={Boolean(profile)} className="stack-form" onSubmit={submit}>
      {!profile ? <>
        <Field label="College email" error={error?.fields.email} required>{attributes =>
          <input {...attributes} name="email" type="email" autoComplete="email" maxLength={254} />}</Field>
        <Field label="Invitation code" error={error?.fields.invitation} required>{attributes =>
          <input {...attributes} name="invitation" maxLength={43} autoComplete="off" spellCheck={false} />}</Field>
      </> : <>
        <dl className="verified-profile">
          {Object.entries({ Name: profile.name, 'Register number': profile.registration_number, Class: profile.class_name,
            'Academic year': profile.academic_year }).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}
        </dl>
        {[['departmentId','Department','department_id','department'],['yearLevelId','Year of study','year_level_id','year_level'],
          ['sectionId','Section','section_id','section']].map(([name,label,key,text])=><Field key={name} label={label} required>{attributes=>
          <select {...attributes} name={name} defaultValue=""><option value="">Select {label.toLowerCase()}</option>
            <option value={profile[key]}>{profile[text]}</option></select>}</Field>)}
        <PasswordField isNew hint="Use at least 12 characters." error={error?.fields.password} />
        <PasswordField isNew name="confirmation" label="Confirm password" toggle={false} error={error?.fields.confirmation} />
      </>}
      <div className="form-actions"><Link to="/login/student" className="btn">Cancel</Link>
        <button className="btn primary" disabled={pending}>{profile ? 'Activate account' : 'Verify invitation'}</button></div>
    </form>
  </AccessLayout>;
}

export function Recovery() {
  const [error, setError] = useState();
  const [pending, setPending] = useState(false);
  const navigate = useNavigate();
  const toast = useToast();
  async function submit(event) {
    event.preventDefault();
    setError(null); setPending(true);
    try {
      const { data } = await api('/auth/recover', { method: 'POST', body: Object.fromEntries(new FormData(event.currentTarget)) });
      toast('Password updated. Sign in with your new password.'); navigate('/login/' + data.role);
    } catch (failure) { setError(failure); }
    finally { setPending(false); }
  }
  return <AccessLayout title="Recover your account" description="Contact the college office to obtain a single-use recovery code.">
    <Notice error={error} />
    <form className="stack-form" onSubmit={submit}>
      <Field label="Account identifier" error={error?.fields.identifier} required>{attributes =>
        <input {...attributes} name="identifier" maxLength={48} autoComplete="username" />}</Field>
      <Field label="Recovery code" error={error?.fields.code} required>{attributes =>
        <input {...attributes} name="code" maxLength={43} autoComplete="off" spellCheck={false} />}</Field>
      <PasswordField isNew hint="Use at least 12 characters." error={error?.fields.password} />
      <PasswordField isNew name="confirmation" label="Confirm password" toggle={false} error={error?.fields.confirmation} />
      <div className="form-actions"><Link to="/" className="btn">Cancel</Link><button className="btn primary" disabled={pending}>Reset password</button></div>
    </form>
  </AccessLayout>;
}

export function StaffSetup() {
  const session = useSession();
  const [version, refresh] = useState(0);
  const setup = useResource(session.actor?.setupRequired ? '/auth/department' : null, version);
  const [error, setError] = useState();
  const [pending, setPending] = useState(false);
  if (session.pending || setup.pending) return <main className="content" id="main-content"><Skeleton /></main>;
  if (!session.actor) return <Navigate to="/" replace />;
  if (!session.actor.setupRequired) return <Navigate to={homeFor(session.actor)} replace />;
  async function submit(event) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    setPending(true); setError(null);
    try {
      await api('/auth/department', { method: 'POST', body: { departmentId: values.get('department'), confirmed: true } });
      await session.reload();
      refresh(version + 1);
    } catch (failure) { setError(failure); }
    finally { setPending(false); }
  }
  const signOut = async () => {
    try { await session.logout(); } catch (failure) { setError(failure); }
  };
  return <AccessLayout title="Confirm your department" description={setup.data?.assigned
    ? 'Confirm the department assigned to your institutional account.'
    : 'Request department access from the college administrator.'}>
    <Notice error={error ?? setup.error} />
    {setup.data?.requested && !setup.data.assigned ? <Empty title="Department request pending">The college administrator reviews department access requests.</Empty>
      : setup.data && <form className="stack-form" onSubmit={submit}>
        <Field label="Department" required>{attributes => <select {...attributes} name="department" defaultValue={setup.data.assigned ?? ''}>
          <option value="">Choose department</option>
          {setup.data.choices.map(item => <option key={item.id} value={item.id}>{item.code} · {item.name}</option>)}
        </select>}</Field>
        <button className="btn primary" disabled={pending}>{setup.data.assigned ? 'Confirm department' : 'Request access'}</button>
      </form>}
    <button type="button" className="text-button" onClick={signOut}>Sign out</button>
  </AccessLayout>;
}
