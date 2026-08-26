import { useScene } from '../3d/sceneStore'

export function useReducedMotion() {
  return useScene((s) => s.reducedMotion)
}
