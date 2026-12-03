import { useEffect, useRef } from 'react'
import type { Kategorie } from '../api/client'
import { InfoTooltip } from './InfoTooltip'

/**
 * Issue #617 (vorher #503 „Privater Anteil“): einen Anteil jeder Ausgabebuchung auf eine zweite
 * Kategorie buchen, z. B. Bewirtung 30 % auf „nicht abzugsfähig“ oder Telefon 20 % privat.
 * Leeres Ziel = Privatentnahme. Sichtbar nur bei §13b, bei einer Kategorie mit Voreinstellung
 * oder wenn schon ein Wert eingetragen ist – sonst bleibt das Formular wie bisher.
 */

/** Kategorien, auf die aufgeteilt werden darf (wie utils/aufteilung.py::ZIEL_KONTENARTEN). */
export function aufteilungsZiele(kategorien: Kategorie[] | undefined, ausserId?: string): Kategorie[] {
  return (kategorien ?? []).filter(
    (k) => ['Aufwand', 'Anlage', 'Privat'].includes(k.kontenart) && String(k.id) !== ausserId,
  )
}

/** Erste der gewählten Kategorien mit Voreinstellung (Hauptkategorie zuerst). */
export function kategorieMitVorgabe(kategorien: Kategorie[] | undefined, ids: (string | undefined)[]): Kategorie | undefined {
  for (const id of ids) {
    const kat = id ? (kategorien ?? []).find((k) => String(k.id) === id) : undefined
    if (kat?.aufteilung_prozent && parseFloat(kat.aufteilung_prozent) > 0) return kat
  }
  return undefined
}

/**
 * Füllt Prozent und Ziel aus der Voreinstellung, sobald eine Kategorie mit Voreinstellung gewählt
 * wird. Beim Öffnen eines bestehenden Belegs (fuellen = false beim ersten Lauf) bleibt der
 * gespeicherte Wert stehen.
 */
export function useAufteilungVorgabe(
  vorgabe: Kategorie | undefined,
  setProzent: (v: string) => void,
  setZiel: (v: string) => void,
  beimStartFuellen: boolean,
) {
  const letzte = useRef<number | undefined>(beimStartFuellen ? undefined : vorgabe?.id)
  useEffect(() => {
    if (!vorgabe || vorgabe.id === letzte.current) return
    letzte.current = vorgabe.id
    setProzent(String(parseFloat(vorgabe.aufteilung_prozent ?? '0')))
    setZiel(vorgabe.aufteilung_kategorie_id ? String(vorgabe.aufteilung_kategorie_id) : '')
  }, [vorgabe, setProzent, setZiel])
}

type Props = {
  id: string
  prozent: string
  setProzent: (v: string) => void
  ziel: string
  setZiel: (v: string) => void
  kategorien: Kategorie[] | undefined
  /** Hauptkategorie – nicht als Ziel wählbar */
  quelleId?: string
  ist13b: boolean
  klein?: boolean
}

export function AufteilungFeld({ id, prozent, setProzent, ziel, setZiel, kategorien, quelleId, ist13b, klein }: Props) {
  const ziele = aufteilungsZiele(kategorien, quelleId)
  const zielPrivat = !ziel || ziele.find((k) => String(k.id) === ziel)?.kontenart === 'Privat'
  const hilfe = ist13b && zielPrivat
    ? 'Die Umsatzsteuer schuldest du trotzdem voll (§ 13b Abs. 5 UStG). Vorsteuer und Betriebsausgabe gibt es nur für den betrieblichen Teil, der private Teil wird als Privatentnahme gebucht.'
    : 'Dieser Anteil jeder Buchung geht beim Bezahlen auf die gewählte Kategorie, über alle Positionen und Steuersätze. Bei „Privatentnahme“ entfällt die Vorsteuer auf diesen Teil, sonst gilt die Vorsteuer der gewählten Kategorie.'
  const labelCls = klein
    ? 'flex items-center gap-1.5 text-xs font-medium text-slate-600 dark:text-slate-300 mb-1'
    : 'flex items-center gap-1.5 text-sm font-medium text-slate-700 dark:text-slate-200 mb-1'
  const feldCls = 'border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100'

  return (
    <div>
      <label htmlFor={id} className={labelCls}>
        Aufteilen <span className="font-normal text-slate-400 dark:text-slate-500">(optional)</span>
        <InfoTooltip text={hilfe} />
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <input
          id={id}
          type="number"
          min="0"
          max="99.99"
          step="0.01"
          inputMode="decimal"
          value={prozent}
          onChange={(e) => setProzent(e.target.value)}
          placeholder="z. B. 30"
          className={`w-24 ${feldCls}`}
        />
        <span className="text-sm text-slate-500 dark:text-slate-400">% auf</span>
        <select
          aria-label="Kategorie für den aufgeteilten Anteil"
          value={ziel}
          onChange={(e) => setZiel(e.target.value)}
          className={`min-w-0 flex-1 ${feldCls}`}
        >
          <option value="">Privatentnahme</option>
          {ziele.filter((k) => k.name !== 'Privatentnahme').map((k) => (
            <option key={k.id} value={String(k.id)}>{k.name}</option>
          ))}
        </select>
      </div>
    </div>
  )
}
