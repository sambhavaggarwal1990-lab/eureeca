import { Empty, fmtDate, money } from './ui'

export default function ClassCards({ items, onOpen, emptyTitle = 'No classes found yet.', emptyText = 'Approved teachers can publish the first masterclass.' }) {
  if (!items.length) {
    return (
      <div className="empty-state">
        <h3>{emptyTitle}</h3>
        <p>{emptyText}</p>
      </div>
    )
  }
  return (
    <div className="class-grid reveal">
      {items.map((item) => (
        <article className="class-card" key={item.id}>
          <span className="skill-tag">{item.skill}</span>
          <h3>{item.title}</h3>
          <p className="class-description">{item.description.slice(0, 150)}</p>
          <div className="class-meta">
            <span>By {item.teacher}</span>
            <span>★ {item.rating ?? 'New'}</span>
          </div>
          <div className="class-meta">
            <span>{item.college}</span>
            <span>
              {item.capacity ? (item.is_full ? 'Full' : `${item.seats_left} of ${item.capacity} seats left`) : 'Open seats'}
            </span>
          </div>
          <div className="class-meta">
            <span>{item.language}</span>
            <span>{item.next_session_at ? `Next: ${fmtDate(item.next_session_at)}` : ''}</span>
          </div>
          <div className="class-card-footer">
            <strong className="price">{money(item.price)}</strong>
            <button className="button-primary" onClick={() => onOpen(item)}>
              View class →
            </button>
          </div>
        </article>
      ))}
    </div>
  )
}

export { Empty }
