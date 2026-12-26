import { useState, useEffect, useRef } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { getTagesabschlussFehltGestern, getUnternehmen, pruefZM, pruefKleinunternehmerUStVA, pruefenWiederkehrend, getFaelligeBuchungsvorlagen, getMahnwesenEinstellungen, getProfile, openUrl, isTauri, postfachAbrufen, helloCashKundenAbgleich, HELLOCASH_KUNDEN_KEY, helloCashArtikelAbgleich, HELLOCASH_ARTIKEL_KEY, helloCashZbonAbgleich, HELLOCASH_ZBON_KEY, mollieAbgleich, MOLLIE_KEY, sumupAbgleich, SUMUP_KEY, type EntwurfErgebnis } from '../api/client'
import { TagesabschlussDialog } from '../pages/journal/TagesabschlussDialog'
import { useUpdateCheck } from '../hooks/useUpdateCheck'
import { useAnsicht } from '../hooks/useAnsicht'

// ---------------------------------------------------------------------------
// Navigationsstruktur
// ---------------------------------------------------------------------------

const fakturierungAlleItems = [
  { to: '/angebote',        label: 'Angebote',               icon: 'request_quote',  bald: false, zeigen: (u: Unternehmen | undefined) => !!u?.angebote_aktiv },
  { to: '/auftraege',       label: 'Aufträge',               icon: 'assignment',     bald: false, zeigen: (u: Unternehmen | undefined) => !!u?.auftraege_aktiv },
  { to: '/proformas',       label: 'Proforma',               icon: 'description',    bald: false, zeigen: (u: Unternehmen | undefined) => !!u?.proforma_aktiv },
  { to: '/lieferscheine',   label: 'Lieferscheine',          icon: 'local_shipping', bald: false, zeigen: (u: Unternehmen | undefined) => !!u?.lieferschein_aktiv },
  { to: '/abschlagsrechnungen', label: 'Abschlagsrechnungen', icon: 'payments',      bald: false, zeigen: (u: Unternehmen | undefined) => !!u?.abschlagsrechnungen_aktiv },
  { to: '/rechnungen',      label: 'Rechnungen',             icon: 'receipt_long',   bald: false, zeigen: (_u: Unternehmen | undefined) => true },
  { to: '/wiederkehrend',   label: 'Wiederkehrend',          icon: 'autorenew',      bald: false, zeigen: (u: Unternehmen | undefined) => !!u?.wiederkehrend_aktiv },
]

const buchhaltungNavBase = [
  { to: '/journal',          label: 'Journal',          icon: 'menu_book' },
  { to: '/tagesabschluesse', label: 'Tagesabschlüsse',  icon: 'today' },
]

const buchhaltungNavOptional: { to: string; label: string; icon: string; zeigen: (u: Unternehmen | undefined) => boolean }[] = [
  { to: '/bank-import', label: 'Bank-Import', icon: 'account_balance', zeigen: (u) => !!u?.bank_import_aktiv },
]

import type { Unternehmen, ZMPruefung } from '../api/client'

// Issue #451: Postfach-Abruf beim Start nur einmal pro App-Sitzung
let postfachStartAbrufErledigt = false
let hellocashStartAbrufErledigt = false  // Issue #647: Kundenabgleich einmal pro App-Sitzung beim Start
let zbonStartAbrufErledigt = false       // Migration 241: Z-Bons einmal pro App-Sitzung beim Start
let mollieStartAbrufErledigt = false     // Migration 242: Mollie-Abrechnungen einmal pro App-Sitzung
let sumupStartAbrufErledigt = false      // Migration 243: SumUp-Auszahlungen einmal pro App-Sitzung

type NavKontext = { unt: Unternehmen | undefined; zm: ZMPruefung | undefined; kuReverseCharge?: boolean }
type ZeigenFn = (k: NavKontext) => boolean

