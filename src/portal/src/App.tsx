import { startTransition, useDeferredValue, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { ArrowDownToLine, ArrowLeft, ArrowRight, Check, ChevronRight, ClipboardCheck, FileText, FlaskConical, FolderInput, Inbox, LoaderCircle, LockKeyhole, LogIn, LogOut, RefreshCw, Search, Send, ShieldCheck, TriangleAlert, Upload, X } from 'lucide-react';
import { ApiError, command, date, download, json, label, segment, setCsrf, useResource } from './api';
import type { ActionReview, Bundle, Case, Citation, Document, Health, Listing, Message, Recommendation, Run, Service, Session } from './types';

function IconButton({ title, children, ...props }: { title: string; children: ReactNode } & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button type="button" className="icon-button" title={title} aria-label={title} {...props}>{children}</button>;
}

function Status({ value }: { value: string }) {
  const tone = /failed|reject|quarantine/.test(value) ? 'danger' : /ready|complete|reviewed|approve/.test(value) ? 'good' : /review|waiting|superseded/.test(value) ? 'warn' : 'neutral';
  return <span className={`status ${tone}`}><span className="status-dot" />{label(value)}</span>;
}

function Notice({ error, children }: { error?: Error | null; children?: ReactNode }) {
  if (!error && !children) return null;
  return <div className={`notice ${error ? 'error' : ''}`} role={error ? 'alert' : 'status'}>
    {error ? <TriangleAlert size={18} /> : <Check size={18} />}
    <div>{error?.message || children}{error instanceof ApiError && error.loginUrl && <a className="inline-link" href={error.loginUrl}>Sign in</a>}
      {error instanceof ApiError && [409, 412].includes(error.status) && <span className="subtle">Reload the current revision before submitting again.</span>}</div>
  </div>;
}

function Busy() { return <div className="empty compact" role="status"><LoaderCircle className="spinning" size={22} />Loading</div>; }

function Empty({ title, children, icon = <Inbox size={32} /> }: { title: string; children?: ReactNode; icon?: ReactNode }) {
  return <div className="empty">{icon}<h2>{title}</h2>{children && <div className="subtle">{children}</div>}</div>;
}

function Citations({ items }: { items?: Citation[] }) {
  return <div className="citations">{items?.map((citation, index) => <blockquote key={`${citation.document_id}-${index}`}>
    <p>{citation.quote}</p><cite><FileText size={13} />{citation.document_id}{citation.page ? ` / page ${citation.page}` : ''}{citation.start != null ? ` / ${citation.start}:${citation.end}` : ''}</cite>
  </blockquote>)}</div>;
}

function JsonDetails({ title, data }: { title: string; data: unknown }) {
  return <details className="raw-details"><summary>{title}</summary><pre>{JSON.stringify(data, null, 2)}</pre></details>;
}

function DownloadButton({ path, filename, children }: { path: string; filename: string; children: ReactNode }) {
  const [error, setError] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  return <div className="download-control"><button type="button" className="button secondary" disabled={busy} onClick={async () => {
    setBusy(true); setError(null);
    try { await download(path, filename); } catch (cause) { setError(cause as Error); } finally { setBusy(false); }
  }}>{busy ? <LoaderCircle size={16} className="spinning" /> : <ArrowDownToLine size={16} />}{children}</button><Notice error={error} /></div>;
}

function useOperation() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [message, setMessage] = useState('');
  return { busy, error, message, async run(operation: () => Promise<unknown>, success: string, after?: () => void) {
    if (busy) return;
    setBusy(true); setError(null); setMessage('');
    try { await operation(); setMessage(success); after?.(); } catch (cause) { setError(cause as Error); } finally { setBusy(false); }
  } };
}

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [view, setView] = useState<'fnol' | 'claims'>(location.pathname.startsWith('/claims') ? 'claims' : 'fnol');
  useEffect(() => {
    void json<Session>('/api/session').then(value => {
      setCsrf(value.csrf); setSession(value);
      if (!value.services.fnol.enabled && value.services.claims.enabled) setView('claims');
    }).catch(setError);
    const navigate = () => setView(location.pathname.startsWith('/claims') ? 'claims' : 'fnol');
    addEventListener('popstate', navigate);
    return () => removeEventListener('popstate', navigate);
  }, []);
  const changeView = (next: 'fnol' | 'claims') => {
    history.pushState(null, '', `/${next}`); startTransition(() => setView(next));
  };
  const logout = async () => {
    try { const result = await json<{ redirect: string }>(session!.logoutUrl, { method: 'POST' }); location.assign(result.redirect); }
    catch (cause) { setError(cause as Error); }
  };
  return <div className="app-shell">
    <aside className="navigation">
      <a className="brand" href="/" aria-label="Claims Desk home"><div className="brand-mark"><ShieldCheck size={25} /></div><div>Claims Desk<small>OPERATIONS</small></div></a>
      <div className="nav-label">WORKSPACE</div>
      <nav aria-label="Workflows">
        <button className={view === 'fnol' ? 'nav-item active' : 'nav-item'} onClick={() => changeView('fnol')}><FolderInput size={19} /><span>Notification intake</span><ChevronRight size={15} /></button>
        <button className={view === 'claims' ? 'nav-item active' : 'nav-item'} onClick={() => changeView('claims')}><ClipboardCheck size={19} /><span>Claim assessments</span><ChevronRight size={15} /></button>
      </nav>
      <div className="nav-footer"><ShieldCheck size={17} /><span>Human review</span><span className="nav-dot" /></div>
    </aside>
    <div className="workspace">
      <header className="topbar"><div className="breadcrumb">Workspace<ChevronRight size={14} /><strong>{view === 'fnol' ? 'Notification intake' : 'Claim assessments'}</strong></div>
        <div className="session-info">{session?.mode === 'local' && <span className="environment"><FlaskConical size={13} />Synthetic</span>}
          {session?.reviewer && <><span className="reviewer-name">{session.reviewer.name}</span>{session.mode === 'oidc' && <IconButton title="Sign out" onClick={() => void logout()}><LogOut size={18} /></IconButton>}</>}</div>
      </header>
      <main id="main-content"><Notice error={error} />{!session && !error ? <Busy /> : session && !session.authenticated ? <Access session={session} />
        : session && <WorkflowAccess session={session} service={view}>{view === 'fnol' ? <Fnol /> : <Claims session={session} />}</WorkflowAccess>}</main>
      <footer className="page-footer"><span>CLAIMS DESK</span><span>{session?.mode === 'local' ? 'Synthetic workspace' : 'Review workspace'}</span></footer>
    </div>
  </div>;
}

