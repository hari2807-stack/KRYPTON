import { useEffect, useState } from 'react'
import { EmptyState } from '../components/ErrorState'
import { formatInr } from '../lib/format'
import { getSupabase } from '../lib/supabase'
import { PageTransition } from '../transitions/PageTransition'
import { AdminLayout } from './AdminLayout'
import type { Order, OrderItem, OrderStatus } from '../types'

const FLOW: OrderStatus[] = ['pending', 'accepted', 'preparing', 'ready', 'completed']

export function AdminOrders() {
  const [orders, setOrders] = useState<Order[]>([])
  const [items, setItems] = useState<Record<string, OrderItem[]>>({})
  const [error, setError] = useState<string | null>(null)

  async function refresh() {
    const supabase = getSupabase()
    const { data, error: err } = await supabase.from('orders').select('*').order('created_at', { ascending: false })
    if (err) {
      setError(err.message)
      return
    }
    setOrders((data as Order[]) ?? [])
    const { data: allItems } = await supabase.from('order_items').select('*')
    const grouped: Record<string, OrderItem[]> = {}
    for (const item of (allItems as OrderItem[]) ?? []) {
      grouped[item.order_id] = grouped[item.order_id] || []
      grouped[item.order_id].push(item)
    }
    setItems(grouped)
  }

  useEffect(() => {
    void refresh()
    const channel = getSupabase()
      .channel('orders-live')
      .on('postgres_changes', { event: '*', schema: 'public', table: 'orders' }, () => void refresh())
      .subscribe()
    return () => {
      void getSupabase().removeChannel(channel)
    }
  }, [])

  async function setStatus(id: string, status: OrderStatus) {
    const { error: err } = await getSupabase().from('orders').update({ status }).eq('id', id)
    if (err) setError(err.message)
    else await refresh()
  }

  return (
    <PageTransition section="admin-orders">
      <AdminLayout>
        <p className="kicker">Pass</p>
        <h1 className="display" style={{ fontSize: '3rem' }}>
          Orders
        </h1>
        {error ? <p className="lede">{error}</p> : null}
        {orders.length === 0 ? (
          <EmptyState title="No tickets yet" message="When guests order from the room, tickets will land here." />
        ) : (
          <div className="card-grid">
            {orders.map((order) => (
              <article key={order.id} className="glass" style={{ padding: '1rem' }}>
                <h3>
                  {order.customer_name} · {formatInr(Number(order.total))}
                </h3>
                <p className="lede">
                  {order.order_type.replace('_', ' ')} · {order.customer_phone}
                </p>
                <ul>
                  {(items[order.id] || []).map((item) => (
                    <li key={item.id}>
                      {item.quantity} × {item.dish_name}
                    </li>
                  ))}
                </ul>
                <div className="timeline">
                  {FLOW.map((step) => (
                    <button
                      key={step}
                      className={order.status === step ? 'on' : ''}
                      type="button"
                      onClick={() => void setStatus(order.id, step)}
                    >
                      {step}
                    </button>
                  ))}
                  <button className={order.status === 'rejected' ? 'on' : ''} type="button" onClick={() => void setStatus(order.id, 'rejected')}>
                    rejected
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </AdminLayout>
    </PageTransition>
  )
}
