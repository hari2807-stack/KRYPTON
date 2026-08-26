import { Link } from 'react-router-dom'
import { getOpenStatus } from '../lib/hours'
import { useCafeData } from '../database/cafeStore'
import { useAuth } from '../auth/AuthProvider'
import { CartButton } from './Cart'

export function TopBar() {
  const settings = useCafeData((s) => s.settings)
  const { isStaff } = useAuth()
  const status = getOpenStatus(settings?.weekly_schedule, new Date(), settings?.opening_time, settings?.closing_time)
  const name = settings?.name || 'OPEN CAFE'

  return (
    <div className="top-bar">
      <Link to="/" className="logo-mark glass">
        <span aria-hidden>◎</span>
        <b>{name}</b>
      </Link>
      <div className="row top-actions">
        <div className={`status-chip ${status.isOpen ? '' : 'closed'}`}>
          <span className="dot" />
          {status.label}
        </div>
        <CartButton />
        <Link className="admin-link glass" to={isStaff ? '/admin/dashboard' : '/admin/login'}>
          {isStaff ? 'Control room' : 'Staff'}
        </Link>
      </div>
    </div>
  )
}
