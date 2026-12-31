import { useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { Bell, CalendarCheck, ClipboardList, CreditCard, FolderClosed, GraduationCap, House, LogOut, Menu,
  Moon, PanelLeftClose, PenLine, Settings, Shield, Sun, UserRound, UsersRound } from 'lucide-react';
import { useResource } from '../api.js';
import { useSession } from '../session.jsx';
import { Breadcrumbs, Dialog, Notice, Skeleton } from './ui.jsx';
import logo from '../../../jsrec_form/static/images/college-logo.svg';

export const portals = {
  student: { title: 'Student', icon: GraduationCap, caption: 'Leave, On-Duty and semester records' },
  faculty: { title: 'Faculty', icon: UsersRound, caption: 'Classes, mentees and approval queues' },
  hod: { title: 'HOD', icon: ClipboardList, caption: 'Department records and final approvals' },
  admin: { title: 'Administrator', icon: Shield, caption: 'Academic records, accounts and setup' },
};

export function CollegeHeader() {
  const [dark, setDark] = useState(() => localStorage.getItem('jsrec-v2-theme') === 'dark');
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    localStorage.setItem('jsrec-v2-theme', dark ? 'dark' : 'light');
  }, [dark]);
  return <header className="college-header">
    <a href="#main-content" className="skip-link">Skip to content</a>
    <div className="college-inner">
      <Link to="/" className="college-brand">
        <span className="college-logo"><img src={logo} alt="" width="44" height="44" /></span>
        <span><strong>JAI SHRIRAM ENGINEERING COLLEGE</strong><small>Digital Leave &amp; On-Duty Management System</small></span>
      </Link>
      <button className="theme-toggle" aria-label={dark ? 'Use light theme' : 'Use dark theme'} onClick={() => setDark(!dark)}>
        {dark ? <Sun size={19} /> : <Moon size={19} />}
      </button>
    </div>
  </header>;
}

function portalLinks(actor) {
  const overview = ['Overview', '', House];
  switch (actor.role) {
    case 'admin':
      return [overview, ['Institution folders', '/explorer', FolderClosed], ['Accounts', '/accounts', UsersRound],
        ['Invitations', '/invitations', CalendarCheck], ['Settings', '/settings', Settings], ['Audit history', '/audit', ClipboardList]]
        .filter((link, index) => index === 0 || actor.scopes?.includes(['academic','accounts','invitations','settings','audit'][index - 1]));
    case 'student':
      return [overview, ['Applications', '/applications', ClipboardList], ['Fines & payments', '/payments', CreditCard],
        ['Semester records', '/semesters', FolderClosed]];
    case 'faculty':
      return [overview,
        ...(actor.departmentCode||actor.facultyRoles?.advisor?[['My Class','/classes',FolderClosed]]:[]),
        ...(actor.facultyRoles?.mentor?[['My Mentees','/groups',UsersRound]]:[]),
        ...(actor.facultyRoles?.advisor||actor.facultyRoles?.mentor?[['Pending applications','/reviews',ClipboardList]]:[]),
        ...(actor.facultyRoles?.advisor?[['Fine verification','/payments',CreditCard]]:[]),
        ['Semester records','/records',CalendarCheck],['Signature settings','/signature',PenLine]];
    case 'hod':
      return [overview, ...(actor.currentHod ? [['Department classes', '/classes', FolderClosed], ['Department students', '/students', UsersRound],
        ['Department faculty','/faculty',GraduationCap],['Unassigned reviews','/unassigned',CalendarCheck]] : []),
        ['Final approvals', '/reviews/hod', ClipboardList], ['Signature settings', '/signature', PenLine]];
    default: return [overview];
  }
}

function Navigation({ actor, close, collapsed }) {
  const links = [...portalLinks(actor), ['Notifications', '/notifications', Bell], ['Profile', '/profile', UserRound]];
  return <nav className={`workspace-nav ${collapsed ? 'compact' : ''}`} aria-label={portals[actor.role].title + ' navigation'}>
    {links.map(([label, path, Icon]) => <NavLink key={path} end={!path} aria-label={label} title={collapsed ? label : undefined}
      to={`/${actor.role}${path}`} onClick={close}><Icon size={19} aria-hidden="true" /><span>{label}</span></NavLink>)}
  </nav>;
}

export function AppShell() {
  const { actor, logout } = useSession();
  const location = useLocation();
  const navigate = useNavigate();
  const [drawer, setDrawer] = useState(false);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('jsrec-v2-sidebar') === 'compact');
  const [error, setError] = useState(null);
  const capabilities = useResource(actor.role === 'faculty' ? '/faculty/capabilities' : null, location.key);
  const viewer = { ...actor, facultyRoles: capabilities.data };
  const [poll,setPoll] = useState(0);
  const summary = useResource(actor.setupRequired ? null : '/notifications/summary', location.key, poll);
  useEffect(() => {
    if (summary.data?.pollSeconds !== undefined) setPoll(summary.data.pollSeconds);
  }, [summary.data?.pollSeconds]);
  const home = '/' + actor.role;
  const name = portals[actor.role].title;
  async function signOut() {
    try { await logout(); navigate('/login/' + actor.role, { replace: true }); }
    catch (failure) { setError(failure); }
  }
  function toggle() {
    localStorage.setItem('jsrec-v2-sidebar', collapsed ? 'expanded' : 'compact');
    setCollapsed(!collapsed);
  }
  const first = location.pathname.slice(home.length).split('/').filter(Boolean)[0];
  const label = portalLinks(viewer).find(item => item[1] === '/' + first)?.[0]
    ?? { profile: 'Profile', notifications: 'Notifications' }[first];
  return <div className={`workspace ${collapsed ? 'workspace-compact' : ''}`}>
    <aside className="workspace-sidebar">
      <div className="workspace-brand"><span className="workspace-mark">J</span><div><strong>{name} portal</strong><small>JSREC-FORM</small></div></div>
      <Navigation actor={viewer} collapsed={collapsed} />
      <button className="nav-logout" onClick={signOut} aria-label="Sign out"><LogOut size={19} /><span>Sign out</span></button>
    </aside>
    <div className="workspace-main">
      <div className="topbar">
        <div className="topbar-start">
          <button className="icon-button mobile-only" aria-label="Open navigation" onClick={() => setDrawer(true)}><Menu /></button>
          <button className="icon-button desktop-only" aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-expanded={!collapsed} onClick={toggle}><PanelLeftClose size={19} /></button>
          <Breadcrumbs items={label ? [{ to: home, label: name + ' portal' }, { label }] : [{ label: name + ' portal' }]} />
        </div>
        <div className="topbar-actions">
          <Link className="icon-button notice-action" to={home + '/notifications'} aria-label={`Notifications${summary.data?.unread ? `, ${summary.data.unread} unread` : ''}`}>
            <Bell size={20} />{summary.data?.unread > 0 && <span className="unread-dot" />}
          </Link>
          <Link className="profile-chip" to={home + '/profile'} aria-label={`Profile for ${actor.name}`}>
            <UserRound size={18} aria-hidden="true" /><span>{actor.name}</span>
          </Link>
        </div>
      </div>
      <main className="content" id="main-content"><Notice error={error} /><Outlet /></main>
    </div>
    <Dialog open={drawer} onClose={() => setDrawer(false)} title={name + ' portal'} className="nav-drawer">
      <Navigation actor={viewer} close={() => setDrawer(false)} />
      <button className="btn" onClick={signOut}><LogOut size={19} />Sign out</button>
    </Dialog>
  </div>;
}

export function Waiting() {
  return <main className="content" id="main-content"><Skeleton /></main>;
}
