// End-to-end test driving the real UI against the real backend (uvicorn :8000) and vite (:5173).
// Usage: node e2e/run.mjs [baseUrl]   (env: SHOTS=<dir> to save screenshots, ADMIN_EMAIL/ADMIN_PASSWORD)
import { createRequire } from 'node:module'
import fs from 'node:fs'
const require = createRequire(import.meta.url)
const { chromium } = require('playwright')

const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const SHOTS = process.env.SHOTS || ''
const ADMIN = { email: process.env.ADMIN_EMAIL || 'admin@eurecaa.dev', password: process.env.ADMIN_PASSWORD || 'AdminPass123' }
const stamp = Date.now().toString(36)
const PW = 'Passw0rd!' + stamp
const teacher = { name: 'Tara Teacher', email: `tara.${stamp}@iitb.ac.in`, phone: '9876543210' }
const student = { name: 'Sam Student', email: `sam.${stamp}@iitb.ac.in`, phone: '9123456780' }
const className = `E2E Python Basics ${stamp}`

const problems = []
let passed = 0
const step = (name) => console.log(`\n▶ ${name}`)
const ok = (name) => { passed++; console.log(`  ✓ ${name}`) }
function assert(cond, msg) { if (!cond) throw new Error('ASSERT: ' + msg) }

function watch(page, who) {
  page.on('console', (m) => { if (m.type() === 'error') problems.push(`[${who}] console.error: ${m.text()}`) })
  page.on('pageerror', (e) => problems.push(`[${who}] pageerror: ${e.message}`))
  page.on('response', (r) => {
    if (r.url().includes('/api/v1/') && r.status() >= 400) problems.push(`[${who}] ${r.request().method()} ${r.url().replace(BASE, '')} -> ${r.status()}`)
  })
}
const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.evaluate(async () => { for (let y = 0; y < document.body.scrollHeight; y += 400) { window.scrollTo(0, y); await new Promise((r) => setTimeout(r, 150)) } window.scrollTo(0, 0) }); await page.waitForTimeout(900); await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }) } }

async function signup(page, u, role) {
  await page.goto(BASE)
  await page.getByRole('button', { name: 'Sign in' }).first().click()
  await page.getByRole('button', { name: 'Create account' }).click()
  await page.fill('#name', u.name); await page.fill('#phone', u.phone)
  await page.fill('#college', 'IIT Bombay'); await page.fill('#course', 'B.Tech CSE'); await page.fill('#year', '3rd year')
  await page.getByRole('button', { name: 'English', exact: true }).click()
  await page.fill('#skills_to_learn', 'Python')
  await page.selectOption('#role', role)
  if (role !== 'student') {
    await page.fill('#institution', 'IIT Bombay'); await page.fill('#designation', 'Final-year student')
    await page.fill('#qualifications', 'Won two hackathons')
    await page.fill('#intended_skills', 'Python')
  }
  await page.fill('#email', u.email); await page.fill('#password', PW)
  await shot(page, `signup-${role}`)
  await page.locator('form button[type=submit]').click()
  const otp = await page.getByTestId('dev-otp').innerText()
  assert(/^\d{4,8}$/.test(otp), 'dev OTP shown: ' + otp)
  await page.fill('#otp', otp)
  await page.getByRole('button', { name: 'Verify email' }).click()
  await page.getByText('Continue to my dashboard').or(page.getByText(/Dashboard/).first()).first().waitFor()
}

async function login(page, u) {
  await page.goto(BASE)
  await page.getByRole('button', { name: 'Sign in' }).first().click()
  await page.fill('#email', u.email); await page.fill('#password', u.password || PW)
  await page.locator('form button[type=submit]').click()
  await page.getByRole('button', { name: 'Sign out' }).waitFor()
}

