import { useEffect, useState } from 'react'
import { useCafeData } from '../database/cafeStore'
import { getSupabase } from '../lib/supabase'
import { deletePublicImage, uploadPublicImage } from '../services/media'
import { PageTransition } from '../transitions/PageTransition'
import { AdminLayout } from './AdminLayout'
import type { DayKey, RestaurantSettings } from '../types'

const DAYS: DayKey[] = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']

export function AdminRestaurant() {
  const { settings, load } = useCafeData()
  const [form, setForm] = useState<RestaurantSettings | null>(settings)
  const [message, setMessage] = useState<string | null>(null)
  const current = form || settings

  useEffect(() => {
    if (settings && !form) setForm(settings)
  }, [form, settings])

  if (!current) {
    return (
      <PageTransition section="admin-restaurant">
        <AdminLayout>
          <p className="lede">Restaurant settings have not been seeded yet. Run supabase/schema.sql.</p>
        </AdminLayout>
      </PageTransition>
    )
  }

  async function save() {
    if (!current) return
    const snapshot = current
    const { error } = await getSupabase()
      .from('restaurant_settings')
      .update({
        name: snapshot.name,
        description: snapshot.description,
        phone: snapshot.phone,
        email: snapshot.email,
        address: snapshot.address,
        opening_time: snapshot.opening_time,
        closing_time: snapshot.closing_time,
        weekly_schedule: snapshot.weekly_schedule,
        delivery: snapshot.delivery,
        takeaway: snapshot.takeaway,
        dine_in: snapshot.dine_in,
        social_links: snapshot.social_links,
        timezone: snapshot.timezone,
        logo_url: snapshot.logo_url,
        logo_path: snapshot.logo_path,
      })
      .eq('id', 1)
    setMessage(error ? error.message : 'Saved. The public room will update in realtime.')
    await load()
  }

  return (
    <PageTransition section="admin-restaurant">
      <AdminLayout>
        <h1 className="display" style={{ fontSize: '3rem' }}>
          Restaurant
        </h1>
        <label className="field">
          <span>Name</span>
          <input value={current.name} onChange={(e) => setForm({ ...current, name: e.target.value })} />
        </label>
        <label className="field">
          <span>Description</span>
          <textarea value={current.description} onChange={(e) => setForm({ ...current, description: e.target.value })} />
        </label>
        <label className="field">
          <span>Phone</span>
          <input value={current.phone || ''} onChange={(e) => setForm({ ...current, phone: e.target.value })} />
        </label>
        <label className="field">
          <span>Email</span>
          <input value={current.email || ''} onChange={(e) => setForm({ ...current, email: e.target.value })} />
        </label>
        <label className="field">
          <span>Address</span>
          <input value={current.address || ''} onChange={(e) => setForm({ ...current, address: e.target.value })} />
        </label>
        <div className="row">
          <label>
            <input type="checkbox" checked={current.dine_in} onChange={(e) => setForm({ ...current, dine_in: e.target.checked })} /> Dine-in
          </label>
          <label>
            <input type="checkbox" checked={current.takeaway} onChange={(e) => setForm({ ...current, takeaway: e.target.checked })} /> Takeaway
          </label>
          <label>
            <input type="checkbox" checked={current.delivery} onChange={(e) => setForm({ ...current, delivery: e.target.checked })} /> Delivery
          </label>
        </div>
        {DAYS.map((day) => (
          <div className="row" key={day}>
            <b style={{ width: 48 }}>{day}</b>
            <input
              type="time"
              value={current.weekly_schedule[day].open}
              onChange={(e) =>
                setForm({
                  ...current,
                  weekly_schedule: {
                    ...current.weekly_schedule,
                    [day]: { ...current.weekly_schedule[day], open: e.target.value },
                  },
                })
              }
            />
            <input
              type="time"
              value={current.weekly_schedule[day].close}
              onChange={(e) =>
                setForm({
                  ...current,
                  weekly_schedule: {
                    ...current.weekly_schedule,
                    [day]: { ...current.weekly_schedule[day], close: e.target.value },
                  },
                })
              }
            />
            <label>
              <input
                type="checkbox"
                checked={current.weekly_schedule[day].closed}
                onChange={(e) =>
                  setForm({
                    ...current,
                    weekly_schedule: {
                      ...current.weekly_schedule,
                      [day]: { ...current.weekly_schedule[day], closed: e.target.checked },
                    },
                  })
                }
              />{' '}
              Closed
            </label>
          </div>
        ))}
        <label className="field">
          <span>Instagram</span>
          <input
            value={current.social_links.instagram || ''}
            onChange={(e) => setForm({ ...current, social_links: { ...current.social_links, instagram: e.target.value } })}
          />
        </label>
        <label className="field">
          <span>Logo</span>
          <input
            type="file"
            accept="image/*"
            onChange={(e) => {
              const file = e.target.files?.[0]
              if (!file) return
              void uploadPublicImage(file, 'logo', 'logo').then((up) =>
                setForm({ ...current, logo_url: up.url, logo_path: up.path }),
              )
            }}
          />
        </label>
        {current.logo_path ? (
          <button className="btn ghost" type="button" onClick={() => void deletePublicImage(current.logo_path).then(() => setForm({ ...current, logo_path: null, logo_url: null }))}>
            Remove logo
          </button>
        ) : null}
        {message ? <p className="lede">{message}</p> : null}
        <button className="btn solid" type="button" onClick={() => void save()}>
          Save restaurant
        </button>
      </AdminLayout>
    </PageTransition>
  )
}
