import { motion } from 'framer-motion'
import { Interactive3DCard } from '../components/Interactive3DCard'
import { EmptyState, ErrorState } from '../components/ErrorState'
import { useCafeData } from '../database/cafeStore'
import { optimizedImageUrl } from '../lib/format'
import { PageTransition, rise, stagger } from '../transitions/PageTransition'

export function OffersPage() {
  const { offers, error, load } = useCafeData()
  const now = Date.now()
  const live = offers.filter((offer) => {
    const start = offer.starts_at ? new Date(offer.starts_at).getTime() : 0
    const end = offer.ends_at ? new Date(offer.ends_at).getTime() : Infinity
    return start <= now && now <= end
  })

  return (
    <PageTransition section="offers">
      <section className="section-stage">
        <p className="kicker">The board</p>
        <h1 className="display">Offers</h1>
        <p className="lede">A promotional wall inside the café — posters hanging at different depths, not a coupon grid.</p>
        {error ? (
          <ErrorState title="Offers could not be loaded" message={error} actionLabel="Retry" onAction={() => void load()} />
        ) : null}
        {live.length === 0 && !error ? (
          <EmptyState title="No live offers" message="When the house posts a table story, it will appear on this wall." />
        ) : (
          <motion.div className="card-grid" variants={stagger} initial="hidden" animate="show">
            {live.map((offer, index) => (
              <motion.div key={offer.id} variants={rise} style={{ transform: `translateZ(${index * 24}px)` }}>
                <Interactive3DCard className="offer-card">
                  {optimizedImageUrl(offer.image_url) ? (
                    <img src={optimizedImageUrl(offer.image_url) ?? ''} alt={offer.title} />
                  ) : (
                    <div style={{ height: 180, background: 'rgba(201,168,108,0.15)' }} />
                  )}
                  <div className="body">
                    <div className="badge">{Math.round(Number(offer.discount_percent))}% off</div>
                    <h3>{offer.title}</h3>
                    <p className="lede">{offer.description}</p>
                  </div>
                </Interactive3DCard>
              </motion.div>
            ))}
          </motion.div>
        )}
      </section>
    </PageTransition>
  )
}
