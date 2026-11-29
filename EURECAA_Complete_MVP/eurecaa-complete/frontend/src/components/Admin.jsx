import { useState } from 'react'
import { api } from '../api'
import { DataTable, Empty, ErrorBox, Pager, Pill, Spinner, fmtDate, money, useAction, useAsync } from './ui'

const TABS = [
  ['overview', 'Overview'], ['applications', 'Teacher applications'], ['documents', 'Documents'], ['users', 'Users'],
  ['classes', 'Classes'], ['categories', 'Categories & skills'], ['payments', 'Payments'], ['ledger', 'Ledger'],
  ['commission', 'Commission'], ['payouts', 'Payouts'], ['issues', 'Issues'], ['logs', 'Audit log'], ['contacts', 'Contact & interest'],
]

export default function Admin({ ctx }) {
  const [tab, setTab] = useState('overview')
  const Panel = { overview: Overview, applications: Applications, documents: Documents, users: Users, classes: Classes,
    categories: Categories, payments: Payments, ledger: Ledger, commission: Commission, payouts: Payouts,
    issues: Issues, logs: Logs, contacts: Contacts }[tab]
  return (
    <>
      <section className="dashboard-heading">
        <div>
          <span className="eyebrow">ADMINISTRATION</span>
          <h1>Admin console</h1>
          <p>{ctx.user.email} · admin</p>
        </div>
        <button className="button-ghost" onClick={ctx.bump}>↻ Refresh</button>
      </section>
      <div className="discovery-categories tabs-row" role="tablist">
        {TABS.map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={`category-chip ${tab === k ? 'active' : ''}`} onClick={() => setTab(k)}>{label}</button>
        ))}
      </div>
      <section className="admin-panel" data-testid={`admin-${tab}`}>
        <Panel ctx={ctx} />
      </section>
    </>
  )
}

// paginated GET that reloads when the app's data version changes
function usePaged(ctx, path, params = {}, pageSize = 15) {
  const [page, setPage] = useState(1)
  const key = JSON.stringify(params)
  const r = useAsync(() => api.get(path, { ...params, page, page_size: pageSize }), [path, key, page, ctx.version])
  return { ...r, page, setPage }
}

function Box({ r, children, empty }) {
  if (r.loading && !r.data) return <Spinner />
  if (r.error) return <ErrorBox error={r.error} onRetry={r.reload} />
  return (
    <>
      {children(r.data)}
      {r.data?.pages ? <Pager data={r.data} onPage={r.setPage} /> : null}
      {empty}
    </>
  )
}

const call = (ctx, fn, msg) => async () => {
  try { await fn(); ctx.bump(); ctx.notify(msg, 'success') } catch (e) { ctx.notify(e.message, 'error') }
}
const confirm = (ctx, title, message, onConfirm, confirmLabel) => ctx.setModal({ type: 'confirm', title, message, confirmLabel, onConfirm })

/* ---------------- overview ---------------- */
function Overview({ ctx }) {
  const r = useAsync(() => api.get('/admin/analytics'), [ctx.version])
  if (r.loading && !r.data) return <Spinner />
  if (r.error) return <ErrorBox error={r.error} onRetry={r.reload} />
  const a = r.data
  const cards = [
    ['Registered users', a.users.total], ['Students', a.users.students], ['Teachers', a.users.teachers],
    ['Pending teacher applications', a.pending.teacher_applications], ['Documents to review', a.pending.student_documents],
    ['Refunds to process', a.pending.refunds], ['Open issues', a.pending.open_issues],
    ['Total classes', a.classes.total], ['Published classes', a.classes.published], ['Enrollments', a.enrollments.total],
    ['Transactions', a.transactions.count], ['Gross volume', money(a.transactions.gross_volume)],
    ['Commission collected', money(a.transactions.commission_collected)], ['Tax allocation', money(a.transactions.tax_allocation)],
    ['Teacher earnings accrued', money(a.transactions.teacher_earnings_accrued)], ['Teacher payouts paid', money(a.transactions.teacher_payouts_paid)],
    ['Unpaid teacher balance', money(a.transactions.teacher_balance_unpaid)],
  ]
  return (
    <>
      <h2>Overview</h2>
      {a.transactions.mock_payments_included && <p className="test-banner">Figures include <strong>mock (test-mode) payments</strong> — no real money.</p>}
      <div className="stat-grid">{cards.map(([l, v]) => <div className="stat" key={l}><strong>{v}</strong><span>{l}</span></div>)}</div>
      <h3 className="sub-heading">Most requested skills</h3>
      <DataTable columns={[{ label: 'Skill', key: 'skill' }, { label: 'Learners requesting', key: 'requests' }]} rows={a.most_requested_skills.map((s) => ({ ...s, id: s.skill }))} empty="No skill requests yet." />
    </>
  )
}

