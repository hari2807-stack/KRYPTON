import { useEffect, useState } from 'react'
import { useAuth } from '../auth/AuthProvider'
import { canEditCriticalSettings } from '../lib/roles'
import { getSupabase } from '../lib/supabase'
import { PageTransition } from '../transitions/PageTransition'
import { AdminLayout } from './AdminLayout'
import type { Profile, StaffRole } from '../types'

export function AdminSettings() {
  const { profile } = useAuth()
  const owner = canEditCriticalSettings(profile?.role)
  const [staff, setStaff] = useState<Profile[]>([])
  const [message, setMessage] = useState<string | null>(null)

  useEffect(() => {
    if (!owner) return
    void getSupabase()
      .from('profiles')
      .select('*')
      .then(({ data, error }) => {
        if (error) setMessage(error.message)
        else setStaff((data as Profile[]) ?? [])
      })
  }, [owner])

  if (!owner) {
    return (
      <PageTransition section="admin-settings">
        <AdminLayout>
          <h1>Settings</h1>
          <p className="lede">Ownership and authentication settings are reserved for the owner.</p>
        </AdminLayout>
      </PageTransition>
    )
  }

  async function setRole(id: string, role: StaffRole | null) {
    const { error } = await getSupabase().from('profiles').update({ role }).eq('id', id)
    setMessage(error ? error.message : 'Role updated.')
    const { data } = await getSupabase().from('profiles').select('*')
    setStaff((data as Profile[]) ?? [])
  }

  return (
    <PageTransition section="admin-settings">
      <AdminLayout>
        <h1 className="display" style={{ fontSize: '3rem' }}>
          Settings
        </h1>
        <p className="lede">
          Roles live in the profiles table, not in user-editable auth metadata. The first account that registers becomes owner.
          Promote additional managers here.
        </p>
        {message ? <p className="lede">{message}</p> : null}
        <div className="card-grid">
          {staff.map((person) => (
            <article key={person.id} className="glass" style={{ padding: '1rem' }}>
              <h3>{person.full_name || person.email}</h3>
              <p className="lede">{person.email}</p>
              <select
                value={person.role || ''}
                onChange={(e) => void setRole(person.id, (e.target.value || null) as StaffRole | null)}
              >
                <option value="">No staff access</option>
                <option value="manager">Manager</option>
                <option value="owner">Owner</option>
              </select>
            </article>
          ))}
        </div>
      </AdminLayout>
    </PageTransition>
  )
}
