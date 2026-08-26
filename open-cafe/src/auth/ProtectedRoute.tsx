import { Navigate, useLocation } from 'react-router-dom'
import type { ReactNode } from 'react'
import { useAuth } from './AuthProvider'

export function ProtectedRoute({ children }: { children: ReactNode }) {
  const { loading, isStaff, configured, session } = useAuth()
  const location = useLocation()

  if (loading) {
    return (
      <div className="section-stage">
        <p className="kicker">Checking the door</p>
      </div>
    )
  }

  if (!configured || !session || !isStaff) {
    return <Navigate to="/admin/login" replace state={{ from: location.pathname }} />
  }

  return children
}