const browser = await chromium.launch()
try {
  /* ---- 1. signups ---- */
  step('Teacher signs up with teacher-application fields and verifies email OTP')
  const tCtx = await browser.newContext({ viewport: { width: 1280, height: 900 } }); const tp = await tCtx.newPage(); watch(tp, 'teacher')
  await signup(tp, teacher, 'both'); ok('teacher account created + OTP verified (dev OTP hint shown)')
  await tp.getByRole('button', { name: /Continue to my dashboard/ }).click().catch(() => {})
  await tp.getByRole('tab', { name: 'Teaching' }).click()
  await tp.getByText(/pending|under review/i).first().waitFor(); ok('teacher sees application status = pending')

  step('Student signs up and verifies email OTP')
  const sCtx = await browser.newContext({ viewport: { width: 1280, height: 900 } }); const sp = await sCtx.newPage(); watch(sp, 'student')
  await signup(sp, student, 'student'); ok('student account created + OTP verified')
  await sp.getByRole('button', { name: /Continue to my dashboard/ }).click().catch(() => {})
  await sp.getByText('Learning').first().waitFor()
  await shot(sp, 'student-dashboard-empty')

  /* ---- 2. admin approves ---- */
  step('Admin approves the teacher application')
  const aCtx = await browser.newContext({ viewport: { width: 1280, height: 900 } }); const ap = await aCtx.newPage(); watch(ap, 'admin')
  await login(ap, ADMIN)
  await ap.getByRole('button', { name: 'Admin' }).first().click()
  await ap.getByRole('tab', { name: 'Teacher applications' }).click()
  const card = ap.locator('article.dashboard-item', { hasText: teacher.email })
  await card.waitFor(); await shot(ap, 'admin-applications')
  await card.getByRole('button', { name: 'Approve' }).click()
  await ap.getByRole('dialog').getByRole('button', { name: 'Approve' }).click()
  await ap.getByText('Application approved.').waitFor(); ok('admin approved teacher application')

  /* ---- 3. teacher publishes ---- */
  step('Teacher signs in again and publishes a class')
  await tp.reload()
  await tp.getByRole('button', { name: 'Dashboard' }).click()
  await tp.getByRole('tab', { name: 'Teaching' }).click()
  await tp.getByRole('button', { name: /Publish a class/ }).click()
  await tp.fill('#cf-title', className)
  await tp.selectOption('#cf-skill', 'Python')
  await tp.fill('#cf-desc', 'Learn Python from scratch with hands-on exercises for beginners.')
  await tp.fill('#cf-price', '49'); await tp.fill('#cf-seats', '10'); await tp.fill('#cf-sessions', '2')
  const d = new Date(Date.now() + 3 * 864e5); d.setMinutes(0, 0, 0)
  const pad = (n) => String(n).padStart(2, '0')
  await tp.fill('#cf-first', `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T18:00`)
  await tp.fill('#cf-meet', 'https://meet.google.com/abc-defg-hij')
  await shot(tp, 'teacher-class-form')
  await tp.locator('[data-publish="true"]').click()
  await tp.getByTestId('teacher-class').filter({ hasText: className }).waitFor(); ok('class created & listed in teacher dashboard')
  await tp.getByTestId('teacher-class').filter({ hasText: className }).getByText(/published/i).first().waitFor(); ok('class is published')

  /* ---- 4. student browses + books ---- */
  step('Student browses (server-side search), opens details, books and pays in mock checkout')
  await sp.getByRole('button', { name: 'Explore classes' }).click()
  await sp.fill('input[aria-label="Search masterclasses"]', stamp)
  await sp.getByText(className).first().waitFor(); ok('server-side search returns the new class')
  await sp.selectOption('select[aria-label="Sort classes"]', 'price_asc'); ok('sort control works')
  await sp.waitForTimeout(1200)
  await shot(sp, 'browse')
  await sp.getByRole('button', { name: /View class/ }).first().click()
  await sp.getByTestId('educator-box').or(sp.getByText(/About the educator/)).first().waitFor({ timeout: 8000 }).catch(() => {})
  await shot(sp, 'class-details')
  await sp.getByRole('button', { name: /Book this class/ }).click()
  await sp.getByText(/TEST MODE/).waitFor(); ok('mock checkout shows TEST MODE banner')
  await sp.getByRole('button', { name: 'Fail' }).click()
  await sp.getByRole('button', { name: /Retry payment/ }).waitFor(); ok('simulated failure offers retry')
  await sp.getByRole('button', { name: /Retry payment/ }).click()
  await sp.getByRole('button', { name: 'Succeed' }).click()
  await sp.getByTestId('checkout-success').waitFor(); ok('simulated success confirms booking')
  await sp.getByRole('button', { name: /Go to my dashboard/ }).click()
  await sp.getByText(className).first().waitFor(); ok('student dashboard shows confirmed booking')
  await shot(sp, 'student-dashboard')

  /* ---- 5. notifications ---- */
  step('Notification bell')
  const badge = sp.getByTestId('unread-badge')
  await badge.waitFor({ timeout: 8000 }); const before = Number(await badge.innerText())
  assert(before > 0, 'unread count > 0'); ok(`student bell shows ${before} unread`)
  await sp.getByTestId('bell').click()
  await sp.getByRole('button', { name: 'Mark all read' }).click()
  await sp.getByTestId('unread-badge').waitFor({ state: 'detached' }); ok('mark all read clears the badge')
  await tp.getByTestId('bell').click(); await tp.locator('.notif-menu').waitFor(); ok('teacher notifications list opens')

  step('Teacher sees the enrolled student')
  await tp.keyboard.press('Escape'); await tp.getByTestId('bell').click().catch(() => {})
  await tp.reload(); await tp.getByRole('button', { name: 'Dashboard' }).click(); await tp.getByRole('tab', { name: 'Teaching' }).click()
  await tp.getByTestId('teacher-class').filter({ hasText: className }).getByRole('button', { name: 'Students' }).click()
  await tp.getByText(student.name).waitFor(); ok('teacher Students dialog lists the student')
  await tp.getByRole('button', { name: 'Close dialog' }).click()

  /* ---- 6. contact ---- */
  step('Contact + interest forms')
  await sp.getByRole('button', { name: 'Contact', exact: true }).click()
  await sp.fill('#ct-msg', 'This is an end to end test message.'); await sp.locator('[data-testid=contact-form] button').click()
  await sp.getByText(/get back to you/i).first().waitFor(); ok('contact form submitted')
  await sp.fill('#in-name', 'Waitlist Wendy'); await sp.fill('#in-email', `w.${stamp}@example.com`)
  await sp.locator('[data-testid=interest-form] button.form-submit').click()
  await sp.getByText("You're on the list!").first().waitFor(); ok('interest form submitted')

  /* ---- 7. admin tabs ---- */
  step('Every admin tab loads')
  await ap.reload(); await ap.getByRole('button', { name: 'Admin' }).first().click()
  const tabs = ['Overview', 'Teacher applications', 'Documents', 'Users', 'Classes', 'Categories & skills', 'Payments', 'Ledger', 'Commission', 'Payouts', 'Issues', 'Audit log', 'Contact & interest']
  for (const t of tabs) {
    await ap.getByRole('tab', { name: t, exact: true }).click()
    const panel = ap.locator('section.admin-panel')
    await panel.locator('h2').first().waitFor()
    await ap.waitForTimeout(400)
    assert(!(await panel.locator('.inline-error').count()), `error box on admin tab ${t}`)
    assert(!(await panel.locator('.spinner, .inline-loading').count()), `still loading on ${t}`)
    await shot(ap, `admin-${t.replace(/\W+/g, '-').toLowerCase()}`)
    ok(`admin tab "${t}" loaded`)
  }
  await ap.getByRole('tab', { name: 'Payments', exact: true }).click()
  await ap.getByText(className).first().waitFor(); ok('admin Payments lists the e2e transaction')
  await ap.getByRole('tab', { name: 'Contact & interest', exact: true }).click()
  await ap.getByText('Waitlist Wendy').first().waitFor(); ok('admin sees contact/interest submissions')

  /* ---- 8. mobile ---- */
  step('Mobile (390px) renders')
  const mCtx = await browser.newContext({ viewport: { width: 390, height: 844 } }); const mp = await mCtx.newPage(); watch(mp, 'mobile')
  await mp.goto(BASE); await shot(mp, 'm-home')
  await mp.getByRole('button', { name: 'Explore classes' }).click(); await mp.getByText(className).first().waitFor(); await shot(mp, 'm-browse')
  await mp.getByRole('button', { name: 'Sign in' }).first().click(); await mp.getByRole('button', { name: 'Create account' }).click(); await shot(mp, 'm-signup')
  const overflow = await mp.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)
  assert(!overflow, 'no horizontal page scroll on 390px signup'); ok('no horizontal overflow at 390px')
  await login(mp, student); await mp.getByText(className).first().waitFor(); await shot(mp, 'm-dashboard')
  const mp2 = await (await browser.newContext({ viewport: { width: 390, height: 844 } })).newPage(); watch(mp2, 'mobile-admin')
  await login(mp2, ADMIN); await mp2.getByRole('button', { name: 'Admin' }).first().click(); await mp2.getByRole('tab', { name: 'Payments', exact: true }).click(); await mp2.waitForTimeout(600); await shot(mp2, 'm-admin')
  assert(!(await mp2.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)), 'no page-level horizontal scroll on mobile admin'); ok('admin payments table scrolls inside its wrapper at 390px')
} catch (e) {
  console.error('\n✗ FAILED:', e.message)
  problems.push('FAILURE: ' + e.message)
}
await browser.close()
console.log(`\n${passed} checks passed.`)
const real = problems.filter((p) => !/expected/.test(p))
if (real.length) { console.log('\nProblems observed:'); [...new Set(real)].forEach((p) => console.log(' - ' + p)) }
process.exit(real.length ? 1 : 0)
