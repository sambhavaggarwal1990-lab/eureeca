import { useState } from 'react'
import { api } from '../api'
import Checkout from './Checkout'
import { ErrorBox, MediaGallery, Pill, Spinner, fmtDate, fmtSize, minLocalDateTime, money, splitList, toIso, useAction, useAsync } from './ui'

// Mirrors the server's rule: a Google Meet link must carry a real meeting code (the server is the authority).
const MEET_CODE = /^https:\/\/meet\.google\.com\/(?:[a-z]{3}-[a-z]{4}-[a-z]{3}|lookup\/[A-Za-z0-9_-]+)(?:\?[A-Za-z0-9=&_%.-]*)?$/

export default function ModalHost({ ctx, modal, close }) {
  const wide = ['details', 'students', 'doc'].includes(modal.type)
  return (
    <div className="modal-backdrop" onClick={close}>
      <div className={`modal-card ${wide ? 'modal-wide' : ''}`} role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()}>
        <div className="modal-heading">
          <strong>EURECAA</strong>
          <button className="button-ghost" onClick={close} aria-label="Close dialog">×</button>
        </div>
        <ModalBody ctx={ctx} modal={modal} close={close} />
      </div>
    </div>
  )
}

function ModalBody({ ctx, modal, close }) {
  switch (modal.type) {
    case 'details': return <ClassDetails ctx={ctx} classId={modal.id} close={close} />
    case 'checkout': return <Checkout ctx={ctx} booking={modal.booking} close={close} />
    case 'classForm': return <ClassForm ctx={ctx} cls={modal.cls} close={close} />
    case 'review': return <ReviewForm ctx={ctx} modal={modal} close={close} />
    case 'profile': return <ProfileForm ctx={ctx} close={close} />
    case 'apply': return <ApplyForm ctx={ctx} close={close} />
    case 'report': return <ReportForm ctx={ctx} close={close} />
    case 'students': return <Students modal={modal} />
    case 'datetime': return <DateTimeForm ctx={ctx} modal={modal} close={close} />
    case 'reason': return <ReasonForm modal={modal} close={close} ctx={ctx} />
    case 'confirm': return <ConfirmBox modal={modal} close={close} ctx={ctx} />
    case 'doc': return <DocViewer modal={modal} />
    default: return null
  }
}

