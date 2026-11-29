import { useState } from 'react'
import { api } from '../api'
import Verification from './Verification'
import { ErrorBox, Empty, Pill, Spinner, fmtDate, money, useAsync } from './ui'

export default function Dashboard({ ctx }) {
  const { user, version, bump, setModal } = ctx
  const [tab, setTab] = useState('learning')
  const student = useAsync(async () => {
    const [dash, eligible] = await Promise.all([api.get('/dashboard/student'), api.get('/reviews/eligible')])
    ctx.setUser(dash.user)
    return { ...dash, eligible }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version])

  return (
    <>
      <section className="dashboard-heading">
        <div>
          <span className="eyebrow">YOUR EURECAA SPACE</span>
          <h1>Hi, {user.name.split(' ')[0]}!</h1>
          <p>{user.college} · {user.role}</p>
        </div>
        <button className="button-ghost" onClick={() => { bump(); ctx.notify('Your information is up to date.') }}>↻ Refresh</button>
      </section>

      <div className="discovery-categories tabs-row" role="tablist">
        {[['learning', 'Learning'], ['teaching', 'Teaching'], ['profile', 'Profile & activity']].map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={`category-chip ${tab === k ? 'active' : ''}`} onClick={() => setTab(k)}>{label}</button>
        ))}
      </div>

      {tab === 'teaching' ? <TeachingTab ctx={ctx} /> : student.loading && !student.data ? (
        <Spinner label="Loading your dashboard…" />
      ) : student.error ? (
        <ErrorBox error={student.error} onRetry={student.reload} />
      ) : tab === 'learning' ? (
        <LearningTab ctx={ctx} d={student.data} />
      ) : (
        <ProfileTab ctx={ctx} d={student.data} />
      )}
      <p className="form-footnote">
        Something wrong? <button className="link-button" onClick={() => setModal({ type: 'report' })}>Report an issue</button>
      </p>
    </>
  )
}

