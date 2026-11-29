import { useEffect, useState } from 'react'
import { api } from '../api'
import { fmtDate, money, useAction } from './ui'

function loadRazorpay() {
  return new Promise((resolve, reject) => {
    if (window.Razorpay) return resolve(window.Razorpay)
    const s = document.createElement('script')
    s.src = 'https://checkout.razorpay.com/v1/checkout.js'
    s.onload = () => resolve(window.Razorpay)
    s.onerror = () => reject(new Error('Could not load the payment gateway. Check your connection.'))
    document.body.appendChild(s)
    return undefined
  })
}

function useCountdown(iso) {
  const [left, setLeft] = useState(() => (iso ? Math.max(0, Math.floor((new Date(iso) - Date.now()) / 1000)) : null))
  useEffect(() => {
    if (!iso) return undefined
    const tick = () => setLeft(Math.max(0, Math.floor((new Date(iso) - Date.now()) / 1000)))
    tick()
    const t = setInterval(tick, 1000)
    return () => clearInterval(t)
  }, [iso])
  return left
}

// Payment dialog. Price shown is the student price only. Nothing the browser reports is trusted:
// the server confirms via signed gateway events (mock simulate / webhook) or a verified signature.
export default function Checkout({ ctx, booking: initial, close }) {
  const { config, notify, bump, setModal } = ctx
  const [booking, setBooking] = useState(initial)
  const [checkout, setCheckout] = useState(initial.checkout)
  const [paymentId, setPaymentId] = useState(initial.payment_id || initial.checkout?.payment_id)
  const [phase, setPhase] = useState(initial.status === 'confirmed' ? 'success' : 'pay')
  const [message, setMessage] = useState('')
  const [busy, run] = useAction()
  const left = useCountdown(phase === 'success' ? null : booking.hold_expires_at)
  const expired = phase !== 'success' && left === 0
  const isMock = checkout?.provider === 'mock' || (config?.payments_are_mock && checkout?.is_mock !== false)

  function finish(res) {
    if (res.booking) setBooking(res.booking)
    if (res.booking?.checkout) setCheckout(res.booking.checkout)
    if (res.booking?.payment_id) setPaymentId(res.booking.payment_id)
  }

  async function simulate(outcome) {
    setMessage('')
    try {
      const res = await run(() => api.post(`/payments/${paymentId}/mock/simulate`, { outcome }))
      finish(res)
      bump()
      if (res.outcome === 'confirmed') setPhase('success')
      else if (res.outcome === 'failed') { setPhase('failed'); setMessage(res.payment?.failure_reason || 'The payment failed.') }
      else if (res.outcome === 'pending') { setPhase('pending'); setMessage('Your payment is processing.') }
      else if (res.outcome === 'paid_but_unfulfilled_refund') { setPhase('failed'); setMessage('Payment was received but your seat could not be held. A refund has been queued.') }
      else setMessage(`Result: ${res.outcome}`)
    } catch (err) {
      setMessage(err.message)
    }
  }

  async function retry() {
    setMessage('')
    try {
      const res = await run(() => api.post('/payments/orders', { enrollment_id: booking.id }))
      setCheckout(res.checkout)
      setPaymentId(res.payment.id)
      setPhase('pay')
    } catch (err) {
      setMessage(err.message)
    }
  }

  async function payWithRazorpay() {
    setMessage('')
    try {
      const Razorpay = await run(loadRazorpay)
      const rz = new Razorpay({
        key: checkout.key_id, order_id: checkout.order_id, amount: checkout.amount, currency: checkout.currency,
        name: 'EURECAA', description: booking.title,
        handler: async (resp) => {
          try {
            const res = await api.post(`/payments/${paymentId}/verify`, {
              provider_payment_id: resp.razorpay_payment_id, signature: resp.razorpay_signature,
            })
            setBooking(res.booking)
            bump()
            setPhase(res.booking.status === 'confirmed' ? 'success' : 'pending')
          } catch (err) {
            setMessage(err.message)
          }
        },
        modal: { ondismiss: () => setMessage('Payment window closed. You can try again.') },
      })
      rz.on?.('payment.failed', (r) => { setPhase('failed'); setMessage(r.error?.description || 'The payment failed.') })
      rz.open()
    } catch (err) {
      setMessage(err.message)
    }
  }

  function cancelBooking() {
    setModal({
      type: 'confirm', title: 'Cancel this booking?', message: 'Your seat reservation will be released.', confirmLabel: 'Cancel booking',
      onConfirm: async () => {
        await api.post(`/bookings/${booking.id}/cancel`, {})
        bump()
        notify('Booking cancelled.', 'success')
      },
    })
  }

  if (phase === 'success') {
    return (
      <div className="checkout" data-testid="checkout-success">
        <h2>You&apos;re in! 🎉</h2>
        <p className="muted-text">Your booking for <strong>{booking.title}</strong> is confirmed. Your joining link is on your dashboard.</p>
        <button className="button-primary form-submit" onClick={() => { close(); ctx.go('dashboard') }}>Go to my dashboard →</button>
      </div>
    )
  }

  const mm = left !== null ? `${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}` : ''
  return (
    <div className="checkout">
      <h2>Complete your payment</h2>
      <div className="checkout-summary">
        <div><span>CLASS</span><strong>{booking.title}</strong></div>
        <div><span>TEACHER</span><strong>{booking.teacher}</strong></div>
        <div><span>TOTAL</span><strong className="price">{money(booking.price)}</strong></div>
      </div>

      {isMock && (
        <div className="test-banner" role="note">
          <strong>TEST MODE — no real money is charged.</strong> This is a simulated payment gateway for development. Choose an outcome to see how the booking reacts.
        </div>
      )}

      {expired ? (
        <>
          <p className="form-error">Your seat reservation expired. Please book the class again.</p>
          <button className="button-primary form-submit" onClick={close}>Close</button>
        </>
      ) : (
        <>
          {left !== null && <p className="muted-text">Seat held for <strong>{mm}</strong> (reservation lasts {config?.booking_hold_minutes ?? 15} min).</p>}
          {message && <p className={phase === 'failed' ? 'form-error' : 'muted-text'} role="status">{message}</p>}

          {phase === 'failed' ? (
            <button className="button-primary form-submit" disabled={busy} onClick={retry}>{busy ? 'Please wait…' : 'Retry payment'}</button>
          ) : isMock ? (
            <div className="mock-actions">
              <button className="button-primary" disabled={busy} onClick={() => simulate('success')}>Succeed</button>
              <button className="button-light" disabled={busy} onClick={() => simulate('failed')}>Fail</button>
              <button className="button-light" disabled={busy} onClick={() => simulate('pending')}>Pending</button>
            </div>
          ) : (
            <button className="button-primary form-submit" disabled={busy} onClick={payWithRazorpay}>{busy ? 'Opening…' : `Pay ${money(booking.price)} (UPI / Card / Net banking)`}</button>
          )}
          {phase === 'pending' && isMock && <p className="form-footnote">A pending payment can still be completed or failed — choose another outcome above.</p>}
          <p className="form-footnote">
            <button type="button" className="link-button" onClick={cancelBooking}>Cancel this booking</button>
            {booking.hold_expires_at && <> · reserved until {fmtDate(booking.hold_expires_at)}</>}
          </p>
        </>
      )}
    </div>
  )
}
