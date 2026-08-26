const DAY_KEYS = ['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat'] as const

export type OpenStatus = {
  isOpen: boolean
  label: 'OPEN NOW' | 'CLOSED'
  todayKey: (typeof DAY_KEYS)[number]
  opensAt: string | null
  closesAt: string | null
  reason: string
}

function parseTime(value: string, date: Date): Date {
  const [h, m] = value.split(':').map(Number)
  const next = new Date(date)
  next.setHours(h || 0, m || 0, 0, 0)
  return next
}

export function getOpenStatus(
  schedule: Record<string, { open: string; close: string; closed: boolean }> | null | undefined,
  now = new Date(),
  fallbackOpen = '08:00',
  fallbackClose = '22:00',
): OpenStatus {
  const todayKey = DAY_KEYS[now.getDay()]
  const today = schedule?.[todayKey] ?? {
    open: fallbackOpen,
    close: fallbackClose,
    closed: false,
  }

  if (today.closed) {
    return {
      isOpen: false,
      label: 'CLOSED',
      todayKey,
      opensAt: today.open,
      closesAt: today.close,
      reason: 'The café is closed today.',
    }
  }

  const open = parseTime(today.open || fallbackOpen, now)
  const close = parseTime(today.close || fallbackClose, now)
  const isOpen = now >= open && now < close

  return {
    isOpen,
    label: isOpen ? 'OPEN NOW' : 'CLOSED',
    todayKey,
    opensAt: today.open,
    closesAt: today.close,
    reason: isOpen
      ? `Open until ${today.close}`
      : now < open
        ? `Opens at ${today.open}`
        : `Closed at ${today.close}`,
  }
}