function LearningTab({ ctx, d }) {
  const { setModal, openMeeting, openCheckout, notify, go } = ctx
  const eligible = new Map(d.eligible.map((e) => [e.class_id, e.enrollment_id]))
  const pending = d.bookings.filter((b) => b.status === 'pending_payment')
  const confirmed = d.bookings.filter((b) => b.status === 'confirmed')
  const other = d.bookings.filter((b) => ['cancelled', 'expired'].includes(b.status))

  async function join(s) {
    try { openMeeting(await api.post(`/sessions/${s.id}/join`)) } catch (e) { notify(e.message, 'error') }
  }
  function cancel(b) {
    setModal({
      type: 'confirm', title: 'Cancel this booking?',
      message: b.status === 'confirmed' ? 'If you paid, a refund will be queued (bookings can be cancelled until the cutoff before the next session).' : 'Your seat reservation will be released.',
      confirmLabel: 'Cancel booking',
      onConfirm: async () => { await api.post(`/bookings/${b.id}/cancel`, {}); notify('Booking cancelled.', 'success') },
    })
  }

  return (
    <>
      {(!d.user.email_verified || d.user.verification_status !== 'approved') && (
        <section className="dashboard-panel verify-panel" style={{ marginBottom: 22 }}>
          <span className="eyebrow">ACCOUNT VERIFICATION</span>
          <Verification ctx={ctx} />
        </section>
      )}
      {d.user.teach_status === 'pending' && <div className="notice">Your teaching application is awaiting administrator approval. You can still enrol in classes.</div>}

      <div className="stat-grid">
        <Stat label="Upcoming classes" value={d.stats.upcoming_classes} />
        <Stat label="Past classes" value={d.stats.past_classes} />
        <Stat label="Awaiting payment" value={d.stats.pending_payments} />
        <Stat label="Total spent" value={money(d.stats.total_spent)} />
      </div>

      <div className="dashboard-grid">
        <section className="dashboard-panel">
          <span className="eyebrow">COMING UP</span>
          <h2>Upcoming sessions</h2>
          {d.upcoming_sessions.length ? d.upcoming_sessions.map((s) => (
            <article className="dashboard-item" key={s.id}>
              <h3>{s.class_title}</h3>
              <p>{fmtDate(s.starts_at)}</p>
              <button className="button-light" onClick={() => join(s)}>Join session ↗</button>
            </article>
          )) : <Empty>No upcoming sessions. Book a class to get started.</Empty>}
          <button className="button-primary" onClick={() => go('browse')}>Browse classes</button>
        </section>

        <section className="dashboard-panel">
          <span className="eyebrow">YOUR LEARNING</span>
          <h2>My classes</h2>
          {pending.map((b) => (
            <article className="dashboard-item" key={b.id} data-testid="pending-booking">
              <h3>{b.title}</h3>
              <p>{money(b.price)} · <Pill value="pending_payment" /> {b.hold_expires_at ? `· held until ${fmtDate(b.hold_expires_at)}` : ''}</p>
              <button className="button-primary" onClick={() => openCheckout(b)}>Complete payment</button>{' '}
              <button className="button-light" onClick={() => cancel(b)}>Cancel</button>
            </article>
          ))}
          {confirmed.length ? confirmed.map((b) => (
            <article className="dashboard-item" key={b.id}>
              <h3>{b.title}</h3>
              <p>{b.teacher} · {b.next_session_at ? `Next: ${fmtDate(b.next_session_at)}` : 'Completed'} <Pill value={b.next_session_at ? 'confirmed' : 'completed'} /></p>
              {eligible.has(b.class_id) && <button className="button-light" onClick={() => setModal({ type: 'review', enrollmentId: eligible.get(b.class_id), title: b.title })}>Review class</button>}{' '}
              {b.next_session_at && <button className="button-light" onClick={() => cancel(b)}>Cancel booking</button>}
              {' '}<button className="button-light" onClick={() => setModal({ type: 'details', id: b.class_id })}>View class</button>
            </article>
          )) : !pending.length && <Empty>You haven&apos;t joined any classes yet.</Empty>}
          {other.length > 0 && (
            <details className="history"><summary>Cancelled / expired ({other.length})</summary>
              {other.map((b) => <p key={b.id} className="muted-text">{b.title} — <Pill value={b.status} /> {b.cancel_reason || ''}</p>)}
            </details>
          )}
        </section>

        <section className="dashboard-panel">
          <span className="eyebrow">MONEY</span>
          <h2>Payment history</h2>
          {d.payments.length ? d.payments.map((p) => (
            <article className="dashboard-item" key={p.id}>
              <h3>{p.class_title}</h3>
              <p>{money(p.amount)} · <Pill value={p.status} /> {p.is_mock ? '· test payment' : ''}</p>
              <p>{fmtDate(p.paid_at || p.created_at)}{p.receipt_no ? ` · receipt ${p.receipt_no}` : ''}{p.failure_reason ? ` · ${p.failure_reason}` : ''}</p>
            </article>
          )) : <Empty>No payments yet.</Empty>}
        </section>

        <section className="dashboard-panel">
          <span className="eyebrow">ACTIVITY</span>
          <h2>Learning activity</h2>
          <div className="stat-grid compact">
            <Stat label="Classes joined" value={d.learning_activity.classes_joined} />
            <Stat label="Sessions attended" value={d.learning_activity.sessions_attended} />
            <Stat label="Hours learned" value={d.learning_activity.hours_learned} />
            <Stat label="Reviews written" value={d.learning_activity.reviews_written} />
          </div>
        </section>
      </div>
    </>
  )
}

