import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthProvider'
import { PageTransition } from '../transitions/PageTransition'

export function AdminLogin() {
  const { signIn, sendPasswordReset, isStaff, loading, configured, error } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [resetState, setResetState] = useState<string | null>(null)
  const [localError, setLocalError] = useState<string | null>(null)

  useEffect(() => {
    if (!loading && isStaff) navigate('/admin/dashboard', { replace: true })
  }, [isStaff, loading, navigate])

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setLocalError(null)
    try {
      await signIn(email, password)
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : 'Could not sign in.')
    } finally {
      setBusy(false)
    }
  }

  async function onReset() {
    if (!email) {
      setResetState('Enter the staff email first.')
      return
    }
    try {
      await sendPasswordReset(email)
      setResetState('Reset email sent. Check the inbox, then return here.')
    } catch (err) {
      setResetState(err instanceof Error ? err.message : 'Could not send reset email.')
    }
  }

  return (
    <PageTransition section="admin-login">
      <div className="login-stage">
        <form className="login-card glass" onSubmit={(e) => void onSubmit(e)}>
          <p className="kicker">Control room</p>
          <h1 className="display" style={{ fontSize: '3rem' }}>
            Staff door
          </h1>
          <p className="lede">Real Supabase authentication. No shared password lives in this app.</p>
          {!configured ? (
            <p className="lede">Add VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY to enable login.</p>
          ) : null}
          <label className="field">
            <span>Email</span>
            <input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </label>
          <label className="field">
            <span>Password</span>
            <input
              type={show ? 'text' : 'password'}
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </label>
          <div className="row">
            <button className="btn ghost" type="button" onClick={() => setShow((v) => !v)}>
              {show ? 'Hide password' : 'Show password'}
            </button>
            <button className="btn ghost" type="button" onClick={() => void onReset()}>
              Forgot password
            </button>
          </div>
          {localError || error ? <p className="lede">{localError || error}</p> : null}
          {resetState ? <p className="lede">{resetState}</p> : null}
          <button className="btn solid" type="submit" disabled={busy || !configured}>
            {busy ? 'Opening…' : 'Enter'}
          </button>
          <p>
            <Link to="/">Back to the café</Link>
          </p>
        </form>
      </div>
    </PageTransition>
  )
}
