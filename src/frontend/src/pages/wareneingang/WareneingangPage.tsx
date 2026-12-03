import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  deleteWareneingangLieferschein, getWareneingangLieferschein, getWareneingangLieferscheine,
  storniereAnlieferung, type WareneingangLieferschein, type WareneingangStatus,
} from '../../api/client'
import { useMxAuto } from '../../hooks/useAnsicht'
import { AnkunftDialog } from './AnkunftDialog'
import { LieferscheinFormular } from './LieferscheinFormular'
import { datumFmt, mengeFmt, zahl } from './mengen'

const STATUS_LABEL: Record<WareneingangStatus, string> = {
  offen: 'offen',
  teilgeliefert: 'teilgeliefert',
  vollstaendig: 'vollständig',
}

const STATUS_KLASSE: Record<WareneingangStatus, string> = {
  offen: 'bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200',
  teilgeliefert: 'bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-200',
  vollstaendig: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/50 dark:text-emerald-200',
}

export function WareneingangPage() {
  const mxAuto = useMxAuto()
  const qc = useQueryClient()
  const [status, setStatus] = useState<string>('')
  const [suche, setSuche] = useState('')
  const [auswahl, setAuswahl] = useState<number | null>(null)
  const [formularOffen, setFormularOffen] = useState(false)
  const [bearbeiten, setBearbeiten] = useState<WareneingangLieferschein | null>(null)
  const [ankunftFuer, setAnkunftFuer] = useState<WareneingangLieferschein | null>(null)
  const [fehler, setFehler] = useState<string | null>(null)

  const { data: liste, isLoading, error } = useQuery({
    queryKey: ['wareneingang', status, suche],
    queryFn: () => getWareneingangLieferscheine({
      status: status || undefined,
      q: suche.trim() || undefined,
    }),
  })

  const { data: detail } = useQuery({
    queryKey: ['wareneingang', 'detail', auswahl],
    queryFn: () => getWareneingangLieferschein(auswahl as number),
    enabled: auswahl !== null,
  })

  const loeschen = useMutation({
    mutationFn: (id: number) => deleteWareneingangLieferschein(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['wareneingang'] })
      qc.invalidateQueries({ queryKey: ['wareneingang-offene'] })
      setAuswahl(null)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const storno = useMutation({
    mutationFn: ({ id, grund }: { id: number; grund: string }) => storniereAnlieferung(id, grund),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['wareneingang'] })
      qc.invalidateQueries({ queryKey: ['wareneingang-offene'] })
      qc.invalidateQueries({ queryKey: ['artikel'] })
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const zeilen = useMemo(() => liste ?? [], [liste])

  function stornoAnfragen(anlieferungId: number) {
    const grund = window.prompt('Grund für den Storno (Pflichtfeld):')
    if (!grund || !grund.trim()) return
    setFehler(null)
    storno.mutate({ id: anlieferungId, grund: grund.trim() })
  }

  return (
    <div className={`max-w-6xl ${mxAuto} px-6 py-8`}>
      <div className="flex flex-wrap items-start justify-between gap-3 mb-1">
        <div>
          <h1 className="text-2xl font-bold text-slate-800 dark:text-slate-100">Wareneingang</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
            Eingangslieferscheine deiner Lieferanten. Jede Ankunft – auch eine Teillieferung –
            wird sofort mit Datum, Menge und Qualität vermerkt und bucht den Lagerzugang.
          </p>
        </div>
        <button
          onClick={() => { setBearbeiten(null); setFormularOffen(true) }}
          className="px-4 py-2 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700"
        >
          + Eingangslieferschein
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-3 my-5">
        <select
          value={status}
          onChange={e => setStatus(e.target.value)}
          className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
        >
          <option value="">alle Status</option>
          <option value="offen">offen</option>
          <option value="teilgeliefert">teilgeliefert</option>
          <option value="vollstaendig">vollständig</option>
        </select>
        <input
          value={suche}
          onChange={e => setSuche(e.target.value)}
          placeholder="Lieferscheinnummer oder Lieferant"
          className="flex-1 min-w-[14rem] border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
        />
        {isLoading && <span className="text-sm text-slate-500 dark:text-slate-400">Lade…</span>}
      </div>

      {(error || fehler) && (
        <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-xl p-4 mb-5 text-sm text-red-700 dark:text-red-300">
          {(fehler ?? (error as Error)?.message)}
        </div>
      )}

      <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 overflow-hidden">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-slate-50 dark:bg-slate-700/50 border-b border-slate-200 dark:border-slate-700 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              <th className="text-left px-4 py-2">Eigene Nr.</th>
              <th className="text-left px-4 py-2">Lieferschein</th>
              <th className="text-left px-4 py-2">Lieferant</th>
              <th className="text-left px-4 py-2">Datum</th>
              <th className="text-left px-4 py-2">Status</th>
              <th className="text-right px-4 py-2">Offen</th>
              <th className="text-right px-4 py-2">Aktionen</th>
            </tr>
          </thead>
          <tbody>
            {zeilen.length === 0 && !isLoading && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500 dark:text-slate-400">
                  Noch keine Eingangslieferscheine erfasst.
                </td>
              </tr>
            )}
            {zeilen.map(ls => (
              <tr
                key={ls.id}
                onClick={() => setAuswahl(ls.id)}
                className={`border-t border-slate-100 dark:border-slate-700/60 cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-700/40 ${
                  auswahl === ls.id ? 'bg-blue-50 dark:bg-slate-700/60' : ''
                }`}
              >
                <td className="px-4 py-2 text-slate-600 dark:text-slate-300 tabular-nums">
                  {ls.eigene_nummer ?? '–'}
                </td>
                <td className="px-4 py-2 text-slate-800 dark:text-slate-100">{ls.lieferscheinnummer}</td>
                <td className="px-4 py-2 text-slate-600 dark:text-slate-300">{ls.lieferant_name ?? '–'}</td>
                <td className="px-4 py-2 text-slate-600 dark:text-slate-300 tabular-nums">{datumFmt(ls.datum)}</td>
                <td className="px-4 py-2">
                  <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_KLASSE[ls.status]}`}>
                    {STATUS_LABEL[ls.status]}
                  </span>
                  {ls.ueberliefert && (
                    <span className="ml-1 inline-block px-2 py-0.5 rounded-full text-xs font-medium bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-200">
                      überliefert
                    </span>
                  )}
                </td>
                <td className="px-4 py-2 text-right tabular-nums text-slate-700 dark:text-slate-200">
                  {zahl(ls.offene_menge) > 0 ? mengeFmt(ls.offene_menge) : '–'}
                </td>
                <td className="px-4 py-2 text-right whitespace-nowrap">
                  {ls.status !== 'vollstaendig' && (
                    <button
                      onClick={e => { e.stopPropagation(); setAnkunftFuer(ls) }}
                      className="text-xs px-2 py-1 rounded-lg bg-emerald-600 text-white hover:bg-emerald-700"
                    >
                      Ankunft
                    </button>
                  )}
                  <button
                    onClick={e => { e.stopPropagation(); setBearbeiten(ls); setFormularOffen(true) }}
                    className="ml-1 text-xs px-2 py-1 rounded-lg border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700"
                  >
                    Ändern
                  </button>
                  <button
                    onClick={e => {
                      e.stopPropagation()
                      if (window.confirm(`Eingangslieferschein ${ls.lieferscheinnummer} löschen?`)) {
                        setFehler(null)
                        loeschen.mutate(ls.id)
                      }
                    }}
                    className="ml-1 text-xs px-2 py-1 rounded-lg border border-slate-300 dark:border-slate-600 text-slate-500 hover:text-red-600"
                  >
                    Löschen
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {detail && (
        <div className="mt-6 bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-5">
          <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
            <div>
              <h2 className="text-lg font-semibold text-slate-800 dark:text-slate-100">
                {detail.eigene_nummer ? `${detail.eigene_nummer} · ` : ''}{detail.lieferscheinnummer}
              </h2>
              <p className="text-sm text-slate-500 dark:text-slate-400">
                {detail.lieferant_name ?? '–'} · {datumFmt(detail.datum)} · {STATUS_LABEL[detail.status]}
                {zahl(detail.offene_menge) > 0 ? ` · offen: ${mengeFmt(detail.offene_menge)}` : ''}
              </p>
            </div>
            {detail.status !== 'vollstaendig' && (
              <button
                onClick={() => setAnkunftFuer(detail)}
                className="px-3 py-1.5 text-sm rounded-lg bg-emerald-600 text-white hover:bg-emerald-700"
              >
                Ankunft vermerken
              </button>
            )}
          </div>

          <div className="overflow-x-auto border border-slate-200 dark:border-slate-700 rounded-lg mb-5">
            <table className="w-full text-sm">
              <thead>
                <tr className="bg-slate-50 dark:bg-slate-700/50 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  <th className="text-left px-3 py-2">Pos.</th>
                  <th className="text-left px-3 py-2">Artikel</th>
                  <th className="text-right px-3 py-2">Soll</th>
                  <th className="text-right px-3 py-2">Geliefert</th>
                  <th className="text-right px-3 py-2">Offen</th>
                </tr>
              </thead>
              <tbody>
                {detail.positionen.map(p => (
                  <tr key={p.id} className="border-t border-slate-100 dark:border-slate-700/60">
                    <td className="px-3 py-2 text-slate-500 dark:text-slate-400">{p.position_nr}</td>
                    <td className="px-3 py-2">
                      <div className="text-slate-800 dark:text-slate-100">{p.beschreibung}</div>
                      {p.artikelnummer && <div className="text-xs text-slate-400">{p.artikelnummer}</div>}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                      {mengeFmt(p.menge_soll)} {p.einheit}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                      {mengeFmt(p.geliefert)}
                    </td>
                    <td className={`px-3 py-2 text-right tabular-nums font-medium ${
                      zahl(p.offen) > 0 ? 'text-amber-700 dark:text-amber-300' : 'text-emerald-700 dark:text-emerald-300'
                    }`}>
                      {mengeFmt(p.offen)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200 mb-2">
            Anlieferungen ({detail.anlieferungen.length})
          </h3>
          {detail.anlieferungen.length === 0 ? (
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Noch keine Ankunft vermerkt.
            </p>
          ) : (
            <ul className="space-y-2">
              {detail.anlieferungen.map(a => (
                <li
                  key={a.id}
                  className={`border rounded-lg px-3 py-2 text-sm ${
                    a.storniert
                      ? 'border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-700/30 opacity-70'
                      : 'border-slate-200 dark:border-slate-700'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-slate-700 dark:text-slate-200">
                      <span className="font-medium tabular-nums">{datumFmt(a.ankunftsdatum)}</span>
                      {' · '}
                      {a.positionen.map(p => `${mengeFmt(p.menge)} (Pos. ${p.position_nr})`).join(', ')}
                      {a.notiz ? ` · ${a.notiz}` : ''}
                      {a.storniert && (
                        <span className="ml-2 text-xs px-2 py-0.5 rounded-full bg-red-100 text-red-700 dark:bg-red-900/50 dark:text-red-300">
                          storniert{a.storno_grund ? `: ${a.storno_grund}` : ''}
                        </span>
                      )}
                    </div>
                    {!a.storniert && (
                      <button
                        onClick={() => stornoAnfragen(a.id)}
                        className="text-xs px-2 py-1 rounded-lg border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:text-red-600"
                      >
                        Stornieren
                      </button>
                    )}
                  </div>
                  {a.positionen.some(p => p.charge || p.seriennummer || p.qualitaet !== 'ok') && (
                    <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                      {a.positionen
                        .filter(p => p.charge || p.seriennummer || p.qualitaet !== 'ok')
                        .map(p => [
                          p.charge ? `Charge ${p.charge}` : null,
                          p.seriennummer ? `SN ${p.seriennummer}` : null,
                          p.qualitaet !== 'ok' ? `Qualität: ${p.qualitaet}` : null,
                          p.qualitaetsvermerk,
                        ].filter(Boolean).join(' · '))
                        .join(' | ')}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {formularOffen && (
        <LieferscheinFormular
          lieferschein={bearbeiten}
          onClose={() => { setFormularOffen(false); setBearbeiten(null) }}
        />
      )}
      {ankunftFuer && (
        <AnkunftDialog
          lieferschein={ankunftFuer}
          onClose={() => setAnkunftFuer(null)}
        />
      )}
    </div>
  )
}
