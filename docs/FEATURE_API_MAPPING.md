# Frontend feature → API mapping

Frontend: `EURECAA_Complete_MVP/eurecaa-complete/frontend` (React/Vite). API base `/api/v1` (override with `VITE_API_URL`; dev proxy in `vite.config.js`).
Status: **E2E** = exercised by `frontend/e2e/run.mjs` (real UI → real backend, 35 checks, 0 console errors / failed requests). **Not verified** = code written and builds, but not driven by the e2e script (no manual verification either).

| Feature / page / button | Endpoint(s) | Status |
|---|---|---|
| App start: config, skills, session restore | `GET /config`, `GET /categories`, `GET /auth/me` | E2E |
| 401 → clear token + sign-in screen | `api.js` handler | Not verified |
| Sign up (full SRS fields, role, teacher-application fields) | `POST /auth/register` | E2E (student + teacher/both) |
| Email OTP verify, dev-OTP hint | `POST /auth/verify-email` | E2E |
| Resend OTP w/ 30 s cooldown | `POST /auth/resend-otp` | Not verified |
| Non-college email: fee-slip/ID upload + status | `POST /verification/documents` (multipart), `GET /verification/documents` | Not verified |
| Sign in / Sign out | `POST /auth/login`, `POST /auth/logout` | E2E |
| Home featured classes | `GET /classes?page_size=6` | E2E |
| Browse: search, sort | `GET /classes?q=&sort=` | E2E |
| Browse: skill chip, language, teacher name filters, Load more | `GET /classes?skill=&language=&teacher=&page=` | Not verified |
| Class details: schedules, seats, rating, reviews, educator profile | `GET /classes/{id}`, `/classes/{id}/reviews`, `/teachers/{teacher_id}` | E2E (details/schedule/reviews empty-state; educator link rendered, not clicked) |
| Book class | `POST /bookings` | E2E |
| Mock checkout: Fail → Retry → Succeed | `POST /payments/{id}/mock/simulate`, `POST /payments/orders` | E2E (Pending outcome not verified) |
| Razorpay checkout + signature verify | `POST /payments/{id}/verify` + checkout.js | Not verified (no credentials) |
| Seat-hold countdown/expiry | `hold_expires_at` | Not verified (expiry not reached) |
| Complete payment for pending booking / cancel booking | `POST /payments/orders`, `POST /bookings/{id}/cancel` | Not verified |
| Student dashboard (stats, upcoming, bookings, payments, activity) | `GET /dashboard/student` | E2E |
| Join session (placeholder `.invalid` links never opened) | `POST /sessions/{id}/join` | Not verified |
| Review a class | `GET /reviews/eligible`, `POST /reviews` | Not verified |
| Edit profile + photo | `PATCH /users/me`, `POST /profiles/me/photo` | Not verified |
| Apply to teach (dashboard) / status panel | `POST /teachers/apply` | E2E (via signup; status "pending" shown) |
| Publish class (first session → ISO) | `POST /classes`, `POST /classes/{id}/publish` | E2E |
| Teacher dashboard: list, students | `GET /dashboard/teacher`, `GET /classes/{id}/students` | E2E |
| Edit / unpublish / cancel class / add session / reschedule / cancel session | `PATCH /classes/{id}`, `POST …/unpublish`, `…/cancel`, `…/schedules`, `PATCH /sessions/{id}`, `POST /sessions/{id}/cancel` | Not verified |
| Notification bell (badge, 60 s poll, mark all read) | `GET /notifications/unread-count`, `GET /notifications`, `POST /notifications/read-all` | E2E |
| Mark single notification read | `POST /notifications/{id}/read` | Not verified |
| Contact form / waitlist (interest) form | `POST /contact`, `POST /contact/interest` | E2E |
| Report an issue | `POST /contact/report` | Not verified |
| Admin: Overview | `GET /admin/analytics` | E2E (loads) |
| Admin: Teacher applications list + approve | `GET/POST /admin/teacher-applications[/{id}/decision]` | E2E (approve); reject not verified |
| Admin: Documents list; view (authenticated blob); approve/reject | `GET /admin/verification/documents`, `…/{id}/file`, `POST …/{id}/decision` | list E2E; view/decide not verified |
| Admin: Users list/search; suspend/reactivate | `GET /admin/users`, `PATCH /admin/users/{id}/status` | list E2E; actions not verified |
| Admin: Classes; unpublish/cancel | `GET /admin/classes`, `POST …/unpublish`, `…/cancel` | list E2E; actions not verified |
| Admin: Categories & skills CRUD | `GET/POST /admin/categories`, `PATCH/DELETE …/{id}`, `POST /admin/skills`, `PATCH …/{id}` | list E2E; mutations not verified |
| Admin: Payments; complete refund | `GET /admin/payments`, `POST …/{id}/refund` | list E2E; refund not verified |
| Admin: Ledger | `GET /admin/transactions` | E2E (loads) |
| Admin: Commission view/edit (tax-basis assumption note) | `GET/PUT /admin/commission` | view E2E; save not verified |
| Admin: Payouts balances/create/mark paid/failed | `GET /admin/payouts/balances`, `GET/POST /admin/payouts`, `…/mark-paid`, `…/mark-failed` | lists E2E; actions not verified |
| Admin: Issues; resolve/dismiss | `GET /admin/issues`, `PATCH /admin/issues/{id}` | list E2E; actions not verified |
| Admin: Audit log, Contact submissions | `GET /admin/logs`, `GET /admin/contact-submissions` | E2E (submission visible) |
| Mobile 390 px: home, browse, signup, dashboard, admin | — | E2E (no horizontal overflow; screenshots reviewed) |

Run: start backend (`uvicorn app.main:app`), `npm run dev`, then `SHOTS=<dir> node e2e/run.mjs` (needs `playwright`; admin creds via `ADMIN_EMAIL`/`ADMIN_PASSWORD`, default `admin@eurecaa.dev` / `AdminPass123`).