function ProfileTab({ ctx, d }) {
  const { user, setModal } = ctx
  return (
    <div className="dashboard-grid">
      <section className="dashboard-panel">
        <span className="eyebrow">YOU</span>
        <h2>Profile</h2>
        {user.photo_url && <img className="avatar" alt="Profile" src={`${import.meta.env.VITE_API_URL || ''}${user.photo_url}`} />}
        <p className="muted-text"><strong>{user.name}</strong><br />{user.email}{user.phone ? ` · ${user.phone}` : ''}</p>
        <p className="muted-text">{user.college}{user.course ? ` · ${user.course}` : ''}{user.academic_year ? ` · ${user.academic_year}` : ''}</p>
        <p className="muted-text">Languages: {user.preferred_languages.join(', ') || '—'}<br />Learning: {user.skills_to_learn.join(', ') || '—'}<br />Teaching: {user.skills_to_teach.join(', ') || '—'}</p>
        {user.bio && <p className="muted-text">{user.bio}</p>}
        <button className="button-primary" onClick={() => setModal({ type: 'profile' })}>Edit profile</button>
      </section>
      <section className="dashboard-panel">
        <span className="eyebrow">TRUST</span>
        <h2>Verification</h2>
        <Verification ctx={ctx} />
      </section>
      <section className="dashboard-panel" style={{ gridColumn: '1 / -1' }}>
        <span className="eyebrow">INBOX</span>
        <h2>Recent notifications</h2>
        {d.notifications.length ? d.notifications.map((n) => (
          <article className="dashboard-item" key={n.id}><h3>{n.title}{!n.is_read && <span className="dot" />}</h3><p>{n.body}</p><p>{fmtDate(n.created_at)}</p></article>
        )) : <Empty>No notifications yet.</Empty>}
      </section>
    </div>
  )
}

function Stat({ label, value }) {
  return <div className="stat"><strong>{value}</strong><span>{label}</span></div>
}

/* ---------------- teaching ---------------- */
function TeachingTab({ ctx }) {
  const { version, setModal } = ctx
  const t = useAsync(() => api.get('/dashboard/teacher'), [version])
  if (t.loading && !t.data) return <Spinner label="Loading teaching dashboard…" />
  if (t.error) return <ErrorBox error={t.error} onRetry={t.reload} />
  const d = t.data

  if (!d.is_teacher) {
    const app = d.application
    return (
      <section className="dashboard-panel">
        <span className="eyebrow">TEACH ON EURECAA</span>
        <h2>Teacher application <Pill value={d.application_status} /></h2>
        {d.application_status === 'none' && <p className="muted-text">Share what you know with other students. Apply to teach — an administrator will review your application.</p>}
        {d.application_status === 'pending' && <p className="muted-text">Your application is awaiting administrator review (submitted {fmtDate(app.applied_at)}). You&apos;ll be notified of the decision.</p>}
        {d.application_status === 'rejected' && <p className="muted-text">Your application was not approved{app.rejection_reason ? `: ${app.rejection_reason}` : ''}. You may update your details and apply again.</p>}
        {app && <p className="muted-text">{app.designation}, {app.institution} · {app.intended_skills.join(', ')}</p>}
        {['none', 'rejected'].includes(d.application_status) && <button className="button-primary" onClick={() => setModal({ type: 'apply' })}>{d.application_status === 'none' ? 'Apply to teach' : 'Re-apply'}</button>}
      </section>
    )
  }
  return <TeacherApproved ctx={ctx} d={d} />
}

