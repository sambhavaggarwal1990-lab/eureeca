# Assumptions awaiting sign-off
1. **Tax basis (SRS ambiguous).** Default: 3% of the gross price, deducted from the teacher's share. Configurable: `TAX_BASIS=gross|commission`, `TAX_DEDUCTED_FROM_TEACHER`.
2. **Commission.** 23% for prices up to ₹1000, 27% above. Stored in `commission_configs`, editable by admin.
3. **Price range.** ₹59–199 (`MIN/MAX_CLASS_PRICE_INR`; the minimum can never be set below ₹59). The 27% tier only applies if the maximum is raised.
   **Seats and sessions.** 1–10 each (`MAX_CLASS_CAPACITY`, `MAX_CLASS_SESSIONS`; both are capped at 10 in code). Seats are required, so there is no "unlimited" class.
4. **Refunds.** Automatic when a double charge or a late payment finds no seat. Voluntary refund cut-off: `REFUND_CUTOFF_HOURS` before the first session. Admin can refund manually.
5. **Seat hold.** 15 minutes (`BOOKING_HOLD_MINUTES`).
6. **Reviews.** Only confirmed students after at least one completed session (`REVIEW_REQUIRES_ATTENDANCE` optional).
7. **Verification documents.** Private storage, admin-only access, deleted after a decision unless `DELETE_DOCS_AFTER_VERIFICATION=false`.
8. **Video.** Teacher supplies a Meet/Zoom/Teams/Jitsi link; the mock provider returns a clearly fake `.invalid` URL. No real links are generated.
9. **Website content management** (SRS) is out of scope.
10. **Rate limiter** is in-memory per instance; use a shared store (e.g. Redis) when scaling beyond one instance.
11. **Uploads disk** must be persistent (Render disk); ephemeral storage loses documents.
12. **Razorpay adapter** is unit-tested (signatures, payloads) but NOT tested against the live API. Test in Razorpay test mode before launch.
