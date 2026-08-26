import { create } from 'zustand'
import type { CartLine, OrderType } from '../types'

type CartState = {
  lines: CartLine[]
  orderType: OrderType
  add: (line: Omit<CartLine, 'quantity'>, quantity?: number) => void
  remove: (dishId: string) => void
  setQuantity: (dishId: string, quantity: number) => void
  setOrderType: (orderType: OrderType) => void
  clear: () => void
  total: () => number
  count: () => number
}

export const useCart = create<CartState>((set, get) => ({
  lines: [],
  orderType: 'dine_in',
  add: (line, quantity = 1) => {
    const existing = get().lines.find((item) => item.dishId === line.dishId)
    if (existing) {
      set({
        lines: get().lines.map((item) =>
          item.dishId === line.dishId ? { ...item, quantity: item.quantity + quantity } : item,
        ),
      })
      return
    }
    set({ lines: [...get().lines, { ...line, quantity }] })
  },
  remove: (dishId) => set({ lines: get().lines.filter((item) => item.dishId !== dishId) }),
  setQuantity: (dishId, quantity) => {
    if (quantity <= 0) {
      get().remove(dishId)
      return
    }
    set({
      lines: get().lines.map((item) => (item.dishId === dishId ? { ...item, quantity } : item)),
    })
  },
  setOrderType: (orderType) => set({ orderType }),
  clear: () => set({ lines: [] }),
  total: () => get().lines.reduce((sum, line) => sum + line.price * line.quantity, 0),
  count: () => get().lines.reduce((sum, line) => sum + line.quantity, 0),
}))