function TeacherApproved({ ctx, d }) {
  const { setModal, notify, openMeeting } = ctx
  const e = d.earnings
  const act = (fn, msg) => async () => { try { await fn(); ctx.bump(); notify(msg, 'success') } catch (err) { notify(err.message, 'error') } }

  async function join(s) {
    try { openMeeting(await api.post(`/sessions/${s.id}/join`)) } catch (err) { notify(err.message, 'error') }
  }

  return (
    <>
      <div className="stat-grid">
        <Stat label="Classes" value={d.stats.classes_total} />
        <Stat label="Published" value={d.stats.classes_published} />
        <Stat label="Students enrolled" value={d.stats.students_enrolled} />
        <Stat label="Upcoming sessions" value={d.stats.upcoming_sessions} />
      </div>
      <div className="dashboard-grid">
        <section className="dashboard-panel">
          <span className="eyebrow">YOUR TEACHING</span>
          <h2>My masterclasses</h2>
          {d.classes.length ? d.classes.map((c) => (
            <article className="dashboard-item" key={c.id} data-testid="teacher-class">
              <h3>{c.title} <Pill value={c.status} /></h3>
              <p>{c.enrolled}{c.capacity ? `/${c.capacity}` : ''} learners · {money(c.price)} · {c.language}</p>
              <p>{c.next_session_at ? `Next: ${fmtDate(c.next_session_at)}` : 'No upcoming session'}</p>
              <div className="inline-actions">
                <button className="button-light" onClick={() => setModal({ type: 'students', classId: c.id, title: c.title })}>Students</button>
                {!['cancelled', 'completed'].includes(c.status) && <>
                  <button className="button-light" onClick={() => setModal({ type: 'classForm', cls: c })}>Edit</button>
                  <button className="button-light" onClick={() => setModal({ type: 'datetime', title: 'Add a session', confirmLabel: 'Add session', success: 'Session added.', onSubmit: (iso) => api.post(`/classes/${c.id}/schedules`, { starts_at: iso }) })}>Add session</button>
                  {c.status === 'published'
                    ? <button className="button-light" onClick={act(() => api.post(`/classes/${c.id}/unpublish`), 'Class unpublished.')}>Unpublish</button>
                    : <button className="button-light" onClick={act(() => api.post(`/classes/${c.id}/publish`), 'Class published.')}>Publish</button>}
                  <button className="button-light" onClick={() => setModal({ type: 'reason', title: `Cancel “${c.title}”?`, message: 'Enrolled students will be refunded and notified.', label: 'Reason for cancelling', confirmLabel: 'Cancel class', success: 'Class cancelled.', onSubmit: (reason) => api.post(`/classes/${c.id}/cancel`, { reason }) })}>Cancel class</button>
                </>}
              </div>
            </article>
          )) : <Empty>You haven&apos;t published any classes yet.</Empty>}
          <button className="button-primary" onClick={() => setModal({ type: 'classForm' })}>+ Publish a class</button>
        </section>

        <section className="dashboard-panel">
          <span className="eyebrow">COMING UP</span>
          <h2>Upcoming sessions</h2>
          {d.upcoming_sessions.length ? d.upcoming_sessions.map((s) => (
            <article className="dashboard-item" key={s.id}>
              <h3>{s.class_title}</h3>
              <p>{fmtDate(s.starts_at)}</p>
              <div className="inline-actions">
                <button className="button-light" onClick={() => join(s)}>Open meeting ↗</button>
                <button className="button-light" onClick={() => setModal({ type: 'datetime', title: 'Reschedule session', confirmLabel: 'Reschedule', success: 'Session rescheduled; students were notified.', onSubmit: (iso) => api.patch(`/sessions/${s.id}`, { starts_at: iso }) })}>Reschedule</button>
                <button className="button-light" onClick={() => setModal({ type: 'reason', title: 'Cancel this session?', label: 'Reason (students will see it)', confirmLabel: 'Cancel session', success: 'Session cancelled.', onSubmit: (reason) => api.post(`/sessions/${s.id}/cancel`, { reason }) })}>Cancel</button>
              </div>
            </article>
          )) : <Empty>No upcoming sessions.</Empty>}
        </section>

        <section className="dashboard-panel">
          <span className="eyebrow">EARNINGS</span>
          <h2>Earnings &amp; payouts</h2>
          <div className="stat-grid compact">
            <Stat label="Gross sales" value={money(e.gross_sales)} />
            <Stat label="Net earned" value={money(e.net_earned)} />
            <Stat label="Paid out" value={money(e.paid_out)} />
            <Stat label="Balance available" value={money(e.balance_available)} />
          </div>
          {d.payouts.length ? d.payouts.map((p) => (
            <article className="dashboard-item" key={p.id}><h3>{money(p.amount)} <Pill value={p.status} /></h3><p>{fmtDate(p.paid_at || p.created_at)}{p.reference ? ` · ref ${p.reference}` : ''}</p></article>
          )) : <Empty>No payouts yet.</Empty>}
        </section>

        <section className="dashboard-panel">
          <span className="eyebrow">ACTIVITY</span>
          <h2>Teaching activity</h2>
          <div className="stat-grid compact">
            <Stat label="Sessions taught" value={d.teaching_activity.sessions_taught} />
            <Stat label="Hours taught" value={d.teaching_activity.hours_taught} />
            <Stat label="Avg rating" value={d.teaching_activity.average_rating ?? '—'} />
            <Stat label="Reviews" value={d.teaching_activity.review_count} />
          </div>
        </section>
      </div>
    </>
  )
}
