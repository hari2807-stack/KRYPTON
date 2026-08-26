import { motion } from 'framer-motion'
import { Link } from 'react-router-dom'
import { getOpenStatus } from '../lib/hours'
import { useCafeData } from '../database/cafeStore'
import { PageTransition } from '../transitions/PageTransition'

export function HomePage() {
  const settings = useCafeData((s) => s.settings)
  const status = getOpenStatus(settings?.weekly_schedule, new Date(), settings?.opening_time, settings?.closing_time)
  const name = settings?.name || 'OPEN CAFE'

  return (
    <PageTransition section="home">
      <section className="section-stage">
        <motion.div className="glass hero-panel" initial={{ z: -120, opacity: 0 }} animate={{ z: 40, opacity: 1 }}>
          <p className="kicker">Enter · Explore · Stay</p>
          <h1 className="display">{name}</h1>
          <p className="lede">
            {settings?.description ||
              'A sunlit neighbourhood café translated into a living digital room. Walk the floor. Sit with the menu. Order from the table.'}
          </p>
          <p className="lede">{status.reason}</p>
          <div className="row" style={{ marginTop: '1.1rem' }}>
            <Link className="btn solid" to="/menu">
              Walk to the counter
            </Link>
            <Link className="btn" to="/offers">
              Tonight’s board
            </Link>
          </div>
        </motion.div>
      </section>
    </PageTransition>
  )
}
