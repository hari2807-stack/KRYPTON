import { useMemo } from 'react'
import { DoubleSide } from 'three'

function Wood({ color = '#5a3824', roughness = 0.78 }: { color?: string; roughness?: number }) {
  return <meshStandardMaterial color={color} roughness={roughness} metalness={0.04} />
}

export function CafeShell() {
  return (
    <group>
      <mesh rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
        <planeGeometry args={[18, 20]} />
        <meshStandardMaterial color="#4a2f20" roughness={0.92} />
      </mesh>
      <mesh position={[0, 0.025, 1.4]} rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
        <planeGeometry args={[2.4, 10.5]} />
        <meshStandardMaterial color="#6a3f28" roughness={0.85} />
      </mesh>
      {Array.from({ length: 18 }).map((_, i) => (
        <mesh key={i} position={[-8.2 + i * 0.96, 0.02, 0]} rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
          <planeGeometry args={[0.9, 19.4]} />
          <meshStandardMaterial color={i % 2 === 0 ? '#563420' : '#4c2e1c'} roughness={0.9} />
        </mesh>
      ))}

      <mesh position={[0, 2.15, -8.6]} receiveShadow>
        <boxGeometry args={[18, 4.3, 0.28]} />
        <meshStandardMaterial color="#e4d2b8" roughness={0.86} />
      </mesh>
      <mesh position={[-8.85, 2.15, 0]} receiveShadow>
        <boxGeometry args={[0.28, 4.3, 20]} />
        <meshStandardMaterial color="#deccb0" roughness={0.86} />
      </mesh>
      <mesh position={[8.85, 2.15, 0]} receiveShadow>
        <boxGeometry args={[0.28, 4.3, 20]} />
        <meshStandardMaterial color="#deccb0" roughness={0.86} />
      </mesh>
      <mesh position={[0, 2.15, 9.85]} receiveShadow>
        <boxGeometry args={[18, 4.3, 0.28]} />
        <meshStandardMaterial color="#e8d7bc" roughness={0.84} />
      </mesh>

      <mesh position={[0, 4.28, 0]} receiveShadow>
        <boxGeometry args={[18.2, 0.12, 20.2]} />
        <meshStandardMaterial color="#3a2418" roughness={0.8} />
      </mesh>
      {[-4.5, 0, 4.5].map((x) => (
        <mesh key={x} position={[x, 4.16, 0]}>
          <boxGeometry args={[0.28, 0.22, 19]} />
          <Wood color="#2b1810" />
        </mesh>
      ))}

      {[-5.4, 0, 5.4].map((x) => (
        <Window key={x} position={[x, 2.15, -8.44]} />
      ))}
      <Door position={[0, 1.35, 9.68]} />
      <mesh position={[-8.68, 2.2, -2.4]} rotation={[0, Math.PI / 2, 0]}>
        <planeGeometry args={[4.2, 2.4]} />
        <meshStandardMaterial color="#cbb79a" roughness={0.7} />
      </mesh>
    </group>
  )
}

function Window({ position }: { position: [number, number, number] }) {
  return (
    <group position={position}>
      <mesh>
        <boxGeometry args={[3.3, 2.5, 0.12]} />
        <meshStandardMaterial color="#2c1c12" roughness={0.5} />
      </mesh>
      <mesh position={[0, 0, 0.08]}>
        <planeGeometry args={[2.9, 2.1]} />
        <meshStandardMaterial
          color="#f4d7a8"
          emissive="#f0c889"
          emissiveIntensity={0.55}
          roughness={0.2}
          metalness={0.1}
        />
      </mesh>
      <mesh position={[0, 0, 0.1]}>
        <boxGeometry args={[0.06, 2.1, 0.04]} />
        <meshStandardMaterial color="#3d2818" />
      </mesh>
    </group>
  )
}

function Door({ position }: { position: [number, number, number] }) {
  return (
    <group position={position}>
      <mesh>
        <boxGeometry args={[2.4, 2.7, 0.1]} />
        <meshStandardMaterial color="#6b3e24" roughness={0.55} metalness={0.08} />
      </mesh>
      <mesh position={[-0.55, 0.25, 0.07]}>
        <planeGeometry args={[0.9, 1.5]} />
        <meshStandardMaterial color="#d8c09a" transparent opacity={0.35} roughness={0.12} metalness={0.4} />
      </mesh>
      <mesh position={[0.55, 0.25, 0.07]}>
        <planeGeometry args={[0.9, 1.5]} />
        <meshStandardMaterial color="#d8c09a" transparent opacity={0.35} roughness={0.12} metalness={0.4} />
      </mesh>
      <mesh position={[0.92, 0, 0.12]}>
        <sphereGeometry args={[0.05, 12, 12]} />
        <meshStandardMaterial color="#c9a86c" metalness={0.85} roughness={0.25} />
      </mesh>
    </group>
  )
}

