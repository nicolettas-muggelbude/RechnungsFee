import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  sucheOrte, sucheStrassen, ladeStrassenZurPlz, openPlzZusatz, strasseZusatz,
  pruefeOrtZurPlz, pruefeStrasseZurPlz, openPlzLand,
  type OpenPlzOrt, type OpenPlzStrasse,
} from '../utils/openplz'

interface Props {
  strasse: string
  hausnummer: string
  plz: string
  ort: string
  onStrasseChange: (v: string) => void
  onHausnummerChange: (v: string) => void
  onPlzChange: (v: string) => void
  onOrtChange: (v: string) => void
  /** Auswahl eines Ortsvorschlags: setzt PLZ und Ort gemeinsam. */
  onUebernehmen: (plz: string, ort: string) => void
  /** Ländercode (DE/AT/CH/LI) - bestimmt API-Pfad und PLZ-Länge. */
  land?: string
  /** Checkbox im Formular: ohne Häkchen keine Abfrage an den Fremdanbieter. */
  vorschlaegeAktiv?: boolean
  strasseClassName?: string
  hausnummerClassName?: string
  plzClassName?: string
  ortClassName?: string
  strassePlaceholder?: string
  hausnummerPlaceholder?: string
  plzPlaceholder?: string
  ortPlaceholder?: string
  /** Rasterzelle der Vorschlagsliste im umgebenden grid-cols-3 des Adressblocks. */
  dropdownClassName?: string
}

type Feld = 'strasse' | 'plz' | 'ort'

/**
 * Autocomplete für Straße, PLZ und Ort über die OpenPLZ API (openplzapi.org).
 * Rendert die vier Adressfelder als lose Inputs (kein Wrapper-Element), damit das Zellenraster
 * des Adressblocks (grid-cols-3, Straße = 2 Spalten, Nr. = 1, PLZ = 1, Ort = 2) unverändert
 * bleibt. Die Vorschlagsliste ist bewusst KEIN Overlay, sondern eine eigene Rasterzelle unter
 * der Adresszeile: sie schiebt die folgenden Felder nach unten, statt sie zu verdecken.
 *
 * Unterstützt die vier Länder der API (DE, AT, CH, LI) mit jeweils eigenem Pfad und eigener
 * PLZ-Länge. Straßenvorschläge brauchen die PLZ - die Streets-Ressource antwortet ohne PLZ mit
 * 400 bzw. bundesweit -, deshalb wird sie erst ab vollständiger PLZ abgefragt.
 */
