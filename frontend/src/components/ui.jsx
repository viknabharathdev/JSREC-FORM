import { Component, createContext, useContext, useEffect, useId, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AlertCircle, ArrowLeft, ArrowRight, CheckCircle2, ChevronRight, Folder, Inbox, Search, X } from 'lucide-react';

export function BentoGrid({ as: Tag = 'div', className = '', ...props }) {
  return <Tag className={'bento-grid ' + className} {...props} />;
}

export function BentoCard({ as: Tag = 'article', className = '', ...props }) {
  return <Tag className={'bento-card ' + className} {...props} />;
}

export function Breadcrumbs({ items }) {
  return <nav aria-label="Breadcrumb" className="breadcrumbs">{items.map(({ to, label }, index) =>
    <span key={to ?? label}>{index > 0 && <ChevronRight aria-hidden="true" size={15} />}
      {to ? <Link to={to}>{label}</Link> : <span aria-current="page">{label}</span>}</span>)}</nav>;
}

export function PageHeader({ title, description, children }) {
  return <header className="page-heading"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>
    {children && <div className="actions">{children}</div>}</header>;
}

export function Metric({ icon: Icon, label, value, tone = 'indigo', detail }) {
  return <BentoCard className="metric"><span className={`icon-box tone-${tone}`}><Icon size={20} aria-hidden="true" /></span>
    <span className="metric-value">{value}</span><strong>{label}</strong>{detail && <small>{detail}</small>}</BentoCard>;
}

export function FolderCard({ to, title, subtitle, detail, children }) {
  return <BentoCard className="folder-card"><Link to={to} className="folder-link">
    <span className="icon-box tone-indigo"><Folder size={26} aria-hidden="true" /></span>
    <span><strong>{title}</strong>{subtitle && <small>{subtitle}</small>}</span>
    {detail && <span className="folder-detail">{detail}</span>}
  </Link>{children}</BentoCard>;
}

const statusLabels = {
  pending_mentor: 'Awaiting mentor', pending_advisor: 'Awaiting class advisor', pending_hod: 'Awaiting HOD',
  approved: 'Approved', rejected: 'Rejected', outstanding: 'Payment due', pending_verification: 'Awaiting verification',
  verified: 'Verified', active: 'Active', inactive: 'Inactive', disabled: 'Disabled', enabled: 'Enabled', archived: 'Archived',
};
export const statusLabel = value => statusLabels[value] ?? value?.replaceAll('_', ' ').replace(/^./, char => char.toUpperCase());

export function Status({ value }) {
  const tone = ['approved', 'verified', 'enabled', 'active'].includes(value) ? 'green'
    : ['rejected', 'inactive', 'outstanding'].includes(value) ? 'red' : value?.startsWith('pending') ? 'amber' : 'slate';
  return <span className={`status tone-${tone}`}><span aria-hidden="true" />{statusLabel(value)}</span>;
}

export function Notice({ error, children, positive = false }) {
  const message = error?.message ?? error ?? children;
  if (!message) return null;
  const Icon = positive ? CheckCircle2 : AlertCircle;
  return <p className={`notice ${positive ? 'tone-green' : 'tone-red'}`} role={positive ? 'status' : 'alert'}>
    <Icon aria-hidden="true" size={19} />{message}</p>;
}

export function Field({ label, error, hint, required, children, id, ...props }) {
  const unique = useId();
  const input = id ?? unique;
  const description = [hint ? input + '-hint' : '', error ? input + '-error' : ''].filter(Boolean).join(' ') || undefined;
  const attributes = { id: input, required, 'aria-describedby': description, 'aria-invalid': error ? true : undefined };
  return <div className="field" {...props}>
    <label htmlFor={input}>{label}{required && <span aria-hidden="true"> *</span>}</label>
    {children(attributes)}
    {hint && <small id={input + '-hint'}>{hint}</small>}
    {error && <small className="field-error" id={input + '-error'}>{error}</small>}
  </div>;
}

export function Empty({ title = 'Nothing to show yet', children }) {
  return <div className="empty"><Inbox size={28} aria-hidden="true" /><strong>{title}</strong>{children && <p>{children}</p>}</div>;
}

export function Skeleton({ label = 'Loading' }) {
  return <div className="skeleton" role="status" aria-label={label}><span /><span /><span /></div>;
}

export function DataTable({ title, columns, rows, empty = 'No records match this view.' }) {
  return rows.length ? <div className="table-scroll" tabIndex={0} role="region" aria-label={title}>
    <table><caption className="sr-only">{title}</caption><thead><tr>{columns.map(column =>
      <th key={column.key} scope="col">{column.label}</th>)}</tr></thead>
      <tbody>{rows.map(row => <tr key={row.id}>{columns.map(column =>
        <td key={column.key}>{column.render ? column.render(row) : row[column.key] ?? '—'}</td>)}</tr>)}</tbody></table>
  </div> : <Empty title={empty} />;
}

export function usePager() {
  const [search, setSearch] = useSearchParams();
  return {
    search, page: Math.max(1, Number(search.get('page')) || 1),
    update(values) {
      const next = new URLSearchParams(search);
      for (const [key, value] of Object.entries(values)) {
        if (value) next.set(key, value);
        else next.delete(key);
      }
      if (!Object.hasOwn(values, 'page')) next.delete('page');
      setSearch(next);
    },
  };
}

export function Pager({ page = 1, hasNext = false, onPage }) {
  if (page === 1 && !hasNext) return null;
  return <nav aria-label="Pagination" className="pager">
    <button className="btn" disabled={page <= 1} onClick={() => onPage(page - 1)}><ArrowLeft size={16} />Previous</button>
    <span>Page {page}</span>
    <button className="btn" disabled={!hasNext} onClick={() => onPage(page + 1)}>Next<ArrowRight size={16} /></button>
  </nav>;
}

export function SearchForm({ initial = '', label = 'Search records', onSearch, children }) {
  return <form className="filter-form" onSubmit={event => {
    event.preventDefault();
    onSearch(Object.fromEntries(new FormData(event.currentTarget)));
  }}>
    <Field label={label}>{attributes => <input {...attributes} type="search" name="q" defaultValue={initial} maxLength={160} />}</Field>
    {children}
    <button type="submit" className="btn"><Search size={17} aria-hidden="true" />Search</button>
  </form>;
}

export function Dialog({ open, onClose, title, className = '', children }) {
  const ref = useRef(null);
  const label = useId();
  useEffect(() => {
    const dialog = ref.current;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);
  return <dialog ref={ref} className={`dialog ${className}`} aria-labelledby={label}
    onCancel={event => { event.preventDefault(); onClose(); }}>
    <header><h2 id={label}>{title}</h2><button className="icon-button" type="button" onClick={onClose} aria-label="Close dialog"><X /></button></header>
    {children}
  </dialog>;
}

const ToastContext = createContext(null);
export function Toasts({ children }) {
  const [toast, show] = useState('');
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => show(''), 5000);
    return () => clearTimeout(timer);
  }, [toast]);
  return <ToastContext.Provider value={show}>{children}
    {toast && <aside className="toast" role="status"><CheckCircle2 size={20} />{toast}
      <button className="icon-button" aria-label="Dismiss message" onClick={() => show('')}><X size={18} /></button></aside>}
  </ToastContext.Provider>;
}
export const useToast = () => useContext(ToastContext);

export class Boundary extends Component {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <main className="content"><Notice>Something interrupted this page.</Notice>
      <a href="/" className="btn">Return to the portal</a></main> : this.props.children;
  }
}
