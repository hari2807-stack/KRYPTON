import { Interactive3DCard } from '../components/Interactive3DCard'
import { useCafeData } from '../database/cafeStore'
import { PageTransition } from '../transitions/PageTransition'

export function AboutPage() {
  const settings = useCafeData((s) => s.settings)
  const reviews = useCafeData((s) => s.reviews)

  return (
    <PageTransition section="about">
      <section className="section-stage">
        <p className="kicker">The room</p>
        <h1 className="display">About</h1>
        <div className="card-grid">
          <Interactive3DCard className="admin-card" style={{ padding: '1.3rem' }}>
            <h2>{settings?.name || 'OPEN CAFE'}</h2>
            <p className="lede">
              {settings?.description ||
                'We built a café for unhurried mornings and long tables. This digital twin is the same room: wood, light, and a kitchen that still cooks.'}
            </p>
          </Interactive3DCard>
          <Interactive3DCard className="admin-card" style={{ padding: '1.3rem' }}>
            <p className="kicker">Hours</p>
            <p className="lede">
              {settings?.opening_time?.slice(0, 5)} — {settings?.closing_time?.slice(0, 5)}
            </p>
            <p className="lede">{settings?.address}</p>
          </Interactive3DCard>
        </div>
        <div className="card-grid">
          {reviews.slice(0, 4).map((review) => (
            <Interactive3DCard key={review.id} className="admin-card" style={{ padding: '1.1rem' }}>
              <p className="kicker">{'★'.repeat(review.rating)}</p>
              <p>{review.comment}</p>
              <p className="lede">— {review.customer_name}</p>
            </Interactive3DCard>
          ))}
        </div>
      </section>
    </PageTransition>
  )
}
