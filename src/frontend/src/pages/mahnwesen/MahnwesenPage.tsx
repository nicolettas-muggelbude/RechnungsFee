import { Fragment, useState } from 'react'
import { letzteZahlungsart, merkeZahlungsart } from '../../utils/zahlungsartWahl'
import { useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  getMahnwesenKundenUebersicht, getMahnwesenEinstellungen, mahnungVorschau, mahnungErstellen,
  mahnungVorschauGebuehr, mahnungErstellenGebuehr, bezahleMahngebuehrKunde, mahnungZahlungErfassen,
  getKundeMahnungen, deleteMahnung, getMahnungPdfUrl, vergebeMahnnummer,downloadMahnungPdfForMail, getMahnungZusatzanhaenge, getMahnungZusatzanhangUrl, downloadMahnungZusatzanhang, openUrl, meldeMahnungVerlauf,
  getUnternehmen, isTauri, openInPdfWindow, setMahnsperre, clearMahnsperre, downloadInkassoPaket,
  type MahnwesenKundeUebersicht, type MahnwesenRechnungMini, type MahnungVorschau,
  type MahnungHistorieItem, type Mahnung, type Unternehmen, type MahnungZahlungResult, type Mahnstufe,
} from '../../api/client'
import { MahnungMailDialog, mahnungMailVorlage } from '../../components/MahnungMailDialog'
import { sendeUeberThunderbird, ThunderbirdNichtGefundenError } from '../../utils/thunderbirdVersand'
import { DateInput } from '../../components/DateInput'
import { useDetailBreite } from '../../hooks/useDetailBreite'
import { SeitenPanel } from '@/components/seiten-panel'
import { Input } from '@/components/ui/input'
import { SelectFeld } from '@/components/SelectFeld'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { PageContainer, PageHeader } from '@/components/page/page'
import { Button } from '@/components/button/components/button'
import { Kennzahl, MetricPanel, MetricPanelGrid } from '@/components/kennzahl'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/table/components/table'
import { TabelleLeer } from '@/components/tabelle-leer'
import { LeerZustand } from '@/components/leer-zustand'
import { HugeiconsIcon } from '@hugeicons/react'
import { Cancel01Icon, Notification01Icon, PauseIcon } from '@hugeicons/core-free-icons'

function formatEuro(v: string | number): string {
  const n = typeof v === 'string' ? parseFloat(v) : v
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
}

