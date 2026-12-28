import { useState, useEffect } from 'react'
import { PartnerVerlauf } from '../../components/DokumentVerlauf'
import { useSearchParams } from 'react-router-dom'
import { ImportDialog } from '../../components/ImportDialog'
import { useAnsicht } from '../../hooks/useAnsicht'
import { useSplitterBreite } from '../../hooks/useSplitterBreite'
import { useDetailBreite } from '../../hooks/useDetailBreite'
import { DetailTrennlinie } from '../../components/DetailTrennlinie'
import { WebseiteLink } from '../../components/WebseiteLink'
import { UstIdnrPruefung } from '../../components/UstIdnrPruefung'
import { TelefonQrCode } from '../../components/TelefonQrCode'
import { LandCombobox } from '../../components/LandCombobox'
import { PlzOrtAutocomplete } from '../../components/PlzOrtAutocomplete'
import { DsgvoMailButton } from '../../components/DsgvoMailButton'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { kontokorrentMailOhneSmtp } from '../../utils/mailOhneSmtp'
import { MailEmpfaengerFelder } from '../../components/MailEmpfaengerFelder'
import { mailAdressenFehler } from '../../utils/mailAdressen'
import { useForm, useWatch } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import {
  getLieferanten, createLieferant, updateLieferant, deleteLieferant,
  anonymisiereLieferant, dsgvoExportLieferant, dsgvoExportLieferantPdf,
  getKontokorrentLieferant, downloadKontokorrentPdfLieferant, sendeKontokorrentMailLieferant,
  getNaechsteKreditorNr, getLieferantenguthaben, forderungVerrechnen, getRechnungen, getJournal, getUnternehmen,
  type Lieferant, type AnonymisierungResult, type KontokorrentBewegung,
  kontokorrentTooltip,
} from '../../api/client'

const schema = z.object({
  firmenname: z.string().min(1, 'Firmenname erforderlich'),
  vorname: z.string().optional(),
  nachname: z.string().optional(),
  strasse: z.string().optional(),
  hausnummer: z.string().optional(),
  plz: z.string().optional(),
  ort: z.string().optional(),
  land: z.string().optional(),
  ust_idnr: z.string().optional(),
  ust_idnr_validiert: z.boolean().optional(),
  ust_idnr_validierung_datum: z.string().nullable().optional(),
  email: z.string().email('Ungültige E-Mail').optional().or(z.literal('')),
  telefon: z.string().optional(),
  mobil: z.string().optional(),
  webseite: z.string().optional(),
  lieferantennummer: z.string().optional(),
  z_hd: z.string().optional(),
  notizen: z.string().optional(),
})

type FormValues = z.infer<typeof schema>

const EMPTY: FormValues = {
  firmenname: '', vorname: '', nachname: '', strasse: '', hausnummer: '',
  plz: '', ort: '', land: 'DE', ust_idnr: '', ust_idnr_validiert: false, ust_idnr_validierung_datum: null,
  email: '', telefon: '', mobil: '', webseite: '',
  lieferantennummer: '', z_hd: '', notizen: '',
}

// ---------------------------------------------------------------------------
// Detail-Panel (rechts)
// ---------------------------------------------------------------------------

function formatEuro(val: string | number): string {
  const n = typeof val === 'string' ? parseFloat(val) : val
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
}

