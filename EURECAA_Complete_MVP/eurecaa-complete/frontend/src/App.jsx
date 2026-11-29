import { useCallback, useEffect, useMemo, useState } from 'react'
import './App.css'
import './extra.css'
import { api, clearToken, getToken, setUnauthorizedHandler } from './api'
import Admin from './components/Admin'
import AuthPage from './components/AuthPage'
import BrowsePage from './components/BrowsePage'
import ClassCards from './components/ClassCards'
import Contact from './components/Contact'
import Dashboard from './components/Dashboard'
import ModalHost from './components/Modals'
import Notifications from './components/Notifications'
import { money } from './components/ui'

function App() {
  const [page, setPage] = useState('home')
  const [user, setUser] = useState(null)
  const [booting, setBooting] = useState(true)
  const [config, setConfig] = useState(null)
  const [categories, setCategories] = useState([])
  const [featured, setFeatured] = useState({ loading: true, items: [], error: null })
  const [modal, setModal] = useState(null)
  const [notice, setNotice] = useState(null)
  const [version, setVersion] = useState(0)
  const [authInit, setAuthInit] = useState({ signup: false, role: 'student' })

  const bump = useCallback(() => setVersion((v) => v + 1), [])
  const notify = useCallback((message, kind = 'info') => setNotice({ message, kind }), [])
  const closeModal = useCallback(() => setModal(null), [])
  const go = useCallback((p) => { setPage(p); window.scrollTo?.(0, 0) }, [])
  const openAuth = useCallback((signup = false, role = 'student') => { setAuthInit({ signup, role }); setModal(null); go('auth') }, [go])

  // session restore + public reference data
  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null); setModal(null); setAuthInit({ signup: false, role: 'student' }); setPage('auth')
      setNotice({ message: 'Your session has ended. Please sign in again.', kind: 'error' })
    })
    let off = false
    ;(async () => {
      const [cfg, cats] = await Promise.allSettled([api.get('/config'), api.get('/categories')])
      if (off) return
      if (cfg.status === 'fulfilled') setConfig(cfg.value)
      else setNotice({ message: `Could not reach the server: ${cfg.reason.message}`, kind: 'error' })
      if (cats.status === 'fulfilled') setCategories(cats.value)
      if (getToken()) {
        try { const me = await api.get('/auth/me'); if (!off) setUser(me) } catch { clearToken() }
      }
      if (!off) setBooting(false)
    })()
    return () => { off = true }
  }, [])

  useEffect(() => {
    let off = false
    setFeatured((f) => ({ ...f, loading: true }))
    api.get('/classes', { page_size: 6 })
      .then((d) => !off && setFeatured({ loading: false, items: d.items, error: null }))
      .catch((error) => !off && setFeatured({ loading: false, items: [], error }))
    return () => { off = true }
  }, [version])

  useEffect(() => {
    if (!notice) return undefined
    const t = setTimeout(() => setNotice(null), notice.kind === 'error' ? 9000 : 5000)
    return () => clearTimeout(t)
  }, [notice])

  // scroll-reveal animation (restores the original design's `.reveal` -> `.is-visible` behaviour)
  useEffect(() => {
    const io = typeof IntersectionObserver === 'function'
      ? new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add('is-visible'); io.unobserve(e.target) } }), { threshold: 0.01, rootMargin: '0px 0px 200px 0px' })
      : null
    const scan = () => document.querySelectorAll('.reveal:not(.is-visible)').forEach((el) => (io ? io.observe(el) : el.classList.add('is-visible')))
    scan()
    const mo = new MutationObserver(scan)
    mo.observe(document.body, { childList: true, subtree: true })
    return () => { mo.disconnect(); io?.disconnect() }
  }, [])

  async function logout() {
    try { await api.post('/auth/logout') } catch { /* token may already be invalid */ }
    clearToken(); setUser(null); setModal(null); go('home'); notify('Signed out.', 'success')
  }

  // Opens a payment dialog; creates (or re-uses) the order if the booking has none yet.
  const openCheckout = useCallback(async (booking) => {
    try {
      if (booking.checkout) { setModal({ type: 'checkout', booking }); return }
      const res = await api.post('/payments/orders', { enrollment_id: booking.id })
      setModal({ type: 'checkout', booking: { ...booking, checkout: res.checkout, payment_id: res.payment.id } })
    } catch (e) { notify(e.message, 'error') }
  }, [notify])

  // Placeholder (mock-provider) meeting links are never opened.
  const openMeeting = useCallback((s) => {
    const url = s?.meeting_url
    if (!url) { notify('No meeting link has been added for this session yet.', 'error'); return }
    if (s.is_placeholder_link || /\.invalid(\/|$)/.test(url)) {
      notify('The teacher has not added a real meeting link yet. You will be notified when it is available.', 'error'); return
    }
    window.open(url, '_blank', 'noopener,noreferrer')
  }, [])

  const ctx = useMemo(() => ({
    user, setUser, config, categories, version, bump, notify, setModal, closeModal, go, openAuth, openCheckout, openMeeting,
  }), [user, config, categories, version, bump, notify, closeModal, go, openAuth, openCheckout, openMeeting])

  const priceCopy = config ? `${money(config.min_class_price)}–${money(config.max_class_price)}` : ''
  const startFrom = config ? money(config.min_class_price) : 'a few rupees'

  return (
    <div className="app-shell">
      <header className="site-header">
        <nav className="navbar" aria-label="Main navigation">
          <div className="brand-lockup">
            <button type="button" className="brand" onClick={() => go('home')} aria-label="EURECAA home">✦ EURE<span>CAA</span></button>
            <span className="brand-caption">PEER-TO-PEER LEARNING</span>
          </div>
          <div className="nav-actions">
            <button type="button" className="button-ghost" aria-current={page === 'browse' ? 'page' : undefined} onClick={() => go('browse')}>Explore classes</button>
            {user && <button type="button" className="button-ghost" aria-current={page === 'dashboard' ? 'page' : undefined} onClick={() => go('dashboard')}>{user.role === 'admin' ? 'Admin' : 'Dashboard'}</button>}
            {user && <Notifications ctx={ctx} />}
            {user
              ? <button type="button" className="button-primary" onClick={logout}>Sign out</button>
              : <button type="button" className="button-primary" onClick={() => openAuth(false)}>Sign in</button>}
          </div>
        </nav>
      </header>

      <main className="main-content">
        {notice && (
          <div className={`notice ${notice.kind === 'error' ? 'notice-error' : ''}`} role={notice.kind === 'error' ? 'alert' : 'status'}>
            <span>{notice.message}</span>
            <button onClick={() => setNotice(null)} aria-label="Dismiss notice">×</button>
          </div>
        )}

        {booting ? <div className="loading-state">Loading EURECAA...</div> : (
          <>
            {page === 'home' && (
              <>
                <section className="hero-section reveal">
                  <div className="hero-content">
                    <span className="eyebrow">LEARN · SHARE · GROW</span>
                    <h1>Learn a skill.<br /><span>Teach a skill.</span><br />Find your people.</h1>
                    <p className="hero-tagline"><em>Learn with people. Build with people. Grow with people.</em></p>
                    <div className="hero-actions">
                      <button className="button-primary" onClick={() => go('browse')}>Find a class →</button>
                      <button className="button-light" onClick={() => openAuth(true, 'both')}>Become a teacher</button>
                    </div>
                  </div>
                  <div className="hero-art">
                    <span>✦</span>
                    <div className="hero-orbit"><img src="/eurecaa-logo.png" alt="EURECAA logo" /></div>
                    <small>Knowledge grows when shared.</small>
                  </div>
                </section>

                <section className="features-section reveal">
                  <article className="feature-card"><span>01 / LEARN</span><h3>Discover new skills</h3><p>Explore practical student-led sessions starting at just {startFrom}.</p></article>
                  <article className="feature-card"><span>02 / TEACH</span><h3>Share what you know</h3><p>Teach your peers and build experience within your campus community.</p></article>
                  <article className="feature-card"><span>03 / GROW</span><h3>Grow together</h3><p>Build your portfolio, meet like-minded people and learn together.</p></article>
                </section>

                <section className="content-section browse-section reveal">
                  <div className="section-heading">
                    <div><span className="eyebrow">START EXPLORING</span><h2>Explore masterclasses</h2></div>
                    <button className="button-ghost" onClick={() => go('browse')}>View all classes →</button>
                  </div>
                  {featured.loading ? <div className="inline-loading">Loading classes…</div>
                    : featured.error ? <p className="inline-error" role="alert">{featured.error.message}</p>
                      : <ClassCards items={featured.items} onOpen={(c) => setModal({ type: 'details', id: c.id })} />}
                </section>
              </>
            )}

            {page === 'browse' && <BrowsePage ctx={ctx} />}
            {page === 'auth' && <AuthPage key={`${authInit.signup}-${authInit.role}`} ctx={ctx} initial={authInit} />}
            {page === 'contact' && <Contact ctx={ctx} />}
            {page === 'dashboard' && (!user
              ? <div className="empty-state"><h3>Sign in to see your dashboard.</h3><button className="button-primary" onClick={() => openAuth(false)}>Sign in</button></div>
              : user.role === 'admin' ? <Admin ctx={ctx} /> : <Dashboard ctx={ctx} />)}
          </>
        )}
      </main>

      {modal && <ModalHost ctx={ctx} modal={modal} close={closeModal} />}

      <footer className="site-footer">
        <div className="footer-brand"><strong>✦ EURECAA</strong><small>LEARN · SHARE · GROW</small></div>
        <p>Practical peer-to-peer masterclasses, taught by students who recently learned the skills they're sharing.</p>
        <span>
          {priceCopy && `${priceCopy} classes`}{config?.payments_are_mock ? ' · Demo payments only' : ''}
          {' · '}<button className="link-button" onClick={() => go('contact')}>Contact</button>
          {' · '}<button className="link-button" onClick={() => go('contact')}>Join the waitlist</button>
          {user && <>{' · '}<button className="link-button" onClick={() => setModal({ type: 'report' })}>Report an issue</button></>}
        </span>
      </footer>
    </div>
  )
}

export default App