function Access({ session }: { session: Session }) {
  return <Empty icon={<LockKeyhole size={32} />} title={session.mode === 'locked' ? 'Access not configured' : 'Sign in to your workspace'}>
    {session.mode === 'locked' ? <p>Authentication approval pending.</p> : <a className="button" href={session.loginUrl}><LogIn size={17} />Sign in</a>}
    {new URLSearchParams(location.search).has('auth_error') && <p className="error-text" role="alert">Sign-in could not be completed.</p>}
  </Empty>;
}

function WorkflowAccess({ session, service, children }: { session: Session; service: Service; children: ReactNode }) {
  const target = session.services[service];
  if (!target.enabled) return <Empty title={service === 'fnol' ? 'Intake is not connected' : 'Assessments are not connected'} icon={<LockKeyhole size={30} />} />;
  if (!target.authenticated) return <Empty title="Sign in for this workflow" icon={<LogIn size={30} />}><a href={`${target.loginUrl}&returnTo=/${service}`} className="button"><LogIn size={16} />Continue</a></Empty>;
  return children;
}

function Fnol() {
  const [revision, setRevision] = useState(0);
  const [cursor, setCursor] = useState('');
  const [cursors, setCursors] = useState<string[]>([]);
  const [status, setStatus] = useState('');
  const [search, setSearch] = useState('');
  const deferredSearch = useDeferredValue(search);
  const [selected, setSelected] = useState('');
  const health = useResource<Health>('/api/fnol/health');
  const listing = useResource<Listing<Case>>(`/api/fnol/cases?limit=50&after=${segment(cursor)}${status ? `&status=${status}` : ''}`, revision, true);
  const items = listing.data?.items || [];
  const filtered = items.filter(item => `${item.id} ${item.fields.claimant_name?.value || ''} ${item.fields.policy_reference?.value || ''} ${item.case_type}`.toLowerCase().includes(deferredSearch.toLowerCase()));
  const active = selected && items.some(item => item.id === selected) ? selected : filtered[0]?.id;
  const refresh = () => setRevision(value => value + 1);
  return <>
    <div className="page-heading"><div><div className="eyebrow">FIRST NOTIFICATION OF LOSS</div><h1>Notification intake</h1><p className="page-subtitle">{items.length} notifications on this page</p></div><div className="heading-actions"><IconButton title="Refresh notifications" onClick={refresh} disabled={listing.loading}><RefreshCw size={18} className={listing.loading ? 'spinning' : ''} /></IconButton></div></div>
    <Notice error={health.error || listing.error} />
    {health.data?.synthetic_only && <FixtureUpload after={refresh} />}
    <div className="work-layout">
      <section className="worklist" aria-label="Notification worklist">
        <div className="list-tools"><label className="search-box"><Search size={16} /><input aria-label="Search notifications" placeholder="Search notifications" value={search} onChange={event => setSearch(event.target.value)} /></label>
          <select aria-label="Notification status" value={status} onChange={event => { setStatus(event.target.value); setCursor(''); setCursors([]); setSelected(''); }}><option value="">All statuses</option>{['received', 'processing', 'waiting_for_information', 'needs_review', 'ready_for_handoff', 'failed_technical'].map(value => <option key={value} value={value}>{label(value)}</option>)}</select></div>
        <div className="list-caption"><span>NOTIFICATION</span><span>REVISION</span></div>
        {listing.loading && !listing.data ? <Busy /> : !filtered.length ? <Empty title={items.length ? 'No matching notifications' : 'No notifications yet'} /> : filtered.map(item => <button key={item.id} className={`work-item ${active === item.id ? 'selected' : ''}`} onClick={() => startTransition(() => setSelected(item.id))}>
          <div className="item-top"><span className="item-title">{item.fields.claimant_name?.value || item.case_type}</span><span className="revision">v{item.version}</span></div><span className="item-description">{item.case_type} / {item.fields.vehicle_registration?.value || 'Vehicle pending'}</span><span className="mono item-id">{item.id}</span><Status value={item.status} /></button>)}
        <div className="pagination"><IconButton title="Previous notifications" disabled={!cursors.length} onClick={() => { const previous = [...cursors]; setCursor(previous.pop() || ''); setCursors(previous); setSelected(''); }}><ArrowLeft size={17} /></IconButton><span>Page {cursors.length + 1}</span><IconButton title="Next notifications" disabled={!listing.data?.next_after} onClick={() => { setCursors([...cursors, cursor]); setCursor(listing.data?.next_after || ''); setSelected(''); }}><ArrowRight size={17} /></IconButton></div>
      </section>
      <section className="detail-pane" aria-label="Notification details">{active ? <CaseDetail key={active} id={active} revision={revision} after={refresh} /> : <Empty title="Select a notification" icon={<FolderInput size={32} />} />}</section>
    </div>
  </>;
}

