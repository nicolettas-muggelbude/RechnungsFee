// Issue #647 Stufe 2: Artikel, Dienstleistungen, Warengruppen und Bestand mit helloCash abgleichen.
// RechnungsFee führt die Stammdaten; Änderungen direkt in helloCash erscheinen als Abweichung.
import { useCallback, useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  helloCashArtikelAbgleich, helloCashArtikelAbweichungKlaeren, HELLOCASH_ARTIKEL_KEY,
  type HelloCashArtikelAbgleich,
} from '../api/client'
import { Abweichung } from './HelloCashKundenDialog'

export function HelloCashArtikelDialog({ onSchliessen }: { onSchliessen: () => void }) {
  const qc = useQueryClient()
  const [ergebnis, setErgebnis] = useState<HelloCashArtikelAbgleich | null>(null)
  const [fehler, setFehler] = useState<string | null>(null)
  const [meldungen, setMeldungen] = useState<string[]>([])

  const laden = useCallback((details = false) => {
    helloCashArtikelAbgleich(details)
      .then((erg) => {
        setErgebnis(erg)
        setMeldungen(m => [
          ...m,
          ...erg.angelegt.map(x => `${x.name}: in helloCash angelegt`),
          ...erg.geaendert.map(x => `${x.name}: an helloCash ${x.nach_hellocash.join(', ')}`),
          ...erg.bestand.map(x => `${x.name}: ${x.text}`),
        ])
        qc.setQueryData(HELLOCASH_ARTIKEL_KEY, erg)
        qc.invalidateQueries({ queryKey: ['artikel'] })
      })
      .catch((e) => setFehler(e instanceof Error ? e.message : 'Unbekannter Fehler'))
  }, [qc])

  // beim Öffnen vollständig (Einzelabfragen), nach einer Entscheidung nur der schnelle Lauf
  useEffect(() => { laden(true) }, [laden])

  // Sammelknopf: Felder, die seit dem letzten Abgleich nur in helloCash geändert wurden, übernehmen
  const nurHc = (ergebnis?.abweichungen ?? [])
    .map(a => ({ a, felder: a.felder.filter(f => f.geaendert === 'hellocash').map(f => f.feld) }))
    .filter(x => x.felder.length > 0)
  const [sammelLaeuft, setSammelLaeuft] = useState(false)

  // umgekehrt: bei allen Abweichungen gilt RechnungsFee (alle Felder, auch „in beiden geändert“)
  const alleFelder = (ergebnis?.abweichungen ?? []).map(a => ({ a, felder: a.felder.map(f => f.feld) }))

  async function sammeln(liste: typeof nurHc, seite: 'rf' | 'hc') {
    setSammelLaeuft(true)
    const neu: string[] = []
    for (const { a, felder } of liste) {
      try {
        await helloCashArtikelAbweichungKlaeren(a.bereich, a.hellocash_id, Object.fromEntries(felder.map(f => [f, seite])))
        neu.push(`${a.name}: ${seite === 'hc' ? 'aus helloCash übernommen' : 'RechnungsFee-Werte an helloCash übertragen'}`)
      } catch (e) {
        neu.push(`${a.name}: Übernahme fehlgeschlagen (${e instanceof Error ? e.message : 'Unbekannter Fehler'})`)
      }
    }
    setMeldungen(m => [...m, ...neu])
    setSammelLaeuft(false)
    laden()
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="hellocash-artikel-titel"
      onKeyDown={(e) => { if (e.key === 'Escape') onSchliessen() }}
    >
      <div className="bg-white dark:bg-slate-800 rounded-xl shadow-xl border border-slate-200 dark:border-slate-700 w-full max-w-2xl max-h-[90vh] overflow-y-auto p-6 space-y-4">
        <p id="hellocash-artikel-titel" className="font-semibold text-slate-800 dark:text-slate-100">Abgleich mit helloCash</p>

        {!ergebnis && !fehler && <p className="text-sm text-slate-500 dark:text-slate-400">Gleiche mit helloCash ab…</p>}
        {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}

        {ergebnis && (
          <>
            {meldungen.length === 0
              ? <p className="text-sm text-slate-700 dark:text-slate-200">Alles abgeglichen, nichts zu übertragen.</p>
              : (
                <ul className="text-xs text-slate-600 dark:text-slate-300 space-y-0.5">
                  {meldungen.map((m, i) => <li key={i}>{m}</li>)}
                </ul>
              )}
            {ergebnis.hinweise.map(h => <p key={h} className="text-xs text-amber-700 dark:text-amber-300">{h}</p>)}

            {ergebnis.abweichungen.length > 0 && (
              <div className="space-y-2">
                <p className="text-sm text-slate-600 dark:text-slate-300">
                  Diese Einträge wurden in helloCash geändert oder weichen seit dem Verknüpfen ab. Wähle je Feld, welcher
                  Wert gilt. Er wird auf beiden Seiten eingetragen.
                </p>
                <div className="flex flex-wrap justify-end gap-2">
                  <button type="button" onClick={() => sammeln(alleFelder, 'rf')} disabled={sammelLaeuft}
                    className="px-3 py-1.5 text-sm rounded-lg border border-blue-600 text-blue-700 dark:text-blue-300 hover:bg-blue-50 dark:hover:bg-slate-700 font-medium disabled:opacity-50">
                    {sammelLaeuft ? 'Übertrage…' : `Alle RechnungsFee-Werte an helloCash (${alleFelder.length})`}
                  </button>
                  {nurHc.length > 0 && (
                    <button type="button" onClick={() => sammeln(nurHc, 'hc')} disabled={sammelLaeuft}
                      className="px-3 py-1.5 text-sm rounded-lg border border-blue-600 text-blue-700 dark:text-blue-300 hover:bg-blue-50 dark:hover:bg-slate-700 font-medium disabled:opacity-50">
                      {sammelLaeuft ? 'Übernehme…' : `Alle nur in helloCash geänderten übernehmen (${nurHc.length})`}
                    </button>
                  )}
                </div>
                <ul className="divide-y divide-slate-200 dark:divide-slate-700 border border-slate-200 dark:border-slate-700 rounded-lg">
                  {ergebnis.abweichungen.map(a => (
                    <Abweichung key={a.bereich + a.hellocash_id + ':' + a.felder.map(f => f.feld).join(',')}
                      abweichung={{ hellocash_id: a.bereich + a.hellocash_id, name: a.name, kundennummer: a.artikelnummer, felder: a.felder }}
                      zeiten={{ rf: a.zeit_rf, hc: a.zeit_hc }}
                      klaeren={(auswahl) => helloCashArtikelAbweichungKlaeren(a.bereich, a.hellocash_id, auswahl)}
                      onErledigt={() => { setMeldungen(m => [...m, `${a.name}: Abweichung geklärt`]); laden() }} />
                  ))}
                </ul>
              </div>
            )}
          </>
        )}

        <div className="flex justify-end">
          <button type="button" onClick={onSchliessen}
            className="px-4 py-2 text-sm rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700">
            Schließen
          </button>
        </div>
      </div>
    </div>
  )
}