export function PlzOrtAutocomplete({
  strasse,
  hausnummer,
  plz,
  ort,
  onStrasseChange,
  onHausnummerChange,
  onPlzChange,
  onOrtChange,
  onUebernehmen,
  land,
  vorschlaegeAktiv = false,
  strasseClassName,
  hausnummerClassName,
  plzClassName,
  ortClassName,
  strassePlaceholder = 'Straße',
  hausnummerPlaceholder = 'Nr.',
  plzPlaceholder = 'PLZ',
  ortPlaceholder = 'Ort',
  dropdownClassName = 'col-span-3',
}: Props) {
  const [aktiv, setAktiv] = useState<Feld | null>(null)
  const [offen, setOffen] = useState(false)
  const [highlightIdx, setHighlightIdx] = useState(0)
  const [suchtext, setSuchtext] = useState('')
  const strasseRef = useRef<HTMLInputElement>(null)
  const plzRef = useRef<HTMLInputElement>(null)
  const ortRef = useRef<HTMLInputElement>(null)
  const dropdownRef = useRef<HTMLDivElement>(null)

  const landKonfig = openPlzLand(land)
  const verfuegbar = !!landKonfig && vorschlaegeAktiv
  const plzLaenge = landKonfig?.plzLaenge ?? 5
  const pfad = landKonfig?.pfad ?? 'de'

  const query = aktiv === 'strasse' ? strasse : aktiv === 'plz' ? plz : aktiv === 'ort' ? ort : ''
  const plzVollstaendig = plz.trim().length >= plzLaenge

  // Tippen entprellen, damit nicht jeder Tastendruck eine Anfrage an den Fremdanbieter auslöst.
  useEffect(() => {
    if (!aktiv) return
    const t = setTimeout(() => setSuchtext(query.trim()), 250)
    return () => clearTimeout(t)
  }, [query, aktiv])

  const orteAktiv = aktiv === 'plz' || aktiv === 'ort'
  const { data: orte, isFetching: orteLaden } = useQuery({
    queryKey: ['openplz-orte', pfad, aktiv, suchtext],
    queryFn: () => sucheOrte(suchtext, aktiv === 'plz' ? 'plz' : 'ort', landKonfig!),
    enabled: verfuegbar && orteAktiv && offen && suchtext.length >= 2,
    staleTime: 1000 * 60 * 10,
    retry: false,
  })

  const { data: strassen, isFetching: strassenLaden } = useQuery({
    queryKey: ['openplz-strassen', pfad, plz.trim(), suchtext],
    queryFn: () => sucheStrassen(plz.trim(), suchtext, landKonfig!),
    enabled: verfuegbar && aktiv === 'strasse' && offen && plzVollstaendig && suchtext.length >= 2,
    staleTime: 1000 * 60 * 10,
    retry: false,
  })

  // Widerspruchsprüfung: passt der Ort zu den Orten dieser PLZ? Schon ab einem Ortszeichen,
  // damit auch "K" zu "Konstanz" als unvollständig auffällt.
  const plzExakt = new RegExp(`^\\d{${plzLaenge}}$`).test(plz.trim())
  const ortPruefbar = verfuegbar && plzExakt && ort.trim().length >= 1
  const { data: orteZurPlz } = useQuery({
    queryKey: ['openplz-plz-orte', pfad, plz.trim()],
    queryFn: () => sucheOrte(plz.trim(), 'plz', landKonfig!),
    enabled: ortPruefbar,
    staleTime: 1000 * 60 * 10,
    retry: false,
  })
  const ortStatus = ortPruefbar && orteZurPlz?.length ? pruefeOrtZurPlz(orteZurPlz, ort) : 'ok'
  const alleOrte = orteZurPlz?.length ? [...new Set(orteZurPlz.map((eintrag) => eintrag.name))] : []
  const plzOrte = alleOrte.length > 3
    ? `${alleOrte.slice(0, 3).join(', ')} u. a.`
    : alleOrte.join(', ')
  const widerspruch = ortStatus === 'widerspruch'
    ? `Zur PLZ ${plz.trim()} gehört ${plzOrte} – bitte PLZ oder Ort prüfen.`
    : null
  const ortUnvollstaendig = ortStatus === 'unvollstaendig'
    ? `Ort unvollständig – zur PLZ ${plz.trim()} gehört ${plzOrte}.`
    : null

  // Unvollständige Eingaben ebenfalls markieren: PLZ mit zu wenigen Ziffern und fehlender Ort
  // bei vollständiger PLZ. Ein ganz leeres Feld bleibt unmarkiert, solange nichts eingegeben ist.
  const plzUnvollstaendig = verfuegbar && plz.trim().length > 0 && !plzExakt
  const ortFehlt = verfuegbar && plzExakt && ort.trim().length === 0

  // Straßenprüfung: alle Straßen der PLZ laden (gecacht) und lokal vergleichen, damit auch
  // "Alfred-Wachtel-Straße" gegen "Alfred-Wachtel-Str." der API passt.
  const strassePruefbar = verfuegbar && plzExakt && strasse.trim().length >= 1
  const { data: strassenZurPlz } = useQuery({
    queryKey: ['openplz-plz-strassen', pfad, plz.trim()],
    queryFn: () => ladeStrassenZurPlz(plz.trim(), landKonfig!),
    enabled: strassePruefbar,
    staleTime: 1000 * 60 * 10,
    retry: false,
  })
  const strasseStatus = strassePruefbar && strassenZurPlz?.length
    ? pruefeStrasseZurPlz(strassenZurPlz, strasse)
    : 'ok'
  const strasseWiderspruch = strasseStatus === 'widerspruch'
    ? `Diese Straße gibt es in ${plz.trim()} nicht – bitte PLZ oder Straße prüfen.`
    : null
  const strasseUnvollstaendig = strasseStatus === 'unvollstaendig'
    ? 'Straße unvollständig – bitte aus den Vorschlägen wählen.'
    : null

  const hinweis = widerspruch
    ?? ortUnvollstaendig
    ?? strasseWiderspruch
    ?? strasseUnvollstaendig
    ?? (plzUnvollstaendig ? `PLZ unvollständig – ${plzLaenge} Ziffern erwartet.` : null)
    ?? (ortFehlt ? `Ort fehlt zur PLZ ${plz.trim()}.` : null)

  // Außerhalb-Klick schließt die Liste.
  useEffect(() => {
    function handleClick(e: MouseEvent) {
      if (
        strasseRef.current?.contains(e.target as Node) ||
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
    if (!verfuegbar) return
    setAktiv(feld)
    setOffen(true)
    setHighlightIdx(0)
  }

  function waehleOrt(eintrag: OpenPlzOrt) {
    onUebernehmen(eintrag.postalCode, eintrag.name)
    setOffen(false)
    setAktiv(null)
  }

  function waehleStrasse(eintrag: OpenPlzStrasse) {
    onStrasseChange(eintrag.name)
    setOffen(false)
    setAktiv(null)
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    const anzahl = aktiv === 'strasse' ? strassen?.length ?? 0 : orte?.length ?? 0
    if (!offen || anzahl === 0) {
      if (e.key === 'ArrowDown') {
        setOffen(true)
        e.preventDefault()
      }
      return
    }
    if (e.key === 'ArrowDown') {
      setHighlightIdx((i) => Math.min(i + 1, anzahl - 1))
      e.preventDefault()
    } else if (e.key === 'ArrowUp') {
      setHighlightIdx((i) => Math.max(i - 1, 0))
      e.preventDefault()
    } else if (e.key === 'Enter') {
      if (aktiv === 'strasse') {
        if (strassen?.[highlightIdx]) waehleStrasse(strassen[highlightIdx])
      } else if (orte?.[highlightIdx]) {
        waehleOrt(orte[highlightIdx])
      }
      e.preventDefault()
    } else if (e.key === 'Escape') {
      setOffen(false)
    }
  }

  const zeigeDropdown = verfuegbar && offen && !!aktiv && (
    aktiv === 'strasse' ? plzVollstaendig && suchtext.length >= 2 : suchtext.length >= 2
  )
  const zeigePlzHinweis = verfuegbar && offen && aktiv === 'strasse' && !plzVollstaendig
  const trefferAnzahl = aktiv === 'strasse' ? strassen?.length ?? 0 : orte?.length ?? 0
  const laedt = aktiv === 'strasse' ? strassenLaden : orteLaden

  return (
    <>
      <input
        ref={strasseRef}
        type="text"
        autoComplete="off"
        value={strasse}
        onChange={(e) => { onStrasseChange(e.target.value); oeffne('strasse') }}
        onFocus={() => oeffne('strasse')}
        onBlur={() => setTimeout(() => setOffen(false), 150)}
        onKeyDown={handleKeyDown}
        placeholder={strassePlaceholder}
        className={`${strasseClassName ?? ''} ${strasseWiderspruch || strasseUnvollstaendig ? 'ring-2 ring-amber-400 dark:ring-amber-500' : ''}`}
      />
      <input
        type="text"
        autoComplete="off"
        value={hausnummer}
        onChange={(e) => onHausnummerChange(e.target.value)}
        placeholder={hausnummerPlaceholder}
        className={hausnummerClassName}
      />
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
        className={`${plzClassName ?? ''} ${plzUnvollstaendig ? 'ring-2 ring-amber-400 dark:ring-amber-500' : ''}`}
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
        className={`${ortClassName ?? ''} ${widerspruch || ortUnvollstaendig || ortFehlt ? 'ring-2 ring-amber-400 dark:ring-amber-500' : ''}`}
      />
      {hinweis && !zeigeDropdown && (
        <p className={`${dropdownClassName} text-amber-600 dark:text-amber-400 text-xs`}>{hinweis}</p>
      )}
      {(zeigeDropdown || zeigePlzHinweis) && (
        <div
          ref={dropdownRef}
          className={`${dropdownClassName} border border-slate-200 dark:border-slate-700 rounded-lg shadow-sm max-h-56 overflow-y-auto bg-white dark:bg-slate-800`}
        >
          {zeigePlzHinweis ? (
            <div className="px-3 py-2.5 text-xs text-slate-400 dark:text-slate-500 italic">
              Bitte zuerst die PLZ eingeben – Straßen werden je PLZ vorgeschlagen.
            </div>
          ) : trefferAnzahl > 0 ? (
            aktiv === 'strasse'
              ? strassen!.map((eintrag, idx) => (
                <button
                  key={`${eintrag.name}-${eintrag.postalCode}-${eintrag.borough ?? eintrag.suburb ?? ''}`}
                  type="button"
                  onMouseDown={(e) => { e.preventDefault(); waehleStrasse(eintrag) }}
                  onMouseEnter={() => setHighlightIdx(idx)}
                  className={`w-full text-left px-3 py-2 text-xs border-b border-slate-100 dark:border-slate-700 last:border-0 transition-colors ${
                    idx === highlightIdx
                      ? 'bg-blue-50 dark:bg-blue-950'
                      : 'hover:bg-slate-50 dark:hover:bg-slate-700'
                  }`}
                >
                  <div className="font-medium text-slate-800 dark:text-slate-100">{eintrag.name}</div>
                  <div className="text-slate-400 dark:text-slate-500">{strasseZusatz(eintrag)}</div>
                </button>
              ))
              : orte!.map((eintrag, idx) => (
                <button
                  key={`${eintrag.postalCode}-${eintrag.name}-${eintrag.municipality?.key ?? eintrag.commune?.key ?? ''}`}
                  type="button"
                  onMouseDown={(e) => { e.preventDefault(); waehleOrt(eintrag) }}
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
          ) : laedt ? (
            <div className="px-3 py-2.5 text-xs text-slate-400 dark:text-slate-500 italic">Suche…</div>
          ) : (
            <div className="px-3 py-2.5 text-xs text-slate-400 dark:text-slate-500 italic">Keine Treffer</div>
          )}
        </div>
      )}
    </>
  )
}
