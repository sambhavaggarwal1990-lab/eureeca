import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import ClassCards from './ClassCards'
import { ErrorBox, Spinner } from './ui'

const SORTS = [['newest', 'Newest'], ['soonest', 'Starting soonest'], ['price_asc', 'Price: low to high'], ['price_desc', 'Price: high to low'], ['rating', 'Top rated'], ['popular', 'Most popular']]

export default function BrowsePage({ ctx }) {
  const { categories, config } = ctx
  const [search, setSearch] = useState('')
  const [q, setQ] = useState('')
  const [teacher, setTeacher] = useState('')
  const [teacherQ, setTeacherQ] = useState('')
  const [skill, setSkill] = useState('all')
  const [language, setLanguage] = useState('')
  const [sort, setSort] = useState('newest')
  const [state, setState] = useState({ items: [], total: 0, page: 0, pages: 1 })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const seq = useRef(0)

  useEffect(() => { const t = setTimeout(() => setQ(search.trim()), 300); return () => clearTimeout(t) }, [search])
  useEffect(() => { const t = setTimeout(() => setTeacherQ(teacher.trim()), 300); return () => clearTimeout(t) }, [teacher])

  const load = useCallback(async (page) => {
    const id = ++seq.current
    setLoading(true); setError(null)
    try {
      const d = await api.get('/classes', { q, teacher: teacherQ, skill, language, sort, page, page_size: 12 })
      if (id !== seq.current) return
      setState((s) => ({ ...d, items: page === 1 ? d.items : [...s.items, ...d.items] }))
    } catch (e) { if (id === seq.current) setError(e) } finally { if (id === seq.current) setLoading(false) }
  }, [q, teacherQ, skill, language, sort])
  useEffect(() => { load(1) }, [load, ctx.version])

  const filtered = q || teacherQ || skill !== 'all' || language
  const reset = () => { setSearch(''); setTeacher(''); setSkill('all'); setLanguage('') }
  const skills = categories.flatMap((c) => c.skills.map((s) => s.name))

  return (
    <section className="content-section browse-section">
      <div className="browse-hero reveal">
        <div className="browse-hero-copy">
          <span className="eyebrow">THE EURECAA CLASSROOM</span>
          <h1>Find your next<br /><span>aha moment.</span></h1>
          <p className="section-intro">Great skills aren't limited to expensive courses. Discover practical masterclasses taught by students who have been exactly where you are.</p>
        </div>
        <div className="browse-highlight"><span className="browse-highlight-icon">✦</span>
          <div><strong>Knowledge grows when shared.</strong><span>Learn directly from your peers.</span></div></div>
      </div>

      <div className="discovery-toolbar reveal">
        <label className="discovery-search">
          <span className="discovery-search-icon" aria-hidden="true">⌕</span>
          <input type="search" placeholder="Search Python, design, AI..." aria-label="Search masterclasses" value={search} onChange={(e) => setSearch(e.target.value)} />
          {search && <button type="button" className="search-clear" onClick={() => setSearch('')} aria-label="Clear search">×</button>}
        </label>
        <span className="discovery-count"><strong>{state.total}</strong> {state.total === 1 ? 'class' : 'classes'} available</span>
      </div>

      <div className="filter-row reveal">
        <input type="search" aria-label="Filter by teacher" placeholder="Teacher name" value={teacher} onChange={(e) => setTeacher(e.target.value)} />
        <select aria-label="Language" value={language} onChange={(e) => setLanguage(e.target.value)}>
          <option value="">Any language</option>{(config?.languages || []).map((l) => <option key={l}>{l}</option>)}
        </select>
        <select aria-label="Sort classes" value={sort} onChange={(e) => setSort(e.target.value)}>
          {SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </div>

      <div className="discovery-categories reveal" role="group" aria-label="Filter classes by skill">
        <button type="button" className={`category-chip ${skill === 'all' ? 'active' : ''}`} aria-pressed={skill === 'all'} onClick={() => setSkill('all')}>All classes</button>
        {skills.map((s) => <button type="button" key={s} className={`category-chip ${skill === s ? 'active' : ''}`} aria-pressed={skill === s} onClick={() => setSkill(s)}>{s}</button>)}
      </div>

      <div className="discovery-results-heading reveal">
        <div><span className="eyebrow">LEARN SOMETHING NEW</span><h2>Explore masterclasses</h2></div>
        {filtered ? <button type="button" className="discovery-reset" onClick={reset}>Clear filters ×</button> : null}
      </div>

      {error ? <ErrorBox error={error} onRetry={() => load(1)} /> : loading && !state.items.length ? <Spinner /> : (
        <>
          <ClassCards items={state.items} onOpen={(c) => ctx.setModal({ type: 'details', id: c.id })}
            emptyTitle={filtered ? 'No classes match these filters.' : 'No classes found yet.'}
            emptyText={filtered ? 'Try a different search or clear the filters.' : 'Approved teachers can publish the first masterclass.'} />
          {state.page < state.pages && (
            <div className="pager"><button className="button-light" disabled={loading} onClick={() => load(state.page + 1)} data-testid="load-more">{loading ? 'Loading…' : 'Load more'}</button></div>)}
        </>)}
    </section>
  )
}
