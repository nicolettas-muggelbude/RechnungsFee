import { useState, useEffect, useRef, type CSSProperties } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { getTagesabschlussFehltGestern, getUnternehmen, pruefenWiederkehrend, openUrl, isTauri, postfachAbrufen, type EntwurfErgebnis } from '../api/client'
import { TagesabschlussDialog } from '../pages/journal/TagesabschlussDialog'
import { useUpdateCheck } from '../hooks/useUpdateCheck'
import { AppSidebar } from '@/components/app-sidebar'
import { SiteHeader } from '@/components/site-header'
import { SidebarInset, SidebarProvider } from '@/components/sidebar/components/sidebar'
import { TooltipProvider } from '@/components/ui/tooltip'
import { Button } from '@/components/button/components/button'
import { SeitenPanelKontext } from '@/components/seiten-panel-kontext'
import { useAnsicht } from '../hooks/useAnsicht'
import { AppLayoutKlassisch } from './AppLayoutKlassisch'

// Issue #451: Postfach-Abruf beim Start nur einmal pro App-Sitzung
let postfachStartAbrufErledigt = false

function formatDatum(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

// ---------------------------------------------------------------------------
// AppLayout - App-Shell im Aufbau des shadcn-Dashboards:
// SidebarProvider > AppSidebar (inset) + SidebarInset (SiteHeader, Banner, Seite)
// Die Navigation selbst steckt in components/app-sidebar.tsx und lib/navigation.ts.
// ---------------------------------------------------------------------------

/**
 * App-Rahmen je nach Design (Ansicht → Farbschema): „Klassisch“ ist der Rahmen von vor dem
 * Redesign (unverändert übernommen), „Neu“ der shadcn-Rahmen mit einklappbarer Seitenleiste.
 * Die Seiten selbst gibt es nur einmal.
 */
export function AppLayout() {
  const { einstellungen } = useAnsicht()
  return einstellungen.design === 'klassisch' ? <AppLayoutKlassisch /> : <AppLayoutNeu />
}

function AppLayoutNeu() {
  const location = useLocation()
  const navigate = useNavigate()
  const mainRef = useRef<HTMLElement>(null)
  const inhaltRef = useRef<HTMLDivElement>(null)

  // Issue #535: Beim Seitenwechsel beide Scroll-Container nach oben setzen. Sonst blieb die
  // Scroll-Position der vorherigen Seite stehen; WebKitGTK unter X11 korrigiert sie nicht,
  // wenn die neue Seite kürzer ist - der Kopfbereich war dann abgeschnitten, ohne dass
  // eine Scrollleiste zum Zurückscrollen da war (Wayland nicht betroffen).
  useEffect(() => {
    if (mainRef.current) mainRef.current.scrollTop = 0
    if (inhaltRef.current) inhaltRef.current.scrollTop = 0
  }, [location.pathname])

  const qc = useQueryClient()
  // Platz rechts neben dem Seitenbereich für Formular-/Detail-Panels (components/seiten-panel.tsx)
  const [panelPlatz, setPanelPlatz] = useState<HTMLDivElement | null>(null)
  const [bannerDismissed, setBannerDismissed] = useState(false)

  // Ctrl+Shift+D (Strg+Shift+D) → Dashboard
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.shiftKey && !e.metaKey && !e.altKey && e.key.toLowerCase() === 'd') {
        e.preventDefault()
        navigate('/')
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [navigate])

  // Ctrl+Shift+E (Strg+Shift+E) → Eingangsrechnungen
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.shiftKey && !e.metaKey && !e.altKey && e.key.toLowerCase() === 'e') {
        e.preventDefault()
        navigate('/rechnungen?typ=eingang')
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [navigate])

  // F1 → Handbuch öffnen
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'F1') {
        e.preventDefault()
        openUrl('https://rechnungsfee.app/handbuch/erste-schritte/')
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [])

  // Ctrl+F → Suchfeld fokussieren (wenn vorhanden)
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.ctrlKey && !e.shiftKey && !e.metaKey && !e.altKey && e.key === 'f') {
        const searchInput = document.querySelector<HTMLInputElement>('[data-search-input]')
        if (searchInput) {
          e.preventDefault()
          searchInput.focus()
          searchInput.select()
        }
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [])

  // Strg+Mausrad / Strg++ / Strg+- / Strg+0 → App-Zoom
  useEffect(() => {
    const STEP = 0.1
    const MIN = 0.5
    const MAX = 2.0
    // Aktuellen Zoomstand in einer eigenen Variable verfolgen statt aus
    // document.documentElement.style.zoom auszulesen - die wird nur im Nicht-Tauri-
    // Fallback tatsaechlich gesetzt. In der echten App (isTauri()) schreibt setZoom()
    // dort nichts hinein, wodurch "current" immer 1.0 gelesen wurde und sich der Zoom
    // nie ueber einen einzelnen Schritt hinaus aufaddieren konnte (Nutzer-Feedback).
    let current = parseFloat(localStorage.getItem('appZoom') ?? '1')
    const applyZoom = async (z: number) => {
      const clamped = Math.round(Math.min(MAX, Math.max(MIN, z)) * 10) / 10
      current = clamped
      if (isTauri()) {
        const { getCurrentWebviewWindow } = await import('@tauri-apps/api/webviewWindow')
        getCurrentWebviewWindow().setZoom(clamped)
      } else {
        document.documentElement.style.zoom = String(clamped)
      }
      localStorage.setItem('appZoom', String(clamped))
    }
    applyZoom(current)

    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey) return
      e.preventDefault()
      applyZoom(current + (e.deltaY < 0 ? STEP : -STEP))
    }
    const onKey = (e: KeyboardEvent) => {
      if (!e.ctrlKey || e.shiftKey || e.metaKey || e.altKey) return
      if (e.key === '+' || e.key === '=') { e.preventDefault(); applyZoom(current + STEP) }
      else if (e.key === '-')             { e.preventDefault(); applyZoom(current - STEP) }
      else if (e.key === '0')             { e.preventDefault(); applyZoom(1) }
    }
    window.addEventListener('wheel', onWheel, { passive: false })
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('wheel', onWheel)
      window.removeEventListener('keydown', onKey)
    }
  }, [])

  const [abschlussDialog, setAbschlussDialog] = useState<string | null>(null)
  const [updateDismissed, setUpdateDismissed] = useState(false)
  const [wiederErgebnisse, setWiederErgebnisse] = useState<EntwurfErgebnis[]>([])

  // Beim Start: fällige Vorlagen prüfen, Entwürfe anlegen
  useEffect(() => {
    pruefenWiederkehrend().then(ergebnisse => {
      if (ergebnisse.length > 0) setWiederErgebnisse(ergebnisse)
    }).catch(() => {/* ignorieren, Startup soll nie blockieren */})
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const { updateAvailable, version: updateVersion, downloading, progress, error: updateError, readyToRestart, installUpdate } = useUpdateCheck()

  const { data: fehltGestern } = useQuery({
    queryKey: ['tagesabschluss-fehlt-gestern'],
    queryFn: getTagesabschlussFehltGestern,
    staleTime: 1000 * 60 * 5,
    refetchOnWindowFocus: false,
  })

  const { data: unt } = useQuery({
    queryKey: ['unternehmen'],
    queryFn: getUnternehmen,
    staleTime: 1000 * 60 * 5,
  })

  // Issue #451: Rechnungspostfach beim Start abrufen (opt-in). Einmal pro App-Sitzung - das Flag
  // liegt bewusst auf Modulebene, damit ein Neu-Mount des Layouts keinen zweiten Abruf auslöst.
  const qcPostfach = useQueryClient()
  useEffect(() => {
    if (postfachStartAbrufErledigt || !unt?.postfach_aktiv || !unt.imap_beim_start) return
    postfachStartAbrufErledigt = true
    postfachAbrufen()
      .then(() => qcPostfach.invalidateQueries({ queryKey: ['postfach-eingang'] }))
      .catch((e) => console.warn('[RechnungsFee] Postfach-Abruf beim Start fehlgeschlagen:', e))
  }, [unt?.postfach_aktiv, unt?.imap_beim_start]) // eslint-disable-line react-hooks/exhaustive-deps

  // Issue #592: regelmäßig abrufen, solange die App läuft. Fehler (z. B. kein Netz) bleiben still -
  // sichtbar werden sie beim Abruf von Hand im Postfach-Fenster. Neue Rechnungen zeigt das Dashboard.
  const postfachIntervall = unt?.postfach_aktiv ? (unt.imap_intervall_minuten ?? 0) : 0
  useEffect(() => {
    if (postfachIntervall <= 0) return
    const id = window.setInterval(() => {
      postfachAbrufen()
        .then(() => qcPostfach.invalidateQueries({ queryKey: ['postfach-eingang'] }))
        .catch((e) => console.warn('[RechnungsFee] Postfach-Abruf im Hintergrund fehlgeschlagen:', e))
    }, postfachIntervall * 60 * 1000)
    return () => window.clearInterval(id)
  }, [postfachIntervall]) // eslint-disable-line react-hooks/exhaustive-deps

  const zeigeBanner = fehltGestern?.fehlt === true && !bannerDismissed

  return (
    <TooltipProvider delayDuration={0}>
      <SeitenPanelKontext.Provider value={panelPlatz}>
      <SidebarProvider
        className="h-svh overflow-hidden"
        style={
          {
            '--header-height': 'calc(var(--spacing) * 12)',
          } as CSSProperties
        }
        onContextMenu={(e) => {
          const t = e.target as HTMLElement
          const hasSelection = (window.getSelection()?.toString().length ?? 0) > 0
          if (!hasSelection && !t.closest('input, textarea, select, [contenteditable]')) e.preventDefault()
        }}
      >
        <AppSidebar variant="inset" />
        <SidebarInset ref={mainRef} className="min-w-0 overflow-hidden bg-neutral-50 dark:bg-background">
          <SiteHeader />
          {/* Update-Banner */}
          {updateAvailable && !updateDismissed && (
            <div className={`border-b px-4 py-2.5 flex items-center gap-3 shrink-0 ${
              readyToRestart ? 'bg-blue-50 border-blue-200 dark:bg-blue-950 dark:border-blue-800'
              : updateError ? 'bg-red-50 border-red-200 dark:bg-red-950 dark:border-red-800'
              : 'bg-green-50 border-green-200 dark:bg-green-950 dark:border-green-800'
            }`}>
              <span className={`text-base leading-none ${
                readyToRestart ? 'text-blue-500 dark:text-blue-400'
                : updateError ? 'text-red-500 dark:text-red-400'
                : 'text-green-600 dark:text-green-400'
              }`}>
                {readyToRestart ? '↻' : updateError ? '!' : '↑'}
              </span>
              <p className={`text-sm flex-1 ${
                readyToRestart ? 'text-blue-800 dark:text-blue-200'
                : updateError ? 'text-red-800 dark:text-red-200'
                : 'text-green-800 dark:text-green-200'
              }`}>
                {readyToRestart ? (
                  <><span className="font-semibold">Update installiert!</span> Die App startet gleich automatisch neu.</>
                ) : updateError ? (
                  <><span className="font-semibold">Update fehlgeschlagen:</span> {updateError}</>
                ) : (
                  <>Update verfügbar: <span className="font-semibold">Version {updateVersion}</span></>
                )}
              </p>
              {!readyToRestart && (
                downloading ? (
                  <div className="w-32 h-1.5 bg-green-200 dark:bg-green-800 rounded-full overflow-hidden shrink-0">
                    <div
                      className="h-full bg-green-500 rounded-full transition-all duration-300"
                      style={{ width: progress !== null ? `${progress}%` : '60%' }}
                    />
                  </div>
                ) : (
                  <Button
                    variant={updateError ? 'destructive' : 'default'}
                    size="sm"
                    onClick={installUpdate}
                    className="shrink-0"
                  >
                    {updateError ? 'Erneut versuchen' : 'Jetzt installieren'}
                  </Button>
                )
              )}
              {!readyToRestart && (
                <Button
                  variant="ghost"
                  size="icon-xs"
                  onClick={() => setUpdateDismissed(true)}
                  className="shrink-0 text-lg"
                  title="Schließen"
                  aria-label="Schließen"
                >
                  ×
                </Button>
              )}
            </div>
          )}

          {/* Wiederkehrende Rechnungen – Entwürfe erstellt */}
          {wiederErgebnisse.length > 0 && (
            <div className="bg-blue-50 dark:bg-blue-950 border-b border-blue-200 dark:border-blue-800 px-4 py-2.5 flex items-center gap-3 shrink-0">
              <span className="text-blue-600 dark:text-blue-400 text-base leading-none">🔁</span>
              <p className="text-sm text-blue-800 dark:text-blue-300 flex-1">
                {wiederErgebnisse.length === 1
                  ? <>Rechnungsentwurf{wiederErgebnisse[0].rechnungsnummer && <> <span className="font-semibold">{wiederErgebnisse[0].rechnungsnummer}</span></>} aus Vorlage „{wiederErgebnisse[0].vorlage_bezeichnung}" erstellt.</>
                  : <>{wiederErgebnisse.length} Rechnungs-Entwürfe aus wiederkehrenden Vorlagen erstellt.</>
                }
                {wiederErgebnisse.some(e => e.preisaenderungen.length > 0) && (
                  <span className="ml-2 text-amber-700 dark:text-amber-400 font-medium">⚠ Preisänderungen erkannt – Vorlagen prüfen.</span>
                )}
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/wiederkehrend')}
                className="shrink-0"
              >
                Vorlagen
              </Button>
              <Button
                variant="ghost"
                size="icon-xs"
                onClick={() => setWiederErgebnisse([])}
                className="shrink-0 text-lg"
                title="Schließen"
                aria-label="Schließen"
              >
                ×
              </Button>
            </div>
          )}

          {/* Erinnerungs-Banner */}
          {zeigeBanner && fehltGestern && (
            <div className="bg-amber-50 dark:bg-amber-950 border-b border-amber-200 dark:border-amber-800 px-4 py-2.5 flex items-center gap-3 shrink-0">
              <span className="text-amber-600 dark:text-amber-400 text-base leading-none">⚠</span>
              <p className="text-sm text-amber-800 dark:text-amber-300 flex-1">
                Kein Tagesabschluss für{' '}
                <span className="font-semibold">{formatDatum(fehltGestern.datum)}</span> vorhanden.
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setAbschlussDialog(fehltGestern.datum)}
                className="shrink-0"
              >
                Jetzt durchführen
              </Button>
              <Button
                variant="ghost"
                size="icon-xs"
                onClick={() => setBannerDismissed(true)}
                className="shrink-0 text-lg"
                title="Schließen"
                aria-label="Schließen"
              >
                ×
              </Button>
            </div>
          )}

          <div ref={inhaltRef} className="min-h-0 flex-1 overflow-y-auto">
            <Outlet />
          </div>
        </SidebarInset>

        {/* display: contents - das portierte Panel ist direkt Flex-Kind neben dem Seitenbereich */}
        <div ref={setPanelPlatz} className="contents" />

        {/* Tagesabschluss-Dialog */}
        {abschlussDialog && (
          <TagesabschlussDialog
            datum={abschlussDialog}
            onClose={() => setAbschlussDialog(null)}
            onSuccess={() => {
              setAbschlussDialog(null)
              setBannerDismissed(false)
              qc.invalidateQueries({ queryKey: ['tagesabschluss-fehlt-gestern'] })
            }}
          />
        )}
      </SidebarProvider>
      </SeitenPanelKontext.Provider>
    </TooltipProvider>
  )
}
