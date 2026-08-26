import { getOpenStatus } from './hours'
import { canAccessAdmin, canEditCriticalSettings, canManageStaff } from './roles'
import { CAMERA_PRESETS, WORLD_FOR_SECTION } from '../3d/cameraPresets'

function assert(condition: unknown, message: string) {
  if (!condition) throw new Error(message)
}

const weekday = new Date('2026-08-26T12:00:00')
const closedMorning = new Date('2026-08-26T06:00:00')
const schedule = {
  wed: { open: '08:00', close: '22:00', closed: false },
}

const noon = getOpenStatus(schedule, weekday)
assert(noon.isOpen, 'Cafe should be open at noon on Wednesday')
assert(noon.label === 'OPEN NOW', 'Open label mismatch')

const dawn = getOpenStatus(schedule, closedMorning)
assert(!dawn.isOpen, 'Cafe should be closed at 6am')
assert(dawn.label === 'CLOSED', 'Closed label mismatch')

const holiday = getOpenStatus({ wed: { open: '08:00', close: '22:00', closed: true } }, weekday)
assert(!holiday.isOpen, 'Closed weekday flag should win')

assert(canAccessAdmin('owner') && canAccessAdmin('manager'), 'Staff roles must access admin')
assert(!canAccessAdmin(null), 'Customers must not access admin')
assert(canManageStaff('owner') && !canManageStaff('manager'), 'Only owner manages staff')
assert(canEditCriticalSettings('owner') && !canEditCriticalSettings('manager'), 'Only owner edits critical settings')

assert(CAMERA_PRESETS.home && CAMERA_PRESETS.menu && CAMERA_PRESETS.offers, 'Public camera presets missing')
assert(CAMERA_PRESETS.admin && CAMERA_PRESETS['admin-orders'], 'Admin camera presets missing')
assert(WORLD_FOR_SECTION.home === 'HOME_WORLD', 'Home world mapping failed')
assert(WORLD_FOR_SECTION.admin === 'ADMIN_WORLD', 'Admin world mapping failed')

console.log('OPEN CAFE core tests passed')