/* ---------------- teacher applications ---------------- */
function Applications({ ctx }) {
  const [status, setStatus] = useState('pending')
  const r = usePaged(ctx, '/admin/teacher-applications', { status })
  const decide = (a, decision) => decision === 'approve'
    ? confirm(ctx, 'Approve this teacher?', `${a.user.name} will be able to create and publish classes.`, async () => { await api.post(`/admin/teacher-applications/${a.teacher_id}/decision`, { decision }); ctx.notify('Application approved.', 'success') }, 'Approve')
    : ctx.setModal({ type: 'reason', title: 'Reject application', label: 'Reason (sent to the applicant)', confirmLabel: 'Reject', success: 'Application rejected.', onSubmit: (reason) => api.post(`/admin/teacher-applications/${a.teacher_id}/decision`, { decision, reason }) })
  return (
    <>
      <div className="section-heading"><h2>Teacher applications</h2>
        <select aria-label="Status filter" value={status} onChange={(e) => { setStatus(e.target.value); r.setPage(1) }} className="inline-select">
          {['pending', 'approved', 'rejected'].map((s) => <option key={s}>{s}</option>)}
        </select></div>
      <Box r={r}>{(d) => d.items.length ? d.items.map((a) => (
        <article className="dashboard-item" key={a.id}>
          <h3>{a.user.name} <Pill value={a.status} /></h3>
          <p>{a.user.email} · {a.user.college}</p>
          <p>{a.designation}, {a.institution}</p>
          <p>Skills: {a.intended_skills.join(', ')}{a.faculty_email ? ` · Faculty ref: ${a.faculty_email}` : ''}</p>
          {a.qualifications && <p>{a.qualifications}</p>}
          {a.rejection_reason && <p>Reason: {a.rejection_reason}</p>}
          {a.status === 'pending' && (
            <div className="hero-actions">
              <button className="button-primary" onClick={() => decide(a, 'approve')}>Approve</button>
              <button className="button-light" onClick={() => decide(a, 'reject')}>Reject</button>
            </div>)}
        </article>)) : <Empty>No {status} applications.</Empty>}</Box>
    </>
  )
}

/* ---------------- documents ---------------- */
function Documents({ ctx }) {
  const [status, setStatus] = useState('pending')
  const r = usePaged(ctx, '/admin/verification/documents', { status })
  async function view(d) {
    try {
      const blob = await api.blob(`/admin/verification/documents/${d.id}/file`) // authenticated fetch -> blob, never a public URL
      ctx.setModal({ type: 'doc', title: `${d.user.name} — ${d.doc_type.replace('_', ' ')}`, url: URL.createObjectURL(blob), mime: blob.type })
    } catch (e) { ctx.notify(e.message, 'error') }
  }
  const approve = (d) => confirm(ctx, 'Approve this document?', `${d.user.name} will be marked as a verified student.`, async () => { await api.post(`/admin/verification/documents/${d.id}/decision`, { decision: 'approve' }); ctx.notify('Document approved.', 'success') }, 'Approve')
  const reject = (d) => ctx.setModal({ type: 'reason', title: 'Reject document', label: 'Reason (sent to the user)', confirmLabel: 'Reject', success: 'Document rejected.', onSubmit: (reason) => api.post(`/admin/verification/documents/${d.id}/decision`, { decision: 'reject', reason }) })
  return (
    <>
      <div className="section-heading"><h2>Verification documents</h2>
        <select aria-label="Status filter" value={status} onChange={(e) => { setStatus(e.target.value); r.setPage(1) }} className="inline-select">
          {['pending', 'approved', 'rejected'].map((s) => <option key={s}>{s}</option>)}
        </select></div>
      <p className="muted-text">Files are private. They open only through your signed-in session, every view is audit-logged, and (per the retention policy) they are deleted after a decision.</p>
      <Box r={r}>{(d) => d.items.length ? d.items.map((x) => (
        <article className="dashboard-item" key={x.id}>
          <h3>{x.user.name} <Pill value={x.status} /></h3>
          <p>{x.user.email} · {x.user.college}</p>
          <p>{x.doc_type.replace('_', ' ')} · {x.filename} · {Math.round(x.size_bytes / 1024)} KB · {fmtDate(x.created_at)}</p>
          {x.file_deleted && <p>File deleted after review.</p>}
          <div className="hero-actions">
            {!x.file_deleted && <button className="button-light" onClick={() => view(x)}>View document</button>}
            {x.status === 'pending' && <><button className="button-primary" onClick={() => approve(x)}>Approve</button><button className="button-light" onClick={() => reject(x)}>Reject</button></>}
          </div>
        </article>)) : <Empty>No {status} documents.</Empty>}</Box>
    </>
  )
}

