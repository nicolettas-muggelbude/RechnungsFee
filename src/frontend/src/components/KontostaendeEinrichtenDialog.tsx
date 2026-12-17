// Issue #670: Beim Einschalten der Kontostände die Anfangsbestände der Zahlungskonten erfassen.
// Stichtag-Vorschlag: Beginn des laufenden Wirtschaftsjahres. Leere Zeilen bleiben ohne
// Anfangsbestand (Kontoblatt zeigt dann „Anfangsbestand fehlt“), nachtragen unter Einstellungen → Konten.
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getKonten, updateKonto, type Konto } from '../api/client'
import { DateInput } from './DateInput'

const KONTOART_LABEL: Record<string, string> = {
  bank: 'Bankkonto',
  zahlungsdienstleister: 'Zahlungsdienstleister',
  kasse: 'Kassensystem',
}

/** Beginn des Wirtschaftsjahres, in dem heute liegt (Monat 1–12 aus den Stammdaten) */
function wirtschaftsjahrBeginn(monat: number, heute = new Date()): string {
  const m = Math.min(Math.max(monat || 1, 1), 12)
  const jahr = heute.getMonth() + 1 >= m ? heute.getFullYear() : heute.getFullYear() - 1
  return `${jahr}-${String(m).padStart(2, '0')}-01`
}

type Zeile = { betrag: string; datum: string }

export function KontostaendeEinrichtenDialog({ wjBeginnMonat, onFertig, onAbbrechen }: {
  /** Erster Monat des Wirtschaftsjahres (1 = Kalenderjahr) */
  wjBeginnMonat: number
  onFertig: () => void
  onAbbrechen: () => void
}) {
  const stichtagVorschlag = wirtschaftsjahrBeginn(wjBeginnMonat)
  const qc = useQueryClient()
  const { data: konten = [], isLoading } = useQuery({ queryKey: ['konten', 'aktiv'], queryFn: getKonten })
  const [werte, setWerte] = useState<Record<number, Zeile>>({})
  const [fehler, setFehler] = useState<string | null>(null)

  const zeile = (k: Konto): Zeile => werte[k.id!] ?? {
    betrag: k.anfangsbestand != null ? String(k.anfangsbestand).replace('.', ',') : '',
    datum: k.anfangsbestand_datum ?? stichtagVorschlag,
  }
  const setze = (k: Konto, teil: Partial<Zeile>) =>
    setWerte(w => ({ ...w, [k.id!]: { ...zeile(k), ...teil } }))

  const speichern = useMutation({
    mutationFn: async () => {
      for (const k of konten) {
        const z = zeile(k)
        const betrag = z.betrag.trim().replace(/\./g, '').replace(',', '.')
        if (!betrag) continue
        if (isNaN(Number(betrag))) throw new Error(`${k.name}: Betrag ist keine Zahl.`)
        if (!z.datum) throw new Error(`${k.name}: Bitte einen Stichtag angeben.`)
        await updateKonto(k.id!, { anfangsbestand: Number(betrag).toFixed(2), anfangsbestand_datum: z.datum })
      }
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['konten'] })
      qc.invalidateQueries({ queryKey: ['kontostaende'] })
      onFertig()
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const inp = 'w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm dark:bg-slate-700 dark:text-slate-100'

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="kontostaende-titel"
      onKeyDown={(e) => { if (e.key === 'Escape') onAbbrechen() }}
    >
      <div className="bg-white dark:bg-slate-800 rounded-xl shadow-xl border border-slate-200 dark:border-slate-700 w-full max-w-2xl max-h-[90vh] overflow-y-auto p-6">
        <p id="kontostaende-titel" className="font-semibold text-slate-800 dark:text-slate-100 mb-2">
          Anfangsbestände der Konten
        </p>
        <p className="text-sm text-slate-600 dark:text-slate-300 mb-4">
          Trag je Konto den Stand zu Beginn des Stichtags ein, also den Endstand des Vortags laut
          Kontoauszug. Buchungen vor dem Stichtag zählen nicht in den Kontostand. Ein leeres Feld kannst
          du später unter Einstellungen → Konten nachtragen. Die Barkasse hat ihren eigenen Kassenbestand.
        </p>

        {isLoading && <p className="text-sm text-slate-400">Lade…</p>}
        {!isLoading && konten.length === 0 && (
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Noch keine Konten angelegt. Leg sie unter Einstellungen → Konten an, dort fragt RechnungsFee auch den Anfangsbestand ab.
          </p>
        )}

        <div className="space-y-3">
          {konten.map(k => {
            const z = zeile(k)
            return (
              <div key={k.id} className="grid grid-cols-1 sm:grid-cols-[1fr_9rem_9rem] gap-2 items-end">
                <div>
                  <p className="text-sm font-medium text-slate-700 dark:text-slate-200">{k.name}</p>
                  <p className="text-xs text-slate-400 dark:text-slate-500">{KONTOART_LABEL[k.kontoart] ?? k.kontoart}</p>
                </div>
                <div>
                  <span className="block text-xs text-slate-500 dark:text-slate-400 mb-1">Stichtag</span>
                  <DateInput value={z.datum} onChange={v => setze(k, { datum: v })} className={inp} />
                </div>
                <div>
                  <label htmlFor={`ab-betrag-${k.id}`} className="block text-xs text-slate-500 dark:text-slate-400 mb-1">Stand (€)</label>
                  <input
                    id={`ab-betrag-${k.id}`}
                    type="text"
                    inputMode="decimal"
                    value={z.betrag}
                    onChange={e => setze(k, { betrag: e.target.value })}
                    placeholder="z. B. 1.234,56"
                    className={`${inp} text-right`}
                  />
                </div>
              </div>
            )
          })}
        </div>

        {fehler && <p className="text-sm text-red-600 dark:text-red-400 mt-3">{fehler}</p>}

        <div className="flex flex-wrap justify-end gap-2 mt-5">
          <button
            type="button"
            onClick={onAbbrechen}
            className="px-4 py-2 text-sm rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700"
          >
            Abbrechen
          </button>
          <button
            type="button"
            onClick={() => { setFehler(null); speichern.mutate() }}
            disabled={speichern.isPending}
            className="px-4 py-2 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700 font-medium disabled:opacity-50"
          >
            {speichern.isPending ? 'Speichert…' : 'Speichern und einschalten'}
          </button>
        </div>
      </div>
    </div>
  )
}