function formatDatum(iso: string | null): string {
  if (!iso) return '–'
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

function tageSeit(iso: string | null): number {
  if (!iso) return 0
  const diff = Date.now() - new Date(iso).getTime()
  return Math.max(Math.floor(diff / 86400000), 0)
}

function heuteIso(): string {
  return new Date().toISOString().slice(0, 10)
}

type StatusKind = 'faellig' | 'entwurf' | 'versendet' | 'offen'
const ALLE_STATUS: StatusKind[] = ['faellig', 'entwurf', 'versendet', 'offen']
const STATUS_LABEL: Record<StatusKind, string> = {
  faellig: 'Fällig', entwurf: 'Entwurf', versendet: 'Versendet', offen: 'Offen',
}
const STATUS_FARBE: Record<string, string> = {
  faellig: 'bg-red-100 dark:bg-red-950 text-red-700 dark:text-red-300',
  entwurf: 'bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-300',
  versendet: 'bg-green-100 dark:bg-green-950 text-green-700 dark:text-green-300',
  offen: 'bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400',
  storniert: 'bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400',
}

function kundeHatStatus(k: MahnwesenKundeUebersicht, s: StatusKind): boolean {
  if (s === 'faellig') return k.aktionsfaellig || k.anzahl_zahlungserinnerung_faellig > 0
  if (s === 'entwurf') return k.anzahl_entwurf > 0
  if (s === 'versendet') return k.anzahl_versendet > 0
  return k.anzahl_offen > 0 || (k.nur_offene_gebuehr && !k.aktionsfaellig)
}
function mahnungStatusLabel(status: string): string {
  return status === 'entwurf' ? 'Entwurf' : status === 'versendet' ? 'Versendet' : status === 'storniert' ? 'Storniert' : status
}

/** Issue #559: direkte Backend-Adresse statt blob:-URL - ein eigenes Tauri-Fenster kann eine im
 *  Hauptfenster erzeugte blob:-URL nicht auflösen und blieb weiß (wie Rechnungen, Issue #371).
 *  Der Status „versendet“ wird serverseitig beim Laden der Adresse gesetzt. */
async function mahnungDrucken(m: { id: number; mahnnummer?: string | null }, qc: ReturnType<typeof useQueryClient>) {
  const mahnnummer = m.mahnnummer ?? (await vergebeMahnnummer(m.id)).mahnnummer  // Issue #621
  const url = await getMahnungPdfUrl(m.id, false, mahnnummer)
  void meldeMahnungVerlauf(m.id, { art: 'mahnung_gedruckt', kanal: 'druck' })  // Issue #596
  setTimeout(() => {
    qc.invalidateQueries({ queryKey: ['mahnwesen-kunden'] })
    qc.invalidateQueries({ queryKey: ['kunde-mahnungen'] })
    qc.invalidateQueries({ queryKey: ['rechnungen'] })
  }, 1500)
  if (isTauri()) {
    await openInPdfWindow(url, 'Mahnung drucken')
  } else {
    const win = window.open(url, '_blank')
    if (win) win.addEventListener('load', () => win.print())
  }
}

/** Mail-Fallback ohne SMTP: PDF herunterladen (zählt als versendet) + Standard-Mailprogramm mit
 *  vorausgefüllter Adresse/Betreff öffnen, analog handleMail() in RechnungenPage.tsx. */
async function mahnungMailFallback(
  m: MahnungHistorieItem, qc: ReturnType<typeof useQueryClient>, kundeId: number,
  unternehmen: Unternehmen | null | undefined, mahnstufen?: Mahnstufe[],
) {
  if (!m.kunde_email) {
    window.alert('Für diesen Kunden ist keine E-Mail-Adresse hinterlegt.')
    return
  }
  const mahnnummer = m.mahnnummer ?? (await vergebeMahnnummer(m.id)).mahnnummer  // Issue #621
  await downloadMahnungPdfForMail(m.id)
  // Issue #582: Zusatzanhänge der Stufe ebenfalls herunterladen (zum Anhängen von Hand)
  try {
    for (const a of await getMahnungZusatzanhaenge(m.id)) {
      await downloadMahnungZusatzanhang(m.id, a.index, a.dateiname)
    }
  } catch (e) {
    console.error('Zusatzanhänge der Mahnung', e)
  }
  qc.invalidateQueries({ queryKey: ['kunde-mahnungen', kundeId] })
  qc.invalidateQueries({ queryKey: ['mahnwesen-kunden'] })
  qc.invalidateQueries({ queryKey: ['rechnungen'] })
  // Issue #561: dieselbe Vorlage wie im SMTP-Dialog (Stufe → Mailvorlage „Mahnung“ → Standard)
  const vorlage = mahnungMailVorlage({ ...m, mahnnummer }, unternehmen, mahnstufen)
  const subject = encodeURIComponent(vorlage.betreff)
  const body = encodeURIComponent(vorlage.text)
  const mailtoUrl = `mailto:${m.kunde_email}?subject=${subject}&body=${body}`
  if (isTauri()) {
    await openUrl(mailtoUrl)
  } else {
    window.location.href = mailtoUrl
  }
  await meldeMahnungVerlauf(m.id, {
    art: 'mahnung_uebergeben', kanal: 'mailprogramm', empfaenger: m.kunde_email, betreff: vorlage.betreff,
  })
}

/** Issue #582: Versand über Thunderbird (Einstellung „Thunderbird-Versand“, hat wie bei Rechnungen
 *  Vorrang vor SMTP) - Mahnungs-PDF und alle Zusatzanhänge der Stufe als Anhänge. Der Abruf des
 *  PDFs (ohne nur_ansehen) setzt die Mahnung serverseitig auf „versendet“, wie der Download. */
async function mahnungThunderbird(
  m: MahnungHistorieItem, qc: ReturnType<typeof useQueryClient>, kundeId: number,
  unternehmen: Unternehmen | null | undefined, mahnstufen?: Mahnstufe[],
) {
  if (!m.kunde_email) {
    window.alert('Für diesen Kunden ist keine E-Mail-Adresse hinterlegt.')
    return
  }
  try {
    const mahnnummer = m.mahnnummer ?? (await vergebeMahnnummer(m.id)).mahnnummer  // Issue #621
    const vorlage = mahnungMailVorlage({ ...m, mahnnummer }, unternehmen, mahnstufen)
    const pdfUrl = await getMahnungPdfUrl(m.id, false, mahnnummer)
    const zusatz = await getMahnungZusatzanhaenge(m.id)
    const anhaenge = [
      { url: pdfUrl, dateiname: `${(mahnnummer || 'Mahnung').replace(/[/ ]/g, '_')}.pdf` },
      ...await Promise.all(zusatz.map(async (a) => ({ url: await getMahnungZusatzanhangUrl(m.id, a.index), dateiname: a.dateiname }))),
    ]
    await sendeUeberThunderbird({ an: m.kunde_email, betreff: vorlage.betreff, text: vorlage.text, anhaenge })
    await meldeMahnungVerlauf(m.id, {
      art: 'mahnung_uebergeben', kanal: 'thunderbird', empfaenger: m.kunde_email, betreff: vorlage.betreff,
    })
    qc.invalidateQueries({ queryKey: ['kunde-mahnungen', kundeId] })
    qc.invalidateQueries({ queryKey: ['mahnwesen-kunden'] })
    qc.invalidateQueries({ queryKey: ['rechnungen'] })
  } catch (e) {
    if (e instanceof ThunderbirdNichtGefundenError) {
      window.alert('Thunderbird wurde nicht gefunden. Prüfe die Installation oder schalte unter Einstellungen → Unternehmen → E-Mail den Thunderbird-Versand aus.\n\n'
        + e.details.map((d) => `${d.programm}: ${d.fehler}`).join('\n'))
    } else {
      window.alert(e instanceof Error ? e.message : 'Unbekannter Fehler beim Thunderbird-Versand')
    }
  }
}

// ---------------------------------------------------------------------------
// Detail-Panel für einen ausgewählten Kunden
// ---------------------------------------------------------------------------

function KundeDetail({
  kunde, onClose, onErstellt, unternehmen,
}: {
  kunde: MahnwesenKundeUebersicht
  onClose: () => void
  onErstellt: (ergebnis: Mahnung, rechnungsnummern: Map<number, string>) => void
  unternehmen: Unternehmen | null | undefined
}) {
  const qc = useQueryClient()
  const [zeRechnungId, setZeRechnungId] = useState<number | null>(null)
  const [zeVorschau, setZeVorschau] = useState<MahnungVorschau | null>(null)
  const [vorschau, setVorschau] = useState<MahnungVorschau | null>(null)
  const [mailFuer, setMailFuer] = useState<MahnungHistorieItem | null>(null)
  const [zeigSperreForm, setZeigSperreForm] = useState(false)
  const [sperreBis, setSperreBis] = useState('')
  const [sperreGrund, setSperreGrund] = useState('')

  const sperreSetzenMut = useMutation({
    mutationFn: () => setMahnsperre(kunde.kunde_id, sperreBis, sperreGrund.trim() || undefined),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['mahnwesen-kunden'] })
      setZeigSperreForm(false)
      setSperreBis('')
      setSperreGrund('')
    },
  })
  const sperreAufhebenMut = useMutation({
    mutationFn: () => clearMahnsperre(kunde.kunde_id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['mahnwesen-kunden'] }),
  })

  const { data: einst } = useQuery({
    queryKey: ['mahnwesen-einstellungen'],
    queryFn: getMahnwesenEinstellungen,
    staleTime: 1000 * 60 * 5,
  })
  const { data: mahnungen = [] } = useQuery({
    queryKey: ['kunde-mahnungen', kunde.kunde_id],
    queryFn: () => getKundeMahnungen(kunde.kunde_id),
  })

  const stufeBezeichnung = (stufe: number): string =>
    einst?.mahnstufen.find((s) => s.stufe === stufe)?.bezeichnung ?? `Stufe ${stufe}`

  // Issue #635: Stufe dieser Rechnung (bei „nie zusammenfassen“ auch höhere Stufen je Rechnung)
  const stufeFuer = (rechnungId: number): number =>
    kunde.rechnungen.find((r) => r.rechnung_id === rechnungId)?.faellige_stufe ?? 1
  const zeVorschauMut = useMutation({
    mutationFn: (rechnungId: number) => mahnungVorschau([rechnungId], stufeFuer(rechnungId)),
    onSuccess: (v) => setZeVorschau(v),
  })
  const vorschauMut = useMutation({
    mutationFn: () => kunde.nur_offene_gebuehr
      ? mahnungVorschauGebuehr(kunde.kunde_id, kunde.naechste_stufe ?? undefined)
      : mahnungVorschau([kunde.rechnungen[0].rechnung_id], kunde.naechste_stufe ?? undefined),
    onSuccess: (v) => setVorschau(v),
  })
  const erstellenMut = useMutation({
    mutationFn: ({ rechnungId, stufe }: { rechnungId?: number; stufe?: number }) => kunde.nur_offene_gebuehr
      ? mahnungErstellenGebuehr(kunde.kunde_id, stufe)
      : mahnungErstellen([rechnungId!], stufe),
    onSuccess: (ergebnis) => {
      qc.invalidateQueries({ queryKey: ['mahnwesen-kunden'] })
      qc.invalidateQueries({ queryKey: ['kunde-mahnungen', kunde.kunde_id] })
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      const nrMap = new Map(kunde.rechnungen.map((r) => [r.rechnung_id, r.rechnungsnummer ?? `#${r.rechnung_id}`]))
      onErstellt(ergebnis, nrMap)
      setZeRechnungId(null)
      setZeVorschau(null)
      setVorschau(null)
    },
  })
  const loeschenMut = useMutation({
    mutationFn: (id: number) => deleteMahnung(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['kunde-mahnungen', kunde.kunde_id] })
      qc.invalidateQueries({ queryKey: ['mahnwesen-kunden'] })
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
    },
  })

  const [zeigGebuehrZahlung, setZeigGebuehrZahlung] = useState(false)
  const [gebuehrBetrag, setGebuehrBetrag] = useState(kunde.offener_betrag_gesamt.replace('.', ','))
  const [gebuehrDatum, setGebuehrDatum] = useState(heuteIso())
  const [gebuehrZahlungsart, setGebuehrZahlungsart] = useState<'Bar' | 'Karte' | 'PayPal' | 'Bank'>(() => letzteZahlungsart('Bank'))
  const gebuehrZahlungMut = useMutation({
    onMutate: () => merkeZahlungsart(gebuehrZahlungsart),
    mutationFn: () => bezahleMahngebuehrKunde(kunde.kunde_id, gebuehrBetrag.replace(',', '.'), gebuehrDatum, gebuehrZahlungsart),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['mahnwesen-kunden'] })
      qc.invalidateQueries({ queryKey: ['kunde-mahnungen', kunde.kunde_id] })
      setZeigGebuehrZahlung(false)
    },
  })

  const [zahlungFuerMahnungId, setZahlungFuerMahnungId] = useState<number | null>(null)
  const [zahlungBetrag, setZahlungBetrag] = useState('')
  const [zahlungDatum, setZahlungDatum] = useState(heuteIso())
  const [zahlungZahlungsart, setZahlungZahlungsart] = useState<'Bar' | 'Karte' | 'PayPal' | 'Bank'>(() => letzteZahlungsart('Bank'))
  const [zahlungResultat, setZahlungResultat] = useState<{ mahnungId: number; ergebnis: MahnungZahlungResult } | null>(null)
  const zahlungMut = useMutation({
    onMutate: () => merkeZahlungsart(zahlungZahlungsart),
    mutationFn: (mahnungId: number) => mahnungZahlungErfassen(mahnungId, zahlungBetrag.replace(',', '.'), zahlungDatum, zahlungZahlungsart),
    onSuccess: (ergebnis, mahnungId) => {
      qc.invalidateQueries({ queryKey: ['mahnwesen-kunden'] })
      qc.invalidateQueries({ queryKey: ['kunde-mahnungen', kunde.kunde_id] })
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      setZahlungResultat({ mahnungId, ergebnis })
      setZahlungFuerMahnungId(null)
    },
  })

  function toggleZe(rechnungId: number) {
    if (zeRechnungId === rechnungId) {
      setZeRechnungId(null)
      setZeVorschau(null)
      return
    }
    setZeRechnungId(rechnungId)
    setZeVorschau(null)
    zeVorschauMut.mutate(rechnungId)
  }

  function rechnungStatusBadge(rm: MahnwesenRechnungMini) {
    if (rm.zahlungserinnerung_faellig) {
      return <span className="px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-red-100 dark:bg-red-950 text-red-700 dark:text-red-300">Fällig</span>
    }
    if (rm.mahnstufe_aktuell === 0) {
      return <span className="px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400">Offen</span>
    }
    const farbe = rm.letzter_mahnung_status === 'versendet'
      ? 'bg-green-100 dark:bg-green-950 text-green-700 dark:text-green-300'
      : 'bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-300'
    const suffix = rm.letzter_mahnung_status === 'versendet' ? 'versendet' : 'Entwurf'
    return <span className={`px-1.5 py-0.5 rounded-full text-[10px] font-medium ${farbe}`}>{stufeBezeichnung(rm.mahnstufe_aktuell)} – {suffix}</span>
  }

  return (
    <div className="h-full overflow-auto">
      <div className="px-5 py-4 border-b border-border flex items-center justify-between">
        <div>
          <p className="font-semibold text-foreground">{kunde.kunde_name}</p>
          <p className="text-xs text-muted-foreground">
            {kunde.nur_offene_gebuehr
              ? `Nur noch offene Mahngebühr/Zinsen · ${formatEuro(kunde.offener_betrag_gesamt)}`
              : `${kunde.anzahl_offene_rechnungen} offene Rechnung${kunde.anzahl_offene_rechnungen !== 1 ? 'en' : ''} · ${formatEuro(kunde.offener_betrag_gesamt)}`}
          </p>
        </div>
        <Button aria-label="Schließen" variant="ghost" size="icon" onClick={onClose}>
          <HugeiconsIcon icon={Cancel01Icon} size={18} />
        </Button>
      </div>

      <div className="p-5 space-y-5">
        {/* Mahnsperre */}
        {kunde.mahnsperre_bis ? (
          <div className="rounded-lg border border-blue-200 dark:border-blue-800 bg-blue-50 dark:bg-blue-950/40 px-3 py-2.5">
            <div className="flex items-start justify-between gap-2">
              <div>
                <p className="text-sm font-medium text-blue-800 dark:text-blue-200">⏸ Mahnwesen pausiert bis {formatDatum(kunde.mahnsperre_bis)}</p>
                {kunde.mahnsperre_grund && <p className="text-xs text-blue-600 dark:text-blue-400 mt-0.5">{kunde.mahnsperre_grund}</p>}
              </div>
              <Button variant="link"
                type="button"
                onClick={() => sperreAufhebenMut.mutate()}
                disabled={sperreAufhebenMut.isPending}
                className="h-auto p-0 shrink-0"
              >
                Aufheben
              </Button>
            </div>
            <p className="text-[11px] text-blue-500 dark:text-blue-500 mt-1">Fälligkeiten laufen unverändert weiter – danach geht es normal weiter.</p>
          </div>
        ) : zeigSperreForm ? (
          <div className="rounded-lg border border-slate-200 dark:border-slate-700 px-3 py-2.5 space-y-2">
            <p className="text-xs font-medium text-slate-600 dark:text-slate-300">Mahnsperre setzen</p>
            <DateInput value={sperreBis} onChange={setSperreBis} min={heuteIso()} />
            <Input
              type="text"
              value={sperreGrund}
              onChange={(e) => setSperreGrund(e.target.value)}
              placeholder="Grund (optional, z. B. „Kunde hat angerufen, zahlt in einer Woche“)"
              className="text-xs"
            />
            <div className="flex gap-2">
              <Button size="sm"
                type="button"
                onClick={() => sperreSetzenMut.mutate()}
                disabled={!sperreBis || sperreSetzenMut.isPending}
              >
                {sperreSetzenMut.isPending ? 'Speichere…' : 'Sperre setzen'}
              </Button>
              <Button variant="outline" size="sm"
                type="button"
                onClick={() => { setZeigSperreForm(false); setSperreBis(''); setSperreGrund('') }}
              >
                Abbrechen
              </Button>
            </div>
          </div>
        ) : (
          <Button variant="outline" size="lg"
            type="button"
            onClick={() => setZeigSperreForm(true)}
            className="w-full"
          >
            ⏸ Mahnsperre setzen
          </Button>
        )}

        {/* Nur noch offene Mahngebühr/Zinsen, keine Rechnung mehr offen (Kontokorrent-Konsistenz) */}
        {kunde.nur_offene_gebuehr && (
          <div className="rounded-lg border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30 px-3 py-3 space-y-2">
            <p className="text-sm font-medium text-amber-800 dark:text-amber-200">
              Keine Rechnung mehr offen – noch {formatEuro(kunde.offener_betrag_gesamt)} Mahngebühr/Verzugszinsen offen
            </p>
            {!zeigGebuehrZahlung ? (
              <Button size="sm"
                type="button"
                onClick={() => { setGebuehrBetrag(kunde.offener_betrag_gesamt.replace('.', ',')); setZeigGebuehrZahlung(true) }}
                className="w-full"
              >
                Restgebühr bezahlen
              </Button>
            ) : (
              <div className="space-y-1.5">
                <div className="flex gap-1.5">
                  <Input
                    type="text"
                    value={gebuehrBetrag}
                    onChange={(e) => setGebuehrBetrag(e.target.value)}
                    className="w-24"
                  />
                  <DateInput value={gebuehrDatum} onChange={setGebuehrDatum} className="flex-1" />
                  <SelectFeld
                    value={gebuehrZahlungsart}
                    onChange={(e) => setGebuehrZahlungsart(e.target.value as typeof gebuehrZahlungsart)}
                  >
                    <option value="Bank">Bank</option>
                    <option value="Bar">Bar</option>
                    <option value="Karte">Karte</option>
                    <option value="PayPal">PayPal</option>
                  </SelectFeld>
                </div>
                <div className="flex gap-1.5">
                  <Button size="sm"
                    type="button"
                    onClick={() => gebuehrZahlungMut.mutate()}
                    disabled={gebuehrZahlungMut.isPending}
                    className="flex-1"
                  >
                    {gebuehrZahlungMut.isPending ? 'Buche…' : 'Buchen'}
                  </Button>
                  <Button variant="outline" size="sm"
                    type="button"
                    onClick={() => setZeigGebuehrZahlung(false)}
                  >
                    Abbrechen
                  </Button>
                </div>
                {gebuehrZahlungMut.isError && (
                  <p className="text-xs text-red-600 dark:text-red-400">{(gebuehrZahlungMut.error as Error).message}</p>
                )}
              </div>
            )}
          </div>
        )}

        {/* Offene Rechnungen */}
        <div className={kunde.nur_offene_gebuehr ? 'hidden' : undefined}>
          <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-2">Offene Rechnungen</p>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="text-left">Nummer</TableHead>
                <TableHead className="text-left">Fällig</TableHead>
                <TableHead className="text-right">Offen</TableHead>
                <TableHead className="text-right">Status</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {kunde.rechnungen.map((rm) => (
                <Fragment key={rm.rechnung_id}>
                  <TableRow
                    onClick={() => rm.zahlungserinnerung_faellig && toggleZe(rm.rechnung_id)}
                    className={rm.zahlungserinnerung_faellig ? 'cursor-pointer' : undefined}
                  >
                    <TableCell className="font-mono text-xs text-muted-foreground">{rm.rechnungsnummer ?? '–'}</TableCell>
                    <TableCell className="text-xs text-muted-foreground whitespace-nowrap">
                      {formatDatum(rm.faellig_am)} ({tageSeit(rm.faellig_am)}d)
                    </TableCell>
                    <TableCell className="text-right text-xs whitespace-nowrap">{formatEuro(rm.offener_betrag)}</TableCell>
                    <TableCell className="text-right">{rechnungStatusBadge(rm)}</TableCell>
                  </TableRow>

                  {zeRechnungId === rm.rechnung_id && (
                    <TableRow className="hover:[&>td]:bg-table-card!">
                      <TableCell colSpan={4} className="h-auto py-2">
                        <div className="pl-3 border-l-2 border-red-200 dark:border-red-800 space-y-2">
                          {zeVorschauMut.isPending && <p className="text-xs text-muted-foreground">Berechne…</p>}
                          {zeVorschau && (
                            <>
                              <div className="text-xs bg-slate-50 dark:bg-slate-900 rounded-lg p-2.5 space-y-1">
                                <div className="flex justify-between"><span className="text-slate-500 dark:text-slate-400">Offener Betrag</span><span>{formatEuro(zeVorschau.offener_betrag_gesamt)}</span></div>
                                {parseFloat(zeVorschau.mahngebuehr) > 0 && (
                                  <div className="flex justify-between"><span className="text-slate-500 dark:text-slate-400">Mahngebühr</span><span>{formatEuro(zeVorschau.mahngebuehr)}</span></div>
                                )}
                                <div className="flex justify-between font-semibold text-slate-800 dark:text-slate-100 pt-1 border-t border-slate-200 dark:border-slate-700">
                                  <span>Gesamt</span><span>{formatEuro(zeVorschau.gesamtforderung)}</span>
                                </div>
                              </div>
                              <Button size="sm"
                                type="button"
                                onClick={() => erstellenMut.mutate({ rechnungId: rm.rechnung_id, stufe: stufeFuer(rm.rechnung_id) })}
                                disabled={erstellenMut.isPending}
                                className="w-full"
                              >
                                {erstellenMut.isPending ? 'Lege an…' : `${zeVorschau.bezeichnung} als Entwurf anlegen`}
                              </Button>
                            </>
                          )}
                        </div>
                      </TableCell>
                    </TableRow>
                  )}
                </Fragment>
              ))}
            </TableBody>
          </Table>
        </div>

        {/* Mahnung (konsolidiert, Stufe >= konsolidiert_ab_stufe) */}
        {kunde.aktionsfaellig && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-2">
              {kunde.naechste_stufe_bezeichnung} fällig
            </p>
            {!vorschau && !vorschauMut.isPending && (
              <Button variant="outline" size="sm"
                type="button"
                onClick={() => vorschauMut.mutate()}
                className="w-full"
              >
                {kunde.nur_offene_gebuehr ? 'Vorschau berechnen' : `Vorschau berechnen (${kunde.anzahl_offene_rechnungen} Rechnungen zusammen)`}
              </Button>
            )}
            {vorschauMut.isPending && <p className="text-xs text-slate-400">Berechne…</p>}
            {vorschau && (
              <div className="space-y-2">
                <div className="text-xs bg-slate-50 dark:bg-slate-900 rounded-lg p-3 space-y-1">
                  {!kunde.nur_offene_gebuehr && (
                    <div className="flex justify-between"><span className="text-slate-500 dark:text-slate-400">Offener Betrag ({vorschau.positionen.length} Rechnungen)</span><span>{formatEuro(vorschau.offener_betrag_gesamt)}</span></div>
                  )}
                  {parseFloat(vorschau.mahngebuehr) > 0 && (
                    <div className="flex justify-between"><span className="text-slate-500 dark:text-slate-400">Mahngebühr</span><span>{formatEuro(vorschau.mahngebuehr)}</span></div>
                  )}
                  {parseFloat(vorschau.verzugszinsen) > 0 && (
                    <div className="flex justify-between"><span className="text-slate-500 dark:text-slate-400">Verzugszinsen</span><span>{formatEuro(vorschau.verzugszinsen)}</span></div>
                  )}
                  <div className="flex justify-between font-semibold text-slate-800 dark:text-slate-100 pt-1 border-t border-slate-200 dark:border-slate-700">
                    <span>Gesamtforderung</span><span>{formatEuro(vorschau.gesamtforderung)}</span>
                  </div>
                </div>
                <Button size="lg"
                  type="button"
                  onClick={() => erstellenMut.mutate(kunde.nur_offene_gebuehr
                    ? { stufe: kunde.naechste_stufe ?? undefined }
                    : { rechnungId: kunde.rechnungen[0].rechnung_id, stufe: kunde.naechste_stufe ?? undefined })}
                  disabled={erstellenMut.isPending}
                  className="w-full"
                >
                  {erstellenMut.isPending ? 'Lege an…' : `${vorschau.bezeichnung} als Entwurf anlegen`}
                </Button>
              </div>
            )}
          </div>
        )}

        {/* Mahnungen-Historie */}
        <div>
          <div className="flex items-center justify-between mb-2">
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Mahnungen</p>
            {mahnungen.some((m) => m.status === 'versendet') && (
              <Button variant="outline" size="sm"
                type="button"
                onClick={() => downloadInkassoPaket(kunde.kunde_id).catch((e: Error) => alert(e.message))}
                title="ZIP mit Deckblatt, Kontokorrent, offenen Rechnungs-PDFs und allen versendeten Mahnungs-PDFs"
              >
                📦 Inkasso-Paket
              </Button>
            )}
          </div>
          {mahnungen.length === 0 ? (
            <LeerZustand icon={Notification01Icon} text="Noch keine Mahnung angelegt." className="py-6" />
          ) : (
            <div className="space-y-1.5">
              {mahnungen.map((m) => (
                <div key={m.id} className="rounded-lg bg-slate-50 dark:bg-slate-900 px-3 py-2">
                  <div className="flex items-center justify-between text-sm mb-1.5">
                    <div>
                      <span className="font-mono text-xs text-slate-400 dark:text-slate-500 mr-2">{m.mahnnummer ?? '–'}</span>
                      <span className="text-slate-600 dark:text-slate-300">{m.bezeichnung}</span>
                      <span className="ml-1.5 text-xs text-slate-400 dark:text-slate-500">{formatDatum(m.erstellt_am.slice(0, 10))}</span>
                    </div>
                    <span className={`px-1.5 py-0.5 rounded-full text-[10px] font-medium ${STATUS_FARBE[m.status]}`}>{mahnungStatusLabel(m.status)}</span>
                  </div>
                  <p className="text-[11px] text-slate-400 dark:text-slate-500 mb-1.5">
                    {m.rechnung_ids.length > 1 ? `gemeinsam: ${m.rechnungsnummern}` : `Rechnung: ${m.rechnungsnummern || '–'}`}
                  </p>
                  {m.status === 'versendet' && m.uebertragen_in_mahnung_id && (
                    <p className="text-[11px] mb-1.5 text-slate-400 dark:text-slate-500">
                      Gebühr/Zinsen in neuere Mahnung übernommen
                    </p>
                  )}
                  {m.status === 'versendet' && !m.uebertragen_in_mahnung_id && (parseFloat(m.mahngebuehr) > 0 || parseFloat(m.verzugszinsen) > 0) && (() => {
                    const gesamt = parseFloat(m.mahngebuehr) + parseFloat(m.verzugszinsen)
                    const offen = gesamt - parseFloat(m.mahngebuehr_bezahlt) - parseFloat(m.verzugszinsen_bezahlt)
                    const vorperioden = parseFloat(m.uebernommene_gebuehr_vorperioden)
                    return (
                      <p className={`text-[11px] mb-1.5 ${offen > 0.004 ? 'text-amber-600 dark:text-amber-400' : 'text-slate-400 dark:text-slate-500'}`}>
                        Gebühr/Zinsen: {formatEuro(gesamt)}
                        {offen > 0.004 ? ` – davon ${formatEuro(offen)} offen` : ' – bezahlt'}
                        {vorperioden > 0.004 && ` (davon ${formatEuro(vorperioden)} aus Vorperiode)`}
                      </p>
                    )
                  })()}
                  <div className="flex flex-wrap gap-1.5">
                    <Button variant="outline" size="sm" type="button" onClick={async () => { const url = await getMahnungPdfUrl(m.id, true, m.mahnnummer); await openUrl(url) }}>
                      👁 Ansehen
                    </Button>
                    <Button variant="outline" size="sm" type="button" onClick={() => mahnungDrucken(m, qc)}>
                      🖨️ Drucken
                    </Button>
                    <Button variant="outline" size="sm"
                      type="button"
                      onClick={() => unternehmen?.thunderbird_aktiv
                        ? mahnungThunderbird(m, qc, kunde.kunde_id, unternehmen, einst?.mahnstufen)
                        : unternehmen?.smtp_aktiv ? setMailFuer(m) : mahnungMailFallback(m, qc, kunde.kunde_id, unternehmen, einst?.mahnstufen)}
                      title={unternehmen?.thunderbird_aktiv
                        ? 'Öffnet eine neue Mail in Thunderbird mit der Mahnung und den Anhängen der Stufe'
                        : unternehmen?.smtp_aktiv ? undefined : 'Kein SMTP eingerichtet – öffnet dein E-Mail-Programm, die PDFs werden heruntergeladen'}
                    >
                      ✉️ Mail{!unternehmen?.smtp_aktiv ? ' …' : ''}
                    </Button>
                    {m.status === 'entwurf' && (
                      <Button variant="outline" size="sm"
                        type="button"
                        onClick={() => { if (window.confirm(`Mahnungs-Entwurf ${m.mahnnummer ?? ''} löschen?`)) loeschenMut.mutate(m.id) }}
                        disabled={loeschenMut.isPending}
                      >
                        🗑️ Löschen
                      </Button>
                    )}
                    {m.status === 'versendet' && !m.uebertragen_in_mahnung_id && m.rechnung_ids.length > 1 && (
                      <Button variant="outline" size="sm"
                        type="button"
                        onClick={() => {
                          if (zahlungFuerMahnungId === m.id) { setZahlungFuerMahnungId(null); return }
                          setZahlungBetrag('')
                          setZahlungDatum(heuteIso())
                          setZahlungResultat(null)
                          setZahlungFuerMahnungId(m.id)
                        }}
                        title="Verteilt einen Zahlungseingang automatisch auf die zugehörigen Rechnungen (älteste zuerst), Rest gegen offene Mahngebühr/Verzugszinsen"
                      >
                        💶 Zahlung erfassen
                      </Button>
                    )}
                  </div>

                  {zahlungFuerMahnungId === m.id && (
                    <div className="mt-1.5 space-y-1.5 border-t border-slate-200 dark:border-slate-700 pt-1.5">
                      <p className="text-[11px] text-slate-500 dark:text-slate-400">
                        Gesamtbetrag der Zahlung – wird automatisch auf {m.rechnung_ids.length} Rechnungen verteilt (älteste zuerst).
                      </p>
                      <div className="flex gap-1.5">
                        <Input
                          type="text"
                          value={zahlungBetrag}
                          onChange={(e) => setZahlungBetrag(e.target.value)}
                          placeholder="Betrag €"
                          className="w-24"
                        />
                        <DateInput value={zahlungDatum} onChange={setZahlungDatum} className="flex-1" />
                        <SelectFeld
                          value={zahlungZahlungsart}
                          onChange={(e) => setZahlungZahlungsart(e.target.value as typeof zahlungZahlungsart)}
                        >
                          <option value="Bank">Bank</option>
                          <option value="Bar">Bar</option>
                          <option value="Karte">Karte</option>
                          <option value="PayPal">PayPal</option>
                        </SelectFeld>
                      </div>
                      <div className="flex gap-1.5">
                        <Button size="sm"
                          type="button"
                          onClick={() => zahlungMut.mutate(m.id)}
                          disabled={!zahlungBetrag || zahlungMut.isPending}
                          className="flex-1"
                        >
                          {zahlungMut.isPending ? 'Verteile…' : 'Verteilen & buchen'}
                        </Button>
                        <Button variant="outline" size="sm"
                          type="button"
                          onClick={() => setZahlungFuerMahnungId(null)}
                        >
                          Abbrechen
                        </Button>
                      </div>
                      {zahlungMut.isError && (
                        <p className="text-xs text-red-600 dark:text-red-400">{(zahlungMut.error as Error).message}</p>
                      )}
                    </div>
                  )}

                  {zahlungResultat && zahlungResultat.mahnungId === m.id && (
                    <div className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400 border-t border-slate-200 dark:border-slate-700 pt-1.5 space-y-0.5">
                      {zahlungResultat.ergebnis.verteilung.map((v) => (
                        <p key={v.rechnung_id}>{v.rechnungsnummer ?? `#${v.rechnung_id}`}: {formatEuro(v.betrag)} verbucht</p>
                      ))}
                      {parseFloat(zahlungResultat.ergebnis.gebuehr_verrechnet) > 0.004 && (
                        <p>{formatEuro(zahlungResultat.ergebnis.gebuehr_verrechnet)} gegen Mahngebühr/Verzugszinsen verrechnet</p>
                      )}
                      {parseFloat(zahlungResultat.ergebnis.kundenguthaben) > 0.004 && (
                        <p>{formatEuro(zahlungResultat.ergebnis.kundenguthaben)} als Kundenguthaben erfasst</p>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {mailFuer && (
        <MahnungMailDialog
          mahnung={mailFuer}
          unternehmen={unternehmen}
          mahnstufen={einst?.mahnstufen}
          onClose={() => setMailFuer(null)}
          onGesendet={() => {
            qc.invalidateQueries({ queryKey: ['kunde-mahnungen', kunde.kunde_id] })
            qc.invalidateQueries({ queryKey: ['rechnungen'] })
          }}
        />
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Übersichtsseite
// ---------------------------------------------------------------------------

export function MahnwesenPage() {
  const navigate = useNavigate()
  const [ausgewaehltKundeId, setAusgewaehltKundeId] = useState<number | null>(null)
  const detailBreite = useDetailBreite('mahnwesen')
  const [statusFilter, setStatusFilter] = useState<Set<StatusKind>>(new Set(ALLE_STATUS))
  const [letzteErgebnisse, setLetzteErgebnisse] = useState<{ ergebnis: Mahnung; nrMap: Map<number, string> }[] | null>(null)

  const { data: kunden = [], isLoading } = useQuery({
    queryKey: ['mahnwesen-kunden'],
    queryFn: getMahnwesenKundenUebersicht,
  })
  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen })

  function toggleStatusFilter(s: StatusKind) {
    setStatusFilter((prev) => {
      const next = new Set(prev)
      if (next.has(s)) next.delete(s)
      else next.add(s)
      return next
    })
  }

  const gefiltert = kunden.filter((k) => ALLE_STATUS.some((s) => statusFilter.has(s) && kundeHatStatus(k, s)))
  const ausgewaehlt = kunden.find((k) => k.kunde_id === ausgewaehltKundeId) ?? null

  // Summe der tatsächlichen Rechnungen/Mahnungen, nicht der Kunden mit diesem Status - sonst
  // zeigt die Kennzahl z.B. "1" obwohl ein einzelner Kunde 5 fällige Mahnungen hat (Nutzer-
  // Feedback 2026-08-04). aktionsfaellig hat keinen eigenen Rechnungs-Zähler (eine konsolidierte
  // Mahnung deckt mehrere Rechnungen als EINE Aktion ab) - zählt deshalb als 1 pro Kunde dazu.
  const anzahl = {
    faellig: kunden.reduce((sum, k) => sum + k.anzahl_zahlungserinnerung_faellig + (k.aktionsfaellig ? 1 : 0), 0),
    entwurf: kunden.reduce((sum, k) => sum + k.anzahl_entwurf, 0),
    versendet: kunden.reduce((sum, k) => sum + k.anzahl_versendet, 0),
  }

  return (
    <div className="flex h-full">
      {/* Seitenbereich; das Detail erscheint als eigene Karte daneben (SeitenPanel) */}
      <div className="flex min-h-0 w-full min-w-0 flex-1 flex-col">
        <PageContainer className="min-h-0 flex-1">
        <PageHeader
          title="Mahnwesen"
        >
          <ToggleGroup
            type="multiple"
            variant="outline"
            spacing={0}
            value={ALLE_STATUS.filter((s) => statusFilter.has(s))}
            onValueChange={(werte) => ALLE_STATUS.forEach((s) => { if (statusFilter.has(s) !== werte.includes(s)) toggleStatusFilter(s) })}
            aria-label="Angezeigte Mahnstufen"
            className="w-fit"
          >
            {ALLE_STATUS.map((s) => (
              <ToggleGroupItem key={s} value={s} title={`„${STATUS_LABEL[s]}" ein-/ausblenden`}>
                {STATUS_LABEL[s]}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        </PageHeader>

        {/* Kennzahlen */}
        {kunden.length > 0 && (
          <MetricPanel>
            <MetricPanelGrid columns={3}>
              {/* Fällige Mahnungen sind ein offenes Problem → rot, solange welche da sind */}
              <Kennzahl label="Fällig" wert={anzahl.faellig} negativ={anzahl.faellig > 0} />
              <Kennzahl label="Entwürfe" wert={anzahl.entwurf} />
              <Kennzahl label="Versendet" wert={anzahl.versendet} />
            </MetricPanelGrid>
          </MetricPanel>
        )}

        {letzteErgebnisse && (
          <div className="bg-green-50 dark:bg-green-950 border border-green-200 dark:border-green-800 rounded-xl px-4 py-2.5 text-xs text-green-800 dark:text-green-300">
            <div className="flex items-start justify-between gap-2">
              <span>✓ {letzteErgebnisse.length === 1 ? '1 Mahnung' : `${letzteErgebnisse.length} Mahnungen`} als Entwurf angelegt.</span>
              <button onClick={() => setLetzteErgebnisse(null)} className="text-green-600 dark:text-green-400 hover:text-green-800 dark:hover:text-green-200 leading-none">×</button>
            </div>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-1.5">
              {letzteErgebnisse.flatMap(({ ergebnis, nrMap }) => ergebnis.rechnung_ids.map((rid) => (
                <Button variant="link"
                  key={`${ergebnis.id}-${rid}`}
                  onClick={() => navigate(`/rechnungen?open=${rid}`)}
                  className="h-auto p-0"
                >
                  → {nrMap.get(rid) ?? `Rechnung #${rid}`} ansehen
                </Button>
              )))}
            </div>
          </div>
        )}

        {/* Tabelle */}
        <div className="flex-1 overflow-y-auto min-h-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="text-left">Kunde</TableHead>
                <TableHead className="text-center">Rechnungen</TableHead>
                <TableHead className="text-right">Fällig seit</TableHead>
                <TableHead className="text-right">Betrag</TableHead>
                <TableHead className="text-left">Status</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {/* Laden und Leerzustand als Zeile, die Spaltenköpfe bleiben sichtbar */}
              {isLoading ? (
                <TabelleLeer spalten={5} laedt text="Lade…" />
              ) : gefiltert.length === 0 && (
                <TabelleLeer
                  spalten={5}
                  icon={Notification01Icon}
                  text={kunden.length === 0 ? 'Keine Kunden mit offenen/überfälligen Rechnungen.' : 'Keine Einträge für die gewählten Filter.'}
                />
              )}
              {gefiltert.map((k) => (
                <TableRow
                  key={k.kunde_id}
                  onClick={() => setAusgewaehltKundeId(k.kunde_id)}
                  className={`cursor-pointer ${
                    ausgewaehlt?.kunde_id === k.kunde_id ? '[&>td]:bg-primary/15! [&>td:first-child]:shadow-[inset_2px_0_0_var(--primary)]' : ''
                  }`}
                >
                  <TableCell>{k.kunde_name}</TableCell>
                  <TableCell className="text-center">{k.nur_offene_gebuehr ? '–' : k.anzahl_offene_rechnungen}</TableCell>
                  <TableCell className="text-right text-muted-foreground">
                    {k.nur_offene_gebuehr ? 'nur Gebühr offen' : `${formatDatum(k.aeltestes_faellig_am)} (${tageSeit(k.aeltestes_faellig_am)}d)`}
                  </TableCell>
                  <TableCell className="text-right font-medium">{formatEuro(k.offener_betrag_gesamt)}</TableCell>
                  <TableCell>
                    <div className="flex flex-wrap gap-1">
                      {k.mahnsperre_bis && (
                        <span
                          title={k.mahnsperre_grund ?? undefined}
                          className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-blue-100 dark:bg-blue-950 text-blue-700 dark:text-blue-300"
                        >
                          <HugeiconsIcon icon={PauseIcon} size={10} aria-hidden="true" /> pausiert bis {formatDatum(k.mahnsperre_bis)}
                        </span>
                      )}
                      {k.aktionsfaellig && (
                        <span className={`inline-block px-1.5 py-0.5 rounded-full text-[10px] font-medium ${STATUS_FARBE.faellig}`}>
                          {k.naechste_stufe_bezeichnung} fällig
                        </span>
                      )}
                      {k.anzahl_zahlungserinnerung_faellig > 0 && (
                        <span className={`inline-block px-1.5 py-0.5 rounded-full text-[10px] font-medium ${STATUS_FARBE.faellig}`}>
                          {k.anzahl_zahlungserinnerung_faellig} fällig
                        </span>
                      )}
                      {k.anzahl_entwurf > 0 && (
                        <span className={`inline-block px-1.5 py-0.5 rounded-full text-[10px] font-medium ${STATUS_FARBE.entwurf}`}>
                          {k.anzahl_entwurf} Entwurf
                        </span>
                      )}
                      {k.anzahl_versendet > 0 && (
                        <span className={`inline-block px-1.5 py-0.5 rounded-full text-[10px] font-medium ${STATUS_FARBE.versendet}`}>
                          {k.anzahl_versendet} versendet
                        </span>
                      )}
                      {!k.aktionsfaellig && k.anzahl_zahlungserinnerung_faellig === 0 && k.anzahl_entwurf === 0 && k.anzahl_versendet === 0 && (
                        <span className={`inline-block px-1.5 py-0.5 rounded-full text-[10px] font-medium ${STATUS_FARBE.offen}`}>Offen</span>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
        </PageContainer>
      </div>

      {ausgewaehlt && (
        <SeitenPanel breite={detailBreite} className="shrink-0">
        <div className="min-h-0 flex-1 overflow-hidden">
        <KundeDetail
          kunde={ausgewaehlt}
          onClose={() => setAusgewaehltKundeId(null)}
          unternehmen={unternehmen}
          onErstellt={(ergebnis, nrMap) => setLetzteErgebnisse((prev) => [...(prev ?? []), { ergebnis, nrMap }])}
        />
        </div>
        </SeitenPanel>
      )}
    </div>
  )
}
