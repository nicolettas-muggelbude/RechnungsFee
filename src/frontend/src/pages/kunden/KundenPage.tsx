import { useState, useEffect } from 'react'
import { ImportDialog } from '../../components/ImportDialog'
import { HelloCashKundenDialog } from '../../components/HelloCashKundenDialog'
import { HelloCashNummern } from '../../components/HelloCashNummern'
import { useAnsicht } from '../../hooks/useAnsicht'
import { useSplitterBreite } from '../../hooks/useSplitterBreite'
import { useDetailBreite } from '../../hooks/useDetailBreite'
import { DetailTrennlinie } from '../../components/DetailTrennlinie'
import { WebseiteLink } from '../../components/WebseiteLink'
import {
  ZusatzfelderAnzeige, ZusatzfelderEingabe, fehlendePflichtfelder, useFormularfelder, zusatzfelderFuerSpeichern,
} from '../../components/Zusatzfelder'
import type { Zusatzfelder } from '../../api/client'
import { DsgvoMailButton } from '../../components/DsgvoMailButton'
import { PartnerVerlauf } from '../../components/DokumentVerlauf'
import { leitwegIdFehler } from '../../utils/leitwegId'
import { DateInput } from '../../components/DateInput'
import { UstIdnrPruefung } from '../../components/UstIdnrPruefung'
import { TelefonQrCode } from '../../components/TelefonQrCode'
import { istEuLand } from '../../utils/laender'
import { LandCombobox } from '../../components/LandCombobox'
import { PlzOrtAutocomplete } from '../../components/PlzOrtAutocomplete'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { kontokorrentMailOhneSmtp } from '../../utils/mailOhneSmtp'
import { MailEmpfaengerFelder } from '../../components/MailEmpfaengerFelder'
import { mailAdressenFehler } from '../../utils/mailAdressen'
import { useForm, useWatch } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  getKunden, createKunde, updateKunde, deleteKunde,
  anonymisiereKunde, dsgvoExportKunde, dsgvoExportKundePdf, getRechnungen, getAngebote, getUnternehmen,
  getLieferadressen, createLieferadresse, updateLieferadresse, deleteLieferadresse,
  getKundeBelege, uploadKundeBeleg, deleteKundeBeleg, updateKundeBeleg, getKundeBelegDownloadUrl,
  getKontokorrentKunde, downloadKontokorrentPdf, sendeKontokorrentMail, getNaechsteDebitorNr,
  getMahnwesenEinstellungen, getKundeMahnungen, getMahnungPdfUrl, openUrl, getMahnwesenKundenUebersicht,
  kundensperrungAufheben, getKundenguthaben, forderungVerrechnen, HELLOCASH_KUNDEN_KEY, type HelloCashKundenAbgleich,
  type Kunde, type AnonymisierungResult, type Rechnung, type KundeLieferadresse, type KundeBeleg, type KontokorrentBewegung,
  kontokorrentTooltip,
} from '../../api/client'

function formatEuro(val: string | number): string {
  const n = typeof val === 'string' ? parseFloat(val) : val
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
}

