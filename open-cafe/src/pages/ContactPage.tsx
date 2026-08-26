import { Interactive3DCard } from '../components/Interactive3DCard'
import { useCafeData } from '../database/cafeStore'
import { getOpenStatus } from '../lib/hours'
import { PageTransition } from '../transitions/PageTransition'

export function ContactPage() {
  const settings = useCafeData((s) => s.settings)
  const status = getOpenStatus(settings?.weekly_schedule, new Date(), settings?.opening_time, settings?.closing_time)
  const social = settings?.social_links ?? {}

  return (
    <PageTransition section="contact">
      <section className="section-stage">
        <p className="kicker">The door</p>
        <h1 className="display">Contact</h1>
        <p className="lede">Stand at the entrance. The house number, the phone, the hours — they live here, not on a footer.</p>
        <div className="card-grid">
          <Interactive3DCard className="admin-card" style={{ padding: '1.2rem' }}>
            <p className="kicker">Visit</p>
            <h3>{settings?.address || 'Address arriving with restaurant settings'}</h3>
            <p className="lede">{status.reason}</p>
          </Interactive3DCard>
          <Interactive3DCard className="admin-card" style={{ padding: '1.2rem' }}>
            <p className="kicker">Call / write</p>
            {settings?.phone ? (
              <p>
                <a href={`tel:${settings.phone}`}>{settings.phone}</a>
              </p>
            ) : null}
            {settings?.email ? (
              <p>
                <a href={`mailto:${settings.email}`}>{settings.email}</a>
              </p>
            ) : null}
          </Interactive3DCard>
          <Interactive3DCard className="admin-card" style={{ padding: '1.2rem' }}>
            <p className="kicker">Social</p>
            <div className="row">
              {social.instagram ? (
                <a className="btn" href={social.instagram} target="_blank" rel="noreferrer">
                  Instagram
                </a>
              ) : null}
              {social.facebook ? (
                <a className="btn" href={social.facebook} target="_blank" rel="noreferrer">
                  Facebook
                </a>
              ) : null}
              {social.maps ? (
                <a className="btn" href={social.maps} target="_blank" rel="noreferrer">
                  Maps
                </a>
              ) : null}
              {!social.instagram && !social.facebook && !social.maps ? <p className="lede">Links appear when the house adds them.</p> : null}
            </div>
          </Interactive3DCard>
        </div>
      </section>
    </PageTransition>
  )
}