/* ---------------- users ---------------- */
function Users({ ctx }) {
  const [q, setQ] = useState('')
  const [term, setTerm] = useState('')
  const [st, setSt] = useState('')
  const r = usePaged(ctx, '/admin/users', { q: term, account_status: st })
  const toggle = (u) => u.account_status === 'active'
    ? ctx.setModal({ type: 'reason', title: `Suspend ${u.name}?`, label: 'Reason', confirmLabel: 'Suspend', success: 'Account suspended.', onSubmit: (reason) => api.patch(`/admin/users/${u.id}/status`, { status: 'suspended', reason }) })
    : ctx.setModal({ type: 'reason', title: `Reactivate ${u.name}?`, label: 'Note (optional)', required: false, confirmLabel: 'Reactivate', success: 'Account reactivated.', onSubmit: (reason) => api.patch(`/admin/users/${u.id}/status`, { status: 'active', reason: reason || null }) })
  return (
    <>
      <h2>Users</h2>
      <form className="toolbar" onSubmit={(e) => { e.preventDefault(); setTerm(q); r.setPage(1) }}>
        <input aria-label="Search users" placeholder="Search name or email" value={q} onChange={(e) => setQ(e.target.value)} />
        <select aria-label="Account status" value={st} onChange={(e) => { setSt(e.target.value); r.setPage(1) }}>
          <option value="">All statuses</option><option>active</option><option>suspended</option><option>deactivated</option>
        </select>
        <button className="button-primary">Search</button>
      </form>
      <Box r={r}>{(d) => <DataTable rows={d.items} empty="No users match." columns={[
        { label: 'Name', key: 'name' }, { label: 'Email', key: 'email' }, { label: 'College', key: 'college' },
        { label: 'Role', render: (u) => u.role }, { label: 'Teacher', render: (u) => <Pill value={u.teach_status} /> },
        { label: 'Verified', render: (u) => <Pill value={u.verification_status} /> },
        { label: 'Status', render: (u) => <Pill value={u.account_status} /> },
        { label: '', render: (u) => u.id === ctx.user.id ? null : <button className="button-light" onClick={() => toggle(u)}>{u.account_status === 'active' ? 'Suspend' : 'Reactivate'}</button> },
      ]} />}</Box>
    </>
  )
}

