import { useEffect, useState } from 'react'
import { EmptyState } from '../components/ErrorState'
import { Interactive3DCard } from '../components/Interactive3DCard'
import { getSupabase } from '../lib/supabase'
import { deletePublicImage, uploadPublicImage } from '../services/media'
import { PageTransition } from '../transitions/PageTransition'
import { AdminLayout } from './AdminLayout'
import type { MediaAsset } from '../types'

export function AdminMedia() {
  const [assets, setAssets] = useState<MediaAsset[]>([])
  const [error, setError] = useState<string | null>(null)

  async function refresh() {
    const { data, error: err } = await getSupabase().from('media').select('*').order('created_at', { ascending: false })
    if (err) setError(err.message)
    else setAssets((data as MediaAsset[]) ?? [])
  }

  useEffect(() => {
    void refresh()
  }, [])

  return (
    <PageTransition section="admin-media">
      <AdminLayout>
        <h1 className="display" style={{ fontSize: '3rem' }}>
          Media
        </h1>
        <input
          type="file"
          accept="image/*"
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (!file) return
            void uploadPublicImage(file, 'gallery', 'restaurant')
              .then(() => refresh())
              .catch((err: unknown) => setError(err instanceof Error ? err.message : 'Upload failed'))
          }}
        />
        {error ? <p className="lede">{error}</p> : null}
        {assets.length === 0 ? (
          <EmptyState title="The gallery is empty" message="Upload dish, offer, or room photographs. They live in Supabase Storage." />
        ) : (
          <div className="card-grid">
            {assets.map((asset, i) => (
              <Interactive3DCard key={asset.id} className="media-tile" style={{ transform: `translateZ(${(i % 4) * 16}px)` }}>
                <img src={asset.url} alt={asset.alt || ''} />
                <div style={{ padding: '0.8rem' }}>
                  <p className="kicker">{asset.kind}</p>
                  <button className="btn ghost" type="button" onClick={() => void deletePublicImage(asset.path).then(() => refresh())}>
                    Delete
                  </button>
                </div>
              </Interactive3DCard>
            ))}
          </div>
        )}
      </AdminLayout>
    </PageTransition>
  )
}
