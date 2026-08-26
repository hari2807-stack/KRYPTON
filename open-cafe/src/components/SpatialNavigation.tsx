import { NavLink, useLocation } from 'react-router-dom'
import { motion } from 'framer-motion'
import { useScene } from '../3d/sceneStore'

const items = [
  { to: '/', label: 'Home', className: 'nav-home' },
  { to: '/about', label: 'About', className: 'nav-about' },
  { to: '/menu', label: 'Menu', className: 'nav-menu' },
  { to: '/offers', label: 'Offers', className: 'nav-offers' },
  { to: '/contact', label: 'Contact', className: 'nav-contact' },
]

export function SpatialNavigation() {
  const section = useScene((s) => s.section)
  const location = useLocation()
  if (section.startsWith('admin') || location.pathname.startsWith('/admin')) return null

  return (
    <motion.nav
      className="spatial-nav glass"
      initial={{ y: 40, opacity: 0 }}
      animate={{ y: 0, opacity: 1 }}
      transition={{ duration: 0.7, ease: [0.22, 1, 0.36, 1] }}
    >
      {items.map((item) => (
        <NavLink key={item.to} to={item.to} className={({ isActive }) => `${item.className}${isActive ? ' active' : ''}`}>
          {item.label}
        </NavLink>
      ))}
      <div className="brand">OPEN CAFE</div>
    </motion.nav>
  )
}
