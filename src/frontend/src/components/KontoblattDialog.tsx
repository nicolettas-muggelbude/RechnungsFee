// Issue #670: Kontoblatt eines Zahlungskontos – Bewegungen mit laufendem Stand ab dem Stichtag.
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getKontoblatt, getKontoblattUrl, openUrl, type Konto } from '../api/client'
import { DateInput } from './DateInput'

const eur = (v: string | null) =>
  v == null ? '' : Number(v).toLocaleString('de-DE', { style: 'currency', currency: 'EUR' })
const datumDe = (iso: string) => iso.split('-').reverse().join('.')

export function KontoblattDialog({ konto, onClose }: { konto: Konto; onClose: () => void }) {
  const [von, setVon] = useState('')
  const [bis, setBis] = useState('')
  const { data, isLoading, error } = useQuery({
    queryKey: ['kontoblatt', konto.id, von, bis],
    queryFn: () => getKontoblatt(konto.id!, von || undefined, bis || undefined),
  })
  const inp = 'border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm dark:bg-slate-700 dark:text-slate-100 w-36'

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="kontoblatt-titel"
      onKeyDown={(e) => { if (e.key === 'Escape') onClose() }}
    >
      <div className="bg-white dark:bg-slate-800 rounded-xl shadow-xl border border-slate-200 dark:border-slate-700 w-full max-w-4xl max-h-[90vh] flex flex-col">
        <div className="flex items-center justify-between gap-3 px-6 pt-5 pb-3">
          <h3 id="kontoblatt-titel" className="font-semibold text-slate-800 dark:text-slate-100">Kontoblatt {konto.name}</h3>
          <button type="button" onClick={onClose} aria-label="Schließen" className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-300 text-lg leading-none">✕</button>
        </div>

        <div className="flex flex-wrap items-end gap-3 px-6 pb-3">
          <div>
            <span className="block text-xs text-slate-500 dark:text-slate-400 mb-1">Von</span>
            <DateInput value={von} onChange={setVon} className={inp} />
          </div>
          <div>
            <span className="block text-xs text-slate-500 dark:text-slate-400 mb-1">Bis</span>
            <DateInput value={bis} onChange={setBis} className={inp} />
          </div>
          {(['pdf', 'csv'] as const).map((f, i) => (
            <button
              key={f}
              type="button"
              onClick={async () => openUrl(await getKontoblattUrl(konto.id!, f, von || undefined, bis || undefined))}
              className={`${i === 0 ? 'ml-auto ' : ''}px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700`}
            >
              {f.toUpperCase()}
            </button>
          ))}
        </div>

        {data?.anfangsbestand_fehlt && (
          <p role="status" className="mx-6 mb-3 text-xs bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 text-amber-900 dark:text-amber-100 rounded-lg px-3 py-2">
            Anfangsbestand fehlt. Ohne ihn zeigt das Kontoblatt nur die Bewegungen, keinen Kontostand. Trag ihn über ✏️ beim Konto ein.
          </p>
        )}

        <div className="overflow-auto px-6 pb-5">
          {isLoading && <p className="text-sm text-slate-400">Lade…</p>}
          {error && <p className="text-sm text-red-600 dark:text-red-400">{(error as Error).message}</p>}
          {data && (
            <table className="w-full text-sm">
              <thead className="text-xs text-slate-500 dark:text-slate-400 text-left">
                <tr>
                  <th className="py-1.5 pr-3 font-medium">Datum</th>
                  <th className="py-1.5 pr-3 font-medium">Beleg-Nr.</th>
                  <th className="py-1.5 pr-3 font-medium">Beschreibung</th>
                  <th className="py-1.5 pr-3 font-medium text-right">Einnahme</th>
                  <th className="py-1.5 pr-3 font-medium text-right">Ausgabe</th>
                  <th className="py-1.5 font-medium text-right">Kontostand</th>
                </tr>
              </thead>
              <tbody className="text-slate-700 dark:text-slate-200">
                {data.anfangsstand != null && (
                  <tr className="border-t border-slate-100 dark:border-slate-700 text-slate-500 dark:text-slate-400">
                    <td className="py-1.5 pr-3">{data.von ? datumDe(data.von) : ''}</td>
                    <td />
                    <td className="py-1.5 pr-3">Anfangsbestand</td>
                    <td /><td />
                    <td className="py-1.5 text-right tabular-nums">{eur(data.anfangsstand)}</td>
                  </tr>
                )}
                {data.zeilen.map(z => (
                  <tr key={z.journal_id} className="border-t border-slate-100 dark:border-slate-700">
                    <td className="py-1.5 pr-3 whitespace-nowrap">{datumDe(z.datum)}</td>
                    <td className="py-1.5 pr-3 whitespace-nowrap">{z.belegnr}</td>
                    <td className="py-1.5 pr-3">{z.beschreibung}</td>
                    <td className="py-1.5 pr-3 text-right tabular-nums text-emerald-700 dark:text-emerald-400">{eur(z.einnahme)}</td>
                    <td className="py-1.5 pr-3 text-right tabular-nums text-red-600 dark:text-red-400">{eur(z.ausgabe)}</td>
                    <td className="py-1.5 text-right tabular-nums">{eur(z.saldo)}</td>
                  </tr>
                ))}
                {data.zeilen.length === 0 && (
                  <tr><td colSpan={6} className="py-4 text-center text-slate-400">Keine Bewegungen im Zeitraum</td></tr>
                )}
                {data.endstand != null && (
                  <tr className="border-t-2 border-slate-200 dark:border-slate-600 font-semibold">
                    <td colSpan={5} className="py-2 pr-3">Endbestand</td>
                    <td className="py-2 text-right tabular-nums">{eur(data.endstand)}</td>
                  </tr>
                )}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  )
}
