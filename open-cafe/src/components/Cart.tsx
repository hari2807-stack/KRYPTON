import { useState } from 'react'
import { useCart } from '../3d/cartStore'
import { formatInr } from '../lib/format'
import { getSupabase, isSupabaseConfigured } from '../lib/supabase'
import { useCafeData } from '../database/cafeStore'

export function CartButton() {
  const count = useCart((s) => s.lines.reduce((n, l) => n + l.quantity, 0))
  const [open, setOpen] = useState(false)
  return (
    <>
      <button className="btn glass" type="button" onClick={() => setOpen((v) => !v)}>
        Order · {count}
      </button>
      {open ? <CartDrawer onClose={() => setOpen(false)} /> : null}
    </>
  )
}

export function CartFab() {
  return <CartButton />
}

function CartDrawer({ onClose }: { onClose: () => void }) {
  const lines = useCart((s) => s.lines)
  const orderType = useCart((s) => s.orderType)
  const setOrderType = useCart((s) => s.setOrderType)
  const setQuantity = useCart((s) => s.setQuantity)
  const clear = useCart((s) => s.clear)
  const total = useCart((s) => s.lines.reduce((n, l) => n + l.price * l.quantity, 0))
  const settings = useCafeData((s) => s.settings)
  const [name, setName] = useState('')
  const [phone, setPhone] = useState('')
  const [email, setEmail] = useState('')
  const [notes, setNotes] = useState('')
  const [status, setStatus] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function placeOrder() {
    if (!name || !phone) {
      setStatus('Please add your name and phone so the kitchen can find you.')
      return
    }
    if (!isSupabaseConfigured()) {
      setStatus('Orders need a live database. Configure Supabase to send this to the kitchen.')
      return
    }
    if (lines.length === 0) {
      setStatus('Your table is empty.')
      return
    }
    setBusy(true)
    setStatus(null)
    try {
      const supabase = getSupabase()
      const { data, error } = await supabase
        .from('orders')
        .insert({
          customer_name: name,
          customer_phone: phone,
          customer_email: email || null,
          order_type: orderType,
          status: 'pending',
          total,
          notes: notes || null,
        })
        .select('id')
        .single()
      if (error) throw error
      const items = lines.map((line) => ({
        order_id: data.id,
        dish_id: line.dishId,
        dish_name: line.name,
        quantity: line.quantity,
        unit_price: line.price,
      }))
      const { error: itemError } = await supabase.from('order_items').insert(items)
      if (itemError) throw itemError
      clear()
      setStatus('Received. The kitchen has your order.')
    } catch (err) {
      setStatus(err instanceof Error ? err.message : 'Could not place the order.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <aside className="cart-drawer glass">
      <div className="row" style={{ justifyContent: 'space-between' }}>
        <h3 style={{ margin: 0 }}>Your table</h3>
        <button className="btn ghost" type="button" onClick={onClose}>
          Close
        </button>
      </div>
      {lines.length === 0 ? (
        <p className="lede">Nothing here yet. Wander the menu and add a plate.</p>
      ) : (
        lines.map((line) => (
          <div key={line.dishId} className="row" style={{ justifyContent: 'space-between', margin: '0.55rem 0' }}>
            <span>
              {line.name}
              <br />
              <small>{formatInr(line.price)}</small>
            </span>
            <span>
              <button className="btn ghost" type="button" onClick={() => setQuantity(line.dishId, line.quantity - 1)}>
                −
              </button>{' '}
              {line.quantity}{' '}
              <button className="btn ghost" type="button" onClick={() => setQuantity(line.dishId, line.quantity + 1)}>
                +
              </button>
            </span>
          </div>
        ))
      )}
      <p className="price">{formatInr(total)}</p>
      <div className="category-pills">
        {settings?.dine_in !== false && (
          <button className={orderType === 'dine_in' ? 'on' : ''} type="button" onClick={() => setOrderType('dine_in')}>
            Dine-in
          </button>
        )}
        {settings?.takeaway !== false && (
          <button className={orderType === 'takeaway' ? 'on' : ''} type="button" onClick={() => setOrderType('takeaway')}>
            Takeaway
          </button>
        )}
        {settings?.delivery !== false && (
          <button className={orderType === 'delivery' ? 'on' : ''} type="button" onClick={() => setOrderType('delivery')}>
            Delivery
          </button>
        )}
      </div>
      <label className="field">
        <span>Name</span>
        <input value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <label className="field">
        <span>Phone</span>
        <input value={phone} onChange={(e) => setPhone(e.target.value)} />
      </label>
      <label className="field">
        <span>Email</span>
        <input value={email} onChange={(e) => setEmail(e.target.value)} />
      </label>
      <label className="field">
        <span>Notes</span>
        <textarea value={notes} onChange={(e) => setNotes(e.target.value)} />
      </label>
      {status ? <p className="lede">{status}</p> : null}
      <button className="btn solid" type="button" disabled={busy} onClick={() => void placeOrder()}>
        {busy ? 'Sending…' : 'Place order'}
      </button>
    </aside>
  )
}