/* ---------------- class details + enroll ---------------- */
function ClassDetails({ ctx, classId, close }) {
  const { user, notify, go, setModal, bump } = ctx
  const cls = useAsync(() => api.get(`/classes/${classId}`), [classId])
  const reviews = useAsync(() => api.get(`/classes/${classId}/reviews`, { page_size: 5 }), [classId])
  const [teacher, setTeacher] = useState(null)
  const [busy, run] = useAction()
  const [err, setErr] = useState('')

  if (cls.loading) return <Spinner label="Loading class…" />
  if (cls.error) return <ErrorBox error={cls.error} onRetry={cls.reload} />
  const c = cls.data
  const full = c.is_full
  const upcoming = c.schedules.filter((s) => s.status === 'scheduled' && new Date(s.starts_at) > new Date())

  async function enroll() {
    setErr('')
    if (!user) { close(); ctx.openAuth(false); return }
    if (!user.can_book) {
      setErr(!user.email_verified ? 'Please verify your email first (see your dashboard).' : 'Your student verification is not complete yet (see your dashboard).')
      return
    }
    try {
      const booking = await run(() => api.post('/bookings', { class_id: c.id }))
      bump()
      setModal({ type: 'checkout', booking })
    } catch (e) {
      setErr(e.message)
    }
  }

  async function loadTeacher() {
    try { setTeacher(await api.get(`/teachers/${c.teacher_id}`)) } catch (e) { notify(e.message, 'error') }
  }

  async function join(sessionId) {
    try {
      const s = await api.post(`/sessions/${sessionId}/join`)
      ctx.openMeeting(s)
    } catch (e) { setErr(e.message) }
  }

  return (
    <div className="class-details">
      <div className="class-details-top">
        <span className="skill-tag">{c.skill}</span>
        <span className="class-details-rating">★ {c.rating ?? 'New'}{c.review_count ? ` (${c.review_count})` : ''}</span>
      </div>
      <h2>{c.title}</h2>
      <p className="class-details-teacher">
        Taught by <strong>{c.teacher}</strong> · {c.college}{' '}
        <button type="button" className="link-button" onClick={loadTeacher}>About the educator</button>
      </p>
      {teacher && (
        <div className="educator-box" data-testid="educator-box">
          <strong>{teacher.name}</strong> · {teacher.designation}, {teacher.institution}
          {teacher.bio && <p>{teacher.bio}</p>}
          <p>Languages: {teacher.languages?.join(', ') || '—'} · Skills: {teacher.skills?.join(', ') || '—'}</p>
          <p>{teacher.published_classes} published class(es) · ★ {teacher.rating ?? 'New'}</p>
        </div>
      )}
      <div className="class-details-description"><p>{c.description}</p></div>
      <MediaGallery items={c.media} />

      <div className="class-details-facts">
        <div><span> LANGUAGE </span><strong>{c.language}</strong></div>
        <div><span> DURATION </span><strong>{c.duration_minutes} min</strong></div>
        <div><span> SESSIONS </span><strong>{c.sessions_count}</strong></div>
        <div><span> SEATS LEFT </span><strong>{c.capacity ? c.seats_left : 'Open'}</strong></div>
      </div>

      <h3 className="sub-heading">Schedule</h3>
      {c.schedule_text && <p className="muted-text">{c.schedule_text}</p>}
      {upcoming.length ? (
        <ul className="plain-list">
          {upcoming.map((s) => (
            <li key={s.id}>
              {fmtDate(s.starts_at)}
              {s.meeting_url && <> · <button type="button" className="link-button" onClick={() => join(s.id)}>Join</button></>}
            </li>
          ))}
        </ul>
      ) : <p className="muted-text">No upcoming sessions.</p>}

      <h3 className="sub-heading">Reviews</h3>
      {reviews.loading ? <Spinner /> : reviews.data?.items?.length ? (
        <ul className="plain-list">
          {reviews.data.items.map((r) => (
            <li key={r.id}>{'★'.repeat(r.rating)} <strong>{r.student}</strong> — {r.text}</li>
          ))}
        </ul>
      ) : <p className="muted-text">No reviews yet.</p>}

      <div className="class-details-bottom">
        <div className="class-details-price"><span>CLASS FEE</span><strong className="price">{money(c.price)}</strong></div>
        {ctx.config?.payments_are_mock && <p className="form-footnote">Test-mode checkout: no real payment is collected.</p>}
      </div>

      {err && <p className="form-error" role="alert">{err}</p>}
      {c.viewer.is_owner ? (
        <p className="muted-text">This is your class.</p>
      ) : c.viewer.is_enrolled ? (
        <p className="notice-inline">You&apos;re enrolled in this class. Find your joining links on your dashboard.</p>
      ) : (
        <button className="button-primary form-submit" disabled={busy || full || c.status !== 'published'} onClick={enroll}>
          {busy ? 'Please wait...' : full ? 'Class is full' : c.status !== 'published' ? 'Not open for booking' : user ? 'Book this class →' : 'Sign in to book →'}
        </button>
      )}
    </div>
  )
}

