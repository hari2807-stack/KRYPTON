import { useEffect, useMemo, useState } from 'react'
import { Interactive3DCard } from '../components/Interactive3DCard'
import { useCafeData } from '../database/cafeStore'
import { formatInr } from '../lib/format'
import { getOpenStatus } from '../lib/hours'
import { getSupabase } from '../lib/supabase'
import { PageTransition } from '../transitions/PageTransition'
import { AdminLayout } from './AdminLayout'
import type { Order } from '../types'

export function AdminDashboard() {
  const { dishes, offers, reviews, settings } = useCafeData()
  const [orders, setOrders] = useState<Order[]>([])
  const status = getOpenStatus(settings?.weekly_schedule, new Date(), settings?.opening_time, settings?.closing_time)

  useEffect(() => {
    let active = true
    void getSupabase()
      .from('orders')
      .select('*')
      .order('created_at', { ascending: false })
      .then(({ data }) => {
        if (active) setOrders((data as Order[]) ?? [])
      })
    const channel = getSupabase()
      .channel('admin-orders')
      .on('postgres_changes', { event: '*', schema: 'public', table: 'orders' }, () => {
        void getSupabase()
          .from('orders')
          .select('*')
          .order('created_at', { ascending: false })
          .then(({ data }) => setOrders((data as Order[]) ?? []))
      })
      .subscribe()
    return () => {
      active = false
      void getSupabase().removeChannel(channel)
    }
  }, [])

  const today = new Date().toDateString()
  const todays = orders.filter((order) => new Date(order.created_at).toDateString() === today)
  const revenue = todays.filter((o) => o.status !== 'rejected').reduce((n, o) => n + Number(o.total), 0)
  const pending = orders.filter((o) => o.status === 'pending').length
  const avg =
    reviews.length === 0 ? 0 : reviews.reduce((n, r) => n + r.rating, 0) / reviews.length

  const cards = useMemo(
    () => [
      { label: "Today's revenue", value: formatInr(revenue) },
      { label: "Today's orders", value: String(todays.length) },
      { label: 'Pending', value: String(pending) },
      { label: 'Dishes', value: String(dishes.length) },
      { label: 'Active offers', value: String(offers.filter((o) => o.is_enabled).length) },
      { label: 'Average rating', value: avg ? avg.toFixed(1) : '—' },
      { label: 'Restaurant', value: status.label },
    ],
    [avg, dishes.length, offers, pending, revenue, status.label, todays.length],
  )

  return (
    <PageTransition section="admin">
      <AdminLayout>
        <p className="kicker">Control room</p>
        <h1 className="display" style={{ fontSize: '3.4rem' }}>
          Dashboard
        </h1>
        <div className="kpi-grid">
          {cards.map((card, i) => (
            <Interactive3DCard key={card.label} className="kpi" style={{ transform: `translateZ(${i * 8}px)` }}>
              <span className="kicker">{card.label}</span>
              <b>{card.value}</b>
            </Interactive3DCard>
          ))}
        </div>
      </AdminLayout>
    </PageTransition>
  )
}
