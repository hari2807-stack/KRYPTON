import { useState } from 'react'
import { useCafeData } from '../database/cafeStore'
import { getSupabase } from '../lib/supabase'
import { deletePublicImage, uploadPublicImage } from '../services/media'
import { PageTransition } from '../transitions/PageTransition'
import { AdminLayout } from './AdminLayout'
import type { Offer } from '../types'

export function AdminOffers() {
  const { offers, load } = useCafeData()
  const [editing, setEditing] = useState<Partial<Offer> | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function save() {
    if (!editing?.title) return
    setBusy(true)
    const payload = {
      title: editing.title,
      description: editing.description || '',
      discount_percent: Number(editing.discount_percent || 0),
      starts_at: editing.starts_at || null,
      ends_at: editing.ends_at || null,
      is_enabled: editing.is_enabled !== false,
      image_url: editing.image_url || null,
      image_path: editing.image_path || null,
    }
    try {
      const q = editing.id
        ? getSupabase().from('offers').update(payload).eq('id', editing.id)
        : getSupabase().from('offers').insert(payload)
      const { error } = await q
      if (error) throw error
      setEditing(null)
      await load()
    } catch (err) {
      setMessage(err instanceof Error ? err.message : 'Could not save offer.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <PageTransition section="admin-offers">
      <AdminLayout>
        <div className="row" style={{ justifyContent: 'space-between' }}>
          <h1 className="display" style={{ fontSize: '3rem' }}>
            Offers
          </h1>
          <button className="btn solid" type="button" onClick={() => setEditing({ title: '', discount_percent: 10, is_enabled: true })}>
            New offer
          </button>
        </div>
        {message ? <p className="lede">{message}</p> : null}
        <div className="card-grid">
          {offers.map((offer) => (
            <article key={offer.id} className="glass" style={{ padding: '1rem' }}>
              <h3>{offer.title}</h3>
              <p>{Math.round(Number(offer.discount_percent))}% · {offer.is_enabled ? 'Live' : 'Off'}</p>
              <div className="row">
                <button className="btn" type="button" onClick={() => setEditing(offer)}>
                  Edit
                </button>
                <button
                  className="btn ghost"
                  type="button"
                  onClick={() => {
                    void getSupabase().from('offers').delete().eq('id', offer.id).then(() => load())
                  }}
                >
                  Delete
                </button>
              </div>
            </article>
          ))}
        </div>
        {editing ? (
          <div className="glass" style={{ padding: '1.1rem', marginTop: '1rem' }}>
            <label className="field">
              <span>Title</span>
              <input value={editing.title || ''} onChange={(e) => setEditing({ ...editing, title: e.target.value })} />
            </label>
            <label className="field">
              <span>Description</span>
              <textarea value={editing.description || ''} onChange={(e) => setEditing({ ...editing, description: e.target.value })} />
            </label>
            <label className="field">
              <span>Discount %</span>
              <input type="number" value={editing.discount_percent ?? 0} onChange={(e) => setEditing({ ...editing, discount_percent: Number(e.target.value) })} />
            </label>
            <label className="field">
              <span>Starts</span>
              <input type="datetime-local" value={editing.starts_at?.slice(0, 16) || ''} onChange={(e) => setEditing({ ...editing, starts_at: e.target.value })} />
            </label>
            <label className="field">
              <span>Ends</span>
              <input type="datetime-local" value={editing.ends_at?.slice(0, 16) || ''} onChange={(e) => setEditing({ ...editing, ends_at: e.target.value })} />
            </label>
            <label>
              <input type="checkbox" checked={editing.is_enabled !== false} onChange={(e) => setEditing({ ...editing, is_enabled: e.target.checked })} /> Enabled
            </label>
            <input
              type="file"
              accept="image/*"
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (!file) return
                setBusy(true)
                void uploadPublicImage(file, 'offers', 'offer')
                  .then((up) => setEditing((curr) => ({ ...curr, image_url: up.url, image_path: up.path })))
                  .catch((err: unknown) => setMessage(err instanceof Error ? err.message : 'Upload failed'))
                  .finally(() => setBusy(false))
              }}
            />
            {editing.image_path ? (
              <button className="btn ghost" type="button" onClick={() => void deletePublicImage(editing.image_path).then(() => setEditing({ ...editing, image_path: null, image_url: null }))}>
                Delete image
              </button>
            ) : null}
            <div className="row">
              <button className="btn solid" type="button" disabled={busy} onClick={() => void save()}>
                Save
              </button>
              <button className="btn" type="button" onClick={() => setEditing(null)}>
                Cancel
              </button>
            </div>
          </div>
        ) : null}
      </AdminLayout>
    </PageTransition>
  )
}
