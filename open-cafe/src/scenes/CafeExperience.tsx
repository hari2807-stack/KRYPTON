import { useEffect } from 'react'
import { Outlet, useLocation } from 'react-router-dom'
import { ThreeScene } from '../3d/ThreeScene'
import { ROUTE_TO_SECTION } from '../3d/cameraPresets'
import { useScene } from '../3d/sceneStore'
import { CartFab } from '../components/Cart'
import { LoadingScreen } from '../components/LoadingScreen'
import { SpatialNavigation } from '../components/SpatialNavigation'
import { TopBar } from '../components/TopBar'
import { useCafeData } from '../database/cafeStore'

export function CafeExperience() {
  const location = useLocation()
  const setSection = useScene((s) => s.setSection)
  const setReducedMotion = useScene((s) => s.setReducedMotion)
  const markLoaded = useScene((s) => s.markLoaded)
  const load = useCafeData((s) => s.load)
  const subscribe = useCafeData((s) => s.subscribe)
  const isAdmin = location.pathname.startsWith('/admin') && location.pathname !== '/admin/login'

  useEffect(() => {
    const section = ROUTE_TO_SECTION[location.pathname]
    if (section) setSection(section)
    else if (location.pathname.startsWith('/admin') && location.pathname !== '/admin/login') {
      setSection('admin')
    } else if (location.pathname === '/admin/login') {
      setSection('contact')
    }
  }, [location.pathname, setSection])

  useEffect(() => {
    void load()
    const unsub = subscribe()
    return unsub
  }, [load, subscribe])

  useEffect(() => {
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')
    const apply = () => setReducedMotion(media.matches)
    apply()
    media.addEventListener('change', apply)
    return () => media.removeEventListener('change', apply)
  }, [setReducedMotion])

  useEffect(() => {
    const pointer = (event: PointerEvent) => {
      if (event.pointerType === 'touch') {
        const x = (event.clientX / window.innerWidth) * 2 - 1
        const y = (event.clientY / window.innerHeight) * 2 - 1
        useScene.getState().setPointer({ x: x * 0.35, y: y * -0.25 })
      }
    }
    window.addEventListener('pointermove', pointer, { passive: true })
    const ready = window.setTimeout(() => markLoaded(), 1400)
    return () => {
      window.removeEventListener('pointermove', pointer)
      window.clearTimeout(ready)
    }
  }, [markLoaded])

  return (
    <div className="world">
      <ThreeScene />
      <div className="world-ui">
        <LoadingScreen />
        {!isAdmin && location.pathname !== '/admin/login' ? <TopBar /> : null}
        {!isAdmin && location.pathname !== '/admin/login' ? <CartFab /> : null}
        <Outlet />
        <SpatialNavigation />
      </div>
    </div>
  )
}
