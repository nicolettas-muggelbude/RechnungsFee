import { useState, useEffect, useRef, useId } from 'react'
import { LAENDER, type Land } from '../utils/laender'

/**
 * Such-Combobox für die Länderauswahl (Issue #401) - Interaktionsmuster von
 * StammdatenCombobox.tsx übernommen (Filter, Pfeiltasten, Enter/Escape, Außenklick),
 * aber bewusst eine eigenständige Komponente statt Wiederverwendung: Ein Land ist immer
 * eines aus der festen Liste, der dortige Freitext-Fallback ("Kein Treffer - wird als
 * Freitext übernommen", für offene Einmalkunden-Namen gedacht) wäre hier falsch - ein
 * Tippfehler dürfte nie als "gültiges" Land durchgehen.
 */
export function LandCombobox({
  value,
  onChange,
  placeholder = 'Land suchen…',
}: {
  value: string
  onChange: (code: string) => void
  placeholder?: string
}) {
  const aktuellesLand = () => LAENDER.find((l) => l.code === value)
  const [query, setQuery] = useState(() => aktuellesLand()?.name ?? '')
  const [offen, setOffen] = useState(false)
  const [highlightIdx, setHighlightIdx] = useState(0)
  const listboxId = useId()
  const containerRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const listeRef = useRef<HTMLDivElement>(null)

  // Wenn value von außen geändert wird (z.B. Formular-Reset)
  useEffect(() => {
    setQuery(aktuellesLand()?.name ?? '')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value])

  // Außen-Klick schließt Dropdown
  useEffect(() => {
    function handleClick(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOffen(false)
      }
    }
    document.addEventListener('mousedown', handleClick)
    return () => document.removeEventListener('mousedown', handleClick)
  }, [])

  // Solange nichts getippt wurde (Feld leer oder unverändert das gewählte Land), alle Länder
  // zeigen - eine gekürzte Liste sah aus, als würden Länder fehlen.
  const q = query === aktuellesLand()?.name ? '' : query.trim().toLowerCase()
  const gefiltert = q === ''
    ? LAENDER
    : LAENDER.filter((l) => [l.name, l.code, l.suche ?? ''].some((t) => t.toLowerCase().includes(q)))

  function markiere(idx: number) {
    setHighlightIdx(idx)
    listeRef.current?.children[idx]?.scrollIntoView({ block: 'nearest' })
  }

  // Beim Öffnen steht die Markierung auf dem gewählten Land (Enter ändert dann nichts)
  function oeffne() {
    setOffen(true)
    setHighlightIdx(q === '' ? Math.max(0, LAENDER.findIndex((l) => l.code === value)) : 0)
  }

  // Gewähltes Land beim Öffnen in den sichtbaren Bereich holen
  useEffect(() => {
    if (!offen || !listeRef.current) return
    const eintrag = listeRef.current.children[highlightIdx] as HTMLElement | undefined
    if (eintrag) listeRef.current.scrollTop = eintrag.offsetTop - listeRef.current.clientHeight / 2
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [offen])

  function handleInputChange(v: string) {
    setQuery(v)
    setOffen(true)
    setHighlightIdx(0)
  }

  function handleSelect(land: Land) {
    setQuery(land.name)
    setOffen(false)
    onChange(land.code)
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (!offen) {
      if (e.key === 'ArrowDown' || e.key === 'Enter') {
        oeffne()
        e.preventDefault()
      }
      return
    }
    if (e.key === 'ArrowDown') {
      markiere(Math.min(highlightIdx + 1, gefiltert.length - 1))
      e.preventDefault()
    } else if (e.key === 'ArrowUp') {
      markiere(Math.max(highlightIdx - 1, 0))
      e.preventDefault()
    } else if (e.key === 'Enter') {
      if (gefiltert[highlightIdx]) {
        handleSelect(gefiltert[highlightIdx])
      }
      e.preventDefault()
    } else if (e.key === 'Escape') {
      setOffen(false)
      e.preventDefault()
    }
  }

  function handleBlur() {
    setTimeout(() => {
      setOffen(false)
      // Kein Freitext-Fallback: ohne gültige Auswahl auf den zuletzt gültigen Code
      // zurückspringen, damit kein Tippfehler als "Land" stehen bleibt.
      setQuery(aktuellesLand()?.name ?? '')
    }, 150)
  }

  return (
    <div ref={containerRef} className="relative">
      <div className="relative">
        <input
          ref={inputRef}
          type="text"
          value={query}
          onChange={(e) => handleInputChange(e.target.value)}
          onFocus={(e) => { e.target.select(); oeffne() }}
          onBlur={handleBlur}
          onKeyDown={handleKeyDown}
          role="combobox"
          aria-label="Land"
          aria-expanded={offen}
          aria-controls={listboxId}
          aria-activedescendant={offen && gefiltert[highlightIdx] ? `${listboxId}-${gefiltert[highlightIdx].code}` : undefined}
          aria-autocomplete="list"
          placeholder={placeholder}
          className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 pr-8 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 dark:placeholder-slate-400"
        />
        <button
          type="button"
          tabIndex={-1}
          onClick={() => { if (offen) setOffen(false); else { inputRef.current?.focus(); oeffne() } }}
          className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 text-xs"
        >
          {offen ? '▲' : '▼'}
        </button>
      </div>

      <div
        ref={listeRef}
        id={listboxId}
        role="listbox"
        hidden={!offen}
        className="absolute z-50 w-full mt-1 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl shadow-lg max-h-64 overflow-y-auto"
      >
        {gefiltert.length === 0 ? (
          <div className="px-3 py-2.5 text-sm text-slate-400 dark:text-slate-500 italic">
            Kein Treffer
          </div>
        ) : (
          <>
            {gefiltert.map((land, idx) => (
              <button
                key={land.code}
                type="button"
                tabIndex={-1}
                id={`${listboxId}-${land.code}`}
                role="option"
                aria-selected={land.code === value}
                onMouseDown={() => handleSelect(land)}
                onMouseEnter={() => setHighlightIdx(idx)}
                className={`w-full text-left px-3 py-2 text-sm transition-colors ${
                  idx === highlightIdx
                    ? 'bg-blue-50 dark:bg-blue-950 text-blue-700 dark:text-blue-300'
                    : 'text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700'
                }`}
              >
                {land.name}
              </button>
            ))}
          </>
        )}
      </div>
    </div>
  )
}