function FixtureUpload({ after }: { after: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [synthetic, setSynthetic] = useState(false);
  const operation = useOperation();
  const input = useRef<HTMLInputElement>(null);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!file || !synthetic || file.size > 30 * 1024 * 1024) return;
    void operation.run(async () => {
      const encoded = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result).split(',')[1]);
        reader.onerror = () => reject(new Error('The selected file could not be read.'));
        reader.readAsDataURL(file);
      });
      return command('/api/fnol/fixtures/messages', { raw_mime_base64: encoded, synthetic: true }, false);
    }, 'Notification accepted. Processing is pending.', () => { setFile(null); setSynthetic(false); if (input.current) input.current.value = ''; after(); });
  };
  return <details className="fixture-panel"><summary><Upload size={16} />Submit synthetic notification<ChevronRight size={15} /></summary><form onSubmit={submit}>
    <label className="field-label">Email fixture<input ref={input} type="file" accept=".eml" aria-label="Email fixture" onChange={event => setFile(event.target.files?.[0] || null)} required /></label>
    <label className="checkbox-row"><input type="checkbox" checked={synthetic} onChange={event => setSynthetic(event.target.checked)} required />I confirm this file contains synthetic data only</label>
    {file && file.size > 30 * 1024 * 1024 && <p className="error-text">The email exceeds 30 MiB.</p>}
    <button className="button" disabled={!file || !synthetic || operation.busy || file.size > 30 * 1024 * 1024}><Upload size={16} />Submit notification</button><Notice error={operation.error}>{operation.message}</Notice>
  </form></details>;
}