function Chair({ position, rotation = 0 }: { position: [number, number, number]; rotation?: number }) {
  return (
    <group position={position} rotation={[0, rotation, 0]}>
      <mesh position={[0, 0.46, 0]} castShadow>
        <boxGeometry args={[0.46, 0.06, 0.46]} />
        <meshStandardMaterial color="#3d2418" roughness={0.7} />
      </mesh>
      <mesh position={[0, 0.78, -0.18]} castShadow>
        <boxGeometry args={[0.46, 0.58, 0.06]} />
        <meshStandardMaterial color="#4a2c1c" roughness={0.68} />
      </mesh>
      {[
        [-0.18, 0.22, -0.18],
        [0.18, 0.22, -0.18],
        [-0.18, 0.22, 0.18],
        [0.18, 0.22, 0.18],
      ].map((p) => (
        <mesh key={p.join(',')} position={p as [number, number, number]} castShadow>
          <cylinderGeometry args={[0.035, 0.035, 0.44, 8]} />
          <meshStandardMaterial color="#2a1810" roughness={0.6} />
        </mesh>
      ))}
    </group>
  )
}

function Table({ position }: { position: [number, number, number] }) {
  return (
    <group position={position}>
      <mesh position={[0, 0.74, 0]} castShadow receiveShadow>
        <cylinderGeometry args={[0.62, 0.62, 0.06, 24]} />
        <meshStandardMaterial color="#d9c4a4" roughness={0.35} metalness={0.08} />
      </mesh>
      <mesh position={[0, 0.36, 0]} castShadow>
        <cylinderGeometry args={[0.07, 0.1, 0.68, 12]} />
        <meshStandardMaterial color="#2e1b12" roughness={0.55} />
      </mesh>
      <mesh position={[0, 0.78, 0.18]} rotation={[0.15, 0.2, 0]} castShadow>
        <cylinderGeometry args={[0.08, 0.08, 0.04, 16]} />
        <meshStandardMaterial color="#f4efe6" roughness={0.4} />
      </mesh>
      <mesh position={[0.16, 0.8, -0.1]} rotation={[0.08, 0, 0.1]} castShadow>
        <boxGeometry args={[0.12, 0.02, 0.16]} />
        <meshStandardMaterial color="#8b1e1e" roughness={0.5} />
      </mesh>
      <Chair position={[0, 0, 0.78]} rotation={Math.PI} />
      <Chair position={[0, 0, -0.78]} />
    </group>
  )
}

function Plant({ position, scale = 1 }: { position: [number, number, number]; scale?: number }) {
  return (
    <group position={position} scale={scale}>
      <mesh position={[0, 0.18, 0]} castShadow>
        <cylinderGeometry args={[0.16, 0.13, 0.36, 12]} />
        <meshStandardMaterial color="#8a5a3a" roughness={0.8} />
      </mesh>
      <mesh position={[0, 0.55, 0]} castShadow>
        <sphereGeometry args={[0.28, 14, 14]} />
        <meshStandardMaterial color="#35573a" roughness={0.75} />
      </mesh>
      <mesh position={[0.12, 0.72, 0.04]}>
        <sphereGeometry args={[0.16, 12, 12]} />
        <meshStandardMaterial color="#4c7348" roughness={0.7} />
      </mesh>
    </group>
  )
}

function Pendant({ position }: { position: [number, number, number] }) {
  return (
    <group position={position}>
      <mesh>
        <cylinderGeometry args={[0.01, 0.01, 0.9, 6]} />
        <meshStandardMaterial color="#c9a86c" metalness={0.8} roughness={0.3} />
      </mesh>
      <mesh position={[0, -0.55, 0]} castShadow>
        <coneGeometry args={[0.22, 0.28, 16, 1, true]} />
        <meshStandardMaterial color="#3a2418" roughness={0.45} side={DoubleSide} />
      </mesh>
      <mesh position={[0, -0.5, 0]}>
        <sphereGeometry args={[0.05, 10, 10]} />
        <meshStandardMaterial color="#ffe4b5" emissive="#ffd39a" emissiveIntensity={2} />
      </mesh>
    </group>
  )
}

