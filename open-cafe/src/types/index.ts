export type StaffRole = 'owner' | 'manager'

export type OrderStatus =
  | 'pending'
  | 'accepted'
  | 'preparing'
  | 'ready'
  | 'completed'
  | 'rejected'

export type OrderType = 'dine_in' | 'takeaway' | 'delivery'

export type MediaKind = 'dish' | 'restaurant' | 'offer' | 'logo' | 'other'

export type QualityLevel = 'high' | 'medium' | 'low'

export type PublicSection = 'home' | 'menu' | 'offers' | 'about' | 'contact'

export type AdminSection =
  | 'admin'
  | 'admin-menu'
  | 'admin-categories'
  | 'admin-offers'
  | 'admin-orders'
  | 'admin-reviews'
  | 'admin-restaurant'
  | 'admin-media'
  | 'admin-settings'

export type SceneSection = PublicSection | AdminSection

export type WorldState =
  | 'HOME_WORLD'
  | 'MENU_WORLD'
  | 'OFFERS_WORLD'
  | 'ABOUT_WORLD'
  | 'CONTACT_WORLD'
  | 'ADMIN_WORLD'

export type DayKey = 'mon' | 'tue' | 'wed' | 'thu' | 'fri' | 'sat' | 'sun'

export type DaySchedule = {
  open: string
  close: string
  closed: boolean
}

export type WeeklySchedule = Record<DayKey, DaySchedule>

export type SocialLinks = {
  instagram?: string
  facebook?: string
  maps?: string
  twitter?: string
}

export type Profile = {
  id: string
  email: string
  full_name: string | null
  role: StaffRole | null
  created_at: string
  updated_at: string
}

export type Category = {
  id: string
  name: string
  slug: string
  description: string | null
  sort_order: number
  is_enabled: boolean
  created_at: string
  updated_at: string
}

export type Dish = {
  id: string
  category_id: string
  name: string
  slug: string
  description: string
  price: number
  image_url: string | null
  image_path: string | null
  is_veg: boolean
  ingredients: string[]
  spice_level: number
  prep_time_minutes: number
  calories: number | null
  is_bestseller: boolean
  is_new: boolean
  is_available: boolean
  is_enabled: boolean
  created_at: string
  updated_at: string
}

export type Offer = {
  id: string
  title: string
  description: string
  discount_percent: number
  image_url: string | null
  image_path: string | null
  starts_at: string | null
  ends_at: string | null
  is_enabled: boolean
  created_at: string
  updated_at: string
}

export type RestaurantSettings = {
  id: number
  name: string
  logo_url: string | null
  logo_path: string | null
  description: string
  phone: string | null
  email: string | null
  address: string | null
  opening_time: string
  closing_time: string
  weekly_schedule: WeeklySchedule
  delivery: boolean
  takeaway: boolean
  dine_in: boolean
  social_links: SocialLinks
  timezone: string
  updated_at: string
}

export type Order = {
  id: string
  customer_name: string
  customer_phone: string
  customer_email: string | null
  order_type: OrderType
  status: OrderStatus
  total: number
  notes: string | null
  created_at: string
  updated_at: string
  order_items?: OrderItem[]
}

export type OrderItem = {
  id: string
  order_id: string
  dish_id: string | null
  dish_name: string
  quantity: number
  unit_price: number
}

export type Review = {
  id: string
  customer_name: string
  rating: number
  comment: string
  dish_id: string | null
  is_visible: boolean
  created_at: string
}

export type MediaAsset = {
  id: string
  bucket: string
  path: string
  url: string
  kind: MediaKind
  alt: string | null
  created_at: string
}

export type CartLine = {
  dishId: string
  name: string
  price: number
  quantity: number
  imageUrl: string | null
}

export type CameraPose = {
  position: [number, number, number]
  target: [number, number, number]
  fov: number
}

export type EnvironmentMood = {
  ambient: number
  warmth: number
  windowGain: number
  accent: string
  focus: [number, number, number]
}