const auswertungNavAlle: { to: string; label: string; icon: string; zeigen: ZeigenFn }[] = [
  { to: '/cockpit',           label: 'Cockpit',      icon: 'dashboard',       zeigen: () => true },
  { to: '/euer',              label: 'EÜR',          icon: 'bar_chart',       zeigen: () => true },
  { to: '/anlageverzeichnis', label: 'AVEÜR',         icon: 'domain',          zeigen: () => true },
  { to: '/guv',               label: 'GuV',           icon: 'trending_up',     zeigen: ({ unt }) => !!unt?.guv_aktiv },
  { to: '/kontenuebersicht',  label: 'Kontenübersicht', icon: 'view_list',     zeigen: ({ unt }) => !!unt?.kontenuebersicht_aktiv },
  { to: '/inventurliste',     label: 'Inventurliste',  icon: 'checklist',      zeigen: ({ unt }) => !!unt?.lagerführung_aktiv },
  { to: '/kontokorrent',      label: 'Kontokorrent',   icon: 'balance',        zeigen: () => true },
  { to: '/verbindlichkeiten', label: 'Verbindlichkeiten', icon: 'payments',    zeigen: () => true },
  { to: '/ustva',             label: 'UStVA',         icon: 'account_balance', zeigen: ({ unt, kuReverseCharge }) => !unt?.ist_kleinunternehmer || !!kuReverseCharge },  // Issue #459
  { to: '/jahres-ust',        label: 'Jahres-USt',    icon: 'calendar_month',  zeigen: () => true },
  { to: '/zm',                label: 'ZM',            icon: 'public',          zeigen: ({ zm }) => !!zm?.hat_ig_eintraege },
  { to: '/anlage-s',          label: 'Anlage S',      icon: 'article',         zeigen: ({ unt }) => unt?.taetigkeitsart !== 'gewerbe' },
  { to: '/anlage-g',          label: 'Anlage G',      icon: 'article',         zeigen: ({ unt }) => unt?.taetigkeitsart === 'gewerbe' || unt?.taetigkeitsart === 'gemischt' },
  { to: '/eks',               label: 'EKS',           icon: 'assignment_ind',  zeigen: ({ unt }) => !!unt?.bezieht_transferleistungen },
  { to: '/fristen',           label: 'Fristen',       icon: 'event',           zeigen: () => true },
  { to: '/exporte',           label: 'Exporte',       icon: 'upload_file',     zeigen: () => true },
]

const stammdatenNav = [
  { to: '/kunden',      label: 'Kunden',      icon: 'person' },
  { to: '/lieferanten', label: 'Lieferanten', icon: 'factory' },
  { to: '/artikel',     label: 'Artikel',     icon: 'inventory_2' },
]

const einstellungenNav = [
  { to: '/ansicht',          label: 'Ansicht',           icon: 'tune' },
  { to: '/dokumentenpakete', label: 'Dokumentenpakete', icon: 'folder_zip' },
  { to: '/konten',           label: 'Konten',            icon: 'account_balance_wallet' },
  { to: '/kategorien',       label: 'Kategorien',        icon: 'label' },
  { to: '/nummernkreise',    label: 'Nummernkreise',     icon: 'pin' },
  { to: '/ust-saetze',       label: 'Steuersätze',       icon: 'percent' },
  { to: '/mahnwesen-einstellungen', label: 'Mahnwesen',  icon: 'gavel' },
  { to: '/vorlagen',         label: 'Rechnungsvorlagen', icon: 'file_copy' },
  { to: '/unternehmen',      label: 'Unternehmen',       icon: 'business' },
]

const buchhaltungPfade   = [...buchhaltungNavBase.map(n => n.to), '/buchungsvorlagen', ...buchhaltungNavOptional.map(n => n.to)]
const auswertungAllePfade = auswertungNavAlle.map(n => n.to)
const stammdatenPfade    = stammdatenNav.map(n => n.to)
const einstellungenPfade = einstellungenNav.map(n => n.to)

