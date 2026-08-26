import { AnimatePresence, motion } from 'framer-motion'
import type { ReactNode } from 'react'
import { useScene } from '../3d/sceneStore'

const cinematic = {
  initial: { opacity: 0, y: 28, z: -160, filter: 'blur(14px)', scale: 0.98 },
  animate: { opacity: 1, y: 0, z: 0, filter: 'blur(0px)', scale: 1 },
  exit: { opacity: 0, y: -18, z: 90, filter: 'blur(10px)', scale: 1.02 },
}

const short = {
  initial: { opacity: 0, y: 8 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, y: -8 },
}

export function PageTransition({ section, children }: { section: string; children: ReactNode }) {
  const reduced = useScene((s) => s.reducedMotion)
  const variants = reduced ? short : cinematic
  return (
    <AnimatePresence mode="wait">
      <motion.div
        key={section}
        className="section-layer"
        variants={variants}
        initial="initial"
        animate="animate"
        exit="exit"
        transition={{ duration: reduced ? 0.22 : 0.72, ease: [0.22, 1, 0.36, 1] }}
      >
        {children}
      </motion.div>
    </AnimatePresence>
  )
}

export const stagger = {
  hidden: {},
  show: { transition: { staggerChildren: 0.07, delayChildren: 0.08 } },
}

export const rise = {
  hidden: { opacity: 0, y: 26, z: -80, filter: 'blur(8px)' },
  show: {
    opacity: 1,
    y: 0,
    z: 0,
    filter: 'blur(0px)',
        transition: { duration: 0.55, ease: [0.22, 1, 0.36, 1] as const },
  },
}