function formatDatum(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

function LieferantDetail({ lieferant, initialTab }: { lieferant: Lieferant; initialTab?: 'kontokorrent' }) {
  const qc = useQueryClient()
  const [tab, setTab] = useState<'details' | 'kontokorrent' | 'ausgaben' | 'verlauf'>(initialTab ?? 'details')
  const [kreditorEdit, setKreditorEdit] = useState(false)
  const [kreditorNr, setKreditorNr] = useState(lieferant.kreditor_nr ?? '')

  const heute = new Date().toISOString().slice(0, 10)
  const jahresStart = `${heute.slice(0, 4)}-01-01`
  const [von, setVon] = useState(jahresStart)
  const [bis, setBis] = useState(heute)
  const [showMail, setShowMail] = useState(false)
  const [mailAn, setMailAn] = useState(lieferant.email ?? '')
  const [mailCc, setMailCc] = useState('')
  const [mailBcc, setMailBcc] = useState('')  // Issue #720
  const [mailHinweis, setMailHinweis] = useState<string | null>(null)
  const { data: untMail } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 10 })
  const bccMoeglich = !!untMail?.smtp_aktiv && !untMail?.thunderbird_aktiv
  const [mailBetreff, setMailBetreff] = useState(`Kontokorrent-Auszug ${heute.slice(0, 4)}`)
  const [mailText, setMailText] = useState('')
  const [mailSent, setMailSent] = useState(false)

  const { data: naechsteNr } = useQuery({
    queryKey: ['naechste-kreditor-nr'],
    queryFn: getNaechsteKreditorNr,
    staleTime: 1000 * 60,
    enabled: !lieferant.kreditor_nr,
  })

  const saveMut = useMutation({
    mutationFn: (nr: string) => updateLieferant(lieferant.id!, { kreditor_nr: nr }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['lieferanten'] }); setKreditorEdit(false) },
  })

  const mailMut = useMutation({
    mutationFn: async () => {
      const ungueltig = mailAdressenFehler(mailAn, mailCc, bccMoeglich ? mailBcc : '')
      if (ungueltig) throw new Error(ungueltig)
      const daten = { an: mailAn, cc: mailCc || undefined, bcc: (bccMoeglich && mailBcc) || undefined, betreff: mailBetreff, text: mailText, von, bis }
      // Issue #582: wie bei Rechnungen - Thunderbird hat Vorrang, ohne SMTP das Mailprogramm
      const unt = await qc.fetchQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 10 })
      if (unt?.thunderbird_aktiv || !unt?.smtp_aktiv) {
        await kontokorrentMailOhneSmtp('lieferanten', lieferant.id!, daten, !!unt?.thunderbird_aktiv)
        return { ok: true, hinweis: null }
      }
      return sendeKontokorrentMailLieferant(lieferant.id!, daten)
    },
    onSuccess: (r) => {
      setMailSent(true)
      setMailHinweis(r?.hinweis ?? null)
      setTimeout(() => { if (!r?.hinweis) setShowMail(false); setMailSent(false) }, 1500)
    },
  })

  // Issue #566: direkt gebuchte Ausgaben (Journal, Split, Buchungsvorlage) - bewusst nicht im
  // Kontokorrent, da sofort bezahlt und nie eine offene Verbindlichkeit
  const { data: direkteAusgaben, isLoading: laedtAusgaben } = useQuery({
    queryKey: ['journal', 'lieferant', lieferant.id],
    queryFn: () => getJournal({ lieferant_id: lieferant.id! }),
    enabled: tab === 'ausgaben' && !!lieferant.id,
    staleTime: 1000 * 60,
  })

  const { data: bewegungen, isLoading: laegtBewegungen } = useQuery({
    queryKey: ['kontokorrent-lieferant', lieferant.id],
    queryFn: () => getKontokorrentLieferant(lieferant.id!),
    enabled: tab === 'kontokorrent',
    staleTime: 1000 * 60,
  })

  // Guthaben-Verrechnung (docs/ROADMAP.md): offenes Lieferantenguthaben direkt aus
  // dem Kontokorrent heraus gegen eine offene Eingangsrechnung verrechnen, analog
  // zur Kunden-Variante in KundenPage.tsx.
  const { data: lieferantenguthabenAlle } = useQuery({
    queryKey: ['lieferantenguthaben', lieferant.id],
    queryFn: () => getLieferantenguthaben(lieferant.id!),
    enabled: tab === 'kontokorrent',
    staleTime: 1000 * 30,
  })
  const offeneGuthaben = (lieferantenguthabenAlle ?? []).filter(f => f.typ === 'lieferantenguthaben' && f.status === 'offen')
  const { data: offeneRechnungenFuerVerrechnung } = useQuery({
    queryKey: ['offene-rechnungen-fuer-verrechnung-lieferant', lieferant.id],
    queryFn: () => getRechnungen({
      typ: 'eingang', dokument_typ: 'Rechnung', zahlungsstatus: ['offen', 'teilweise'], lieferant_id: lieferant.id!,
    }),
    enabled: tab === 'kontokorrent' && offeneGuthaben.length > 0,
  })
  const [zielRechnungJeGuthaben, setZielRechnungJeGuthaben] = useState<Record<number, string>>({})
  const verrechnenMut = useMutation({
    mutationFn: ({ forderungId, rechnungId }: { forderungId: number; rechnungId: number }) =>
      forderungVerrechnen(forderungId, rechnungId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['kontokorrent-lieferant', lieferant.id] })
      qc.invalidateQueries({ queryKey: ['lieferantenguthaben', lieferant.id] })
      qc.invalidateQueries({ queryKey: ['offene-rechnungen-fuer-verrechnung-lieferant', lieferant.id] })
      qc.invalidateQueries({ queryKey: ['forderungen'] })
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
    },
  })

  const gefilterteBewegungen = (bewegungen ?? []).filter(b => b.datum >= von && b.datum <= bis)

  const typLabel: Record<string, string> = {
    rechnung: 'Rechnung', zahlung: 'Zahlung', skonto: 'Skonto', gutschrift: 'Gutschrift', storno: 'Storno',
  }
  const typFarbe: Record<string, string> = {
    rechnung: 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950 dark:text-blue-300 dark:border-blue-800',
    zahlung: 'bg-green-50 text-green-700 border-green-200 dark:bg-green-950 dark:text-green-300 dark:border-green-800',
    skonto: 'bg-green-50 text-green-700 border-green-200 dark:bg-green-950 dark:text-green-300 dark:border-green-800',
    gutschrift: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950 dark:text-amber-300 dark:border-amber-800',
    storno: 'bg-red-50 text-red-700 border-red-200 dark:bg-red-950 dark:text-red-300 dark:border-red-800',
  }

  return (
    <div className="h-full flex flex-col">

      {/* Header */}
      <div className="px-5 py-4 border-b border-slate-200 dark:border-slate-700 shrink-0">
        <h3 className="font-semibold text-slate-800 dark:text-slate-100">{lieferant.firmenname}</h3>
        {(lieferant.vorname || lieferant.nachname) && (
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">{[lieferant.vorname, lieferant.nachname].filter(Boolean).join(' ')}</p>
        )}
        {lieferant.lieferantennummer && (
          <p className="text-xs text-slate-400 dark:text-slate-500 font-mono mt-0.5">{lieferant.lieferantennummer}</p>
        )}
        {/* Tabs */}
        <div className="flex gap-1 mt-3">
          <button onClick={() => setTab('details')}
            className={`flex-1 text-xs py-1 rounded border transition-colors ${tab === 'details' ? 'bg-blue-600 text-white border-blue-600' : 'border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-700'}`}>
            Details
          </button>
          <button onClick={() => setTab('kontokorrent')}
            className={`flex-1 text-xs py-1 rounded border transition-colors ${tab === 'kontokorrent' ? 'bg-blue-600 text-white border-blue-600' : 'border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-700'}`}>
            Kontokorrent
          </button>
          <button onClick={() => setTab('ausgaben')}
            className={`flex-1 text-xs py-1 rounded border transition-colors ${tab === 'ausgaben' ? 'bg-blue-600 text-white border-blue-600' : 'border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-700'}`}>
            Ausgaben
          </button>
          <button onClick={() => setTab('verlauf')}
            className={`flex-1 text-xs py-1 rounded border transition-colors ${tab === 'verlauf' ? 'bg-blue-600 text-white border-blue-600' : 'border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-700'}`}>
            Verlauf
          </button>
        </div>
      </div>

      {/* Scrollbarer Content */}
      <div className="flex-1 overflow-y-auto px-5 py-4">
        {tab === 'verlauf' ? (
          <PartnerVerlauf art="lieferant" id={lieferant.id!} />
        ) : tab === 'ausgaben' ? (
          <div className="space-y-3">
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Direkt gebuchte Ausgaben mit diesem Lieferanten (Journal, Split-Buchung, Buchungsvorlage).
              Zahlungen auf Eingangsrechnungen findest du im Kontokorrent.
            </p>
            {laedtAusgaben ? (
              <p className="text-sm text-slate-400 dark:text-slate-500">Lade…</p>
            ) : !direkteAusgaben?.length ? (
              <p className="text-sm text-slate-400 dark:text-slate-500">Noch keine direkt gebuchten Ausgaben.</p>
            ) : (
              <>
                <ul className="divide-y divide-slate-100 dark:divide-slate-700 text-sm">
                  {direkteAusgaben.map((e) => (
                    <li key={e.id} className="flex items-baseline justify-between gap-3 py-1.5">
                      <div className="min-w-0">
                        <p className={`truncate text-slate-700 dark:text-slate-200 ${e.storniert ? 'line-through opacity-60' : ''}`}>{e.beschreibung}</p>
                        <p className="text-xs text-slate-400 dark:text-slate-500">
                          {new Date(e.datum).toLocaleDateString('de-DE')} · {e.belegnr}
                          {e.storniert && <> · storniert{e.storno_belegnr ? ` (${e.storno_belegnr})` : ''}</>}
                        </p>
                      </div>
                      <span className={`shrink-0 font-medium tabular-nums ${e.storniert ? 'text-slate-400 line-through' : 'text-red-600 dark:text-red-400'}`}>
                        {parseFloat(e.brutto_betrag).toLocaleString('de-DE', { style: 'currency', currency: 'EUR' })}
                      </span>
                    </li>
                  ))}
                </ul>
                <p className="flex justify-between border-t border-slate-200 dark:border-slate-700 pt-2 text-sm font-medium text-slate-700 dark:text-slate-200">
                  <span>Summe (ohne stornierte)</span>
                  <span className="tabular-nums">
                    {direkteAusgaben.filter((e) => !e.storniert)
                      .reduce((s, e) => s + parseFloat(e.brutto_betrag), 0)
                      .toLocaleString('de-DE', { style: 'currency', currency: 'EUR' })}
                  </span>
                </p>
              </>
            )}
          </div>
        ) : tab === 'kontokorrent' ? (
          <div className="space-y-4">
            <div>
              <p className="text-xs font-medium text-slate-500 dark:text-slate-400 mb-1.5">Kreditorennummer</p>
              <div className="flex items-center gap-2">
                {kreditorEdit ? (
                  <>
                    <input
                      type="text"
                      value={kreditorNr}
                      onChange={e => setKreditorNr(e.target.value)}
                      className="text-sm font-mono border border-blue-400 rounded px-2 py-1 w-28 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-1 focus:ring-blue-400"
                      autoFocus
                    />
                    {!kreditorNr && naechsteNr?.naechste_nr && (
                      <button onClick={() => setKreditorNr(naechsteNr.naechste_nr!)}
                        className="text-xs text-blue-500 hover:text-blue-700 dark:text-blue-400 dark:hover:text-blue-200 underline underline-offset-2">
                        {naechsteNr.naechste_nr} übernehmen
                      </button>
                    )}
                    <button
                      onClick={() => saveMut.mutate(kreditorNr)}
                      disabled={saveMut.isPending}
                      className="text-xs px-2 py-1 rounded bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50">
                      Speichern
                    </button>
                    <button
                      onClick={() => { setKreditorNr(lieferant.kreditor_nr ?? ''); setKreditorEdit(false) }}
                      className="text-xs px-2 py-1 rounded border border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-700">
                      Abbrechen
                    </button>
                  </>
                ) : (
                  <>
                    <span className="text-sm font-mono text-slate-700 dark:text-slate-200 bg-slate-100 dark:bg-slate-800 px-2 py-1 rounded">
                      {kreditorNr || <span className="text-slate-400 italic">nicht vergeben</span>}
                    </span>
                    <button
                      onClick={() => setKreditorEdit(true)}
                      title="Kreditorennummer bearbeiten"
                      className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition-colors text-base leading-none">
                      🔒
                    </button>
                    {!kreditorNr && naechsteNr?.naechste_nr && (
                      <span className="text-[10px] text-slate-400 dark:text-slate-500">Nächste freie: {naechsteNr.naechste_nr}</span>
                    )}
                  </>
                )}
              </div>
              {saveMut.isError && (
                <p className="text-xs text-red-500 mt-1">{(saveMut.error as Error)?.message ?? 'Fehler beim Speichern.'}</p>
              )}
            </div>

            {/* Zeitraum + Aktionen */}
            <div className="flex flex-wrap items-end gap-2">
              <div>
                <p className="text-[10px] text-slate-400 dark:text-slate-500 mb-0.5">Von</p>
                <input type="date" value={von} onChange={e => setVon(e.target.value)}
                  className="text-xs border border-slate-300 dark:border-slate-600 rounded px-2 py-1 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200" />
              </div>
              <div>
                <p className="text-[10px] text-slate-400 dark:text-slate-500 mb-0.5">Bis</p>
                <input type="date" value={bis} onChange={e => setBis(e.target.value)}
                  className="text-xs border border-slate-300 dark:border-slate-600 rounded px-2 py-1 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200" />
              </div>
              <button
                onClick={() => downloadKontokorrentPdfLieferant(lieferant.id!, von, bis,
                  lieferant.firmenname || [lieferant.vorname, lieferant.nachname].filter(Boolean).join(' ') || undefined)}
                className="text-xs px-2 py-1 rounded border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700">
                ↓ PDF
              </button>
              <button
                onClick={() => setShowMail(true)}
                className="text-xs px-2 py-1 rounded border border-blue-300 dark:border-blue-700 text-blue-600 dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-blue-950">
                ✉ Mail
              </button>
            </div>

            {/* Mail-Dialog */}
            {showMail && (
              <div className="border border-blue-200 dark:border-blue-800 rounded-lg p-3 space-y-2 bg-blue-50/40 dark:bg-blue-950/30">
                <p className="text-xs font-medium text-slate-600 dark:text-slate-300">Kontokorrent-Auszug per Mail senden</p>
                <MailEmpfaengerFelder kompakt an={mailAn} setAn={setMailAn} cc={mailCc} setCc={setMailCc}
                  bcc={mailBcc} setBcc={bccMoeglich ? setMailBcc : undefined} />
                <div>
                  <p className="text-[10px] text-slate-400 mb-0.5">Betreff</p>
                  <input type="text" value={mailBetreff} onChange={e => setMailBetreff(e.target.value)}
                    className="w-full text-xs border border-slate-300 dark:border-slate-600 rounded px-2 py-1 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200" />
                </div>
                <div>
                  <p className="text-[10px] text-slate-400 mb-0.5">Nachricht</p>
                  <textarea value={mailText} onChange={e => setMailText(e.target.value)} rows={3}
                    className="w-full text-xs border border-slate-300 dark:border-slate-600 rounded px-2 py-1 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 resize-none" />
                </div>
                <div className="flex gap-2">
                  <button onClick={() => mailMut.mutate()} disabled={mailMut.isPending || !mailAn}
                    className="text-xs px-3 py-1 rounded bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50">
                    {mailSent ? '✓ Gesendet' : mailMut.isPending ? 'Sende…' : 'Senden'}
                  </button>
                  <button onClick={() => setShowMail(false)}
                    className="text-xs px-3 py-1 rounded border border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-700">
                    Abbrechen
                  </button>
                </div>
                {mailMut.isError && <p className="text-xs text-red-500">{(mailMut.error as Error)?.message || 'Fehler beim Senden.'}</p>}
                {mailHinweis && <p className="text-xs text-amber-700 dark:text-amber-300">{mailHinweis}</p>}
              </div>
            )}

            {/* Guthaben-Verrechnung */}
            {offeneGuthaben.map((f) => (
              <div key={f.id} className="border border-green-200 dark:border-green-800 rounded-lg p-3 bg-green-50/40 dark:bg-green-950/30 space-y-2">
                <p className="text-xs font-medium text-green-800 dark:text-green-200">
                  Guthaben verfügbar: {formatEuro(f.betrag)}
                </p>
                <div className="flex items-center gap-2">
                  <select
                    value={zielRechnungJeGuthaben[f.id] ?? ''}
                    onChange={(e) => setZielRechnungJeGuthaben((prev) => ({ ...prev, [f.id]: e.target.value }))}
                    className="text-xs border border-slate-300 dark:border-slate-600 rounded px-2 py-1 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 flex-1"
                  >
                    <option value="">Rechnung wählen…</option>
                    {(offeneRechnungenFuerVerrechnung ?? []).map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.rechnungsnummer ?? r.externe_belegnr} · Rest {formatEuro(parseFloat(r.brutto_gesamt) - parseFloat(r.bezahlt_betrag))}
                      </option>
                    ))}
                  </select>
                  <button
                    onClick={() => verrechnenMut.mutate({ forderungId: f.id, rechnungId: parseInt(zielRechnungJeGuthaben[f.id], 10) })}
                    disabled={!zielRechnungJeGuthaben[f.id] || verrechnenMut.isPending}
                    className="text-xs px-3 py-1 rounded bg-green-600 text-white hover:bg-green-700 disabled:opacity-50"
                  >
                    Verrechnen
                  </button>
                </div>
              </div>
            ))}
            {verrechnenMut.isError && <p className="text-xs text-red-500">Fehler beim Verrechnen.</p>}

            {/* Bewegungsliste */}
            <div>
              <p className="text-xs font-medium text-slate-500 dark:text-slate-400 mb-1.5">Kontokorrent</p>
              {laegtBewegungen && <p className="text-xs text-slate-400 dark:text-slate-500">Lade…</p>}
              {!laegtBewegungen && gefilterteBewegungen.length === 0 && (
                <p className="text-xs text-slate-400 dark:text-slate-500 italic">Keine Bewegungen im gewählten Zeitraum.</p>
              )}
              {gefilterteBewegungen.length > 0 && (
                <div className="border border-slate-200 dark:border-slate-700 rounded-lg overflow-x-auto text-xs">
                  <table className="w-full">
                    <thead>
                      <tr className="bg-slate-50 dark:bg-slate-800 text-slate-500 dark:text-slate-400 text-[10px] uppercase tracking-wide">
                        <th className="text-left px-2 py-1.5">Datum</th>
                        <th className="text-left px-2 py-1.5">Typ</th>
                        <th className="text-left px-2 py-1.5 hidden sm:table-cell">Beleg</th>
                        <th className="text-right px-2 py-1.5 min-w-[96px]">Betrag</th>
                        <th className="text-right px-2 py-1.5 min-w-[96px]">Saldo</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-700">
                      {gefilterteBewegungen.map((b: KontokorrentBewegung, i: number) => (
                        <tr key={i} className="hover:bg-slate-50 dark:hover:bg-slate-800/50">
                          <td className="px-2 py-1.5 text-slate-600 dark:text-slate-300 whitespace-nowrap">{formatDatum(b.datum)}</td>
                          <td className="px-2 py-1.5">
                            <span className={`px-1.5 py-0.5 rounded border text-[10px] ${typFarbe[b.typ] ?? ''}`}>
                              {typLabel[b.typ] ?? b.typ}
                            </span>
                          </td>
                          <td className="px-2 py-1.5 text-slate-400 dark:text-slate-500 font-mono hidden sm:table-cell" title={kontokorrentTooltip(b)}>{b.belegnr}</td>
                          <td className={`px-2 py-1.5 text-right font-mono whitespace-nowrap ${b.betrag < 0 ? 'text-green-600 dark:text-green-400' : 'text-slate-700 dark:text-slate-200'}`}>
                            {b.betrag < 0 ? '-' : '+'}{formatEuro(Math.abs(b.betrag))}
                          </td>
                          <td className={`px-2 py-1.5 text-right font-mono font-semibold whitespace-nowrap ${b.saldo <= 0 ? 'text-green-600 dark:text-green-400' : 'text-slate-700 dark:text-slate-200'}`}>
                            {formatEuro(b.saldo)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                    <tfoot>
                      <tr className="bg-slate-50 dark:bg-slate-800 font-semibold border-t border-slate-200 dark:border-slate-700">
                        <td colSpan={3} className="px-2 py-1.5 text-slate-500 dark:text-slate-400 text-[10px] uppercase">Offener Saldo</td>
                        <td colSpan={2} className={`px-2 py-1.5 text-right font-mono ${(gefilterteBewegungen.at(-1)?.saldo ?? 0) <= 0 ? 'text-green-600 dark:text-green-400' : 'text-slate-700 dark:text-slate-200'}`}>
                          {formatEuro(gefilterteBewegungen.at(-1)?.saldo ?? 0)}
                        </td>
                      </tr>
                    </tfoot>
                  </table>
                </div>
              )}
            </div>
          </div>
        ) : (
          <div className="space-y-5">
            {/* Adresse */}
            {(lieferant.strasse || lieferant.ort) && (
              <div>
                <p className="text-xs font-semibold text-slate-400 dark:text-slate-500 uppercase tracking-wide mb-2">Adresse</p>
                <div className="bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg px-3 py-2 space-y-0.5">
                  {lieferant.strasse && (
                    <p className="text-sm text-slate-700 dark:text-slate-200">{lieferant.strasse} {lieferant.hausnummer}</p>
                  )}
                  {lieferant.ort && (
                    <p className="text-sm text-slate-700 dark:text-slate-200">{lieferant.plz} {lieferant.ort}</p>
                  )}
                  {lieferant.land && lieferant.land !== 'DE' && (
                    <p className="text-xs text-slate-500 dark:text-slate-400">{lieferant.land}</p>
                  )}
                </div>
              </div>
            )}

            {/* Kontakt */}
            {(lieferant.email || lieferant.telefon || lieferant.mobil || lieferant.webseite) && (
              <div>
                <p className="text-xs font-semibold text-slate-400 dark:text-slate-500 uppercase tracking-wide mb-2">Kontakt</p>
                <div className="grid grid-cols-1 gap-2">
                  {lieferant.email && (
                    <div>
                      <p className="text-xs text-slate-400 dark:text-slate-500">E-Mail</p>
                      <p className="text-sm text-slate-700 dark:text-slate-200 break-all">{lieferant.email}</p>
                    </div>
                  )}
                  {lieferant.telefon && (
                    <div>
                      <p className="text-xs text-slate-400 dark:text-slate-500">Telefon</p>
                      <div className="flex items-center gap-2">
                        <a href={`tel:${lieferant.telefon}`} className="text-sm text-blue-600 dark:text-blue-400 hover:underline">{lieferant.telefon}</a>
                        <TelefonQrCode telefon={lieferant.telefon} />
                      </div>
                    </div>
                  )}
                  {lieferant.mobil && (
                    <div>
                      <p className="text-xs text-slate-400 dark:text-slate-500">Mobil</p>
                      <div className="flex items-center gap-2">
                        <a href={`tel:${lieferant.mobil}`} className="text-sm text-blue-600 dark:text-blue-400 hover:underline">{lieferant.mobil}</a>
                        <TelefonQrCode telefon={lieferant.mobil} />
                      </div>
                    </div>
                  )}
                  {lieferant.webseite && (
                    <div>
                      <p className="text-xs text-slate-400 dark:text-slate-500">Webseite</p>
                      <WebseiteLink url={lieferant.webseite} />
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* Steuer / Nummern */}
            {lieferant.ust_idnr && (
              <div>
                <p className="text-xs font-semibold text-slate-400 dark:text-slate-500 uppercase tracking-wide mb-2">Steuer</p>
                <div>
                  <p className="text-xs text-slate-400 dark:text-slate-500">USt-IdNr.</p>
                  <p className="text-sm text-slate-700 dark:text-slate-200 font-mono">{lieferant.ust_idnr}</p>
                </div>
              </div>
            )}

            {/* Notizen */}
            {lieferant.notizen && (
              <div>
                <p className="text-xs font-semibold text-slate-400 dark:text-slate-500 uppercase tracking-wide mb-2">Notizen</p>
                <p className="text-sm text-slate-600 dark:text-slate-300 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg p-3 whitespace-pre-wrap">{lieferant.notizen}</p>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Hauptseite
// ---------------------------------------------------------------------------

export function LieferantenPage() {
  const qc = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const { einstellungen } = useAnsicht()
  const manuell = einstellungen.splitter === 'manuell'
  const [splitterBreite, startSplitterDrag] = useSplitterBreite('lieferanten', 33)
  const detailBreite = useDetailBreite('lieferanten')
  const [selected, setSelected] = useState<Lieferant | null>(null)
  const [initialDetailTab, setInitialDetailTab] = useState<'kontokorrent' | undefined>(undefined)
  const [suche, setSuche] = useState('')
  const [editLieferant, setEditLieferant] = useState<Lieferant | null>(null)
  const [showForm, setShowForm] = useState(false)
  const [importOffen, setImportOffen] = useState(false)
  const [deleteFehlgeschlagen, setDeleteFehlgeschlagen] = useState(false)
  const [showDsgvoBestaetigung, setShowDsgvoBestaetigung] = useState(false)
  const [anonymisierungResult, setAnonymisierungResult] = useState<AnonymisierungResult | null>(null)

  const { data: lieferanten, isLoading } = useQuery({
    queryKey: ['lieferanten'],
    queryFn: getLieferanten,
  })

  // ?open=ID&tab=kontokorrent: direkt zu einem Lieferanten springen (z.B. aus der Kontokorrent-Übersicht)
  useEffect(() => {
    const openId = searchParams.get('open')
    if (!openId || !lieferanten) return
    const id = parseInt(openId, 10)
    const treffer = lieferanten.find((l) => l.id === id)
    if (treffer) {
      setSelected(treffer)
      setInitialDetailTab(searchParams.get('tab') === 'kontokorrent' ? 'kontokorrent' : undefined)
    }
    setSearchParams({}, { replace: true })
  }, [lieferanten, searchParams, setSearchParams])

  const createMutation = useMutation({
    mutationFn: createLieferant,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['lieferanten'] }); closeForm() },
  })
  const updateMutation = useMutation({
    mutationFn: ({ id, data }: { id: number; data: Partial<Lieferant> }) => updateLieferant(id, data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['lieferanten'] }); closeForm() },
  })
  const deleteMutation = useMutation({
    mutationFn: (l: Lieferant) => deleteLieferant(l.id!),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['lieferanten'] }); setSelected(null) },
    onError: (_err: Error, l: Lieferant) => {
      setDeleteFehlgeschlagen(true)
      openEdit(l)
    },
  })
  const anonymisierungMutation = useMutation({
    mutationFn: (id: number) => anonymisiereLieferant(id),
    onSuccess: (result) => {
      qc.invalidateQueries({ queryKey: ['lieferanten'] })
      setAnonymisierungResult(result)
      setShowDsgvoBestaetigung(false)
    },
  })

  const { register, handleSubmit, reset, control, setValue, formState: { errors } } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: EMPTY,
  })
  const watchLand = useWatch({ control, name: 'land' })
  const watchStrasse = useWatch({ control, name: 'strasse' })
  const watchHausnummer = useWatch({ control, name: 'hausnummer' })
  const watchPlz = useWatch({ control, name: 'plz' })
  const watchOrt = useWatch({ control, name: 'ort' })
  const watchUstIdnr = useWatch({ control, name: 'ust_idnr' })
  const watchUstIdnrValidiert = useWatch({ control, name: 'ust_idnr_validiert' })
  const watchUstIdnrValidierungDatum = useWatch({ control, name: 'ust_idnr_validierung_datum' })
  const { data: unternehmenStamm } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 5 })
  // Adressvorschläge: Schalter unter Einstellungen → Unternehmen → Funktionen
  const adressvorschlaege = !!unternehmenStamm?.adressvorschlaege_aktiv

  function openCreate() {
    setEditLieferant(null)
    setDeleteFehlgeschlagen(false)
    setShowDsgvoBestaetigung(false)
    setAnonymisierungResult(null)
    reset(EMPTY)
    setShowForm(true)
  }

  function openEdit(l: Lieferant) {
    setEditLieferant(l)
    reset({
      firmenname: l.firmenname, vorname: l.vorname ?? '', nachname: l.nachname ?? '',
      strasse: l.strasse ?? '', hausnummer: l.hausnummer ?? '', plz: l.plz ?? '',
      ort: l.ort ?? '', land: l.land, ust_idnr: l.ust_idnr ?? '',
      ust_idnr_validiert: l.ust_idnr_validiert ?? false, ust_idnr_validierung_datum: l.ust_idnr_validierung_datum ?? null,
      email: l.email ?? '', telefon: l.telefon ?? '', mobil: l.mobil ?? '', webseite: l.webseite ?? '',
      lieferantennummer: l.lieferantennummer ?? '', z_hd: l.z_hd ?? '', notizen: l.notizen ?? '',
    })
    setShowForm(true)
  }

  function closeForm() {
    setShowForm(false)
    setEditLieferant(null)
    setDeleteFehlgeschlagen(false)
    setShowDsgvoBestaetigung(false)
    setAnonymisierungResult(null)
  }

  function onSubmit(values: FormValues) {
    const clean = Object.fromEntries(
      // Issue #630: Webseite als "" mitschicken, sonst ließe sie sich nicht mehr leeren
      Object.entries(values).map(([k, v]) => [k, v === '' && k !== 'webseite' && k !== 'mobil' && k !== 'telefon' ? undefined : v])
    ) as Partial<Lieferant>
    if (editLieferant?.id) {
      updateMutation.mutate({ id: editLieferant.id, data: clean })
    } else {
      createMutation.mutate({ ...clean, firmenname: values.firmenname, land: values.land ?? 'DE' })
    }
  }

  function handleDelete(l: Lieferant) {
    if (!l.id) return
    if (!window.confirm(`Lieferant "${l.firmenname}" löschen?`)) return
    deleteMutation.mutate(l)
  }

  const isPending = createMutation.isPending || updateMutation.isPending
  const mutationError = createMutation.error || updateMutation.error

  const s = suche.toLowerCase()
  const gefiltert = (lieferanten ?? []).filter((l) =>
    !s || l.firmenname.toLowerCase().includes(s) ||
    (l.email ?? '').toLowerCase().includes(s) ||
    (l.lieferantennummer ?? '').toLowerCase().includes(s) ||
    (l.ort ?? '').toLowerCase().includes(s)
  )

  return (
    <div className="flex h-full">

      {/* ── Linke Spalte ─────────────────────────────────────────────── */}
      <div
        className={`${showForm ? (manuell ? 'shrink-0' : 'w-1/3 min-w-[260px] shrink-0') : 'flex-1'} flex flex-col border-e border-slate-200 dark:border-slate-700 min-w-0 transition-all`}
        style={showForm && manuell ? { width: splitterBreite, minWidth: '220px' } : undefined}
      >

        {/* Header */}
        <div className="p-6 pb-4 shrink-0">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-2xl font-bold text-slate-800 dark:text-slate-100">Lieferanten</h2>
            <div className="flex items-center gap-2">
              <button
                onClick={() => setImportOffen(true)}
                title="CSV importieren"
                className="p-2 text-slate-500 dark:text-slate-400 hover:text-blue-600 dark:hover:text-blue-400 hover:bg-slate-100 dark:hover:bg-slate-700 rounded-lg"
              >
                <span className="material-symbols-outlined text-xl">upload_file</span>
              </button>
              <button onClick={openCreate} className="px-4 py-2 text-sm font-medium bg-blue-600 text-white rounded-xl hover:bg-blue-700">
                + Neu
              </button>
            </div>
          </div>
          <input
            type="text"
            data-search-input
            placeholder="Suchen…"
            value={suche}
            onChange={(e) => setSuche(e.target.value)}
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
          />
        </div>

        {/* Tabelle */}
        <div className="flex-1 overflow-y-auto min-h-0 px-6 pb-6">
          <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 overflow-hidden">
          {isLoading ? (
            <p className="text-slate-400 dark:text-slate-500 text-sm p-5">Lade…</p>
          ) : !gefiltert.length ? (
            <p className="text-slate-400 dark:text-slate-500 text-sm p-5">{suche ? 'Keine Treffer.' : 'Noch keine Lieferanten angelegt.'}</p>
          ) : (
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-white dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700">
                <tr className="text-left">
                  <th className="px-4 py-2.5 text-xs font-semibold text-slate-500 dark:text-slate-400">Firmenname</th>
                  <th className="px-4 py-2.5 text-xs font-semibold text-slate-500 dark:text-slate-400">Adresse</th>
                  <th className="px-4 py-2.5 text-xs font-semibold text-slate-500 dark:text-slate-400">E-Mail</th>
                  <th className="px-4 py-2.5 text-xs font-semibold text-slate-500 dark:text-slate-400">Lieferantennr.</th>
                  <th className="px-4 py-2.5 w-28"></th>
                </tr>
              </thead>
              <tbody>
                {gefiltert.map((l) => (
                  <tr
                    key={l.id}
                    onClick={() => setSelected(selected?.id === l.id ? null : l)}
                    className={`border-b border-slate-100 dark:border-slate-700 last:border-0 cursor-pointer transition-colors ${
                      selected?.id === l.id ? 'bg-blue-50 dark:bg-blue-950' : 'hover:bg-slate-50 dark:hover:bg-slate-700'
                    }`}
                  >
                    <td className={`px-4 py-2.5 font-medium truncate max-w-[120px] ${selected?.id === l.id ? 'text-blue-700 dark:text-blue-300' : 'text-slate-800 dark:text-slate-100'}`}>
                      {l.firmenname}
                    </td>
                    <td className="px-4 py-2.5 text-slate-500 dark:text-slate-400 text-xs">
                      {[l.strasse && l.hausnummer ? `${l.strasse} ${l.hausnummer}` : l.strasse, l.plz && l.ort ? `${l.plz} ${l.ort}` : l.ort].filter(Boolean).join(', ') || '—'}
                    </td>
                    <td className="px-4 py-2.5 text-slate-500 dark:text-slate-400">{l.email || '—'}</td>
                    <td className="px-4 py-2.5 text-slate-400 dark:text-slate-500 font-mono text-xs">{l.lieferantennummer || '—'}</td>
                    <td className="px-4 py-2.5">
                      <div className="flex gap-2 justify-end" onClick={(e) => e.stopPropagation()}>
                        <button onClick={() => openEdit(l)} className="text-xs text-blue-600 dark:text-blue-400 hover:underline">Bearbeiten</button>
                        <button onClick={() => handleDelete(l)} className="text-xs text-red-500 dark:text-red-400 hover:underline">Löschen</button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          </div>
        </div>

        {/* Stammdaten-Karte des ausgewählten Lieferanten */}
        {selected && (
          <div className="shrink-0 border-t border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 px-4 py-3">
            <div className="flex items-center justify-between mb-2">
              <span className="text-sm font-semibold text-slate-800 dark:text-slate-100">{selected.firmenname}</span>
              <button onClick={() => setSelected(null)} className="text-slate-400 hover:text-slate-600 text-sm leading-none">×</button>
            </div>
            <div className="grid grid-cols-4 gap-2 text-xs">
              {selected.telefon && (
                <div>
                  <span className="text-slate-400 dark:text-slate-500 block">Telefon</span>
                  <div className="flex items-center gap-1.5">
                    <a href={`tel:${selected.telefon}`} className="text-blue-600 dark:text-blue-400 hover:underline">{selected.telefon}</a>
                    <TelefonQrCode telefon={selected.telefon} />
                  </div>
                </div>
              )}
              {selected.mobil && (
                <div>
                  <span className="text-slate-400 dark:text-slate-500 block">Mobil</span>
                  <div className="flex items-center gap-1.5">
                    <a href={`tel:${selected.mobil}`} className="text-blue-600 dark:text-blue-400 hover:underline">{selected.mobil}</a>
                    <TelefonQrCode telefon={selected.mobil} />
                  </div>
                </div>
              )}
              {selected.ust_idnr && (
                <div><span className="text-slate-400 dark:text-slate-500 block">USt-IdNr.</span><span className="text-slate-700 dark:text-slate-200 font-mono">{selected.ust_idnr}</span></div>
              )}
              {selected.email && (
                <div><span className="text-slate-400 dark:text-slate-500 block">E-Mail</span><span className="text-slate-700 dark:text-slate-200">{selected.email}</span></div>
              )}
              {selected.lieferantennummer && (
                <div><span className="text-slate-400 dark:text-slate-500 block">Lieferantennr.</span><span className="text-slate-700 dark:text-slate-200 font-mono">{selected.lieferantennummer}</span></div>
              )}
            </div>
            {selected.notizen && (
              <p className="mt-2 text-xs text-slate-600 dark:text-slate-300 bg-white dark:bg-slate-800 rounded border border-slate-200 dark:border-slate-700 px-2 py-1.5 whitespace-pre-wrap">{selected.notizen}</p>
            )}
          </div>
        )}
      </div>

      {showForm && manuell && (
        <div
          className="w-1 shrink-0 bg-slate-200 dark:bg-slate-700 hover:bg-indigo-400 dark:hover:bg-indigo-500 cursor-col-resize transition-colors select-none"
          onMouseDown={startSplitterDrag}
        />
      )}

      {/* ── Rechte Spalte (Detail oder Formular) ─────────────────────── */}
      {!showForm && <DetailTrennlinie detail={detailBreite} />}
      {!showForm && (
        <div style={detailBreite.style} className={`${detailBreite.breiteKlasse} shrink-0`}>
          {selected ? (
            <LieferantDetail key={selected.id} lieferant={selected} initialTab={initialDetailTab} />
          ) : (
            <div className="flex items-center justify-center h-full text-slate-400 dark:text-slate-500 text-sm">
              Lieferant auswählen
            </div>
          )}
        </div>
      )}

      {/* ── Formular-Panel ───────────────────────────────────────────── */}
      {showForm && (
        <div className="flex-1 border-l border-slate-200 dark:border-slate-700 overflow-y-auto">
          <div className="px-6 py-4 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between shrink-0">
            <h3 className="font-semibold text-slate-800 dark:text-slate-100">
              {editLieferant ? 'Lieferant bearbeiten' : 'Neuer Lieferant'}
            </h3>
            <button onClick={closeForm} className="text-slate-400 hover:text-slate-600 dark:text-slate-500 dark:hover:text-slate-300 text-xl leading-none">×</button>
          </div>
          <div className="p-6 max-w-lg">
            {deleteFehlgeschlagen && (
              <div className="mb-4 bg-amber-50 dark:bg-amber-950 border border-amber-300 dark:border-amber-800 rounded-lg px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
                <p className="font-medium">Löschen nicht möglich</p>
                <p className="mt-0.5">Dieser Lieferant hat verknüpfte Rechnungen und kann nicht direkt gelöscht werden. Verwende unten <strong>„Anonymisieren (Art. 17)"</strong>, um die Daten datenschutzkonform zu entfernen.</p>
              </div>
            )}

            <form onSubmit={handleSubmit(onSubmit)} className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div className="col-span-2">
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Firmenname *</label>
                  <input type="text" {...register('firmenname')} className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                  {errors.firmenname && <p className="text-red-500 text-xs mt-0.5">{errors.firmenname.message}</p>}
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Vorname</label>
                  <input type="text" {...register('vorname')} className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Nachname</label>
                  <input type="text" {...register('nachname')} className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                </div>
                <div className="col-span-2">
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Adresse</label>
                  <div className="grid grid-cols-3 gap-2">
                    <PlzOrtAutocomplete
                      strasse={watchStrasse ?? ''}
                      hausnummer={watchHausnummer ?? ''}
                      plz={watchPlz ?? ''}
                      ort={watchOrt ?? ''}
                      onStrasseChange={(v) => setValue('strasse', v)}
                      onHausnummerChange={(v) => setValue('hausnummer', v)}
                      onPlzChange={(v) => setValue('plz', v)}
                      onOrtChange={(v) => setValue('ort', v)}
                      onUebernehmen={(plz, ort) => {
                        setValue('plz', plz, { shouldValidate: true })
                        setValue('ort', ort, { shouldValidate: true })
                      }}
                      strasseClassName="col-span-2 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                      hausnummerClassName="border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                      plzClassName="border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                      ortClassName="col-span-2 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                      land={watchLand ?? 'DE'}
                      vorschlaegeAktiv={adressvorschlaege}
                    />
                    <div className="col-span-3">
                      <LandCombobox value={watchLand ?? ''} onChange={(code) => setValue('land', code)} />
                    </div>
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">E-Mail</label>
                  <input type="email" {...register('email')} className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                  {errors.email && <p className="text-red-500 text-xs mt-0.5">{errors.email.message}</p>}
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Telefon</label>
                  <input type="text" {...register('telefon')} className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Mobil</label>
                  <input type="text" {...register('mobil')} className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Webseite</label>
                  <input type="text" {...register('webseite')} placeholder="www.beispiel.de" className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Lieferantennummer</label>
                  <input type="text" {...register('lieferantennummer')} placeholder="Wird automatisch vergeben" className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">USt-IdNr.</label>
                  <input type="text" {...register('ust_idnr')} className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                  <UstIdnrPruefung
                    aktiv
                    land={watchLand ?? 'DE'}
                    ustIdnr={watchUstIdnr ?? ''}
                    validiert={watchUstIdnrValidiert ?? false}
                    validierungDatum={watchUstIdnrValidierungDatum}
                    onValidiertChange={(v) => {
                      setValue('ust_idnr_validiert', v)
                      setValue('ust_idnr_validierung_datum', v ? new Date().toISOString().slice(0, 10) : null)
                    }}
                  />
                </div>
                <div className="col-span-2">
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">z.Hd. von</label>
                  <input type="text" {...register('z_hd')} placeholder="z.B. Max Mustermann oder Buchhaltung" className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                </div>
                <div className="col-span-2">
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Notizen</label>
                  <textarea {...register('notizen')} rows={2} className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                </div>
              </div>

              {mutationError && (
                <p className="text-red-600 text-sm">{(mutationError as Error).message}</p>
              )}

              <div className="flex gap-3 pt-2">
                <button type="button" onClick={closeForm} className="flex-1 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg py-2 text-sm hover:bg-slate-50 dark:hover:bg-slate-700">
                  Abbrechen
                </button>
                <button type="submit" disabled={isPending} className="flex-1 bg-blue-600 text-white rounded-lg py-2 text-sm font-medium hover:bg-blue-700 disabled:opacity-50">
                  {isPending ? 'Speichert…' : 'Speichern'}
                </button>
              </div>

              {/* DSGVO-Aktionen (nur im Bearbeitungs-Modus) */}
              {editLieferant?.id && !anonymisierungResult && (
                <div className="border-t border-slate-200 dark:border-slate-700 pt-3 space-y-2">
                  <p className="text-xs font-semibold text-slate-400 dark:text-slate-500 uppercase tracking-wide">Datenschutz (DSGVO)</p>
                  {!showDsgvoBestaetigung ? (
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        onClick={() => dsgvoExportLieferantPdf(editLieferant.id!,
                          editLieferant.firmenname || [editLieferant.vorname, editLieferant.nachname].filter(Boolean).join(' ') || undefined)}
                        className="flex-1 text-xs border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg py-1.5 hover:bg-slate-50 dark:hover:bg-slate-700"
                      >
                        📄 Datenauskunft (PDF)
                      </button>
                      <button
                        type="button"
                        onClick={() => dsgvoExportLieferant(editLieferant.id!)}
                        className="flex-1 text-xs border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg py-1.5 hover:bg-slate-50 dark:hover:bg-slate-700"
                      >
                        📥 Datenauskunft (JSON)
                      </button>
                      <DsgvoMailButton art="lieferant" id={editLieferant.id!}
                        name={editLieferant.firmenname || [editLieferant.vorname, editLieferant.nachname].filter(Boolean).join(' ')}
                        email={editLieferant.email} />
                      <button
                        type="button"
                        onClick={() => setShowDsgvoBestaetigung(true)}
                        className="flex-1 text-xs border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 rounded-lg py-1.5 hover:bg-red-50 dark:hover:bg-red-950"
                      >
                        🗑 Anonymisieren (Art. 17)
                      </button>
                    </div>
                  ) : (
                    <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg p-3 space-y-2">
                      <p className="text-sm font-medium text-red-800 dark:text-red-300">Lieferant wirklich anonymisieren?</p>
                      <ul className="text-xs text-red-700 dark:text-red-400 space-y-0.5 list-disc list-inside">
                        <li>Lieferantenstammdaten werden dauerhaft gelöscht</li>
                        <li>Verknüpfungen in Rechnungen werden entfernt</li>
                        <li>Der Lieferantenname bleibt in den Rechnungen als Freitext erhalten</li>
                      </ul>
                      {anonymisierungMutation.isError && (
                        <p className="text-xs text-red-600 dark:text-red-400">{(anonymisierungMutation.error as Error).message}</p>
                      )}
                      <div className="flex gap-2 pt-1">
                        <button
                          type="button"
                          onClick={() => anonymisierungMutation.mutate(editLieferant.id!)}
                          disabled={anonymisierungMutation.isPending}
                          className="flex-1 bg-red-600 text-white rounded-lg py-1.5 text-xs font-medium hover:bg-red-700 disabled:opacity-50"
                        >
                          {anonymisierungMutation.isPending ? '…' : 'Jetzt anonymisieren'}
                        </button>
                        <button
                          type="button"
                          onClick={() => setShowDsgvoBestaetigung(false)}
                          className="flex-1 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg py-1.5 text-xs hover:bg-slate-50 dark:hover:bg-slate-700"
                        >
                          Abbrechen
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* Ergebnis der Anonymisierung */}
              {anonymisierungResult && (
                <div className="border-t border-slate-200 dark:border-slate-700 pt-3">
                  <div className="bg-green-50 dark:bg-green-950 border border-green-200 dark:border-green-800 rounded-lg p-3 space-y-1">
                    <p className="text-sm font-medium text-green-800 dark:text-green-300">Anonymisierung abgeschlossen</p>
                    <p className="text-xs text-green-700 dark:text-green-400">
                      {anonymisierungResult.anonymisierte_rechnungen} Rechnung(en) anonymisiert.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={closeForm}
                    className="w-full mt-2 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg py-2 text-sm hover:bg-slate-50 dark:hover:bg-slate-700"
                  >
                    Schließen
                  </button>
                </div>
              )}
            </form>
          </div>
        </div>
      )}
      {importOffen && <ImportDialog typ="lieferanten" onClose={() => setImportOffen(false)} />}
    </div>
  )
}