function CoffeeMachine() {
  return (
    <group position={[1.35, 1.18, -6.05]}>
      <mesh castShadow>
        <boxGeometry args={[0.72, 0.7, 0.42]} />
        <meshStandardMaterial color="#1c1410" metalness={0.45} roughness={0.35} />
      </mesh>
      <mesh position={[0, 0.42, 0.02]} castShadow>
        <boxGeometry args={[0.62, 0.18, 0.36]} />
        <meshStandardMaterial color="#c9a86c" metalness={0.7} roughness={0.28} />
      </mesh>
      <mesh position={[-0.16, 0.02, 0.24]}>
        <cylinderGeometry args={[0.04, 0.05, 0.16, 10]} />
        <meshStandardMaterial color="#2a1c14" metalness={0.5} roughness={0.4} />
      </mesh>
      <mesh position={[0.22, -0.08, 0.18]} rotation={[Math.PI / 2, 0, 0]}>
        <torusGeometry args={[0.08, 0.018, 8, 16]} />
        <meshStandardMaterial color="#d7b56a" metalness={0.8} roughness={0.25} />
      </mesh>
    </group>
  )
}

function Counter() {
  return (
    <group position={[0, 0, -6.15]}>
      <mesh position={[0, 0.52, 0]} castShadow receiveShadow>
        <boxGeometry args={[7.4, 1.04, 1.15]} />
        <meshStandardMaterial color="#3b2418" roughness={0.7} />
      </mesh>
      <mesh position={[0, 1.06, 0]} receiveShadow>
        <boxGeometry args={[7.55, 0.08, 1.28]} />
        <meshStandardMaterial color="#efe4d4" roughness={0.28} metalness={0.12} />
      </mesh>
      <mesh position={[-2.2, 1.55, -0.05]}>
        <boxGeometry args={[1.8, 0.9, 0.08]} />
        <meshStandardMaterial color="#2a1c14" roughness={0.55} />
      </mesh>
      <mesh position={[2.15, 1.55, -0.05]}>
        <boxGeometry args={[1.8, 0.9, 0.08]} />
        <meshStandardMaterial color="#2a1c14" roughness={0.55} />
      </mesh>
      {[-2.4, -0.8, 0.8, 2.4].map((x) => (
        <group key={x} position={[x, 0, 0.72]}>
          <mesh position={[0, 0.58, 0]} castShadow>
            <cylinderGeometry args={[0.18, 0.16, 0.06, 16]} />
            <meshStandardMaterial color="#3d2418" roughness={0.55} />
          </mesh>
          <mesh position={[0, 0.28, 0]} castShadow>
            <cylinderGeometry args={[0.04, 0.04, 0.56, 10]} />
            <meshStandardMaterial color="#c9a86c" metalness={0.7} roughness={0.3} />
          </mesh>
        </group>
      ))}
    </group>
  )
}

function PromoWall() {
  return (
    <group position={[8.55, 1.7, -1.1]} rotation={[0, -Math.PI / 2, 0]}>
      <mesh>
        <boxGeometry args={[3.6, 2.4, 0.08]} />
        <meshStandardMaterial color="#24160f" roughness={0.6} />
      </mesh>
      <mesh position={[0, 0.15, 0.06]}>
        <planeGeometry args={[3.1, 1.7]} />
        <meshStandardMaterial color="#c9a86c" emissive="#6a4e28" emissiveIntensity={0.35} roughness={0.4} />
      </mesh>
    </group>
  )
}

function StoryWall() {
  return (
    <group position={[-8.55, 1.75, -0.8]} rotation={[0, Math.PI / 2, 0]}>
      <mesh>
        <boxGeometry args={[3.8, 2.2, 0.08]} />
        <meshStandardMaterial color="#efe0c8" roughness={0.7} />
      </mesh>
      {[-0.95, 0, 0.95].map((x) => (
        <mesh key={x} position={[x, 0.05, 0.05]}>
          <planeGeometry args={[0.78, 1.15]} />
          <meshStandardMaterial color="#d7c09a" roughness={0.55} />
        </mesh>
      ))}
    </group>
  )
}

export function CafeFurniture({ tableCount }: { tableCount: number }) {
  const tables = useMemo(() => {
    const spots: [number, number, number][] = [
      [-4.2, 0, 2.4],
      [4.2, 0, 2.4],
      [-4.4, 0, -1.1],
      [4.4, 0, -1.1],
      [-2.6, 0, 4.8],
      [2.6, 0, 4.8],
    ]
    return spots.slice(0, tableCount)
  }, [tableCount])

  return (
    <group>
      <Counter />
      <CoffeeMachine />
      <PromoWall />
      <StoryWall />
      {tables.map((pos) => (
        <Table key={pos.join(',')} position={pos} />
      ))}
      <Plant position={[-7.6, 0, 7.4]} scale={1.15} />
      <Plant position={[7.5, 0, 7.2]} scale={1.05} />
      <Plant position={[-7.4, 0, -6.6]} />
      <Plant position={[7.3, 0, -6.4]} scale={0.9} />
      {([-3.2, 3.2, -3.2, 3.2, 0] as const).map((x, i) => (
        <Pendant key={i} position={[x, 3.55, i === 4 ? -5.2 : i < 2 ? 3.1 : -1.3]} />
      ))}
    </group>
  )
}