function CaseDetail({ id, revision, after }: { id: string; revision: number; after: () => void }) {
  const [tab, setTab] = useState('Overview');
  const base = `/api/fnol/cases/${segment(id)}`;
  const record = useResource<Case>(base, revision, true);
  const messages = useResource<Listing<Message>>(tab === 'Evidence' ? `${base}/messages` : null, revision);
  const documents = useResource<Listing<Document>>(tab === 'Evidence' ? `${base}/documents` : null, revision);
  const sessions = useResource<Listing<Record<string, unknown>>>(tab === 'History' ? `${base}/sessions` : null, revision);
  const events = useResource<Listing<Record<string, unknown>>>(tab === 'History' ? `${base}/events` : null, revision);
  const audit = useResource<Listing<Record<string, unknown>>>(tab === 'History' ? `${base}/audit` : null, revision);
  const current = record.data;
  if (!current) return record.error ? <Notice error={record.error} /> : <Busy />;
  return <><div className="detail-heading"><div><div className="eyebrow">{current.case_type}</div><h2>{current.fields.claimant_name?.value || 'Notification details'}</h2><p className="mono subtle break-word">{current.id}</p></div><Status value={current.status} /></div>
    <div className="metadata-strip"><div><span>Case revision</span><strong>{current.version}</strong></div><div><span>Evidence revision</span><strong>{current.evidence_version}</strong></div><div><span>Updated</span><strong>{date(current.updated_at)}</strong></div></div>
    <Notice error={record.error} />
    <div className="tabs" role="tablist" aria-label="Notification views">{['Overview', 'Evidence', 'Review', 'History'].map(value => <button role="tab" key={value} aria-selected={tab === value} onClick={() => setTab(value)}>{value}</button>)}</div>
    <div role="tabpanel" className="tab-content">
      {tab === 'Overview' && <><div className="section-title"><h3>Notification fields</h3>{current.classification && <span className="subtle">{Math.round(current.classification.confidence * 100)}% classification confidence</span>}</div><dl className="field-list">{Object.entries(current.fields).map(([name, field]) => <div key={name}><dt>{label(name)}</dt><dd>{field.value || <span className="subtle">Not established</span>}{field.confirmed_by && <span className="confirmed"><Check size={13} />Confirmed</span>}</dd></div>)}</dl>
        <h3 className="section-heading">Open issues <span className="count">{current.issues.length}</span></h3>{current.issues.length ? <ul className="issue-list">{current.issues.map((issue, index) => <li key={`${issue.code}-${index}`}><TriangleAlert size={17} /><div><strong>{label(issue.code)}</strong><p>{issue.detail}</p></div></li>)}</ul> : <p className="subtle">No open issues.</p>}
        {current.classification && <details className="raw-details"><summary>Classification evidence</summary><p>{label(current.classification.intent)}{current.classification.multiple_losses ? ' / Multiple losses indicated' : ''}</p><Citations items={current.classification.evidence} /></details>}
        <details className="raw-details"><summary>Field evidence and candidates</summary>{Object.entries(current.fields).map(([name, field]) => <section key={name}><h4>{label(name)}</h4><Citations items={field.evidence} />{field.candidates.map((candidate, index) => <div key={index}><p>{candidate.value} <span className="subtle">{Math.round(candidate.confidence * 100)}%</span></p><Citations items={candidate.evidence} /></div>)}</section>)}</details>
        {current.bundle_path && <DownloadButton path={`${base}/handoff`} filename={`${id}-handoff.json`}>Handoff bundle</DownloadButton>}</>}
      {tab === 'Evidence' && <><Notice error={messages.error || documents.error} />{messages.loading || documents.loading ? <Busy /> : <><h3>Email evidence</h3>{messages.data?.items.map(message => <article className="message-item" key={message.message_key}><div className="section-title"><h4>{message.subject || '(No subject)'}</h4><DownloadButton path={`${base}/messages/${segment(message.message_key)}/original`} filename="original.eml">Original email</DownloadButton></div><p className="subtle">{message.sender} / {date(message.received_at)}</p><pre className="email-body">{message.body}</pre></article>)}<h3 className="section-heading">Supporting documents</h3><div className="document-list">{documents.data?.items.map(document => <div className="document-item" key={document.document_id}><FileText size={23} /><div><strong>{document.filename}</strong><small>{document.content_type} / {Math.ceil(document.size / 1024)} KiB</small>{document.problem && <p className="error-text">{document.problem}</p>}</div><DownloadButton path={`${base}/documents/${segment(document.document_id)}`} filename={document.filename}>Download</DownloadButton></div>)}</div></>}</>}
      {tab === 'Review' && <CaseReview key={`${current.id}-${current.version}`} current={current} base={base} after={after} />}
      {tab === 'History' && <><Notice error={sessions.error || events.error || audit.error} /><JsonDetails title="Processing sessions" data={sessions.data?.items || []} /><JsonDetails title="Message and decision history" data={events.data?.items || []} /><JsonDetails title="Audit records" data={audit.data?.items || []} /></>}
    </div></>;
}

