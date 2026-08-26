import type { QualityLevel } from '../types'

type NavWithMemory = Navigator & { deviceMemory?: number }

export function detectQuality(): QualityLevel {
  if (typeof navigator === 'undefined') return 'high'
  const nav = navigator as NavWithMemory
  const cores = nav.hardwareConcurrency || 8
  const memory = nav.deviceMemory || 8
  const mobile = /Mobi|Android|iPhone|iPad/i.test(nav.userAgent)
  if (mobile && (memory <= 4 || cores <= 4)) return 'low'
  if (mobile || cores <= 4 || memory <= 4) return 'medium'
  return 'high'
}

export function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined') return false
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

export const QUALITY_PROFILE = {
  high: {
    dpr: [1, 1.6] as [number, number],
    shadows: true,
    particles: 420,
    tables: 6,
    post: true,
    lampLights: true,
  },
  medium: {
    dpr: [1, 1.25] as [number, number],
    shadows: true,
    particles: 140,
    tables: 4,
    post: false,
    lampLights: false,
  },
  low: {
    dpr: [1, 1] as [number, number],
    shadows: false,
    particles: 36,
    tables: 2,
    post: false,
    lampLights: false,
  },
} as const
