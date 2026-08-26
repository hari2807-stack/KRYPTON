import { useMemo, useRef } from 'react'
import { useFrame } from '@react-three/fiber'
import type { InstancedMesh, Points } from 'three'
import { Color, Object3D } from 'three'
import { QUALITY_PROFILE } from '../lib/quality'
import { useScene } from './sceneStore'

const dummy = new Object3D()

export function DustParticles() {
  const quality = useScene((s) => s.quality)
  const reduced = useScene((s) => s.reducedMotion)
  const count = QUALITY_PROFILE[quality].particles
  const points = useRef<Points>(null)
  const positions = useMemo(() => {
    const arr = new Float32Array(count * 3)
    for (let i = 0; i < count; i += 1) {
      arr[i * 3] = (Math.random() - 0.5) * 14
      arr[i * 3 + 1] = 0.3 + Math.random() * 3.4
      arr[i * 3 + 2] = (Math.random() - 0.5) * 16
    }
    return arr
  }, [count])

  useFrame(({ clock }) => {
    if (!points.current || reduced) return
    points.current.rotation.y = Math.sin(clock.elapsedTime * 0.03) * 0.04
    points.current.position.y = Math.sin(clock.elapsedTime * 0.15) * 0.05
  })

  return (
    <points ref={points}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
      </bufferGeometry>
      <pointsMaterial
        size={0.018}
        color={new Color('#f7ead4')}
        transparent
        opacity={0.45}
        depthWrite={false}
        sizeAttenuation
      />
    </points>
  )
}

export function Steam({ position }: { position: [number, number, number] }) {
  const mesh = useRef<InstancedMesh>(null)
  const reduced = useScene((s) => s.reducedMotion)
  const seeds = useMemo(() => Array.from({ length: 10 }, (_, i) => i), [])

  useFrame(({ clock }) => {
    if (!mesh.current) return
    seeds.forEach((i) => {
      const t = (clock.elapsedTime * (reduced ? 0.15 : 0.45) + i * 0.37) % 1
      dummy.position.set(
        position[0] + Math.sin(i + clock.elapsedTime) * 0.05,
        position[1] + t * 0.55,
        position[2],
      )
      const s = 0.04 + t * 0.05
      dummy.scale.set(s, s * 1.6, s)
      dummy.updateMatrix()
      mesh.current!.setMatrixAt(i, dummy.matrix)
    })
    mesh.current.instanceMatrix.needsUpdate = true
  })

  return (
    <instancedMesh ref={mesh} args={[undefined, undefined, 10]}>
      <sphereGeometry args={[1, 8, 8]} />
      <meshStandardMaterial color="#f7f1e8" transparent opacity={0.18} roughness={1} />
    </instancedMesh>
  )
}
