import { useEffect } from 'react'
import { useScene } from '../3d/sceneStore'

export function LoadingScreen() {
  const loaded = useScene((s) => s.loaded)
  const progress = useScene((s) => s.loadProgress)
  const markLoaded = useScene((s) => s.markLoaded)

  useEffect(() => {
    const started = performance.now()
    const tick = window.setInterval(() => {
      const p = useScene.getState().loadProgress
      useScene.setState({ loadProgress: Math.min(96, p + 8) })
    }, 90)
    const maxWait = window.setTimeout(() => markLoaded(), 2200)
    return () => {
      window.clearInterval(tick)
      window.clearTimeout(maxWait)
      void started
    }
  }, [markLoaded])

  if (loaded) return null

  return (
    <div className="loader">
      <div>
        <div className="steam-css" aria-hidden>
          <i />
          <i />
          <i />
        </div>
        <div className="cup" />
        <p className="kicker" style={{ textAlign: 'center' }}>
          OPEN CAFE
        </p>
        <h2 className="display" style={{ fontSize: '2.2rem', textAlign: 'center' }}>
          Entering the room
        </h2>
        <div className="progress">
          <b style={{ width: `${progress}%` }} />
        </div>
      </div>
    </div>
  )
}
