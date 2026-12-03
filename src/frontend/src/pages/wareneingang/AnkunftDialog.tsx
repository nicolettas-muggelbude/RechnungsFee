import { useMemo, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import {
  erfasseAnlieferung, type AnlieferungPositionEingabe, type WareneingangLieferschein,
  type WareneingangQualitaet,
} from '../../api/client'
import { DateInput } from '../../components/DateInput'
import { mengeFmt, zahl } from './mengen'

interface Props {
  lieferschein: WareneingangLieferschein
  onClose: () => void
}

type Zeile = {
  position_id: number
  menge: string
  charge: string
  seriennummer: string
  qualitaet: WareneingangQualitaet
  qualitaetsvermerk: string
  bemerkung: string
}

function heute(): string {
  return new Date().toISOString().slice(0, 10)
}

/**
 * Eine Ankunft erfassen – auch als Teillieferung. Vorbelegt ist je Position die noch offene
 * Menge; „Rest übernehmen" setzt sie zurück, „Nur diese Position" leert die anderen.
 */
export function AnkunftDialog({ lieferschein, onClose }: Props) {
  const qc = useQueryClient()
  const [datum, setDatum] = useState(heute())
  const [notiz, setNotiz] = useState('')
  const [fehler, setFehler] = useState<string | null>(null)
  const [zeilen, setZeilen] = useState<Zeile[]>(() =>
    lieferschein.positionen.map(p => ({
      position_id: p.id,
      menge: zahl(p.offen) > 0 ? String(zahl(p.offen)) : '',
      charge: '',
      seriennummer: '',
      qualitaet: 'ok' as WareneingangQualitaet,
      qualitaetsvermerk: '',
      bemerkung: '',
    })),
  )

  const positionen = useMemo(
    () => new Map(lieferschein.positionen.map(p => [p.id, p])),
    [lieferschein.positionen],
  )

  const summe = zeilen.reduce((s, z) => s + zahl(z.menge), 0)
  const offenGesamt = lieferschein.positionen.reduce((s, p) => s + zahl(p.offen), 0)

  function setZeile(id: number, feld: keyof Zeile, wert: string) {
    setZeilen(vorher => vorher.map(z => (z.position_id === id ? { ...z, [feld]: wert } : z)))
  }

  function restUebernehmen() {
    setZeilen(vorher => vorher.map(z => {
      const p = positionen.get(z.position_id)
      return { ...z, menge: p && zahl(p.offen) > 0 ? String(zahl(p.offen)) : '' }
    }))
  }

  function nurDiese(id: number) {
    setZeilen(vorher => vorher.map(z => {
      if (z.position_id === id) return z
      return { ...z, menge: '' }
    }))
  }

  const mutation = useMutation({
    mutationFn: () => {
      const eintraege: AnlieferungPositionEingabe[] = zeilen
        .filter(z => zahl(z.menge) > 0)
        .map(z => ({
          wareneingang_position_id: z.position_id,
          menge: zahl(z.menge),
          charge: z.charge.trim() || null,
          seriennummer: z.seriennummer.trim() || null,
          qualitaet: z.qualitaet,
          qualitaetsvermerk: z.qualitaetsvermerk.trim() || null,
          bemerkung: z.bemerkung.trim() || null,
        }))
      if (eintraege.length === 0) throw new Error('Bitte mindestens eine Menge größer als 0 erfassen.')
      return erfasseAnlieferung(lieferschein.id, {
        ankunftsdatum: datum,
        notiz: notiz.trim() || null,
        positionen: eintraege,
      })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['wareneingang'] })
      qc.invalidateQueries({ queryKey: ['wareneingang-offene'] })
      qc.invalidateQueries({ queryKey: ['artikel'] })
      onClose()
    },
    onError: (e: Error) => setFehler(e.message),
  })

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 p-4 overflow-y-auto">
      <div className="w-full max-w-4xl bg-white dark:bg-slate-800 rounded-xl shadow-xl border border-slate-200 dark:border-slate-700 my-8">
        <div className="flex items-start justify-between px-5 py-4 border-b border-slate-200 dark:border-slate-700">
          <div>
            <h2 className="text-lg font-semibold text-slate-800 dark:text-slate-100">
              Ankunft vermerken
            </h2>
            <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">
              {lieferschein.eigene_nummer ? `${lieferschein.eigene_nummer} · ` : ''}
              {lieferschein.lieferscheinnummer}
              {lieferschein.lieferant_name ? ` · ${lieferschein.lieferant_name}` : ''}
              {' · '}offen: {mengeFmt(offenGesamt)}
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

        <div className="px-5 py-4 space-y-4">
          <div className="flex flex-wrap items-end gap-3">
            <label className="text-sm text-slate-600 dark:text-slate-300">
              <span className="block mb-1">Ankunftsdatum</span>
              <DateInput
                value={datum}
                onChange={setDatum}
                max={heute()}
                className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
              />
            </label>
            <label className="text-sm text-slate-600 dark:text-slate-300 flex-1 min-w-[16rem]">
              <span className="block mb-1">Notiz zur Anlieferung</span>
              <input
                value={notiz}
                onChange={e => setNotiz(e.target.value)}
                placeholder="z. B. Spedition, Palette 2 von 3"
                className="w-full border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
              />
            </label>
            <button
              type="button"
              onClick={restUebernehmen}
              className="px-3 py-1.5 text-sm rounded-lg border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700"
            >
              Rest übernehmen
            </button>
          </div>

          <div className="overflow-x-auto border border-slate-200 dark:border-slate-700 rounded-lg">
            <table className="w-full text-sm">
              <thead>
                <tr className="bg-slate-50 dark:bg-slate-700/50 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  <th className="text-left px-3 py-2">Pos.</th>
                  <th className="text-left px-3 py-2">Artikel</th>
                  <th className="text-right px-3 py-2">Soll</th>
                  <th className="text-right px-3 py-2">Geliefert</th>
                  <th className="text-right px-3 py-2">Offen</th>
                  <th className="text-right px-3 py-2">Jetzt</th>
                  <th className="text-left px-3 py-2">Charge / SN</th>
                  <th className="text-left px-3 py-2">Qualität</th>
                </tr>
              </thead>
              <tbody>
                {zeilen.map(z => {
                  const p = positionen.get(z.position_id)
                  if (!p) return null
                  const jetzt = zahl(z.menge)
                  const restNachher = zahl(p.offen) - jetzt
                  return (
                    <tr key={z.position_id} className="border-t border-slate-100 dark:border-slate-700/60 align-top">
                      <td className="px-3 py-2 text-slate-500 dark:text-slate-400">{p.position_nr}</td>
                      <td className="px-3 py-2">
                        <div className="text-slate-800 dark:text-slate-100">{p.beschreibung}</div>
                        {p.artikelnummer && (
                          <div className="text-xs text-slate-400">{p.artikelnummer}</div>
                        )}
                        <button
                          type="button"
                          onClick={() => nurDiese(z.position_id)}
                          className="text-xs text-blue-600 hover:underline mt-0.5"
                        >
                          nur diese Position
                        </button>
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                        {mengeFmt(p.menge_soll)} {p.einheit}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                        {mengeFmt(p.geliefert)}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums font-medium text-slate-800 dark:text-slate-100">
                        {mengeFmt(p.offen)}
                      </td>
                      <td className="px-3 py-2 text-right">
                        <input
                          value={z.menge}
                          onChange={e => setZeile(z.position_id, 'menge', e.target.value)}
                          inputMode="decimal"
                          className="w-20 text-right border border-slate-300 rounded-lg px-2 py-1 text-sm tabular-nums focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
                        />
                        {jetzt > 0 && (
                          <div className={`text-xs mt-0.5 ${restNachher < 0 ? 'text-amber-600' : 'text-slate-400'}`}>
                            {restNachher < 0
                              ? `${mengeFmt(-restNachher)} über`
                              : `Rest ${mengeFmt(restNachher)}`}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-2">
                        <input
                          value={z.charge}
                          onChange={e => setZeile(z.position_id, 'charge', e.target.value)}
                          placeholder={p.charge_pflicht ? 'Charge (Pflicht)' : 'Charge'}
                          className={`w-28 border rounded-lg px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 ${
                            p.charge_pflicht && !z.charge.trim()
                              ? 'border-amber-400 dark:border-amber-500'
                              : 'border-slate-300 dark:border-slate-600'
                          }`}
                        />
                        <input
                          value={z.seriennummer}
                          onChange={e => setZeile(z.position_id, 'seriennummer', e.target.value)}
                          placeholder={p.seriennummer_pflicht ? 'SN (Pflicht)' : 'SN'}
                          className={`w-28 mt-1 border rounded-lg px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 ${
                            p.seriennummer_pflicht && !z.seriennummer.trim()
                              ? 'border-amber-400 dark:border-amber-500'
                              : 'border-slate-300 dark:border-slate-600'
                          }`}
                        />
                      </td>
                      <td className="px-3 py-2">
                        <select
                          value={z.qualitaet}
                          onChange={e => setZeile(z.position_id, 'qualitaet', e.target.value)}
                          className="border border-slate-300 rounded-lg px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
                        >
                          <option value="ok">einwandfrei</option>
                          <option value="mangel">Mangel</option>
                          <option value="gesperrt">gesperrt</option>
                        </select>
                        {z.qualitaet !== 'ok' && (
                          <input
                            value={z.qualitaetsvermerk}
                            onChange={e => setZeile(z.position_id, 'qualitaetsvermerk', e.target.value)}
                            placeholder="Vermerk"
                            className="w-32 mt-1 border border-slate-300 rounded-lg px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
                          />
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          {fehler && (
            <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg p-3 text-sm text-red-700 dark:text-red-300">
              {fehler}
            </div>
          )}
        </div>

        <div className="flex items-center justify-between gap-3 px-5 py-4 border-t border-slate-200 dark:border-slate-700">
          <div className="text-sm text-slate-600 dark:text-slate-300">
            Ankunft: <span className="font-medium tabular-nums">{mengeFmt(summe)}</span>
            {summe > offenGesamt && (
              <span className="ml-2 text-amber-600">Überlieferung</span>
            )}
          </div>
          <div className="flex gap-2">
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
              disabled={mutation.isPending || summe <= 0}
              className="px-4 py-2 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50"
            >
              {mutation.isPending ? 'Speichere…' : 'Ankunft buchen'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
