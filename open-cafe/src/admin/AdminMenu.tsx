import { useMemo, useState } from 'react'
import { useCafeData } from '../database/cafeStore'
import { formatInr } from '../lib/format'
import { getSupabase } from '../lib/supabase'
import { deletePublicImage, uploadPublicImage } from '../services/media'
import { PageTransition } from '../transitions/PageTransition'
import { AdminLayout } from './AdminLayout'
import type { Dish } from '../types'

const blank: Partial<Dish> = {
  name: '',
  description: '',
  price: 0,
  is_veg: true,
  spice_level: 0,
  prep_time_minutes: 15,
  calories: 0,
  ingredients: [],
  is_bestseller: false,
  is_new: false,
  is_available: true,
  is_enabled: true,
}

export function AdminMenu() {
  const { dishes, categories, load } = useCafeData()
  const [editing, setEditing] = useState<Partial<Dish> | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const slug = useMemo(() => (editing?.name || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/(^-|-$)/g, ''), [editing?.name])

  async function save() {
    if (!editing?.name || !editing.category_id) {
      setMessage('Name and category are required.')
      return
    }
    setBusy(true)
    setMessage(null)
    try {
      const payload = {
        name: editing.name,
        slug: editing.slug || slug,
        description: editing.description || '',
        price: Number(editing.price || 0),
        category_id: editing.category_id,
        is_veg: Boolean(editing.is_veg),
        ingredients: typeof editing.ingredients === 'string'
          ? String(editing.ingredients).split(',').map((s) => s.trim()).filter(Boolean)
          : editing.ingredients || [],
        spice_level: Number(editing.spice_level || 0),
        prep_time_minutes: Number(editing.prep_time_minutes || 15),
        calories: editing.calories ? Number(editing.calories) : null,
        is_bestseller: Boolean(editing.is_bestseller),
        is_new: Boolean(editing.is_new),
        is_available: editing.is_available !== false,
        is_enabled: editing.is_enabled !== false,
        image_url: editing.image_url || null,
        image_path: editing.image_path || null,
      }
      const supabase = getSupabase()
      if (editing.id) {
        const { error } = await supabase.from('dishes').update(payload).eq('id', editing.id)
        if (error) throw error
      } else {
        const { error } = await supabase.from('dishes').insert(payload)
        if (error) throw error
      }
      setEditing(null)
      await load()
    } catch (err) {
      setMessage(err instanceof Error ? err.message : 'Could not save the dish.')
    } finally {
      setBusy(false)
    }
  }

  async function remove(dish: Dish) {
    if (!confirm(`Delete ${dish.name}?`)) return
    setBusy(true)
    try {
      await deletePublicImage(dish.image_path)
      const { error } = await getSupabase().from('dishes').delete().eq('id', dish.id)
      if (error) throw error
      await load()
    } catch (err) {
      setMessage(err instanceof Error ? err.message : 'Could not delete.')
    } finally {
      setBusy(false)
    }
  }

  async function onFile(file: File | undefined) {
    if (!file || !editing) return
    setBusy(true)
    try {
      if (editing.image_path) await deletePublicImage(editing.image_path)
      const uploaded = await uploadPublicImage(file, 'dishes', 'dish')
      setEditing({ ...editing, image_url: uploaded.url, image_path: uploaded.path })
    } catch (err) {
      setMessage(err instanceof Error ? err.message : 'Image upload failed. Check storage policies and try a smaller file.')
    } finally {
      setBusy(false)
    }
  }

  async function clearImage() {
    if (!editing) return
    setBusy(true)
    try {
      await deletePublicImage(editing.image_path)
      setEditing({ ...editing, image_url: null, image_path: null })
    } finally {
      setBusy(false)
    }
  }

  return (
    <PageTransition section="admin-menu">
      <AdminLayout>
        <p className="kicker">Kitchen ledger</p>
        <div className="row" style={{ justifyContent: 'space-between' }}>
          <h1 className="display" style={{ fontSize: '3rem' }}>
            Menu
          </h1>
          <button className="btn solid" type="button" onClick={() => setEditing({ ...blank, category_id: categories[0]?.id })}>
            Add dish
          </button>
        </div>
        {message ? <p className="lede">{message}</p> : null}
        <div className="card-grid">
          {dishes.map((dish) => (
            <article key={dish.id} className="glass admin-card" style={{ padding: '1rem' }}>
              <h3>{dish.name}</h3>
              <p className="price">{formatInr(Number(dish.price))}</p>
              <p className="lede">{dish.is_available ? 'Available' : 'Hidden from service'} · {dish.is_enabled ? 'Enabled' : 'Disabled'}</p>
              <div className="row">
                <button className="btn" type="button" onClick={() => setEditing({ ...dish, ingredients: dish.ingredients?.join(', ') as unknown as string[] })}>
                  Edit
                </button>
                <button className="btn ghost" type="button" onClick={() => void remove(dish)}>
                  Delete
                </button>
              </div>
            </article>
          ))}
        </div>
        {editing ? (
          <div className="glass" style={{ padding: '1.2rem', marginTop: '1rem' }}>
            <h2>{editing.id ? 'Edit dish' : 'New dish'}</h2>
            <label className="field">
              <span>Name</span>
              <input value={editing.name || ''} onChange={(e) => setEditing({ ...editing, name: e.target.value })} />
            </label>
            <label className="field">
              <span>Category</span>
              <select value={editing.category_id || ''} onChange={(e) => setEditing({ ...editing, category_id: e.target.value })}>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Price (₹)</span>
              <input type="number" value={editing.price ?? 0} onChange={(e) => setEditing({ ...editing, price: Number(e.target.value) })} />
            </label>
            <label className="field">
              <span>Description</span>
              <textarea value={editing.description || ''} onChange={(e) => setEditing({ ...editing, description: e.target.value })} />
            </label>
            <label className="field">
              <span>Ingredients (comma separated)</span>
              <input
                value={Array.isArray(editing.ingredients) ? editing.ingredients.join(', ') : String(editing.ingredients || '')}
                onChange={(e) => setEditing({ ...editing, ingredients: e.target.value as unknown as string[] })}
              />
            </label>
            <div className="row">
              <label className="field">
                <span>Spice 0-3</span>
                <input type="number" min={0} max={3} value={editing.spice_level ?? 0} onChange={(e) => setEditing({ ...editing, spice_level: Number(e.target.value) })} />
              </label>
              <label className="field">
                <span>Prep min</span>
                <input type="number" value={editing.prep_time_minutes ?? 15} onChange={(e) => setEditing({ ...editing, prep_time_minutes: Number(e.target.value) })} />
              </label>
              <label className="field">
                <span>Calories</span>
                <input type="number" value={editing.calories ?? 0} onChange={(e) => setEditing({ ...editing, calories: Number(e.target.value) })} />
              </label>
            </div>
            <div className="row">
              <label>
                <input type="checkbox" checked={Boolean(editing.is_veg)} onChange={(e) => setEditing({ ...editing, is_veg: e.target.checked })} /> Veg
              </label>
              <label>
                <input type="checkbox" checked={Boolean(editing.is_bestseller)} onChange={(e) => setEditing({ ...editing, is_bestseller: e.target.checked })} /> Bestseller
              </label>
              <label>
                <input type="checkbox" checked={Boolean(editing.is_new)} onChange={(e) => setEditing({ ...editing, is_new: e.target.checked })} /> New
              </label>
              <label>
                <input type="checkbox" checked={editing.is_available !== false} onChange={(e) => setEditing({ ...editing, is_available: e.target.checked })} /> Available
              </label>
              <label>
                <input type="checkbox" checked={editing.is_enabled !== false} onChange={(e) => setEditing({ ...editing, is_enabled: e.target.checked })} /> Enabled
              </label>
            </div>
            {editing.image_url ? <img src={editing.image_url} alt="" style={{ width: 180, borderRadius: 12, margin: '0.8rem 0' }} /> : null}
            <input type="file" accept="image/*" onChange={(e) => void onFile(e.target.files?.[0])} />
            {editing.image_url ? (
              <button className="btn ghost" type="button" onClick={() => void clearImage()}>
                Delete image
              </button>
            ) : null}
            <div className="row" style={{ marginTop: '0.8rem' }}>
              <button className="btn solid" type="button" disabled={busy} onClick={() => void save()}>
                {busy ? 'Saving…' : 'Save'}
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
