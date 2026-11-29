import { useEffect, useState } from 'react'
import { api } from '../api'
import { Pill, Spinner, useAction, useAsync, fmtDate } from './ui'

// Email OTP + (for non-college emails) fee-slip / ID-card upload, with review status.
export default function Verification({ ctx, devOtp: initialDevOtp, onVerified }) {
  const { user, setUser, notify } = ctx
  const [devOtp, setDevOtp] = useState(initialDevOtp || '')
  const [otp, setOtp] = useState('')
  const [error, setError] = useState('')
  const [cooldown, setCooldown] = useState(0)
  const [busy, run] = useAction()
  const needsDocument = user.verification_method === 'document'
  const docs = useAsync(() => (user.email_verified && needsDocument ? api.get('/verification/documents') : Promise.resolve([])), [user.email_verified, user.verification_status])

  useEffect(() => {
    if (cooldown <= 0) return undefined
    const t = setTimeout(() => setCooldown((c) => c - 1), 1000)
    return () => clearTimeout(t)
  }, [cooldown])

  async function submitOtp(e) {
    e.preventDefault()
    setError('')
    try {
      const res = await run(() => api.post('/auth/verify-email', { otp: otp.trim() }))
      setUser(res.user)
      setOtp('')
      notify('Email verified!', 'success')
      onVerified?.(res.user)
    } catch (err) {
      setError(err.message)
    }
  }

  async function resend() {
    setError('')
    try {
      const res = await run(() => api.post('/auth/resend-otp'))
      if (res.dev_otp) setDevOtp(res.dev_otp)
      setCooldown(30)
      notify(res.message || 'A new code has been sent.', 'success')
    } catch (err) {
      setError(err.message)
      if (err.status === 429) setCooldown(30)
    }
  }

  async function upload(e) {
    e.preventDefault()
    setError('')
    const form = new FormData(e.currentTarget)
    form.set('purpose', 'student_verification')
    try {
      await run(() => api.upload('/verification/documents', form))
      const me = await api.get('/auth/me')
      setUser(me)
      docs.reload()
      notify('Document uploaded. An administrator will review it shortly.', 'success')
    } catch (err) {
      setError(err.message)
    }
  }

  if (!user.email_verified) {
    return (
      <div className="verify-box">
        <h3>Verify your email</h3>
        <p className="muted-text">
          We sent a 6-digit code to <strong>{user.email}</strong>. Enter it below to continue.
        </p>
        {devOtp && (
          <p className="dev-hint">
            <strong>Dev mode:</strong> your code is <code data-testid="dev-otp">{devOtp}</code> (shown only because the server runs with DEV_EXPOSE_OTP)
          </p>
        )}
        <form onSubmit={submitOtp}>
          <label htmlFor="otp">Verification code</label>
          <input id="otp" name="otp" inputMode="numeric" autoComplete="one-time-code" pattern="\d{4,8}" maxLength={8} required value={otp} onChange={(e) => setOtp(e.target.value)} placeholder="123456" />
          {error && <p className="form-error">{error}</p>}
          <button className="button-primary form-submit" disabled={busy}>
            {busy ? 'Checking…' : 'Verify email'}
          </button>
        </form>
        <p className="form-footnote">
          Didn&apos;t get it?{' '}
          <button type="button" className="link-button" disabled={busy || cooldown > 0} onClick={resend}>
            {cooldown > 0 ? `Resend in ${cooldown}s` : 'Resend code'}
          </button>
        </p>
      </div>
    )
  }

  if (user.verification_status === 'approved') {
    return (
      <div className="verify-box ok">
        <h3>Student verification <Pill value="approved" /></h3>
        <p className="muted-text">
          {user.verification_method === 'college_email' ? 'Verified through your college email.' : 'Verified from your uploaded document.'} You can book classes.
        </p>
      </div>
    )
  }

  if (!needsDocument) return <Spinner label="Finishing verification…" />

  return (
    <div className="verify-box">
      <h3>Student verification <Pill value={user.verification_status} /></h3>
      {user.verification_status === 'pending' ? (
        <p className="muted-text">Your document is awaiting administrator review. You&apos;ll be notified of the decision.</p>
      ) : (
        <>
          <p className="muted-text">
            {user.verification_status === 'rejected' && user.verification_reason ? `Rejected: ${user.verification_reason}. ` : ''}
            Your email isn&apos;t a college address, so upload your college fee slip or ID card (PDF, PNG or JPG, max 5 MB). Documents are stored privately and only administrators can see them.
          </p>
          <form onSubmit={upload}>
            <label htmlFor="doc_type">Document type</label>
            <select id="doc_type" name="doc_type" defaultValue="id_card">
              <option value="id_card">College ID card</option>
              <option value="fee_slip">College fee slip</option>
            </select>
            <label htmlFor="doc_file">File</label>
            <input id="doc_file" name="file" type="file" accept="application/pdf,image/png,image/jpeg" required />
            {error && <p className="form-error">{error}</p>}
            <button className="button-primary form-submit" disabled={busy}>
              {busy ? 'Uploading…' : 'Upload for review'}
            </button>
          </form>
        </>
      )}
      {docs.data?.length > 0 && (
        <ul className="plain-list">
          {docs.data.map((d) => (
            <li key={d.id}>
              {d.doc_type.replace('_', ' ')} · {fmtDate(d.created_at)} <Pill value={d.status} />
              {d.rejection_reason ? ` — ${d.rejection_reason}` : ''}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
