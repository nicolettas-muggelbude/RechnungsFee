import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { getJournalBelegUrl, openUrl, type EUERKatBuchung } from '../api/client'
import { Button } from '@/components/button/components/button'
import { HugeiconsIcon } from '@hugeicons/react'
import { ArrowUpRight01Icon, CreditCardIcon, Invoice01Icon } from '@hugeicons/core-free-icons'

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
    <div key={`${b.id}-${stornoVariante}`} className={`flex items-center gap-2 py-0.5 pr-4 text-[11px] ${stornoVariante ? 'pl-12' : 'pl-6'}`}>
      <span className="text-muted-foreground shrink-0 tabular-nums">{formatDatumKurz(b.datum)}</span>
      <span className={`text-muted-foreground min-w-0 flex-1 truncate ${durchgestrichen ? 'line-through' : ''}`}>
        {b.beschreibung}
        {durchgestrichen && b.storno_belegnr && (
          <span className="ml-1.5 inline-block align-baseline rounded bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-400 text-[9px] px-1 py-px not-italic">
            storniert durch {b.storno_belegnr}
          </span>
        )}
      </span>
      <span className="shrink-0 flex items-center gap-1.5">
        {b.rechnung_id != null && b.rechnungsnummer && (
          <Button variant="ghost" size="xs"
            type="button"
            title="Zur Rechnung springen"
            onClick={() => navigate(`/rechnungen?open=${b.rechnung_id}`)}
          >
            <HugeiconsIcon icon={Invoice01Icon} size={12} />
            {b.rechnungsnummer}
            <HugeiconsIcon icon={ArrowUpRight01Icon} size={12} />
          </Button>
        )}
        <Button variant="ghost" size="xs"
          type="button"
          title="Zahlungsbeleg öffnen"
          onClick={() => oeffneZahlungsbeleg(b.id)}
          className="font-mono"
        >
          <HugeiconsIcon icon={CreditCardIcon} size={12} />
          {b.belegnr}
          <HugeiconsIcon icon={ArrowUpRight01Icon} size={12} />
        </Button>
      </span>
      <span className={`shrink-0 tabular-nums ${parseFloat(b.betrag) < 0 ? 'text-destructive' : 'text-muted-foreground'}`}>
        {euroFmt(b.betrag)}
      </span>
    </div>
  )

  return (
    <div className="pb-1.5">
      {fehler && <p className="text-destructive pb-1 pl-6 text-[10px]">{fehler}</p>}
      {sichtbar.map(g => (
        <div key={g.original.id} className={g.original.storniert ? 'opacity-60' : ''}>
          {zeile(g.original, false, g.original.storniert)}
          {g.gegenbuchung && zeile(g.gegenbuchung, true, false)}
        </div>
      ))}
    </div>
  )
}
