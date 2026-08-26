import { Html } from '@react-three/drei'
import { useFrame } from '@react-three/fiber'
import { useRef } from 'react'
import type { Mesh } from 'three'
import { Color, MathUtils } from 'three'

export function OpenClosedBeacon({ isOpen }: { isOpen: boolean }) {
  const lamp = useRef<Mesh>(null)
  const target = isOpen ? '#7dffb0' : '#ff8b6b'
  const color = useRef(new Color(target))

  useFrame((_, delta) => {
    color.current.lerp(new Color(isOpen ? '#7dffb0' : '#ff8b6b'), 1 - Math.exp(-3 * delta))
    if (lamp.current) {
      const mat = lamp.current.material as unknown as { emissive: Color; emissiveIntensity: number }
      mat.emissive.copy(color.current)
      mat.emissiveIntensity = isOpen
        ? 1.4 + Math.sin(performance.now() * 0.004) * 0.25
        : MathUtils.lerp(mat.emissiveIntensity, 0.25, 0.05)
    }
  })

  return (
    <group position={[0, 2.55, 8.12]}>
      <mesh position={[0, 0.18, 0]}>
        <boxGeometry args={[1.55, 0.08, 0.12]} />
        <meshStandardMaterial color="#2b1c12" roughness={0.5} />
      </mesh>
      <mesh ref={lamp} position={[0, -0.12, 0.02]}>
        <boxGeometry args={[1.42, 0.38, 0.06]} />
        <meshStandardMaterial
          color="#1a120c"
          emissive={target}
          emissiveIntensity={isOpen ? 1.5 : 0.25}
          roughness={0.35}
        />
      </mesh>
      <Html position={[0, -0.12, 0.08]} center transform occlude={false} style={{ pointerEvents: 'none' }}>
        <div
          style={{
            fontFamily: 'Outfit, sans-serif',
            fontSize: '11px',
            letterSpacing: '0.22em',
            color: isOpen ? '#eafff2' : '#ffe8e0',
            whiteSpace: 'nowrap',
          }}
        >
          {isOpen ? 'OPEN NOW' : 'CLOSED'}
        </div>
      </Html>
    </group>
  )
}
