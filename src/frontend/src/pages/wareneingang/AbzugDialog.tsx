import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { abzugArtikel, type Artikel } from '../../api/client'
import { mengeFmt, zahl } from './mengen'

interface Props {
  artikel: Artikel
  onClose: () => void
}

/**
 * Manueller Lagerabzug mit Pflichtkommentar – für Schwund, Bruch, Eigenverbrauch.
 * Bewusst ohne Charge, Qualität oder Seriennummer: Menge plus Begründung genügt.
 */
export function AbzugDialog({ artikel, onClose }: Props) {
  const qc = useQueryClient()
  const [menge, setMenge] = useState('')
  const [kommentar, setKommentar] = useState('')
  const [fehler, setFehler] = useState<string | null>(null)

  const bestand = zahl(artikel.bestand_aktuell)
  const abzug = zahl(menge)
  const rest = bestand - abzug
  const zuViel = rest < 0 && !artikel.minusbestand_erlaubt

  const mutation = useMutation({
    mutationFn: () => {
      if (abzug <= 0) throw new Error('Bitte eine Menge größer als 0 eintragen.')
      if (!kommentar.trim()) throw new Error('Bitte einen Kommentar angeben.')
      return abzugArtikel(artikel.id as number, { menge: abzug, kommentar: kommentar.trim() })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['artikel'] })
      onClose()
    },
    onError: (e: Error) => setFehler(e.message),
  })

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 p-4 overflow-y-auto">
      <div className="w-full max-w-md bg-white dark:bg-slate-800 rounded-xl shadow-xl border border-slate-200 dark:border-slate-700 my-8">
        <div className="flex items-start justify-between px-5 py-4 border-b border-slate-200 dark:border-slate-700">
          <div>
            <h2 className="text-lg font-semibold text-slate-800 dark:text-slate-100">Abzug buchen</h2>
            <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">
              {artikel.bezeichnung} · Bestand {mengeFmt(artikel.bestand_aktuell)} {artikel.einheit}
            </p>
          </div>
          <button
            onClick={onClose}
            className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 text-xl leading-none px-2"
            aria-label="Schließen"
          >
            ×
          </button>
        </div>

        <div className="px-5 py-4 space-y-3">
          <label className="block text-sm text-slate-600 dark:text-slate-300">
            <span className="block mb-1">Menge</span>
            <input
              value={menge}
              onChange={e => setMenge(e.target.value)}
              inputMode="decimal"
              autoFocus
              placeholder="0"
              className="w-full text-right border border-slate-300 rounded-lg px-3 py-1.5 text-sm tabular-nums focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
            />
            {abzug > 0 && (
              <span className={`block mt-1 text-xs ${zuViel ? 'text-red-600' : 'text-slate-400'}`}>
                neuer Bestand: {mengeFmt(rest)} {artikel.einheit}
                {zuViel && ' – Minusbestand ist für diesen Artikel nicht erlaubt'}
              </span>
            )}
          </label>

          <label className="block text-sm text-slate-600 dark:text-slate-300">
            <span className="block mb-1">Kommentar (Pflicht)</span>
            <textarea
              value={kommentar}
              onChange={e => setKommentar(e.target.value)}
              rows={3}
              placeholder="z. B. Bruch beim Umlagern, Schwund, Eigenverbrauch"
              className="w-full border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
            />
          </label>

          {fehler && (
            <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg p-3 text-sm text-red-700 dark:text-red-300">
              {fehler}
            </div>
          )}
        </div>

        <div className="flex justify-end gap-2 px-5 py-4 border-t border-slate-200 dark:border-slate-700">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 text-sm rounded-lg border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700"
          >
            Abbrechen
          </button>
          <button
            type="button"
            onClick={() => { setFehler(null); mutation.mutate() }}
            disabled={mutation.isPending || abzug <= 0 || !kommentar.trim() || zuViel}
            className="px-4 py-2 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {mutation.isPending ? 'Buche…' : 'Abzug buchen'}
          </button>
        </div>
      </div>
    </div>
  )
}
