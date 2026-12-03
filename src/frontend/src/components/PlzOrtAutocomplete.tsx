import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { sucheOrte, openPlzZusatz, type OpenPlzOrt } from '../utils/openplz'

interface Props {
  plz: string
  ort: string
  onPlzChange: (v: string) => void
  onOrtChange: (v: string) => void
  /** Auswahl eines Vorschlags: setzt PLZ und Ort gemeinsam. */
  onUebernehmen: (plz: string, ort: string) => void
  plzClassName?: string
  ortClassName?: string
  plzPlaceholder?: string
  ortPlaceholder?: string
  /** Rasterzelle der Vorschlagsliste im umgebenden grid-cols-3 des Adressblocks. */
  dropdownClassName?: string
  /** OpenPLZ kennt nur deutsche Orte - bei anderem Land keine Abfrage. */
  verfuegbar?: boolean
}

type Feld = 'plz' | 'ort'

/**
 * Autocomplete für PLZ und Ort über die OpenPLZ API (openplzapi.org).
 * Rendert zwei lose Inputs (kein Wrapper-Element), damit das Zellenraster des Adressblocks
 * (grid-cols-3, PLZ = 1 Spalte, Ort = 2 Spalten) unverändert bleibt. Die Vorschlagsliste ist
 * bewusst KEIN Overlay, sondern eine eigene Rasterzelle unter der Adresszeile: sie schiebt die
 * folgenden Felder nach unten, statt sie zu verdecken.
 */
export function PlzOrtAutocomplete({
  plz,
  ort,
  onPlzChange,
  onOrtChange,
  onUebernehmen,
  plzClassName,
  ortClassName,
  plzPlaceholder = 'PLZ',
  ortPlaceholder = 'Ort',
  dropdownClassName = 'col-span-3',
  verfuegbar = true,
}: Props) {
  const [aktiv, setAktiv] = useState<Feld | null>(null)
  const [offen, setOffen] = useState(false)
  const [highlightIdx, setHighlightIdx] = useState(0)
  const [suchtext, setSuchtext] = useState('')
  const plzRef = useRef<HTMLInputElement>(null)
  const ortRef = useRef<HTMLInputElement>(null)
  const dropdownRef = useRef<HTMLDivElement>(null)

  const query = aktiv === 'plz' ? plz : aktiv === 'ort' ? ort : ''

  // Tippen entprellen, damit nicht jeder Tastendruck eine Anfrage an den Fremdanbieter auslöst.
  useEffect(() => {
    if (!aktiv) return
    const t = setTimeout(() => setSuchtext(query.trim()), 250)
    return () => clearTimeout(t)
  }, [query, aktiv])

  const { data: treffer, isFetching } = useQuery({
    queryKey: ['openplz', aktiv, suchtext],
    queryFn: () => sucheOrte(suchtext, aktiv as Feld),
    enabled: verfuegbar && !!aktiv && offen && suchtext.length >= 2,
    staleTime: 1000 * 60 * 10,
    retry: false,
  })

  // Außerhalb-Klick schließt die Liste.
  useEffect(() => {
    function handleClick(e: MouseEvent) {
      if (
        plzRef.current?.contains(e.target as Node) ||
        ortRef.current?.contains(e.target as Node) ||
        dropdownRef.current?.contains(e.target as Node)
      ) return
      setOffen(false)
    }
    document.addEventListener('mousedown', handleClick)
    return () => document.removeEventListener('mousedown', handleClick)
  }, [])

  function oeffne(feld: Feld) {
    setAktiv(feld)
    setOffen(true)
    setHighlightIdx(0)
  }

  function waehle(eintrag: OpenPlzOrt) {
    onUebernehmen(eintrag.postalCode, eintrag.name)
    setOffen(false)
    setAktiv(null)
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (!offen || !treffer?.length) {
      if (e.key === 'ArrowDown') {
        setOffen(true)
        e.preventDefault()
      }
      return
    }
    if (e.key === 'ArrowDown') {
      setHighlightIdx((i) => Math.min(i + 1, treffer.length - 1))
      e.preventDefault()
    } else if (e.key === 'ArrowUp') {
      setHighlightIdx((i) => Math.max(i - 1, 0))
      e.preventDefault()
    } else if (e.key === 'Enter') {
      if (treffer[highlightIdx]) waehle(treffer[highlightIdx])
      e.preventDefault()
    } else if (e.key === 'Escape') {
      setOffen(false)
    }
  }

  const zeigeDropdown = offen && !!aktiv && suchtext.length >= 2

  return (
    <>
      <input
        ref={plzRef}
        type="text"
        inputMode="numeric"
        autoComplete="off"
        value={plz}
        onChange={(e) => { onPlzChange(e.target.value); oeffne('plz') }}
        onFocus={() => oeffne('plz')}
        onBlur={() => setTimeout(() => setOffen(false), 150)}
        onKeyDown={handleKeyDown}
        placeholder={plzPlaceholder}
        className={plzClassName}
      />
      <input
        ref={ortRef}
        type="text"
        autoComplete="off"
        value={ort}
        onChange={(e) => { onOrtChange(e.target.value); oeffne('ort') }}
        onFocus={() => oeffne('ort')}
        onBlur={() => setTimeout(() => setOffen(false), 150)}
        onKeyDown={handleKeyDown}
        placeholder={ortPlaceholder}
        className={ortClassName}
      />
      {zeigeDropdown && (
        <div
          ref={dropdownRef}
          className={`${dropdownClassName} border border-slate-200 dark:border-slate-700 rounded-lg shadow-sm max-h-56 overflow-y-auto bg-white dark:bg-slate-800`}
        >
          {treffer?.length ? (
            treffer.map((eintrag, idx) => (
              <button
                key={`${eintrag.postalCode}-${eintrag.name}-${eintrag.municipality?.key ?? ''}`}
                type="button"
                onMouseDown={(e) => { e.preventDefault(); waehle(eintrag) }}
                onMouseEnter={() => setHighlightIdx(idx)}
                className={`w-full text-left px-3 py-2 text-xs border-b border-slate-100 dark:border-slate-700 last:border-0 transition-colors ${
                  idx === highlightIdx
                    ? 'bg-blue-50 dark:bg-blue-950'
                    : 'hover:bg-slate-50 dark:hover:bg-slate-700'
                }`}
              >
                <div className="flex items-baseline gap-2">
                  <span className="font-medium tabular-nums text-slate-800 dark:text-slate-100">{eintrag.postalCode}</span>
                  <span className="text-slate-700 dark:text-slate-200">{eintrag.name}</span>
                </div>
                <div className="text-slate-400 dark:text-slate-500">{openPlzZusatz(eintrag)}</div>
              </button>
            ))
          ) : isFetching ? (
            <div className="px-3 py-2.5 text-xs text-slate-400 dark:text-slate-500 italic">Suche…</div>
          ) : (
            <div className="px-3 py-2.5 text-xs text-slate-400 dark:text-slate-500 italic">Keine Treffer</div>
          )}
        </div>
      )}
    </>
  )
}
