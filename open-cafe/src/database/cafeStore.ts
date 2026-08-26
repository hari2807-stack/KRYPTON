import { create } from 'zustand'
import { getSupabase, isSupabaseConfigured } from '../lib/supabase'
import type { Category, Dish, Offer, RestaurantSettings, Review } from '../types'

type CafeDataState = {
  settings: RestaurantSettings | null
  categories: Category[]
  dishes: Dish[]
  offers: Offer[]
  reviews: Review[]
  loading: boolean
  error: string | null
  connected: boolean
  load: () => Promise<void>
  subscribe: () => () => void
}

async function fetchAll() {
  const supabase = getSupabase()
  const [settings, categories, dishes, offers, reviews] = await Promise.all([
    supabase.from('restaurant_settings').select('*').eq('id', 1).maybeSingle(),
    supabase.from('categories').select('*').order('sort_order'),
    supabase.from('dishes').select('*').order('name'),
    supabase.from('offers').select('*').order('created_at', { ascending: false }),
    supabase.from('reviews').select('*').order('created_at', { ascending: false }).limit(24),
  ])
  const firstError =
    settings.error || categories.error || dishes.error || offers.error || reviews.error
  if (firstError) throw firstError
  return {
    settings: settings.data as RestaurantSettings | null,
    categories: (categories.data ?? []) as Category[],
    dishes: (dishes.data ?? []) as Dish[],
    offers: (offers.data ?? []) as Offer[],
    reviews: (reviews.data ?? []) as Review[],
  }
}

export const useCafeData = create<CafeDataState>((set, get) => ({
  settings: null,
  categories: [],
  dishes: [],
  offers: [],
  reviews: [],
  loading: true,
  error: null,
  connected: false,
  load: async () => {
    if (!isSupabaseConfigured()) {
      set({
        loading: false,
        connected: false,
        error: 'Database is not configured. Add Supabase public credentials to connect live restaurant data.',
      })
      return
    }
    set({ loading: true, error: null })
    try {
      const data = await fetchAll()
      set({ ...data, loading: false, connected: true, error: null })
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Database unavailable'
      set({ loading: false, connected: false, error: message })
    }
  },
  subscribe: () => {
    if (!isSupabaseConfigured()) return () => undefined
    const supabase = getSupabase()
    const channel = supabase
      .channel('open-cafe-live')
      .on('postgres_changes', { event: '*', schema: 'public', table: 'dishes' }, () => {
        void get().load()
      })
      .on('postgres_changes', { event: '*', schema: 'public', table: 'categories' }, () => {
        void get().load()
      })
      .on('postgres_changes', { event: '*', schema: 'public', table: 'offers' }, () => {
        void get().load()
      })
      .on('postgres_changes', { event: '*', schema: 'public', table: 'restaurant_settings' }, () => {
        void get().load()
      })
      .on('postgres_changes', { event: '*', schema: 'public', table: 'reviews' }, () => {
        void get().load()
      })
      .subscribe()
    return () => {
      void supabase.removeChannel(channel)
    }
  },
}))
