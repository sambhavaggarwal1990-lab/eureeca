# EURECAA API Feature Map

Base URL: `/api`; versioned APIs use `/api/v1`. Interactive OpenAPI docs are served at `/docs`.

| Domain | Method and path | Access |
|---|---|---|
| Health | `GET /health` | Public |
| Signup/login/logout | `POST /api/signup`, `POST /api/login`, `POST /api/logout`, `GET /api/me` | Public/authenticated |
| Email OTP | `POST /api/v1/auth/send-otp`, `POST /api/v1/auth/verify-otp` | Public |
| Manual verification | `POST /api/v1/verification/documents` | Authenticated pending user |
| Document review | `GET /api/v1/admin/verification/documents`, `GET /api/v1/admin/verification/documents/{id}/download`, `POST /api/v1/admin/verification/documents/{id}/decision` | Admin |
| Teacher applications | `POST /api/v1/teachers/apply`, `GET /api/v1/teachers/{user_id}` | Authenticated/public approved profile |
| Teacher admin | `GET /api/v1/admin/teacher-applications`, `POST /api/v1/admin/teacher-applications/{id}/decision` | Admin |
| Profile | `GET/PATCH /api/v1/profiles/me`, `PUT /api/v1/profiles/me/skills` | Authenticated |
| Skills/categories | `GET /api/v1/skills`, `GET /api/v1/categories`, `POST /api/v1/admin/skills`, `POST /api/v1/admin/categories` | Public reads/admin writes |
| Class discovery | `GET /api/classes`, `GET /api/v1/classes`, `GET /api/v1/classes/{id}` | Public |
| Class management | `POST /api/classes`, `PATCH /api/v1/classes/{id}`, `DELETE /api/v1/classes/{id}`, `GET /api/v1/classes/{id}/students` | Approved teacher/admin |
| Sessions | `POST /api/v1/classes/{id}/sessions`, `GET /api/v1/sessions/{id}`, `POST /api/v1/sessions/{id}/attendance` | Teacher/admin/enrolled student as applicable |
| Enrollment/bookings | `POST /api/enroll`, `GET /api/v1/bookings`, `POST /api/v1/bookings/{id}/cancel` | Authenticated student |
| Payments | `POST /api/v1/payments/orders`, `POST /api/v1/payments/mock/complete`, `POST /api/v1/payments/razorpay/verify`, `POST /api/v1/payments/razorpay/webhook` | Student / signed gateway webhook |
| Commission | `GET /api/v1/payments/commission-preview`, `GET/PATCH /api/v1/admin/commission-rules` | Authenticated/admin |
| Dashboards | `GET /api/dashboard`, `GET /api/v1/dashboard/student`, `GET /api/v1/dashboard/teacher` | Authenticated |
| Notifications | `GET /api/v1/notifications`, `POST /api/v1/notifications/{id}/read`, `POST /api/v1/notifications/read-all` | Authenticated |
| Reviews | `POST /api/reviews`, `POST /api/v1/reviews` | Authenticated eligible student |
| Contact/interest | `POST /api/v1/contact`, `POST /api/v1/interest` | Public |
| Admin | `/api/admin/*`, `/api/v1/admin/users`, `/api/v1/admin/overview/full`, `/api/v1/admin/payments`, `/api/v1/admin/payouts`, `/api/v1/admin/contact`, `/api/v1/admin/support/issues` | Admin |
| Reminder job | `POST /api/v1/admin/sessions/send-reminders` | `X-Cron-Secret` |