function formatDatum(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

function kundeName(k: Kunde): string {
  return k.firmenname || [k.vorname, k.nachname].filter(Boolean).join(' ') || '—'
}

// ---------------------------------------------------------------------------
// Lieferadressen-Sektion im Kundenformular
// ---------------------------------------------------------------------------

function KundeLieferadressen({ kundeId }: { kundeId: number }) {
  const qc = useQueryClient()
  const [editId, setEditId] = useState<number | 'neu' | null>(null)
  const [form, setForm] = useState<Omit<KundeLieferadresse, 'id' | 'kunde_id'>>({
    bezeichnung: '', name: '', z_hd: '', email: '', strasse: '', hausnummer: '', plz: '', ort: '', land: 'DE', ist_standard: false,
  })

  const { data: adressen = [] } = useQuery({
    queryKey: ['lieferadressen', kundeId],
    queryFn: () => getLieferadressen(kundeId),
  })

  const saveMut = useMutation({
    mutationFn: () => editId === 'neu'
      ? createLieferadresse(kundeId, form)
      : updateLieferadresse(kundeId, editId as number, form),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['lieferadressen', kundeId] }); setEditId(null) },
  })

  const delMut = useMutation({
    mutationFn: (id: number) => deleteLieferadresse(kundeId, id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['lieferadressen', kundeId] }),
  })
  const loeschFehler = delMut.error instanceof Error ? delMut.error.message : null

  function startEdit(la: KundeLieferadresse) {
    setEditId(la.id!)
    setForm({ bezeichnung: la.bezeichnung ?? '', name: la.name ?? '', z_hd: la.z_hd ?? '', email: la.email ?? '', strasse: la.strasse ?? '',
      hausnummer: la.hausnummer ?? '', plz: la.plz ?? '', ort: la.ort ?? '', land: la.land, ist_standard: la.ist_standard })
  }

  const inp = 'border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-slate-700 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500'

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <span className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Weitere Adressen (Filialen, Lieferadressen)</span>
        <button type="button" onClick={() => { setEditId('neu'); setForm({ bezeichnung: '', name: '', z_hd: '', email: '', strasse: '', hausnummer: '', plz: '', ort: '', land: 'DE', ist_standard: false }) }}
          className="text-xs text-blue-600 hover:text-blue-700 font-medium">+ Hinzufügen</button>
      </div>
      <p className="text-xs text-slate-500 dark:text-slate-400">
        Nutzbar als Empfänger, Rechnungs- oder Lieferadresse in Angebot, Auftrag, Proforma, Lieferschein und Rechnung.
      </p>
      {loeschFehler && (
        <p role="alert" className="text-xs text-red-600 dark:text-red-400">{loeschFehler}</p>
      )}

      {adressen.map(la => (
        <div key={la.id} className="border border-slate-200 dark:border-slate-700 rounded-lg p-3 text-sm">
          {editId === la.id ? (
            <div className="space-y-2">
              <input placeholder="Bezeichnung (z.B. Lager Nord)" value={form.bezeichnung ?? ''} onChange={e => setForm(f => ({ ...f, bezeichnung: e.target.value }))} className={`${inp} w-full`} />
              <input placeholder="Firma / Name (leer = aus den Stammdaten)" value={form.name ?? ''} onChange={e => setForm(f => ({ ...f, name: e.target.value }))} className={`${inp} w-full`} />
              <input placeholder="z.Hd." value={form.z_hd ?? ''} onChange={e => setForm(f => ({ ...f, z_hd: e.target.value }))} className={`${inp} w-full`} />
              <input type="email" placeholder="E-Mail (wird beim Versand vorgeschlagen)" value={form.email ?? ''} onChange={e => setForm(f => ({ ...f, email: e.target.value }))} className={`${inp} w-full`} />
              <div className="grid grid-cols-3 gap-2">
                <input placeholder="Straße" value={form.strasse ?? ''} onChange={e => setForm(f => ({ ...f, strasse: e.target.value }))} className={`${inp} col-span-2`} />
                <input placeholder="Nr." value={form.hausnummer ?? ''} onChange={e => setForm(f => ({ ...f, hausnummer: e.target.value }))} className={inp} />
              </div>
              <div className="grid grid-cols-3 gap-2">
                <input placeholder="PLZ" value={form.plz ?? ''} onChange={e => setForm(f => ({ ...f, plz: e.target.value }))} className={inp} />
                <input placeholder="Ort" value={form.ort ?? ''} onChange={e => setForm(f => ({ ...f, ort: e.target.value }))} className={`${inp} col-span-2`} />
              </div>
              <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300 cursor-pointer">
                <input type="checkbox" checked={form.ist_standard} onChange={e => setForm(f => ({ ...f, ist_standard: e.target.checked }))} />
                Standard-Lieferadresse
              </label>
              <div className="flex gap-2">
                <button type="button" onClick={() => saveMut.mutate()} disabled={saveMut.isPending}
                  className="px-3 py-1 bg-blue-600 text-white text-xs rounded hover:bg-blue-700 disabled:opacity-50">Speichern</button>
                <button type="button" onClick={() => setEditId(null)} className="px-3 py-1 border border-slate-300 dark:border-slate-600 text-xs rounded text-slate-600 dark:text-slate-300">Abbrechen</button>
              </div>
            </div>
          ) : (
            <div className="flex items-start justify-between gap-2">
              <div>
                {la.ist_standard && <span className="text-xs bg-blue-100 dark:bg-blue-900 text-blue-700 dark:text-blue-300 rounded px-1 mr-1">Standard-Lieferadresse</span>}
                <span className="font-medium text-slate-800 dark:text-slate-100">{la.bezeichnung || 'Adresse'}</span>
                {la.name && <div className="text-slate-600 dark:text-slate-300 text-xs">{la.name}</div>}
                {la.z_hd && <div className="text-slate-500 dark:text-slate-400 text-xs">z.Hd. {la.z_hd}</div>}
                {la.email && <div className="text-slate-500 dark:text-slate-400 text-xs">{la.email}</div>}
                <div className="text-slate-600 dark:text-slate-300 text-xs">{[la.strasse, la.hausnummer].filter(Boolean).join(' ')}</div>
                <div className="text-slate-600 dark:text-slate-300 text-xs">{[la.plz, la.ort].filter(Boolean).join(' ')}</div>
              </div>
              <div className="flex gap-1 shrink-0">
                <button type="button" onClick={() => startEdit(la)} className="text-xs text-blue-600 hover:text-blue-700">Bearb.</button>
                <button type="button" onClick={() => delMut.mutate(la.id!)} className="text-xs text-red-500 hover:text-red-600">Löschen</button>
              </div>
            </div>
          )}
        </div>
      ))}

      {editId === 'neu' && (
        <div className="border border-blue-300 dark:border-blue-700 rounded-lg p-3 space-y-2">
          <input placeholder="Bezeichnung (z.B. Lager Nord)" value={form.bezeichnung ?? ''} onChange={e => setForm(f => ({ ...f, bezeichnung: e.target.value }))} className={`${inp} w-full`} />
          <input placeholder="Firma / Name (leer = aus den Stammdaten)" value={form.name ?? ''} onChange={e => setForm(f => ({ ...f, name: e.target.value }))} className={`${inp} w-full`} />
          <input placeholder="z.Hd." value={form.z_hd ?? ''} onChange={e => setForm(f => ({ ...f, z_hd: e.target.value }))} className={`${inp} w-full`} />
          <input type="email" placeholder="E-Mail (wird beim Versand vorgeschlagen)" value={form.email ?? ''} onChange={e => setForm(f => ({ ...f, email: e.target.value }))} className={`${inp} w-full`} />
          <div className="grid grid-cols-3 gap-2">
            <input placeholder="Straße" value={form.strasse ?? ''} onChange={e => setForm(f => ({ ...f, strasse: e.target.value }))} className={`${inp} col-span-2`} />
            <input placeholder="Nr." value={form.hausnummer ?? ''} onChange={e => setForm(f => ({ ...f, hausnummer: e.target.value }))} className={inp} />
          </div>
          <div className="grid grid-cols-3 gap-2">
            <input placeholder="PLZ" value={form.plz ?? ''} onChange={e => setForm(f => ({ ...f, plz: e.target.value }))} className={inp} />
            <input placeholder="Ort" value={form.ort ?? ''} onChange={e => setForm(f => ({ ...f, ort: e.target.value }))} className={`${inp} col-span-2`} />
          </div>
          <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300 cursor-pointer">
            <input type="checkbox" checked={form.ist_standard} onChange={e => setForm(f => ({ ...f, ist_standard: e.target.checked }))} />
            Standard-Lieferadresse
          </label>
          <div className="flex gap-2">
            <button type="button" onClick={() => saveMut.mutate()} disabled={saveMut.isPending}
              className="px-3 py-1 bg-blue-600 text-white text-xs rounded hover:bg-blue-700 disabled:opacity-50">Speichern</button>
            <button type="button" onClick={() => setEditId(null)} className="px-3 py-1 border border-slate-300 dark:border-slate-600 text-xs rounded text-slate-600 dark:text-slate-300">Abbrechen</button>
          </div>
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Kontokorrent-Tab (Abschnitt 2: Nummernfeld + Lock; Bewegungsliste folgt in A3)
// ---------------------------------------------------------------------------

function KundeMahnstatus({ kundeId }: { kundeId: number }) {
  const { data: einst } = useQuery({
    queryKey: ['mahnwesen-einstellungen'],
    queryFn: getMahnwesenEinstellungen,
    staleTime: 1000 * 60 * 5,
  })
  const { data: mahnungen = [] } = useQuery({
    queryKey: ['kunde-mahnungen', kundeId],
    queryFn: () => getKundeMahnungen(kundeId),
    enabled: !!einst?.aktiv,
  })

  if (!einst?.aktiv) return null
  const offene = mahnungen.filter(m => m.status !== 'storniert')
  if (offene.length === 0) return null

  return (
    <div className="mb-3">
      <p className="text-xs font-medium text-slate-500 dark:text-slate-400 mb-1.5">
        Mahnstatus – {offene.length === 1 ? '1 Mahnung' : `${offene.length} Mahnungen`}
      </p>
      <div className="flex flex-wrap gap-1.5">
        {offene.map(m => {
          const gebuehrOffen = m.status === 'versendet' && !m.uebertragen_in_mahnung_id
            ? parseFloat(m.mahngebuehr) + parseFloat(m.verzugszinsen) - parseFloat(m.mahngebuehr_bezahlt) - parseFloat(m.verzugszinsen_bezahlt)
            : 0
          return (
            <button
              key={m.id}
              type="button"
              onClick={async () => { const url = await getMahnungPdfUrl(m.id, false, m.mahnnummer); await openUrl(url) }}
              title={`${m.mahnnummer ?? ''} – ${formatDatum(m.erstellt_am.slice(0, 10))}`}
              className="text-[10px] px-2 py-0.5 rounded-full bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 text-amber-700 dark:text-amber-300 hover:bg-amber-100 dark:hover:bg-amber-900"
            >
              {m.bezeichnung ?? `Stufe ${m.stufe}`} {m.status === 'entwurf' ? '(Entwurf)' : m.status === 'versendet' ? '(versendet)' : ''}
              {gebuehrOffen > 0.004 && ` · ${gebuehrOffen.toFixed(2).replace('.', ',')} € Gebühr/Zinsen offen`}
            </button>
          )
        })}
      </div>
    </div>
  )
}

function KundeKontokorrent({ kunde, debitorNr, setDebitorNr, debitorEdit, setDebitorEdit, qc }: {
  kunde: Kunde
  debitorNr: string
  setDebitorNr: (v: string) => void
  debitorEdit: boolean
  setDebitorEdit: (v: boolean) => void
  qc: ReturnType<typeof useQueryClient>
}) {
  const heute = new Date().toISOString().slice(0, 10)
  const jahresStart = `${heute.slice(0, 4)}-01-01`

  const [von, setVon] = useState(jahresStart)
  const [bis, setBis] = useState(heute)
  const [showMail, setShowMail] = useState(false)
  const [mailAn, setMailAn] = useState(kunde.email ?? '')
  const [mailCc, setMailCc] = useState(kunde.email_cc ?? '')
  const [mailBcc, setMailBcc] = useState('')  // Issue #720
  const [mailHinweis, setMailHinweis] = useState<string | null>(null)
  const { data: untMail } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 10 })
  const bccMoeglich = !!untMail?.smtp_aktiv && !untMail?.thunderbird_aktiv
  const [mailBetreff, setMailBetreff] = useState(`Kontokorrent-Auszug ${heute.slice(0, 4)}`)
  const [mailText, setMailText] = useState('')
  const [mailSent, setMailSent] = useState(false)

  const { data: naechsteNr } = useQuery({
    queryKey: ['naechste-debitor-nr'],
    queryFn: getNaechsteDebitorNr,
    staleTime: 1000 * 60,
    enabled: !kunde.debitor_nr,
  })

  const saveMut = useMutation({
    mutationFn: (nr: string) => updateKunde(kunde.id!, { debitor_nr: nr }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['kunden'] }); setDebitorEdit(false) },
  })

  const { data: bewegungen, isLoading } = useQuery({
    queryKey: ['kontokorrent-kunde', kunde.id],
    queryFn: () => getKontokorrentKunde(kunde.id!),
    staleTime: 1000 * 60,
  })

  // Guthaben-Verrechnung (docs/ROADMAP.md): offenes Kundenguthaben direkt aus dem
  // Kontokorrent heraus gegen eine offene Rechnung desselben Kunden verrechnen -
  // nutzt dieselbe Backend-Logik wie die bereits bestehende Verrechnung im
  // Rechnungsformular (RechnungenPage.tsx), nur mit Partner statt Rechnung als Einstieg.
  const { data: kundenguthabenAlle } = useQuery({
    queryKey: ['kundenguthaben', kunde.id],
    queryFn: () => getKundenguthaben(kunde.id!),
    staleTime: 1000 * 30,
  })
  const offeneGuthaben = (kundenguthabenAlle ?? []).filter(f => f.typ === 'kundenguthaben' && f.status === 'offen')
  const { data: offeneRechnungenFuerVerrechnung } = useQuery({
    queryKey: ['offene-rechnungen-fuer-verrechnung', kunde.id],
    queryFn: () => getRechnungen({
      typ: 'ausgang', dokument_typ: 'Rechnung', zahlungsstatus: ['offen', 'teilweise'], kunde_id: kunde.id!,
    }),
    enabled: offeneGuthaben.length > 0,
  })
  const [zielRechnungJeGuthaben, setZielRechnungJeGuthaben] = useState<Record<number, string>>({})
  const verrechnenMut = useMutation({
    mutationFn: ({ forderungId, rechnungId }: { forderungId: number; rechnungId: number }) =>
      forderungVerrechnen(forderungId, rechnungId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['kontokorrent-kunde', kunde.id] })
      qc.invalidateQueries({ queryKey: ['kundenguthaben', kunde.id] })
      qc.invalidateQueries({ queryKey: ['offene-rechnungen-fuer-verrechnung', kunde.id] })
      qc.invalidateQueries({ queryKey: ['forderungen'] })
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
    },
  })

  const mailMut = useMutation({
    mutationFn: async () => {
      const ungueltig = mailAdressenFehler(mailAn, mailCc, bccMoeglich ? mailBcc : '')
      if (ungueltig) throw new Error(ungueltig)
      const daten = { an: mailAn, cc: mailCc || undefined, bcc: (bccMoeglich && mailBcc) || undefined, betreff: mailBetreff, text: mailText, von, bis }
      // Issue #582: wie bei Rechnungen - Thunderbird hat Vorrang, ohne SMTP das Mailprogramm
      const unt = await qc.fetchQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 10 })
      if (unt?.thunderbird_aktiv || !unt?.smtp_aktiv) {
        await kontokorrentMailOhneSmtp('kunden', kunde.id!, daten, !!unt?.thunderbird_aktiv)
        return { ok: true, hinweis: null }
      }
      return sendeKontokorrentMail(kunde.id!, daten)
    },
    onSuccess: (r) => {
      setMailSent(true)
      setMailHinweis(r?.hinweis ?? null)
      setTimeout(() => { if (!r?.hinweis) setShowMail(false); setMailSent(false) }, 1500)
    },
  })

  const gefilterteBewebungen = (bewegungen ?? []).filter(b => b.datum >= von && b.datum <= bis)

  const typLabel: Record<string, string> = {
    rechnung: 'Rechnung', abschlag: 'Abschlag', zahlung: 'Zahlung', skonto: 'Skonto', gutschrift: 'Gutschrift', storno: 'Storno',
    mahngebuehr: 'Mahngebühr', verzugszinsen: 'Verzugszinsen', verrechnung: 'Verrechnung',
  }
  const typFarbe: Record<string, string> = {
    rechnung: 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950 dark:text-blue-300 dark:border-blue-800',
    abschlag: 'bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-950 dark:text-indigo-300 dark:border-indigo-800',
    verrechnung: 'bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-950 dark:text-indigo-300 dark:border-indigo-800',
    zahlung: 'bg-green-50 text-green-700 border-green-200 dark:bg-green-950 dark:text-green-300 dark:border-green-800',
    skonto: 'bg-green-50 text-green-700 border-green-200 dark:bg-green-950 dark:text-green-300 dark:border-green-800',
    gutschrift: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950 dark:text-amber-300 dark:border-amber-800',
    storno: 'bg-red-50 text-red-700 border-red-200 dark:bg-red-950 dark:text-red-300 dark:border-red-800',
    mahngebuehr: 'bg-orange-50 text-orange-700 border-orange-200 dark:bg-orange-950 dark:text-orange-300 dark:border-orange-800',
    verzugszinsen: 'bg-orange-50 text-orange-700 border-orange-200 dark:bg-orange-950 dark:text-orange-300 dark:border-orange-800',
  }

  return (
    <div className="space-y-4">
      {kunde.id != null && <KundeMahnstatus kundeId={kunde.id} />}

      {/* Nummernfeld */}
      <div>
        <p className="text-xs font-medium text-slate-500 dark:text-slate-400 mb-1.5">Debitorennummer</p>
        <div className="flex items-center gap-2">
          {debitorEdit ? (
            <>
              <input
                type="text"
                value={debitorNr}
                onChange={e => setDebitorNr(e.target.value)}
                className="text-sm font-mono border border-blue-400 rounded px-2 py-1 w-28 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-1 focus:ring-blue-400"
                autoFocus
              />
              {!debitorNr && naechsteNr?.naechste_nr && (
                <button onClick={() => setDebitorNr(naechsteNr.naechste_nr!)}
                  className="text-xs text-blue-500 hover:text-blue-700 dark:text-blue-400 dark:hover:text-blue-200 underline underline-offset-2">
                  {naechsteNr.naechste_nr} übernehmen
                </button>
              )}
              <button onClick={() => saveMut.mutate(debitorNr)} disabled={saveMut.isPending}
                className="text-xs px-2 py-1 rounded bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50">
                Speichern
              </button>
              <button onClick={() => { setDebitorNr(kunde.debitor_nr ?? ''); setDebitorEdit(false) }}
                className="text-xs px-2 py-1 rounded border border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-700">
                Abbrechen
              </button>
            </>
          ) : (
            <>
              <span className="text-sm font-mono text-slate-700 dark:text-slate-200 bg-slate-100 dark:bg-slate-800 px-2 py-1 rounded">
                {debitorNr || <span className="text-slate-400 italic">nicht vergeben</span>}
              </span>
              <button onClick={() => setDebitorEdit(true)} title="Debitorennummer bearbeiten"
                className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition-colors text-base leading-none">
                🔒
              </button>
              {!debitorNr && naechsteNr?.naechste_nr && (
                <span className="text-[10px] text-slate-400 dark:text-slate-500">Nächste freie: {naechsteNr.naechste_nr}</span>
              )}
            </>
          )}
        </div>
        {saveMut.isError && <p className="text-xs text-red-500 mt-1">{(saveMut.error as Error)?.message ?? 'Fehler beim Speichern.'}</p>}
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
          onClick={() => downloadKontokorrentPdf(kunde.id!, von, bis,
            kunde.firmenname || [kunde.vorname, kunde.nachname].filter(Boolean).join(' ') || undefined)}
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
                  {r.rechnungsnummer} · Rest {formatEuro(parseFloat(r.brutto_gesamt) - parseFloat(r.bezahlt_betrag))}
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
        {isLoading && <p className="text-xs text-slate-400 dark:text-slate-500">Lade…</p>}
        {!isLoading && gefilterteBewebungen.length === 0 && (
          <p className="text-xs text-slate-400 dark:text-slate-500 italic">Keine Bewegungen im gewählten Zeitraum.</p>
        )}
        {gefilterteBewebungen.length > 0 && (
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
                {gefilterteBewebungen.map((b: KontokorrentBewegung, i: number) => (
                  <tr key={i} className="hover:bg-slate-50 dark:hover:bg-slate-800/50">
                    <td className="px-2 py-1.5 text-slate-600 dark:text-slate-300 whitespace-nowrap">{formatDatum(b.datum)}</td>
                    <td className="px-2 py-1.5">
                      <span className={`px-1.5 py-0.5 rounded border text-[10px] whitespace-nowrap ${typFarbe[b.typ] ?? ''}`}>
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
                  <td colSpan={2} className={`px-2 py-1.5 text-right font-mono ${(gefilterteBewebungen.at(-1)?.saldo ?? 0) <= 0 ? 'text-green-600 dark:text-green-400' : 'text-slate-700 dark:text-slate-200'}`}>
                    {formatEuro(gefilterteBewebungen.at(-1)?.saldo ?? 0)}
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Dokumente im Kundenstamm
// ---------------------------------------------------------------------------

function KundeDokumente({ kundeId }: { kundeId: number }) {
  const qc = useQueryClient()
  const [editId, setEditId] = useState<number | null>(null)
  const [editLabel, setEditLabel] = useState('')
  const [editLoeschdatum, setEditLoeschdatum] = useState('')
  const [uploading, setUploading] = useState(false)
  const [uploadLabel, setUploadLabel] = useState('')
  const [uploadLoeschdatum, setUploadLoeschdatum] = useState('')

  const { data: docs = [] } = useQuery({
    queryKey: ['kunde-belege', kundeId],
    queryFn: () => getKundeBelege(kundeId),
  })

  const delMut = useMutation({
    mutationFn: (kbId: number) => deleteKundeBeleg(kundeId, kbId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['kunde-belege', kundeId] }),
  })

  const updateMut = useMutation({
    mutationFn: ({ kbId, label, ld }: { kbId: number; label: string; ld: string }) =>
      updateKundeBeleg(kundeId, kbId, {
        bezeichnung: label,
        loeschdatum: ld || undefined,
        loeschdatum_loeschen: ld === '',
      }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['kunde-belege', kundeId] }); setEditId(null) },
  })

  async function handleUpload(e: { target: HTMLInputElement }) {
    const file = e.target.files?.[0]
    if (!file) return
    setUploading(true)
    try {
      await uploadKundeBeleg(kundeId, file, uploadLabel, uploadLoeschdatum || undefined)
      qc.invalidateQueries({ queryKey: ['kunde-belege', kundeId] })
      setUploadLabel('')
      setUploadLoeschdatum('')
    } finally {
      setUploading(false)
      e.target.value = ''
    }
  }

  async function handleOpen(kb: KundeBeleg) {
    const url = await getKundeBelegDownloadUrl(kundeId, kb.id)
    await openUrl(url)
  }

  function fileIcon(mime?: string) {
    if (!mime) return '📎'
    if (mime === 'application/pdf') return '📄'
    if (mime.startsWith('image/')) return '🖼'
    if (mime.includes('word')) return '📝'
    return '📎'
  }

  function fmtSize(bytes?: number) {
    if (!bytes) return ''
    if (bytes < 1024) return `${bytes} B`
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`
    return `${(bytes / 1024 / 1024).toFixed(1)} MB`
  }

  function loeschdatumBadge(ld?: string) {
    if (!ld) return null
    const heute = new Date().toISOString().slice(0, 10)
    const tage = Math.ceil((new Date(ld).getTime() - new Date(heute).getTime()) / 86400000)
    if (tage < 0)
      return <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-red-100 dark:bg-red-900 text-red-700 dark:text-red-300 font-medium">Löschen überfällig ({formatDatum(ld)})</span>
    if (tage <= 30)
      return <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-amber-100 dark:bg-amber-900 text-amber-700 dark:text-amber-300 font-medium">Löschen bis {formatDatum(ld)}</span>
    return <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-slate-100 dark:bg-slate-700 text-slate-500 dark:text-slate-400">Löschen bis {formatDatum(ld)}</span>
  }

  const inp = 'border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-slate-700 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500'

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <span className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Dokumente</span>
      </div>

      {docs.map(kb => (
        <div key={kb.id} className={`border rounded-lg p-3 text-sm ${kb.loeschdatum && kb.loeschdatum < new Date().toISOString().slice(0,10) ? 'border-red-300 dark:border-red-700' : 'border-slate-200 dark:border-slate-700'}`}>
          {editId === kb.id ? (
            <div className="space-y-2">
              <input value={editLabel} onChange={e => setEditLabel(e.target.value)}
                className={`${inp} w-full`} placeholder="Bezeichnung" autoFocus />
              <div>
                <label className="block text-xs text-slate-500 dark:text-slate-400 mb-1">Löschdatum (DSGVO)</label>
                <DateInput value={editLoeschdatum} onChange={setEditLoeschdatum}
                  className={`${inp} w-full`} />
                {editLoeschdatum && <button type="button" onClick={() => setEditLoeschdatum('')}
                  className="text-xs text-slate-400 hover:text-slate-600 mt-1">× Kein Löschdatum</button>}
              </div>
              <div className="flex gap-2">
                <button type="button"
                  onClick={() => updateMut.mutate({ kbId: kb.id, label: editLabel, ld: editLoeschdatum })}
                  className="px-3 py-1 bg-blue-600 text-white text-xs rounded hover:bg-blue-700">Speichern</button>
                <button type="button" onClick={() => setEditId(null)}
                  className="px-3 py-1 border border-slate-300 dark:border-slate-600 text-xs rounded text-slate-600 dark:text-slate-300">Abbruch</button>
              </div>
            </div>
          ) : (
            <div className="flex items-start gap-2">
              <span className="text-base shrink-0 mt-0.5">{fileIcon(kb.beleg.mime_type)}</span>
              <div className="flex-1 min-w-0">
                <button type="button" onClick={() => handleOpen(kb)}
                  className="text-blue-600 dark:text-blue-400 hover:underline text-left truncate block max-w-full font-medium">
                  {kb.bezeichnung || kb.beleg.original_name}
                </button>
                {kb.bezeichnung && <div className="text-xs text-slate-400 truncate">{kb.beleg.original_name}</div>}
                <div className="flex items-center gap-2 mt-0.5 flex-wrap">
                  <span className="text-xs text-slate-400">{fmtSize(kb.beleg.dateigroesse)}</span>
                  {loeschdatumBadge(kb.loeschdatum)}
                </div>
              </div>
              <div className="flex gap-1 shrink-0">
                <button type="button"
                  onClick={() => { setEditId(kb.id); setEditLabel(kb.bezeichnung ?? ''); setEditLoeschdatum(kb.loeschdatum ?? '') }}
                  className="text-xs text-slate-500 hover:text-slate-700 dark:hover:text-slate-300">Bearb.</button>
                <button type="button"
                  onClick={() => { if (confirm('Dokument löschen?')) delMut.mutate(kb.id) }}
                  className="text-xs text-red-500 hover:text-red-600">Löschen</button>
              </div>
            </div>
          )}
        </div>
      ))}

      <div className="border border-dashed border-slate-300 dark:border-slate-600 rounded-lg p-3 space-y-2">
        <input type="text" value={uploadLabel} onChange={e => setUploadLabel(e.target.value)}
          placeholder="Bezeichnung (optional)" className={`${inp} w-full`} />
        <div>
          <label className="block text-xs text-slate-500 dark:text-slate-400 mb-1">Löschdatum (DSGVO, optional)</label>
          <DateInput value={uploadLoeschdatum} onChange={setUploadLoeschdatum}
            className={`${inp} w-full`} />
        </div>
        <label className={`flex items-center justify-center gap-2 px-3 py-2 text-xs rounded-lg cursor-pointer
          ${uploading
            ? 'bg-slate-100 dark:bg-slate-700 text-slate-400 cursor-not-allowed'
            : 'bg-blue-50 dark:bg-blue-900/30 text-blue-700 dark:text-blue-300 hover:bg-blue-100 dark:hover:bg-blue-900/50 border border-blue-200 dark:border-blue-700'}`}>
          {uploading ? 'Wird hochgeladen …' : '+ Dokument hochladen'}
          <input type="file" className="hidden" disabled={uploading}
            accept=".pdf,.jpg,.jpeg,.png,.tiff,.doc,.docx"
            onChange={handleUpload} />
        </label>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Rechts: Rechnungspanel
// ---------------------------------------------------------------------------

function KundeRechnungen({ kunde, initialTab }: { kunde: Kunde; initialTab?: 'kontokorrent' }) {
  const navigate = useNavigate()
  const [offeneRechnung, setOffeneRechnung] = useState<number | null>(null)
  const [tab, setTab] = useState<'rechnungen' | 'angebote' | 'dokumente' | 'kontokorrent' | 'verlauf'>(initialTab ?? 'rechnungen')
  const [debitorEdit, setDebitorEdit] = useState(false)
  const [debitorNr, setDebitorNr] = useState(kunde.debitor_nr ?? '')
  const qcKontokorrent = useQueryClient()

  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 5 })
  const angeboteAktiv = !!unternehmen?.angebote_aktiv
  const auftraegeAktiv = !!unternehmen?.auftraege_aktiv
  const proformaAktiv = !!unternehmen?.proforma_aktiv
  const lieferscheinAktiv = !!unternehmen?.lieferschein_aktiv

  const { data: rechnungen, isLoading: laegtRechnungen } = useQuery({
    queryKey: ['kunden-rechnungen', kunde.id],
    queryFn: () => getRechnungen({ typ: 'ausgang', kunde_id: kunde.id }),
    staleTime: 1000 * 60,
  })

  const { data: angebote, isLoading: laegtAngebote } = useQuery({
    queryKey: ['kunden-angebote', kunde.id],
    queryFn: () => getAngebote(),
    select: (data: Rechnung[]) => data.filter(a => a.kunde_id === kunde.id),
    enabled: angeboteAktiv,
    staleTime: 1000 * 60,
  })

  const isLoading = tab === 'rechnungen' ? laegtRechnungen : laegtAngebote
  const liste = tab === 'rechnungen' ? (rechnungen ?? []) : (angebote ?? [])

  return (
    <div className="h-full flex flex-col">
      <div className="px-4 py-3 border-b border-slate-200 dark:border-slate-700 shrink-0 space-y-2">
        {/* Tabs */}
        <div className="flex gap-1">
          <button onClick={() => setTab('rechnungen')}
            className={`flex-1 text-xs py-1 rounded border transition-colors ${tab === 'rechnungen' ? 'bg-blue-600 text-white border-blue-600' : 'border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-700'}`}>
            Rechnungen ({rechnungen?.length ?? '…'})
          </button>
          {angeboteAktiv && (
            <button onClick={() => setTab('angebote')}
              className={`flex-1 text-xs py-1 rounded border transition-colors ${tab === 'angebote' ? 'bg-blue-600 text-white border-blue-600' : 'border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-700'}`}>
              Angebote ({angebote?.length ?? '…'})
            </button>
          )}
          <button onClick={() => setTab('dokumente')}
            className={`flex-1 text-xs py-1 rounded border transition-colors ${tab === 'dokumente' ? 'bg-blue-600 text-white border-blue-600' : 'border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-700'}`}>
            Dokumente
          </button>
          <button onClick={() => setTab('kontokorrent')}
            className={`flex-1 text-xs py-1 rounded border transition-colors ${tab === 'kontokorrent' ? 'bg-blue-600 text-white border-blue-600' : 'border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-700'}`}>
            Kontokorrent
          </button>
          {/* Issue #596: was wann gedruckt, gemailt oder gemahnt wurde */}
          <button onClick={() => setTab('verlauf')}
            className={`flex-1 text-xs py-1 rounded border transition-colors ${tab === 'verlauf' ? 'bg-blue-600 text-white border-blue-600' : 'border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-700'}`}>
            Verlauf
          </button>
        </div>
        {/* Aktions-Buttons – nur bei Rechnungen/Angebote-Tab */}
        {tab !== 'dokumente' && tab !== 'kontokorrent' && tab !== 'verlauf' && (
          <div className="flex flex-wrap gap-1">
            <button
              onClick={() => navigate(`/rechnungen?neue_aus_kunde=${kunde.id}`)}
              className="text-[11px] py-1 px-2 border border-slate-300 dark:border-slate-600 rounded text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700">
              + Neue Rechnung
            </button>
            {angeboteAktiv && (
              <button
                onClick={() => navigate(`/angebote?kunde_id=${kunde.id}`)}
                className="text-[11px] py-1 px-2 border border-slate-300 dark:border-slate-600 rounded text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700">
                + Neues Angebot
              </button>
            )}
            {auftraegeAktiv && (
              <button
                onClick={() => navigate(`/auftraege?neue_aus_kunde=${kunde.id}`)}
                className="text-[11px] py-1 px-2 border border-slate-300 dark:border-slate-600 rounded text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700">
                + Neuer Auftrag
              </button>
            )}
            {proformaAktiv && (
              <button
                onClick={() => navigate(`/proformas?neue_aus_kunde=${kunde.id}`)}
                className="text-[11px] py-1 px-2 border border-slate-300 dark:border-slate-600 rounded text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700">
                + Neue Proforma
              </button>
            )}
            {lieferscheinAktiv && (
              <button
                onClick={() => navigate(`/lieferscheine?neue_aus_kunde=${kunde.id}`)}
                className="text-[11px] py-1 px-2 border border-slate-300 dark:border-slate-600 rounded text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700">
                + Neuer Lieferschein
              </button>
            )}
          </div>
        )}
      </div>
      <div className="flex-1 overflow-y-auto px-3 py-3">
        {tab === 'verlauf' ? (
          <PartnerVerlauf art="kunde" id={kunde.id!} />
        ) : tab === 'kontokorrent' ? (
          <KundeKontokorrent kunde={kunde} debitorNr={debitorNr} setDebitorNr={setDebitorNr} debitorEdit={debitorEdit} setDebitorEdit={setDebitorEdit} qc={qcKontokorrent} />
        ) : tab === 'dokumente' ? (
          <KundeDokumente kundeId={kunde.id!} />
        ) : (<div className="space-y-1.5">
        {isLoading && <p className="text-xs text-slate-400 dark:text-slate-500 p-1">Lade…</p>}
        {!isLoading && !liste.length && (
          <p className="text-xs text-slate-400 dark:text-slate-500 p-1">
            {tab === 'rechnungen' ? 'Noch keine Ausgangsrechnungen.' : 'Noch keine Angebote.'}
          </p>
        )}
        {liste.map((r: Rechnung) => (
          <div key={r.id} className="border border-slate-200 dark:border-slate-700 rounded-lg overflow-hidden">
            <button
              type="button"
              onClick={() => setOffeneRechnung(offeneRechnung === r.id ? null : r.id)}
              className="w-full flex items-center justify-between px-3 py-2 text-xs hover:bg-slate-50 dark:hover:bg-slate-700 text-left gap-2 dark:bg-slate-800"
            >
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 flex-wrap">
                  <span className="font-mono text-slate-400 dark:text-slate-500 shrink-0">{r.rechnungsnummer ?? (r.ist_entwurf ? 'Entwurf' : '—')}</span>
                  <span className="font-semibold text-slate-700 dark:text-slate-200">{formatEuro(r.brutto_gesamt)}</span>
                </div>
                <div className="text-slate-400 dark:text-slate-500">{formatDatum(r.datum)}</div>
              </div>
              <div className="flex items-center gap-1 shrink-0">
                {tab === 'angebote' ? (
                  <span className={`px-1.5 py-0.5 rounded-full border text-[10px] ${
                    r.angebot_status === 'akzeptiert' ? 'bg-green-50 text-green-700 border-green-200 dark:bg-green-950 dark:text-green-300 dark:border-green-800'
                    : r.angebot_status === 'abgelehnt' ? 'bg-red-50 text-red-700 border-red-200 dark:bg-red-950 dark:text-red-300 dark:border-red-800'
                    : r.angebot_status === 'abgelaufen' ? 'bg-slate-100 text-slate-500 border-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:border-slate-700'
                    : 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950 dark:text-blue-300 dark:border-blue-800'
                  }`}>
                    {r.angebot_status === 'akzeptiert' ? 'Akzeptiert' : r.angebot_status === 'abgelehnt' ? 'Abgelehnt' : r.angebot_status === 'abgelaufen' ? 'Abgelaufen' : 'Offen'}
                  </span>
                ) : (
                  <span className={`px-1.5 py-0.5 rounded-full border text-[10px] ${
                    r.zahlungsstatus === 'bezahlt' ? 'bg-green-50 text-green-700 border-green-200 dark:bg-green-950 dark:text-green-300 dark:border-green-800'
                    : r.zahlungsstatus === 'teilweise' ? 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950 dark:text-amber-300 dark:border-amber-800'
                    : 'bg-red-50 text-red-700 border-red-200 dark:bg-red-950 dark:text-red-300 dark:border-red-800'
                  }`}>
                    {r.zahlungsstatus === 'bezahlt' ? 'Bezahlt' : r.zahlungsstatus === 'teilweise' ? 'Teil' : 'Offen'}
                  </span>
                )}
                <span className="text-slate-400 dark:text-slate-500">{offeneRechnung === r.id ? '▲' : '▼'}</span>
              </div>
            </button>
            {offeneRechnung === r.id && r.positionen.length > 0 && (
              <div className="border-t border-slate-100 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 px-3 py-2">
                {r.positionen.map((p) => (
                  <div key={p.id} className="flex items-start justify-between gap-2 py-1 border-b border-slate-100 dark:border-slate-700 last:border-0 text-xs">
                    <span className="text-slate-700 dark:text-slate-200 min-w-0">
                      {p.beschreibung}
                      {p.artikel_typ && (
                        <span className="ms-1 text-slate-400 dark:text-slate-500 bg-slate-200 dark:bg-slate-700 rounded px-1 py-0.5 text-[10px]">
                          {p.artikel_typ === 'artikel' ? 'Artikel' : p.artikel_typ === 'dienstleistung' ? 'Dienstl.' : 'Fremdl.'}
                        </span>
                      )}
                    </span>
                    <span className="text-slate-500 dark:text-slate-400 shrink-0">{formatEuro(p.brutto)}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        ))}
        </div>)}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Formular-Schema
// ---------------------------------------------------------------------------

const schema = z.object({
  firmenname: z.string().optional(),
  adresszusatz: z.string().max(200).optional(),  // Issue #720
  anrede: z.enum(['', 'herr', 'frau', 'divers']).optional(),
  anrede_individuell: z.string().optional(),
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
  steuernummer_ausland: z.string().optional(),
  email: z.string().email('Ungültige E-Mail').optional().or(z.literal('')),
  email_cc: z.string().optional(),  // Issue #720
  telefon: z.string().optional(),
  mobil: z.string().optional(),
  webseite: z.string().optional(),
  kundennummer: z.string().optional(),
  z_hd: z.string().optional(),
  notizen: z.string().optional(),
  ist_verein: z.boolean().optional(),
  ist_gemeinnuetzig: z.boolean().optional(),
  zugferd_aktiv: z.boolean().optional(),
  oeffentlicher_auftraggeber: z.boolean().optional(),
  leitweg_id: z.string().optional(),
  skonto_prozent: z.number().min(0).max(100).nullable().optional(),
  skonto_tage: z.number().int().min(1).max(365).nullable().optional(),
  zahlungsziel_tage: z.number().int().min(0).max(365).nullable().optional(),  // Issue #633
  rc_inland: z.boolean().optional(),  // Migration 221
  rc_inland_gueltig_bis: z.string().nullable().optional(),
}).superRefine((data, ctx) => {
  const ccFehler = mailAdressenFehler(data.email_cc)
  if (ccFehler) ctx.addIssue({ code: 'custom', path: ['email_cc'], message: ccFehler })
  // Issue #530: Pflichtangaben für die XRechnung an öffentliche Auftraggeber
  if (data.oeffentlicher_auftraggeber) {
    const fehler = leitwegIdFehler(data.leitweg_id)
    if (fehler) ctx.addIssue({ code: 'custom', path: ['leitweg_id'], message: fehler })
    if (!data.email?.trim()) ctx.addIssue({ code: 'custom', path: ['email'], message: 'Pflichtfeld für öffentliche Auftraggeber (XRechnung)' })
  }
  if (!data.zugferd_aktiv && !data.oeffentlicher_auftraggeber) return
  // Freiberufler/Selbstständige als Kunden haben oft keinen Firmennamen - die E-Rechnung nimmt dann
  // Vor- und Nachname als Käufername (zugferd.py::_kunde_name). Keine Steuernummer nötig: die des
  // Käufers kommt in EN 16931 nicht vor, die USt-IdNr. nur bei §13b/ig. Lieferung.
  if (!data.firmenname?.trim() && !(data.vorname?.trim() && data.nachname?.trim())) {
    ctx.addIssue({ code: 'custom', path: ['firmenname'], message: 'Für ZUGFeRD Firmenname oder Vor- und Nachname angeben' })
  }
  if (!data.strasse?.trim()) ctx.addIssue({ code: 'custom', path: ['strasse'], message: 'Pflichtfeld für ZUGFeRD' })
  if (!data.plz?.trim()) ctx.addIssue({ code: 'custom', path: ['plz'], message: 'Pflichtfeld für ZUGFeRD' })
  if (!data.ort?.trim()) ctx.addIssue({ code: 'custom', path: ['ort'], message: 'Pflichtfeld für ZUGFeRD' })
})

type FormValues = z.infer<typeof schema>

const EMPTY: FormValues = {
  firmenname: '', adresszusatz: '', anrede: '', anrede_individuell: '', vorname: '', nachname: '', strasse: '', hausnummer: '',
  plz: '', ort: '', land: 'DE', ust_idnr: '', ust_idnr_validiert: false, ust_idnr_validierung_datum: null,
  steuernummer_ausland: '', email: '', email_cc: '', telefon: '', mobil: '', webseite: '',
  kundennummer: '', z_hd: '', notizen: '', ist_verein: false, ist_gemeinnuetzig: false, zugferd_aktiv: false,
  oeffentlicher_auftraggeber: false, leitweg_id: '',
  skonto_prozent: null, skonto_tage: null, zahlungsziel_tage: null,
  rc_inland: false, rc_inland_gueltig_bis: null,
}

// ---------------------------------------------------------------------------
// Hauptseite
// ---------------------------------------------------------------------------

export function KundenPage() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const { einstellungen } = useAnsicht()
  const manuell = einstellungen.splitter === 'manuell'
  const [splitterBreite, startSplitterDrag] = useSplitterBreite('kunden', 33)
  const detailBreite = useDetailBreite('kunden')
  const [selected, setSelected] = useState<Kunde | null>(null)
  const [initialDetailTab, setInitialDetailTab] = useState<'kontokorrent' | undefined>(undefined)
  const [suche, setSuche] = useState('')
  const [editKunde, setEditKunde] = useState<Kunde | null>(null)
  const [showForm, setShowForm] = useState(false)
  const [importOffen, setImportOffen] = useState(false)
  const [helloCashOffen, setHelloCashOffen] = useState(false)  // Issue #647
  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 5 })
  // letzter Abgleich (Hintergrund oder Fenster) – nur lesen, nie selbst abrufen
  const { data: hellocashAbgleich } = useQuery<HelloCashKundenAbgleich | null>({
    queryKey: HELLOCASH_KUNDEN_KEY, queryFn: () => null, enabled: false, staleTime: Infinity,
  })

  const [deleteFehlgeschlagen, setDeleteFehlgeschlagen] = useState(false)
  const [showDsgvoBestaetigung, setShowDsgvoBestaetigung] = useState(false)
  const [anonymisierungResult, setAnonymisierungResult] = useState<AnonymisierungResult | null>(null)

  const { data: kunden, isLoading } = useQuery({ queryKey: ['kunden'], queryFn: getKunden })

  // ?open=ID&tab=kontokorrent: direkt zu einem Kunden springen (z.B. aus der Kontokorrent-Übersicht)
  useEffect(() => {
    const openId = searchParams.get('open')
    if (!openId || !kunden) return
    const id = parseInt(openId, 10)
    const treffer = kunden.find((k) => k.id === id)
    if (treffer) {
      setSelected(treffer)
      setInitialDetailTab(searchParams.get('tab') === 'kontokorrent' ? 'kontokorrent' : undefined)
    }
    setSearchParams({}, { replace: true })
  }, [kunden, searchParams, setSearchParams])

  const { data: mahnwesenEinst } = useQuery({
    queryKey: ['mahnwesen-einstellungen'],
    queryFn: getMahnwesenEinstellungen,
    staleTime: 1000 * 60 * 5,
  })
  const { data: mahnwesenUebersicht } = useQuery({
    queryKey: ['mahnwesen-kunden'],
    queryFn: getMahnwesenKundenUebersicht,
    enabled: !!mahnwesenEinst?.aktiv,
    staleTime: 1000 * 30,
  })
  const mahnwesenByKundeId = new Map((mahnwesenUebersicht ?? []).map((k) => [k.kunde_id, k]))

  const createMutation = useMutation({
    mutationFn: createKunde,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['kunden'] }); closeForm() },
  })
  const updateMutation = useMutation({
    mutationFn: ({ id, data }: { id: number; data: Partial<Kunde> }) => updateKunde(id, data),
    onSuccess: (updated) => { qc.invalidateQueries({ queryKey: ['kunden'] }); setSelected(updated); closeForm() },
  })
  const deleteMutation = useMutation({
    mutationFn: (k: Kunde) => deleteKunde(k.id!),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['kunden'] }); setSelected(null) },
    onError: (_err: Error, k: Kunde) => { setDeleteFehlgeschlagen(true); openEdit(k) },
  })
  const kundensperrungAufhebenMut = useMutation({
    mutationFn: (id: number) => kundensperrungAufheben(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['kunden'] })
      qc.invalidateQueries({ queryKey: ['mahnwesen-kunden'] })
      if (editKunde) setEditKunde({ ...editKunde, mahnung_gesperrt: false, mahnung_warnung: false })
    },
  })
  const anonymisierungMutation = useMutation({
    mutationFn: (id: number) => anonymisiereKunde(id),
    onSuccess: (result) => {
      qc.invalidateQueries({ queryKey: ['kunden'] })
      setAnonymisierungResult(result)
      setShowDsgvoBestaetigung(false)
    },
  })

  const { register, handleSubmit, reset, control, setValue, formState: { errors } } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: EMPTY,
  })
  const watchFirmenname = useWatch({ control, name: 'firmenname' })
  const watchUstIdnr = useWatch({ control, name: 'ust_idnr' })
  const watchLand = useWatch({ control, name: 'land' })
  const watchPlz = useWatch({ control, name: 'plz' })
  const watchOrt = useWatch({ control, name: 'ort' })
  const watchStrasse = useWatch({ control, name: 'strasse' })
  const watchHausnummer = useWatch({ control, name: 'hausnummer' })
  const watchUstIdnrValidiert = useWatch({ control, name: 'ust_idnr_validiert' })
  const watchUstIdnrValidierungDatum = useWatch({ control, name: 'ust_idnr_validierung_datum' })
  const watchOeffentlich = useWatch({ control, name: 'oeffentlicher_auftraggeber' })
  const { data: unternehmenStamm } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 5 })
  // Adressvorschläge: Schalter unter Einstellungen → Unternehmen → Funktionen
  const adressvorschlaege = !!unternehmenStamm?.adressvorschlaege_aktiv
  // Issue #530: Schalter nur sichtbar, wenn die Funktion an ist – oder der Kunde schon so markiert ist
  const zeigOeffentlich = !!unternehmenStamm?.oeffentliche_auftraggeber_aktiv || !!editKunde?.oeffentlicher_auftraggeber
  // Migration 221: § 13b im Inland - nur mit Schalter unter Funktionen (oder schon markiertem Kunden)
  const zeigRcInland = !!unternehmenStamm?.rc_inland_aktiv || !!editKunde?.rc_inland
  const watchRcInland = useWatch({ control, name: 'rc_inland' })
  // Migration 222: Formularfelder der Branche bzw. eigene Felder
  const { data: zusatzDefinitionen } = useFormularfelder('kunde')
  const [zusatz, setZusatz] = useState<Zusatzfelder>({})
  const [zusatzFehler, setZusatzFehler] = useState<string | null>(null)
  const zugferdAutoAktiv = !!(watchFirmenname?.trim() && watchUstIdnr?.trim()) || !!watchOeffentlich
  // Drittland: weder Deutschland noch EU-Mitglied (Issue #315) - dort gilt keine USt-IdNr.,
  // sondern je nach Land eine andere Steuer-/Unternehmens-ID
  const istDrittland = !!watchLand && watchLand !== 'DE' && !istEuLand(watchLand)
  const steuernummerAuslandLabel =
    watchLand === 'CH' ? 'Schweizer UID-Nr.' :
    watchLand === 'GB' ? 'UK VAT-Nr.' :
    'Steuernummer / Unternehmens-ID (Ausland)'
  // EU-Ausland (nicht DE): ust_idnr fließt unverändert in die Zusammenfassende Meldung (zm.py,
  // ig. Lieferung/§13b) - dort MUSS eine syntaktisch gültige EU-USt-IdNr. stehen, keine
  // Steuernummer. Nur für DE/Drittland ist das Feld gefahrlos als Steuernummer nutzbar (Issue #335).
  const istEuAusland = !!watchLand && watchLand !== 'DE' && istEuLand(watchLand)
  const ustIdnrLabel = istEuAusland ? 'USt-IdNr.' : 'USt-IdNr. / Steuernummer'
  const ustIdnrPlaceholder = istEuAusland ? 'z.B. DE123456789' : 'DE123456789 oder 12/345/67890'

  useEffect(() => {
    if (zugferdAutoAktiv) setValue('zugferd_aktiv', true)
  }, [zugferdAutoAktiv, setValue])

  function openCreate() { setEditKunde(null); reset(EMPTY); setZusatz({}); setZusatzFehler(null); setShowForm(true) }

  function openEdit(k: Kunde) {
    setEditKunde(k)
    setZusatz(k.zusatzfelder ?? {})
    setZusatzFehler(null)
    reset({
      firmenname: k.firmenname ?? '', adresszusatz: k.adresszusatz ?? '', anrede: k.anrede ?? '', anrede_individuell: k.anrede_individuell ?? '',
      vorname: k.vorname ?? '', nachname: k.nachname ?? '',
      strasse: k.strasse ?? '', hausnummer: k.hausnummer ?? '', plz: k.plz ?? '',
      ort: k.ort ?? '', land: k.land, ust_idnr: k.ust_idnr ?? '',
      ust_idnr_validiert: k.ust_idnr_validiert ?? false, ust_idnr_validierung_datum: k.ust_idnr_validierung_datum ?? null,
      steuernummer_ausland: k.steuernummer_ausland ?? '',
      email: k.email ?? '', email_cc: k.email_cc ?? '', telefon: k.telefon ?? '', mobil: k.mobil ?? '', webseite: k.webseite ?? '', kundennummer: k.kundennummer ?? '',
      z_hd: k.z_hd ?? '', notizen: k.notizen ?? '', ist_verein: k.ist_verein, ist_gemeinnuetzig: k.ist_gemeinnuetzig,
      zugferd_aktiv: k.zugferd_aktiv ?? false,
      oeffentlicher_auftraggeber: k.oeffentlicher_auftraggeber ?? false, leitweg_id: k.leitweg_id ?? '',
      skonto_prozent: (k as any).skonto_prozent ?? null,
      skonto_tage: (k as any).skonto_tage ?? null,
      zahlungsziel_tage: k.zahlungsziel_tage ?? null,
      rc_inland: k.rc_inland ?? false, rc_inland_gueltig_bis: k.rc_inland_gueltig_bis ?? null,
    })
    setShowForm(true)
  }

  function closeForm() {
    setShowForm(false); setEditKunde(null)
    setDeleteFehlgeschlagen(false); setShowDsgvoBestaetigung(false); setAnonymisierungResult(null)
  }

  function onSubmit(values: FormValues) {
    // Issue #440: Anrede-Felder bewusst als "" mitschicken, sonst ließe sich eine einmal
    // gesetzte Anrede nicht mehr leeren (Backend verwirft fehlende Felder beim Update)
    const clean = Object.fromEntries(
      Object.entries(values).map(([k, v]) => [k, v === '' && k !== 'anrede' && k !== 'anrede_individuell' && k !== 'webseite' && k !== 'mobil' && k !== 'telefon' && k !== 'adresszusatz' && k !== 'email_cc' ? undefined : v])
    ) as Partial<Kunde>
    // Migration 221: leeres Datum als null schicken, damit es sich wieder entfernen lässt
    clean.rc_inland_gueltig_bis = values.rc_inland ? (values.rc_inland_gueltig_bis || null) : null
    // Migration 222: Formularfelder (Pflichtfelder nur hier geprüft, das Backend prüft Typ und Werte)
    const fehlend = fehlendePflichtfelder(zusatzDefinitionen, zusatz)
    setZusatzFehler(fehlend.length ? `Bitte ausfüllen: ${fehlend.join(', ')}` : null)
    if (fehlend.length) return
    clean.zusatzfelder = zusatzfelderFuerSpeichern(zusatzDefinitionen, zusatz)
    if (editKunde?.id) {
      updateMutation.mutate({ id: editKunde.id, data: clean })
    } else {
      createMutation.mutate({ ...clean, ist_verein: values.ist_verein ?? false, ist_gemeinnuetzig: values.ist_gemeinnuetzig ?? false, land: values.land ?? 'DE' })
    }
  }

  function handleDelete(k: Kunde) {
    if (!k.id) return
    if (!window.confirm(`Kunden "${kundeName(k)}" löschen?`)) return
    deleteMutation.mutate(k)
  }

  const s = suche.toLowerCase()
  const gefiltert = (kunden ?? []).filter((k) =>
    !s || kundeName(k).toLowerCase().includes(s) ||
    (k.email ?? '').toLowerCase().includes(s) ||
    (k.kundennummer ?? '').toLowerCase().includes(s) ||
    (k.hellocash_nr ?? '').toLowerCase() === s ||
    (k.ort ?? '').toLowerCase().includes(s)
  )

  const isPending = createMutation.isPending || updateMutation.isPending
  const mutationError = createMutation.error || updateMutation.error

  return (
    <div className="flex h-full">

      {/* ── Linke Spalte (breit) ─────────────────────────────────────── */}
      <div
        className={`${showForm ? (manuell ? 'shrink-0' : 'w-1/3 min-w-[260px] shrink-0') : 'flex-1'} flex flex-col border-e border-slate-200 dark:border-slate-700 min-w-0 transition-all`}
        style={showForm && manuell ? { width: splitterBreite, minWidth: '220px' } : undefined}
      >

        {/* Header */}
        <div className="p-6 pb-4 shrink-0">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-2xl font-bold text-slate-800 dark:text-slate-100">Kunden</h2>
            <div className="flex items-center gap-2">
              {unternehmen?.hellocash_aktiv && (
                <button
                  onClick={() => setHelloCashOffen(true)}
                  title="Neue Kunden aus helloCash abholen"
                  className="px-3 py-2 text-sm font-medium border border-blue-300 dark:border-blue-700 text-blue-700 dark:text-blue-300 rounded-xl hover:bg-blue-50 dark:hover:bg-blue-950"
                >
                  Aus helloCash
                  {((hellocashAbgleich?.offen.length ?? 0) + (hellocashAbgleich?.abweichungen?.length ?? 0)) > 0 && (
                    <span className="ml-1.5 inline-flex items-center justify-center min-w-[1.25rem] h-5 px-1 text-xs font-semibold bg-blue-600 text-white rounded-full">
                      {(hellocashAbgleich?.offen.length ?? 0) + (hellocashAbgleich?.abweichungen?.length ?? 0)}
                    </span>
                  )}
                </button>
              )}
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
            <p className="text-slate-400 dark:text-slate-500 text-sm p-5">{suche ? 'Keine Treffer.' : 'Noch keine Kunden.'}</p>
          ) : (
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-white dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700">
                <tr className="text-left">
                  <th className="px-4 py-2.5 text-xs font-semibold text-slate-500 dark:text-slate-400">Name / Firma</th>
                  <th className="px-4 py-2.5 text-xs font-semibold text-slate-500 dark:text-slate-400">Adresse</th>
                  <th className="px-4 py-2.5 text-xs font-semibold text-slate-500 dark:text-slate-400">E-Mail</th>
                  <th className="px-4 py-2.5 text-xs font-semibold text-slate-500 dark:text-slate-400">Kundennr.</th>
                  <th className="px-4 py-2.5 w-28"></th>
                </tr>
              </thead>
              <tbody>
                {gefiltert.map((k) => {
                  const isSelected = selected?.id === k.id
                  const mw = k.id != null ? mahnwesenByKundeId.get(k.id) : undefined
                  return (
                    <>
                      <tr
                        key={k.id}
                        onClick={() => setSelected(isSelected ? null : k)}
                        className={`border-b border-slate-100 dark:border-slate-700 cursor-pointer transition-colors ${
                          isSelected ? 'bg-blue-50 dark:bg-blue-950' : 'hover:bg-slate-50 dark:hover:bg-slate-700'
                        }`}
                      >
                        <td className={`px-4 py-2.5 font-medium ${isSelected ? 'text-blue-700 dark:text-blue-300' : 'text-slate-800 dark:text-slate-100'}`}>
                          <span className="mr-1 text-slate-400">{isSelected ? '▼' : '▶'}</span>
                          {kundeName(k)}
                          {mw?.mahnsperre_bis && (
                            <span title={mw.mahnsperre_grund ?? undefined} className="ml-2 px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-blue-100 dark:bg-blue-950 text-blue-700 dark:text-blue-300 align-middle">
                              ⏸ pausiert
                            </span>
                          )}
                          {!mw?.mahnsperre_bis && mw && (mw.aktionsfaellig || mw.anzahl_zahlungserinnerung_faellig > 0) && (
                            <span className="ml-2 px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-red-100 dark:bg-red-950 text-red-700 dark:text-red-300 align-middle">
                              ⚠ überfällig
                            </span>
                          )}
                          {k.mahnung_gesperrt && (
                            <span title="Wegen ausstehender Mahnungen gesperrt – neue Dokumente werden blockiert" className="ml-2 px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-red-100 dark:bg-red-950 text-red-700 dark:text-red-300 align-middle">
                              🔒 Kundensperrung
                            </span>
                          )}
                          {k.mahnung_warnung && (
                            <span title="Wegen ausstehender Mahnungen mit Warnhinweis versehen" className="ml-2 px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-300 align-middle">
                              ⚠️ Mahnwarnung
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-2.5 text-slate-500 dark:text-slate-400 text-xs">
                          {[k.strasse && k.hausnummer ? `${k.strasse} ${k.hausnummer}` : k.strasse, k.plz && k.ort ? `${k.plz} ${k.ort}` : k.ort].filter(Boolean).join(', ') || '—'}
                        </td>
                        <td className="px-4 py-2.5 text-slate-500 dark:text-slate-400">{k.email || '—'}</td>
                        <td className="px-4 py-2.5 text-slate-400 dark:text-slate-500 font-mono text-xs">{k.kundennummer || '—'}</td>
                        <td className="px-4 py-2.5">
                          <div className="flex gap-2 justify-end" onClick={(e) => e.stopPropagation()}>
                            <button onClick={() => openEdit(k)} className="text-xs text-blue-600 dark:text-blue-400 hover:underline">Bearbeiten</button>
                            <button onClick={() => handleDelete(k)} className="text-xs text-red-500 dark:text-red-400 hover:underline">Löschen</button>
                          </div>
                        </td>
                      </tr>
                      {isSelected && (
                        <tr key={`${k.id}-detail`} className="bg-blue-50 dark:bg-blue-950 border-b border-slate-200 dark:border-slate-700">
                          <td colSpan={5} className="px-6 py-4">
                            {mw && (mw.mahnsperre_bis || mw.aktionsfaellig || mw.anzahl_zahlungserinnerung_faellig > 0 || mw.anzahl_entwurf > 0 || mw.anzahl_versendet > 0) && (
                              <div className="mb-3 flex items-center justify-between gap-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2">
                                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                                  <span className="font-medium text-slate-500 dark:text-slate-400 mr-1">Mahnstatus:</span>
                                  {mw.mahnsperre_bis && (
                                    <span title={mw.mahnsperre_grund ?? undefined} className="px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-blue-100 dark:bg-blue-950 text-blue-700 dark:text-blue-300">
                                      ⏸ pausiert bis {formatDatum(mw.mahnsperre_bis)}
                                    </span>
                                  )}
                                  {mw.aktionsfaellig && (
                                    <span className="px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-red-100 dark:bg-red-950 text-red-700 dark:text-red-300">
                                      {mw.naechste_stufe_bezeichnung} fällig
                                    </span>
                                  )}
                                  {mw.anzahl_zahlungserinnerung_faellig > 0 && (
                                    <span className="px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-red-100 dark:bg-red-950 text-red-700 dark:text-red-300">
                                      {mw.anzahl_zahlungserinnerung_faellig} fällig
                                    </span>
                                  )}
                                  {mw.anzahl_entwurf > 0 && (
                                    <span className="px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-300">
                                      {mw.anzahl_entwurf} nicht versendet
                                    </span>
                                  )}
                                  {mw.anzahl_versendet > 0 && (
                                    <span className="px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-green-100 dark:bg-green-950 text-green-700 dark:text-green-300">
                                      {mw.anzahl_versendet} versendet
                                    </span>
                                  )}
                                </div>
                                <button
                                  type="button"
                                  onClick={(e) => { e.stopPropagation(); navigate('/mahnwesen') }}
                                  className="shrink-0 text-xs text-blue-600 dark:text-blue-400 hover:underline"
                                >
                                  → Zum Mahnwesen
                                </button>
                              </div>
                            )}
                            <div className="grid grid-cols-2 gap-x-8 gap-y-3 text-xs">
                              {(k.vorname || k.nachname) && (
                                <div>
                                  <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">Name</span>
                                  <span className="text-slate-700 dark:text-slate-200">{[k.vorname, k.nachname].filter(Boolean).join(' ')}</span>
                                </div>
                              )}
                              {(k.strasse || k.ort) && (
                                <div>
                                  <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">Adresse</span>
                                  <span className="text-slate-700 dark:text-slate-200">
                                    {[k.strasse, k.hausnummer].filter(Boolean).join(' ')}
                                    {(k.plz || k.ort) && <>, {[k.plz, k.ort].filter(Boolean).join(' ')}</>}
                                    {k.land && k.land !== 'DE' && <>, {k.land}</>}
                                  </span>
                                </div>
                              )}
                              {k.email && (
                                <div>
                                  <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">E-Mail</span>
                                  <button
                                    type="button"
                                    onClick={() => openUrl(`mailto:${k.email}`)}
                                    className="text-blue-600 dark:text-blue-400 hover:underline break-all text-left"
                                  >
                                    {k.email}
                                  </button>
                                </div>
                              )}
                              {k.email_cc && (
                                <div>
                                  <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">Weitere E-Mail (CC)</span>
                                  <span className="text-slate-700 dark:text-slate-200 break-all">{k.email_cc}</span>
                                </div>
                              )}
                              {k.telefon && (
                                <div>
                                  <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">Telefon</span>
                                  <div className="flex items-center gap-2">
                                    <a href={`tel:${k.telefon}`} className="text-blue-600 dark:text-blue-400 hover:underline">{k.telefon}</a>
                                    <TelefonQrCode telefon={k.telefon} />
                                  </div>
                                </div>
                              )}
                              {k.mobil && (
                                <div>
                                  <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">Mobil</span>
                                  <div className="flex items-center gap-2">
                                    <a href={`tel:${k.mobil}`} className="text-blue-600 dark:text-blue-400 hover:underline">{k.mobil}</a>
                                    <TelefonQrCode telefon={k.mobil} />
                                  </div>
                                </div>
                              )}
                              {k.webseite && (
                                <div>
                                  <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">Webseite</span>
                                  <WebseiteLink url={k.webseite} />
                                </div>
                              )}
                              {k.ust_idnr && (
                                <div>
                                  <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">USt-IdNr.</span>
                                  <span className="text-slate-700 dark:text-slate-200 font-mono">{k.ust_idnr}</span>
                                </div>
                              )}
                              {k.steuernummer_ausland && (
                                <div>
                                  <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">
                                    {k.land === 'CH' ? 'Schweizer UID-Nr.' : k.land === 'GB' ? 'UK VAT-Nr.' : 'Steuernummer (Ausland)'}
                                  </span>
                                  <span className="text-slate-700 dark:text-slate-200 font-mono">{k.steuernummer_ausland}</span>
                                </div>
                              )}
                              {k.kundennummer && (
                                <div>
                                  <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">Kundennr.</span>
                                  <span className="text-slate-700 dark:text-slate-200 font-mono">{k.kundennummer}</span>
                                </div>
                              )}
                              {(k.hellocash_nr || unternehmen?.hellocash_aktiv) && k.id != null && (
                                <HelloCashNummern kundeId={k.id} aktiv={!!unternehmen?.hellocash_aktiv} />
                              )}
                              {k.adresszusatz && (
                                <div>
                                  <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">Adresszusatz</span>
                                  <span className="text-slate-700 dark:text-slate-200">{k.adresszusatz}</span>
                                </div>
                              )}
                              {k.z_hd && (
                                <div>
                                  <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">z.Hd. von</span>
                                  <span className="text-slate-700 dark:text-slate-200">{k.z_hd}</span>
                                </div>
                              )}
                              {(k.ist_verein || k.ist_gemeinnuetzig || k.zugferd_aktiv) && (
                                <div>
                                  <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">Eigenschaften</span>
                                  <div className="flex gap-1.5 flex-wrap">
                                    {k.ist_verein && <span className="px-1.5 py-0.5 rounded-full bg-blue-100 dark:bg-blue-900 text-blue-700 dark:text-blue-300">Verein</span>}
                                    {k.ist_gemeinnuetzig && <span className="px-1.5 py-0.5 rounded-full bg-green-100 dark:bg-green-900 text-green-700 dark:text-green-300">Gemeinnützig</span>}
                                    {k.zugferd_aktiv && <span className="px-1.5 py-0.5 rounded-full bg-violet-100 dark:bg-violet-900 text-violet-700 dark:text-violet-300">{k.oeffentlicher_auftraggeber ? 'XRechnung' : 'ZUGFeRD'}</span>}
                                  </div>
                                </div>
                              )}
                              <ZusatzfelderAnzeige
                                bereich="kunde" werte={k.zusatzfelder}
                                labelKlasse="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide mb-1"
                                wertKlasse="text-slate-700 dark:text-slate-200"
                              />
                              {k.notizen && (
                                <div className="col-span-2">
                                  <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">Notizen</span>
                                  <p className="text-slate-600 dark:text-slate-300 bg-white dark:bg-slate-800 rounded border border-slate-200 dark:border-slate-700 px-2 py-1.5 whitespace-pre-wrap">{k.notizen}</p>
                                </div>
                              )}
                            </div>
                          </td>
                        </tr>
                      )}
                    </>
                  )
                })}
              </tbody>
            </table>
          )}
          </div>
        </div>

      </div>

      {showForm && manuell && (
        <div
          className="w-1 shrink-0 bg-slate-200 dark:bg-slate-700 hover:bg-indigo-400 dark:hover:bg-indigo-500 cursor-col-resize transition-colors select-none"
          onMouseDown={startSplitterDrag}
        />
      )}

      {/* ── Rechte Spalte (Rechnungen oder Formular) ─────────────────── */}
      {!showForm && <DetailTrennlinie detail={detailBreite} />}
      {!showForm && (
        <div style={detailBreite.style} className={`${detailBreite.breiteKlasse} shrink-0`}>
          {selected ? (
            <KundeRechnungen key={selected.id} kunde={selected} initialTab={initialDetailTab} />
          ) : (
            <div className="flex items-center justify-center h-full text-slate-400 dark:text-slate-500 text-sm">
              Kunden auswählen
            </div>
          )}
        </div>
      )}

      {/* ── Formular-Panel ───────────────────────────────────────────── */}
      {showForm && (
        <div className="flex-1 border-l border-slate-200 dark:border-slate-700 overflow-y-auto">
          <div className="px-6 py-4 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between shrink-0">
            <h3 className="font-semibold text-slate-800 dark:text-slate-100 flex items-center gap-2">
              {editKunde ? 'Kunde bearbeiten' : 'Neuer Kunde'}
              {editKunde?.mahnung_gesperrt && (
                <span
                  title="Wegen ausstehender Mahnungen gesperrt – neue Angebote/Aufträge/Lieferscheine/Proforma/Rechnungen werden blockiert"
                  className="text-xs font-medium px-2 py-0.5 rounded-full bg-red-100 dark:bg-red-950 text-red-700 dark:text-red-300"
                >
                  🔒 Kundensperrung
                </span>
              )}
              {editKunde?.mahnung_warnung && (
                <span
                  title="Wegen ausstehender Mahnungen mit Warnhinweis versehen – neue Dokumente sind weiterhin möglich"
                  className="text-xs font-medium px-2 py-0.5 rounded-full bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-300"
                >
                  ⚠️ Mahnwarnung
                </span>
              )}
              {(editKunde?.mahnung_gesperrt || editKunde?.mahnung_warnung) && (
                <button
                  type="button"
                  onClick={() => { if (window.confirm(`Kundensperrung/-warnung für ${kundeName(editKunde)} manuell aufheben?`)) kundensperrungAufhebenMut.mutate(editKunde!.id!) }}
                  disabled={kundensperrungAufhebenMut.isPending}
                  className="text-xs text-blue-600 dark:text-blue-400 hover:underline disabled:opacity-50"
                >
                  Entsperren
                </button>
              )}
            </h3>
            <button onClick={closeForm} className="text-slate-400 hover:text-slate-600 dark:text-slate-500 dark:hover:text-slate-300 text-xl leading-none">×</button>
          </div>
          <div className="p-6 max-w-lg">
            {deleteFehlgeschlagen && (
              <div className="mb-4 bg-amber-50 dark:bg-amber-950 border border-amber-300 dark:border-amber-800 rounded-lg px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
                <p className="font-medium">Löschen nicht möglich</p>
                <p className="mt-0.5">Dieser Kunde hat verknüpfte Buchungen oder Rechnungen. Verwende <strong>„Anonymisieren (Art. 17)"</strong>.</p>
              </div>
            )}
            <form onSubmit={handleSubmit(onSubmit)} className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div className="col-span-2">
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Firmenname</label>
                  <input type="text" {...register('firmenname')} className={`w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 ${errors.firmenname ? 'border-red-400 dark:border-red-500' : 'border-slate-300 dark:border-slate-600'}`} />
                  {errors.firmenname && <p className="text-red-500 text-xs mt-0.5">{errors.firmenname.message}</p>}
                </div>
                <div className="col-span-2">
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Adresszusatz (optional)</label>
                  <input type="text" maxLength={200} {...register('adresszusatz')} placeholder="Zweite Zeile unter dem Namen, z.B. Abteilung" className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                </div>
                <div className="col-span-2">
                  <div className="flex gap-3">
                    <div>
                      <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Anrede</label>
                      <select {...register('anrede')} className="w-40 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100">
                        <option value="">– keine Angabe –</option>
                        <option value="frau">Frau</option>
                        <option value="herr">Herr</option>
                        <option value="divers">divers</option>
                      </select>
                    </div>
                    <div className="flex-1">
                      <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Eigene Anrede auf Dokumenten (optional)</label>
                      <input type="text" {...register('anrede_individuell')} placeholder="z.B. Liebe {vorname}," className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                    </div>
                  </div>
                  <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                    Leer = Anrede-Satz aus Einstellungen → Unternehmen → Funktionen. Eine eigene Anrede ersetzt diesen nur für diesen Kunden; dieselben Platzhalter sind möglich.
                  </p>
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
                      strasseClassName={`col-span-2 border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 ${errors.strasse ? 'border-red-400 dark:border-red-500' : 'border-slate-300 dark:border-slate-600'}`}
                      hausnummerClassName="border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                      plzClassName={`border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 ${errors.plz ? 'border-red-400 dark:border-red-500' : 'border-slate-300 dark:border-slate-600'}`}
                      ortClassName={`col-span-2 border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 ${errors.ort ? 'border-red-400 dark:border-red-500' : 'border-slate-300 dark:border-slate-600'}`}
                      land={watchLand ?? 'DE'}
                      vorschlaegeAktiv={adressvorschlaege}
                    />
                    <div className="col-span-3">
                      <LandCombobox value={watchLand ?? ''} onChange={(code) => setValue('land', code)} />
                    </div>
                  </div>
                  {(errors.strasse || errors.plz || errors.ort) && (
                    <p className="text-red-500 text-xs mt-0.5">Straße, PLZ und Ort sind für ZUGFeRD Pflichtfelder</p>
                  )}
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">E-Mail</label>
                  <input type="email" {...register('email')} className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                  {errors.email && <p className="text-red-500 text-xs mt-0.5">{errors.email.message}</p>}
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Weitere E-Mail-Adressen (CC)</label>
                  <input type="text" inputMode="email" {...register('email_cc')} placeholder="mehrere mit Komma trennen" className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                  {errors.email_cc && <p className="text-red-500 text-xs mt-0.5">{errors.email_cc.message}</p>}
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
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Kundennummer</label>
                  <input type="text" {...register('kundennummer')} placeholder="Wird automatisch vergeben" className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">{ustIdnrLabel}</label>
                  <input type="text" {...register('ust_idnr')} placeholder={ustIdnrPlaceholder} className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                  {istEuAusland && (
                    <p className="text-slate-400 dark:text-slate-500 text-xs mt-0.5">Für ig. Lieferungen/Zusammenfassende Meldung erforderlich – keine Steuernummer.</p>
                  )}
                  <UstIdnrPruefung
                    aktiv={istEuAusland}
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
                {istDrittland && (
                  <div>
                    <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">{steuernummerAuslandLabel}</label>
                    <input type="text" {...register('steuernummer_ausland')} className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                  </div>
                )}
                <div className="col-span-2">
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">z.Hd. von</label>
                  <input type="text" {...register('z_hd')} placeholder="z.B. Max Mustermann oder Buchhaltung" className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                </div>
                {/* Migration 222: Felder aus der Branchenvorlage / eigene Felder */}
                <div className="col-span-2">
                  <ZusatzfelderEingabe bereich="kunde" werte={zusatz} onChange={setZusatz} />
                </div>
                <div className="col-span-2">
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Notizen</label>
                  <textarea {...register('notizen')} rows={2} className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                </div>
                <div className="col-span-2">
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Skonto (kundenspezifisch)</label>
                  <div className="flex items-center gap-2">
                    <input type="number" min={0} max={100} step={0.5} {...register('skonto_prozent', { setValueAs: v => v === '' || v == null ? null : parseFloat(v) })} placeholder={unternehmenStamm?.standard_skonto_prozent != null ? String(unternehmenStamm.standard_skonto_prozent) : '–'} className="w-20 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                    <span className="text-sm text-slate-500 dark:text-slate-400">%  bei Zahlung innerhalb von</span>
                    <input type="number" min={1} max={365} {...register('skonto_tage', { setValueAs: v => v === '' || v == null ? null : parseInt(v) })} placeholder={unternehmenStamm?.standard_skonto_tage != null ? String(unternehmenStamm.standard_skonto_tage) : '–'} className="w-20 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                    <span className="text-sm text-slate-500 dark:text-slate-400">Tagen  (grau = Standard aus Unternehmen)</span>
                  </div>
                </div>
                {/* Issue #633: eigenes Zahlungsziel, z. B. 90 Tage für Firmenkunden */}
                <div className="col-span-2">
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Zahlungsziel (kundenspezifisch)</label>
                  <div className="flex items-center gap-2">
                    <input type="number" min={0} max={365} {...register('zahlungsziel_tage', { setValueAs: v => v === '' || v == null ? null : parseInt(v) })} placeholder={String(unternehmenStamm?.standard_zahlungsziel ?? 14)} className="w-20 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                    <span className="text-sm text-slate-500 dark:text-slate-400">Tage  (0 = sofort fällig, grau = Standard aus Unternehmen)</span>
                  </div>
                </div>
                <div className="col-span-2 flex gap-4">
                  <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300 cursor-pointer">
                    <input type="checkbox" {...register('ist_verein')} className="rounded" /> Verein
                  </label>
                  <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300 cursor-pointer">
                    <input type="checkbox" {...register('ist_gemeinnuetzig')} className="rounded" /> Gemeinnützig
                  </label>
                </div>
                <div className="col-span-2">
                  <label className={`flex items-start gap-2 text-sm cursor-pointer ${zugferdAutoAktiv ? 'text-slate-400 dark:text-slate-500' : 'text-slate-600 dark:text-slate-300'}`}>
                    <input
                      type="checkbox"
                      className="rounded mt-0.5"
                      disabled={zugferdAutoAktiv}
                      checked={zugferdAutoAktiv || undefined}
                      {...(!zugferdAutoAktiv ? register('zugferd_aktiv') : {})}
                      onChange={zugferdAutoAktiv ? undefined : (e) => setValue('zugferd_aktiv', e.target.checked)}
                    />
                    <span>
                      ZUGFeRD / E-Rechnung
                      {zugferdAutoAktiv
                        ? <span className="ml-1 text-xs text-blue-500 dark:text-blue-400">(automatisch aktiv – {watchOeffentlich ? 'öffentlicher Auftraggeber' : 'Firma + USt-IdNr./Steuernummer vorhanden'})</span>
                        : <span className="ml-1 text-xs text-slate-400 dark:text-slate-500">PDF enthält maschinenlesbares XML für B2B-Empfänger</span>
                      }
                    </span>
                  </label>
                </div>
                {zeigOeffentlich && (
                  <div className="col-span-2 space-y-2">
                    <label className="flex items-start gap-2 text-sm text-slate-600 dark:text-slate-300 cursor-pointer">
                      <input type="checkbox" {...register('oeffentlicher_auftraggeber')} className="rounded mt-0.5" />
                      <span>
                        Öffentlicher Auftraggeber
                        <span className="ml-1 text-xs text-slate-400 dark:text-slate-500">Behörde, Kommune o. Ä. – Rechnung als XRechnung (XML) mit Leitweg-ID</span>
                      </span>
                    </label>
                    {watchOeffentlich && (
                      <div className="ml-6">
                        <label htmlFor="kunde-leitweg-id" className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Leitweg-ID *</label>
                        <input id="kunde-leitweg-id" {...register('leitweg_id')} placeholder="z. B. 991-33333TEST-33"
                          aria-invalid={!!errors.leitweg_id}
                          className="w-64 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                        {errors.leitweg_id
                          ? <p className="text-red-500 text-xs mt-1">{errors.leitweg_id.message}</p>
                          : <p className="text-xs text-slate-400 dark:text-slate-500 mt-1">Teilt dir der Auftraggeber mit (meist in der Bestellung). E-Mail-Adresse ist ebenfalls Pflicht.</p>}
                      </div>
                    )}
                  </div>
                )}
                {zeigRcInland && (
                  <div className="col-span-2 space-y-2">
                    <label className="flex items-start gap-2 text-sm text-slate-600 dark:text-slate-300 cursor-pointer">
                      <input type="checkbox" {...register('rc_inland')} className="rounded mt-0.5" />
                      <span>
                        Schuldet die Steuer nach § 13b UStG
                        <span className="ml-1 text-xs text-slate-400 dark:text-slate-500">Bauleistungen, Gebäudereinigung u. a. – Kunde hat dir die Bescheinigung USt 1 TG vorgelegt</span>
                      </span>
                    </label>
                    {watchRcInland && (
                      <div className="ml-6">
                        <label htmlFor="kunde-rc-inland-bis" className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Bescheinigung gültig bis</label>
                        <input id="kunde-rc-inland-bis" type="date" {...register('rc_inland_gueltig_bis', { setValueAs: v => v || null })}
                          className="border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                        <p className="text-xs text-slate-400 dark:text-slate-500 mt-1">Steht auf der Bescheinigung (höchstens drei Jahre). Für die E-Rechnung bitte die USt-IdNr. des Kunden eintragen.</p>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {mutationError && <p className="text-red-600 text-sm">{(mutationError as Error).message}</p>}
              {zusatzFehler && <p className="text-red-600 text-sm">{zusatzFehler}</p>}

              {/* Lieferadressen – nur bei bestehendem Kunden */}
              {editKunde?.id && (
                <div className="border-t border-slate-200 dark:border-slate-700 pt-3">
                  <KundeLieferadressen kundeId={editKunde.id} />
                </div>
              )}


              <div className="flex gap-3 pt-2">
                <button type="button" onClick={closeForm} className="flex-1 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg py-2 text-sm hover:bg-slate-50 dark:hover:bg-slate-700">Abbrechen</button>
                <button type="submit" disabled={isPending} className="flex-1 bg-blue-600 text-white rounded-lg py-2 text-sm font-medium hover:bg-blue-700 disabled:opacity-50">
                  {isPending ? 'Speichert…' : 'Speichern'}
                </button>
              </div>

              {editKunde?.id && !anonymisierungResult && (
                <div className="border-t border-slate-200 dark:border-slate-700 pt-3 space-y-2">
                  <p className="text-xs font-semibold text-slate-400 dark:text-slate-500 uppercase tracking-wide">Datenschutz (DSGVO)</p>
                  {!showDsgvoBestaetigung ? (
                    <div className="flex flex-wrap gap-2">
                      <button type="button" onClick={() => dsgvoExportKundePdf(editKunde.id!,
                        [editKunde.firmenname, editKunde.vorname, editKunde.nachname].filter(Boolean).join(' ') || undefined)}
                        className="flex-1 text-xs border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg py-1.5 hover:bg-slate-50 dark:hover:bg-slate-700">
                        📄 Datenauskunft (PDF)
                      </button>
                      <button type="button" onClick={() => dsgvoExportKunde(editKunde.id!)}
                        className="flex-1 text-xs border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg py-1.5 hover:bg-slate-50 dark:hover:bg-slate-700">
                        📥 Datenauskunft (JSON)
                      </button>
                      <DsgvoMailButton art="kunde" id={editKunde.id!}
                        name={[editKunde.firmenname, editKunde.vorname, editKunde.nachname].filter(Boolean).join(' ')}
                        email={editKunde.email} />
                      <button type="button" onClick={() => setShowDsgvoBestaetigung(true)}
                        className="flex-1 text-xs border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 rounded-lg py-1.5 hover:bg-red-50 dark:hover:bg-red-950">
                        🗑 Anonymisieren (Art. 17)
                      </button>
                    </div>
                  ) : (
                    <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg p-3 space-y-2">
                      <p className="text-sm font-medium text-red-800 dark:text-red-300">Kunden wirklich anonymisieren?</p>
                      <ul className="text-xs text-red-700 dark:text-red-400 space-y-0.5 list-disc list-inside">
                        <li>Kundenstammdaten werden dauerhaft gelöscht</li>
                        <li>Verknüpfungen in Buchungen und Rechnungen werden entfernt</li>
                        <li>Immutable Journaleinträge bleiben erhalten (§147 AO)</li>
                      </ul>
                      {anonymisierungMutation.isError && (
                        <p className="text-xs text-red-600 dark:text-red-400">{(anonymisierungMutation.error as Error).message}</p>
                      )}
                      <div className="flex gap-2 pt-1">
                        <button type="button" onClick={() => anonymisierungMutation.mutate(editKunde.id!)}
                          disabled={anonymisierungMutation.isPending}
                          className="flex-1 bg-red-600 text-white rounded-lg py-1.5 text-xs font-medium hover:bg-red-700 disabled:opacity-50">
                          {anonymisierungMutation.isPending ? '…' : 'Jetzt anonymisieren'}
                        </button>
                        <button type="button" onClick={() => setShowDsgvoBestaetigung(false)}
                          className="flex-1 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg py-1.5 text-xs hover:bg-slate-50 dark:hover:bg-slate-700">
                          Abbrechen
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {anonymisierungResult && (
                <div className="border-t border-slate-200 dark:border-slate-700 pt-3">
                  <div className="bg-green-50 dark:bg-green-950 border border-green-200 dark:border-green-800 rounded-lg p-3 space-y-1">
                    <p className="text-sm font-medium text-green-800 dark:text-green-300">Anonymisierung abgeschlossen</p>
                    <p className="text-xs text-green-700 dark:text-green-400">
                      {anonymisierungResult.anonymisierte_buchungen} Buchung(en) und {anonymisierungResult.anonymisierte_rechnungen} Rechnung(en) anonymisiert.
                    </p>
                    {anonymisierungResult.unveraenderlich_verblieben > 0 && (
                      <p className="text-xs text-amber-700 dark:text-amber-300 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded px-2 py-1 mt-1">
                        ⚠ {anonymisierungResult.hinweis}
                      </p>
                    )}
                  </div>
                  <button type="button" onClick={closeForm}
                    className="w-full mt-2 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg py-2 text-sm hover:bg-slate-50 dark:hover:bg-slate-700">
                    Schließen
                  </button>
                </div>
              )}
            </form>
          </div>
        </div>
      )}
      {importOffen && <ImportDialog typ="kunden" onClose={() => setImportOffen(false)} />}
      {helloCashOffen && <HelloCashKundenDialog onSchliessen={() => setHelloCashOffen(false)} />}
    </div>
  )
}
