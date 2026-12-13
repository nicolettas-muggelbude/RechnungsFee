import { useRef } from 'react'
import type { MouseEvent } from 'react'

/**
 * Issue #688: Dialog per Klick auf den abgedunkelten Hintergrund schließen – aber nur, wenn der
 * Klick dort auch begonnen hat. Ein „click“ geht an das gemeinsame Elternelement von mousedown
 * und mouseup: Markiert man Text im Dialog und lässt die Maustaste über dem Hintergrund los,
 * landete der Klick am Hintergrund und der Dialog war samt Eingaben weg.
 *
 * Verwendung: <div className="fixed inset-0 …" {...useHintergrundSchliessen(onClose)}>
 */
export function useHintergrundSchliessen(onClose: () => void) {
  const startAufHintergrund = useRef(false)
  return {
    onMouseDown: (e: MouseEvent<HTMLElement>) => {
      startAufHintergrund.current = e.target === e.currentTarget
    },
    onClick: (e: MouseEvent<HTMLElement>) => {
      const schliessen = startAufHintergrund.current && e.target === e.currentTarget
      startAufHintergrund.current = false
      if (schliessen) onClose()
    },
  }
}
