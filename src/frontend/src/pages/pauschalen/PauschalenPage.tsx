import { Fragment, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  berechnePauschalen,
  buchePauschale,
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

/** Ein Eingabefeld einer Pauschale: Menge × Satz. */
type Feld = {
  key: 'menge' | 'menge_an_abreise'
  label: string
  satz: number
  einheit: string
  schritt: string
  max?: number
}

/** Pauschalen mit einer Menge, die sich als Jahresbuchung eintragen lassen. */
const EINGEBBAR: Record<string, Feld[]> = {
  homeoffice: [{ key: 'menge', label: 'Tage', satz: 6, einheit: 'Tage', schritt: '1', max: 210 }],
  // § 9 Abs. 4a EStG: 14 € für jeden vollen 24-Stunden-Tag, 28 € am An- und am Abreisetag
  verpflegung: [
    { key: 'menge', label: 'volle Tage (24 h)', satz: 14, einheit: 'Tage', schritt: '1' },
    { key: 'menge_an_abreise', label: 'An-/Abreisetage', satz: 28, einheit: 'Tage', schritt: '1' },
  ],
  fahrtkosten: [{ key: 'menge', label: 'km', satz: 0.3, einheit: 'km', schritt: '0.1' }],
}

function zahl(v: string | undefined): number {
  const n = parseFloat((v ?? '').replace(',', '.'))
  return isFinite(n) && n > 0 ? n : 0
}

/** Vorschau des Buchungsbetrags über alle Felder einer Pauschale. */
function vorschauBetrag(id: string, werte: Record<string, string>): number | null {
  const felder = EINGEBBAR[id]
  if (!felder) return null
  let summe = 0
  let etwas = false
  for (const f of felder) {
    const n = zahl(werte[`${id}.${f.key}`])
    if (n <= 0) continue
    etwas = true
    summe += (f.max ? Math.min(n, f.max) : n) * f.satz
  }
  return etwas ? Math.round(summe * 100) / 100 : null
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
  const qc = useQueryClient()
  const [jahr, setJahr] = useState(new Date().getFullYear())
  const jahre = useBuchungsjahre(jahr)
  const [mengen, setMengen] = useState<Record<string, string>>({})
  const [fehler, setFehler] = useState<string | null>(null)
  const [erfolg, setErfolg] = useState<string | null>(null)
  const [konflikt, setKonflikt] = useState<{
    text: string
    id: string
    menge: number
    menge_an_abreise?: number
  } | null>(null)

  const { data: ergebnis, isLoading, error } = useQuery<PauschalenErgebnis>({
    queryKey: ['pauschalen', jahr],
    queryFn: () => berechnePauschalen(jahr),
  })

  const buchenMut = useMutation({
    mutationFn: buchePauschale,
    onSuccess: (r, vars) => {
      setFehler(null)
      setKonflikt(null)
      setErfolg(`Beleg ${r.belegnr}: ${r.rechenweg} = ${euroFmt(r.betrag)} gebucht.`)
      setMengen(m => {
        const next = { ...m }
        for (const f of EINGEBBAR[vars.pauschale_id] ?? []) delete next[`${vars.pauschale_id}.${f.key}`]
        return next
      })
      qc.setQueryData(['pauschalen', jahr], r.pauschale)
      qc.invalidateQueries({ queryKey: ['pauschalen', jahr] })
      qc.invalidateQueries({ queryKey: ['journal'] })
    },
    onError: (e: Error, vars) => {
      setErfolg(null)
      if (e.message.includes('bereits gebucht')) {
        setKonflikt({
          text: e.message,
          id: vars.pauschale_id,
          menge: vars.menge,
          menge_an_abreise: vars.menge_an_abreise,
        })
        setFehler(null)
      } else {
        setKonflikt(null)
        setFehler(e.message)
      }
    },
  })

  function eintragen(id: string, trotzdem = false) {
    const felder = EINGEBBAR[id] ?? []
    const menge = zahl(mengen[`${id}.menge`])
    const anAb = zahl(mengen[`${id}.menge_an_abreise`])
    if (menge <= 0 && anAb <= 0) {
      setFehler(
        felder.length > 1
          ? 'Bitte mindestens einen vollen Tag oder einen An-/Abreisetag eintragen.'
          : 'Bitte eine Menge größer als 0 eintragen.',
      )
      return
    }
    buchenMut.mutate({
      jahr,
      pauschale_id: id,
      menge,
      ...(anAb > 0 ? { menge_an_abreise: anAb } : {}),
      trotzdem,
    })
  }

  async function handleExport(format: 'pdf' | 'csv') {
    await openUrl(await getPauschalenExportUrl(jahr, format))
  }

  return (
    <div className={`max-w-6xl ${mxAuto} px-6 py-8`}>
      <h1 className="text-2xl font-bold text-slate-800 dark:text-slate-100 mb-1">Pauschalen</h1>
      <p className="text-sm text-slate-500 dark:text-slate-400 mb-6">
        Trage die Pauschale einmal für das ganze Jahr ein – Tage oder Kilometer genügen, RechnungsFee
        bucht daraus eine einzige Journalbuchung. „Genutzt“ zeigt die tatsächlich gebuchten Beträge
        (wie in der EÜR), „Möglich“ die rechnerische Obergrenze.
      </p>

      <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-4 mb-6">
        <div className="flex flex-wrap gap-3 items-center">
          <select
            value={jahr}
            onChange={e => { setJahr(Number(e.target.value)); setErfolg(null); setFehler(null); setKonflikt(null) }}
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

      {fehler && (
        <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-xl p-4 mb-6 text-sm text-red-700 dark:text-red-300">
          {fehler}
        </div>
      )}

      {konflikt && (
        <div className="bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-xl p-4 mb-6 text-sm text-amber-800 dark:text-amber-200">
          <p>{konflikt.text}</p>
          <button
            onClick={() => buchenMut.mutate({
              jahr,
              pauschale_id: konflikt.id,
              menge: konflikt.menge,
              ...(konflikt.menge_an_abreise ? { menge_an_abreise: konflikt.menge_an_abreise } : {}),
              trotzdem: true,
            })}
            disabled={buchenMut.isPending}
            className="mt-2 rounded-lg border border-amber-300 dark:border-amber-700 px-3 py-1 text-xs font-medium hover:bg-amber-100 dark:hover:bg-amber-900 disabled:opacity-50"
          >
            Trotzdem als zweite Buchung eintragen
          </button>
        </div>
      )}

      {erfolg && (
        <div className="bg-emerald-50 dark:bg-emerald-950 border border-emerald-200 dark:border-emerald-800 rounded-xl p-4 mb-6 text-sm text-emerald-800 dark:text-emerald-200">
          {erfolg}
        </div>
      )}

      {ergebnis && ergebnis.ausgeblendet.length > 0 && (
        <div className="bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 rounded-xl p-4 mb-6 text-sm text-slate-600 dark:text-slate-300">
          <p className="font-medium text-slate-700 dark:text-slate-200">
            Für die Rechtsform „{ergebnis.rechtsform}" nicht abziehbar
          </p>
          <ul className="mt-1 space-y-1">
            {ergebnis.ausgeblendet.map(a => (
              <li key={a.id}>
                <span className="font-medium text-slate-700 dark:text-slate-200">{a.name}</span> – {a.grund}
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
            Wechselt die Rechtsform im laufenden Jahr, bleiben bereits gebuchte Beträge sichtbar –
            die Position ist dann nur für neue Buchungen gesperrt.
          </p>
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
                  <th className="text-left px-4 py-2">Für das Jahr eintragen</th>
                </tr>
              </thead>
              <tbody>
                {ergebnis.positionen.map((p, idx) => {
                  const felder = EINGEBBAR[p.id]
                  const betrag = felder ? vorschauBetrag(p.id, mengen) : null
                  const neueGruppe = idx === 0 || ergebnis.positionen[idx - 1].gruppe !== p.gruppe
                  return (
                    <Fragment key={p.id}>
                    {neueGruppe && (
                      <tr className="bg-slate-100/70 dark:bg-slate-700/30">
                        <td colSpan={6} className="px-4 py-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                          {p.gruppe}
                        </td>
                      </tr>
                    )}
                    <tr className="border-b border-slate-100 dark:border-slate-700 align-top">
                      <td className="px-4 py-3">
                        <p className="font-medium text-slate-800 dark:text-slate-100">{p.name}</p>
                        <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                          {p.satz} · {p.rechtsgrundlage}
                        </p>
                        <p className="text-xs text-slate-400 dark:text-slate-500 mt-1 max-w-md">{p.hinweis}</p>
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
                      <td className="px-4 py-3">
                        {felder && p.buchen_erlaubt ? (
                          <div className="flex flex-col gap-1.5 min-w-[210px]">
                            {felder.map(f => {
                              const wert = mengen[`${p.id}.${f.key}`] ?? ''
                              const gekappt = f.max !== undefined && zahl(wert) > f.max
                              return (
                                <div key={f.key} className="flex items-center gap-1.5">
                                  <input
                                    type="number"
                                    min="0"
                                    step={f.schritt}
                                    value={wert}
                                    onChange={ev => setMengen(m => ({ ...m, [`${p.id}.${f.key}`]: ev.target.value }))}
                                    placeholder="0"
                                    aria-label={`${p.name}: ${f.label}`}
                                    className="w-16 border border-slate-300 dark:border-slate-600 rounded-lg px-2 py-1 text-sm tabular-nums bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100"
                                  />
                                  <span className="text-xs text-slate-500 dark:text-slate-400">
                                    {f.label} × {f.satz.toFixed(2).replace('.', ',')} €
                                  </span>
                                  {gekappt && (
                                    <span className="text-xs text-amber-600 dark:text-amber-400">max. {f.max}</span>
                                  )}
                                </div>
                              )
                            })}
                            <div className="flex items-center gap-1.5">
                              <span className="text-xs text-slate-500 dark:text-slate-400 tabular-nums">
                                {betrag === null ? 'Menge eintragen' : `= ${euroFmt(betrag)}`}
                              </span>
                              <button
                                onClick={() => eintragen(p.id)}
                                disabled={buchenMut.isPending || betrag === null}
                                className="ml-auto rounded-lg bg-blue-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-40"
                              >
                                {buchenMut.isPending ? '…' : 'Buchen'}
                              </button>
                            </div>
                          </div>
                        ) : p.rechtsform_hinweis ? (
                          <span className="text-xs text-amber-700 dark:text-amber-300">
                            {p.rechtsform_hinweis}
                          </span>
                        ) : (
                          <span className="text-xs text-slate-400 dark:text-slate-500">
                            {p.art === 'pruefung' ? 'keine Pauschale – Betrag aus dem Journal' : 'ergibt sich aus den Kosten'}
                          </span>
                        )}
                      </td>
                    </tr>
                    </Fragment>
                  )
                })}
              </tbody>
              <tfoot>
                <tr className="bg-slate-50 dark:bg-slate-700/50 font-semibold text-slate-800 dark:text-slate-100">
                  <td className="px-4 py-2.5">Summe</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{euroFmt(ergebnis.summen.genutzt)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{euroFmt(ergebnis.summen.moeglich)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{euroFmt(ergebnis.summen.potenzial)}</td>
                  <td className="px-4 py-2.5" colSpan={2} />
                </tr>
              </tfoot>
            </table>
          </div>

          <p className="text-xs text-slate-400 dark:text-slate-500 mt-3">
            Zeitraum: {ergebnis.von} bis {ergebnis.bis}. Die Jahresbuchung entsteht ohne Zahlungsfluss
            (Zahlungsart „Keine“) am 31.12. bzw. heute im laufenden Jahr. „Möglich“ ist eine Orientierung,
            keine Steuerberatung – bei Grenzfällen den Steuerberater fragen.
          </p>
        </>
      )}
    </div>
  )
}