function CaseReview({ current, base, after }: { current: Case; base: string; after: () => void }) {
  const [corrections, setCorrections] = useState<Record<string, string>>({});
  const [caseType, setCaseType] = useState('');
  const [documents, setDocuments] = useState(false);
  const [policy, setPolicy] = useState(false);
  const [assigned, setAssigned] = useState(current.assigned_to || '');
  const [note, setNote] = useState('');
  const [retry, setRetry] = useState('');
  const operation = useOperation();
  const retryOperation = useOperation();
  const busy = Boolean(current.active_session || current.pending_events);
  return <><h3>Handler decision</h3><div className="review-meta">Case revision {current.version} / Evidence revision {current.evidence_version}</div>{busy && <div className="notice"><LoaderCircle size={17} className="spinning" />Processing pending</div>}
    <form className="review-form" onSubmit={event => { event.preventDefault(); void operation.run(() => command(`${base}/decisions`, {
      expected_version: current.version, corrections: Object.fromEntries(Object.entries(corrections).filter(([, value]) => value.trim())),
      case_type: caseType || null, documents_sufficient: documents ? true : null, policy_match_confirmed: policy ? true : null,
      assigned_to: assigned || null, note,
    }), 'Decision accepted. Processing is pending.', after); }}>
      <div className="form-grid">{['policy_reference', 'claimant_name', 'vehicle_registration', 'loss_date', 'loss_description'].map(name => <label className="field-label" key={name}>{label(name)}<input maxLength={4000} placeholder={current.fields[name]?.value || 'No correction'} value={corrections[name] || ''} onChange={event => setCorrections({ ...corrections, [name]: event.target.value })} /></label>)}
        <label className="field-label">Classification<select value={caseType} onChange={event => setCaseType(event.target.value)}><option value="">No change</option><option>OD Repair</option><option>OD Theft</option></select></label>
        <label className="field-label">Handler assignment<input maxLength={200} value={assigned} onChange={event => setAssigned(event.target.value)} /></label></div>
      <div className="confirmation-list"><label className="checkbox-row"><input type="checkbox" checked={documents} onChange={event => setDocuments(event.target.checked)} />Confirm documentary sufficiency</label><label className="checkbox-row"><input type="checkbox" checked={policy} onChange={event => setPolicy(event.target.checked)} />Confirm policy match</label></div>
      <label className="field-label">Decision reason<textarea value={note} onChange={event => setNote(event.target.value)} required maxLength={2000} rows={3} /></label><Notice error={operation.error}>{operation.message}</Notice><button className="button" disabled={busy || operation.busy || !note.trim()}><Check size={17} />Submit decision</button>
    </form><details className="raw-details"><summary>Processing retry</summary><form className="review-form" onSubmit={event => { event.preventDefault(); void retryOperation.run(() => command(`${base}/retry`, { expected_version: current.version, note: retry }), 'Retry accepted.', after); }}><label className="field-label">Retry reason<input value={retry} onChange={event => setRetry(event.target.value)} required maxLength={2000} /></label><button className="button secondary" disabled={retryOperation.busy || !retry.trim()}><RefreshCw size={16} />Request retry</button><Notice error={retryOperation.error}>{retryOperation.message}</Notice></form></details>
  </>;
}

