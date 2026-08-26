import { useCafeData } from '../database/cafeStore'

export function useRealtimeCafe() {
  return useCafeData()
}
