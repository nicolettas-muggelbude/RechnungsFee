import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { getJournalBelegUrl, openUrl, type EUERKatBuchung } from '../api/client'

function euroFmt(v: string): string {
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(parseFloat(v))
}

function formatDatumKurz(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

/** Einzelposten einer Kategorie: Rechnungs- und Zahlungsnummer mit Link. Storno-Gegenbuchungen
 *  werden als eingerückte Unterzeile direkt unter ihr Original gebündelt (Badge „storniert"
 *  am Original); mit stornierteAusblenden werden komplette Paare (Original + Gegenbuchung)
 *  zusammen ausgeblendet, nie einzeln - nur so summiert die Liste weiterhin zur Kategorie-Summe.
 *  Genutzt von EÜR und Kontenübersicht (Issue #628). */
export function KatBuchungen({ buchungen, stornierteAusblenden = false }: { buchungen: EUERKatBuchung[]; stornierteAusblenden?: boolean }) {
  const navigate = useNavigate()
  const [fehler, setFehler] = useState<string | null>(null)

  async function oeffneZahlungsbeleg(id: number) {
    setFehler(null)
    try { await openUrl(await getJournalBelegUrl(id)) }
    catch (e) { setFehler(e instanceof Error ? e.message : 'Zahlungsbeleg konnte nicht geöffnet werden') }
  }

  // Paarbildung: Gegenbuchung -> ihr Original (über storno_von_belegnr = Belegnr. des Originals)
  const eintraege = new Map(buchungen.map(b => [b.belegnr, b]))
  const gruppiert: { original: EUERKatBuchung; gegenbuchung: EUERKatBuchung | null }[] = []
  for (const b of buchungen) {
    if (b.ist_storno) {
      const original = b.storno_von_belegnr ? eintraege.get(b.storno_von_belegnr) : undefined
      if (original) {
        const paar = gruppiert.find(g => g.original === original)
        if (paar) paar.gegenbuchung = b
        else gruppiert.push({ original, gegenbuchung: b })
        continue
      }
      // Original nicht in derselben Kategorie/Zeitrums-Sicht (z. B. Storno in anderem Jahr):
      // Gegenbuchung bleibt als eigene Zeile sichtbar.
      gruppiert.push({ original: b, gegenbuchung: null })
    } else {
      gruppiert.push({ original: b, gegenbuchung: null })
    }
  }
  // Original hat die Gegenbuchung als Eigenschaft (storniert/storno_belegnr) - nachträglich verdrahten,
  // falls die Gegenbuchung im gleichen Durchlauf schon einer anderen Original-Referenz zugeordnet war
  for (const g of gruppiert) {
    if (!g.gegenbuchung && g.original.storniert && g.original.storno_belegnr) {
      g.gegenbuchung = eintraege.get(g.original.storno_belegnr) ?? null
    }
  }

  const sichtbar = stornierteAusblenden
    ? gruppiert.filter(g => !(g.original.storniert || (g.original.ist_storno && g.gegenbuchung == null)))
    : gruppiert

  if (sichtbar.length === 0) return null

  const zeile = (b: EUERKatBuchung, stornoVariante: boolean, durchgestrichen: boolean) => (
    <div key={`${b.id}-${stornoVariante}`} className={`flex items-center gap-2 pr-4 py-0.5 text-[11px] ${stornoVariante ? 'pl-20' : 'pl-14'}`}>
      <span className="shrink-0 tabular-nums text-slate-300 dark:text-slate-600">{formatDatumKurz(b.datum)}</span>
      <span className={`min-w-0 flex-1 truncate ${durchgestrichen ? 'text-slate-300 dark:text-slate-600 line-through' : 'text-slate-400 dark:text-slate-500'}`}>
        {b.beschreibung}
        {durchgestrichen && b.storno_belegnr && (
          <span className="ml-1.5 inline-block align-baseline rounded bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-400 text-[9px] px-1 py-px not-italic">
            storniert ↯ {b.storno_belegnr}
          </span>
        )}
      </span>
      <span className="shrink-0 flex items-center gap-1.5">
        {b.rechnung_id != null && b.rechnungsnummer && (
          <button
            type="button"
            title="Zur Rechnung springen"
            onClick={() => navigate(`/rechnungen?open=${b.rechnung_id}`)}
            className="text-[10px] bg-blue-50 dark:bg-blue-950 text-blue-600 dark:text-blue-400 rounded px-1.5 py-0.5 hover:bg-blue-100 dark:hover:bg-blue-900 transition-colors"
          >
            🧾 {b.rechnungsnummer} ↗
          </button>
        )}
        <button
          type="button"
          title="Zahlungsbeleg öffnen"
          onClick={() => oeffneZahlungsbeleg(b.id)}
          className="text-[10px] bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400 rounded px-1.5 py-0.5 hover:bg-slate-200 dark:hover:bg-slate-700 transition-colors font-mono"
        >
          💳 {b.belegnr} ↗
        </button>
      </span>
      <span className={`shrink-0 tabular-nums ${parseFloat(b.betrag) < 0 ? 'text-red-500 dark:text-red-400' : 'text-slate-500 dark:text-slate-400'}`}>
        {euroFmt(b.betrag)}
      </span>
    </div>
  )

  return (
    <div className="pb-1.5">
      {fehler && <p className="pl-14 pr-4 pb-1 text-[10px] text-red-600 dark:text-red-400">{fehler}</p>}
      {sichtbar.map(g => (
        <div key={g.original.id} className={g.original.storniert ? 'opacity-60' : ''}>
          {zeile(g.original, false, g.original.storniert)}
          {g.gegenbuchung && zeile(g.gegenbuchung, true, false)}
        </div>
      ))}
    </div>
  )
}