/* ---------------- publish / edit class ---------------- */
function ClassForm({ ctx, cls, close }) {
  const { config, categories, notify, bump } = ctx
  const editing = Boolean(cls)
  const [error, setError] = useState('')
  const [busy, run] = useAction()
  const [media, setMedia] = useState(cls?.media || []) // attachments already stored (edit mode)
  const [staged, setStaged] = useState([]) // files picked while creating; uploaded right after the class exists
  const [mediaBusy, setMediaBusy] = useState(false)
  const skills = categories.flatMap((c) => c.skills.map((s) => s.name))
  // The server publishes its limits (GET /config). These fallbacks match the product rules.
  const min = config?.min_class_price ?? 59
  const max = config?.max_class_price ?? 199
  const maxSeats = config?.max_capacity ?? 10
  const maxSessions = config?.max_sessions ?? 10
  const maxMedia = config?.max_media ?? 5
  const mediaMb = config?.media_max_mb ?? 3
  const meetRequired = config?.meeting_link_required ?? true
  const slotsLeft = maxMedia - media.length - staged.length

  const uploadOne = (classId, file) => {
    const fd = new FormData()
    fd.append('file', file)
    return api.upload(`/classes/${classId}/media`, fd)
  }

  async function pickFiles(e) {
    const picked = Array.from(e.target.files || [])
    e.target.value = '' // lets the same file be picked again
    setError('')
    if (!picked.length) return
    if (picked.length > slotsLeft) {
      setError(`A class can have ${maxMedia} attachments (${Math.max(slotsLeft, 0)} left).`)
      return
    }
    const tooBig = picked.find((f) => f.size > mediaMb * 1024 * 1024)
    if (tooBig) {
      setError(`“${tooBig.name}” is larger than ${mediaMb} MB.`)
      return
    }
    if (!editing) {
      setStaged((list) => [...list, ...picked])
      return
    }
    setMediaBusy(true)
    try {
      for (const file of picked) {
        const updated = await uploadOne(cls.id, file)
        setMedia(updated.media)
      }
      bump()
    } catch (err) {
      setError(err.message)
    } finally {
      setMediaBusy(false)
    }
  }

  async function removeStored(m) {
    setMediaBusy(true)
    setError('')
    try {
      const updated = await api.del(`/classes/${cls.id}/media/${m.id}`)
      setMedia(updated.media)
      bump()
    } catch (err) {
      setError(err.message)
    } finally {
      setMediaBusy(false)
    }
  }

  async function submit(e) {
    e.preventDefault()
    setError('')
    const f = Object.fromEntries(new FormData(e.currentTarget))
    const publish = e.nativeEvent.submitter?.dataset.publish !== 'false'
    const link = (f.meeting_url || '').trim()
    const body = {
      title: f.title, description: f.description, skill: f.skill, language: f.language, price: String(f.price),
      duration_minutes: Number(f.duration_minutes), capacity: Number(f.capacity),
      schedule_text: f.schedule_text || null, meeting_url: link || null, calendar_url: f.calendar_url || null,
    }
    try {
      const price = Number(f.price)
      if (!Number.isFinite(price) || price < min || price > max) throw new Error(`Price must be between ₹${min} and ₹${max}.`)
      if (!Number.isInteger(body.capacity) || body.capacity < 1 || body.capacity > maxSeats) {
        throw new Error(`Available seats must be a whole number from 1 to ${maxSeats}.`)
      }
      if (!editing) {
        const n = Number(f.sessions_count)
        if (!Number.isInteger(n) || n < 1 || n > maxSessions) throw new Error(`Number of sessions must be from 1 to ${maxSessions}.`)
      }
      if (link.startsWith('https://meet.google.com/') && !MEET_CODE.test(link)) {
        throw new Error('That Google Meet link looks incomplete. It should look like https://meet.google.com/abc-defg-hij')
      }
      if (meetRequired && !link && (editing ? cls.status === 'published' : publish)) {
        throw new Error('Add your Google Meet link to publish this class. You can save a draft without it.')
      }
      if (editing) {
        await run(() => api.patch(`/classes/${cls.id}`, body))
        notify('Class updated.', 'success')
      } else {
        body.sessions_count = Number(f.sessions_count)
        if (f.first_session_at) body.first_session_at = toIso(f.first_session_at)
        else if (publish) throw new Error('Choose the date and time of the first session to publish.')
        body.publish = publish
        const failed = await run(async () => {
          const created = await api.post('/classes', body)
          const problems = []
          for (const file of staged) {
            try {
              await uploadOne(created.id, file)
            } catch (err) {
              problems.push(`${file.name}: ${err.message}`)
            }
          }
          return problems
        })
        if (failed.length) {
          notify(`Class saved, but ${failed.length} attachment(s) failed (${failed[0]}). Open Edit to add them again.`, 'error')
        } else {
          notify(publish ? 'Your class has been published!' : 'Draft saved.', 'success')
        }
      }
      bump()
      close()
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <>
      <h2>{editing ? 'Edit class' : 'Publish a masterclass'}</h2>
      <form onSubmit={submit}>
        <label htmlFor="cf-title">Class title</label>
        <input id="cf-title" name="title" required minLength={6} defaultValue={cls?.title} />

        <div className="field-row">
          <div>
            <label htmlFor="cf-skill">Skill</label>
            <select id="cf-skill" name="skill" defaultValue={cls?.skill || skills[0]}>
              {skills.map((s) => <option key={s}>{s}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="cf-lang">Language</label>
            <select id="cf-lang" name="language" defaultValue={cls?.language || 'English'}>
              {(config?.languages || ['English']).map((l) => <option key={l}>{l}</option>)}
            </select>
          </div>
        </div>

        <label htmlFor="cf-desc">Description</label>
        <textarea id="cf-desc" name="description" required minLength={20} defaultValue={cls?.description} />

        <label htmlFor="cf-media">Photos &amp; attachments (optional)</label>
        <input id="cf-media" type="file" multiple accept="image/png,image/jpeg,image/webp,application/pdf"
          disabled={mediaBusy || busy || slotsLeft <= 0} onChange={pickFiles} />
        <small className="field-hint">
          PNG, JPG, WebP or PDF · up to {mediaMb} MB each · {Math.max(slotsLeft, 0)} of {maxMedia} slots left.
          They show under the description on your class page.{editing ? ' Changes here are saved immediately.' : ''}
        </small>
        {(media.length > 0 || staged.length > 0) && (
          <ul className="media-list">
            {media.map((m) => (
              <li key={m.id}>
                <span>{m.is_image ? '🖼️' : '📄'} {m.name} <small>{fmtSize(m.size)}</small></span>
                <button type="button" className="link-button" disabled={mediaBusy} onClick={() => removeStored(m)}>Remove</button>
              </li>
            ))}
            {staged.map((file, i) => (
              <li key={`${file.name}-${i}`}>
                <span>{file.type === 'application/pdf' ? '📄' : '🖼️'} {file.name} <small>{fmtSize(file.size)} · uploads when you save</small></span>
                <button type="button" className="link-button" onClick={() => setStaged((list) => list.filter((_, j) => j !== i))}>Remove</button>
              </li>
            ))}
          </ul>
        )}

        <div className="field-row">
          <div>
            <label htmlFor="cf-price">Price (₹{min}–₹{max})</label>
            <input id="cf-price" name="price" type="number" min={min} max={max} step="1" defaultValue={cls?.price ? Number(cls.price) : 99} required />
          </div>
          <div>
            <label htmlFor="cf-duration">Duration (minutes)</label>
            <input id="cf-duration" name="duration_minutes" type="number" min="15" max="480" defaultValue={cls?.duration_minutes || 60} required />
          </div>
        </div>

        <div className="field-row">
          <div>
            <label htmlFor="cf-seats">Available seats (1–{maxSeats})</label>
            <input id="cf-seats" name="capacity" type="number" min="1" max={maxSeats} step="1" defaultValue={cls?.capacity || maxSeats} required />
          </div>
          {!editing && (
            <div>
              <label htmlFor="cf-sessions">Number of sessions (1–{maxSessions})</label>
              <input id="cf-sessions" name="sessions_count" type="number" min="1" max={maxSessions} step="1" defaultValue="2" required />
            </div>
          )}
        </div>

        {!editing && (
          <>
            <label htmlFor="cf-first">First session (date &amp; time)</label>
            <input id="cf-first" name="first_session_at" type="datetime-local" min={minLocalDateTime()} />
            <small className="field-hint">Further sessions repeat weekly at the same time. You can add or reschedule sessions later.</small>
          </>
        )}

        <label htmlFor="cf-when">Schedule note</label>
        <input id="cf-when" name="schedule_text" placeholder="Saturdays, 6 PM IST" defaultValue={cls?.schedule_text || ''} />

        <label htmlFor="cf-meet">Google Meet link{meetRequired ? ' (needed to publish)' : ''}</label>
        <input id="cf-meet" name="meeting_url" type="url" placeholder="https://meet.google.com/abc-defg-hij" defaultValue={cls?.meeting_url || ''} />
        <small className="field-hint">
          Free with any Gmail account: open{' '}
          <a href="https://meet.google.com/new" target="_blank" rel="noopener noreferrer">meet.google.com/new</a>,
          create a meeting for later, copy its link and paste it here. Only you and enrolled students ever see it.
          Zoom, Teams and Jitsi links also work.
        </small>

        <label htmlFor="cf-cal">Calendar link (optional)</label>
        <input id="cf-cal" name="calendar_url" type="url" defaultValue={cls?.calendar_url || ''} />

        {error && <p className="form-error" role="alert">{error}</p>}
        {editing ? (
          <button className="button-primary form-submit" disabled={busy || mediaBusy}>{busy ? 'Saving…' : 'Save changes'}</button>
        ) : (
          <div className="mock-actions">
            <button className="button-primary" disabled={busy} data-publish="true">{busy ? 'Publishing...' : 'Publish class'}</button>
            <button className="button-light" type="submit" disabled={busy} data-publish="false">Save as draft</button>
          </div>
        )}
      </form>
    </>
  )
}

/* ---------------- review ---------------- */
function ReviewForm({ ctx, modal, close }) {
  const [error, setError] = useState('')
  const [busy, run] = useAction()
  async function submit(e) {
    e.preventDefault()
    const f = Object.fromEntries(new FormData(e.currentTarget))
    try {
      await run(() => api.post('/reviews', { enrollment_id: modal.enrollmentId, rating: Number(f.rating), comment: f.comment }))
      ctx.bump()
      ctx.notify('Thank you for reviewing this class!', 'success')
      close()
    } catch (err) { setError(err.message) }
  }
  return (
    <>
      <h2>Review {modal.title}</h2>
      <form onSubmit={submit}>
        <label htmlFor="rv-rating">Your rating</label>
        <select id="rv-rating" name="rating" defaultValue="5">
          {[5, 4, 3, 2, 1].map((n) => <option key={n} value={n}>{n} stars</option>)}
        </select>
        <label htmlFor="rv-comment">Your review</label>
        <textarea id="rv-comment" name="comment" required minLength={5} />
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="button-primary form-submit" disabled={busy}>{busy ? 'Submitting…' : 'Submit review'}</button>
      </form>
    </>
  )
}

/* ---------------- profile ---------------- */
function ProfileForm({ ctx, close }) {
  const { user, setUser, config, notify } = ctx
  const [langs, setLangs] = useState(user.preferred_languages || [])
  const [error, setError] = useState('')
  const [busy, run] = useAction()
  async function submit(e) {
    e.preventDefault()
    const f = Object.fromEntries(new FormData(e.currentTarget))
    try {
      const body = {
        full_name: f.name, phone: f.phone, college: f.college, course: f.course, academic_year: f.year,
        bio: f.bio || undefined, preferred_languages: langs,
        skills_to_learn: splitList(f.learn, 3), skills_to_teach: splitList(f.teach, 3),
      }
      if (splitList(f.learn, 4).length > 3 || splitList(f.teach, 4).length > 3) throw new Error('List at most three skills in each field.')
      const res = await run(() => api.patch('/users/me', body))
      setUser(res)
      notify('Profile updated.', 'success')
      close()
    } catch (err) { setError(err.message) }
  }
  async function photo(e) {
    const file = e.target.files?.[0]
    if (!file) return
    const form = new FormData()
    form.set('file', file)
    try {
      setUser(await run(() => api.upload('/profiles/me/photo', form)))
      notify('Photo updated.', 'success')
    } catch (err) { setError(err.message) }
  }
  return (
    <>
      <h2>Edit profile</h2>
      <form onSubmit={submit}>
        <label htmlFor="pf-photo">Profile photo (PNG/JPG/WEBP, max 2 MB)</label>
        <input id="pf-photo" type="file" accept="image/png,image/jpeg,image/webp" onChange={photo} />
        <label htmlFor="pf-name">Full name</label>
        <input id="pf-name" name="name" required minLength={2} defaultValue={user.name} />
        <label htmlFor="pf-phone">Phone (10 digits)</label>
        <input id="pf-phone" name="phone" required pattern="[6-9][0-9]{9}" defaultValue={user.phone || ''} />
        <label htmlFor="pf-college">College</label>
        <input id="pf-college" name="college" required defaultValue={user.college || ''} />
        <div className="field-row">
          <div><label htmlFor="pf-course">Course</label><input id="pf-course" name="course" defaultValue={user.course || ''} /></div>
          <div><label htmlFor="pf-year">Academic year</label><input id="pf-year" name="year" defaultValue={user.academic_year || ''} /></div>
        </div>
        <label>Preferred languages</label>
        <div className="chip-row">
          {(config?.languages || []).map((l) => (
            <button type="button" key={l} className={`category-chip ${langs.includes(l) ? 'active' : ''}`} aria-pressed={langs.includes(l)} onClick={() => setLangs((c) => (c.includes(l) ? c.filter((x) => x !== l) : [...c, l]))}>{l}</button>
          ))}
        </div>
        <label htmlFor="pf-learn">Skills to learn (up to 3, comma separated)</label>
        <input id="pf-learn" name="learn" defaultValue={user.skills_to_learn.join(', ')} />
        <label htmlFor="pf-teach">Skills to teach (up to 3, comma separated)</label>
        <input id="pf-teach" name="teach" defaultValue={user.skills_to_teach.join(', ')} />
        <label htmlFor="pf-bio">About you</label>
        <textarea id="pf-bio" name="bio" maxLength={1000} defaultValue={user.bio || ''} />
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="button-primary form-submit" disabled={busy}>{busy ? 'Saving…' : 'Save profile'}</button>
      </form>
    </>
  )
}

/* ---------------- apply to teach ---------------- */
function ApplyForm({ ctx, close }) {
  const [error, setError] = useState('')
  const [busy, run] = useAction()
  async function submit(e) {
    e.preventDefault()
    const f = Object.fromEntries(new FormData(e.currentTarget))
    try {
      const intended = splitList(f.skills, 10)
      if (!intended.length) throw new Error('List at least one skill you intend to teach.')
      await run(() => api.post('/teachers/apply', {
        institution: f.institution, designation: f.designation, qualifications: f.qualifications || null,
        intended_skills: intended, faculty_email: f.faculty_email || null,
      }))
      const me = await api.get('/auth/me')
      ctx.setUser(me)
      ctx.bump()
      ctx.notify('Application submitted. An administrator will review it.', 'success')
      close()
    } catch (err) { setError(err.message) }
  }
  return (
    <>
      <h2>Apply to teach</h2>
      <p className="muted-text">Share a little about yourself. An administrator reviews every application.</p>
      <form onSubmit={submit}>
        <label htmlFor="ap-inst">Institution</label>
        <input id="ap-inst" name="institution" required defaultValue={ctx.user.college || ''} />
        <label htmlFor="ap-desig">Designation</label>
        <input id="ap-desig" name="designation" required placeholder="Final-year student / Assistant Professor" />
        <label htmlFor="ap-qual">Qualifications / relevant experience</label>
        <textarea id="ap-qual" name="qualifications" />
        <label htmlFor="ap-skills">Skills you intend to teach (comma separated)</label>
        <input id="ap-skills" name="skills" required placeholder="Python, Design" />
        <label htmlFor="ap-fac">Faculty reference email (optional)</label>
        <input id="ap-fac" name="faculty_email" type="email" />
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="button-primary form-submit" disabled={busy}>{busy ? 'Submitting…' : 'Submit application'}</button>
      </form>
    </>
  )
}

/* ---------------- report an issue ---------------- */
function ReportForm({ ctx, close }) {
  const [error, setError] = useState('')
  const [busy, run] = useAction()
  async function submit(e) {
    e.preventDefault()
    const f = Object.fromEntries(new FormData(e.currentTarget))
    try {
      await run(() => api.post('/contact/report', { category: f.category, subject: f.subject, description: f.description }))
      ctx.notify('Thanks — your report has been sent to our team.', 'success')
      close()
    } catch (err) { setError(err.message) }
  }
  return (
    <>
      <h2>Report an issue</h2>
      <form onSubmit={submit}>
        <label htmlFor="rp-cat">What is it about?</label>
        <select id="rp-cat" name="category" defaultValue="technical">
          <option value="class">A class</option><option value="user">A user</option><option value="payment">A payment</option>
          <option value="technical">Something not working</option><option value="other">Other</option>
        </select>
        <label htmlFor="rp-sub">Subject</label>
        <input id="rp-sub" name="subject" required minLength={3} />
        <label htmlFor="rp-desc">What happened?</label>
        <textarea id="rp-desc" name="description" required minLength={10} />
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="button-primary form-submit" disabled={busy}>{busy ? 'Sending…' : 'Send report'}</button>
      </form>
    </>
  )
}

/* ---------------- enrolled students ---------------- */
function Students({ modal }) {
  const s = useAsync(() => api.get(`/classes/${modal.classId}/students`), [modal.classId])
  return (
    <>
      <h2>Students in {modal.title}</h2>
      {s.loading ? <Spinner /> : s.error ? <ErrorBox error={s.error} onRetry={s.reload} /> : s.data.length ? (
        <ul className="plain-list">
          {s.data.map((x) => <li key={x.enrollment_id}><strong>{x.name}</strong> · {x.college}{x.course ? ` · ${x.course}` : ''} · joined {fmtDate(x.enrolled_at)}</li>)}
        </ul>
      ) : <p className="muted-text">No students have enrolled yet.</p>}
    </>
  )
}

/* ---------------- generic dialogs ---------------- */
function DateTimeForm({ ctx, modal, close }) {
  const [error, setError] = useState('')
  const [busy, run] = useAction()
  async function submit(e) {
    e.preventDefault()
    const f = Object.fromEntries(new FormData(e.currentTarget))
    try {
      await run(() => modal.onSubmit(toIso(f.when)))
      ctx.bump()
      ctx.notify(modal.success, 'success')
      close()
    } catch (err) { setError(err.message) }
  }
  return (
    <>
      <h2>{modal.title}</h2>
      <form onSubmit={submit}>
        <label htmlFor="dt-when">Date &amp; time</label>
        <input id="dt-when" name="when" type="datetime-local" required min={minLocalDateTime()} />
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="button-primary form-submit" disabled={busy}>{busy ? 'Saving…' : modal.confirmLabel || 'Save'}</button>
      </form>
    </>
  )
}

function ReasonForm({ ctx, modal, close }) {
  const [error, setError] = useState('')
  const [busy, run] = useAction()
  async function submit(e) {
    e.preventDefault()
    const f = Object.fromEntries(new FormData(e.currentTarget))
    try {
      await run(() => modal.onSubmit((f.reason || '').trim()))
      ctx.bump()
      if (modal.success) ctx.notify(modal.success, 'success')
      close()
    } catch (err) { setError(err.message) }
  }
  return (
    <>
      <h2>{modal.title}</h2>
      {modal.message && <p className="muted-text">{modal.message}</p>}
      <form onSubmit={submit}>
        <label htmlFor="rs-reason">{modal.label || 'Reason'}</label>
        <textarea id="rs-reason" name="reason" required={modal.required !== false} minLength={modal.required === false ? 0 : 3} maxLength={500} />
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="button-primary form-submit" disabled={busy}>{busy ? 'Please wait…' : modal.confirmLabel || 'Confirm'}</button>
      </form>
    </>
  )
}

function ConfirmBox({ ctx, modal, close }) {
  const [error, setError] = useState('')
  const [busy, run] = useAction()
  async function go() {
    try {
      await run(() => modal.onConfirm())
      ctx.bump()
      close()
    } catch (err) { setError(err.message) }
  }
  return (
    <>
      <h2>{modal.title}</h2>
      <p className="muted-text">{modal.message}</p>
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="mock-actions">
        <button className="button-primary" disabled={busy} onClick={go}>{busy ? 'Please wait…' : modal.confirmLabel || 'Confirm'}</button>
        <button className="button-light" disabled={busy} onClick={close}>Keep it</button>
      </div>
    </>
  )
}

function DocViewer({ modal }) {
  return (
    <>
      <h2>{modal.title}</h2>
      {modal.mime === 'application/pdf'
        ? <iframe className="doc-frame" title="Document" src={modal.url} />
        : <img className="doc-image" alt="Uploaded document" src={modal.url} />}
      <p className="form-footnote">Private document — viewing is recorded in the audit log.</p>
    </>
  )
}

export { Pill }
