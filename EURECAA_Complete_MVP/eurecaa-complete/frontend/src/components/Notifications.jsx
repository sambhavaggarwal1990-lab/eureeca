import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { ErrorBox, fmtDate } from './ui'

export default function Notifications({ ctx }) {
  const [open, setOpen] = useState(false)
  const [unread, setUnread] = useState(0)
  const [items, setItems] = useState(null)
  const [error, setError] = useState(null)
  const box = useRef(null)

  const refreshCount = useCallback(async () => {
    try { setUnread((await api.get('/notifications/unread-count')).unread_count) } catch { /* transient; next poll retries */ }
  }, [])
  const loadList = useCallback(async () => {
    try { setError(null); const d = await api.get('/notifications', { page_size: 15 }); setItems(d.items); setUnread(d.unread_count) } catch (e) { setError(e) }
  }, [])

  useEffect(() => { refreshCount(); const t = setInterval(refreshCount, 60000); return () => clearInterval(t) }, [refreshCount])
  useEffect(() => { refreshCount(); if (open) loadList() }, [ctx.version]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!open) return undefined
    const close = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])

  async function toggle() {
    const next = !open
    setOpen(next)
    if (next) loadList()
  }
  async function read(n) {
    if (n.is_read) return
    try { const r = await api.post(`/notifications/${n.id}/read`); setUnread(r.unread_count); setItems((l) => l.map((x) => (x.id === n.id ? { ...x, is_read: true } : x))) } catch (e) { ctx.notify(e.message, 'error') }
  }
  async function readAll() {
    try { await api.post('/notifications/read-all'); setUnread(0); setItems((l) => (l || []).map((x) => ({ ...x, is_read: true }))) } catch (e) { ctx.notify(e.message, 'error') }
  }

  return (
    <div className="bell-wrap" ref={box}>
      <button type="button" className="button-ghost bell" onClick={toggle} aria-label={`Notifications, ${unread} unread`} aria-expanded={open} data-testid="bell">
        🔔{unread > 0 && <span className="badge" data-testid="unread-badge">{unread > 99 ? '99+' : unread}</span>}
      </button>
      {open && (
        <div className="notif-menu" role="dialog" aria-label="Notifications">
          <div className="notif-head"><strong>Notifications</strong>
            <button className="link-button" onClick={readAll} disabled={!unread}>Mark all read</button></div>
          {error ? <ErrorBox error={error} onRetry={loadList} /> : !items ? <p className="muted-text">Loading…</p> : !items.length ? <p className="muted-text">You're all caught up.</p> : (
            <ul>{items.map((n) => (
              <li key={n.id} className={n.is_read ? '' : 'unread'}>
                <button onClick={() => read(n)}><strong>{n.title}</strong><span>{n.body}</span><small>{fmtDate(n.created_at)}{n.is_read ? '' : ' · tap to mark read'}</small></button>
              </li>))}</ul>)}
        </div>
      )}
    </div>
  )
}