function formatDatum(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

// ---------------------------------------------------------------------------
// Hilfskomponenten
// ---------------------------------------------------------------------------

function NavIcon({ name }: { name: string }) {
  return <span className="material-symbols-outlined shrink-0" style={{ fontSize: '18px', fontVariationSettings: "'FILL' 0, 'wght' 300, 'GRAD' 0, 'opsz' 20" }}>{name}</span>
}

function SectionLabel({ label }: { label: string }) {
  return (
    <p className="px-4 pt-3 pb-0.5 text-[10px] font-semibold uppercase tracking-widest text-slate-400 dark:text-slate-500 select-none">
      {label}
    </p>
  )
}

function CollapsibleSection({
  label,
  icon,
  aktiv,
  items,
  badge,
  akzent,
}: {
  label: string
  icon: string
  aktiv: boolean
  items: { to: string; label: string; icon: string; badge?: boolean }[]
  badge?: boolean
  akzent?: string
}) {
  const storageKey = `sidebar_open_${label}`

  const [offen, setOffen] = useState(() => {
    try {
      const saved = localStorage.getItem(storageKey)
      if (saved !== null) return saved === 'true'
    } catch {}
    return false
  })

  useEffect(() => {
    if (aktiv) {
      try {
        const saved = localStorage.getItem(storageKey)
        if (saved !== 'false') {
          setOffen(true)
          localStorage.setItem(storageKey, 'true')
        }
      } catch {
        setOffen(true)
      }
    }
  }, [aktiv, storageKey])

  const toggle = () => {
    setOffen(o => {
      const next = !o
      try { localStorage.setItem(storageKey, String(next)) } catch {}
      return next
    })
  }

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-3 px-3 py-2 text-sm font-medium transition-colors rounded-md ${
      isActive
        ? 'bg-indigo-50 text-indigo-600 dark:bg-indigo-950 dark:text-indigo-300'
        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-700 dark:hover:text-slate-100'
    }`

  return (
    <div className={`mt-1 mx-2 rounded-lg transition-colors ${offen ? 'bg-slate-50 dark:bg-slate-800/50' : ''} ${akzent ? `border-l-2 ${akzent}` : ''}`}>
      <button
        onClick={toggle}
        className={`w-full flex items-center justify-between px-3 py-2 text-sm font-medium transition-colors rounded-lg ${
          offen
            ? 'text-indigo-600 dark:text-indigo-400'
            : 'text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-100'
        }`}
      >
        <span className="flex items-center gap-3">
          <NavIcon name={icon} />
          <span>{label}</span>
          {badge && <span className="w-2 h-2 rounded-full bg-orange-500 inline-block" />}
        </span>
        <span className="text-xs text-slate-400 dark:text-slate-500">{offen ? '▲' : '▼'}</span>
      </button>

      {offen && (
        <div className="pb-1.5">
          {items.map(({ to, label: l, icon: ic, badge: itemBadge }) => (
            <NavLink key={to} to={to} className={navLinkClass}>
              <NavIcon name={ic} /><span className="flex-1">{l}</span>
              {itemBadge && <span className="w-2 h-2 rounded-full bg-orange-500 shrink-0" />}
            </NavLink>
          ))}
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// AppLayout
// ---------------------------------------------------------------------------

const AKZENT_FARBEN = {
  fakturierung: 'border-blue-500 dark:border-blue-400',
  buchhaltung:  'border-violet-500 dark:border-violet-400',
  auswertung:   'border-teal-500 dark:border-teal-400',
  stammdaten:   'border-fuchsia-500 dark:border-fuchsia-400',
  einstellungen: 'border-slate-400 dark:border-slate-500',
}

export function AppLayout() {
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

  const { einstellungen } = useAnsicht()
  const qc = useQueryClient()
  const [bannerDismissed, setBannerDismissed] = useState(false)
  const [mobileNavOpen, setMobileNavOpen] = useState(false)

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

  // Issue #647: neue Kunden aus helloCash beim Start und dann im eingestellten Takt abholen.
  // Ergebnis (offene Fälle) teilt sich die Kundenliste über HELLOCASH_KUNDEN_KEY (Zahl am Knopf).
  // Stufe 2 (Migration 238): im selben Takt Artikel, Dienstleistungen und Bestand abgleichen.
  const hellocashIntervall = unt?.hellocash_aktiv ? (unt.hellocash_kunden_intervall ?? 0) : 0
  const hellocashArtikel = !!(unt?.hellocash_aktiv && unt.hellocash_artikel_abgleich)
  useEffect(() => {
    if (hellocashIntervall <= 0) return
    // Hintergrund (Start und Takt): Listen plus je Lauf eine Etappe Einzelabfragen (Zusatzfelder,
    // Artikeldetails) – bei tausenden Einträgen wären alle auf einmal Minuten
    const abholen = () => {
      helloCashKundenAbgleich(true)
        .then((erg) => {
          qcPostfach.setQueryData(HELLOCASH_KUNDEN_KEY, erg)
          if (erg.angelegt.length || erg.geaendert.length) qcPostfach.invalidateQueries({ queryKey: ['kunden'] })
        })
        .catch((e) => console.warn('[RechnungsFee] helloCash-Kunden im Hintergrund fehlgeschlagen:', e))
      if (hellocashArtikel) {
        helloCashArtikelAbgleich(true)
          .then((erg) => {
            qcPostfach.setQueryData(HELLOCASH_ARTIKEL_KEY, erg)
            if (erg.angelegt.length || erg.bestand.length) qcPostfach.invalidateQueries({ queryKey: ['artikel'] })
          })
          .catch((e) => console.warn('[RechnungsFee] helloCash-Artikel im Hintergrund fehlgeschlagen:', e))
      }
    }
    if (!hellocashStartAbrufErledigt) {
      hellocashStartAbrufErledigt = true
      abholen()
    }
    const id = window.setInterval(() => abholen(), hellocashIntervall * 60 * 1000)
    return () => window.clearInterval(id)
  }, [hellocashIntervall, hellocashArtikel]) // eslint-disable-line react-hooks/exhaustive-deps

  // Migration 241: Z-Bons aus helloCash buchen – immer beim Start (z. B. Z-Bon um 23 Uhr, gebucht am
  // nächsten Morgen), dazu je nach Einstellung im Takt (manueller Z-Bon, Gastronomie) oder täglich zu
  // einer festen Uhrzeit. Jeder Z-Bon wird höchstens einmal gebucht, ein Lauf mehr schadet nicht.
  const zbonAktiv = !!(unt?.hellocash_aktiv && unt.hellocash_zbon_ab)
  const zbonAbruf = unt?.hellocash_zbon_abruf ?? 'start'
  const zbonUhrzeit = unt?.hellocash_zbon_uhrzeit ?? '23:30'
  useEffect(() => {
    if (!zbonAktiv) return
    const holen = () => {
      helloCashZbonAbgleich()
        .then((erg) => {
          qcPostfach.setQueryData(HELLOCASH_ZBON_KEY, erg)
          if (erg.gebucht.length) qcPostfach.invalidateQueries({ queryKey: ['journal'] })
        })
        .catch((e) => console.warn('[RechnungsFee] helloCash-Z-Bons im Hintergrund fehlgeschlagen:', e))
    }
    if (!zbonStartAbrufErledigt) {
      zbonStartAbrufErledigt = true
      holen()
    }
    if (zbonAbruf === 'uhrzeit') {
      const jetzt = () => {
        const d = new Date()
        return { tag: d.toDateString(), zeit: `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}` }
      }
      // ist die Uhrzeit heute schon vorbei, hat der Abruf beim Start den Tag erledigt
      let erledigt = jetzt().zeit >= zbonUhrzeit ? jetzt().tag : ''
      const id = window.setInterval(() => {
        const { tag, zeit } = jetzt()
        if (zeit >= zbonUhrzeit && erledigt !== tag) {
          erledigt = tag
          holen()
        }
      }, 60 * 1000)
      return () => window.clearInterval(id)
    }
    const minuten = parseInt(zbonAbruf) || 0
    if (minuten <= 0) return
    const id = window.setInterval(holen, minuten * 60 * 1000)
    return () => window.clearInterval(id)
  }, [zbonAktiv, zbonAbruf, zbonUhrzeit]) // eslint-disable-line react-hooks/exhaustive-deps

  // Migration 242: Mollie-Abrechnungen einmal je Sitzung beim Start buchen (wenige im Monat) – nur,
  // wenn Mollie beim ersten Laden der Stammdaten schon eingerichtet war. Nach dem ersten Speichern
  // in den Einstellungen bucht nur der Knopf „Abrechnungen jetzt buchen“ (nicht still im Hintergrund).
  const mollieBereit = !!(unt?.mollie_aktiv && unt.mollie_token_gesetzt && unt.mollie_ab && unt.mollie_konto_id)
  useEffect(() => {
    if (!unt || mollieStartAbrufErledigt) return
    mollieStartAbrufErledigt = true
    if (!mollieBereit) return
    mollieAbgleich()
      .then((erg) => {
        qcPostfach.setQueryData(MOLLIE_KEY, erg)
        if (erg.gebucht.length) qcPostfach.invalidateQueries({ queryKey: ['journal'] })
      })
      .catch((e) => console.warn('[RechnungsFee] Mollie-Abrechnungen im Hintergrund fehlgeschlagen:', e))
  }, [unt, mollieBereit]) // eslint-disable-line react-hooks/exhaustive-deps

  // Migration 243: SumUp-Auszahlungen wie Mollie – nur beim App-Start, wenn schon eingerichtet
  const sumupBereit = !!(unt?.sumup_aktiv && unt.sumup_token_gesetzt && unt.sumup_ab && unt.sumup_konto_id)
  useEffect(() => {
    if (!unt || sumupStartAbrufErledigt) return
    sumupStartAbrufErledigt = true
    if (!sumupBereit) return
    sumupAbgleich()
      .then((erg) => {
        qcPostfach.setQueryData(SUMUP_KEY, erg)
        if (erg.gebucht.length) qcPostfach.invalidateQueries({ queryKey: ['journal'] })
      })
      .catch((e) => console.warn('[RechnungsFee] SumUp-Auszahlungen im Hintergrund fehlgeschlagen:', e))
  }, [unt, sumupBereit]) // eslint-disable-line react-hooks/exhaustive-deps

  // Nur relevant/sichtbar sobald mehr als ein Profil existiert - bei genau einem Profil
  // (der Normalfall) wäre die Anzeige nur Rauschen, siehe Profile.md.
  const { data: profilListe } = useQuery({
    queryKey: ['profile'],
    queryFn: getProfile,
    staleTime: 1000 * 60 * 5,
  })
  const aktivesProfil = profilListe?.profile.find((p) => p.aktiv)?.name
  const mehrereProfile = (profilListe?.profile.length ?? 0) > 1

  const { data: zmPruefung } = useQuery({
    queryKey: ['zm-pruefen'],
    queryFn: pruefZM,
    staleTime: 1000 * 60 * 10,
    enabled: !unt?.ist_kleinunternehmer,
  })

  const { data: mahnwesenEinst } = useQuery({
    queryKey: ['mahnwesen-einstellungen'],
    queryFn: getMahnwesenEinstellungen,
    staleTime: 1000 * 60 * 5,
  })

  const untDef = unt ?? undefined
  // Issue #459: Kleinunternehmer mit §13b/ig. Erwerb müssen dafür eine UStVA abgeben
  const { data: kuPruefung } = useQuery({
    queryKey: ['ustva-ku-pruefen'],
    queryFn: pruefKleinunternehmerUStVA,
    staleTime: 1000 * 60 * 10,
    enabled: !!unt?.ist_kleinunternehmer,
  })
  const navKontext: NavKontext = { unt: untDef, zm: zmPruefung, kuReverseCharge: kuPruefung?.hat_reverse_charge }
  const auswertungNav = auswertungNavAlle.filter(n => n.zeigen(navKontext))
  const fakturierungNav = [
    ...fakturierungAlleItems.filter(n => n.zeigen(untDef)),
    // Eigene Tabelle (mahnwesen_einstellungen), nicht Teil von Unternehmen - daher hier
    // separat angehängt statt über die zeigen(u: Unternehmen)-Signatur oben.
    ...(mahnwesenEinst?.aktiv ? [{ to: '/mahnwesen', label: 'Mahnwesen', icon: 'gavel', bald: false }] : []),
  ]
  const buchhaltungNav = [
    ...buchhaltungNavBase,
    ...(untDef?.buchungsvorlagen_aktiv ? [{ to: '/buchungsvorlagen', label: 'Buchungsvorlagen', icon: 'repeat' }] : []),
    ...buchhaltungNavOptional.filter(n => n.zeigen(untDef)),
  ]

  const { data: faelligeBuchungen = [] } = useQuery({
    queryKey: ['buchungsvorlagen-faellig'],
    queryFn: getFaelligeBuchungsvorlagen,
    enabled: !!untDef?.buchungsvorlagen_aktiv,
    refetchInterval: 5 * 60 * 1000,
  })
  const faelligBadge = faelligeBuchungen.length > 0

  const zeigeBanner = fehltGestern?.fehlt === true && !bannerDismissed

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-3 mx-2 px-3 py-2 text-sm font-medium transition-colors rounded-md ${
      isActive
        ? 'bg-indigo-50 text-indigo-600 dark:bg-indigo-950 dark:text-indigo-300'
        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-700 dark:hover:text-slate-100'
    }`

  const buchhaltungAktiv  = buchhaltungPfade.some(p => location.pathname.startsWith(p))
  const auswertungAktiv   = auswertungAllePfade.some(p => location.pathname.startsWith(p))
  const stammdatenAktiv   = stammdatenPfade.some(p => location.pathname.startsWith(p))
  const einstellungenAktiv = einstellungenPfade.some(p => location.pathname.startsWith(p))

  return (
    <div
      className="flex h-screen bg-slate-50 dark:bg-slate-900 overflow-hidden"
      onContextMenu={(e) => {
        const t = e.target as HTMLElement
        const hasSelection = (window.getSelection()?.toString().length ?? 0) > 0
        if (!hasSelection && !t.closest('input, textarea, select, [contenteditable]')) e.preventDefault()
      }}
    >
      {/* Sidebar */}
      {mobileNavOpen && <button aria-label="Navigation schließen" className="fixed inset-0 z-40 bg-black/40 md:hidden" onClick={() => setMobileNavOpen(false)} />}
      <aside id="app-navigation" className={`${mobileNavOpen ? 'flex' : 'hidden'} fixed inset-y-0 left-0 z-50 w-64 bg-white dark:bg-slate-900 border-r border-slate-200 dark:border-slate-700 flex-col shrink-0 md:static md:flex md:w-56`}>
        <div className="p-4 border-b border-slate-200 dark:border-slate-700 flex items-center gap-2">
          <img src="/logo.svg" alt="RechnungsFee" className="w-8 h-8 flex-shrink-0" />
          <div className="min-w-0">
            <h1 className="font-bold text-lg leading-tight"><span className="text-slate-800 dark:text-white">Rechnungs</span><span className="text-[#4F46E5]">Fee</span></h1>
            <p className="text-xs text-slate-400 dark:text-slate-500 leading-tight">v{__APP_VERSION__}</p>
            {mehrereProfile && aktivesProfil && (
              <NavLink
                to="/profile"
                className="block text-[10px] font-medium text-[#4F46E5] dark:text-indigo-400 leading-tight truncate hover:underline"
                title={`Aktives Profil: ${aktivesProfil}`}
              >
                {aktivesProfil}
              </NavLink>
            )}
          </div>
        </div>

        <button className="md:hidden absolute top-3 right-3 rounded p-2 text-slate-600" aria-label="Navigation schließen" onClick={() => setMobileNavOpen(false)}>✕</button>
        <nav className="flex-1 py-2 overflow-y-auto overflow-x-hidden">

          {/* Dashboard */}
          <NavLink to="/" end className={navLinkClass}>
            <NavIcon name="home" /><span>Dashboard</span>
          </NavLink>

          {/* Fakturierung – immer sichtbar */}
          <div className={`mx-2 rounded-lg ${einstellungen.menueFarben ? `border-l-2 ${AKZENT_FARBEN.fakturierung}` : ''}`}>
            <SectionLabel label="Fakturierung" />
            {fakturierungNav.map(({ to, label, icon, bald }) =>
              bald ? (
                <div key={to} className="flex items-center gap-3 px-3 py-2 text-sm text-slate-300 dark:text-slate-600 cursor-not-allowed select-none rounded-md">
                  <span className="opacity-40"><NavIcon name={icon} /></span>
                  <span>{label}</span>
                  <span className="ml-auto text-[10px] bg-slate-100 dark:bg-slate-800 text-slate-400 dark:text-slate-500 rounded px-1.5 py-0.5">bald</span>
                </div>
              ) : (
                <NavLink key={to} to={to} className={({ isActive }) =>
                  `flex items-center gap-3 px-3 py-2 text-sm font-medium transition-colors rounded-md ${
                    isActive
                      ? 'bg-indigo-50 text-indigo-600 dark:bg-indigo-950 dark:text-indigo-300'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-700 dark:hover:text-slate-100'
                  }`
                }>
                  <NavIcon name={icon} /><span>{label}</span>
                </NavLink>
              )
            )}
          </div>

          {/* Buchhaltung */}
          <CollapsibleSection
            label="Buchhaltung"
            icon="menu_book"
            aktiv={buchhaltungAktiv}
            badge={faelligBadge}
            akzent={einstellungen.menueFarben ? AKZENT_FARBEN.buchhaltung : undefined}
            items={buchhaltungNav.map(n => ({
              ...n,
              badge: n.to === '/buchungsvorlagen' && faelligBadge,
            }))}
          />

          {/* Auswertung */}
          <CollapsibleSection
            label="Auswertung"
            icon="trending_up"
            aktiv={auswertungAktiv}
            akzent={einstellungen.menueFarben ? AKZENT_FARBEN.auswertung : undefined}
            items={auswertungNav}
          />

          {/* Stammdaten */}
          <CollapsibleSection
            label="Stammdaten"
            icon="contacts"
            aktiv={stammdatenAktiv}
            akzent={einstellungen.menueFarben ? AKZENT_FARBEN.stammdaten : undefined}
            items={stammdatenNav}
          />

          {/* Einstellungen */}
          <CollapsibleSection
            label="Einstellungen"
            icon="settings"
            aktiv={einstellungenAktiv}
            akzent={einstellungen.menueFarben ? AKZENT_FARBEN.einstellungen : undefined}
            items={einstellungenNav}
          />

          {/* Trennlinie */}
          <div className="border-t border-slate-100 dark:border-slate-800 mt-3 mb-1" />

          {untDef?.datenmigration_aktiv && (
            <NavLink to="/datenmigration" className={navLinkClass}>
              <NavIcon name="upload_file" /><span>Datenübernahme</span>
            </NavLink>
          )}
          {(untDef?.profilmanager_aktiv || mehrereProfile) && (
            <NavLink to="/profile" className={navLinkClass}>
              <NavIcon name="switch_account" /><span>Profile</span>
            </NavLink>
          )}
          <NavLink to="/backup" className={navLinkClass}>
            <NavIcon name="save" /><span>Backup</span>
          </NavLink>
          <NavLink to="/info" className={navLinkClass}>
            <NavIcon name="info" /><span>Info & Updates</span>
          </NavLink>
          <NavLink to="/spenden" className={navLinkClass}>
            <NavIcon name="volunteer_activism" /><span>Spenden</span>
          </NavLink>
          <button
            onClick={() => openUrl('https://community.rechnungsfee.app')}
            className="flex items-center gap-3 mx-2 px-3 py-2 text-sm font-medium transition-colors rounded-md text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-700 dark:hover:text-slate-100 w-full text-left"
          >
            <NavIcon name="forum" /><span>Community</span>
            <span className="material-symbols-outlined shrink-0 ml-auto text-slate-400 dark:text-slate-500" style={{ fontSize: '16px' }}>open_in_new</span>
          </button>
          <button
            onClick={() => openUrl('https://rechnungsfee.app/handbuch')}
            className="flex items-center gap-3 mx-2 px-3 py-2 text-sm font-medium transition-colors rounded-md text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-700 dark:hover:text-slate-100 w-full text-left"
          >
            <NavIcon name="help" /><span>Handbuch</span>
            <span className="material-symbols-outlined shrink-0 ml-auto text-slate-400 dark:text-slate-500" style={{ fontSize: '16px' }}>open_in_new</span>
          </button>

        </nav>
      </aside>

      {/* Hauptinhalt */}
      <main ref={mainRef} className="flex-1 min-w-0 overflow-auto flex flex-col">
        <div className="md:hidden flex items-center gap-3 border-b border-slate-200 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900">
          <button type="button" aria-label="Navigation öffnen" aria-controls="app-navigation" aria-expanded={mobileNavOpen} onClick={() => setMobileNavOpen(true)} className="rounded-md border border-slate-300 px-3 py-2 text-sm dark:border-slate-600">☰ Menü</button>
          <span className="text-sm font-semibold">RechnungsFee</span>
        </div>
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
                <button
                  onClick={installUpdate}
                  className={`text-sm font-medium rounded-md px-3 py-1 transition-colors shrink-0 border ${
                    updateError
                      ? 'text-red-700 bg-red-100 hover:bg-red-200 border-red-300 dark:text-red-300 dark:bg-red-900 dark:hover:bg-red-800 dark:border-red-700'
                      : 'text-green-700 bg-green-100 hover:bg-green-200 border-green-300 dark:text-green-300 dark:bg-green-900 dark:hover:bg-green-800 dark:border-green-700'
                  }`}
                >
                  {updateError ? 'Erneut versuchen' : 'Jetzt installieren'}
                </button>
              )
            )}
            {!readyToRestart && (
              <button
                onClick={() => setUpdateDismissed(true)}
                className={`text-lg leading-none px-1 shrink-0 ${updateError ? 'text-red-400 hover:text-red-600 dark:text-red-500 dark:hover:text-red-300' : 'text-green-500 hover:text-green-700 dark:text-green-400 dark:hover:text-green-200'}`}
                title="Schließen"
              >
                ×
              </button>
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
            <button
              onClick={() => navigate('/wiederkehrend')}
              className="text-sm font-medium text-blue-700 bg-blue-100 hover:bg-blue-200 border border-blue-300 rounded-md px-3 py-1 transition-colors shrink-0 dark:text-blue-300 dark:bg-blue-900 dark:hover:bg-blue-800 dark:border-blue-700"
            >
              Vorlagen
            </button>
            <button
              onClick={() => setWiederErgebnisse([])}
              className="text-blue-500 hover:text-blue-700 dark:text-blue-400 dark:hover:text-blue-200 text-lg leading-none px-1 shrink-0"
              title="Schließen"
            >
              ×
            </button>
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
            <button
              onClick={() => setAbschlussDialog(fehltGestern.datum)}
              className="text-sm font-medium text-amber-700 bg-amber-100 hover:bg-amber-200 border border-amber-300 rounded-md px-3 py-1 transition-colors shrink-0 dark:text-amber-300 dark:bg-amber-900 dark:hover:bg-amber-800 dark:border-amber-700"
            >
              Jetzt durchführen
            </button>
            <button
              onClick={() => setBannerDismissed(true)}
              className="text-amber-500 hover:text-amber-700 dark:text-amber-400 dark:hover:text-amber-200 text-lg leading-none px-1 shrink-0"
              title="Schließen"
            >
              ×
            </button>
          </div>
        )}

        <div className="flex-1 min-h-0 flex">
          <div ref={inhaltRef} className="flex-1 overflow-y-auto h-full">
            <Outlet />
          </div>
        </div>
      </main>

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
    </div>
  )
}