function Claims({ session }: { session: Session }) {
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState('');
  const [cursor, setCursor] = useState('');
  const [cursors, setCursors] = useState<string[]>([]);
  const [search, setSearch] = useState('');
  const deferredSearch = useDeferredValue(search);
  const listing = useResource<Listing<Run>>(`/api/claims/runs?limit=50&after=${segment(cursor)}`, revision, true);
  const runs = listing.data?.items || [];
  const filtered = runs.filter(run => `${run.caseId} ${run.id} ${Object.values(run.event.snapshot.facts).join(' ')}`.toLowerCase().includes(deferredSearch.toLowerCase()));
  const active = runs.find(run => run.id === selected) || filtered[0];
  const refresh = () => setRevision(value => value + 1);
  return <><div className="page-heading"><div><div className="eyebrow">ADVISORY CLAIM ASSESSMENT</div><h1>Claim assessments</h1><p className="page-subtitle">{runs.length} assessments on this page</p></div><div className="heading-actions"><IconButton title="Refresh assessments" onClick={refresh} disabled={listing.loading}><RefreshCw size={18} className={listing.loading ? 'spinning' : ''} /></IconButton></div></div>
    <Notice error={listing.error} />{session.services.simulator.enabled && <WorkflowAccess session={session} service="simulator"><Simulator after={refresh} /></WorkflowAccess>}
    <div className="work-layout"><section className="worklist" aria-label="Assessment worklist"><div className="list-tools"><label className="search-box"><Search size={16} /><input aria-label="Search assessments" placeholder="Search assessments" value={search} onChange={event => setSearch(event.target.value)} /></label></div><div className="list-caption"><span>CLAIM / ASSESSMENT</span><span>REVISION</span></div>
      {listing.loading && !listing.data ? <Busy /> : !filtered.length ? <Empty title={runs.length ? 'No matching assessments' : 'No assessments yet'} /> : filtered.map(run => <button key={run.id} className={`work-item ${active?.id === run.id ? 'selected' : ''}`} onClick={() => startTransition(() => setSelected(run.id))}><div className="item-top"><span className="item-title">{run.caseId}</span><span className="revision">r{run.event.snapshot.revision}</span></div><span className="item-description">Evidence revision {run.event.evidence_revision} / Bundle v{run.bundle_revision}</span><span className="mono item-id">{run.id}</span><Status value={run.state} /></button>)}
      <div className="pagination"><IconButton title="Previous assessments" disabled={!cursors.length} onClick={() => { const previous = [...cursors]; setCursor(previous.pop() || ''); setCursors(previous); setSelected(''); }}><ArrowLeft size={17} /></IconButton><span>Page {cursors.length + 1}</span><IconButton title="Next assessments" disabled={!listing.data?.next_after} onClick={() => { setCursors([...cursors, cursor]); setCursor(listing.data?.next_after || ''); setSelected(''); }}><ArrowRight size={17} /></IconButton></div>
    </section><section className="detail-pane" aria-label="Assessment details">{active ? <RunDetail key={active.id} selected={active} revision={revision} after={refresh} /> : <Empty title="Select an assessment" icon={<ClipboardCheck size={32} />} />}</section></div></>;
}

function Simulator({ after }: { after: () => void }) {
  const health = useResource<Health>('/api/simulator/health');
  const scenarios = useResource<Listing<string>>(health.data?.simulator_enabled && health.data.synthetic_only ? '/api/simulator/simulator/scenarios' : null);
  const [selected, setSelected] = useState('initial');
  const operation = useOperation();
  if (health.error || scenarios.error) return <Notice error={health.error || scenarios.error} />;
  if (!health.data?.simulator_enabled || !health.data.synthetic_only) return null;
  return <div className="simulation-bar"><div className="simulation-label"><FlaskConical size={17} /><strong>Synthetic update</strong></div><form onSubmit={event => { event.preventDefault(); void operation.run(() => command('/api/simulator/simulator/events', { scenario: selected }, false), `${label(selected)} accepted.`, after); }}><select aria-label="Synthetic update scenario" value={selected} onChange={event => setSelected(event.target.value)}>{(scenarios.data?.items || ['initial']).map(value => <option key={value} value={value}>{label(value)}</option>)}</select><button className="button secondary" disabled={operation.busy || !scenarios.data}><Send size={15} />Emit update</button></form><Notice error={operation.error}>{operation.message}</Notice></div>;
}