/* ---------------- classes ---------------- */
function Classes({ ctx }) {
  const [st, setSt] = useState('')
  const r = usePaged(ctx, '/admin/classes', { status: st })
  return (
    <>
      <div className="section-heading"><h2>Classes</h2>
        <select aria-label="Class status" className="inline-select" value={st} onChange={(e) => { setSt(e.target.value); r.setPage(1) }}>
          <option value="">All</option>{['draft', 'published', 'unpublished', 'cancelled', 'completed'].map((s) => <option key={s}>{s}</option>)}
        </select></div>
      <Box r={r}>{(d) => <DataTable rows={d.items} empty="No classes." columns={[
        { label: 'Title', key: 'title' }, { label: 'Teacher', key: 'teacher' }, { label: 'Skill', key: 'skill' },
        { label: 'Price', render: (c) => money(c.price) }, { label: 'Enrolled', render: (c) => `${c.enrolled}${c.capacity ? `/${c.capacity}` : ''}` },
        { label: 'Status', render: (c) => <Pill value={c.status} /> },
        { label: '', render: (c) => !['cancelled', 'completed'].includes(c.status) && (
          <div className="inline-actions">
            {c.status === 'published' && <button className="button-light" onClick={() => call(ctx, () => api.post(`/admin/classes/${c.id}/unpublish`), 'Class unpublished.')()}>Unpublish</button>}
            <button className="button-light" onClick={() => ctx.setModal({ type: 'reason', title: `Remove “${c.title}”?`, message: 'Enrolled students are refunded and notified.', label: 'Reason', confirmLabel: 'Cancel class', success: 'Class cancelled.', onSubmit: (reason) => api.post(`/admin/classes/${c.id}/cancel`, { reason }) })}>Cancel</button>
          </div>) },
      ]} />}</Box>
    </>
  )
}

