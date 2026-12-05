import { createContext, useContext, useState, useCallback, useEffect } from 'react'

export interface AnsichtEinstellungen {
  ausrichtung: 'links' | 'zentriert'
  splitter: 'auto' | 'manuell'
  farbschema: 'system' | 'hell' | 'dunkel'
  /** Theme (Farb- und Formsatz), unabhängig von hell/dunkel. */
  design: Design
  /** Hoher Kontrast: eigener Token-Satz, gilt für jedes Theme in hell und dunkel. */
  hoherKontrast: boolean
  menueFarben: boolean
  /** Issue #618: PDFs unter Linux im Standard-PDF-Programm öffnen statt im eigenen Fenster */
  pdfExtern: boolean
}

export type Design = 'neu' | 'klassisch'
export const DESIGNS: Design[] = ['neu', 'klassisch']

const STORAGE_KEY = 'ansicht_einstellungen'
const DEFAULTS: AnsichtEinstellungen = { ausrichtung: 'links', splitter: 'auto', farbschema: 'system', design: 'neu', hoherKontrast: false, menueFarben: false, pdfExtern: false }

/** Linux-Desktop-App (WebKitGTK) – nur dort gibt es die Einstellung „PDFs im eigenen Programm öffnen“. */
export function istLinux(): boolean {
  return typeof navigator !== 'undefined' && /Linux/.test(navigator.userAgent) && !/Android/.test(navigator.userAgent)
}

/** Für Aufrufer außerhalb von React (openInPdfWindow): Einstellung direkt aus dem Speicher. */
export function pdfExternAktiv(): boolean {
  return istLinux() && laden().pdfExtern
}

export function applyTheme(farbschema: 'system' | 'hell' | 'dunkel') {
  const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches
  const dark = farbschema === 'dunkel' || (farbschema === 'system' && prefersDark)
  document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light')
}

export function applyDesign(design: Design) {
  document.documentElement.setAttribute('data-design', DESIGNS.includes(design) ? design : 'neu')
}

export function applyKontrast(hoch: boolean) {
  document.documentElement.setAttribute('data-kontrast', hoch ? 'hoch' : 'normal')
}

function laden(): AnsichtEinstellungen {
  try {
    const saved = localStorage.getItem(STORAGE_KEY)
    if (saved) return { ...DEFAULTS, ...JSON.parse(saved) }
  } catch {}
  return { ...DEFAULTS }
}

export const AnsichtContext = createContext<{
  einstellungen: AnsichtEinstellungen
  setEinstellungen: (e: AnsichtEinstellungen) => void
}>({
  einstellungen: DEFAULTS,
  setEinstellungen: () => {},
})

export function useAnsicht() {
  return useContext(AnsichtContext)
}

/** true, wenn das Design „Klassisch“ gewählt ist: die gemeinsamen Bausteine (Button, Karte,
 *  Tabelle, Seitenkopf, Hinweis, Umschalter, Seitenpanel …) zeigen dann ihr altes Aussehen. */
export function useKlassisch(): boolean {
  return useContext(AnsichtContext).einstellungen.design === 'klassisch'
}

export function useMxAuto(): string {
  const { einstellungen } = useContext(AnsichtContext)
  return einstellungen.ausrichtung === 'zentriert' ? 'mx-auto' : ''
}

export function useAnsichtState() {
  const [einstellungen, setEinstellungenState] = useState<AnsichtEinstellungen>(() => {
    const e = laden()
    applyTheme(e.farbschema)
    applyDesign(e.design)
    applyKontrast(e.hoherKontrast)
    return e
  })

  // Bei "system": Systemthema-Änderungen live übernehmen
  useEffect(() => {
    if (einstellungen.farbschema !== 'system') return
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const handler = () => applyTheme('system')
    mq.addEventListener('change', handler)
    return () => mq.removeEventListener('change', handler)
  }, [einstellungen.farbschema])

  const setEinstellungen = useCallback((e: AnsichtEinstellungen) => {
    setEinstellungenState(e)
    applyTheme(e.farbschema)
    applyDesign(e.design)
    applyKontrast(e.hoherKontrast)
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(e)) } catch {}
  }, [])

  return { einstellungen, setEinstellungen }
}
