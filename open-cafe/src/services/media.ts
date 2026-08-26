import { getSupabase } from '../lib/supabase'
import type { MediaKind } from '../types'

export async function uploadPublicImage(file: File, folder: string, kind: MediaKind) {
  const supabase = getSupabase()
  const safe = file.name.replace(/[^\w.-]+/g, '-')
  const path = `${folder}/${crypto.randomUUID()}-${safe}`
  const { error } = await supabase.storage.from('media').upload(path, file, {
    cacheControl: '3600',
    upsert: false,
  })
  if (error) throw error
  const { data } = supabase.storage.from('media').getPublicUrl(path)
  const { data: row, error: rowError } = await supabase
    .from('media')
    .insert({ bucket: 'media', path, url: data.publicUrl, kind, alt: file.name })
    .select('*')
    .single()
  if (rowError) throw rowError
  return { path, url: data.publicUrl, id: row.id as string }
}

export async function deletePublicImage(path: string | null | undefined) {
  if (!path) return
  const supabase = getSupabase()
  await supabase.storage.from('media').remove([path])
  await supabase.from('media').delete().eq('path', path)
}