function RunDetail({ selected, revision, after }: { selected: Run; revision: number; after: () => void }) {
  const [tab, setTab] = useState('Recommendations');
  const base = `/api/claims/claims/${segment(selected.caseId)}/runs/${segment(selected.id)}`;
  const record = useResource<Run>(base, revision, true);
  const current = record.data;
  const bundle = useResource<Bundle>(current?.bundle_path ? `${base}/bundle` : null, revision + (current?.bundle_revision || 0));
  const operation = useOperation();
  const [retry, setRetry] = useState('');
  if (!current) return record.error ? <Notice error={record.error} /> : <Busy />;
  return <><div className="detail-heading"><div><div className="eyebrow">MOTOR CLAIM</div><h2>{current.caseId}</h2><p className="mono subtle break-word">{current.id}</p></div><Status value={current.state} /></div><div className="metadata-strip"><div><span>Claim revision</span><strong>{current.event.snapshot.revision}</strong></div><div><span>Evidence revision</span><strong>{current.event.evidence_revision}</strong></div><div><span>Bundle revision</span><strong>{current.bundle_revision}</strong></div></div>
    <Notice error={record.error || bundle.error} />{current.is_current === false && <div className="notice warning" role="status"><TriangleAlert size={18} />Superseded assessment. Review is closed.</div>}
    {current.state === 'failed' && <div className="failure-section"><p className="error-text">{label(current.error_code || 'Assessment failed')}</p><form className="inline-form" onSubmit={event => { event.preventDefault(); void operation.run(() => command(`${base}/retry`, { note: retry }), 'Retry accepted.', after); }}><input aria-label="Assessment retry reason" placeholder="Retry reason" value={retry} required maxLength={2000} onChange={event => setRetry(event.target.value)} /><button className="button secondary" disabled={!retry.trim() || operation.busy}><RefreshCw size={16} />Retry</button></form><Notice error={operation.error}>{operation.message}</Notice></div>}
    {!bundle.data ? bundle.loading ? <Busy /> : <Empty title={label(current.state)} icon={current.state === 'failed' ? <TriangleAlert size={30} /> : <LoaderCircle size={30} className="spinning" />} /> : <>
      <div className="bundle-toolbar"><div className="bundle-state"><Status value={bundle.data.status} /><span>Advisory / No write-back</span></div><div className="download-actions"><DownloadButton path={`${base}/bundle`} filename={`${current.id}-v${bundle.data.bundle_revision}.json`}>JSON</DownloadButton><DownloadButton path={`${base}/summary`} filename={`${current.id}-v${bundle.data.bundle_revision}.md`}>Summary</DownloadButton></div></div>
      <div className="tabs" role="tablist" aria-label="Assessment views">{['Recommendations', 'Evidence', 'Assessments', 'Review'].map(value => <button role="tab" key={value} aria-selected={tab === value} onClick={() => setTab(value)}>{value}</button>)}</div>
      <div role="tabpanel" className="tab-content">
        {tab === 'Recommendations' && <><div className="section-title"><h3>Next best actions</h3><span className="subtle">{bundle.data.recommendations.length} recommendations</span></div><div className="recommendations">{bundle.data.recommendations.map((action, index) => <RecommendationView key={action.action_id} action={action} index={index} review={bundle.data!.reviews[action.action_id]} />)}</div>{Boolean(bundle.data.limitations.length) && <><h3 className="section-heading">Assessment limitations</h3><ul className="limitations">{bundle.data.limitations.map((item, index) => <li key={index}>{item}</li>)}</ul></>}</>}
        {tab === 'Evidence' && <><h3>Extracted facts</h3><dl className="field-list">{bundle.data.extracted_facts.map((fact, index) => <div key={`${fact.field}-${index}`}><dt>{label(fact.field)}</dt><dd>{fact.value}<Citations items={fact.evidence} /></dd></div>)}</dl><h3 className="section-heading">Source documents</h3><div className="document-list">{bundle.data.source_documents.map(document => <div key={document.document_id} className="document-item"><FileText size={23} /><div><strong>{document.document_id}</strong><small>{document.content_type}</small><small className="mono">{document.sha256}</small></div><DownloadButton path={`${base}/documents/${segment(document.document_id)}`} filename={document.document_id}>Download</DownloadButton></div>)}</div></>}
        {tab === 'Assessments' && <div className="assessments">{bundle.data.assessments.map(assessment => <section className="assessment" key={assessment.specialist}><div className="section-title"><h3>{label(assessment.specialist)}</h3><Status value={assessment.status} /></div><p>{assessment.summary}</p>{assessment.findings.map((finding, index) => <div className="finding" key={index}><p>{finding.statement}</p><Citations items={finding.evidence} /></div>)}</section>)}</div>}
        {tab === 'Review' && <BundleReview key={`${current.id}-${bundle.data.bundle_revision}`} bundle={bundle.data} current={current.is_current === true && current.state === 'completed'} base={base} after={after} />}
      </div>
    </>}</>;
}

