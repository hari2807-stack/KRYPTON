import { useFrame, useThree } from '@react-three/fiber'
import { useMemo, useRef } from 'react'
import { MathUtils, PerspectiveCamera, Vector3 } from 'three'
import { getActiveCamera, useScene } from './sceneStore'

const desiredPos = new Vector3()
const desiredTarget = new Vector3()

export function CameraController() {
  const { camera } = useThree()
  const section = useScene((s) => s.section)
  const pointer = useScene((s) => s.pointer)
  const reducedMotion = useScene((s) => s.reducedMotion)
  const selectedDishId = useScene((s) => s.selectedDishId)
  const currentTarget = useRef(new Vector3(0, 1.32, -1.6))

  const lerp = useMemo(() => (reducedMotion ? 0.22 : 0.045), [reducedMotion])

  useFrame((_, delta) => {
    const pose = getActiveCamera()
    const parallax = reducedMotion ? 0 : 0.42
    desiredPos.set(
      pose.position[0] + pointer.x * parallax,
      pose.position[1] + pointer.y * 0.18,
      pose.position[2],
    )
    desiredTarget.set(
      pose.target[0] + pointer.x * 0.22,
      pose.target[1] + pointer.y * 0.12,
      pose.target[2],
    )
    const k = 1 - Math.exp(-lerp * 60 * delta)
    camera.position.lerp(desiredPos, k)
    currentTarget.current.lerp(desiredTarget, k)
    camera.lookAt(currentTarget.current)
    if (camera instanceof PerspectiveCamera) {
      camera.fov = MathUtils.lerp(camera.fov, pose.fov, k)
      camera.updateProjectionMatrix()
    }
  })

  return <group visible={false} userData={{ section, selectedDishId }} />
}

export function PointerRig() {
  const setPointer = useScene((s) => s.setPointer)
  const reducedMotion = useScene((s) => s.reducedMotion)

  useFrame(({ pointer, clock }) => {
    if (reducedMotion) {
      setPointer({ x: 0, y: 0 })
      return
    }
    const breathe = Math.sin(clock.elapsedTime * 0.35) * 0.015
    setPointer({ x: pointer.x * 0.85, y: pointer.y * 0.85 + breathe })
  })

  return null
}
