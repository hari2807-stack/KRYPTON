import type { StaffRole } from '../types'

export function canAccessAdmin(role: StaffRole | null | undefined): boolean {
  return role === 'owner' || role === 'manager'
}

export function canManageStaff(role: StaffRole | null | undefined): boolean {
  return role === 'owner'
}

export function canEditCriticalSettings(role: StaffRole | null | undefined): boolean {
  return role === 'owner'
}

export const MANAGER_SECTIONS = [
  'dashboard',
  'menu',
  'categories',
  'offers',
  'orders',
  'reviews',
  'restaurant',
  'media',
] as const
