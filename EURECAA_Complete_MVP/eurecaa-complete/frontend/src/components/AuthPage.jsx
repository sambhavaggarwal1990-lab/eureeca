import { useState } from 'react'
import { api, setToken } from '../api'
import Verification from './Verification'
import { splitList, useAction } from './ui'

export default function AuthPage({ ctx, initial }) {
  const { config, categories, setUser, go, notify } = ctx
  const [signup, setSignup] = useState(initial.signup)
  const [role, setRole] = useState(initial.role || 'student')
  const [languages, setLanguages] = useState([])
  const [error, setError] = useState('')
  const [stage, setStage] = useState('form') // form | verify
  const [devOtp, setDevOtp] = useState('')
  const [busy, run] = useAction()
  const skillNames = categories.flatMap((c) => c.skills.map((s) => s.name))

  function toggleLanguage(l) {
    setLanguages((cur) => (cur.includes(l) ? cur.filter((x) => x !== l) : cur.length < 10 ? [...cur, l] : cur))
  }

  async function submit(e) {
    e.preventDefault()
    setError('')
    const f = Object.fromEntries(new FormData(e.currentTarget))
    try {
      if (!signup) {
        const res = await run(() => api.post('/auth/login', { email: f.email, password: f.password }))
        setToken(res.token)
        setUser(res.user)
        go('dashboard')
        notify(`Welcome back, ${res.user.name.split(' ')[0]}!`, 'success')
        return
      }
      const learn = splitList(f.skills_to_learn, 4)
      const teach = splitList(f.skills_to_teach, 4)
      if (learn.length > 3 || teach.length > 3) throw new Error('List at most three skills in each skills field.')
      const body = {
        full_name: f.name, email: f.email, password: f.password, phone: f.phone, college: f.college,
        course: f.course, academic_year: f.year, preferred_languages: languages,
        skills_to_learn: learn, skills_to_teach: teach, role,
      }
      if (role !== 'student') {
        const intended = splitList(f.intended_skills, 10)
        if (!intended.length) throw new Error('Tell us which skills you intend to teach.')
        body.teacher_application = {
          institution: f.institution, designation: f.designation, qualifications: f.qualifications || null,
          intended_skills: intended, faculty_email: f.faculty_email || null,
        }
      }
      const res = await run(() => api.post('/auth/register', body))
      setToken(res.token)
      setUser(res.user)
      setDevOtp(res.verification?.dev_otp || '')
      setStage('verify')
    } catch (err) {
      setError(err.message)
    }
  }

  if (stage === 'verify') {
    return (
      <section className="auth-section">
        <div className="auth-card">
          <span className="eyebrow">ONE LAST STEP</span>
          <h1>Verify your account.</h1>
          <p className="section-intro">Your account is created. Let&apos;s confirm it&apos;s really you.</p>
          <VerifyStep ctx={ctx} devOtp={devOtp} />
        </div>
      </section>
    )
  }

  return (
    <section className="auth-section">
      <div className="auth-card">
        <span className="eyebrow">YOUR CAMPUS COMMUNITY</span>
        <h1>{signup ? 'Join EURECAA.' : 'Welcome back.'}</h1>
        <p className="section-intro">
          {signup ? 'Create your account using your college email.' : 'Sign in to continue your learning journey.'}
        </p>

        <div className="auth-tabs">
          <button type="button" className={!signup ? 'active' : ''} onClick={() => { setSignup(false); setError('') }}>
            Sign in
          </button>
          <button type="button" className={signup ? 'active' : ''} onClick={() => { setSignup(true); setError('') }}>
            Create account
          </button>
        </div>

        <form onSubmit={submit}>
          {signup && (
            <>
              <label htmlFor="name">Full name</label>
              <input id="name" name="name" required minLength={2} autoComplete="name" />

              <label htmlFor="phone">Phone number (10 digits)</label>
              <input id="phone" name="phone" type="tel" required pattern="[6-9][0-9]{9}" title="10-digit mobile number" autoComplete="tel-national" />

              <label htmlFor="college">College</label>
              <input id="college" name="college" required minLength={2} />

              <div className="field-row">
                <div>
                  <label htmlFor="course">Course</label>
                  <input id="course" name="course" required placeholder="B.Tech CSE" />
                </div>
                <div>
                  <label htmlFor="year">Academic year</label>
                  <input id="year" name="year" required placeholder="2nd year" />
                </div>
              </div>

              <label>Preferred languages</label>
              <div className="chip-row">
                {(config?.languages || ['English', 'Hindi']).map((l) => (
                  <button type="button" key={l} className={`category-chip ${languages.includes(l) ? 'active' : ''}`} aria-pressed={languages.includes(l)} onClick={() => toggleLanguage(l)}>
                    {l}
                  </button>
                ))}
              </div>

              <label htmlFor="skills_to_learn">Skills you want to learn (up to 3, comma separated)</label>
              <input id="skills_to_learn" name="skills_to_learn" list="skill-options" placeholder="Python, Design" />

              <label htmlFor="skills_to_teach">Skills you can teach (up to 3, comma separated)</label>
              <input id="skills_to_teach" name="skills_to_teach" list="skill-options" placeholder="Video editing" />
              <datalist id="skill-options">
                {skillNames.map((n) => <option key={n} value={n} />)}
              </datalist>

              <label htmlFor="role">Join as</label>
              <select id="role" name="role" value={role} onChange={(e) => setRole(e.target.value)}>
                <option value="student">Student learner</option>
                <option value="teacher">Student teacher</option>
                <option value="both">Both</option>
              </select>

              {role !== 'student' && (
                <fieldset className="subform">
                  <legend>Teacher application</legend>
                  <label htmlFor="institution">Institution</label>
                  <input id="institution" name="institution" required />
                  <label htmlFor="designation">Designation</label>
                  <input id="designation" name="designation" required placeholder="Final-year student / Assistant Professor" />
                  <label htmlFor="qualifications">Qualifications / relevant experience</label>
                  <textarea id="qualifications" name="qualifications" />
                  <label htmlFor="intended_skills">Skills you intend to teach (comma separated)</label>
                  <input id="intended_skills" name="intended_skills" list="skill-options" required placeholder="Python, Git & GitHub" />
                  <label htmlFor="faculty_email">Faculty reference email (optional)</label>
                  <input id="faculty_email" name="faculty_email" type="email" />
                </fieldset>
              )}
            </>
          )}

          <label htmlFor="email">{signup ? 'College email' : 'Email'}</label>
          <input id="email" name="email" type="email" required autoComplete="email" />

          <label htmlFor="password">Password</label>
          <input id="password" name="password" type="password" required minLength={config?.password_min_length || 8} autoComplete={signup ? 'new-password' : 'current-password'} />
          {signup && <small className="field-hint">At least 8 characters, with a letter and a number.</small>}

          {error && <p className="form-error" role="alert">{error}</p>}

          <button className="button-primary form-submit" type="submit" disabled={busy}>
            {busy ? 'Please wait...' : signup ? 'Create my account' : 'Sign in'}
          </button>
        </form>

        {signup && (
          <p className="form-footnote">
            A college email ending in .edu or .ac.in is verified instantly with a one-time code. Any other email works too — you&apos;ll upload your fee slip or ID card for review.
          </p>
        )}
      </div>
    </section>
  )
}

function VerifyStep({ ctx, devOtp }) {
  const { user, go } = ctx
  const done = user.email_verified && (user.verification_status === 'approved' || user.verification_status === 'pending')
  return (
    <>
      <Verification ctx={ctx} devOtp={devOtp} onVerified={(u) => { if (u.verification_status === 'approved') go('dashboard') }} />
      {(done || user.email_verified) && (
        <button className="button-light form-submit" type="button" onClick={() => go('dashboard')}>
          Continue to my dashboard →
        </button>
      )}
      {!user.email_verified && (
        <p className="form-footnote">
          <button type="button" className="link-button" onClick={() => go('dashboard')}>Skip for now</button> — you can verify later from your dashboard, but you can&apos;t book classes until you do.
        </p>
      )}
    </>
  )
}
