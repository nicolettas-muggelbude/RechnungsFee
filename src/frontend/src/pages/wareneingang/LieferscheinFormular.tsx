import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createWareneingangLieferschein, getLieferanten, getRechnungPositionenFuerWareneingang,
  getWareneingangRechnungen, updateWareneingangLieferschein,
  type WareneingangLieferschein, type WareneingangPositionEingabe,
} from '../../api/client'
import { ArtikelAutocomplete } from '../../components/ArtikelAutocomplete'
import { DateInput } from '../../components/DateInput'
import { EinheitAuswahl } from '../../components/EinheitAuswahl'
import { datumFmt, mengeFmt, zahl } from './mengen'

interface Props {
  lieferschein?: WareneingangLieferschein | null
  onClose: () => void
}

type Zeile = {
  key: number
  artikel_id: number | null
  beschreibung: string
  menge_soll: string
  einheit: string
}

let naechsterKey = 1
function neueZeile(): Zeile {
  return { key: naechsterKey++, artikel_id: null, beschreibung: '', menge_soll: '', einheit: 'Stück' }
}

function heute(): string {
  return new Date().toISOString().slice(0, 10)
}

/** Eingangslieferschein anlegen oder ändern – Kopf und Sollpositionen. */
export function LieferscheinFormular({ lieferschein, onClose }: Props) {
  const qc = useQueryClient()
  const bearbeiten = !!lieferschein
  const [nummer, setNummer] = useState(lieferschein?.lieferscheinnummer ?? '')
  const [lieferantId, setLieferantId] = useState<string>(
    lieferschein?.lieferant_id ? String(lieferschein.lieferant_id) : '',
  )
  const [datum, setDatum] = useState(lieferschein?.datum ?? heute())
  const [notizen, setNotizen] = useState(lieferschein?.notizen ?? '')
  const [fehler, setFehler] = useState<string | null>(null)
  const [zeilen, setZeilen] = useState<Zeile[]>(() =>
    lieferschein && lieferschein.positionen.length > 0
      ? lieferschein.positionen.map(p => ({
          key: naechsterKey++,
          artikel_id: p.artikel_id ?? null,
          beschreibung: p.beschreibung,
          menge_soll: String(zahl(p.menge_soll)),
          einheit: p.einheit,
        }))
      : [neueZeile()],
  )

  // Positionsübernahme aus einer Eingangsrechnung
  const [rechnungenOffen, setRechnungenOffen] = useState(false)
  const [alleLieferanten, setAlleLieferanten] = useState(false)
  const [rechnungId, setRechnungId] = useState<string>('')

  const { data: lieferanten } = useQuery({ queryKey: ['lieferanten'], queryFn: getLieferanten })

  const { data: rechnungen, isLoading: rechnungenLaden } = useQuery({
    queryKey: ['wareneingang-rechnungen', lieferantId, alleLieferanten],
    queryFn: () => getWareneingangRechnungen(
      !alleLieferanten && lieferantId ? { lieferant_id: Number(lieferantId) } : undefined,
    ),
    enabled: rechnungenOffen,
  })

  const uebernehmen = useMutation({
    mutationFn: (id: number) => getRechnungPositionenFuerWareneingang(id),
    onSuccess: (positionen) => {
      if (positionen.length === 0) {
        setFehler('Diese Rechnung hat keine Positionen.')
        return
      }
      setZeilen(positionen.map(p => ({
        key: naechsterKey++,
        artikel_id: p.artikel_id ?? null,
        beschreibung: p.beschreibung,
        menge_soll: String(zahl(p.menge)),
        einheit: p.einheit,
      })))
      setFehler(null)
      setRechnungenOffen(false)
      setRechnungId('')
    },
    onError: (e: Error) => setFehler(e.message),
  })

  function setZeile(key: number, feld: keyof Zeile, wert: string | number | null) {
    setZeilen(vorher => vorher.map(z => (z.key === key ? { ...z, [feld]: wert } : z)))
  }

  const mutation = useMutation({
    mutationFn: () => {
      if (!nummer.trim()) throw new Error('Bitte die Lieferscheinnummer des Lieferanten eintragen.')
      if (!lieferantId) throw new Error('Bitte einen Lieferanten wählen.')
      const positionen: WareneingangPositionEingabe[] = zeilen
        .filter(z => z.beschreibung.trim() && zahl(z.menge_soll) > 0)
        .map(z => ({
          artikel_id: z.artikel_id,
          beschreibung: z.beschreibung.trim(),
          menge_soll: zahl(z.menge_soll),
          einheit: z.einheit || 'Stück',
        }))
      if (positionen.length === 0) {
        throw new Error('Bitte mindestens eine Position mit Beschreibung und Sollmenge erfassen.')
      }
      const daten = {
        lieferscheinnummer: nummer.trim(),
        lieferant_id: Number(lieferantId),
        datum,
        notizen: notizen.trim() || null,
        positionen,
      }
      return bearbeiten && lieferschein
        ? updateWareneingangLieferschein(lieferschein.id, daten)
        : createWareneingangLieferschein(daten)
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['wareneingang'] })
      qc.invalidateQueries({ queryKey: ['wareneingang-offene'] })
      onClose()
    },
    onError: (e: Error) => setFehler(e.message),
  })

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 p-4 overflow-y-auto">
      <div className="w-full max-w-3xl bg-white dark:bg-slate-800 rounded-xl shadow-xl border border-slate-200 dark:border-slate-700 my-8">
        <div className="flex items-start justify-between px-5 py-4 border-b border-slate-200 dark:border-slate-700">
          <div>
            <h2 className="text-lg font-semibold text-slate-800 dark:text-slate-100">
              {bearbeiten ? 'Eingangslieferschein ändern' : 'Eingangslieferschein anlegen'}
            </h2>
            <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">
              Sollmengen laut Lieferantenpapier – die Ankünfte werden danach einzeln vermerkt.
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
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <label className="text-sm text-slate-600 dark:text-slate-300">
              <span className="block mb-1">Lieferscheinnr. Lieferant</span>
              <input
                value={nummer}
                onChange={e => setNummer(e.target.value)}
                className="w-full border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
              />
            </label>
            <label className="text-sm text-slate-600 dark:text-slate-300">
              <span className="block mb-1">Lieferant</span>
              <select
                value={lieferantId}
                onChange={e => setLieferantId(e.target.value)}
                className="w-full border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
              >
                <option value="">– wählen –</option>
                {(lieferanten ?? []).map(l => (
                  <option key={l.id} value={l.id}>{l.firmenname}</option>
                ))}
              </select>
            </label>
            <label className="text-sm text-slate-600 dark:text-slate-300">
              <span className="block mb-1">Lieferscheindatum</span>
              <DateInput
                value={datum}
                onChange={setDatum}
                className="w-full border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
              />
            </label>
          </div>

          <div className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">Positionen</span>
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={() => setRechnungenOffen(v => !v)}
                  className="text-sm text-slate-600 dark:text-slate-300 hover:text-blue-600 dark:hover:text-blue-400"
                >
                  {rechnungenOffen ? 'Rechnungsauswahl schließen' : 'Positionen aus Rechnung übernehmen'}
                </button>
                <button
                  type="button"
                  onClick={() => setZeilen(v => [...v, neueZeile()])}
                  className="text-sm text-blue-600 hover:underline"
                >
                  + Position
                </button>
              </div>
            </div>

            {rechnungenOffen && (
              <div className="border border-slate-200 dark:border-slate-700 rounded-lg p-3 bg-slate-50 dark:bg-slate-700/30 space-y-2">
                <div className="flex flex-wrap items-center gap-3">
                  <select
                    value={rechnungId}
                    onChange={e => setRechnungId(e.target.value)}
                    className="flex-1 min-w-[16rem] border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
                  >
                    <option value="">
                      {rechnungenLaden ? 'Lade Rechnungen…' : '– Eingangsrechnung wählen –'}
                    </option>
                    {(rechnungen ?? []).map(r => (
                      <option key={r.id} value={r.id}>
                        {datumFmt(r.datum)} · {r.externe_belegnr || r.rechnungsnummer || `#${r.id}`}
                        {r.lieferant_name ? ` · ${r.lieferant_name}` : ''}
                        {` · ${r.positionen_anzahl} Pos. · ${mengeFmt(r.brutto_gesamt)} €`}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={!rechnungId || uebernehmen.isPending}
                    onClick={() => { setFehler(null); uebernehmen.mutate(Number(rechnungId)) }}
                    className="px-3 py-1.5 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50"
                  >
                    {uebernehmen.isPending ? 'Übernehme…' : 'Übernehmen'}
                  </button>
                </div>
                <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
                  <input
                    type="checkbox"
                    checked={alleLieferanten}
                    onChange={e => setAlleLieferanten(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-slate-300 text-blue-600"
                  />
                  alle Lieferanten zeigen
                  {!alleLieferanten && !lieferantId && (
                    <span className="text-amber-600 dark:text-amber-400">
                      – ohne gewählten Lieferanten nur über „alle Lieferanten" sichtbar
                    </span>
                  )}
                </label>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Die übernommenen Positionen ersetzen die aktuellen Zeilen. Mengen und Einheiten
                  kommen aus der Rechnung und bleiben änderbar.
                </p>
              </div>
            )}

            {zeilen.map(z => (
              <div key={z.key} className="flex flex-wrap items-start gap-2">
                <div className="flex-1 min-w-[14rem]">
                  <ArtikelAutocomplete
                    value={z.beschreibung}
                    onChange={v => setZeile(z.key, 'beschreibung', v)}
                    onArtikelWahl={a => {
                      setZeilen(vorher => vorher.map(x => x.key === z.key
                        ? { ...x, artikel_id: a.id, beschreibung: a.bezeichnung, einheit: a.einheit }
                        : x))
                    }}
                    placeholder="Beschreibung / Artikel"
                    inputClassName="w-full border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
                  />
                </div>
                <input
                  value={z.menge_soll}
                  onChange={e => setZeile(z.key, 'menge_soll', e.target.value)}
                  inputMode="decimal"
                  placeholder="Soll"
                  className="w-24 text-right border border-slate-300 rounded-lg px-2 py-1.5 text-sm tabular-nums focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
                />
                <EinheitAuswahl
                  value={z.einheit}
                  onChange={v => setZeile(z.key, 'einheit', v)}
                  kompakt
                  nurLieferbare
                  className="w-28"
                />
                <button
                  type="button"
                  onClick={() => setZeilen(v => (v.length > 1 ? v.filter(x => x.key !== z.key) : v))}
                  className="px-2 py-1.5 text-slate-400 hover:text-red-600"
                  aria-label="Position entfernen"
                >
                  ×
                </button>
              </div>
            ))}
          </div>

          <label className="block text-sm text-slate-600 dark:text-slate-300">
            <span className="block mb-1">Notizen</span>
            <textarea
              value={notizen}
              onChange={e => setNotizen(e.target.value)}
              rows={2}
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
            disabled={mutation.isPending}
            className="px-4 py-2 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {mutation.isPending ? 'Speichere…' : 'Speichern'}
          </button>
        </div>
      </div>
    </div>
  )
}
