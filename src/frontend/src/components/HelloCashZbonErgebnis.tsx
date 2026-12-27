import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { HELLOCASH_ZBON_KEY, MOLLIE_KEY, SUMUP_KEY, type HelloCashZbonAbgleich, type MollieAbgleich } from '../api/client'

// Migration 241: Ergebnis des Z-Bon-Abgleichs (gebucht, offen mit Grund, Hinweise je Z-Bon)

const euro = (b: string) => parseFloat(b).toLocaleString('de-DE', { style: 'currency', currency: 'EUR' })
const tag = (iso: string) => new Date(iso + 'T00:00:00').toLocaleDateString('de-DE')

// Z-Bon bzw. Eintrag aus dem helloCash-Kassenbuch (Entnahme/Einlage)
const bezeichnung = (art?: string) => (art === 'kassenbuch' ? 'Kassenbuch-Eintrag' : 'Z-Bon')

export function ZbonErgebnis({ erg }: { erg: HelloCashZbonAbgleich }) {
  if (!erg.gebucht.length && !erg.offen.length && !erg.hinweise.length) {
    return <p className="text-sm text-slate-500 dark:text-slate-400">Keine neuen Z-Bons oder Kassenbuch-Einträge.</p>
  }
  return (
    <div className="space-y-1 text-sm">
      {erg.gebucht.map(g => (
        <div key={`g${g.art}${g.nummer}${g.datum}`}>
          <p className="text-green-700 dark:text-green-400">
            ✓ {bezeichnung(g.art)} {g.nummer} vom {tag(g.datum)} gebucht ({euro(g.betrag)}, {g.buchungen} Buchung{g.buchungen === 1 ? '' : 'en'})
          </p>
          {g.hinweise.map(h => <p key={h} className="text-xs text-amber-700 dark:text-amber-300 ml-4">{h}</p>)}
        </div>
      ))}
      {erg.offen.map(o => (
        <p key={`o${o.art}${o.nummer}${o.datum}`} className="text-amber-700 dark:text-amber-300">
          {bezeichnung(o.art)} {o.nummer} vom {tag(o.datum)} ({euro(o.betrag)}) nicht gebucht: {o.grund}
        </p>
      ))}
      {erg.hinweise.map(h => <p key={h} className="text-amber-700 dark:text-amber-300">{h}</p>)}
    </div>
  )
}

// Migration 242/243: Ergebnis des Mollie- bzw. SumUp-Abrufs
export function MollieErgebnis({ erg, wort = 'Abrechnung' }: { erg: MollieAbgleich; wort?: string }) {
  if (!erg.gebucht.length && !erg.offen.length && !erg.hinweise.length) {
    return <p className="text-sm text-slate-500 dark:text-slate-400">Keine neuen {wort}en.</p>
  }
  return (
    <div className="space-y-1 text-sm">
      {erg.hinweise.map(h => <p key={h} className="text-amber-700 dark:text-amber-300">{h}</p>)}
      {erg.gebucht.map(g => (
        <div key={`g${g.referenz}`}>
          <p className="text-green-700 dark:text-green-400">
            ✓ {wort} {g.referenz} vom {tag(g.datum)}: Umsatz {euro(g.umsatz)}, Abzüge {euro(g.abzuege)}, Gebühren {euro(g.gebuehren)},
            Auszahlung {euro(g.betrag)}
          </p>
          {g.hinweise.map(h => <p key={h} className="text-xs text-amber-700 dark:text-amber-300 ml-4">{h}</p>)}
        </div>
      ))}
      {erg.offen.map(o => (
        <p key={`o${o.referenz}`} className="text-amber-700 dark:text-amber-300">
          {wort} {o.referenz} vom {tag(o.datum)} ({euro(o.betrag)}) nicht gebucht: {o.grund}
        </p>
      ))}
    </div>
  )
}

/** Hinweis im Journal, solange ein Z-Bon oder eine Mollie-Abrechnung offen ist (letzter Abruf). */
export function ZbonOffenHinweis() {
  const { data: erg } = useQuery<HelloCashZbonAbgleich | null>({
    queryKey: HELLOCASH_ZBON_KEY, queryFn: () => null, enabled: false, staleTime: Infinity,
  })
  const { data: mol } = useQuery<MollieAbgleich | null>({
    queryKey: MOLLIE_KEY, queryFn: () => null, enabled: false, staleTime: Infinity,
  })
  const { data: sum } = useQuery<MollieAbgleich | null>({
    queryKey: SUMUP_KEY, queryFn: () => null, enabled: false, staleTime: Infinity,
  })
  if (!erg?.offen.length && !mol?.offen.length && !sum?.offen.length) return null
  return (
    <div className="rounded-lg border border-amber-300 dark:border-amber-700 bg-amber-50 dark:bg-amber-900/20 px-4 py-3 space-y-1">
      {(erg?.offen ?? []).map(o => (
        <p key={`o${o.nummer}${o.datum}`} className="text-sm text-amber-800 dark:text-amber-200">
          helloCash {bezeichnung(o.art)} {o.nummer} vom {tag(o.datum)} ({euro(o.betrag)}) nicht gebucht: {o.grund}
        </p>
      ))}
      {(mol?.offen ?? []).map(o => (
        <p key={`m${o.referenz}`} className="text-sm text-amber-800 dark:text-amber-200">
          Mollie-Abrechnung {o.referenz} vom {tag(o.datum)} ({euro(o.betrag)}) nicht gebucht: {o.grund}
        </p>
      ))}
      {(sum?.offen ?? []).map(o => (
        <p key={`s${o.referenz}`} className="text-sm text-amber-800 dark:text-amber-200">
          SumUp-Auszahlung {o.referenz} vom {tag(o.datum)} ({euro(o.betrag)}) nicht gebucht: {o.grund}
        </p>
      ))}
      <p className="text-xs text-amber-700 dark:text-amber-300">
        Er wird beim nächsten Abruf erneut versucht. <Link to="/unternehmen?tab=pos" className="underline">Einstellungen → Unternehmen → POS</Link>
      </p>
    </div>
  )
}
