import { create } from 'zustand'
import { detectQuality, prefersReducedMotion } from '../lib/quality'
import type { QualityLevel, SceneSection, WorldState } from '../types'
import { CAMERA_PRESETS, WORLD_FOR_SECTION } from './cameraPresets'

type Pointer = { x: number; y: number }

type SceneStore = {
  section: SceneSection
  world: WorldState
  quality: QualityLevel
  reducedMotion: boolean
  transitioning: boolean
  selectedDishId: string | null
  pointer: Pointer
  loaded: boolean
  loadProgress: number
  setSection: (section: SceneSection) => void
  setPointer: (pointer: Pointer) => void
  setSelectedDish: (id: string | null) => void
  setQuality: (quality: QualityLevel) => void
  setReducedMotion: (value: boolean) => void
  setLoadProgress: (value: number) => void
  markLoaded: () => void
  downgradeQuality: () => void
}

export const useScene = create<SceneStore>((set, get) => ({
  section: 'home',
  world: 'HOME_WORLD',
  quality: detectQuality(),
  reducedMotion: prefersReducedMotion(),
  transitioning: false,
  selectedDishId: null,
  pointer: { x: 0, y: 0 },
  loaded: false,
  loadProgress: 0,
  setSection: (section) => {
    const current = get().section
    if (current === section) return
    set({
      section,
      world: WORLD_FOR_SECTION[section],
      transitioning: true,
      selectedDishId: section === 'menu' ? get().selectedDishId : null,
    })
    const duration = get().reducedMotion ? 280 : 920
    window.setTimeout(() => set({ transitioning: false }), duration)
  },
  setPointer: (pointer) => set({ pointer }),
  setSelectedDish: (id) => set({ selectedDishId: id }),
  setQuality: (quality) => set({ quality }),
  setReducedMotion: (value) => set({ reducedMotion: value }),
  setLoadProgress: (value) => set({ loadProgress: value }),
  markLoaded: () => set({ loaded: true, loadProgress: 100 }),
  downgradeQuality: () => {
    const { quality } = get()
    if (quality === 'high') set({ quality: 'medium' })
    else if (quality === 'medium') set({ quality: 'low' })
  },
}))

export function getActiveCamera() {
  const { section, selectedDishId } = useScene.getState()
  const base = CAMERA_PRESETS[section]
  if (selectedDishId && section === 'menu') {
    return {
      position: [0.15, 1.48, 0.55] as [number, number, number],
      target: [0.1, 1.28, -2.2] as [number, number, number],
      fov: 34,
    }
  }
  return base
}
