export function formatInr(value: number): string {
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 0,
  }).format(value)
}

export function spiceLabel(level: number): string {
  if (level <= 0) return 'Mild'
  if (level === 1) return 'Warm'
  if (level === 2) return 'Spiced'
  return 'Hot'
}

export function optimizedImageUrl(url: string | null | undefined, width = 900): string | null {
  if (!url) return null
  if (url.includes('/storage/v1/object/public/')) {
    return url.replace('/storage/v1/object/public/', '/storage/v1/render/image/public/') + `?width=${width}&quality=75`
  }
  return url
}

export function formatClock(value: string | null | undefined): string {
  if (!value) return '—'
  return value.slice(0, 5)
}
