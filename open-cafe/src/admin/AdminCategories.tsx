import { useState } from 'react'
import { useCafeData } from '../database/cafeStore'
import { getSupabase } from '../lib/supabase'
import { PageTransition } from '../transitions/PageTransition'
import { AdminLayout } from './AdminLayout'
import type { Category } from '../types'

export function AdminCategories() {
  const { categories, load } = useCafeData()
  const [name, setName] = useState('')
  const [message, setMessage] = useState<string | null>(null)

  async function add() {
    if (!name.trim()) return
    const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/(^-|-$)/g, '')
    const { error } = await getSupabase().from('categories').insert({
      name,
      slug,
      sort_order: categories.length + 1,
      is_enabled: true,
    })
    if (error) setMessage(error.message)
    else {
      setName('')
      await load()
    }
  }

  async function update(category: Category, patch: Partial<Category>) {
    const { error } = await getSupabase().from('categories').update(patch).eq('id', category.id)
    if (error) setMessage(error.message)
    else await load()
  }

  async function remove(category: Category) {
    if (!confirm(`Delete ${category.name}? Dishes in this category must be moved first.`)) return
    const { error } = await getSupabase().from('categories').delete().eq('id', category.id)
    if (error) setMessage(error.message)
    else await load()
  }

  async function move(category: Category, dir: -1 | 1) {
    const ordered = [...categories].sort((a, b) => a.sort_order - b.sort_order)
    const index = ordered.findIndex((c) => c.id === category.id)
    const swap = ordered[index + dir]
    if (!swap) return
    await getSupabase().from('categories').update({ sort_order: swap.sort_order }).eq('id', category.id)
    await getSupabase().from('categories').update({ sort_order: category.sort_order }).eq('id', swap.id)
    await load()
  }

  return (
    <PageTransition section="admin-categories">
      <AdminLayout>
        <p className="kicker">Shelves</p>
        <h1 className="display" style={{ fontSize: '3rem' }}>
          Categories
        </h1>
        {message ? <p className="lede">{message}</p> : null}
        <div className="row">
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="New category" />
          <button className="btn solid" type="button" onClick={() => void add()}>
            Add
          </button>
        </div>
        <div className="card-grid">
          {categories.map((category) => (
            <article key={category.id} className="glass" style={{ padding: '1rem' }}>
              <input
                value={category.name}
                onChange={(e) => void update(category, { name: e.target.value })}
              />
              <p className="lede">/{category.slug}</p>
              <div className="row">
                <button className="btn ghost" type="button" onClick={() => void move(category, -1)}>
                  Up
                </button>
                <button className="btn ghost" type="button" onClick={() => void move(category, 1)}>
                  Down
                </button>
                <button className="btn" type="button" onClick={() => void update(category, { is_enabled: !category.is_enabled })}>
                  {category.is_enabled ? 'Disable' : 'Enable'}
                </button>
                <button className="btn ghost" type="button" onClick={() => void remove(category)}>
                  Delete
                </button>
              </div>
            </article>
          ))}
        </div>
      </AdminLayout>
    </PageTransition>
  )
}
