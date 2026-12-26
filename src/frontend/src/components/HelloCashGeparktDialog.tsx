// Issue #647: geparkte Belege aus helloCash als Rechnungs-Entwurf übernehmen. Danach verwirft
// RechnungsFee den Beleg in helloCash (dafür verlangt helloCash einen Mitarbeiter, der hier einmal
// gewählt und im Browser gemerkt wird).
import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { getHelloCashGeparkt, helloCashGeparktUebernehmen, type HelloCashGeparktErgebnis } from '../api/client'
const formatEuro = (v: string) =>
  new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(parseFloat(v) || 0)

const MITARBEITER_KEY = 'rf_hellocash_mitarbeiter'

function gemerkterMitarbeiter(): string {
  try {
    return localStorage.getItem(MITARBEITER_KEY) ?? ''
  } catch {
    return ''
  }
}

export function HelloCashGeparktDialog({ onSchliessen, onUebernommen }: {
  onSchliessen: () => void
  onUebernommen: (ergebnis: HelloCashGeparktErgebnis) => void
}) {
  const qc = useQueryClient()
  const { data, isLoading, error } = useQuery({ queryKey: ['hellocash-geparkt'], queryFn: getHelloCashGeparkt })
  const [mitarbeiterWahl, setMitarbeiterWahl] = useState<string>(gemerkterMitarbeiter)
  const [laeuftId, setLaeuftId] = useState<string | null>(null)
  const [fehler, setFehler] = useState<string | null>(null)

  const mitarbeiter = data?.mitarbeiter ?? []
  // gemerkter Mitarbeiter gilt nur, solange es ihn in helloCash noch gibt; bei genau einem automatisch
  const mitarbeiterId = mitarbeiter.some(m => m.id === mitarbeiterWahl)
    ? mitarbeiterWahl
    : mitarbeiter.length === 1 ? mitarbeiter[0].id : ''

  function mitarbeiterSetzen(id: string) {
    setMitarbeiterWahl(id)
    try {
      localStorage.setItem(MITARBEITER_KEY, id)
    } catch { /* nur Komfort */ }
  }

  async function uebernehmen(belegId: string) {
    setLaeuftId(belegId)
    setFehler(null)
    try {
      const erg = await helloCashGeparktUebernehmen(belegId, parseInt(mitarbeiterId))
      qc.invalidateQueries({ queryKey: ['hellocash-geparkt'] })
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      onUebernommen(erg)
    } catch (e) {
      setFehler(e instanceof Error ? e.message : 'Unbekannter Fehler')
    } finally {
      setLaeuftId(null)
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="hellocash-geparkt-titel"
      onKeyDown={(e) => { if (e.key === 'Escape' && !laeuftId) onSchliessen() }}
    >
      <div className="bg-white dark:bg-slate-800 rounded-xl shadow-xl border border-slate-200 dark:border-slate-700 w-full max-w-xl max-h-[90vh] overflow-y-auto p-6 space-y-4">
        <p id="hellocash-geparkt-titel" className="font-semibold text-slate-800 dark:text-slate-100">
          Geparkte Belege aus helloCash
        </p>
        <p className="text-sm text-slate-600 dark:text-slate-300">
          Ein geparkter Beleg wird zum Rechnungs-Entwurf. Den Kunden wählst du danach im Entwurf. In helloCash wird der
          Beleg anschließend verworfen, damit er dort nicht versehentlich doch noch abgeschlossen wird.
        </p>

        {isLoading && <p className="text-sm text-slate-500 dark:text-slate-400">Lade aus helloCash…</p>}
        {error && <p className="text-sm text-red-600 dark:text-red-400">{(error as Error).message}</p>}

        {data && (
          <>
            {data.mitarbeiter_fehler ? (
              <p className="text-xs text-amber-700 dark:text-amber-300">{data.mitarbeiter_fehler}</p>
            ) : mitarbeiter.length > 1 && (
              <label className="block text-sm text-slate-700 dark:text-slate-200">
                Verworfen durch (Mitarbeiter in helloCash)
                <select value={mitarbeiterId} onChange={e => mitarbeiterSetzen(e.target.value)}
                  className="mt-1 w-full px-3 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100">
                  <option value="">– bitte wählen –</option>
                  {mitarbeiter.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
                </select>
              </label>
            )}

            {data.belege.length === 0 ? (
              <p className="text-sm text-slate-500 dark:text-slate-400">In helloCash ist gerade kein Beleg geparkt.</p>
            ) : (
              <ul className="divide-y divide-slate-200 dark:divide-slate-700 border border-slate-200 dark:border-slate-700 rounded-lg">
                {data.belege.map(b => (
                  <li key={b.id} className="flex items-center justify-between gap-3 px-3 py-2">
                    <div className="min-w-0">
                      <p className="text-sm text-slate-800 dark:text-slate-100 truncate">{b.name}</p>
                      <p className="text-xs text-slate-500 dark:text-slate-400">
                        {b.positionen} Position{b.positionen === 1 ? '' : 'en'} · {formatEuro(b.brutto)}
                        {b.rechnung_id != null && ' · schon übernommen, in helloCash noch nicht verworfen'}
                      </p>
                    </div>
                    <button type="button" onClick={() => uebernehmen(b.id)}
                      disabled={!!laeuftId || !mitarbeiterId}
                      title={!mitarbeiterId ? 'Erst einen Mitarbeiter wählen' : undefined}
                      className="shrink-0 px-3 py-1.5 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700 font-medium disabled:opacity-50">
                      {laeuftId === b.id ? 'Übernehme…' : b.rechnung_id != null ? 'Verwerfen' : 'Übernehmen'}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}

        {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}

        <div className="flex justify-end">
          <button type="button" onClick={onSchliessen} disabled={!!laeuftId}
            className="px-4 py-2 text-sm rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700 disabled:opacity-50">
            Schließen
          </button>
        </div>
      </div>
    </div>
  )
}
