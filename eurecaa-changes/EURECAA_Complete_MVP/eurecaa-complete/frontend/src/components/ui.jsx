import { useCallback, useEffect, useRef, useState } from 'react'
import { assetUrl } from '../api'

export function fmtDate(value) {
  if (!value) return '—'
  return new Date(value).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })
}

export function money(value) {
  if (value === null || value === undefined) return '—'
  return '₹' + Number(value).toLocaleString('en-IN', { maximumFractionDigits: 2 })
}

// <input type="datetime-local"> gives local wall time; send an unambiguous instant.
export function toIso(localValue) {
  return new Date(localValue).toISOString()
}

export function minLocalDateTime() {
  const d = new Date(Date.now() + 10 * 60 * 1000)
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset())
  return d.toISOString().slice(0, 16)
}

export function splitList(text, max = 99) {
  const seen = new Set()
  const out = []
  String(text || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
    .forEach((s) => {
      if (!seen.has(s.toLowerCase())) {
        seen.add(s.toLowerCase())
        out.push(s)
      }
    })
  return out.slice(0, max)
}

export function fmtSize(bytes) {
  if (!bytes) return ''
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

// Images (clickable thumbnails) and PDFs (download links) attached to a class description.
export function MediaGallery({ items }) {
  if (!items?.length) return null
  const images = items.filter((m) => m.is_image)
  const files = items.filter((m) => !m.is_image)
  return (
    <div className="media-gallery">
      {images.length > 0 && (
        <div className="media-grid">
          {images.map((m) => (
            <a key={m.id} href={assetUrl(m.url)} target="_blank" rel="noopener noreferrer" title={m.name}>
              <img src={assetUrl(m.url)} alt={m.name} loading="lazy" />
            </a>
          ))}
        </div>
      )}
      {files.map((m) => (
        <a key={m.id} className="media-file" href={assetUrl(m.url)} target="_blank" rel="noopener noreferrer">
          📄 {m.name} <small>({fmtSize(m.size)})</small>
        </a>
      ))}
    </div>
  )
}

export function Pill({ value }) {
  if (!value) return null
  return <span className={`pill pill-${String(value).replace(/_/g, '-')}`}>{String(value).replace(/_/g, ' ')}</span>
}

export function Spinner({ label = 'Loading…' }) {
  return (
    <div className="inline-loading" role="status">
      <span className="spinner" aria-hidden="true" />
      {label}
    </div>
  )
}

export function ErrorBox({ error, onRetry }) {
  if (!error) return null
  return (
    <div className="inline-error" role="alert">
      <span>{error.message || String(error)}</span>
      {onRetry && (
        <button type="button" className="button-light" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  )
}

export function Empty({ children }) {
  return <p className="muted-text">{children}</p>
}

export function Pager({ data, onPage }) {
  if (!data || data.pages <= 1) return null
  return (
    <div className="pager">
      <button type="button" className="button-light" disabled={data.page <= 1} onClick={() => onPage(data.page - 1)}>
        ← Prev
      </button>
      <span>
        Page {data.page} of {data.pages} · {data.total} total
      </span>
      <button type="button" className="button-light" disabled={data.page >= data.pages} onClick={() => onPage(data.page + 1)}>
        Next →
      </button>
    </div>
  )
}

// Loads data on mount / when deps change, with loading + error state and a manual reload.
export function useAsync(fn, deps = []) {
  const fnRef = useRef(fn)
  fnRef.current = fn
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const [tick, setTick] = useState(0)
  useEffect(() => {
    let cancelled = false
    setState((s) => ({ ...s, loading: true, error: null }))
    fnRef
      .current()
      .then((data) => !cancelled && setState({ data, error: null, loading: false }))
      .catch((error) => !cancelled && setState({ data: null, error, loading: false }))
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick])
  const reload = useCallback(() => setTick((t) => t + 1), [])
  return { ...state, reload }
}

// Wraps an async action with a busy flag.
export function useAction() {
  const [busy, setBusy] = useState(false)
  const run = useCallback(async (fn) => {
    setBusy(true)
    try {
      return await fn()
    } finally {
      setBusy(false)
    }
  }, [])
  return [busy, run]
}

export function DataTable({ columns, rows, empty = 'Nothing here yet.' }) {
  if (!rows?.length) return <Empty>{empty}</Empty>
  return (
    <div className="table-wrap">
      <table className="data-table">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key || c.label}>{c.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={row.id || i}>
              {columns.map((c) => (
                <td key={c.key || c.label} data-label={c.label}>
                  {c.render ? c.render(row) : row[c.key]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
