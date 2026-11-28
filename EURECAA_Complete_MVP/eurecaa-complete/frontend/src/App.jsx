
import { useEffect, useMemo, useState } from 'react'
import { api } from './api'
import './App.css'


function loadRazorpayCheckout() {
  return new Promise((resolve, reject) => {
    if (window.Razorpay) return resolve(true)
    const script = document.createElement('script')
    script.src = 'https://checkout.razorpay.com/v1/checkout.js'
    script.onload = () => resolve(true)
    script.onerror = () => reject(new Error('Unable to load secure payment checkout.'))
    document.body.appendChild(script)
  })
}

const skills = [
  'Python',
  'Generative AI',
  'Web development',
  'Design',
  'Git & GitHub',
  'Career',
  'Video editing',
  'Other',
]

function App() {
  const [token, setToken] = useState(
    () => sessionStorage.getItem('eurecaa_token') || '',
  )
  const [user, setUser] = useState(null)
  const [classes, setClasses] = useState([])
  const [dashboard, setDashboard] = useState({
    joined: [],
    teaching: [],
  })
  const [pendingUsers, setPendingUsers] = useState([])

  const [page, setPage] = useState('home')
  const [search, setSearch] = useState('')
  const [skill, setSkill] = useState('all')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)

  const [notice, setNotice] = useState('')
  const [formError, setFormError] = useState('')
  const [authIsSignup, setAuthIsSignup] = useState(true)
  const [role, setRole] = useState('student')
  const [otpPending, setOtpPending] = useState(false)
  const [otpEmail, setOtpEmail] = useState('')
  const [otpCode, setOtpCode] = useState('')
  const [pendingPassword, setPendingPassword] = useState('')
  const [pendingToken, setPendingToken] = useState('')
  const [manualVerificationPending, setManualVerificationPending] = useState(false)
  const [pendingTeacherApplication, setPendingTeacherApplication] = useState(null)
  const [modal, setModal] = useState(null)

  // Load the existing user session and available classes.
  useEffect(() => {
    let cancelled = false

    async function loadApplication() {
      try {
        const meResult = await api('me', undefined, token)
        const classResult = await api('classes', undefined, token)

        if (cancelled) return

        setUser(meResult.user)
        setClasses(classResult.classes)

        if (meResult.user) {
          const dash = await api('dashboard', undefined, token)

          if (!cancelled) {
            setDashboard(dash)
            setPage('dashboard')
          }
        }
      } catch (error) {
        if (!cancelled) {
          setNotice(error.message)
        }
      } finally {
        if (!cancelled) {
          setLoading(false)
        }
      }
    }

    loadApplication()

    return () => {
      cancelled = true
    }
  }, [token])

  // Load pending teacher applications for administrators.
  useEffect(() => {
    if (page !== 'dashboard' || user?.role !== 'admin') return

    api('admin/pending', undefined, token)
      .then((result) => setPendingUsers(result.pending))
      .catch((error) => setNotice(error.message))
  }, [page, user, token])

  // Reveal sections as visitors scroll down the page.
  useEffect(() => {
    const elements = document.querySelectorAll('.reveal')

    if (!('IntersectionObserver' in window)) {
      elements.forEach((element) => {
        element.classList.add('is-visible')
      })
      return
    }

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add('is-visible')
            observer.unobserve(entry.target)
          }
        })
      },
      {
        threshold: 0.12,
        rootMargin: '0px 0px -35px 0px',
      },
    )

    elements.forEach((element) => observer.observe(element))

    return () => observer.disconnect()
  }, [page, loading, classes])

  const filteredClasses = useMemo(() => {
    const query = search.toLowerCase().trim()

    return classes.filter((item) => {
      const matchesSearch = (
        item.title + ' ' + item.skill + ' ' + item.teacher
      )
        .toLowerCase()
        .includes(query)

      const matchesSkill = skill === 'all' || item.skill === skill

      return matchesSearch && matchesSkill
    })
  }, [classes, search, skill])

  // Refresh dashboard and class information.
  async function refreshDashboard() {
    try {
      const [dash, classResult] = await Promise.all([
        api('dashboard', undefined, token),
        api('classes', undefined, token),
      ])

      setDashboard(dash)
      setClasses(classResult.classes)
      setNotice('Your information is up to date.')
    } catch (error) {
      setNotice(error.message)
    }
  }

  function showNotice(message) {
    setNotice(message)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  // Sign in or create an account.
  async function handleAuth(event) {
    event.preventDefault()
    setFormError('')
    setBusy(true)

    const data = Object.fromEntries(new FormData(event.currentTarget))
    const endpoint = authIsSignup ? 'signup' : 'login'

    try {
      if (authIsSignup) data.interests = (data.interests || '').split(',').map(x => x.trim()).filter(Boolean).slice(0, 3)
      const result = await api(endpoint, data)

      if (authIsSignup || result.user?.verification_status !== 'approved') {
        if (data.role === 'teacher' || data.role === 'both') {
          setPendingTeacherApplication({ institution: data.college, designation: data.designation || 'Student Teacher', qualifications: data.qualifications || '', skills: (data.skills_to_teach || 'General').split(',').map(x => x.trim()).filter(Boolean).slice(0, 3), languages: ['English'] })
        }
        if (result.user?.verification_method === 'manual_document') {
          setPendingToken(result.token)
          setManualVerificationPending(true)
          showNotice(result.message || 'Upload your college fee slip or ID card for verification.')
        } else {
          setPendingPassword(data.password)
          setOtpEmail(data.email)
          setOtpCode(result.development_otp || '')
          setOtpPending(true)
          showNotice(result.message || 'Check your college email for the verification code.')
        }
        return
      }

      sessionStorage.setItem('eurecaa_token', result.token)
      setToken(result.token)
      setUser(result.user)

      const [dash, classResult] = await Promise.all([
        api('dashboard', undefined, result.token),
        api('classes', undefined, result.token),
      ])

      setDashboard(dash)
      setClasses(classResult.classes)
      setPage('dashboard')
      setNotice('Welcome to EURECAA!')
    } catch (error) {
      setFormError(error.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleVerifyOtp(event) {
    event.preventDefault()
    setBusy(true)
    setFormError('')
    try {
      await api('v1/auth/verify-otp', { email: otpEmail, code: otpCode })
      const result = await api('login', { email: otpEmail, password: pendingPassword })
      if (pendingTeacherApplication) {
        await api('v1/teachers/apply', pendingTeacherApplication, result.token)
      }
      sessionStorage.setItem('eurecaa_token', result.token)
      setToken(result.token)
      setUser(result.user)
      const [dash, classResult] = await Promise.all([
        api('dashboard', undefined, result.token),
        api('classes', undefined, result.token),
      ])
      setDashboard(dash)
      setClasses(classResult.classes)
      setOtpPending(false)
      setPendingPassword('')
      setPendingTeacherApplication(null)
      setPage('dashboard')
      showNotice('Your college email is verified. Welcome to EURECAA!')
    } catch (error) {
      setFormError(error.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleDocumentUpload(event) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const file = form.get('verification_document')
    if (!file || !file.size) { setFormError('Choose your fee slip or college ID card.'); return }
    const body = new FormData()
    body.append('file', file)
    setBusy(true)
    setFormError('')
    try {
      await api('v1/verification/documents?document_type=' + form.get('document_type'), { method: 'POST', body }, pendingToken)
      if (pendingTeacherApplication) await api('v1/teachers/apply', pendingTeacherApplication, pendingToken)
      setManualVerificationPending(false)
      setPendingTeacherApplication(null)
      setPendingToken('')
      showNotice('Document submitted privately. Your verification is pending administrator review.')
    } catch (error) {
      setFormError(error.message)
    } finally {
      setBusy(false)
    }
  }

  async function resendOtp() {
    setBusy(true)
    try {
      const result = await api('v1/auth/send-otp', { email: otpEmail })
      if (result.development_otp) setOtpCode(result.development_otp)
      showNotice(result.message || 'A new verification code has been sent.')
    } catch (error) {
      setFormError(error.message)
    } finally {
      setBusy(false)
    }
  }

  // Sign out the current user.
  async function handleLogout() {
    try {
      await api('logout', {}, token)
    } catch (error) {
      setNotice(error.message)
    }

    sessionStorage.removeItem('eurecaa_token')
    setToken('')
    setUser(null)
    setDashboard({ joined: [], teaching: [] })
    setPage('home')
    setNotice('You have been signed out.')
  }

  // Enroll in a class using the existing demo enrollment API.
  async function handleEnroll(classId) {
    if (!user) {
      setModal(null)
      setPage('auth')
      setAuthIsSignup(false)
      return
    }

    const confirmed = window.confirm('Continue to booking and secure checkout?')
    if (!confirmed) return
    setBusy(true)

    try {
      const result = await api('enroll', { class_id: classId }, token)
      setModal(null)
      if (result.payment_status === 'pending') {
        const order = await api('v1/payments/orders', { enrollment_id: result.enrollment_id }, token)
        if (order.provider === 'mock') {
          const simulated = await api('v1/payments/mock/complete', { payment_id: order.payment_id, outcome: 'success' }, token)
          await refreshDashboard()
          setPage('dashboard')
          showNotice(simulated.message || 'Development payment simulated. No real money was collected.')
        } else if (order.provider === 'razorpay') {
          await loadRazorpayCheckout()
          const checkout = new window.Razorpay({
            key: order.key_id,
            amount: order.amount,
            currency: order.currency,
            name: 'EURECAA',
            description: 'Class booking',
            order_id: order.order_id,
            handler: async (response) => {
              try {
                await api('v1/payments/razorpay/verify', {
                  payment_id: order.payment_id,
                  razorpay_order_id: response.razorpay_order_id,
                  razorpay_payment_id: response.razorpay_payment_id,
                  razorpay_signature: response.razorpay_signature,
                }, token)
                await refreshDashboard()
                setPage('dashboard')
                showNotice('Payment verified. Your booking is confirmed.')
              } catch (error) { showNotice(error.message) }
            },
            modal: { ondismiss: () => showNotice('Checkout closed. Your booking remains pending until payment succeeds.') },
            prefill: { name: user?.name || '', email: user?.email || '' },
            theme: { color: '#1F2F54' },
          })
          checkout.open()
        }
      } else {
        await refreshDashboard()
        setPage('dashboard')
        showNotice(result.message)
      }
    } catch (error) {
      showNotice(error.message)
    } finally {
      setBusy(false)
    }
  }

  // Publish a new class.
  async function handlePublish(event) {
    event.preventDefault()
    setBusy(true)

    const data = Object.fromEntries(new FormData(event.currentTarget))

    data.price = Number(data.price)
    data.seats = Number(data.seats)
    data.sessions = Number(data.sessions)

    try {
      await api('classes', data, token)

      setModal(null)
      await refreshDashboard()
      showNotice('Your class has been published!')
    } catch (error) {
      showNotice(error.message)
    } finally {
      setBusy(false)
    }
  }

  // Submit a class review.
  async function handleReview(event, classId) {
    event.preventDefault()
    setBusy(true)

    const data = Object.fromEntries(new FormData(event.currentTarget))

    data.class_id = classId
    data.rating = Number(data.rating)

    try {
      await api('reviews', data, token)

      setModal(null)
      await refreshDashboard()
      showNotice('Thank you for reviewing this class!')
    } catch (error) {
      showNotice(error.message)
    } finally {
      setBusy(false)
    }
  }

  // Approve or reject a teacher application.
  async function handleDecision(userId, decision) {
    const confirmed = window.confirm(
      `Are you sure you want to ${decision} this application?`,
    )

    if (!confirmed) return

    try {
      await api(
        'admin/approve',
        { user_id: userId, decision },
        token,
      )

      const result = await api('admin/pending', undefined, token)
      setPendingUsers(result.pending)
      showNotice(`Application ${decision}.`)
    } catch (error) {
      showNotice(error.message)
    }
  }

  function openDetails(classItem) {
    setModal({ type: 'details', item: classItem })
  }

  function openReview(classId) {
    setModal({ type: 'review', classId })
  }

  function openPublishForm() {
    setModal({ type: 'publish' })
  }

  function closeModal() {
    setModal(null)
  }

  // Reusable class cards.
  function ClassCards({ items }) {
    if (!items.length) {
      return (
        <div className="empty-state">
          <h3>No classes found yet.</h3>
          <p>Approved teachers can publish the first masterclass.</p>
        </div>
      )
    }

    return (
      <div className="class-grid reveal">
        {items.map((item) => (
          <article className="class-card" key={item.id}>
            <span className="skill-tag">{item.skill}</span>

            <h3>{item.title}</h3>

            <p className="class-description">
              {item.description.slice(0, 150)}
            </p>

            <div className="class-meta">
              <span>By {item.teacher}</span>
              <span>★ {item.rating ?? 'New'}</span>
            </div>

            <div className="class-meta">
              <span>{item.college}</span>
              <span>
                {item.enrolled}/{item.seats} seats
              </span>
            </div>

            <div className="class-card-footer">
              <strong className="price">₹{item.price}</strong>
              <button
                className="button-primary"
                onClick={() => openDetails(item)}
              >
                View class →
              </button>
            </div>
          </article>
        ))}
      </div>
    )
  }

  return (
    <div className="app-shell">
      {/* Site navigation */}
      <header className="site-header">
        <nav className="navbar" aria-label="Main navigation">
          <div className="brand-lockup">
            <button
              type="button"
              className="brand"
              onClick={() => setPage('home')}
              aria-label="EURECAA home"
            >
              ✦ EURE<span>CAA</span>
            </button>

            <span className="brand-caption">
              PEER-TO-PEER LEARNING
            </span>
          </div>

          <div className="nav-actions">
            <button
              type="button"
              className="button-ghost"
              aria-current={page === 'browse' ? 'page' : undefined}
              onClick={() => setPage('browse')}
            >
              Explore classes
            </button>

            {user && (
              <button
                type="button"
                className="button-ghost"
                aria-current={page === 'dashboard' ? 'page' : undefined}
                onClick={() => setPage('dashboard')}
              >
                Dashboard
              </button>
            )}

            {user ? (
              <button
                type="button"
                className="button-primary"
                onClick={handleLogout}
              >
                Sign out
              </button>
            ) : (
              <button
                type="button"
                className="button-primary"
                onClick={() => {
                  setAuthIsSignup(false)
                  setPage('auth')
                }}
              >
                Sign in
              </button>
            )}
          </div>
        </nav>
      </header>

      <main className="main-content">
        {notice && (
          <div className="notice" role="status">
            <span>{notice}</span>
            <button onClick={() => setNotice('')} aria-label="Dismiss notice">
              ×
            </button>
          </div>
        )}

        {loading ? (
          <div className="loading-state">Loading EURECAA...</div>
        ) : (
          <>
            {/* Homepage */}
            {page === 'home' && (
              <>
                <section className="hero-section reveal">
                  <div className="hero-content">
                    <span className="eyebrow">
                      LEARN · SHARE · GROW
                    </span>

                    <h1>
                      Learn a skill.
                      <br />
                      <span>Teach a skill.</span>
                      <br />
                      Find your people.
                    </h1>

                    <p className="hero-tagline">
                      <em>Learn with people. Build with people. Grow with people.</em>
                    </p>

                    <div className="hero-actions">
                      <button
                        className="button-primary"
                        onClick={() => setPage('browse')}
                      >
                        Find a class →
                      </button>

                      <button
                        className="button-light"
                        onClick={() => {
                          setAuthIsSignup(true)
                          setPage('auth')
                        }}
                      >
                        Become a teacher
                      </button>
                    </div>
                  </div>

                  <div className="hero-art">
                    <span>✦</span>

                    <div className="hero-orbit">
                      <img
                        src="/eurecaa-logo.png"
                        alt="EURECAA logo"
                       />
                     </div>

                     <small>Knowledge grows when shared.</small>
                    </div>
                  </section>

                <section className="features-section reveal">
                  <article className="feature-card">
                    <span>01 / LEARN</span>
                    <h3>Discover new skills</h3>
                    <p>
                      Explore practical student-led sessions starting
                      at just ₹29.
                    </p>
                  </article>

                  <article className="feature-card">
                    <span>02 / TEACH</span>
                    <h3>Share what you know</h3>
                    <p>
                      Teach your peers and build experience within your
                      campus community.
                    </p>
                  </article>

                  <article className="feature-card">
                    <span>03 / GROW</span>
                    <h3>Grow together</h3>
                    <p>
                      Build your portfolio, meet like-minded people
                      and learn together.
                    </p>
                  </article>
                </section>

                <section className="content-section reveal">
                  <div className="section-heading">
                    <div>
                      <span className="eyebrow">START EXPLORING</span>
                      <h2>Explore masterclasses</h2>
                    </div>

                    <button
                      className="button-ghost"
                      onClick={() => setPage('browse')}
                    >
                      View all classes →
                    </button>
                  </div>

                  <ClassCards items={classes.slice(0, 6)} />
                </section>
              </>
            )}

            {/* Class discovery */}
            {page === 'browse' && (
              <section className="content-section browse-section">

                <div className="browse-hero reveal">
                  <div className="browse-hero-copy">
                    <span className="eyebrow">
                      THE EURECAA CLASSROOM
                    </span>

                    <h1>
                      Find your next
                      <br />
                      <span>aha moment.</span>
                    </h1>

                    <p className="section-intro">
                      Great skills aren't limited to expensive courses.
                      Discover practical masterclasses taught by students
                      who have been exactly where you are.
                    </p>
                  </div>

                  <div className="browse-highlight">
                    <span className="browse-highlight-icon">
                      ✦
                    </span>

                    <div>
                      <strong>
                        Knowledge grows when shared.
                      </strong>
                      <span>
                        Learn directly from your peers.
                      </span>
                    </div>
                  </div>
                </div>

                <div className="discovery-toolbar reveal">
                  <label className="discovery-search">
                    <span
                      className="discovery-search-icon"
                      aria-hidden="true"
                    >
                      ⌕
                    </span>

                    <input
                      type="search"
                      placeholder="Search Python, design, AI..."
                      aria-label="Search masterclasses"
                      value={search}
                      onChange={(event) => setSearch(event.target.value)}
                    />

                    {search && (
                      <button
                        type="button"
                        className="search-clear"
                        onClick={() => setSearch('')}
                        aria-label="Clear search"
                      >
                        ×
                      </button>
                    )}
                  </label>

                  <span className="discovery-count">
                    <strong>{filteredClasses.length}</strong>
                    {' '}
                    {filteredClasses.length === 1 ? 'class' : 'classes'}
                    {' '}available
                  </span>
                </div>

                <div
                  className="discovery-categories reveal"
                  role="group"
                  aria-label="Filter classes by skill"
                >
                  <button
                    type="button"
                    className={`category-chip ${skill === 'all' ? 'active' : ''}`}
                    aria-pressed={skill === 'all'}
                    onClick={() => setSkill('all')}
                  >
                    All classes
                  </button>

                  {skills.map((item) => (
                    <button
                      type="button"
                      key={item}
                      className={`category-chip ${skill === item ? 'active' : ''}`}
                      aria-pressed={skill === item}
                      onClick={() => setSkill(item)}
                    >
                      {item}
                    </button>
                  ))}
                </div>

                <div className="discovery-results-heading reveal">
                  <div>
                    <span className="eyebrow">
                      LEARN SOMETHING NEW
                    </span>
                    <h2>Explore masterclasses</h2>
                  </div>

                  {(search || skill !== 'all') && (
                    <button
                      type="button"
                      className="discovery-reset"
                      onClick={() => {
                        setSearch('')
                        setSkill('all')
                      }}
                    >
                      Clear filters ×
                    </button>
                  )}
                </div>

                <ClassCards items={filteredClasses} />

              </section>
            )}

            {/* Authentication */}
            {page === 'auth' && (
              <section className="auth-section">
                <div className="auth-card">
                  <span className="eyebrow">YOUR CAMPUS COMMUNITY</span>
                  <h1>
                    {authIsSignup
                      ? 'Join EURECAA.'
                      : 'Welcome back.'}
                  </h1>

                  <p className="section-intro">
                    {authIsSignup
                      ? 'Create your account using your college email.'
                      : 'Sign in to continue your learning journey.'}
                  </p>

                  <div className="auth-tabs">
                    <button
                      className={!authIsSignup ? 'active' : ''}
                      onClick={() => {
                        setAuthIsSignup(false)
                        setFormError('')
                      }}
                    >
                      Sign in
                    </button>

                    <button
                      className={authIsSignup ? 'active' : ''}
                      onClick={() => {
                        setAuthIsSignup(true)
                        setFormError('')
                      }}
                    >
                      Create account
                    </button>
                  </div>

                  <form onSubmit={handleAuth}>
                    {authIsSignup && (
                      <>
                        <label>Full name</label>
                        <input name="name" required minLength={2} />

                        <label>Phone number</label>
                        <input name="phone" type="tel" pattern="[+]?[0-9]{10,15}" placeholder="10-digit mobile number" required />

                        <label>College</label>
                        <input name="college" required minLength={2} />

                        <label>Course</label>
                        <input name="course" placeholder="B.Tech CSE" required />

                        <label>Skills you want to learn (up to 3, comma-separated)</label>
                        <input name="interests" placeholder="Python, Excel, Communication" />

                        <label>Year of study</label>
                        <input
                          name="year"
                          placeholder="2nd year"
                          required
                        />

                        <label>Join as</label>
                        <select
                          name="role"
                          value={role}
                          onChange={(event) => setRole(event.target.value)}
                        >
                          <option value="student">Student learner</option>
                          <option value="teacher">Student teacher</option>
                          <option value="both">Both</option>
                        </select>

                        {role !== 'student' && (
                          <>
                            <label>Faculty approver's college email</label>
                            <input name="faculty_email" type="email" required />
                            <label>Teaching designation</label>
                            <input name="designation" placeholder="Student mentor / Faculty" required />
                            <label>Qualifications / experience</label>
                            <textarea name="qualifications" rows="2" placeholder="Relevant background" />
                            <label>Skills you want to teach (up to 3, comma-separated)</label>
                            <input name="skills_to_teach" placeholder="Python, Excel, Public Speaking" required />
                          </>
                        )}
                      </>
                    )}

                    <label>College email</label>
                    <input
                      name="email"
                      type="email"
                      required
                    />

                    <label>Password</label>
                    <input
                      name="password"
                      type="password"
                      required
                      minLength={8}
                    />

                    {formError && (
                      <p className="form-error">{formError}</p>
                    )}

                    <button
                      className="button-primary form-submit"
                      type="submit"
                      disabled={busy}
                    >
                      {busy
                        ? 'Please wait...'
                        : authIsSignup
                          ? 'Create my account'
                          : 'Sign in'}
                    </button>
                  </form>

                  {manualVerificationPending && (
                    <form onSubmit={handleDocumentUpload} className="otp-verification-form">
                      <h3>College document verification</h3>
                      <p>Your email is not a recognised college domain. Submit a fee slip or college ID card for administrator review.</p>
                      <label>Document type</label>
                      <select name="document_type" required>
                        <option value="fee_slip">College fee slip</option>
                        <option value="id_card">College ID card</option>
                      </select>
                      <label>Upload document (PDF, JPG or PNG; max 5 MB)</label>
                      <input name="verification_document" type="file" accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" required />
                      {formError && <p className="form-error">{formError}</p>}
                      <button className="button-primary form-submit" type="submit" disabled={busy}>{busy ? 'Uploading...' : 'Submit for verification'}</button>
                    </form>
                  )}

                  {otpPending && (
                    <form onSubmit={handleVerifyOtp} className="otp-verification-form">
                      <h3>Verify your college email</h3>
                      <p>Enter the 6-digit code sent to {otpEmail}.</p>
                      <label>Verification code</label>
                      <input
                        value={otpCode}
                        onChange={(event) => setOtpCode(event.target.value.replace(/\D/g, '').slice(0, 6))}
                        inputMode="numeric"
                        autoComplete="one-time-code"
                        minLength={6}
                        maxLength={6}
                        required
                      />
                      {formError && <p className="form-error">{formError}</p>}
                      <button className="button-primary form-submit" type="submit" disabled={busy || otpCode.length !== 6}>
                        {busy ? 'Verifying...' : 'Verify email'}
                      </button>
                      <button className="button-ghost" type="button" onClick={resendOtp} disabled={busy}>Resend code</button>
                    </form>
                  )}

                  <p className="form-footnote">
                    Use your college email, or submit a fee slip / college ID card if you do not have one.
                  </p>
                </div>
              </section>
            )}

            {/* User dashboard */}
            {page === 'dashboard' && (
              <>
                {!user ? (
                  <div className="empty-state">
                    <h2>Sign in to view your dashboard.</h2>
                    <button
                      className="button-primary"
                      onClick={() => {
                        setAuthIsSignup(false)
                        setPage('auth')
                      }}
                    >
                      Sign in
                    </button>
                  </div>
                ) : (
                  <>
                    <section className="dashboard-heading reveal">
                      <div>
                        <span className="eyebrow">YOUR EURECAA SPACE</span>
                        <h1>
                          Hi, {user.name.split(' ')[0]}!
                        </h1>
                        <p>
                          {user.college} · {user.role}
                        </p>
                      </div>

                      <button
                        className="button-ghost"
                        onClick={refreshDashboard}
                      >
                        ↻ Refresh
                      </button>
                    </section>

                    {user.teach_status === 'pending' && (
                      <div className="notice">
                        Your teaching application is awaiting
                        administrator approval. You can still enroll
                        in classes.
                      </div>
                    )}

                    <div className="dashboard-grid">
                      <section className="dashboard-panel reveal">
                        <span className="eyebrow">YOUR LEARNING</span>
                        <h2>My classes</h2>

                        {dashboard.joined.length ? (
                          dashboard.joined.map((item) => (
                            <article className="dashboard-item" key={item.id}>
                              <h3>{item.title}</h3>
                              <p>{item.when_text}</p>

                              <a
                                href={item.meet}
                                target="_blank"
                                rel="noopener noreferrer"
                              >
                                Join Google Meet ↗
                              </a>

                              <button
                                className="button-light"
                                onClick={() => openReview(item.id)}
                              >
                                Review class
                              </button>
                            </article>
                          ))
                        ) : (
                          <p className="muted-text">
                            You haven't joined any classes yet.
                          </p>
                        )}

                        <button
                          className="button-primary"
                          onClick={() => setPage('browse')}
                        >
                          Browse classes
                        </button>
                      </section>

                      <section className="dashboard-panel">
                        <span className="eyebrow">YOUR TEACHING</span>
                        <h2>My masterclasses</h2>

                        {dashboard.teaching.length ? (
                          dashboard.teaching.map((item) => (
                            <article className="dashboard-item" key={item.id}>
                              <h3>{item.title}</h3>
                              <p>
                                {item.enrolled}/{item.seats} learners
                              </p>
                              <strong>₹{item.price}</strong>
                            </article>
                          ))
                        ) : (
                          <p className="muted-text">
                            You haven't published any classes yet.
                          </p>
                        )}

                        {user.teach_status === 'approved' ? (
                          <button
                            className="button-primary"
                            onClick={openPublishForm}
                          >
                            + Publish a class
                          </button>
                        ) : (
                          <p className="muted-text">
                            Teaching requires faculty/admin approval.
                          </p>
                        )}
                      </section>
                    </div>

                    {user.role === 'admin' && (
                      <section className="admin-panel reveal">
                        <div className="section-heading">
                          <h2>Teacher approvals</h2>
                          <button
                            className="button-ghost"
                            onClick={() =>
                              api('admin/pending', undefined, token)
                                .then((result) => setPendingUsers(result.pending))
                                .catch((error) => setNotice(error.message))
                            }
                          >
                            Refresh requests
                          </button>
                        </div>

                        {pendingUsers.length ? (
                          pendingUsers.map((item) => (
                            <article className="dashboard-item" key={item.id}>
                              <h3>{item.name}</h3>
                              <p>{item.college}</p>
                              <p>{item.email}</p>
                              <p>Faculty: {item.faculty_email}</p>

                              <div className="hero-actions">
                                <button
                                  className="button-primary"
                                  onClick={() =>
                                    handleDecision(item.id, 'approved')
                                  }
                                >
                                  Approve
                                </button>

                                <button
                                  className="button-light"
                                  onClick={() =>
                                    handleDecision(item.id, 'rejected')
                                  }
                                >
                                  Reject
                                </button>
                              </div>
                            </article>
                          ))
                        ) : (
                          <p className="muted-text">
                            No pending teacher applications.
                          </p>
                        )}
                      </section>
                    )}
                  </>
                )}
              </>
            )}
          </>
        )}
      </main>

      {/* Class details, publishing and review dialogs */}
      {modal && (
        <div className="modal-backdrop" onClick={closeModal}>
          <div
            className="modal-card"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="modal-heading">
              <strong>EURECAA</strong>
              <button
                className="button-ghost"
                onClick={closeModal}
                aria-label="Close dialog"
              >
                ×
              </button>
            </div>

            {modal.type === 'details' && (
              <div className="class-details">

                <div className="class-details-top">
                  <span className="skill-tag">
                    {modal.item.skill}
                  </span>

                  <span className="class-details-rating">
                    ★ {modal.item.rating ?? 'New'}
                  </span>
                </div>

                <h2>{modal.item.title}</h2>

                <p className="class-details-teacher">
                  Taught by <strong>{modal.item.teacher}</strong>
                  {' · '}
                  {modal.item.college}
                </p>

                <div className="class-details-description">
                  <p>{modal.item.description}</p>
                </div>

                <div className="class-details-facts">
                  <div>
                    <span> SCHEDULE </span>
                    <strong>{modal.item.when_text}</strong>
                  </div>

                  <div>
                    <span> SESSIONS </span>
                    <strong>{modal.item.sessions} sessions</strong>
                  </div>

                  <div>
                    <span> SEATS LEFT </span>
                    <strong>
                      {modal.item.seats - modal.item.enrolled}
                    </strong>
                  </div>
                </div>

                <div className="class-details-bottom">
                  <div className="class-details-price">
                    <span>CLASS FEE</span>
                    <strong className="price">
                      ₹{modal.item.price}
                    </strong>
                  </div>

                  <p className="form-footnote">
                    Demo checkout. No real payment will be collected.
                  </p>
                </div>

                <button
                  className="button-primary form-submit"
                  disabled={
                    busy ||
                    modal.item.enrolled >= modal.item.seats
                  }
                  onClick={() => handleEnroll(modal.item.id)}
                >
                  {busy
                    ? 'Please wait...'
                    : modal.item.enrolled >= modal.item.seats
                      ? 'Class is full'
                      : 'Join this class →'}
                </button>

              </div>
            )}

            {modal.type === 'publish' && (
              <>
                <h2>Publish a masterclass</h2>

                <form onSubmit={handlePublish}>
                  <label>Class title</label>
                  <input name="title" required minLength={6} />

                  <label>Skill</label>
                  <select name="skill">
                    {skills.map((item) => (
                      <option key={item}>{item}</option>
                    ))}
                  </select>

                  <label>Description</label>
                  <textarea
                    name="description"
                    required
                    minLength={20}
                  />

                  <label>Price (₹29–₹199)</label>
                  <input
                    name="price"
                    type="number"
                    min="29"
                    max="199"
                    defaultValue="99"
                    required
                  />

                  <label>Available seats</label>
                  <input
                    name="seats"
                    type="number"
                    min="1"
                    max="50"
                    defaultValue="15"
                    required
                  />

                  <label>Number of sessions</label>
                  <input
                    name="sessions"
                    type="number"
                    min="1"
                    max="12"
                    defaultValue="2"
                    required
                  />

                  <label>Schedule</label>
                  <input
                    name="when_text"
                    placeholder="Saturdays, 6 PM IST"
                    required
                  />

                  <label>Google Meet link</label>
                  <input
                    name="meet"
                    type="url"
                    placeholder="https://meet.google.com/abc-defg-hij"
                    required
                  />

                  <label>Calendar link (optional)</label>
                  <input name="calendar" type="url" />

                  <button
                    className="button-primary form-submit"
                    disabled={busy}
                  >
                    {busy ? 'Publishing...' : 'Publish class'}
                  </button>
                </form>
              </>
            )}

            {modal.type === 'review' && (
              <>
                <h2>Review this class</h2>

                <form
                  onSubmit={(event) =>
                    handleReview(event, modal.classId)
                  }
                >
                  <label>Your rating</label>
                  <select name="rating" defaultValue="5">
                    {[5, 4, 3, 2, 1].map((number) => (
                      <option key={number} value={number}>
                        {number} stars
                      </option>
                    ))}
                  </select>

                  <label>Your review</label>
                  <textarea
                    name="comment"
                    required
                    minLength={5}
                  />

                  <button
                    className="button-primary form-submit"
                    disabled={busy}
                  >
                    Submit review
                  </button>
                </form>
              </>
            )}
          </div>
        </div>
      )}

      {/* Site footer */}
      <footer className="site-footer">
        <div className="footer-brand">
          <strong>✦ EURECAA</strong>
          <small>LEARN · SHARE · GROW</small>
        </div>

        <p>
          Practical peer-to-peer masterclasses, taught by
          students who recently learned the skills they're sharing.
        </p>

        <span>
          ₹29–₹199 classes · Demo payments only
        </span>
      </footer>

    </div>
  )
}

export default App
