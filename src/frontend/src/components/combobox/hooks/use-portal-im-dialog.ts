import { useCallback, useRef, useState, type RefObject } from 'react'

/**
 * Portal-Ziel für Vorschlagslisten: der umgebende Dialog (role="dialog"), sonst body.
 *
 * Dialoge sind aria-modal – Screenreader blenden alles außerhalb aus. Läge die Liste
 * per Portal am Ende von <body>, wären die Optionen (aria-activedescendant) dort nicht
 * mehr erreichbar. Im Dialog gerendert bleiben sie Teil des modalen Bereichs (#455).
 *
 * Liefert einen stabilen Callback-Ref fürs Eingabefeld (pflegt zusätzlich `feldRef`)
 * und das Portal-Ziel für PopoverContent.
 */
export function usePortalImDialog<T extends HTMLElement>(): {
  feldRef: RefObject<T | null>
  setzeFeld: (el: T | null) => void
  container: HTMLElement | null
} {
  const feldRef = useRef<T | null>(null)
  const [container, setContainer] = useState<HTMLElement | null>(null)
  const setzeFeld = useCallback((el: T | null) => {
    feldRef.current = el
    if (el) setContainer(el.closest<HTMLElement>('[role="dialog"]'))
  }, [])
  return { feldRef, setzeFeld, container }
}
