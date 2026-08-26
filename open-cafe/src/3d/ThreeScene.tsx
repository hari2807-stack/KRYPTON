import { Canvas, useFrame } from '@react-three/fiber'
import { AdaptiveDpr, ContactShadows, PerformanceMonitor } from '@react-three/drei'
import { EffectComposer, N8AO, Vignette } from '@react-three/postprocessing'
import { Suspense, useRef } from 'react'
import type { Group } from 'three'
import { getOpenStatus } from '../lib/hours'
import { QUALITY_PROFILE } from '../lib/quality'
import { useCafeData } from '../database/cafeStore'
import { CafeFurniture, CafeShell } from './CafeEnvironment'
import { CafeLighting } from './CafeLighting'
import { CameraController, PointerRig } from './CameraController'
import { DustParticles, Steam } from './DustParticles'
import { OpenClosedBeacon } from './OpenClosedBeacon'
import { useScene } from './sceneStore'

function WorldShift() {
  const group = useRef<Group>(null)
  const world = useScene((s) => s.world)
  const reduced = useScene((s) => s.reducedMotion)
  const quality = useScene((s) => s.quality)

  useFrame((_, delta) => {
    if (!group.current) return
    const z = world === 'MENU_WORLD' ? 0.35 : world === 'OFFERS_WORLD' ? -0.18 : 0
    const rot = world === 'ABOUT_WORLD' ? 0.04 : world === 'CONTACT_WORLD' ? -0.02 : 0
    const k = reduced ? 0.2 : 0.04
    group.current.position.z += (z - group.current.position.z) * (1 - Math.exp(-k * 60 * delta))
    group.current.rotation.y += (rot - group.current.rotation.y) * (1 - Math.exp(-k * 60 * delta))
  })

  return (
    <group ref={group}>
      <CafeShell />
      <CafeFurniture tableCount={QUALITY_PROFILE[quality].tables} />
      <Steam position={[1.2, 1.55, -5.85]} />
    </group>
  )
}

function SceneEffects() {
  const quality = useScene((s) => s.quality)
  if (!QUALITY_PROFILE[quality].post) return null
  return (
    <EffectComposer enableNormalPass={false} multisampling={0}>
      <N8AO aoRadius={0.6} intensity={0.9} distanceFalloff={1} />
      <Vignette darkness={0.42} offset={0.35} />
    </EffectComposer>
  )
}

function CafeWorld() {
  const settings = useCafeData((s) => s.settings)
  const status = getOpenStatus(settings?.weekly_schedule, new Date(), settings?.opening_time, settings?.closing_time)
  const quality = useScene((s) => s.quality)
  const downgradeQuality = useScene((s) => s.downgradeQuality)

  return (
    <>
      <color attach="background" args={['#120c08']} />
      <fog attach="fog" args={['#1a120c', 10, 22]} />
      <CameraController />
      <PointerRig />
      <CafeLighting />
      <WorldShift />
      <DustParticles />
      <OpenClosedBeacon isOpen={status.isOpen} />
      {QUALITY_PROFILE[quality].shadows && (
        <ContactShadows position={[0, 0.01, 0]} opacity={0.38} scale={18} blur={2.2} far={8} />
      )}
      <SceneEffects />
      <AdaptiveDpr pixelated />
      <PerformanceMonitor onDecline={downgradeQuality} />
    </>
  )
}

export function ThreeScene() {
  const quality = useScene((s) => s.quality)
  const profile = QUALITY_PROFILE[quality]

  return (
    <Canvas
      className="world-canvas"
      dpr={profile.dpr}
      shadows={profile.shadows}
      gl={{ antialias: quality !== 'low', powerPreference: 'high-performance', alpha: false }}
      camera={{ position: [0.15, 1.68, 7.4], fov: 42, near: 0.1, far: 60 }}
      onCreated={({ gl }) => {
        gl.setClearColor('#120c08')
      }}
    >
      <Suspense fallback={null}>
        <CafeWorld />
      </Suspense>
    </Canvas>
  )
}

export function SceneManager() {
  return <ThreeScene />
}
