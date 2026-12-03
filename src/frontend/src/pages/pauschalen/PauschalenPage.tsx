import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  berechnePauschalen,
  getPauschalenExportUrl,
  openUrl,
  type PauschalePosition,
  type PauschalenErgebnis,
} from '../../api/client'
import { useMxAuto } from '../../hooks/useAnsicht'
import { ExportButtons } from '../../components/ExportButtons'
import { useBuchungsjahre } from '../../hooks/useBuchungsjahre'

function euroFmt(v: string | number): string {
  const n = typeof v === 'string' ? parseFloat(v) : v
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
}

const STATUS_LABEL: Record<PauschalePosition['status'], string> = {
  ungenutzt: 'nicht genutzt',
  gebucht: 'gebucht',
  teilweise: 'teilweise',
  ausgeschoepft: 'ausgeschöpft',
  ueber: 'über Grenze',
}

const STATUS_KLASSE: Record<PauschalePosition['status'], string> = {
  ungenutzt: 'bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300',
  gebucht: 'bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300',
  teilweise: 'bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300',
  ausgeschoepft: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300',
  ueber: 'bg-red-50 text-red-700 dark:bg-red-950 dark:text-red-300',
}

function StatusBadge({ status }: { status: PauschalePosition['status'] }) {
  return (
    <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_KLASSE[status]}`}>
      {STATUS_LABEL[status]}
    </span>
  )
}

function Kpi({ label, wert, farbe }: { label: string; wert: string; farbe: string }) {
  return (
    <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-4">
      <p className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">{label}</p>
      <p className={`mt-1 text-xl font-bold tabular-nums ${farbe}`}>{wert}</p>
    </div>
  )
}

export function PauschalenPage() {
  const mxAuto = useMxAuto()
  const [jahr, setJahr] = useState(new Date().getFullYear())
  const jahre = useBuchungsjahre(jahr)

  const { data: ergebnis, isLoading, error } = useQuery<PauschalenErgebnis>({
    queryKey: ['pauschalen', jahr],
    queryFn: () => berechnePauschalen(jahr),
  })

  async function handleExport(format: 'pdf' | 'csv') {
    await openUrl(await getPauschalenExportUrl(jahr, format))
  }

  return (
    <div className={`max-w-5xl ${mxAuto} px-6 py-8`}>
      <h1 className="text-2xl font-bold text-slate-800 dark:text-slate-100 mb-1">Pauschalen</h1>
      <p className="text-sm text-slate-500 dark:text-slate-400 mb-6">
        Welche Pauschalen und Absetzungen hast du im Jahr genutzt – und welches Potenzial ist noch offen?
        „Genutzt“ sind die tatsächlich gebuchten Beträge (wie in der EÜR), „Möglich“ die rechnerische
        Obergrenze. Es wird nichts automatisch gebucht.
      </p>

      <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-4 mb-6">
        <div className="flex flex-wrap gap-3 items-center">
          <select
            value={jahr}
            onChange={e => setJahr(Number(e.target.value))}
            className="border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100"
          >
            {jahre.map(j => <option key={j} value={j}>{j}</option>)}
          </select>

          {isLoading && <span className="text-sm text-slate-500 dark:text-slate-400">Berechne...</span>}

          {ergebnis && (
            <div className="ml-auto">
              <ExportButtons onExport={handleExport} />
            </div>
          )}
        </div>
      </div>

      {error && (
        <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-xl p-4 mb-6 text-sm text-red-700 dark:text-red-300">
          {(error as Error).message}
        </div>
      )}

      {ergebnis && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mb-6">
            <Kpi label="Genutzt" wert={euroFmt(ergebnis.summen.genutzt)} farbe="text-slate-800 dark:text-slate-100" />
            <Kpi label="Möglich" wert={euroFmt(ergebnis.summen.moeglich)} farbe="text-blue-700 dark:text-blue-300" />
            <Kpi label="Noch offenes Potenzial" wert={euroFmt(ergebnis.summen.potenzial)} farbe="text-emerald-700 dark:text-emerald-300" />
          </div>

          <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 overflow-hidden">
            <table className="w-full text-sm">
              <thead>
                <tr className="bg-slate-50 dark:bg-slate-700/50 border-b border-slate-200 dark:border-slate-700 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  <th className="text-left px-4 py-2">Pauschale</th>
                  <th className="text-right px-4 py-2">Genutzt</th>
                  <th className="text-right px-4 py-2">Möglich</th>
                  <th className="text-right px-4 py-2">Potenzial</th>
                  <th className="text-left px-4 py-2">Status</th>
                </tr>
              </thead>
              <tbody>
                {ergebnis.positionen.map(p => (
                  <tr key={p.id} className="border-b border-slate-100 dark:border-slate-700 align-top">
                    <td className="px-4 py-3">
                      <p className="font-medium text-slate-800 dark:text-slate-100">{p.name}</p>
                      <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                        {p.satz} · {p.rechtsgrundlage}
                      </p>
                      <p className="text-xs text-slate-400 dark:text-slate-500 mt-1 max-w-xl">{p.hinweis}</p>
                      {p.zusatz && (
                        <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">{p.zusatz}</p>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums text-slate-800 dark:text-slate-100">
                      {euroFmt(p.genutzt)}
                      {p.anzahl > 0 && (
                        <p className="text-xs text-slate-400 dark:text-slate-500">{p.anzahl} Buchung(en)</p>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums text-slate-600 dark:text-slate-300">
                      {p.moeglich ? euroFmt(p.moeglich) : '—'}
                      {p.maximum && (
                        <p className="text-xs text-slate-400 dark:text-slate-500">Deckel {euroFmt(p.maximum)}</p>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums font-medium text-emerald-700 dark:text-emerald-300">
                      {p.potenzial && parseFloat(p.potenzial) > 0 ? euroFmt(p.potenzial) : '—'}
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={p.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="bg-slate-50 dark:bg-slate-700/50 font-semibold text-slate-800 dark:text-slate-100">
                  <td className="px-4 py-2.5">Summe</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{euroFmt(ergebnis.summen.genutzt)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{euroFmt(ergebnis.summen.moeglich)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{euroFmt(ergebnis.summen.potenzial)}</td>
                  <td className="px-4 py-2.5" />
                </tr>
              </tfoot>
            </table>
          </div>

          <p className="text-xs text-slate-400 dark:text-slate-500 mt-3">
            Zeitraum: {ergebnis.von} bis {ergebnis.bis}. „Möglich“ ist eine Orientierung, keine
            Steuerberatung – bei Grenzfällen den Steuerberater fragen.
          </p>
        </>
      )}
    </div>
  )
}
