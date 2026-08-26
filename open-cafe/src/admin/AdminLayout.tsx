import { NavLink, useNavigate } from 'react-router-dom'
import type { ReactNode } from 'react'
import { useAuth } from '../auth/AuthProvider'
import { canEditCriticalSettings } from '../lib/roles'

const links = [
  { to: '/admin/dashboard', label: 'Dashboard' },
  { to: '/admin/menu', label: 'Menu' },
  { to: '/admin/categories', label: 'Categories' },
  { to: '/admin/offers', label: 'Offers' },
  { to: '/admin/orders', label: 'Orders' },
  { to: '/admin/reviews', label: 'Reviews' },
  { to: '/admin/restaurant', label: 'Restaurant' },
  { to: '/admin/media', label: 'Media' },
  { to: '/admin/settings', label: 'Settings', ownerOnly: true },
]

export function AdminSidebar() {
  const { profile, signOut } = useAuth()
  const navigate = useNavigate()
  const owner = canEditCriticalSettings(profile?.role)

  return (
    <aside className="admin-side glass">
      <p className="kicker">{profile?.role}</p>
      {links
        .filter((link) => (link.ownerOnly ? owner : true))
        .map((link) => (
          <NavLink key={link.to} to={link.to} className={({ isActive }) => (isActive ? 'active' : '')}>
            {link.label}
          </NavLink>
        ))}
      <button
        type="button"
        onClick={() => {
          void signOut().then(() => navigate('/admin/login'))
        }}
      >
        Logout
      </button>
    </aside>
  )
}

export function AdminLayout({ children }: { children: ReactNode }) {
  return (
    <div className="admin-shell">
      <AdminSidebar />
      <div>{children}</div>
    </div>
  )
}
