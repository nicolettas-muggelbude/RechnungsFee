/**
 * Migration 222 (Branchenvorlagen Stufe 1): Formularfelder aus der Branchenvorlage und eigene
 * Felder. Eine Komponente baut den Abschnitt in Kunden- und Artikelformular aus den Definitionen
 * auf (Einstellungen → Unternehmen → Branche & Felder); ohne Felder erscheint nichts.
 */
import { useLayoutEffect, useRef } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getFormularfelder, type Formularfeld, type FormularBereich, type Zusatzfelder } from '../api/client'
import { DateInput } from './DateInput'

const formatDatum = (iso: string) =>
  /^\d{4}-\d{2}-\d{2}$/.test(iso) ? `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(0, 4)}` : iso

const EINGABE = 'w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm dark:bg-slate-700 dark:text-slate-100'

/** Textfeld, das mit dem Inhalt in die Höhe wächst (mehrzeilig, z. B. Gerätelisten) und sich
 *  zusätzlich von Hand aufziehen lässt. Automatisch nur größer, damit eine gezogene Höhe bleibt. */
function WachsendesTextfeld({ id, value, onChange }: { id: string; value: string; onChange: (v: string) => void }) {
  const ref = useRef<HTMLTextAreaElement>(null)
  useLayoutEffect(() => {
    const el = ref.current
    if (el && el.scrollHeight > el.clientHeight) el.style.height = `${el.scrollHeight + 2}px`   // + Rahmen
  }, [value])
  return (
    <textarea id={id} ref={ref} rows={1} value={value} maxLength={2000}
      onChange={e => onChange(e.target.value)}
      className={`${EINGABE} resize-y leading-snug`} />
  )
}

export function useFormularfelder(bereich: FormularBereich) {
  return useQuery({
    queryKey: ['formularfelder', bereich],
    queryFn: () => getFormularfelder(bereich),
    staleTime: 60_000,
  })
}

/** Sichtbare Pflichtfelder ohne Wert (Bezeichnungen) – vor dem Speichern prüfen. */
export function fehlendePflichtfelder(felder: Formularfeld[] | undefined, werte: Zusatzfelder): string[] {
  return (felder ?? [])
    .filter(f => f.pflicht && !f.ausgeblendet && !(werte[f.schluessel] ?? '').trim())
    .map(f => f.bezeichnung)
}

/** Nur sichtbare Felder mit Wert an das Backend; ausgeblendete behält das Backend selbst. */
export function zusatzfelderFuerSpeichern(felder: Formularfeld[] | undefined, werte: Zusatzfelder): Zusatzfelder {
  const sichtbar = new Set((felder ?? []).filter(f => !f.ausgeblendet).map(f => f.schluessel))
  return Object.fromEntries(
    Object.entries(werte).filter(([k, v]) => sichtbar.has(k) && (v ?? '').trim() !== ''),
  )
}

export function ZusatzfelderEingabe({ bereich, werte, onChange }: {
  bereich: FormularBereich
  werte: Zusatzfelder
  onChange: (werte: Zusatzfelder) => void
}) {
  const { data: felder } = useFormularfelder(bereich)
  const sichtbar = (felder ?? []).filter(f => !f.ausgeblendet)
  if (sichtbar.length === 0) return null
  const setze = (schluessel: string, wert: string) => onChange({ ...werte, [schluessel]: wert })

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
      {sichtbar.map(f => {
        const id = `zusatzfeld-${bereich}-${f.schluessel}`
        const wert = werte[f.schluessel] ?? ''
        return (
          <div key={f.id}>
            <label htmlFor={id} className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
              {f.bezeichnung}{f.pflicht && <span className="text-red-500"> *</span>}
            </label>
            {f.typ === 'auswahl' ? (
              <select id={id} value={wert} onChange={e => setze(f.schluessel, e.target.value)} className={EINGABE}>
                <option value="">–</option>
                {/* gespeicherter Wert, der nicht mehr zur Auswahl gehört, bleibt sichtbar */}
                {wert && !(f.optionen ?? []).includes(wert) && <option value={wert}>{wert}</option>}
                {(f.optionen ?? []).map(o => <option key={o} value={o}>{o}</option>)}
              </select>
            ) : f.typ === 'datum' ? (
              <DateInput value={wert} onChange={v => setze(f.schluessel, v)} className={EINGABE} />
            ) : f.typ === 'zahl' ? (
              <input
                id={id}
                value={wert.replace('.', ',')}
                onChange={e => setze(f.schluessel, e.target.value)}
                inputMode="decimal"
                className={EINGABE}
              />
            ) : (
              <WachsendesTextfeld id={id} value={wert} onChange={v => setze(f.schluessel, v)} />
            )}
          </div>
        )
      })}
    </div>
  )
}

function anzeigeWert(f: Formularfeld, wert: string): string {
  if (f.typ === 'zahl') return wert.replace('.', ',')
  if (f.typ === 'datum') return formatDatum(wert)
  return wert
}

/** Gefüllte Felder in der Detailansicht – Klassen passend zum Raster der jeweiligen Seite. */
export function ZusatzfelderAnzeige({
  bereich, werte,
  labelKlasse = 'text-xs text-slate-400 dark:text-slate-500',
  wertKlasse = 'text-sm text-slate-700 dark:text-slate-200',
}: {
  bereich: FormularBereich
  werte?: Zusatzfelder | null
  labelKlasse?: string
  wertKlasse?: string
}) {
  const { data: felder } = useFormularfelder(bereich)
  const gefuellt = (felder ?? []).filter(f => !f.ausgeblendet && (werte?.[f.schluessel] ?? '') !== '')
  if (!werte || gefuellt.length === 0) return null
  return (
    <>
      {gefuellt.map(f => (
        <div key={f.id}>
          <span className={`block ${labelKlasse}`}>{f.bezeichnung}</span>
          <span className={`block whitespace-pre-line ${wertKlasse}`}>{anzeigeWert(f, werte[f.schluessel])}</span>
        </div>
      ))}
    </>
  )
}
