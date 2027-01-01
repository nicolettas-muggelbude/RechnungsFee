import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient, useMutation } from '@tanstack/react-query'
import { getJournal, getUnternehmen, updateUnternehmen, getKleinunternehmerUmsatz, getFaelligeRechnungen, pruefZM, getLagerwarnungListe, getFristen, getGUVSchwellenwert, getUeberzahlungen, ueberzahlungAnerkennen, getOffeneForderungen, forderungAusbuchen, getKategorien, getCockpit, getMahnwesenEinstellungen, getMahnungenFaellig, getPostfachEingang, getKontostaende, getAngebote, type Rechnung, type Forderung, type CockpitDaten } from '../../api/client'
import { DateInput } from '../../components/DateInput'
import { InfoTooltip } from '../../components/InfoTooltip'
import { UeberleitungDialog } from '../../components/UeberleitungDialog'
import { dashboardFilter, journalFilter } from '../../store/filterStore'
import { useMxAuto } from '../../hooks/useAnsicht'
import { angebotLaeuftAb } from '../../utils/angebotErinnerung'

function formatEuro(val: string | number): string {
  const n = typeof val === 'string' ? parseFloat(val) : val
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
}

function formatDatum(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

function aktuellerMonat(): string {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`
}

function heuteIso(): string {
  return new Date().toISOString().slice(0, 10)
}

type FilterModus = 'monat' | 'datum' | 'zeitraum' | 'jahr'

// ---------------------------------------------------------------------------
// Zufluss-Monitor für Transferleistungen (Grundsicherung/Bürgergeld / ALG I)
// ---------------------------------------------------------------------------

// Grundsicherung (früher Bürgergeld) 2026: § 11b SGB II – dreistufige Freibetragsberechnung
// Stufe 1:    0–100 €:   vollständig anrechnungsfrei (Grundfreibetrag)
// Stufe 2: 100–1000 €:   20 % Freibetrag auf diesen Anteil (max. 180 €)
// Stufe 3: 1000–1200 €:  10 % Freibetrag auf diesen Anteil (max. 20 €)
// Über 1200 €:           kein weiterer Freibetrag, vollständige Anrechnung
const GRUNDFREIBETRAG = 100
const GRENZE_20 = 1000
const OBERE_GRENZE = 1200   // ab hier: volle Anrechnung des Überschusses

function berechneEks(zufluss: number): { freibetrag: number; anrechenbar: number } {
  if (zufluss <= GRUNDFREIBETRAG) return { freibetrag: zufluss, anrechenbar: 0 }
  const stufe2 = Math.min(zufluss - GRUNDFREIBETRAG, GRENZE_20 - GRUNDFREIBETRAG) * 0.2
  const stufe3 = Math.min(Math.max(zufluss - GRENZE_20, 0), OBERE_GRENZE - GRENZE_20) * 0.1
  const freibetrag = GRUNDFREIBETRAG + stufe2 + stufe3
  return { freibetrag, anrechenbar: Math.max(0, zufluss - freibetrag) }
}

const DE_MONATE = ['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']

function getAbrechnungszeitraum(startMonat: string): { von: string; bis: string; label: string } | null {
  if (!/^\d{4}-\d{2}$/.test(startMonat)) return null
  const [sy, sm] = startMonat.split('-').map(Number)
  const now = new Date()
  const totalMonths = (now.getFullYear() - sy) * 12 + (now.getMonth() + 1 - sm)
  const idx = Math.max(0, Math.floor(totalMonths / 6))

  const vonMonatsIdx = sm - 1 + idx * 6  // 0-indexed, may exceed 11
  const vonJahr = sy + Math.floor(vonMonatsIdx / 12)
  const vonMonat = (vonMonatsIdx % 12) + 1

  const bisMonatsIdx = vonMonatsIdx + 5
  const bisJahr = sy + Math.floor(bisMonatsIdx / 12)
  const bisMonat = (bisMonatsIdx % 12) + 1
  const bisTag = new Date(bisJahr, bisMonat, 0).getDate()

  const von = `${vonJahr}-${String(vonMonat).padStart(2, '0')}-01`
  const bis = `${bisJahr}-${String(bisMonat).padStart(2, '0')}-${String(bisTag).padStart(2, '0')}`
  const label = vonJahr === bisJahr
    ? `${DE_MONATE[vonMonat - 1]}–${DE_MONATE[bisMonat - 1]} ${vonJahr}`
    : `${DE_MONATE[vonMonat - 1]} ${vonJahr} – ${DE_MONATE[bisMonat - 1]} ${bisJahr}`

  return { von, bis, label }
}

type ZuflussAnsicht = 'monat' | 'zeitraum'

function ZuflussMonitor({
  zufluss,
  zeitraumLabel,
  ansicht,
  onAnsichtWechsel,
  hatZeitraum,
  laedt = false,
}: {
  zufluss: number
  zeitraumLabel: string
  ansicht: ZuflussAnsicht
  onAnsichtWechsel: (a: ZuflussAnsicht) => void
  hatZeitraum: boolean
  laedt?: boolean
}) {
  const prozent = Math.min((zufluss / OBERE_GRENZE) * 100, 100)
  const { freibetrag, anrechenbar } = berechneEks(zufluss)

  let stufe: 'ok' | 'warn' | 'kritisch'
  if (zufluss <= GRUNDFREIBETRAG) stufe = 'ok'
  else if (zufluss < OBERE_GRENZE) stufe = 'warn'
  else stufe = 'kritisch'

  const farben = {
    ok:       { balken: 'bg-green-500', text: 'text-green-700 dark:text-green-300', bg: 'bg-green-50 dark:bg-green-950', border: 'border-green-200 dark:border-green-800' },
    warn:     { balken: 'bg-amber-400', text: 'text-amber-700 dark:text-amber-300', bg: 'bg-amber-50 dark:bg-amber-950', border: 'border-amber-200 dark:border-amber-800' },
    kritisch: { balken: 'bg-red-500',   text: 'text-red-700 dark:text-red-300',    bg: 'bg-red-50 dark:bg-red-950',    border: 'border-red-200 dark:border-red-800'   },
  }[stufe]

  const pct100  = (GRUNDFREIBETRAG / OBERE_GRENZE) * 100
  const pct1000 = (GRENZE_20 / OBERE_GRENZE) * 100

  return (
    <div className={`rounded-xl border ${farben.border} ${farben.bg} p-4 space-y-3`}>
      <div className="flex items-center justify-between">
        <div>
          <p className="text-xs font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide flex items-center gap-1.5">
            Zufluss-Monitor
            {laedt && <span className="inline-block w-3 h-3 border-2 border-slate-400 border-t-transparent rounded-full animate-spin" />}
          </p>
          <p className="text-xs text-slate-400 dark:text-slate-500 mt-0.5">Stufenfreibetrag (§ 11b SGB II)</p>
        </div>
        <div className="flex items-center gap-2">
          {hatZeitraum && (
            <div className="flex rounded-md border border-slate-300 dark:border-slate-600 overflow-hidden text-xs">
              <button
                type="button"
                onClick={() => onAnsichtWechsel('monat')}
                className={`px-2 py-1 transition-colors ${ansicht === 'monat' ? 'bg-blue-600 text-white' : 'bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700'}`}
              >
                Monat
              </button>
              <button
                type="button"
                onClick={() => onAnsichtWechsel('zeitraum')}
                className={`px-2 py-1 transition-colors ${ansicht === 'zeitraum' ? 'bg-blue-600 text-white' : 'bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700'}`}
              >
                Leistungszeitraum
              </button>
            </div>
          )}
          <span className={`text-xs font-bold px-2 py-0.5 rounded-full ${farben.bg} ${farben.text} border ${farben.border}`}>
            {stufe === 'ok' ? 'Im Freibetrag' : stufe === 'warn' ? 'Achtung' : 'Grenze überschritten'}
          </span>
        </div>
      </div>

      {/* Fortschrittsbalken */}
      <div>
        <div className="flex justify-between text-xs text-slate-400 dark:text-slate-500 mb-1">
          <span>0 €</span>
          <span className="text-slate-500 dark:text-slate-400 font-medium">{laedt && zufluss === 0 ? '…' : formatEuro(zufluss)}</span>
          <span>1.200 €</span>
        </div>
        <div className="h-3 bg-white dark:bg-slate-800 rounded-full border border-slate-200 dark:border-slate-700 overflow-hidden relative">
          <div
            className={`h-full rounded-full transition-all ${farben.balken}`}
            style={{ width: `${prozent}%` }}
          />
          <div className="absolute top-0 bottom-0 w-px bg-slate-400/60" style={{ left: `${pct100}%` }} />
          <div className="absolute top-0 bottom-0 w-px bg-slate-400/60" style={{ left: `${pct1000}%` }} />
        </div>
        <div className="relative text-[10px] text-slate-400 dark:text-slate-500 mt-0.5 h-3">
          <span className="absolute" style={{ left: `${pct100}%`, transform: 'translateX(-50%)' }}>100 €</span>
          <span className="absolute" style={{ left: `${pct1000}%`, transform: 'translateX(-50%)' }}>1.000 €</span>
        </div>
      </div>

      {/* Kennzahlen */}
      <div className="grid grid-cols-3 gap-2 text-xs">
        <div>
          <span className="block text-slate-400 dark:text-slate-500">{zeitraumLabel}</span>
          <span className="font-semibold text-slate-800 dark:text-slate-100">{laedt && zufluss === 0 ? '…' : formatEuro(zufluss)}</span>
        </div>
        <div>
          <span className="block text-slate-400 dark:text-slate-500">Freibetrag (ca.)</span>
          <span className="font-semibold text-green-700 dark:text-green-300">{laedt && zufluss === 0 ? '…' : formatEuro(freibetrag)}</span>
        </div>
        <div>
          <span className="block text-slate-400 dark:text-slate-500">Anrechenbar (ca.)</span>
          <span className={`font-semibold ${anrechenbar > 0 ? farben.text : 'text-slate-400'}`}>
            {laedt && zufluss === 0 ? '…' : formatEuro(anrechenbar)}
          </span>
        </div>
      </div>

      {stufe === 'warn' && zufluss <= GRENZE_20 && (
        <p className="text-xs text-amber-800 dark:text-amber-300">
          Dein Zufluss liegt über dem Grundfreibetrag. Auf den Anteil zwischen 100 € und 1.000 €
          werden 20 % anrechnungsfrei gestellt. Melde deinen Gewinn über die EKS-Erklärung.
        </p>
      )}
      {stufe === 'warn' && zufluss > GRENZE_20 && (
        <p className="text-xs text-amber-800 dark:text-amber-300">
          Zwischen 1.000 € und 1.200 € gilt noch ein Freibetrag von 10 %. Darüber hinaus wird
          der Überschuss vollständig angerechnet. EKS aktuell halten.
        </p>
      )}
      {stufe === 'kritisch' && (
        <p className={`text-xs font-medium ${farben.text}`}>
          Der Zufluss übersteigt 1.200 €. Der Überschuss über dem Gesamtfreibetrag von 300 €
          wird vollständig auf die Grundsicherung (Bürgergeld) angerechnet. Stelle sicher, dass deine EKS aktuell ist.
        </p>
      )}

      <p className="text-[10px] text-slate-400 dark:text-slate-500">
        § 11b Abs. 2 SGB II: 0–100 € frei · 100–1.000 € → 20 % Freibetrag · 1.000–1.200 € → 10 % Freibetrag · darüber volle Anrechnung. Kein Ersatz für Rechtsberatung.
      </p>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Überzahlungs-Widget
// ---------------------------------------------------------------------------

function UeberzahlungWidget() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { data: rechnungen } = useQuery({
    queryKey: ['ueberzahlungen'],
    queryFn: getUeberzahlungen,
    staleTime: 1000 * 60 * 5,
  })
  const anerkenneMut = useMutation({
    mutationFn: (id: number) => ueberzahlungAnerkennen(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['ueberzahlungen'] }),
  })

  if (!rechnungen || rechnungen.length === 0) return null

  const fmt = (v: string | number) =>
    new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(
      typeof v === 'string' ? parseFloat(v) : v
    )

  return (
    <div className="rounded-xl border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30 p-4 mb-4">
      <div className="flex items-center justify-between mb-3">
        <p className="text-sm font-semibold text-amber-800 dark:text-amber-300">
          {rechnungen.length === 1 ? '1 offene Überzahlung' : `${rechnungen.length} offene Überzahlungen`}
        </p>
        <span className="text-xs text-amber-600 dark:text-amber-400">Gutschrift erforderlich</span>
      </div>
      <div className="space-y-2">
        {rechnungen.map(r => {
          const ueberzahlung = parseFloat(r.bezahlt_betrag) - parseFloat(r.brutto_gesamt)
          return (
            <div key={r.id} className="flex items-center justify-between gap-2 text-xs">
              <div className="min-w-0">
                <button
                  onClick={() => navigate(`/rechnungen/${r.id}`)}
                  className="font-medium text-amber-800 dark:text-amber-300 hover:underline truncate block"
                >
                  {r.rechnungsnummer}
                </button>
                <span className="text-amber-700 dark:text-amber-400 truncate block">
                  +{fmt(ueberzahlung)} zu viel erhalten
                </span>
              </div>
              <div className="flex gap-1.5 shrink-0">
                <button
                  onClick={() => navigate(`/rechnungen/${r.id}`)}
                  className="px-2 py-1 bg-blue-600 text-white rounded hover:bg-blue-700 whitespace-nowrap"
                >
                  Gutschrift →
                </button>
                <button
                  onClick={() => anerkenneMut.mutate(r.id)}
                  disabled={anerkenneMut.isPending}
                  className="px-2 py-1 border border-amber-300 dark:border-amber-700 text-amber-700 dark:text-amber-400 rounded hover:bg-amber-100 dark:hover:bg-amber-900/50 whitespace-nowrap disabled:opacity-40"
                >
                  OK
                </button>
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Mahnwesen-Widget – nur relevant wenn das Modul aktiviert ist
// ---------------------------------------------------------------------------

function MahnungenFaelligWidget() {
  const navigate = useNavigate()
  const { data: einst } = useQuery({
    queryKey: ['mahnwesen-einstellungen'],
    queryFn: getMahnwesenEinstellungen,
    staleTime: 1000 * 60 * 5,
  })
  const { data: faellig } = useQuery({
    queryKey: ['mahnwesen-faellig'],
    queryFn: getMahnungenFaellig,
    staleTime: 1000 * 60 * 5,
    enabled: !!einst?.aktiv,
  })

  if (!einst?.aktiv || !faellig || faellig.length === 0) return null

  const fmt = (v: string | number) =>
    new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(
      typeof v === 'string' ? parseFloat(v) : v
    )
  const ANGEZEIGT = 5
  const rest = faellig.length - ANGEZEIGT

  return (
    <div className="rounded-xl border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30 p-4 mb-4">
      <div className="flex items-center justify-between mb-3">
        <p className="text-sm font-semibold text-amber-800 dark:text-amber-300">
          {faellig.length === 1 ? '1 Mahnung fällig' : `${faellig.length} Mahnungen fällig`}
        </p>
        <button onClick={() => navigate('/mahnwesen')} className="text-xs text-amber-600 dark:text-amber-400 hover:underline">
          Zum Mahnwesen →
        </button>
      </div>
      <div className="space-y-2">
        {faellig.slice(0, ANGEZEIGT).map(f => (
          <button
            key={f.rechnung_id}
            onClick={() => navigate('/mahnwesen')}
            className="w-full flex items-center justify-between gap-2 text-xs text-left"
          >
            <div className="min-w-0">
              <span className="font-medium text-amber-800 dark:text-amber-300 truncate">{f.kunde_name}</span>
              <span className="text-amber-600 dark:text-amber-500 ml-1.5">{f.rechnungsnummer}</span>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <span className="px-1.5 py-0.5 rounded-full bg-amber-100 dark:bg-amber-900 text-amber-700 dark:text-amber-300 text-[10px] font-medium">
                {f.empfohlene_stufe_bezeichnung}
              </span>
              <span className="font-medium text-amber-800 dark:text-amber-300">{fmt(f.offener_betrag)}</span>
            </div>
          </button>
        ))}
        {rest > 0 && (
          <button onClick={() => navigate('/mahnwesen')} className="text-xs text-amber-600 dark:text-amber-400 hover:underline">
            + {rest} weitere
          </button>
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Kontostände-Widget (Issue #670 Stufe 2) – Stand je Zahlungskonto, Abgleich mit dem Bank-Import
// ---------------------------------------------------------------------------

const eurKonto = (v: string) =>
  Number(v).toLocaleString('de-DE', { style: 'currency', currency: 'EUR' })
const datumKurz = (iso: string) => iso.split('-').reverse().join('.')

function KontostaendeWidget() {
  const navigate = useNavigate()
  const { data } = useQuery({ queryKey: ['kontostaende', 'dashboard'], queryFn: getKontostaende })
  if (!data || data.konten.length === 0) return null

  return (
    <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-4 mb-4">
      <div className="flex items-center justify-between mb-3">
        <p className="text-sm font-semibold text-slate-700 dark:text-slate-200">Kontostände</p>
        <button onClick={() => navigate('/konten')} className="text-xs text-blue-600 dark:text-blue-400 hover:underline">
          Zu den Konten →
        </button>
      </div>
      <div className="divide-y divide-slate-100 dark:divide-slate-700">
        {data.konten.map(k => {
          const diff = k.bank_saldo != null && k.saldo_am_bank_datum != null
            ? Number(k.bank_saldo) - Number(k.saldo_am_bank_datum) : null
          return (
            <div key={k.konto_id} className="py-1.5">
              <div className="flex items-center justify-between gap-2 text-sm">
                <span className="min-w-0 truncate text-slate-700 dark:text-slate-200">{k.name}</span>
                {k.saldo != null
                  ? <span className={`shrink-0 font-medium tabular-nums ${Number(k.saldo) < 0 ? 'text-red-600 dark:text-red-400' : 'text-slate-800 dark:text-slate-100'}`}>{eurKonto(k.saldo)}</span>
                  : <span className="shrink-0 text-xs text-amber-600 dark:text-amber-400">Anfangsbestand fehlt</span>}
              </div>
              {k.bank_saldo != null && k.bank_saldo_datum != null && (
                <p className={`text-xs mt-0.5 ${diff != null && Math.abs(diff) >= 0.005 ? 'text-amber-700 dark:text-amber-400' : 'text-slate-500 dark:text-slate-400'}`}>
                  Laut Bank am {datumKurz(k.bank_saldo_datum)}: {eurKonto(k.bank_saldo)}
                  {diff != null && (Math.abs(diff) < 0.005
                    ? ' · stimmt überein'
                    : ` · laut RechnungsFee ${eurKonto(k.saldo_am_bank_datum!)}, Differenz ${eurKonto(String(diff))}`)}
                </p>
              )}
            </div>
          )
        })}
      </div>
      {data.nicht_zugeordnet > 0 && (
        <p className="text-xs text-amber-700 dark:text-amber-400 mt-2">
          {data.nicht_zugeordnet === 1 ? '1 Buchung' : `${data.nicht_zugeordnet} Buchungen`} ohne eindeutiges Konto
        </p>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Rechnungspostfach-Widget (Issue #592) – nicht übernommene Rechnungen aus dem Postfach
// ---------------------------------------------------------------------------

function PostfachWidget() {
  const navigate = useNavigate()
  const { data: unt } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 5 })
  const { data: eintraege } = useQuery({
    queryKey: ['postfach-eingang'],
    queryFn: getPostfachEingang,
    enabled: !!unt?.postfach_aktiv,
  })
  if (!unt?.postfach_aktiv || !eintraege || eintraege.length === 0) return null

  const oeffnen = () => navigate('/rechnungen?typ=eingang&postfach=1')
  const ANGEZEIGT = 5
  const rest = eintraege.length - ANGEZEIGT

  return (
    <div className="rounded-xl border border-blue-200 dark:border-blue-800 bg-blue-50 dark:bg-blue-950/30 p-4 mb-4">
      <div className="flex items-center justify-between mb-3">
        <p className="text-sm font-semibold text-blue-800 dark:text-blue-300">
          📬 {eintraege.length === 1 ? '1 neue Rechnung' : `${eintraege.length} neue Rechnungen`} im Rechnungspostfach
        </p>
        <button onClick={oeffnen} className="text-xs text-blue-600 dark:text-blue-400 hover:underline">
          Zum Postfach →
        </button>
      </div>
      <div className="space-y-1.5">
        {eintraege.slice(0, ANGEZEIGT).map(e => (
          <button key={e.id} onClick={oeffnen} className="w-full flex items-center justify-between gap-2 text-xs text-left">
            <span className="min-w-0 truncate">
              <span className="font-medium text-blue-800 dark:text-blue-300">{e.absender || e.original_name}</span>
              {e.betreff && <span className="text-blue-600 dark:text-blue-400 ml-1.5">{e.betreff}</span>}
            </span>
            {e.mail_datum && (
              <span className="shrink-0 text-blue-600 dark:text-blue-400">
                {new Date(e.mail_datum).toLocaleDateString('de-DE')}
              </span>
            )}
          </button>
        ))}
        {rest > 0 && (
          <button onClick={oeffnen} className="text-xs text-blue-600 dark:text-blue-400 hover:underline">
            + {rest} weitere
          </button>
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Angebote laufen ab (Issue #701) – offene Angebote, deren Frist bald endet, und kürzlich abgelaufene
// ---------------------------------------------------------------------------

function AngeboteAblaufWidget() {
  const navigate = useNavigate()
  const { data: unt } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 5 })
  const { data: angebote } = useQuery({ queryKey: ['angebote'], queryFn: getAngebote, enabled: !!unt?.angebote_aktiv })
  if (!unt?.angebote_aktiv || !angebote) return null
  const tage = unt.angebot_erinnerung_tage ?? 7
  const liste = angebote.filter(a => angebotLaeuftAb(a, tage))
    .sort((a, b) => (a.gueltig_bis ?? '').localeCompare(b.gueltig_bis ?? ''))
  if (liste.length === 0) return null
  const heute = new Date().toLocaleDateString('sv-SE')
  const ANGEZEIGT = 5
  const rest = liste.length - ANGEZEIGT

  return (
    <div className="rounded-xl border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30 p-4 mb-4">
      <div className="flex items-center justify-between mb-3">
        <p className="text-sm font-semibold text-amber-800 dark:text-amber-300">
          🔔 {liste.length === 1 ? '1 Angebot läuft' : `${liste.length} Angebote laufen`} ab
        </p>
        <button onClick={() => navigate('/angebote')} className="text-xs text-amber-700 dark:text-amber-400 hover:underline">
          Zu den Angeboten →
        </button>
      </div>
      <div className="space-y-1.5">
        {liste.slice(0, ANGEZEIGT).map(a => {
          const vorbei = (a.gueltig_bis ?? '') < heute
          return (
            <button key={a.id} onClick={() => navigate(`/angebote?id=${a.id}`)}
              className="w-full flex items-center justify-between gap-2 text-xs text-left">
              <span className="min-w-0 truncate">
                <span className="font-medium text-amber-800 dark:text-amber-300">{a.rechnungsnummer}</span>
                <span className="text-amber-700 dark:text-amber-400 ml-1.5">{a.kunde_name ?? a.partner_freitext ?? ''}</span>
              </span>
              <span className={`shrink-0 ${vorbei ? 'text-red-600 dark:text-red-400 font-medium' : 'text-amber-700 dark:text-amber-400'}`}>
                {vorbei ? 'abgelaufen am ' : 'gültig bis '}{(a.gueltig_bis ?? '').split('-').reverse().join('.')}
              </span>
            </button>
          )
        })}
        {rest > 0 && (
          <button onClick={() => navigate('/angebote')} className="text-xs text-amber-700 dark:text-amber-400 hover:underline">
            + {rest} weitere
          </button>
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Lieferantenguthaben-Widget (offene Verrechnungsposten)
// ---------------------------------------------------------------------------

function LieferantenguthabenWidget() {
  const qc = useQueryClient()
  const [ausbuchenId, setAusbuchenId] = useState<number | null>(null)
  const [kategorieId, setKategorieId] = useState<string>('')
  const [notiz, setNotiz] = useState('')

  const { data: forderungen } = useQuery({
    queryKey: ['forderungen', 'offen'],
    queryFn: getOffeneForderungen,
    staleTime: 1000 * 60 * 5,
    select: (list) => list.filter((f: Forderung) => f.typ === 'lieferantenguthaben' || f.typ === 'kundenguthaben'),
  })
  const { data: kategorien } = useQuery({
    // eigener Schlüssel für die gefilterte Liste - ['kategorien'] enthält überall sonst ALLE
    // Kategorien (sonst fehlen z. B. im Positions-Tooltip deaktivierte Kategorien, #488)
    queryKey: ['kategorien', 'aktiv'],
    queryFn: () => getKategorien(true),
    enabled: ausbuchenId !== null,
  })
  const ausbuchenMut = useMutation({
    mutationFn: ({ id, katId, n }: { id: number; katId: number; n: string }) =>
      forderungAusbuchen(id, katId, n || undefined),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['forderungen'] })
      setAusbuchenId(null)
      setKategorieId('')
      setNotiz('')
    },
  })

  if (!forderungen || forderungen.length === 0) return null

  const fmt = (v: string | number) =>
    new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(
      typeof v === 'string' ? parseFloat(v) : v
    )

  // Kontenart „Ausgabe“ gibt es nicht (Aufwand/Erlös/Privat/Anlage) – die Liste war dadurch
  // immer leer (Issue #502). Privateinlage (EÜR-Zeile 107) passt nicht zu einem Guthaben.
  const ausgabeKats = kategorien?.filter(k => k.kontenart === 'Aufwand') ?? []
  const privatKats = kategorien?.filter(k => k.kontenart === 'Privat' && k.euer_zeile !== 107) ?? []
  const gewaehltePrivat = privatKats.some(k => String(k.id) === kategorieId)

  return (
    <div className="rounded-xl border border-orange-200 dark:border-orange-800 bg-orange-50 dark:bg-orange-950/30 p-4 mb-4">
      <div className="flex items-center justify-between mb-3">
        <p className="text-sm font-semibold text-orange-800 dark:text-orange-300">
          {forderungen.length === 1
            ? '1 offenes Guthaben'
            : `${forderungen.length} offene Guthaben`}
        </p>
        <span className="text-xs text-orange-600 dark:text-orange-400">Rücküberweisung ausstehend</span>
      </div>
      <div className="space-y-2">
        {forderungen.map((f: Forderung) => (
          <div key={f.id}>
            <div className="flex items-center justify-between gap-2 text-xs">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <span className="font-medium text-orange-800 dark:text-orange-300">
                    {fmt(f.betrag)}
                  </span>
                  <span className="text-[10px] bg-orange-100 dark:bg-orange-900/40 text-orange-600 dark:text-orange-400 rounded px-1">
                    {f.typ === 'kundenguthaben' ? 'Kunde' : 'Lieferant'}
                  </span>
                </div>
                {f.notiz && (
                  <span className="text-orange-700 dark:text-orange-400 block truncate">{f.notiz}</span>
                )}
              </div>
              {f.typ === 'kundenguthaben' ? (
                <span className="text-[10px] text-orange-600 dark:text-orange-400 shrink-0 text-right leading-tight">
                  Wird bei Rück&shy;überweisung<br />oder Verrechnung geschlossen
                </span>
              ) : (
                <button
                  onClick={() => { setAusbuchenId(f.id); setKategorieId(''); setNotiz('') }}
                  className="px-2 py-1 border border-orange-300 dark:border-orange-700 text-orange-700 dark:text-orange-400 rounded hover:bg-orange-100 dark:hover:bg-orange-900/50 whitespace-nowrap shrink-0"
                >
                  Ausbuchen
                </button>
              )}
            </div>
            {ausbuchenId === f.id && (
              <div className="mt-2 p-3 bg-white dark:bg-zinc-800 rounded-lg border border-orange-200 dark:border-orange-700 space-y-2">
                <p className="text-xs font-medium text-zinc-700 dark:text-zinc-300">
                  Guthaben ausbuchen ({fmt(f.betrag)})
                </p>
                <select
                  value={kategorieId}
                  onChange={e => setKategorieId(e.target.value)}
                  aria-label="Kategorie zum Ausbuchen"
                  className="w-full text-xs border rounded p-1.5 bg-white dark:bg-zinc-700 dark:border-zinc-600 dark:text-zinc-200"
                >
                  <option value="">Kategorie wählen …</option>
                  <optgroup label="Forderungsausfall">
                    {ausgabeKats.map(k => <option key={k.id} value={k.id}>{k.name}</option>)}
                  </optgroup>
                  {f.typ === 'lieferantenguthaben' && privatKats.length > 0 && (
                    <optgroup label="Privater Anteil">
                      {privatKats.map(k => <option key={k.id} value={k.id}>{k.name}</option>)}
                    </optgroup>
                  )}
                </select>
                {gewaehltePrivat && !f.ueber_verrechnungskonto && (
                  <p className="text-[11px] text-zinc-500 dark:text-zinc-400">
                    Wird mit Datum und Bankkonto der ursprünglichen Zahlung gebucht.
                  </p>
                )}
                <input
                  value={notiz}
                  onChange={e => setNotiz(e.target.value)}
                  placeholder="Notiz (optional)"
                  className="w-full text-xs border rounded p-1.5 bg-white dark:bg-zinc-700 dark:border-zinc-600 dark:text-zinc-200"
                />
                <div className="flex gap-2">
                  <button
                    onClick={() => ausbuchenMut.mutate({ id: f.id, katId: Number(kategorieId), n: notiz })}
                    disabled={!kategorieId || ausbuchenMut.isPending}
                    className="px-3 py-1 bg-orange-600 text-white rounded text-xs hover:bg-orange-700 disabled:opacity-40"
                  >
                    Buchen & schließen
                  </button>
                  <button
                    onClick={() => setAusbuchenId(null)}
                    className="px-3 py-1 border border-zinc-300 dark:border-zinc-600 text-zinc-600 dark:text-zinc-400 rounded text-xs hover:bg-zinc-50 dark:hover:bg-zinc-700"
                  >
                    Abbrechen
                  </button>
                </div>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Kleinunternehmer-Umsatzwarnung (§19 UStG)
// ---------------------------------------------------------------------------

function LagerwarnungWidget() {
  const navigate = useNavigate()
  const { data: unt } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen })
  const { data: artikel } = useQuery({
    queryKey: ['lagerwarnung'],
    queryFn: getLagerwarnungListe,
    staleTime: 1000 * 60 * 5,
    enabled: !!unt?.lagerführung_aktiv,
  })

  if (!unt?.lagerführung_aktiv || !artikel || artikel.length === 0) return null

  return (
    <div className="rounded-xl border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30 p-4 mb-4">
      <div className="flex items-center justify-between mb-3">
        <p className="text-sm font-semibold text-amber-800 dark:text-amber-300">
          Lager: {artikel.length} Artikel unter Mindestbestand oder im Minus
        </p>
        <button
          onClick={() => navigate('/artikel')}
          className="text-xs text-amber-700 dark:text-amber-400 hover:underline"
        >
          Zum Artikelstamm →
        </button>
      </div>
      <div className="space-y-1">
        {artikel.map(a => {
          const bestand = parseFloat(a.bestand_aktuell)
          const mindest = parseFloat(a.mindestbestand)
          return (
            <div key={a.id} className="flex items-center justify-between text-xs">
              <span className="text-amber-800 dark:text-amber-300 truncate max-w-[60%]">{a.bezeichnung}</span>
              <span className={`font-medium tabular-nums ${bestand < 0 && !a.minusbestand_erlaubt ? 'text-red-600 dark:text-red-400' : 'text-amber-700 dark:text-amber-400'}`}>
                {bestand.toLocaleString('de-DE', { maximumFractionDigits: 3 })} / {mindest.toLocaleString('de-DE', { maximumFractionDigits: 3 })} {a.einheit}
              </span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// §141 AO Buchführungspflicht-Warnung (nur für Gewerbetreibende)
// ---------------------------------------------------------------------------

function BuchfuehrungspflichtWarnung() {
  const navigate = useNavigate()
  const { data: unt } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen })

  const istGewerbe = unt?.taetigkeitsart === 'gewerbe' || unt?.taetigkeitsart === 'gemischt'

  const { data: sw } = useQuery({
    queryKey: ['guv-schwellenwert'],
    queryFn: getGUVSchwellenwert,
    enabled: istGewerbe,
    staleTime: 1000 * 60 * 60,
  })

  if (!istGewerbe || !sw || !sw.warnung_aktiv) return null

  const umsatzProzent = Math.min(sw.umsatz_prozent * 100, 100)
  const gewinnProzent = Math.min(sw.gewinn_prozent * 100, 100)
  const maxProzent    = Math.max(umsatzProzent, gewinnProzent)

  return (
    <div
      className={`rounded-lg border p-4 mb-4 cursor-pointer ${
        sw.grenze_erreicht
          ? 'bg-red-50 border-red-300 dark:bg-red-950 dark:border-red-800'
          : 'bg-amber-50 border-amber-300 dark:bg-amber-950 dark:border-amber-800'
      }`}
      onClick={() => navigate('/guv')}
    >
      <div className="flex items-start gap-3">
        <span className="text-xl">{sw.grenze_erreicht ? '🚨' : '⚠️'}</span>
        <div className="flex-1">
          <p className={`font-semibold text-sm ${sw.grenze_erreicht ? 'text-red-800 dark:text-red-300' : 'text-amber-800 dark:text-amber-300'}`}>
            {sw.grenze_erreicht
              ? '§ 141 AO: Buchführungspflicht erreicht!'
              : '§ 141 AO: Buchführungspflicht-Schwellenwert in Sicht'}
          </p>
          <p className={`text-sm mt-0.5 ${sw.grenze_erreicht ? 'text-red-700 dark:text-red-400' : 'text-amber-700 dark:text-amber-400'}`}>
            {sw.grenze_erreicht
              ? `Umsatz ${sw.jahr}: ${new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(parseFloat(sw.umsatz_aktuell))} · Gewinn: ${new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(parseFloat(sw.gewinn_aktuell))}. Eine doppelte Buchführung (GuV) ist nun vorgeschrieben – spreche mit deinem Steuerberater.`
              : `Umsatz ${sw.jahr}: ${(umsatzProzent).toFixed(0)} % von 800.000 € · Gewinn: ${(gewinnProzent).toFixed(0)} % von 80.000 €. Bei Überschreitung wird die GuV-Pflicht nach § 141 AO ausgelöst.`}
          </p>
          <div className="mt-2 h-1.5 rounded-full bg-amber-200 dark:bg-amber-900 overflow-hidden">
            <div
              className={`h-full rounded-full transition-all ${sw.grenze_erreicht ? 'bg-red-500' : 'bg-amber-500'}`}
              style={{ width: `${maxProzent}%` }}
            />
          </div>
        </div>
        <span className={`text-xs px-2 py-1 rounded-full shrink-0 ${sw.grenze_erreicht ? 'bg-red-200 text-red-800 dark:bg-red-900 dark:text-red-300' : 'bg-amber-200 text-amber-800 dark:bg-amber-900 dark:text-amber-300'}`}>
          GuV →
        </span>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------

function KleinunternehmerWarnung() {
  const { data: unt } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen })
  const { data: ku } = useQuery({
    queryKey: ['kleinunternehmer-umsatz'],
    queryFn: getKleinunternehmerUmsatz,
    enabled: !!unt?.ist_kleinunternehmer,
    staleTime: 1000 * 60 * 5,
  })

  if (!unt?.ist_kleinunternehmer || !ku) return null

  const prozent = Math.min((ku.umsatz_netto / ku.grenze_kritisch) * 100, 100)
  // Grenze selbst ist noch erlaubt („nicht überschreitet“) - erst darüber gilt die Regelbesteuerung
  const ueberschritten = ku.umsatz_netto > ku.grenze_kritisch
  const kritisch = ku.umsatz_netto >= ku.grenze_warnung
  const grenzeText = `${formatEuro(ku.grenze_kritisch)}-Grenze${ku.ist_gruendungsjahr ? ' im Gründungsjahr' : ''}`

  // Issue #491: Vorjahr über 25.000 € → § 19 gilt im laufenden Jahr gar nicht
  if (ku.vorjahr_ueberschritten) {
    return (
      <div role="alert" className="rounded-lg border p-4 mb-4 bg-red-50 border-red-300 dark:bg-red-950 dark:border-red-800">
        <div className="flex items-start gap-3">
          <span className="text-xl" aria-hidden="true">🚨</span>
          <div className="flex-1">
            <p className="font-semibold text-sm text-red-800 dark:text-red-300">Kleinunternehmerregelung gilt {ku.jahr} nicht</p>
            <p className="text-sm mt-0.5 text-red-700 dark:text-red-400">
              Dein Umsatz {ku.vorjahr} lag mit {formatEuro(ku.umsatz_vorjahr)} über {formatEuro(ku.grenze_vorjahr)}. Damit bist
              du {ku.jahr} regelbesteuert: Stelle Rechnungen mit Umsatzsteuer aus, nimm in den Unternehmensdaten den Haken
              „Kleinunternehmer“ heraus und sprich mit deinem Steuerbüro oder Finanzamt.
            </p>
          </div>
        </div>
      </div>
    )
  }

  if (!kritisch) return null

  return (
    <div className={`rounded-lg border p-4 mb-4 ${
      ueberschritten
        ? 'bg-red-50 border-red-300 dark:bg-red-950 dark:border-red-800'
        : 'bg-amber-50 border-amber-300 dark:bg-amber-950 dark:border-amber-800'
    }`}>
      <div className="flex items-start gap-3">
        <span className="text-xl">{ueberschritten ? '🚨' : '⚠️'}</span>
        <div className="flex-1">
          <p className={`font-semibold text-sm ${ueberschritten ? 'text-red-800 dark:text-red-300' : 'text-amber-800 dark:text-amber-300'}`}>
            {ueberschritten
              ? 'Kleinunternehmergrenze überschritten!'
              : 'Achtung: Kleinunternehmergrenze in Sicht'}
          </p>
          <p className={`text-sm mt-0.5 ${ueberschritten ? 'text-red-700 dark:text-red-400' : 'text-amber-700 dark:text-amber-400'}`}>
            {ueberschritten
              ? `Dein Umsatz ${ku.jahr} beträgt ${formatEuro(ku.umsatz_netto)} und hat die ${grenzeText} überschritten. Ab dem Umsatz, mit dem die Grenze überschritten wurde, bist du regelbesteuert – stelle ab sofort Rechnungen mit Umsatzsteuer aus und informiere dein Finanzamt.`
              : `Dein Umsatz ${ku.jahr} beträgt ${formatEuro(ku.umsatz_netto)} (${prozent.toFixed(1)} % der ${grenzeText}). Bei Überschreitung wechselst du sofort zur Regelbesteuerung.`
            }
          </p>
          <div className="mt-2 h-1.5 rounded-full bg-amber-200 dark:bg-amber-900 overflow-hidden">
            <div
              className={`h-full rounded-full transition-all ${ueberschritten ? 'bg-red-500' : 'bg-amber-500'}`}
              style={{ width: `${prozent}%` }}
            />
          </div>
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Steuer-Fristen-Banner
// ---------------------------------------------------------------------------

function SteuerFristenBanner() {
  const navigate = useNavigate()
  const { data } = useQuery({
    queryKey: ['fristen', 3],
    queryFn: () => getFristen(3),
    staleTime: 1000 * 60 * 60,
  })

  if (!data || !data.konfiguriert || data.fristen.length === 0) return null

  const naechste = data.fristen[0]
  const heute = new Date(); heute.setHours(0, 0, 0, 0)
  const fristDatum = new Date(naechste.faellig)
  const tage = Math.round((fristDatum.getTime() - heute.getTime()) / 86_400_000)

  const dringend = tage <= 14
  const [d, m, y] = naechste.faellig.split('-').reverse()

  return (
    <div
      className={`rounded-lg border p-4 mb-4 cursor-pointer ${
        dringend
          ? 'bg-amber-50 border-amber-300 dark:bg-amber-950 dark:border-amber-800'
          : 'bg-blue-50 border-blue-200 dark:bg-blue-950 dark:border-blue-800'
      }`}
      onClick={() => navigate('/fristen')}
    >
      <div className="flex items-center gap-3">
        <span className="text-xl">🗓️</span>
        <div className="flex-1 min-w-0">
          <p className={`font-semibold text-sm ${dringend ? 'text-amber-800 dark:text-amber-300' : 'text-blue-800 dark:text-blue-300'}`}>
            Nächste Steuerfrist: {naechste.bezeichnung}
          </p>
          <p className={`text-sm ${dringend ? 'text-amber-700 dark:text-amber-400' : 'text-blue-700 dark:text-blue-400'}`}>
            Fällig am {d}.{m}.{y}
            {tage === 0 ? ' – heute!' : tage > 0 ? ` – noch ${tage} ${tage === 1 ? 'Tag' : 'Tage'}` : ' – abgelaufen'}
            {data.fristen.length > 1 ? ` · ${data.fristen.length - 1} weitere` : ''}
          </p>
        </div>
        <span className={`text-xs px-2 py-1 rounded-full shrink-0 ${dringend ? 'bg-amber-200 text-amber-800 dark:bg-amber-900 dark:text-amber-300' : 'bg-blue-100 text-blue-700 dark:bg-blue-900 dark:text-blue-300'}`}>
          Alle anzeigen →
        </span>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Dashboard
// ---------------------------------------------------------------------------

function FaelligeKachel({ rechnungen }: { rechnungen: Rechnung[] }) {
  const heute = heuteIso()
  const sortiert = [...rechnungen].sort((a, b) => (a.faellig_am ?? '') < (b.faellig_am ?? '') ? -1 : 1)

  const gesamt = rechnungen.length
  return (
    <div className="bg-white dark:bg-slate-800 rounded-xl border border-amber-200 dark:border-amber-800 mb-6">
      <div className="px-5 py-3 border-b border-amber-100 dark:border-amber-800 flex items-center gap-2">
        <span className="text-amber-500">⚠️</span>
        <h3 className="font-semibold text-slate-700 dark:text-slate-200">Fällige Rechnungen</h3>
        <span className="ml-auto text-xs text-slate-400 dark:text-slate-500">nächste 7 Tage + überfällig · {gesamt} Einträge</span>
      </div>
      <div className="overflow-y-auto resize-y px-5 py-4" style={{ height: '240px', minHeight: '96px' }}>
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-100 dark:border-slate-700 text-xs text-slate-400 dark:text-slate-500">
              <th className="pb-1.5 text-left font-medium">Fällig bis</th>
              <th className="pb-1.5 text-left font-medium">Typ</th>
              <th className="pb-1.5 text-left font-medium">Partner</th>
              <th className="pb-1.5 text-left font-medium">Rg.-Nr.</th>
              <th className="pb-1.5 text-right font-medium">Betrag</th>
            </tr>
          </thead>
          <tbody>
            {sortiert.map(r => {
              const ueberfaellig = r.faellig_am && r.faellig_am < heute
              return (
                <tr key={r.id} className="border-b border-slate-50 dark:border-slate-700 last:border-0">
                  <td className={`py-2 pr-4 whitespace-nowrap font-medium ${ueberfaellig ? 'text-red-600 dark:text-red-400' : 'text-amber-600 dark:text-amber-400'}`}>
                    {r.faellig_am ? formatDatum(r.faellig_am) : '—'}
                    {ueberfaellig && <span className="ml-1.5 text-[10px] bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded px-1">Überfällig</span>}
                  </td>
                  <td className="py-2 pr-4">
                    <span className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${r.typ === 'eingang' ? 'bg-orange-50 dark:bg-orange-950 text-orange-600 dark:text-orange-400' : 'bg-blue-50 dark:bg-blue-950 text-blue-600 dark:text-blue-400'}`}>
                      {r.typ === 'eingang' ? 'Eingang' : 'Ausgang'}
                    </span>
                  </td>
                  <td className="py-2 pr-4 text-slate-700 dark:text-slate-200 truncate max-w-[140px]">
                    {r.typ === 'ausgang' ? (r.kunde_name ?? r.partner_freitext ?? '—') : (r.lieferant_name ?? r.partner_freitext ?? '—')}
                  </td>
                  <td className="py-2 pr-4 font-mono text-xs text-slate-400 dark:text-slate-500">{r.rechnungsnummer ?? '—'}</td>
                  <td className="py-2 text-right font-medium text-slate-800 dark:text-slate-100 whitespace-nowrap">{formatEuro(r.brutto_gesamt)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ── Dashboard-Konfiguration ──────────────────────────────────────────────────

interface DashboardQuicklink {
  id: string
  label: string
  url: string
  icon: string | null
  anzeigemodus: 'icon' | 'text' | 'beides'
}

interface DashboardConfig {
  widget_order: string[]
  widget_visibility: Record<string, boolean>
  quicklinks: DashboardQuicklink[]
}

const WIDGET_DEFS: Array<{ id: string; label: string; warnung: boolean; nurTransferleistungen?: boolean; nurMahnwesen?: boolean; nurKontostaende?: boolean }> = [
  { id: 'buchfuehrung',        label: 'Buchführungspflicht-Warnung',        warnung: true },
  { id: 'ueberzahlung',        label: 'Überzahlung',                        warnung: false },
  { id: 'lieferantenguthaben', label: 'Lieferantenguthaben',                warnung: false },
  { id: 'kleinunternehmer',    label: 'Kleinunternehmer-Warnung',           warnung: true },
  { id: 'lager',               label: 'Lagerwarnung',                       warnung: false },
  { id: 'fristen',             label: 'Steuer-Fristen',                     warnung: true },
  { id: 'quicklinks',          label: 'Schnellzugriff',                     warnung: false },
  { id: 'zufluss_monitor',     label: 'Zufluss-Monitor (Transferleistungen)', warnung: false, nurTransferleistungen: true },
  { id: 'mahnwesen_faellig',   label: 'Mahnungen fällig',                   warnung: false, nurMahnwesen: true },
  { id: 'postfach',            label: 'Rechnungspostfach',                  warnung: false },
  { id: 'angebote_ablauf',     label: 'Angebote laufen ab',                 warnung: false },  // Issue #701
  // Issue #670: standardmäßig ausgeblendet (nicht in DEFAULT_CONFIG.widget_visibility)
  { id: 'kontostaende',        label: 'Kontostände',                        warnung: false, nurKontostaende: true },
  { id: 'cockpit_widget',      label: 'Cockpit (Monatsvergleich)',          warnung: false },
  { id: 'kacheln',             label: 'Zahlungen (brutto) / Saldo',     warnung: false },
  { id: 'faellige',            label: 'Fällige Rechnungen',                 warnung: false },
  { id: 'letzte_buchungen',    label: 'Letzte Buchungen',                   warnung: false },
]

const NON_HIDEABLE = new Set(['buchfuehrung', 'kleinunternehmer', 'fristen', 'kacheln'])

const DEFAULT_CONFIG: DashboardConfig = {
  widget_order: WIDGET_DEFS.map(w => w.id),
  widget_visibility: {
    ueberzahlung: true, lieferantenguthaben: true, lager: true,
    quicklinks: true, zufluss_monitor: true, mahnwesen_faellig: true, postfach: true, angebote_ablauf: true, faellige: true, letzte_buchungen: true,
  },
  quicklinks: [],
}

const QUICKLINK_ICONS = [
  'account_balance', 'language', 'computer', 'mail', 'calculate',
  'receipt_long', 'business_center', 'shopping_cart', 'phone',
  'calendar_month', 'folder_open', 'cloud', 'gavel', 'person',
  'link', 'open_in_new',
]

function parseConfig(raw: string | null | undefined): DashboardConfig {
  if (!raw) return DEFAULT_CONFIG
  try {
    const p = JSON.parse(raw) as Partial<DashboardConfig>
    const allIds = WIDGET_DEFS.map(w => w.id)
    const saved = Array.isArray(p.widget_order) ? p.widget_order.filter(id => allIds.includes(id)) : []
    // Neue Widgets an ihrer Standardposition einsortieren (hinter ihrem Vorgänger aus WIDGET_DEFS)
    // statt ans Ende - sonst landet z. B. das Postfach-Widget (Issue #592) unter „Letzte Buchungen“
    const order = [...saved]
    allIds.forEach((id, i) => {
      if (order.includes(id)) return
      const vorgaenger = allIds.slice(0, i).reverse().find(v => order.includes(v))
      order.splice(vorgaenger ? order.indexOf(vorgaenger) + 1 : 0, 0, id)
    })
    return {
      widget_order: order,
      widget_visibility: { ...DEFAULT_CONFIG.widget_visibility, ...(p.widget_visibility ?? {}) },
      quicklinks: Array.isArray(p.quicklinks) ? p.quicklinks : [],
    }
  } catch { return DEFAULT_CONFIG }
}

async function openExternUrl(url: string) {
  if (!url) return
  const { isTauri, invoke } = await import('@tauri-apps/api/core')
  if (isTauri()) {
    // Programme/Pfade fragt Rust beim ersten Mal per Dialog nach (Security-Audit F12) –
    // bei „Abbrechen“ kommt ein Fehler zurück, dann bewusst nichts weiter öffnen.
    try { await invoke('open_url', { url }) } catch { /* abgebrochen oder nicht öffnbar */ }
    return
  }
  window.open(url, '_blank', 'noopener')
}

function QuicklinksWidget({ links }: { links: DashboardQuicklink[] }) {
  if (links.length === 0) return null
  return (
    <div className="flex flex-wrap gap-2 mb-4">
      {links.map(link => (
        <button
          key={link.id}
          onClick={() => openExternUrl(link.url)}
          title={link.anzeigemodus === 'icon' ? link.label : undefined}
          className="flex items-center gap-1.5 px-3 py-2 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl text-sm text-slate-700 dark:text-slate-200 hover:bg-indigo-50 dark:hover:bg-slate-700 hover:border-indigo-300 dark:hover:border-indigo-600 transition-colors shadow-sm"
        >
          {(link.anzeigemodus === 'icon' || link.anzeigemodus === 'beides') && link.icon && (
            <span className="material-symbols-outlined" style={{ fontSize: '1.1rem' }}>{link.icon}</span>
          )}
          {(link.anzeigemodus === 'text' || link.anzeigemodus === 'beides') && (
            <span>{link.label}</span>
          )}
          {link.anzeigemodus === 'icon' && !link.icon && <span>{link.label}</span>}
        </button>
      ))}
    </div>
  )
}

function DashboardKonfigModal({
  config,
  onSave,
  onClose,
  saving,
  hatTransferleistungen,
  hatMahnwesen,
  hatKontostaende,
}: {
  config: DashboardConfig
  onSave: (c: DashboardConfig) => void
  onClose: () => void
  saving: boolean
  hatTransferleistungen: boolean
  hatMahnwesen: boolean
  hatKontostaende: boolean
}) {
  const [order, setOrder] = useState(config.widget_order)
  const [visibility, setVisibility] = useState(config.widget_visibility)
  const [links, setLinks] = useState<DashboardQuicklink[]>(config.quicklinks)
  const [editLinkId, setEditLinkId] = useState<string | null>(null)
  const [neuLinkAktiv, setNeuLinkAktiv] = useState(false)
  const [neuLink, setNeuLink] = useState<Omit<DashboardQuicklink, 'id'>>({
    label: '', url: '', icon: null, anzeigemodus: 'beides',
  })

  function moveWidget(idx: number, dir: -1 | 1) {
    const n = [...order]; const j = idx + dir
    if (j < 0 || j >= n.length) return
    ;[n[idx], n[j]] = [n[j], n[idx]]; setOrder(n)
  }

  function moveLink(idx: number, dir: -1 | 1) {
    const n = [...links]; const j = idx + dir
    if (j < 0 || j >= n.length) return
    ;[n[idx], n[j]] = [n[j], n[idx]]; setLinks(n)
  }

  function addLink() {
    if (!neuLink.label.trim()) return
    const id = (typeof crypto !== 'undefined' && crypto.randomUUID) ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`
    setLinks(l => [...l, { id, ...neuLink, label: neuLink.label.trim(), url: neuLink.url.trim() }])
    setNeuLink({ label: '', url: '', icon: null, anzeigemodus: 'beides' })
    setNeuLinkAktiv(false)
  }

  function updateLink(id: string, changes: Partial<DashboardQuicklink>) {
    setLinks(l => l.map(x => x.id === id ? { ...x, ...changes } : x))
  }

  const iconPicker = (sel: string | null, onSel: (ic: string | null) => void) => (
    <div className="flex flex-wrap gap-1.5">
      <button type="button" onClick={() => onSel(null)}
        className={`px-2 py-1 text-xs rounded border transition-colors ${!sel ? 'bg-indigo-100 border-indigo-400 text-indigo-700 dark:bg-indigo-900/50 dark:border-indigo-500 dark:text-indigo-300' : 'border-slate-200 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:border-slate-400'}`}
      >kein Icon</button>
      {QUICKLINK_ICONS.map(ic => (
        <button key={ic} type="button" onClick={() => onSel(ic)} title={ic}
          className={`p-1.5 rounded border transition-colors ${sel === ic ? 'bg-indigo-100 border-indigo-400 text-indigo-700 dark:bg-indigo-900/50 dark:border-indigo-500 dark:text-indigo-300' : 'border-slate-200 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:border-slate-400'}`}
        >
          <span className="material-symbols-outlined" style={{ fontSize: '1.1rem' }}>{ic}</span>
        </button>
      ))}
    </div>
  )

  const anzeigeButtons = (cur: 'icon' | 'text' | 'beides', onChange: (m: 'icon' | 'text' | 'beides') => void) => (
    <div className="flex gap-2">
      {(['icon', 'text', 'beides'] as const).map(m => (
        <button key={m} type="button" onClick={() => onChange(m)}
          className={`px-3 py-1 text-xs rounded-lg border transition-colors ${cur === m ? 'bg-indigo-100 border-indigo-400 text-indigo-700 dark:bg-indigo-900/50 dark:border-indigo-500 dark:text-indigo-300' : 'border-slate-200 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:border-slate-400'}`}
        >{m === 'icon' ? 'Nur Icon' : m === 'text' ? 'Nur Text' : 'Icon + Text'}</button>
      ))}
    </div>
  )

  const linkForm = (label: string, url: string, icon: string | null, anzeigemodus: 'icon' | 'text' | 'beides',
    onLabel: (v: string) => void, onUrl: (v: string) => void,
    onIcon: (v: string | null) => void, onAnzeige: (v: 'icon' | 'text' | 'beides') => void
  ) => (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="text-xs text-slate-500 dark:text-slate-400 mb-1 block">Name</label>
          <input type="text" value={label} onChange={e => onLabel(e.target.value)}
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm dark:bg-slate-700 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            placeholder="z.B. Online-Banking" />
        </div>
        <div>
          <label className="text-xs text-slate-500 dark:text-slate-400 mb-1 block">URL / Pfad</label>
          <input type="text" value={url} onChange={e => onUrl(e.target.value)}
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm dark:bg-slate-700 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            placeholder="https://... oder C:\Programme\..." />
        </div>
      </div>
      <div>
        <label className="text-xs text-slate-500 dark:text-slate-400 mb-1.5 block">Icon</label>
        {iconPicker(icon, onIcon)}
      </div>
      <div>
        <label className="text-xs text-slate-500 dark:text-slate-400 mb-1.5 block">Beschriftung</label>
        {anzeigeButtons(anzeigemodus, onAnzeige)}
      </div>
    </div>
  )

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 p-4 overflow-y-auto">
      <div className="bg-white dark:bg-slate-800 rounded-2xl shadow-xl w-full max-w-2xl my-8">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-700">
          <h2 className="text-lg font-semibold text-slate-800 dark:text-slate-100">Dashboard konfigurieren</h2>
          <button type="button" onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200">
            <span className="material-symbols-outlined">close</span>
          </button>
        </div>

        <div className="px-6 py-5 space-y-8">
          {/* Schnellzugriff-Links */}
          <section>
            <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-300 mb-3">Schnellzugriff-Links</h3>
            <div className="space-y-2">
              {links.map((link, idx) => (
                <div key={link.id} className="border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden">
                  <div className="flex items-center gap-2 px-3 py-2 bg-slate-50 dark:bg-slate-900/40">
                    <div className="flex flex-col">
                      <button type="button" onClick={() => moveLink(idx, -1)} disabled={idx === 0}
                        className="text-slate-400 hover:text-slate-600 disabled:opacity-25 leading-none">
                        <span className="material-symbols-outlined" style={{ fontSize: '0.9rem' }}>arrow_upward</span>
                      </button>
                      <button type="button" onClick={() => moveLink(idx, 1)} disabled={idx === links.length - 1}
                        className="text-slate-400 hover:text-slate-600 disabled:opacity-25 leading-none">
                        <span className="material-symbols-outlined" style={{ fontSize: '0.9rem' }}>arrow_downward</span>
                      </button>
                    </div>
                    {link.icon && <span className="material-symbols-outlined text-slate-500 dark:text-slate-400" style={{ fontSize: '1.1rem' }}>{link.icon}</span>}
                    <span className="flex-1 text-sm font-medium text-slate-700 dark:text-slate-200 truncate">{link.label || '(kein Name)'}</span>
                    <span className="text-xs text-slate-400 dark:text-slate-500 truncate max-w-[180px] hidden sm:block">{link.url}</span>
                    <button type="button"
                      onClick={() => setEditLinkId(editLinkId === link.id ? null : link.id)}
                      className={`${editLinkId === link.id ? 'text-indigo-500' : 'text-slate-400 hover:text-indigo-500'}`}>
                      <span className="material-symbols-outlined" style={{ fontSize: '1.1rem' }}>edit</span>
                    </button>
                    <button type="button" onClick={() => { setLinks(l => l.filter(x => x.id !== link.id)); if (editLinkId === link.id) setEditLinkId(null) }}
                      className="text-slate-400 hover:text-red-500">
                      <span className="material-symbols-outlined" style={{ fontSize: '1.1rem' }}>delete</span>
                    </button>
                  </div>
                  {editLinkId === link.id && (
                    <div className="px-3 py-3 border-t border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800">
                      {linkForm(link.label, link.url, link.icon, link.anzeigemodus,
                        v => updateLink(link.id, { label: v }),
                        v => updateLink(link.id, { url: v }),
                        v => updateLink(link.id, { icon: v }),
                        v => updateLink(link.id, { anzeigemodus: v }),
                      )}
                    </div>
                  )}
                </div>
              ))}

              {!neuLinkAktiv ? (
                <button type="button" onClick={() => setNeuLinkAktiv(true)}
                  className="flex items-center gap-1.5 text-sm text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300 font-medium mt-1">
                  <span className="material-symbols-outlined" style={{ fontSize: '1.1rem' }}>add_circle</span>
                  Link hinzufügen
                </button>
              ) : (
                <div className="border border-indigo-300 dark:border-indigo-700 rounded-xl p-3 bg-indigo-50/40 dark:bg-indigo-950/20">
                  {linkForm(neuLink.label, neuLink.url, neuLink.icon, neuLink.anzeigemodus,
                    v => setNeuLink(n => ({ ...n, label: v })),
                    v => setNeuLink(n => ({ ...n, url: v })),
                    v => setNeuLink(n => ({ ...n, icon: v })),
                    v => setNeuLink(n => ({ ...n, anzeigemodus: v })),
                  )}
                  <div className="flex gap-2 mt-3">
                    <button type="button" onClick={addLink} disabled={!neuLink.label.trim()}
                      className="px-4 py-1.5 bg-indigo-600 hover:bg-indigo-700 text-white text-sm rounded-lg font-medium disabled:opacity-50">
                      Hinzufügen
                    </button>
                    <button type="button" onClick={() => { setNeuLinkAktiv(false); setNeuLink({ label: '', url: '', icon: null, anzeigemodus: 'beides' }) }}
                      className="px-4 py-1.5 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 text-sm rounded-lg hover:bg-slate-100 dark:hover:bg-slate-700">
                      Abbrechen
                    </button>
                  </div>
                </div>
              )}
            </div>
          </section>

          {/* Widget-Reihenfolge */}
          <section>
            <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-300 mb-3">Widget-Reihenfolge</h3>
            <div className="space-y-1.5">
              {order.map((id, idx) => {
                const def = WIDGET_DEFS.find(w => w.id === id)
                if (!def) return null
                if (def.nurTransferleistungen && !hatTransferleistungen) return null
                if (def.nurMahnwesen && !hatMahnwesen) return null
                if (def.nurKontostaende && !hatKontostaende) return null
                const canHide = !NON_HIDEABLE.has(id)
                const isVisible = canHide ? (visibility[id] ?? id !== 'kontostaende') : true
                return (
                  <div key={id} className={`flex items-center gap-2 px-3 py-2 rounded-lg border ${isVisible ? 'bg-white dark:bg-slate-800/60 border-slate-200 dark:border-slate-700' : 'bg-slate-50 dark:bg-slate-900/40 border-slate-200/60 dark:border-slate-700/50 opacity-55'}`}>
                    <div className="flex flex-col">
                      <button type="button" onClick={() => moveWidget(idx, -1)} disabled={idx === 0}
                        className="text-slate-400 hover:text-slate-600 disabled:opacity-25 leading-none">
                        <span className="material-symbols-outlined" style={{ fontSize: '0.9rem' }}>arrow_upward</span>
                      </button>
                      <button type="button" onClick={() => moveWidget(idx, 1)} disabled={idx === order.length - 1}
                        className="text-slate-400 hover:text-slate-600 disabled:opacity-25 leading-none">
                        <span className="material-symbols-outlined" style={{ fontSize: '0.9rem' }}>arrow_downward</span>
                      </button>
                    </div>
                    <span className="flex-1 text-sm text-slate-700 dark:text-slate-200">{def.label}</span>
                    {def.warnung ? (
                      <span title="Warnung – immer eingeblendet" className="material-symbols-outlined text-amber-400" style={{ fontSize: '1rem' }}>lock</span>
                    ) : NON_HIDEABLE.has(id) ? (
                      <span title="Immer eingeblendet" className="material-symbols-outlined text-slate-300 dark:text-slate-600" style={{ fontSize: '1rem' }}>lock</span>
                    ) : (
                      <button type="button"
                        onClick={() => setVisibility(v => ({ ...v, [id]: !(v[id] ?? true) }))}
                        title={isVisible ? 'Widget ausblenden' : 'Widget einblenden'}
                        className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-300"
                      >
                        <span className="material-symbols-outlined" style={{ fontSize: '1rem' }}>{isVisible ? 'visibility' : 'visibility_off'}</span>
                      </button>
                    )}
                  </div>
                )
              })}
            </div>
          </section>
        </div>

        <div className="flex justify-end gap-3 px-6 py-4 border-t border-slate-200 dark:border-slate-700">
          <button type="button" onClick={onClose}
            className="px-4 py-2 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-xl text-sm hover:bg-slate-100 dark:hover:bg-slate-700">
            Abbrechen
          </button>
          <button type="button"
            onClick={() => onSave({ widget_order: order, widget_visibility: visibility, quicklinks: links })}
            disabled={saving}
            className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-sm font-medium disabled:opacity-50">
            {saving ? 'Speichern…' : 'Speichern'}
          </button>
        </div>
      </div>
    </div>
  )
}

// ── Cockpit-Widget ─────────────────────────────────────────────────────────────

function trendPfeil(jetzt: number, vorjahr: number): { pfeil: string; farbe: string; diff: string } {
  if (vorjahr === 0) return { pfeil: '—', farbe: 'text-slate-400', diff: '' }
  const delta = ((jetzt - vorjahr) / Math.abs(vorjahr)) * 100
  const abs = Math.abs(delta).toFixed(1)
  if (delta > 0.5)  return { pfeil: '↑', farbe: 'text-emerald-500', diff: `+${abs} %` }
  if (delta < -0.5) return { pfeil: '↓', farbe: 'text-red-500',     diff: `−${abs} %` }
  return { pfeil: '→', farbe: 'text-slate-400', diff: `±0 %` }
}

// Issue #603: Rechenwege von Cockpit-Widget und Kacheln offenlegen
const COCKPIT_HINWEIS =
  'Netto-Beträge (ohne Umsatzsteuer/Vorsteuer) des laufenden Monats, gerechnet wie die EÜR: ' +
  'nur Kategorien mit EÜR-Zeile, ohne Anlagekäufe, ohne Umsatzsteuer-Zahlungen/-Erstattungen ans ' +
  'Finanzamt und ohne Privatbuchungen.'
const KACHELN_HINWEIS =
  'Brutto-Beträge (mit Umsatzsteuer/Vorsteuer) aller Buchungen im gewählten Zeitraum, so wie das Geld ' +
  'geflossen ist. Mitgezählt werden auch Anlagekäufe, Umsatzsteuer-Zahlungen/-Erstattungen und ' +
  'Kategorien ohne EÜR-Zeile, nicht aber Privatbuchungen und durchlaufende Posten. Deshalb weichen die ' +
  'Werte vom Cockpit (netto, nur EÜR-relevant) und von der EÜR ab.'

function zeitraumText(modus: FilterModus, monat: string, datum: string, von: string, bis: string, jahr: number): string {
  const de = (iso: string) => iso ? iso.split('-').reverse().join('.') : '…'
  if (modus === 'monat') {
    const [j, m] = monat.split('-').map(Number)
    return new Date(j, (m || 1) - 1, 1).toLocaleDateString('de-DE', { month: 'long', year: 'numeric' })
  }
  if (modus === 'datum') return de(datum)
  if (modus === 'zeitraum') return `${de(von)} – ${de(bis)}`
  return String(jahr)
}

function CockpitWidget() {
  const navigate = useNavigate()
  const now      = new Date()
  const jahr     = now.getFullYear()
  const monat    = now.getMonth() + 1
  const wertAkt  = `${jahr}-${String(monat).padStart(2, '0')}`
  const wertVj   = `${jahr - 1}-${String(monat).padStart(2, '0')}`

  const { data: akt } = useQuery<CockpitDaten>({
    queryKey: ['cockpit', 'monat', wertAkt],
    queryFn: () => getCockpit('monat', wertAkt),
    staleTime: 60_000,
  })
  const { data: vj } = useQuery<CockpitDaten>({
    queryKey: ['cockpit', 'monat', wertVj],
    queryFn: () => getCockpit('monat', wertVj),
    staleTime: 60_000,
  })

  const monate_de = ['Jan','Feb','Mär','Apr','Mai','Jun','Jul','Aug','Sep','Okt','Nov','Dez']
  const monatLabel = `${monate_de[monat - 1]} ${jahr}`

  const kpis = [
    {
      label: 'Einnahmen',
      jetzt: akt?.kpis.einnahmen ?? null,
      vj:    vj?.kpis.einnahmen  ?? 0,
      farbe: 'text-emerald-600 dark:text-emerald-400',
    },
    {
      label: 'Ausgaben',
      jetzt: akt?.kpis.ausgaben ?? null,
      vj:    vj?.kpis.ausgaben  ?? 0,
      farbe: 'text-red-500 dark:text-red-400',
    },
    {
      label: 'Gewinn',
      jetzt: akt?.kpis.gewinn ?? null,
      vj:    vj?.kpis.gewinn  ?? 0,
      farbe: (akt?.kpis.gewinn ?? 0) >= 0 ? 'text-blue-600 dark:text-blue-400' : 'text-red-600 dark:text-red-400',
    },
  ]

  return (
    <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700">
      <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between">
        <div>
          <h3 className="font-semibold text-slate-700 dark:text-slate-200 flex items-center gap-1.5">
            Cockpit
            <InfoTooltip side="bottom" text={COCKPIT_HINWEIS} />
          </h3>
          <p className="text-xs text-slate-400 dark:text-slate-500">{monatLabel} (immer der laufende Monat) · netto</p>
        </div>
        <button
          onClick={() => navigate('/cockpit')}
          className="text-xs text-blue-500 hover:text-blue-700 dark:hover:text-blue-300 transition-colors"
        >
          Zum Cockpit →
        </button>
      </div>
      <div className="grid grid-cols-3 divide-x divide-slate-100 dark:divide-slate-700">
        {kpis.map(k => {
          const trend = k.jetzt !== null ? trendPfeil(k.jetzt, k.vj) : null
          return (
            <div key={k.label} className="px-4 py-4">
              <p className="text-xs text-slate-500 dark:text-slate-400 mb-1">{k.label}</p>
              <p className={`text-lg font-bold tabular-nums ${k.farbe}`}>
                {k.jetzt !== null
                  ? new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(k.jetzt)
                  : '—'}
              </p>
              {trend && (
                <p className={`text-xs tabular-nums mt-0.5 ${trend.farbe}`}>
                  {trend.pfeil} {trend.diff}
                  <span className="text-slate-400 dark:text-slate-500 ml-1">vs. Vorjahr</span>
                </p>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

export function Dashboard() {
  const mxAuto = useMxAuto()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [konfModus, setKonfModus] = useState(false)

  // Filter: Lazy-Init aus Store → bleibt beim Navigieren erhalten bis Programmende.
  // Das Schreiben in den modulweiten Store ist gewollt (überlebt das Unmount der Seite) und
  // passiert nur in Event-Handlern, nie beim Rendern - deshalb hier bewusst freigegeben.
  /* eslint-disable react-hooks/immutability */
  const [filterModus, _setFilterModus] = useState<FilterModus>(() => (dashboardFilter.modus as FilterModus) ?? 'monat')
  const setFilterModus = (m: FilterModus) => { dashboardFilter.modus = m; _setFilterModus(m) }

  const [monat, _setMonat] = useState<string>(() => dashboardFilter.monat)
  const setMonat = (m: string) => { dashboardFilter.monat = m; _setMonat(m) }

  const [datum, _setDatum] = useState<string>(() => dashboardFilter.datum)
  const setDatum = (d: string) => { dashboardFilter.datum = d; _setDatum(d) }

  const [datumVon, _setDatumVon] = useState<string>(() => dashboardFilter.datumVon)
  const setDatumVon = (d: string) => { dashboardFilter.datumVon = d; _setDatumVon(d) }

  const [datumBis, _setDatumBis] = useState<string>(() => dashboardFilter.datumBis)
  const setDatumBis = (d: string) => { dashboardFilter.datumBis = d; _setDatumBis(d) }
  /* eslint-enable react-hooks/immutability */

  const aktivesJahr = new Date().getFullYear()
  const filterParams =
    filterModus === 'monat'
      ? { monat }
      : filterModus === 'datum'
      ? { datum_von: datum, datum_bis: datum }
      : filterModus === 'zeitraum'
      ? { datum_von: datumVon, datum_bis: datumBis }
      : { datum_von: `${aktivesJahr}-01-01`, datum_bis: `${aktivesJahr}-12-31` }

  const { data: eintraege } = useQuery({
    queryKey: ['journal', filterModus, monat, datum, datumVon, datumBis],
    queryFn: () => getJournal(filterParams),
  })

  const { data: unternehmen } = useQuery({
    queryKey: ['unternehmen'],
    queryFn: getUnternehmen,
    staleTime: 1000 * 60 * 10,
  })

  const konfig = parseConfig(unternehmen?.dashboard_config)

  const { mutate: saveKonfig, isPending: konfSaving } = useMutation({
    mutationFn: (c: DashboardConfig) => updateUnternehmen({ dashboard_config: JSON.stringify(c) }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['unternehmen'] }); setKonfModus(false) },
  })

  const [zuflussAnsicht, setZuflussAnsicht] = useState<ZuflussAnsicht>('monat')

  const zeitraum = unternehmen?.leistungsbescheid_monat
    ? getAbrechnungszeitraum(unternehmen.leistungsbescheid_monat)
    : null

  // Aktuellen Monat für Zufluss-Monitor (Monat-Ansicht)
  const { data: aktuelleEintraege, isFetching: monatLaedt } = useQuery({
    queryKey: ['journal-aktuell', aktuellerMonat()],
    queryFn: () => getJournal({ monat: aktuellerMonat() }),
    enabled: unternehmen?.bezieht_transferleistungen === true,
    staleTime: 1000 * 60 * 5,
  })

  // Abrechnungszeitraum (6 Monate) – wird vorgeladen sobald leistungsbescheid_monat gesetzt ist
  const { data: zeitraumEintraege, isFetching: zeitraumLaedt } = useQuery({
    queryKey: ['journal-zeitraum', zeitraum?.von, zeitraum?.bis],
    queryFn: () => getJournal({ datum_von: zeitraum!.von, datum_bis: zeitraum!.bis }),
    enabled: unternehmen?.bezieht_transferleistungen === true && !!zeitraum,
    staleTime: 1000 * 60 * 5,
  })

  const { data: faellige } = useQuery({
    queryKey: ['rechnungen', 'faellig'],
    queryFn: () => getFaelligeRechnungen(7),
    staleTime: 1000 * 60 * 5,
  })

  const { data: zmPruefung } = useQuery({
    queryKey: ['zm-pruefen'],
    queryFn: pruefZM,
    staleTime: 1000 * 60 * 60,
    enabled: !unternehmen?.ist_kleinunternehmer,
  })

  const alle = eintraege ?? []

  // Betriebsbuchungen (ohne Privat)
  // Issue #564: Durchlaufende Posten (Neutral) sind weder Einnahme noch Ausgabe
  const betrieb = alle.filter((e) => e.kategorie_kontenart !== 'Privat' && e.kategorie_kontenart !== 'Neutral')
  const privat  = alle.filter((e) => e.kategorie_kontenart === 'Privat')

  const einnahmen = betrieb
    .filter((e) => e.art === 'Einnahme')
    .reduce((s, e) => s + parseFloat(e.brutto_betrag), 0)
  const ausgaben = betrieb
    .filter((e) => e.art === 'Ausgabe')
    .reduce((s, e) => s + parseFloat(e.brutto_betrag), 0)
  const saldo = einnahmen - ausgaben
  const kachelZeitraum = zeitraumText(filterModus, monat, datum, datumVon, datumBis, aktivesJahr)

  // Issue #603 Stufe 2: Kachel öffnet das Journal mit demselben Zeitraum (+ Art). Übrige
  // Journal-Filter werden zurückgesetzt, damit nichts unbemerkt weiter filtert.
  function zeigeImJournal(artFilter: '' | 'Einnahme' | 'Ausgabe', kategorieId = '') {
    const istJahr = filterModus !== 'monat' && filterModus !== 'datum' && filterModus !== 'zeitraum'
    Object.assign(journalFilter, {
      modus: istJahr ? 'alle' : filterModus,
      monat, datum, datumVon, datumBis,
      jahr: aktivesJahr,
      art: artFilter,
      kategorieId,
      zahlungsartTyp: '',
      nurBebuchte: false,
      suche: '',
    })
    navigate('/journal')
  }
  // Issue #603 Stufe 3: Datumsbereich der Kacheln für die Überleitung
  function kachelDatumsbereich(): { von: string; bis: string } {
    if (filterModus === 'monat') {
      const [y, m] = monat.split('-').map(Number)
      const letzter = new Date(y, m, 0).getDate()
      return { von: `${monat}-01`, bis: `${monat}-${String(letzter).padStart(2, '0')}` }
    }
    if (filterModus === 'datum') return { von: datum, bis: datum }
    if (filterModus === 'zeitraum') return { von: datumVon, bis: datumBis }
    return { von: `${aktivesJahr}-01-01`, bis: `${aktivesJahr}-12-31` }
  }
  const [zeigUeberleitung, setZeigUeberleitung] = useState(false)
  const kachelKlasse ='text-left w-full bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-5 hover:border-blue-300 dark:hover:border-blue-600 hover:shadow-sm transition-colors cursor-pointer'
  const kachelTitel = 'Buchungen im Journal anzeigen (dort stehen zusätzlich Privatbuchungen und durchlaufende Posten, die hier nicht mitzählen)'
  const letzteEintraege = alle

  // §11b SGB II Zuflussprinzip: Einnahmen und Ausgaben brutto (tatsächlich geflossene Beträge)
  // Stornos heben sich korrekt auf (brutto +X − brutto X = 0)
  // Verlust = 0 (negatives Einkommen gibt es bei §11b nicht)
  function calcZufluss(entries: typeof aktuelleEintraege) {
    const list = (entries ?? []).filter(
      (e) => e.kategorie_kontenart !== 'Privat' && e.kategorie_kontenart !== 'Neutral' && e.beschreibung !== 'Kassenanfangsbestand'
    )
    const ein = list.filter((e) => e.art === 'Einnahme').reduce((s, e) => s + parseFloat(e.brutto_betrag), 0)
    const aus = list.filter((e) => e.art === 'Ausgabe').reduce((s, e) => s + parseFloat(e.brutto_betrag), 0)
    return Math.max(0, ein - aus)
  }

  const hatZeitraum = !!zeitraum
  const zeitraumAktiv = zuflussAnsicht === 'zeitraum' && hatZeitraum
  // Zeige Periodendaten wenn vorhanden, sonst Monatsdaten als Fallback während des Ladens
  const zufluss = zeitraumAktiv && zeitraumEintraege !== undefined
    ? calcZufluss(zeitraumEintraege)
    : calcZufluss(aktuelleEintraege)

  const jetzt = new Date()
  const monatLabel = `${DE_MONATE[jetzt.getMonth()]} ${jetzt.getFullYear()}`
  // Label wechselt sofort beim Toggle – auch während die Daten noch laden
  const zuflussLabel = zeitraumAktiv ? zeitraum!.label : monatLabel

  const loaded = eintraege !== undefined
  const hatPrivatbuchungen = privat.length > 0
  const zeigeZuflussMonitor = unternehmen?.bezieht_transferleistungen === true
  const { data: mahnwesenEinst } = useQuery({
    queryKey: ['mahnwesen-einstellungen'],
    queryFn: getMahnwesenEinstellungen,
    staleTime: 1000 * 60 * 5,
  })
  const zeigeMahnwesen = mahnwesenEinst?.aktiv === true
  const { data: untKonten } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 5 })
  const zeigeKontostaende = untKonten?.kontostaende_aktiv === true

  function renderWidget(id: string) {
    const vis = konfig.widget_visibility
    switch (id) {
      case 'buchfuehrung': return <BuchfuehrungspflichtWarnung key="buchfuehrung" />
      case 'cockpit_widget': return (vis.cockpit_widget ?? true) ? <CockpitWidget key="cockpit_widget" /> : null
      case 'ueberzahlung': return (vis.ueberzahlung ?? true) ? <UeberzahlungWidget key="ueberzahlung" /> : null
      case 'lieferantenguthaben': return (vis.lieferantenguthaben ?? true) ? <LieferantenguthabenWidget key="lieferantenguthaben" /> : null
      case 'kleinunternehmer': return <KleinunternehmerWarnung key="kleinunternehmer" />
      case 'lager': return (vis.lager ?? true) ? <LagerwarnungWidget key="lager" /> : null
      case 'fristen': return <SteuerFristenBanner key="fristen" />
      case 'quicklinks':
        return (vis.quicklinks ?? true) && konfig.quicklinks.length > 0
          ? <QuicklinksWidget key="quicklinks" links={konfig.quicklinks} />
          : null
      case 'mahnwesen_faellig':
        if (!zeigeMahnwesen) return null
        return (vis.mahnwesen_faellig ?? true) ? <MahnungenFaelligWidget key="mahnwesen_faellig" /> : null
      case 'postfach': return (vis.postfach ?? true) ? <PostfachWidget key="postfach" /> : null
      case 'angebote_ablauf': return (vis.angebote_ablauf ?? true) ? <AngeboteAblaufWidget key="angebote_ablauf" /> : null
      case 'kontostaende':
        return zeigeKontostaende && (vis.kontostaende ?? false) ? <KontostaendeWidget key="kontostaende" /> : null
      case 'zufluss_monitor':
        if (!zeigeZuflussMonitor) return null
        if (!(vis.zufluss_monitor ?? true)) return null
        return (
          <div key="zufluss_monitor" className="mb-6">
            <ZuflussMonitor
              zufluss={zufluss}
              zeitraumLabel={zuflussLabel}
              ansicht={zuflussAnsicht}
              onAnsichtWechsel={setZuflussAnsicht}
              hatZeitraum={hatZeitraum}
              laedt={(zuflussAnsicht === 'zeitraum' && zeitraumLaedt) || (zuflussAnsicht === 'monat' && monatLaedt)}
            />
          </div>
        )
      case 'kacheln':
        return (
          <div key="kacheln">
            <p className="text-xs text-slate-400 dark:text-slate-500 mb-2 pl-1 flex items-center gap-1.5">
              Zahlungen {kachelZeitraum} · brutto
              <InfoTooltip side="bottom" text={KACHELN_HINWEIS} />
              <button
                type="button"
                onClick={() => setZeigUeberleitung(true)}
                className="ml-2 text-blue-500 hover:text-blue-700 dark:hover:text-blue-300"
              >
                Woher kommt der Unterschied zum Cockpit?
              </button>
            </p>
            {zeigUeberleitung && (
              <UeberleitungDialog
                {...kachelDatumsbereich()}
                zeitraumLabel={kachelZeitraum}
                onClose={() => setZeigUeberleitung(false)}
                onKategorie={(z, seite) => {
                  setZeigUeberleitung(false)
                  zeigeImJournal(seite === 'eingaenge' ? 'Einnahme' : 'Ausgabe', z.kategorie_id !== null ? String(z.kategorie_id) : '')
                }}
              />
            )}
            <div className="grid grid-cols-3 gap-4 mb-2">
              <button type="button" onClick={() => zeigeImJournal('Einnahme')} title={kachelTitel} className={kachelKlasse}>
                <p className="text-sm text-slate-500 dark:text-slate-400 mb-1">Zahlungseingänge</p>
                <p className="text-2xl font-bold text-green-600">{loaded ? formatEuro(einnahmen) : '—'}</p>
              </button>
              <button type="button" onClick={() => zeigeImJournal('Ausgabe')} title={kachelTitel} className={kachelKlasse}>
                <p className="text-sm text-slate-500 dark:text-slate-400 mb-1">Zahlungsausgänge</p>
                <p className="text-2xl font-bold text-red-600">{loaded ? formatEuro(ausgaben) : '—'}</p>
              </button>
              <button type="button" onClick={() => zeigeImJournal('')} title={kachelTitel} className={kachelKlasse}>
                <p className="text-sm text-slate-500 dark:text-slate-400 mb-1">Saldo</p>
                <p className={`text-2xl font-bold ${saldo >= 0 ? 'text-blue-600' : 'text-red-700'}`}>{loaded ? formatEuro(saldo) : '—'}</p>
              </button>
            </div>
            {hatPrivatbuchungen ? (
              <p className="text-xs text-slate-400 dark:text-slate-500 mb-6 pl-1">
                🏠 {privat.length} Privatbuchung{privat.length !== 1 ? 'en' : ''} (
                {formatEuro(privat.reduce((s, e) => s + parseFloat(e.brutto_betrag), 0))}) im
                gewählten Zeitraum – nicht in den Kacheln enthalten.
              </p>
            ) : <div className="mb-6" />}
            {zmPruefung?.faellig && (
              <div onClick={() => navigate('/zm')}
                className="flex items-center gap-3 bg-amber-50 dark:bg-amber-950/40 border border-amber-300 dark:border-amber-700 rounded-xl px-5 py-3 mb-4 cursor-pointer hover:bg-amber-100 dark:hover:bg-amber-950/60 transition-colors"
              >
                <span className="text-2xl">🇪🇺</span>
                <div className="flex-1">
                  <p className="text-sm font-semibold text-amber-800 dark:text-amber-200">Zusammenfassende Meldung fällig – {zmPruefung.zeitraum_label}</p>
                  <p className="text-xs text-amber-700 dark:text-amber-300">Frist: {zmPruefung.deadline.split('-').reverse().join('.')} · Einzureichen beim BZSt über ELSTER</p>
                </div>
                <span className="text-amber-600 dark:text-amber-400 text-sm">→</span>
              </div>
            )}
          </div>
        )
      case 'faellige':
        return (vis.faellige ?? true) && faellige && faellige.length > 0
          ? <FaelligeKachel key="faellige" rechnungen={faellige} />
          : null
      case 'letzte_buchungen':
        if (!(vis.letzte_buchungen ?? true)) return null
        return (
          <div key="letzte_buchungen" className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700">
            <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between">
              <h3 className="font-semibold text-slate-700 dark:text-slate-200">Letzte Buchungen</h3>
              {letzteEintraege.length > 0 && (
                <span className="text-xs text-slate-400 dark:text-slate-500">{letzteEintraege.length} Einträge</span>
              )}
            </div>
            {letzteEintraege.length === 0 ? (
              <p className="text-slate-400 dark:text-slate-500 text-sm p-5">Keine Buchungen im gewählten Zeitraum.</p>
            ) : (
              <div className="overflow-y-auto resize-y" style={{ height: '240px', minHeight: '96px' }}>
                <table className="w-full text-sm">
                  <tbody>
                    {letzteEintraege.map((e) => (
                      <tr key={e.id} className="border-b border-slate-50 dark:border-slate-700 last:border-0 hover:bg-slate-50 dark:hover:bg-slate-700">
                        <td className="px-5 py-3 text-slate-500 dark:text-slate-400 w-28">{formatDatum(e.datum)}</td>
                        <td className="px-5 py-3 text-slate-400 dark:text-slate-500 w-32 font-mono text-xs">{e.belegnr}</td>
                        <td className="px-5 py-3 text-slate-700 dark:text-slate-200">
                          {e.beschreibung}
                          {e.kategorie_kontenart === 'Privat' && (
                            <span className="ml-1.5 text-[10px] text-purple-500 bg-purple-50 border border-purple-200 rounded px-1 dark:bg-purple-950 dark:border-purple-800">Privat</span>
                          )}
                        </td>
                        <td className={`px-5 py-3 text-right font-medium ${e.kategorie_kontenart === 'Privat' ? 'text-slate-400' : e.art === 'Einnahme' ? 'text-green-600' : 'text-red-600'}`}>
                          {e.art === 'Ausgabe' ? '−' : '+'}{formatEuro(e.brutto_betrag)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )
      default: return null
    }
  }

  return (
    <div className={`p-6 max-w-4xl ${mxAuto}`}>
      {/* Header */}
      <div className="mb-6">
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-2xl font-bold text-slate-800 dark:text-slate-100">Dashboard</h2>
          {/* Konfigurieren */}
          <button onClick={() => setKonfModus(true)} title="Dashboard konfigurieren"
            className="p-1.5 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition-colors">
            <span className="material-symbols-outlined" style={{ fontSize: '1.25rem' }}>settings</span>
          </button>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 mt-3">
          <div className="flex items-center gap-2">
            {filterModus === 'monat' && (
              <input type="month" value={monat} onChange={(e) => setMonat(e.target.value)}
                className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100" />
            )}
            {filterModus === 'datum' && (
              <DateInput value={datum} onChange={setDatum}
                className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100" />
            )}
            {filterModus === 'zeitraum' && (
              <div className="flex items-center gap-2">
                <DateInput value={datumVon} onChange={setDatumVon}
                  className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100" />
                <span className="text-slate-400 dark:text-slate-500 text-sm">bis</span>
                <DateInput value={datumBis} min={datumVon} onChange={setDatumBis}
                  className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100" />
              </div>
            )}
          </div>
          {/* Zeitfilter */}
          <div className="flex rounded-lg border border-slate-300 dark:border-slate-600 overflow-hidden text-sm">
            {(['monat', 'datum', 'zeitraum', 'alle'] as FilterModus[]).map((m) => (
              <button key={m} onClick={() => setFilterModus(m)}
                className={`px-3 py-1.5 transition-colors ${filterModus === m ? 'bg-blue-600 text-white' : 'bg-white text-slate-600 hover:bg-slate-50 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700'}`}>
                {m === 'monat' ? 'Monat' : m === 'datum' ? 'Tag' : m === 'zeitraum' ? 'Zeitraum' : 'Jahr'}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Konfigurierbare Widgets */}
      <div className="space-y-6">
        {konfig.widget_order.map(id => renderWidget(id))}
      </div>

      {/* Konfigurationsmodal */}
      {konfModus && (
        <DashboardKonfigModal
          config={konfig}
          onSave={saveKonfig}
          onClose={() => setKonfModus(false)}
          saving={konfSaving}
          hatTransferleistungen={zeigeZuflussMonitor}
          hatMahnwesen={zeigeMahnwesen}
          hatKontostaende={zeigeKontostaende}
        />
      )}
    </div>
  )
}
