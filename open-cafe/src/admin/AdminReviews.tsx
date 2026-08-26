import { useMemo, useState } from 'react'
import { EmptyState } from '../components/ErrorState'
import { Interactive3DCard } from '../components/Interactive3DCard'
import { useCafeData } from '../database/cafeStore'
import { getSupabase } from '../lib/supabase'
import { PageTransition } from '../transitions/PageTransition'
import { AdminLayout } from './AdminLayout'
import type { Review } from '../types'

export function AdminReviews() {
  const { reviews, load } = useCafeData()
  const [query, setQuery] = useState('')
  const [min, setMin] = useState(0)
  const [open, setOpen] = useState<Review | null>(null)

  const filtered = useMemo(
    () =>
      reviews.filter(
        (review) =>
          review.rating >= min &&
          `${review.customer_name} ${review.comment}`.toLowerCase().includes(query.toLowerCase()),
      ),
    [min, query, reviews],
  )
  const avg = reviews.length ? reviews.reduce((n, r) => n + r.rating, 0) / reviews.length : 0
  const dist = [1, 2, 3, 4, 5].map((n) => reviews.filter((r) => r.rating === n).length)

  return (
    <PageTransition section="admin-reviews">
      <AdminLayout>
        <h1 className="display" style={{ fontSize: '3rem' }}>
          Reviews
        </h1>
        <div className="kpi-grid">
          <div className="kpi glass">
            <span className="kicker">Average</span>
            <b>{avg ? avg.toFixed(2) : '—'}</b>
          </div>
          <div className="kpi glass">
            <span className="kicker">Total</span>
            <b>{reviews.length}</b>
          </div>
          <div className="kpi glass">
            <span className="kicker">Distribution</span>
            <b>{dist.join(' / ')}</b>
          </div>
        </div>
        <div className="row" style={{ margin: '1rem 0' }}>
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search" />
          <select value={min} onChange={(e) => setMin(Number(e.target.value))}>
            <option value={0}>All ratings</option>
            {[5, 4, 3, 2, 1].map((n) => (
              <option key={n} value={n}>
                {n}+ stars
              </option>
            ))}
          </select>
        </div>
        {filtered.length === 0 ? (
          <EmptyState title="No reviews match" message="Guests can leave notes from the public room once the database is live." />
        ) : (
          <div className="card-grid">
            {filtered.map((review) => (
              <Interactive3DCard key={review.id} className="admin-card" style={{ padding: '1rem' }} onClick={() => setOpen(review)}>
                <p className="kicker">{'★'.repeat(review.rating)}</p>
                <h3>{review.customer_name}</h3>
                <p className="lede">{review.comment}</p>
                <button
                  className="btn ghost"
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation()
                    void getSupabase().from('reviews').delete().eq('id', review.id).then(() => load())
                  }}
                >
                  Delete
                </button>
              </Interactive3DCard>
            ))}
          </div>
        )}
        {open ? (
          <aside className="detail-panel glass">
            <p className="kicker">Guest note</p>
            <h2>{open.customer_name}</h2>
            <p>{open.comment}</p>
            <button className="btn" type="button" onClick={() => setOpen(null)}>
              Close
            </button>
          </aside>
        ) : null}
      </AdminLayout>
    </PageTransition>
  )
}
