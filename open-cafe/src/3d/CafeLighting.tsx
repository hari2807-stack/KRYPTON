import { useFrame } from '@react-three/fiber'
import { useMemo, useRef } from 'react'
import type { DirectionalLight, Group } from 'three'
import { Color, MathUtils } from 'three'
import { ENVIRONMENT_MOODS } from './cameraPresets'
import { QUALITY_PROFILE } from '../lib/quality'
import { useScene } from './sceneStore'

const warm = new Color('#f0d2a4')
const cool = new Color('#9eb4d4')
const mixed = new Color()

export function CafeLighting() {
  const world = useScene((s) => s.world)
  const quality = useScene((s) => s.quality)
  const pointer = useScene((s) => s.pointer)
  const profile = QUALITY_PROFILE[quality]
  const mood = ENVIRONMENT_MOODS[world]
  const group = useRef<Group>(null)
  const windowLight = useRef<DirectionalLight>(null)

  useFrame((_, delta) => {
    if (!windowLight.current) return
    const target = mood.windowGain * 1.55
    windowLight.current.intensity = MathUtils.damp(windowLight.current.intensity, target, 2.4, delta)
  })

  const lampPositions = useMemo(
    () =>
      [
        [-3.2, 3.05, 3.2],
        [3.2, 3.05, 3.2],
        [-3.2, 3.05, -1.4],
        [3.2, 3.05, -1.4],
        [0, 3.15, -5.4],
      ] as [number, number, number][],
    [],
  )

  mixed.copy(warm).lerp(cool, world === 'ADMIN_WORLD' ? 0.35 : 0.08)

  return (
    <group ref={group}>
      <hemisphereLight args={[mixed, '#2a1a10', mood.ambient]} />
      <ambientLight intensity={0.18 * mood.warmth} color="#f6e3c7" />
      <directionalLight
        ref={windowLight}
        position={[7 + pointer.x * 1.4, 6.2, 5.5]}
        intensity={1.6}
        color="#ffe4c4"
        castShadow={profile.shadows}
        shadow-mapSize={[profile.shadows ? 1024 : 256, profile.shadows ? 1024 : 256]}
        shadow-camera-far={24}
        shadow-camera-left={-10}
        shadow-camera-right={10}
        shadow-camera-top={10}
        shadow-camera-bottom={-10}
      />
      <spotLight
        position={[mood.focus[0], 3.6, mood.focus[2]]}
        angle={0.55}
        penumbra={0.7}
        intensity={1.4 * mood.warmth}
        color={mood.accent}
        castShadow={profile.shadows}
      />
      {profile.lampLights &&
        lampPositions.map((pos) => (
          <pointLight
            key={pos.join(',')}
            position={pos}
            color="#ffd7a1"
            intensity={0.55}
            distance={6.5}
            decay={2}
          />
        ))}
    </group>
  )
}