function RecommendationView({ action, index, review }: { action: Recommendation; index: number; review?: ActionReview }) {
  return <article className="recommendation"><div className="recommendation-index">{String(index + 1).padStart(2, '0')}</div><div className="recommendation-content"><div className="recommendation-meta"><span>{label(action.action_type)}</span>{action.priority === 'high' && <span className="priority">High priority</span>}{review && <Status value={review.decision} />}</div><h4>{review?.edited_title || action.title}</h4><p>{review?.edited_rationale || action.rationale}</p>{review && <div className="review-result"><Check size={14} /><span>{label(review.decision)} / {review.note}</span></div>}<Citations items={action.evidence} /></div></article>;
}

function BundleReview({ bundle, current, base, after }: { bundle: Bundle; current: boolean; base: string; after: () => void }) {
  const [reviews, setReviews] = useState<Record<string, Partial<ActionReview>>>(() => Object.fromEntries(bundle.recommendations.map(action => [action.action_id, bundle.reviews[action.action_id] || {}])));
  const [note, setNote] = useState('');
  const operation = useOperation();
  const update = (id: string, patch: Partial<ActionReview>) => setReviews(previous => ({ ...previous, [id]: { ...previous[id], ...patch } }));
  const valid = Boolean(note.trim()) && bundle.recommendations.every(action => {
    const review = reviews[action.action_id];
    return review.decision && review.note?.trim() && (review.decision !== 'edit' || (review.edited_title?.trim() && review.edited_rationale?.trim()));
  });
  return <><div className="section-title"><h3>Recommendation review</h3><span className="review-meta">Bundle revision {bundle.bundle_revision}</span></div>{bundle.reviewed_by && <div className="prior-review"><Status value="reviewed" /><p>{bundle.review_note}</p><small>{bundle.reviewed_by} / {date(bundle.reviewed_at)}</small></div>}
    <form className="review-form" onSubmit={event => { event.preventDefault(); if (!valid || !current) return; void operation.run(() => command(`${base}/reviews`, {
      expected_bundle_revision: bundle.bundle_revision, note,
      actions: Object.fromEntries(bundle.recommendations.map(action => {
        const review = reviews[action.action_id];
        return [action.action_id, { decision: review.decision, note: review.note, ...(review.decision === 'edit' ? { edited_title: review.edited_title, edited_rationale: review.edited_rationale } : {}) }];
      })),
    }), 'Reviewed bundle published.', after); }}>
      {bundle.recommendations.map((action, index) => <fieldset className="action-review" key={action.action_id} disabled={!current || operation.busy}><legend><span>{String(index + 1).padStart(2, '0')}</span>{action.title}</legend><div className="segmented" role="group" aria-label={`Decision for ${action.title}`}>{(['approve', 'edit', 'reject'] as const).map(decision => <button type="button" key={decision} aria-pressed={reviews[action.action_id].decision === decision} className={reviews[action.action_id].decision === decision ? `chosen ${decision}` : ''} onClick={() => update(action.action_id, { decision, ...(decision === 'edit' ? { edited_title: reviews[action.action_id].edited_title || action.title, edited_rationale: reviews[action.action_id].edited_rationale || action.rationale } : {}) })}>{decision === 'approve' ? <Check size={14} /> : decision === 'reject' ? <X size={14} /> : <FileText size={14} />}{label(decision)}</button>)}</div>
        <label className="field-label">Action reason<input maxLength={2000} required value={reviews[action.action_id].note || ''} onChange={event => update(action.action_id, { note: event.target.value })} /></label>
        {reviews[action.action_id].decision === 'edit' && <><label className="field-label">Edited title<input maxLength={200} required value={reviews[action.action_id].edited_title || ''} onChange={event => update(action.action_id, { edited_title: event.target.value })} /></label><label className="field-label">Edited rationale<textarea required rows={3} maxLength={2000} value={reviews[action.action_id].edited_rationale || ''} onChange={event => update(action.action_id, { edited_rationale: event.target.value })} /></label></>}
      </fieldset>)}
      <label className="field-label">Review reason<textarea value={note} maxLength={2000} required rows={3} disabled={!current} onChange={event => setNote(event.target.value)} /></label><Notice error={operation.error}>{operation.message}</Notice><button className="button" disabled={!current || !valid || operation.busy}><ClipboardCheck size={17} />Publish reviewed bundle</button>
    </form></>;
}