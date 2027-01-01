import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { getBuchungsPruefung, setzeBuchungGeprueft, type BuchungsTreffer } from '../api/client'
import { journalFilter } from '../store/filterStore'

function euro(v: string) {
  return parseFloat(v).toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €'
}

function datumDe(iso: string) {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

/** Issue #725: widersprüchliche Buchungen vor UStVA und DATEV-Export. Ohne Treffer unsichtbar,
 *  sonst eine aufklappbare Zeile. Nur ein Hinweis, sperrt nichts. */
export function BuchungsPruefungHinweis({ von, bis }: { von: string; bis: string }) {
  const navigate = useNavigate()
  const { data: treffer } = useQuery({
    queryKey: ['buchungspruefung', von, bis],
    queryFn: () => getBuchungsPruefung(von, bis),
    enabled: !!von && !!bis && von <= bis,
    refetchOnMount: 'always',  // nach einer Korrektur soll der Treffer verschwinden
  })
  // Issue #724: abgehakte Zeilen bleiben bis zum nächsten Öffnen stehen (Rückgängig möglich)
  const [geprueft, setGeprueft] = useState<Set<string>>(new Set())
  const [fehler, setFehler] = useState<string | null>(null)
  if (!treffer?.length) return null
  const schluessel = (t: BuchungsTreffer) => `${t.quelle}-${t.quelle_id}`
  const offen = treffer.filter((t) => !geprueft.has(schluessel(t))).length

  async function markieren(t: BuchungsTreffer, wert: boolean) {
    try {
      await setzeBuchungGeprueft(t, wert)
      setFehler(null)
      setGeprueft((alt) => {
        const neu = new Set(alt)
        if (wert) neu.add(schluessel(t))
        else neu.delete(schluessel(t))
        return neu
      })
    } catch (e) {
      setFehler((e as Error).message)
    }
  }

  function oeffnen(t: BuchungsTreffer) {
    if (t.rechnung_id != null) {
      navigate(`/rechnungen?open=${t.rechnung_id}`)
      return
    }
    // Journal auf genau diese Buchung filtern
    Object.assign(journalFilter, {
      modus: 'datum', datum: t.datum, suche: t.referenz ?? '',
      art: '', kategorieId: '', zahlungsartTyp: '', nurBebuchte: false,
    })
    navigate('/journal')
  }

  return (
    <details className="mb-4 bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 rounded-xl text-sm text-amber-900 dark:text-amber-100">
      <summary className="cursor-pointer select-none px-4 py-2.5 font-medium">
        {offen === 0 ? 'Alle Buchungen geprüft' : offen === 1 ? '1 Buchung prüfen' : `${offen} Buchungen prüfen`}
      </summary>
      {fehler && <p className="px-4 pb-1 text-xs text-red-700 dark:text-red-300">{fehler}</p>}
      <ul className="px-4 pb-2 divide-y divide-amber-200 dark:divide-amber-800">
        {treffer.map((t) => (
          <li key={schluessel(t)} className="py-2">
            <div className="flex items-center gap-3">
              <span className="tabular-nums text-amber-700 dark:text-amber-300 shrink-0">{datumDe(t.datum)}</span>
              <span className="min-w-0 truncate" title={t.beschreibung}>{t.beschreibung}</span>
              <span className="ml-auto tabular-nums font-medium shrink-0">{euro(t.betrag)}</span>
              {t.regel === 'land_kategorie' && (
                <button type="button" onClick={() => markieren(t, !geprueft.has(schluessel(t)))}
                  title={geprueft.has(schluessel(t)) ? 'Hinweis wieder anzeigen' : 'Die Buchung ist so richtig, Hinweis nicht mehr anzeigen'}
                  className="shrink-0 px-2.5 py-1 rounded-lg border border-amber-600 text-xs font-medium hover:bg-amber-100 dark:hover:bg-amber-900">
                  {geprueft.has(schluessel(t)) ? 'Rückgängig' : 'Geprüft'}
                </button>
              )}
              <button type="button" onClick={() => oeffnen(t)}
                className="shrink-0 px-2.5 py-1 rounded-lg bg-amber-600 text-white text-xs font-medium hover:bg-amber-700">
                {t.rechnung_id != null ? 'Zur Rechnung' : 'Zur Buchung'}
              </button>
            </div>
            {!geprueft.has(schluessel(t)) && <p className="mt-1 text-xs">{t.text} {t.tipp}</p>}
          </li>
        ))}
      </ul>
    </details>
  )
}
