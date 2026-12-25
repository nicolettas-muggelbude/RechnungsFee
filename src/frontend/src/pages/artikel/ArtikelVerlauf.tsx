import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getArtikelVerlauf, type Artikel } from '../../api/client'
import { DateInput } from '../../components/DateInput'

const ARTEN = [
  { wert: '', label: 'alle Bewegungen' },
  { wert: 'abgang', label: 'Verkauf' },
  { wert: 'storno', label: 'Verkauf storniert' },
  { wert: 'korrektur', label: 'Bestandskorrektur' },
  { wert: 'kasse,kasse_storno', label: 'Kasse (helloCash)' },
]

function zahl(wert: string | number | null | undefined): number {
  if (wert === null || wert === undefined || wert === '') return 0
  const n = typeof wert === 'number' ? wert : parseFloat(String(wert).replace(',', '.'))
  return Number.isFinite(n) ? n : 0
}

function mengeFmt(wert: string | number | null | undefined): string {
  return new Intl.NumberFormat('de-DE', { maximumFractionDigits: 3 }).format(zahl(wert))
}

function datumFmt(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString('de-DE')
}

/** Bestandsverlauf eines Artikels – nutzt die vorhandenen Lagerbewegungen. */
export function ArtikelVerlauf({ artikel }: { artikel: Artikel }) {
  const [von, setVon] = useState('')
  const [bis, setBis] = useState('')
  const [art, setArt] = useState('')

  const { data, isLoading, error } = useQuery({
    queryKey: ['artikel-verlauf', artikel.id, von, bis, art],
    queryFn: () => getArtikelVerlauf(artikel.id, {
      von: von || undefined,
      bis: bis || undefined,
      art: art || undefined,
    }),
  })

  const abweichung = useMemo(() => {
    if (!data) return 0
    return zahl(data.bestand_aktuell) - zahl(data.endbestand)
  }, [data])

  // Korrektur-Kachel nur zeigen, wenn es im Zeitraum wirklich Korrekturen gab.
  const kacheln: [string, string, string][] = data ? [
    ['Anfang', data.anfangsbestand, ''],
    ['Abgang', data.abgang, zahl(data.storno_abgang) > 0 ? `${mengeFmt(data.storno_abgang)} storniert` : ''],
    ...(zahl(data.korrektur) !== 0
      ? [['Korrektur', data.korrektur, ''] as [string, string, string]]
      : []),
    ['Ende', data.endbestand, ''],
  ] : []

  function exportieren() {
    if (!data) return
    const kopf = ['Datum', 'Art', 'Menge', 'Bestand danach', 'Herkunft', 'Kommentar']
    const zeilen = data.eintraege.map(e => [
      datumFmt(e.datum), e.art_label, mengeFmt(e.menge), mengeFmt(e.bestand_danach),
      e.herkunft ?? '', e.kommentar ?? '',
    ])
    const csv = [kopf, ...zeilen]
      .map(z => z.map(f => `"${String(f).replace(/"/g, '""')}"`).join(';'))
      .join('\r\n')
    const blob = new Blob(['\uFEFF' + csv], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `artikel-${artikel.artikelnummer}-verlauf.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div>
      <div className="flex items-center justify-between mb-2">
        <p className="text-xs font-semibold text-slate-400 dark:text-slate-500 uppercase tracking-wide">
          Verlauf ({data?.eintraege.length ?? 0})
        </p>
        <button
          type="button"
          onClick={exportieren}
          disabled={!data || data.eintraege.length === 0}
          className="text-xs text-blue-600 dark:text-blue-400 hover:underline disabled:opacity-40 disabled:no-underline"
        >
          CSV
        </button>
      </div>

      <div className="flex flex-wrap items-end gap-2 mb-2">
        <label className="text-xs text-slate-500 dark:text-slate-400">
          <span className="block mb-0.5">von</span>
          <DateInput
            value={von}
            onChange={setVon}
            className="border border-slate-300 dark:border-slate-600 rounded-lg px-2 py-1 text-xs dark:bg-slate-700 dark:text-slate-100"
          />
        </label>
        <label className="text-xs text-slate-500 dark:text-slate-400">
          <span className="block mb-0.5">bis</span>
          <DateInput
            value={bis}
            onChange={setBis}
            className="border border-slate-300 dark:border-slate-600 rounded-lg px-2 py-1 text-xs dark:bg-slate-700 dark:text-slate-100"
          />
        </label>
        <label className="text-xs text-slate-500 dark:text-slate-400 flex-1 min-w-[9rem]">
          <span className="block mb-0.5">Art</span>
          <select
            value={art}
            onChange={e => setArt(e.target.value)}
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-2 py-1 text-xs dark:bg-slate-700 dark:text-slate-100"
          >
            {ARTEN.map(a => <option key={a.wert} value={a.wert}>{a.label}</option>)}
          </select>
        </label>
      </div>

      {error && (
        <p className="text-xs text-red-600 dark:text-red-400 mb-2">{(error as Error).message}</p>
      )}

      {data && (
        <div className={`grid ${kacheln.length === 4 ? 'grid-cols-4' : 'grid-cols-3'} gap-1.5 mb-2`}>
          {kacheln.map(([label, wert, hinweis]) => (
            <div key={label} className="bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg px-2 py-1.5">
              <p className="text-[10px] text-slate-500 dark:text-slate-400">{label}</p>
              <p className="text-xs font-semibold tabular-nums text-slate-800 dark:text-slate-100">
                {mengeFmt(wert)}
              </p>
              {hinweis && (
                <p className="text-[10px] text-amber-600 dark:text-amber-400 leading-tight">{hinweis}</p>
              )}
            </div>
          ))}
        </div>
      )}

      {abweichung !== 0 && (
        <p className="text-xs text-amber-600 dark:text-amber-400 mb-2">
          Bestand wurde ohne Bewegung korrigiert: {mengeFmt(abweichung)} {artikel.einheit}
        </p>
      )}

      {isLoading ? (
        <p className="text-xs text-slate-400 dark:text-slate-500">Lade…</p>
      ) : data && data.eintraege.length > 0 ? (
        <div className="border border-slate-200 dark:border-slate-700 rounded-lg overflow-hidden">
          <table className="w-full text-xs">
            <thead>
              <tr className="bg-slate-50 dark:bg-slate-700/50 text-[10px] uppercase tracking-wide text-slate-500 dark:text-slate-400">
                <th className="text-left px-2 py-1.5">Datum</th>
                <th className="text-left px-2 py-1.5">Art</th>
                <th className="text-right px-2 py-1.5">Menge</th>
                <th className="text-right px-2 py-1.5">Bestand</th>
              </tr>
            </thead>
            <tbody>
              {data.eintraege.map(e => (
                <tr key={e.id} className={`border-t border-slate-100 dark:border-slate-700/60 align-top ${
                  e.storniert ? 'opacity-60' : ''
                }`}>
                  <td className="px-2 py-1.5 tabular-nums text-slate-600 dark:text-slate-300 whitespace-nowrap">
                    {datumFmt(e.datum)}
                  </td>
                  <td className="px-2 py-1.5">
                    <div className={`text-slate-700 dark:text-slate-200 ${e.storniert ? 'line-through' : ''}`}>
                      {e.art_label}
                    </div>
                    {e.storniert && (
                      <div className="text-[10px] text-amber-600 dark:text-amber-400">storniert</div>
                    )}
                    {e.herkunft && <div className="text-[10px] text-slate-400">{e.herkunft}</div>}
                    {e.kommentar && <div className="text-[10px] text-slate-400 italic">{e.kommentar}</div>}
                  </td>
                  <td className={`px-2 py-1.5 text-right tabular-nums font-medium ${
                    e.storniert
                      ? 'text-slate-400 dark:text-slate-500 line-through'
                      : zahl(e.menge) > 0
                        ? 'text-emerald-700 dark:text-emerald-300'
                        : 'text-red-600 dark:text-red-400'
                  }`}>
                    {zahl(e.menge) > 0 ? '+' : ''}{mengeFmt(e.menge)}
                  </td>
                  <td className="px-2 py-1.5 text-right tabular-nums text-slate-700 dark:text-slate-200">
                    {mengeFmt(e.bestand_danach)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-xs text-slate-400 dark:text-slate-500">
          Keine Bewegungen im gewählten Zeitraum.
        </p>
      )}
    </div>
  )
}
