import { useContext, useLayoutEffect, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { cn } from 'cn'
import type { DetailBreite } from '@/hooks/useDetailBreite'
import { useKlassisch } from '@/hooks/useAnsicht'
import { SeitenPanelKontext } from './seiten-panel-kontext'

const DAUER_MS = 320
const EASING = 'cubic-bezier(0.32, 0.72, 0, 1)'

type Props = {
  children: ReactNode
  /** Breite aus useDetailBreite; im manuellen Modus lässt sich das Panel an der Lücke ziehen */
  breite?: DetailBreite
  className?: string
}

const bewegungReduziert = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

/**
 * Animiert die Breite (und den Abstand rechts) eines Panels. Der Inhalt behält währenddessen
 * seine Endbreite, damit er nicht bei jedem Frame neu umbricht, sondern nur aufgedeckt wird.
 */
function animiereBreite(panel: HTMLElement, inhalt: HTMLElement, breite: number, rand: string, oeffnen: boolean) {
  panel.style.flex = 'none'
  inhalt.style.width = `${breite}px`
  const offen = { width: `${breite}px`, marginRight: rand }
  const zu = { width: '0px', marginRight: '0px' }
  return panel.animate(oeffnen ? [zu, offen] : [offen, zu], { duration: DAUER_MS, easing: EASING })
}

/**
 * Panel (Formular oder Detail), das außerhalb des Seitenbereichs als eigene Karte rechts daneben
 * erscheint - mit Lücke dazwischen, im selben Stil wie der Seitenbereich. Öffnen und Schließen
 * animieren die Breite.
 */
export function SeitenPanel({ children, breite, className }: Props) {
  const ziel = useContext(SeitenPanelKontext)
  const klassisch = useKlassisch()
  const panelRef = useRef<HTMLElement>(null)
  const inhaltRef = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const panel = panelRef.current
    const inhalt = inhaltRef.current
    if (!panel || !inhalt || bewegungReduziert()) return

    // Öffnen: Endbreite aus dem fertigen Layout messen, dann von 0 aufziehen
    const endBreite = panel.offsetWidth
    const rand = getComputedStyle(panel).marginRight
    const auf = animiereBreite(panel, inhalt, endBreite, rand, true)
    const aufraeumen = () => {
      panel.style.flex = ''
      inhalt.style.width = ''
    }
    auf.onfinish = aufraeumen

    return () => {
      auf.cancel()
      aufraeumen()
      // Schließen: das Panel verschwindet gleich aus dem DOM - eine Kopie fährt an seiner Stelle zu.
      // Maße jetzt erfassen, solange es noch im Layout steht.
      const eltern = panel.parentNode
      if (!eltern || !panel.isConnected || bewegungReduziert()) return
      const naechstes = panel.nextSibling
      const breiteJetzt = panel.offsetWidth
      const randJetzt = getComputedStyle(panel).marginRight
      const kopie = panel.cloneNode(true) as HTMLElement
      // Erst nach dem Commit entscheiden: hängt das Panel noch im DOM, war es nur der doppelte
      // Effekt-Durchlauf im StrictMode und kein echtes Schließen
      queueMicrotask(() => {
        if (panel.isConnected) return
        kopie.setAttribute('aria-hidden', 'true')
        kopie.style.pointerEvents = 'none'
        eltern.insertBefore(kopie, naechstes && naechstes.parentNode === eltern ? naechstes : null)
        const kopieInhalt = kopie.firstElementChild as HTMLElement | null
        if (!kopieInhalt) {
          kopie.remove()
          return
        }
        const zu = animiereBreite(kopie, kopieInhalt, breiteJetzt, randJetzt, false)
        zu.onfinish = () => kopie.remove()
        zu.oncancel = () => kopie.remove()
      })
    }
  }, [])

  const panel = (
    <aside
      ref={panelRef}
      className={cn(
        klassisch
          // Design „Klassisch“: rechte Spalte mit Trennlinie, ohne eigene Karte
          ? 'relative flex min-h-0 min-w-0 flex-col overflow-hidden border-l border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800'
          : 'relative flex min-h-0 min-w-0 flex-col overflow-hidden rounded-xl border border-border bg-page shadow-sm md:my-2 md:mr-2',
        breite?.breiteKlasse,
        className,
      )}
      style={breite?.style}
    >
      <div ref={inhaltRef} className="flex min-h-0 flex-1 flex-col">
        {children}
      </div>
      {breite?.manuell && (
        <div
          data-container="layout"
          role="separator"
          aria-orientation="vertical"
          title="Ziehen zum Anpassen, Doppelklick setzt zurück"
          className="absolute inset-y-0 left-0 w-1.5 cursor-col-resize hover:bg-primary/40"
          onMouseDown={breite.startDrag}
          onDoubleClick={breite.zuruecksetzen}
        />
      )}
    </aside>
  )

  return ziel ? createPortal(panel, ziel) : panel
}