/* ---------------- categories & skills ---------------- */
function Categories({ ctx }) {
  const r = useAsync(() => api.get('/admin/categories'), [ctx.version])
  const [busy, run] = useAction()
  async function addCategory(e) {
    e.preventDefault()
    const f = Object.fromEntries(new FormData(e.currentTarget)); const form = e.currentTarget
    try { await run(() => api.post('/admin/categories', { name: f.name })); form.reset(); ctx.bump(); ctx.notify('Category added.', 'success') } catch (err) { ctx.notify(err.message, 'error') }
  }
  async function addSkill(e) {
    e.preventDefault()
    const f = Object.fromEntries(new FormData(e.currentTarget)); const form = e.currentTarget
    try { await run(() => api.post('/admin/skills', { name: f.name, category_id: f.category_id })); form.reset(); ctx.bump(); ctx.notify('Skill added.', 'success') } catch (err) { ctx.notify(err.message, 'error') }
  }
  const rename = (c) => ctx.setModal({ type: 'reason', title: 'Rename category', label: 'New name', confirmLabel: 'Rename', success: 'Category renamed.', onSubmit: (name) => api.patch(`/admin/categories/${c.id}`, { name, description: c.description, sort_order: c.sort_order, is_active: c.is_active }) })
  const toggleCat = (c) => call(ctx, () => api.patch(`/admin/categories/${c.id}`, { name: c.name, description: c.description, sort_order: c.sort_order, is_active: !c.is_active }), 'Category updated.')()
  const delCat = (c) => confirm(ctx, `Delete “${c.name}”?`, 'Only empty categories can be deleted.', async () => { await api.del(`/admin/categories/${c.id}`); ctx.notify('Category deleted.', 'success') }, 'Delete')
  const toggleSkill = (s, c) => call(ctx, () => api.patch(`/admin/skills/${s.id}`, { name: s.name, category_id: c.id, is_active: !s.is_active }), 'Skill updated.')()
  return (
    <>
      <h2>Categories &amp; skills</h2>
      <div className="field-row">
        <form onSubmit={addCategory} className="toolbar"><input name="name" required placeholder="New category" aria-label="New category name" /><button className="button-primary" disabled={busy}>Add category</button></form>
        <form onSubmit={addSkill} className="toolbar">
          <input name="name" required placeholder="New skill" aria-label="New skill name" />
          <select name="category_id" required aria-label="Skill category">{(r.data || []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
          <button className="button-primary" disabled={busy}>Add skill</button>
        </form>
      </div>
      {r.loading && !r.data ? <Spinner /> : r.error ? <ErrorBox error={r.error} onRetry={r.reload} /> : r.data.map((c) => (
        <article className="dashboard-item" key={c.id}>
          <h3>{c.name} {!c.is_active && <Pill value="inactive" />}</h3>
          <div className="chip-row">
            {c.skills.map((s) => (
              <button key={s.id} className={`category-chip ${s.is_active ? 'active' : ''}`} title={s.is_active ? 'Click to deactivate' : 'Click to activate'} onClick={() => toggleSkill(s, c)}>
                {s.name}{s.is_user_submitted ? ' (user)' : ''}{!s.is_active ? ' ✕' : ''}
              </button>))}
            {!c.skills.length && <span className="muted-text">No skills</span>}
          </div>
          <div className="inline-actions">
            <button className="button-light" onClick={() => rename(c)}>Rename</button>
            <button className="button-light" onClick={() => toggleCat(c)}>{c.is_active ? 'Deactivate' : 'Activate'}</button>
            <button className="button-light" onClick={() => delCat(c)}>Delete</button>
          </div>
        </article>))}
    </>
  )
}

/* ---------------- payments / ledger ---------------- */
function Payments({ ctx }) {
  const [st, setSt] = useState('')
  const r = usePaged(ctx, '/admin/payments', { status: st })
  const refund = (p) => ctx.setModal({ type: 'reason', title: 'Complete refund', message: 'Leave the reference empty to refund through the payment gateway.', label: 'Manual refund reference (optional)', required: false, confirmLabel: 'Refund', success: 'Refund completed.', onSubmit: (ref) => api.post(`/admin/payments/${p.id}/refund`, { reference: ref || null }) })
  return (
    <>
      <div className="section-heading"><h2>Payments</h2>
        <select aria-label="Payment status" className="inline-select" value={st} onChange={(e) => { setSt(e.target.value); r.setPage(1) }}>
          <option value="">All</option>{['created', 'pending', 'succeeded', 'failed', 'cancelled', 'refund_pending', 'refunded'].map((s) => <option key={s}>{s}</option>)}
        </select></div>
      <Box r={r}>{(d) => <DataTable rows={d.items} empty="No payments." columns={[
        { label: 'When', render: (p) => fmtDate(p.created_at) }, { label: 'Student', key: 'student' }, { label: 'Class', key: 'class_title' },
        { label: 'Gross', render: (p) => money(p.amount) }, { label: 'Commission', render: (p) => `${money(p.commission_amount)} (${p.commission_rate}%)` },
        { label: 'Tax', render: (p) => money(p.tax_amount) }, { label: 'Teacher', render: (p) => money(p.teacher_payout_amount) },
        { label: 'Status', render: (p) => <><Pill value={p.status} />{p.is_mock ? ' test' : ''}</> },
        { label: '', render: (p) => p.status === 'refund_pending' && <button className="button-light" onClick={() => refund(p)}>Refund</button> },
      ]} />}</Box>
    </>
  )
}

function Ledger({ ctx }) {
  const r = usePaged(ctx, '/admin/transactions', {}, 25)
  return (
    <>
      <h2>Transaction ledger</h2>
      <p className="muted-text">Append-only. Refunds appear as negative reversing entries.</p>
      <Box r={r}>{(d) => <DataTable rows={d.items} empty="No ledger entries." columns={[
        { label: 'When', render: (t) => fmtDate(t.created_at) }, { label: 'Type', key: 'entry_type' }, { label: 'Kind', key: 'kind' },
        { label: 'Amount', render: (t) => money(t.amount) }, { label: 'Payout', render: (t) => (t.payout_id ? 'batched' : '—') },
      ]} />}</Box>
    </>
  )
}

/* ---------------- commission ---------------- */
function Commission({ ctx }) {
  const r = useAsync(() => api.get('/admin/commission'), [ctx.version])
  const [busy, run] = useAction()
  const [error, setError] = useState('')
  if (r.loading && !r.data) return <Spinner />
  if (r.error) return <ErrorBox error={r.error} onRetry={r.reload} />
  const c = r.data
  async function save(e) {
    e.preventDefault(); setError('')
    const f = Object.fromEntries(new FormData(e.currentTarget))
    try {
      await run(() => api.put('/admin/commission', {
        threshold_amount: f.threshold, rate_low_percent: f.low, rate_high_percent: f.high, tax_rate_percent: f.tax,
        tax_basis: f.basis, tax_deducted_from_teacher: f.deduct === 'teacher', note: f.note || null,
      }))
      ctx.bump(); ctx.notify('Commission rules updated (applies to future payments).', 'success')
    } catch (err) { setError(err.message) }
  }
  return (
    <>
      <h2>Commission &amp; tax</h2>
      <p className="notice-inline"><strong>Assumption awaiting approval:</strong> the SRS says “3% of each transaction is allocated to taxes” but not whether that is 3% of the gross amount or of the platform commission, nor who bears it. Currently tax is calculated on the <strong>{c.tax_basis}</strong> amount and {c.tax_deducted_from_teacher ? 'deducted from the teacher payout' : 'absorbed by the platform'}. Change it below once confirmed.</p>
      <form onSubmit={save} key={c.id}>
        <div className="field-row">
          <div><label htmlFor="cm-th">Threshold (₹, “up to” inclusive)</label><input id="cm-th" name="threshold" type="number" min="0" step="0.01" defaultValue={c.threshold_amount} required /></div>
          <div><label htmlFor="cm-tax">Tax rate (%)</label><input id="cm-tax" name="tax" type="number" min="0" max="100" step="0.01" defaultValue={c.tax_rate_percent} required /></div>
        </div>
        <div className="field-row">
          <div><label htmlFor="cm-low">Commission at/below threshold (%)</label><input id="cm-low" name="low" type="number" min="0" max="100" step="0.01" defaultValue={c.rate_low_percent} required /></div>
          <div><label htmlFor="cm-high">Commission above threshold (%)</label><input id="cm-high" name="high" type="number" min="0" max="100" step="0.01" defaultValue={c.rate_high_percent} required /></div>
        </div>
        <div className="field-row">
          <div><label htmlFor="cm-basis">Tax is calculated on</label><select id="cm-basis" name="basis" defaultValue={c.tax_basis}><option value="gross">gross transaction</option><option value="commission">platform commission</option></select></div>
          <div><label htmlFor="cm-ded">Tax is borne by</label><select id="cm-ded" name="deduct" defaultValue={c.tax_deducted_from_teacher ? 'teacher' : 'platform'}><option value="teacher">teacher (deducted from payout)</option><option value="platform">platform (from commission)</option></select></div>
        </div>
        <label htmlFor="cm-note">Change note</label><input id="cm-note" name="note" maxLength={300} />
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="button-primary form-submit" disabled={busy}>{busy ? 'Saving…' : 'Save commission rules'}</button>
      </form>
      <p className="form-footnote">Changes apply to future payments only; existing payments keep the rates they were charged with.</p>
    </>
  )
}

/* ---------------- payouts ---------------- */
function Payouts({ ctx }) {
  const bal = useAsync(() => api.get('/admin/payouts/balances'), [ctx.version])
  const r = usePaged(ctx, '/admin/payouts', {})
  const create = (b) => confirm(ctx, `Create payout for ${b.teacher}?`, `This batches ${money(b.unpaid)} of unpaid earnings into a payout.`, async () => { await api.post('/admin/payouts', { teacher_id: b.teacher_id }); ctx.notify('Payout created.', 'success') }, 'Create payout')
  const paid = (p) => ctx.setModal({ type: 'reason', title: 'Mark payout as paid', label: 'Bank / UPI transfer reference', confirmLabel: 'Mark paid', success: 'Payout marked paid.', onSubmit: (reference) => api.post(`/admin/payouts/${p.id}/mark-paid`, { reference }) })
  const failed = (p) => ctx.setModal({ type: 'reason', title: 'Mark payout as failed', label: 'Reason', confirmLabel: 'Mark failed', success: 'Payout marked failed; earnings released.', onSubmit: (reason) => api.post(`/admin/payouts/${p.id}/mark-failed`, { reason }) })
  return (
    <>
      <h2>Teacher payouts</h2>
      <h3 className="sub-heading">Unpaid balances</h3>
      {bal.loading && !bal.data ? <Spinner /> : bal.error ? <ErrorBox error={bal.error} onRetry={bal.reload} /> : (
        <DataTable rows={bal.data.map((b) => ({ ...b, id: b.teacher_id }))} empty="No unpaid balances." columns={[
          { label: 'Teacher', key: 'teacher' }, { label: 'Email', key: 'email' }, { label: 'Unpaid', render: (b) => money(b.unpaid) },
          { label: '', render: (b) => Number(b.unpaid) > 0 && <button className="button-primary" onClick={() => create(b)}>Create payout</button> }]} />)}
      <h3 className="sub-heading">Payouts</h3>
      <Box r={r}>{(d) => <DataTable rows={d.items} empty="No payouts yet." columns={[
        { label: 'Created', render: (p) => fmtDate(p.created_at) }, { label: 'Teacher', key: 'teacher' }, { label: 'Amount', render: (p) => money(p.amount) },
        { label: 'Status', render: (p) => <Pill value={p.status} /> }, { label: 'Reference', render: (p) => p.reference || '—' },
        { label: '', render: (p) => p.status === 'pending' && <div className="inline-actions"><button className="button-primary" onClick={() => paid(p)}>Mark paid</button><button className="button-light" onClick={() => failed(p)}>Mark failed</button></div> }]} />}</Box>
    </>
  )
}

/* ---------------- issues / logs / contacts ---------------- */
function Issues({ ctx }) {
  const [st, setSt] = useState('open')
  const r = usePaged(ctx, '/admin/issues', { status: st })
  const resolve = (i, status) => ctx.setModal({ type: 'reason', title: status === 'resolved' ? 'Resolve issue' : 'Dismiss issue', label: 'Resolution note (sent to the reporter)', required: false, confirmLabel: status === 'resolved' ? 'Resolve' : 'Dismiss', success: 'Issue updated.', onSubmit: (resolution) => api.patch(`/admin/issues/${i.id}`, { status, resolution: resolution || null }) })
  return (
    <>
      <div className="section-heading"><h2>Reported issues</h2>
        <select aria-label="Issue status" className="inline-select" value={st} onChange={(e) => { setSt(e.target.value); r.setPage(1) }}>
          <option value="">All</option>{['open', 'in_review', 'resolved', 'dismissed'].map((s) => <option key={s}>{s}</option>)}
        </select></div>
      <Box r={r}>{(d) => d.items.length ? d.items.map((i) => (
        <article className="dashboard-item" key={i.id}>
          <h3>{i.subject} <Pill value={i.status} /></h3>
          <p>{i.category} · from {i.reporter.name} ({i.reporter.email}) · {fmtDate(i.created_at)}</p>
          <p>{i.description}</p>
          {i.resolution && <p>Resolution: {i.resolution}</p>}
          {['open', 'in_review'].includes(i.status) && <div className="inline-actions">
            {i.status === 'open' && <button className="button-light" onClick={() => call(ctx, () => api.patch(`/admin/issues/${i.id}`, { status: 'in_review' }), 'Marked in review.')()}>In review</button>}
            <button className="button-primary" onClick={() => resolve(i, 'resolved')}>Resolve</button>
            <button className="button-light" onClick={() => resolve(i, 'dismissed')}>Dismiss</button></div>}
        </article>)) : <Empty>No issues.</Empty>}</Box>
    </>
  )
}

function Logs({ ctx }) {
  const r = usePaged(ctx, '/admin/logs', {}, 25)
  return (
    <>
      <h2>Audit log</h2>
      <Box r={r}>{(d) => <DataTable rows={d.items} empty="No admin actions yet." columns={[
        { label: 'When', render: (l) => fmtDate(l.created_at) }, { label: 'Action', key: 'action' }, { label: 'Entity', render: (l) => `${l.entity_type} ${String(l.entity_id || '').slice(0, 8)}` },
        { label: 'Details', render: (l) => <code className="small-code">{JSON.stringify(l.details)}</code> }, { label: 'IP', render: (l) => l.ip_address || '—' }]} />}</Box>
    </>
  )
}

function Contacts({ ctx }) {
  const [kind, setKind] = useState('')
  const r = usePaged(ctx, '/admin/contact-submissions', { kind }, 20)
  return (
    <>
      <div className="section-heading"><h2>Contact &amp; interest submissions</h2>
        <select aria-label="Kind" className="inline-select" value={kind} onChange={(e) => { setKind(e.target.value); r.setPage(1) }}>
          <option value="">All</option><option value="contact">Contact</option><option value="interest">Interest</option>
        </select></div>
      <Box r={r}>{(d) => <DataTable rows={d.items} empty="No submissions yet." columns={[
        { label: 'When', render: (c) => fmtDate(c.created_at) }, { label: 'Kind', key: 'kind' }, { label: 'Name', key: 'name' }, { label: 'Email', key: 'email' },
        { label: 'Details', render: (c) => c.message || [c.college, c.role_interest, (c.skills || []).join(', ')].filter(Boolean).join(' · ') }]} />}</Box>
    </>
  )
}
