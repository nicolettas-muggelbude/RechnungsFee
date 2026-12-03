import { useState } from 'react'
import { EINHEITEN, LIEFEREINHEITEN } from '../utils/einheiten'

interface Props {
  value: string
  onChange: (v: string) => void
  className?: string
  /** Kompakt für Tabellenzeilen (Wareneingang). */
  kompakt?: boolean
  /** Nur lieferbare Einheiten anbieten (Wareneingang) – ohne Stunde, Monat, Pauschal, km. */
  nurLieferbare?: boolean
}

/**
 * Dropdown aller Mengeneinheiten mit Freitext-Fallback für Sondereinheiten.
 * Der Freitext-Modus bleibt erhalten, damit bestehende Artikel mit eigener Einheit
 * („Kiste 12er") nicht stillschweigend auf „Stück" zurückfallen.
 */
export function EinheitAuswahl({ value, onChange, className, kompakt, nurLieferbare }: Props) {
  const liste: readonly string[] = nurLieferbare ? LIEFEREINHEITEN : EINHEITEN
  const istBekannt = liste.includes(value)
  const [freitext, setFreitext] = useState(!istBekannt)

  // Wert von außen auf eine bekannte Einheit zurückgesetzt (Formular-Reset, Artikelwahl):
  // State beim Prop-Wechsel direkt im Rendern anpassen statt per Effekt (kein Zusatz-Render).
  const [vorherigerWert, setVorherigerWert] = useState(value)
  if (value !== vorherigerWert) {
    setVorherigerWert(value)
    if (liste.includes(value)) setFreitext(false)
  }

  const basis = kompakt
    ? 'border border-slate-300 dark:border-slate-600 rounded-lg px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100'
    : 'w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100'

  if (freitext) {
    return (
      <div className={`flex items-center gap-1 ${kompakt ? 'border border-slate-300 dark:border-slate-600 rounded-lg px-2 py-1.5' : 'w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2'} text-sm dark:bg-slate-700 ${className ?? ''}`}>
        <input
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="flex-1 border-0 outline-none bg-transparent text-slate-700 dark:text-slate-100 min-w-0"
          placeholder="Einheit eingeben"
        />
        <button
          type="button"
          title="Zur Liste zurück"
          onClick={() => { setFreitext(false); onChange('Stück') }}
          className="text-slate-300 hover:text-slate-500 dark:text-slate-500 dark:hover:text-slate-300 shrink-0 leading-none"
        >
          ↩
        </button>
      </div>
    )
  }

  return (
    <select
      value={value}
      onChange={(e) => {
        if (e.target.value === '__freitext__') { setFreitext(true); onChange('') }
        else onChange(e.target.value)
      }}
      className={`${basis} ${className ?? ''}`}
    >
      {liste.map((e) => <option key={e} value={e}>{e}</option>)}
      <option value="__freitext__">Freitext...</option>
    </select>
  )
}
