import { useState } from 'react'
import { api } from '../api'
import { splitList, useAction } from './ui'

export default function Contact({ ctx }) {
  return (
    <section className="content-section">
      <span className="eyebrow">GET IN TOUCH</span>
      <h1>Talk to <span>EURECAA</span></h1>
      <p className="section-intro">Questions, feedback or partnership ideas — or join the list to hear when we launch at your campus.</p>
      <div className="dashboard-grid">
        <ContactForm ctx={ctx} />
        <InterestForm ctx={ctx} />
      </div>
    </section>
  )
}

function useForm(ctx, path, build, okMsg) {
  const [busy, run] = useAction()
  const [error, setError] = useState('')
  const [done, setDone] = useState('')
  async function submit(e) {
    e.preventDefault(); setError(''); setDone('')
    const form = e.currentTarget
    const f = Object.fromEntries(new FormData(form))
    try { const r = await run(() => api.post(path, build(f))); setDone(r.message || okMsg); ctx.notify(r.message || okMsg, 'success'); form.reset() } catch (err) { setError(err.message) }
  }
  return { busy, error, done, submit }
}

function ContactForm({ ctx }) {
  const f = useForm(ctx, '/contact', (v) => ({ name: v.name, email: v.email, subject: v.subject || null, message: v.message }), 'Message sent.')
  return (
    <form className="dashboard-panel" onSubmit={f.submit} data-testid="contact-form">
      <h2>Contact us</h2>
      <label htmlFor="ct-name">Name</label><input id="ct-name" name="name" required minLength={2} maxLength={100} defaultValue={ctx.user?.name || ''} />
      <label htmlFor="ct-email">Email</label><input id="ct-email" name="email" type="email" required defaultValue={ctx.user?.email || ''} />
      <label htmlFor="ct-subject">Subject (optional)</label><input id="ct-subject" name="subject" maxLength={200} />
      <label htmlFor="ct-msg">Message</label><textarea id="ct-msg" name="message" required minLength={10} maxLength={3000} />
      {f.error && <p className="form-error" role="alert">{f.error}</p>}
      {f.done && <p className="form-success" role="status">{f.done}</p>}
      <button className="button-primary form-submit" disabled={f.busy}>{f.busy ? 'Sending…' : 'Send message'}</button>
    </form>
  )
}

function InterestForm({ ctx }) {
  const f = useForm(ctx, '/contact/interest', (v) => ({
    name: v.name, email: v.email, phone: v.phone || null, college: v.college || null, course_year: v.course_year || null,
    role_interest: v.role_interest, skills: splitList(v.skills, 5), languages: v.language ? [v.language] : [], message: v.message || null,
  }), "You're on the list!")
  return (
    <form className="dashboard-panel" onSubmit={f.submit} data-testid="interest-form">
      <h2>Join the waitlist</h2>
      <label htmlFor="in-name">Name</label><input id="in-name" name="name" required minLength={2} maxLength={100} />
      <label htmlFor="in-email">Email</label><input id="in-email" name="email" type="email" required />
      <div className="field-row">
        <div><label htmlFor="in-phone">Phone (optional)</label><input id="in-phone" name="phone" inputMode="numeric" pattern="[6-9][0-9]{9}" title="10-digit mobile number" /></div>
        <div><label htmlFor="in-role">I want to</label><select id="in-role" name="role_interest"><option value="learn">Learn</option><option value="teach">Teach</option><option value="both">Both</option></select></div>
      </div>
      <div className="field-row">
        <div><label htmlFor="in-college">College</label><input id="in-college" name="college" maxLength={200} /></div>
        <div><label htmlFor="in-cy">Course &amp; year</label><input id="in-cy" name="course_year" maxLength={200} /></div>
      </div>
      <label htmlFor="in-skills">Skills of interest (comma separated, up to 5)</label><input id="in-skills" name="skills" />
      <label htmlFor="in-lang">Preferred language</label>
      <select id="in-lang" name="language"><option value="">No preference</option>{(ctx.config?.languages || []).map((l) => <option key={l}>{l}</option>)}</select>
      <label htmlFor="in-msg">Anything else? (optional)</label><textarea id="in-msg" name="message" maxLength={1000} />
      {f.error && <p className="form-error" role="alert">{f.error}</p>}
      {f.done && <p className="form-success" role="status">{f.done}</p>}
      <button className="button-primary form-submit" disabled={f.busy}>{f.busy ? 'Joining…' : 'Join the list'}</button>
    </form>
  )
}
