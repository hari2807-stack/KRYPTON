import { createContext, createElement, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { getSiteUrl, getSupabase, isSupabaseConfigured } from '../lib/supabase'
import { canAccessAdmin } from '../lib/roles'
import type { Profile } from '../types'
import type { Session, User } from '@supabase/supabase-js'

type AuthContextValue = {
  session: Session | null
  user: User | null
  profile: Profile | null
  loading: boolean
  configured: boolean
  error: string | null
  isStaff: boolean
  signIn: (email: string, password: string) => Promise<void>
  signOut: () => Promise<void>
  sendPasswordReset: (email: string) => Promise<void>
  refreshProfile: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

async function readProfile(userId: string): Promise<Profile | null> {
  const { data, error } = await getSupabase().from('profiles').select('*').eq('id', userId).maybeSingle()
  if (error) throw error
  return data as Profile | null
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const configured = isSupabaseConfigured()
  const [session, setSession] = useState<Session | null>(null)
  const [profile, setProfile] = useState<Profile | null>(null)
  const [loading, setLoading] = useState(configured)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!configured) {
      setLoading(false)
      return
    }
    const supabase = getSupabase()
    let active = true

    void supabase.auth.getSession().then(async ({ data, error: sessionError }) => {
      if (!active) return
      if (sessionError) {
        setError(sessionError.message)
        setLoading(false)
        return
      }
      setSession(data.session)
      if (data.session?.user) {
        try {
          setProfile(await readProfile(data.session.user.id))
        } catch (err) {
          setError(err instanceof Error ? err.message : 'Could not load profile')
        }
      }
      setLoading(false)
    })

    const { data: listener } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      setSession(nextSession)
      if (!nextSession?.user) {
        setProfile(null)
        return
      }
      void readProfile(nextSession.user.id)
        .then(setProfile)
        .catch((err: unknown) => setError(err instanceof Error ? err.message : 'Profile error'))
    })

    return () => {
      active = false
      listener.subscription.unsubscribe()
    }
  }, [configured])

  const value = useMemo<AuthContextValue>(
    () => ({
      session,
      user: session?.user ?? null,
      profile,
      loading,
      configured,
      error,
      isStaff: canAccessAdmin(profile?.role),
      signIn: async (email, password) => {
        if (!configured) throw new Error('Authentication is unavailable until Supabase is configured.')
        setError(null)
        const { error: signError } = await getSupabase().auth.signInWithPassword({ email, password })
        if (signError) {
          setError(signError.message)
          throw signError
        }
      },
      signOut: async () => {
        if (!configured) return
        await getSupabase().auth.signOut()
        setProfile(null)
      },
      sendPasswordReset: async (email) => {
        if (!configured) throw new Error('Authentication is unavailable until Supabase is configured.')
        const { error: resetError } = await getSupabase().auth.resetPasswordForEmail(email, {
          redirectTo: `${getSiteUrl()}/admin/login`,
        })
        if (resetError) throw resetError
      },
      refreshProfile: async () => {
        if (!session?.user) return
        setProfile(await readProfile(session.user.id))
      },
    }),
    [configured, error, loading, profile, session],
  )

  return createElement(AuthContext.Provider, { value }, children)
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within AuthProvider')
  return ctx
}
