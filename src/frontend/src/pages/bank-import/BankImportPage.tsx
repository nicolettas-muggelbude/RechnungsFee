import { useState, useCallback, useEffect, useMemo, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { listen } from '@tauri-apps/api/event'
import { DateInput } from '../../components/DateInput'
import { KontoModal } from '../../components/KontoModal'
import { bankImportFilter, type BankImportFilterModus } from '../../store/filterStore'
import {
  getKonten,
  getBankTemplates,
  getBankTransaktionen, getBankTransaktionsJahre,
  vorschauBankImport,
  leseGedroppteDatei,
  importiereBankTransaktionen,
  bucheTransaktion,
  verknuepfeBankTransaktionMitJournal,
  abgleichTransaktion,
  sammelVorschau,
  bucheSammel,
  getUmbuchungVorschlag,
  bucheUmbuchung,
  macheUmbuchungRueckgaengig,
  autoBuchen,
  ueberzahlungAnerkennen,
  loescheTransaktion,
  loescheUngebuchte,
  klassifiziereBankTransaktion,
  getKategorien,
  isTauri,
  type Konto,
  type BankTemplate,
  type BankVorschauResponse,
  type BankKontenGruppe,
  type BankTransaktion,
  type BankAbgleichVorschlag,
} from '../../api/client'
import { BuchungForm } from '../journal/BuchungForm'
import { betragPasst, jahresAuswahl } from '../../utils/betragssuche'
import { BuchungsHinweisDialog } from '../../components/BuchungsHinweisDialog'
import { useMxAuto } from '../../hooks/useAnsicht'
import { useHintergrundSchliessen } from '../../hooks/useHintergrundSchliessen'

// Bei sehr großen Import-Dateien werden nur die ersten N Zeilen gerendert – ungebremstes
// Rendern mehrerer Tausend Tabellenzeilen macht die App auf schwacher Hardware unbenutzbar.
// Die Auswahl (Checkbox „Alle") wirkt weiterhin auf die vollständige Menge.
const VORSCHAU_MAX_ZEILEN = 500

// ---------------------------------------------------------------------------
// Hilfsfunktionen
// ---------------------------------------------------------------------------

function euroFmt(v: string | number): string {
  const n = typeof v === 'string' ? parseFloat(v) : v
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
}

function datumFmt(iso: string): string {
  return new Date(iso).toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' })
}

function ibanFmt(iban: string): string {
  return iban.replace(/(.{4})/g, '$1 ').trim()
}

/** Dropdown zur Kontowahl im Import-Dialog (E-Mail-Treffer, Übersteuerung, ohne IBAN). */
function KontoSelect({ konten, value, mitLeerOption = false, onWahl }: {
  konten: Konto[]
  value: number
  mitLeerOption?: boolean
  onWahl: (id: number) => void
}) {
  return (
    <div>
      <label className="block text-xs text-slate-500 dark:text-slate-400 mb-1">Konto</label>
      <select
        value={value || ''}
        onChange={e => onWahl(Number(e.target.value))}
        className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-slate-700 text-slate-800 dark:text-slate-100"
      >
        {mitLeerOption && <option value="">– Konto wählen –</option>}
        {konten.map(k => (
          <option key={k.id} value={k.id}>
            {k.name} ({k.anbieter}){k.kontotyp === 'mischkonto' ? ' – Mischkonto' : ''}
          </option>
        ))}
      </select>
    </div>
  )
}


// ---------------------------------------------------------------------------
// Import-Dialog (3 Schritte)
// ---------------------------------------------------------------------------

type Schritt = 1 | 2 | 3

type AnalyseStatus =
  | { art: 'idle' }
  | { art: 'laden' }
  | { art: 'iban_match'; iban: string; kontoId: number; kontoName: string }
  | { art: 'iban_kein_konto'; iban: string }
  | { art: 'email_match'; email: string; kontoId: number; kontoName: string }
  | { art: 'email_auswahl'; email: string; kontoIds: number[] }
  | { art: 'kein_iban' }

interface ImportDialogProps {
  konten: Konto[]
  templates: BankTemplate[]
  onClose: () => void
  onErfolg: (kontoId: number) => void
}

function ImportDialog({ konten, templates, onClose, onErfolg }: ImportDialogProps) {
  const [schritt, setSchritt] = useState<Schritt>(1)
  const [datei, setDatei] = useState<File | null>(null)
  const [templateId, setTemplateId] = useState<string>('')
  const [manuellKontoId, setManuellKontoId] = useState<number>(konten[0]?.id ?? 0)
  const [freieKontoauswahl, setFreieKontoauswahl] = useState(false)
  const [analyseStatus, setAnalyseStatus] = useState<AnalyseStatus>({ art: 'idle' })
  const [vorschau, setVorschau] = useState<BankVorschauResponse | null>(null)
  const [auswahl, setAuswahl] = useState<Set<string>>(new Set())
  const [gruppenKonto, setGruppenKonto] = useState<Record<string, number>>({})
  const [gruppenSpeichern, setGruppenSpeichern] = useState<Record<string, boolean>>({})
  const [gruppenUeberspringen, setGruppenUeberspringen] = useState<Record<string, boolean>>({})
  const [neuesKontoFuer, setNeuesKontoFuer] = useState<BankKontenGruppe | null>(null)
  const [fehler, setFehler] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const geschaeftskonten = useMemo(() => konten.filter(k => k.kontotyp !== 'privat' && k.kontoart !== 'kasse'), [konten])

  // Welches kontoId wird letztendlich für den Import verwendet.
  // Bei mehreren E-Mail-Treffern zählt nur die bewusste Auswahl, nicht das erste Konto der Liste.
  const aktuellesKontoId: number | null =
    analyseStatus.art === 'iban_match' ? analyseStatus.kontoId :
    analyseStatus.art === 'email_match'
      ? (freieKontoauswahl ? (manuellKontoId || null) : analyseStatus.kontoId) :
    analyseStatus.art === 'email_auswahl' ? (manuellKontoId || null) :
    analyseStatus.art === 'kein_iban' ? (manuellKontoId || null) :
    null

  const uebernehmeVorschau = useCallback((result: BankVorschauResponse) => {
    if (result.erkanntes_template) setTemplateId(result.erkanntes_template)
    setVorschau(result)
    setAuswahl(new Set(result.transaktionen.filter(t => !t.ist_duplikat).map(t => t.dedupe_hash)))
    setGruppenKonto(Object.fromEntries(
      (result.konten ?? [])
        .filter(g => g.konto_id != null && !g.privat)
        .map(g => [g.quell_konto, g.konto_id as number]),
    ))
    setGruppenSpeichern({})
    // Als Privatkonto erkannte Herkunftskonten stehen automatisch auf „Privat – nicht übernehmen"
    setGruppenUeberspringen(Object.fromEntries(
      (result.konten ?? []).filter(g => g.privat).map(g => [g.quell_konto, true]),
    ))

    const emailIds = result.email_konto_ids
    if (result.konto_iban && result.erkanntes_konto_id) {
      const konto = geschaeftskonten.find(k => k.id === result.erkanntes_konto_id)
      setAnalyseStatus({
        art: 'iban_match',
        iban: result.konto_iban,
        kontoId: result.erkanntes_konto_id,
        kontoName: konto?.name ?? `Konto #${result.erkanntes_konto_id}`,
      })
    } else if (result.konto_iban && !result.erkanntes_konto_id) {
      setAnalyseStatus({ art: 'iban_kein_konto', iban: result.konto_iban })
    } else if (result.erkannte_email && emailIds.length > 1 && !result.erkanntes_konto_id) {
      setManuellKontoId(0)
      setAnalyseStatus({ art: 'email_auswahl', email: result.erkannte_email, kontoIds: emailIds })
    } else if (result.erkanntes_konto_id && result.erkannte_email) {
      const konto = geschaeftskonten.find(k => k.id === result.erkanntes_konto_id)
      setAnalyseStatus({
        art: 'email_match',
        email: result.erkannte_email,
        kontoId: result.erkanntes_konto_id,
        kontoName: konto?.name ?? `Konto #${result.erkanntes_konto_id}`,
      })
    } else {
      setManuellKontoId(prev => prev || geschaeftskonten[0]?.id || 0)
      setAnalyseStatus({ art: 'kein_iban' })
    }
  }, [geschaeftskonten])

  async function analysiere() {
    if (!datei) return
    setFehler(null)
    setFreieKontoauswahl(false)
    setAnalyseStatus({ art: 'laden' })
    try {
      uebernehmeVorschau(await vorschauBankImport(datei, undefined, templateId || undefined))
    } catch (e: unknown) {
      setFehler((e as Error).message)
      setAnalyseStatus({ art: 'idle' })
    }
  }

  // Desktop-App: Tauri fängt Drops nativ ab (unter Windows kommt kein HTML5-Drop an) und liefert
  // nur Pfade. Tauri liest die Datei, danach Upload wie bei einer ausgewählten Datei
  // (Security-Audit F5: das Backend nimmt keine Pfade an).
  useEffect(() => {
    if (!isTauri() || schritt !== 1) return
    let unlisten: (() => void) | undefined
    listen<{ paths: string[] } | string[]>('tauri://drag-drop', async (event) => {
      const payload = event.payload
      const paths = Array.isArray(payload) ? payload : (payload?.paths ?? [])
      const erlaubte = (Array.isArray(paths) ? paths : [])
        .filter((p: string) => /\.(csv|txt|xml|zip|xlsx)$/i.test(p))
      if (erlaubte.length === 0) return
      neueDateiZuruecksetzen()
      try {
        const f = await leseGedroppteDatei(erlaubte[0])
        setDatei(f)
        // bewusst undefined statt templateId: Neue Datei immer automatisch erkennen
        // (liest templateId nicht → kein Stale-Closure-Problem, kein Eintrag im Dep-Array nötig)
        uebernehmeVorschau(await vorschauBankImport(f, undefined, undefined))
      } catch (e: unknown) {
        setFehler((e as Error).message)
      }
    }).then((fn) => { unlisten = fn })
    return () => { unlisten?.() }
  }, [schritt, uebernehmeVorschau])

  function handleDrop(e: React.DragEvent) {
    e.preventDefault()
    const f = e.dataTransfer.files[0]
    if (f) {
      setDatei(f)
      neueDateiZuruecksetzen()
    }
  }

  // Bei manueller Kontoauswahl: Vorschau mit konto_id neu laden (Duplikat-Check)
  async function ladeVorschauMitKonto(kontoId: number) {
    if (!datei) return
    setFehler(null)
    try {
      const result = await vorschauBankImport(datei, kontoId, templateId || undefined)
      setVorschau(result)
      setAuswahl(new Set(result.transaktionen.filter(t => !t.ist_duplikat).map(t => t.dedupe_hash)))
    } catch (e: unknown) {
      setFehler((e as Error).message)
    }
  }

  // Zustand zurücksetzen, wenn eine neue Datei ins Spiel kommt (Template wieder auf Automatik)
  function neueDateiZuruecksetzen() {
    setFehler(null)
    setFreieKontoauswahl(false)
    setAnalyseStatus({ art: 'idle' })
    setVorschau(null)
    setGruppenKonto({})
    setGruppenSpeichern({})
    setGruppenUeberspringen({})
    setTemplateId('')
  }

  // Manuell gewähltes Konto übernehmen und Vorschau neu laden (0 = noch nichts gewählt)
  function waehleKonto(id: number) {
    setManuellKontoId(id)
    if (id) ladeVorschauMitKonto(id)
  }

  // Bei mehreren E-Mail-Treffern ohne Übersteuerung: nur die Kandidaten zur Auswahl
  const sichtbareKonten =
    analyseStatus.art === 'email_auswahl' && !freieKontoauswahl
      ? geschaeftskonten.filter(k => k.id != null && analyseStatus.kontoIds.includes(k.id))
      : geschaeftskonten

  const gruppen = vorschau?.konten ?? []
  const istMultiKonto = gruppen.length > 1
  const offeneGruppen = gruppen.filter(g => !gruppenUeberspringen[g.quell_konto] && !gruppenKonto[g.quell_konto])
  const uebersprungeneGruppen = gruppen.filter(g => gruppenUeberspringen[g.quell_konto])

  // Kann IBAN/E-Mail/Konto-ID am gewählten Konto hinterlegt werden? (neu | schon | konflikt)
  function speicherStatus(g: BankKontenGruppe): 'neu' | 'schon' | 'konflikt' | null {
    const konto = geschaeftskonten.find(k => k.id === gruppenKonto[g.quell_konto])
    if (!konto) return null
    const norm = (s: string) => s.replace(/\s/g, '').toUpperCase()
    if (g.art !== 'iban') {
      // Kennung ist eine Liste (Komma/Semikolon): ein bereits enthaltener Wert gilt als hinterlegt
      const teile = (konto.kennung ?? '').split(/[,;]/).map(t => t.trim()).filter(Boolean)
      return teile.some(t => norm(t) === norm(g.quell_konto)) ? 'schon' : 'neu'
    }
    if (!konto.iban) return 'neu'
    return norm(konto.iban) === norm(g.quell_konto) ? 'schon' : 'konflikt'
  }

  const zuordnungenSpeichern = gruppen
    .filter(g => !gruppenUeberspringen[g.quell_konto] && speicherStatus(g) === 'neu' && gruppenSpeichern[g.quell_konto] !== false)
    .map(g => ({ quell_konto: g.quell_konto, konto_id: gruppenKonto[g.quell_konto] }))

  const txAuswahl = (vorschau?.transaktionen.filter(t => auswahl.has(t.dedupe_hash)) ?? [])
    .filter(t => !(istMultiKonto && t.quell_konto && gruppenUeberspringen[t.quell_konto]))
    .map(t => istMultiKonto && t.quell_konto
      ? { ...t, konto_id: gruppenKonto[t.quell_konto] ?? null }
      : t)
  const txDuplikate = vorschau?.transaktionen.filter(t => t.ist_duplikat).length ?? 0

  const autoBuchenMut = useMutation({
    mutationFn: (p: { kontoId: number; importId?: number }) => autoBuchen(p.kontoId, p.importId),
  })

  const importMut = useMutation({
    mutationFn: () =>
      importiereBankTransaktionen({
        konto_id: aktuellesKontoId ?? undefined,
        template_id: templateId,
        dateiname: datei?.name ?? 'import.csv',
        transaktionen: txAuswahl,
        zuordnungen_speichern: istMultiKonto ? zuordnungenSpeichern : [],
      }),
    onSuccess: (res) => {
      setSchritt(3)
      for (const k of res.konten ?? []) {
        autoBuchenMut.mutate({ kontoId: k.konto_id, importId: k.import_id })
      }
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const toggleAuswahl = (hash: string) => {
    setAuswahl(prev => {
      const next = new Set(prev)
      if (next.has(hash)) next.delete(hash)
      else next.add(hash)
      return next
    })
  }

  const navigate = useNavigate()

  const hintergrund = useHintergrundSchliessen(onClose)  // Issue #688
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40" {...hintergrund}>
      <div className="bg-white dark:bg-slate-800 rounded-2xl shadow-2xl w-full max-w-3xl max-h-[90vh] flex flex-col">

        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-700">
          <div className="flex items-center gap-3">
            <h2 className="text-lg font-semibold text-slate-800 dark:text-slate-100">CSV-/Excel-Import</h2>
            <div className="flex gap-1">
              {([1, 2, 3] as Schritt[]).map(s => (
                <div key={s} className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold border-2 transition-colors ${
                  schritt > s ? 'bg-green-500 border-green-500 text-white' :
                  schritt === s ? 'border-blue-500 text-blue-600 dark:text-blue-400' :
                  'border-slate-200 dark:border-slate-600 text-slate-400'
                }`}>{schritt > s ? '✓' : s}</div>
              ))}
            </div>
          </div>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 text-xl leading-none">×</button>
        </div>

        {/* Inhalt */}
        <div className="flex-1 overflow-y-auto px-6 py-5">

          {fehler && (
            <div className="mb-4 p-3 bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg text-sm text-red-700 dark:text-red-300">
              {fehler}
            </div>
          )}

          {/* ─── Schritt 1: Datei + Analyse ─── */}
          {schritt === 1 && (
            <div className="space-y-4">

              {/* Datei-Upload */}
              <div
                onDrop={handleDrop}
                onDragOver={(e) => e.preventDefault()}
                onClick={() => inputRef.current?.click()}
                className={`border-2 border-dashed rounded-xl p-8 text-center cursor-pointer transition-colors ${
                  datei
                    ? 'border-blue-400 bg-blue-50/50 dark:bg-blue-900/10'
                    : 'border-slate-300 dark:border-slate-600 hover:border-blue-400'
                }`}
              >
                {datei ? (
                  <div className="space-y-1">
                    <p className="text-sm font-medium text-slate-700 dark:text-slate-200">📄 {datei.name}</p>
                    <p className="text-xs text-slate-400 dark:text-slate-500">Klicken oder Datei ablegen zum Wechseln</p>
                  </div>
                ) : (
                  <p className="text-sm text-slate-500 dark:text-slate-400">CSV-, Excel-, XML- oder ZIP-Datei hier ablegen oder klicken</p>
                )}
                <input
                  ref={inputRef}
                  type="file" accept=".csv,.txt,.xml,.zip,.xlsx" className="hidden"
                  onChange={e => {
                    setDatei(e.target.files?.[0] ?? null)
                    neueDateiZuruecksetzen()
                  }}
                />
              </div>

              {/* Template (immer sichtbar, klein) */}
              <div>
                <label className="block text-xs text-slate-500 dark:text-slate-400 mb-1">Template</label>
                <select
                  value={templateId}
                  onChange={e => setTemplateId(e.target.value)}
                  className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-slate-700 text-slate-800 dark:text-slate-100"
                >
                  <option value="">– automatisch erkennen –</option>
                  {templates.map(t => (
                    <option key={t.id} value={t.id}>{t.name} ({t.bank})</option>
                  ))}
                </select>
              </div>

              {/* Analyse-Ergebnis */}
              {!istMultiKonto && analyseStatus.art === 'iban_match' && (
                <div className="flex items-start gap-3 p-3 bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 rounded-xl">
                  <span className="text-green-500 text-lg leading-none mt-0.5">✓</span>
                  <div className="flex-1">
                    <p className="text-sm font-medium text-green-800 dark:text-green-200">
                      Konto erkannt: {analyseStatus.kontoName}
                    </p>
                    <p className="text-xs text-green-600 dark:text-green-400 mt-0.5">
                      {ibanFmt(analyseStatus.iban)} · {vorschau?.transaktionen.length} Transaktionen
                      {txDuplikate > 0 && ` · ${txDuplikate} bereits importiert`}
                    </p>
                  </div>
                </div>
              )}

              {!istMultiKonto && analyseStatus.art === 'iban_kein_konto' && (
                <div className="p-4 bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 rounded-xl space-y-3">
                  <div className="flex items-start gap-2">
                    <span className="text-amber-500 text-lg leading-none mt-0.5">⚠</span>
                    <div>
                      <p className="text-sm font-medium text-amber-800 dark:text-amber-200">
                        Konto nicht konfiguriert
                      </p>
                      <p className="text-xs text-amber-700 dark:text-amber-300 mt-0.5">
                        <span className="font-mono">{ibanFmt(analyseStatus.iban)}</span> ist in RechnungsFee nicht konfiguriert.
                        Möchtest du das Konto anlegen?
                      </p>
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <button
                      onClick={() => { navigate(`/konten?iban=${encodeURIComponent(analyseStatus.iban)}`); onClose() }}
                      className="flex-1 px-3 py-2 text-sm font-medium bg-amber-600 text-white rounded-lg hover:bg-amber-700 transition-colors"
                    >
                      Ja, Konto anlegen
                    </button>
                    <button
                      onClick={onClose}
                      className="flex-1 px-3 py-2 text-sm border border-amber-300 dark:border-amber-700 text-amber-700 dark:text-amber-300 rounded-lg hover:bg-amber-50 dark:hover:bg-amber-900/30 transition-colors"
                    >
                      Abbrechen
                    </button>
                  </div>
                </div>
              )}

              {!istMultiKonto && analyseStatus.art === 'email_match' && (
                <div className="space-y-2">
                  <div className="flex items-start gap-2 p-3 bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 rounded-xl">
                    <span className="text-green-500 text-base leading-none mt-0.5">✓</span>
                    <div className="flex-1">
                      <p className="text-xs text-green-700 dark:text-green-300">
                        Konto „{analyseStatus.kontoName}“ über {analyseStatus.email} erkannt.
                      </p>
                      {!freieKontoauswahl && (
                        <button
                          type="button"
                          onClick={() => {
                            setManuellKontoId(analyseStatus.kontoId)
                            setFreieKontoauswahl(true)
                          }}
                          className="mt-1 text-xs font-medium text-green-700 dark:text-green-300 underline hover:no-underline"
                        >
                          Anderes Konto wählen
                        </button>
                      )}
                    </div>
                  </div>
                  {freieKontoauswahl && (
                    <KontoSelect konten={geschaeftskonten} value={manuellKontoId} onWahl={waehleKonto} />
                  )}
                </div>
              )}

              {istMultiKonto && (
                <div className="space-y-2">
                  <div className="flex items-start gap-2 p-3 bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-xl">
                    <span className="text-blue-500 text-base leading-none mt-0.5">ℹ</span>
                    <p className="text-xs text-blue-700 dark:text-blue-300">
                      Die Datei enthält Buchungen von {gruppen.length} Konten. Ordne jedem Herkunftskonto das passende Konto zu.
                    </p>
                  </div>
                  {gruppen.map(g => {
                    const status = speicherStatus(g)
                    const artText = g.art === 'iban' ? 'IBAN' : g.art === 'email' ? 'E-Mail' : 'Konto-ID'
                    const kennungText = g.art === 'iban' ? ibanFmt(g.quell_konto) : g.quell_konto
                    const automatisch = g.konto_id != null && gruppenKonto[g.quell_konto] === g.konto_id
                    return (
                      <div key={g.quell_konto} className="p-3 rounded-xl border border-slate-200 dark:border-slate-700 space-y-2">
                        <div className="flex items-start justify-between gap-3">
                          <div className="min-w-0">
                            <p className="text-sm font-medium text-slate-700 dark:text-slate-200 truncate">
                              {g.quell_konto_name ?? g.quell_konto}
                            </p>
                            <p className="text-xs text-slate-500 dark:text-slate-400 truncate">
                              {artText}: <span className="font-mono">{kennungText}</span> · {g.anzahl} Buchungen
                            </p>
                          </div>
                          {g.privat && g.erkannt_ueber && gruppenUeberspringen[g.quell_konto] && (
                            <span className="shrink-0 text-[11px] px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-700 text-slate-600 dark:text-slate-300">
                              Privatkonto „{g.konto_name}“ · erkannt über {g.erkannt_ueber === 'iban' ? 'IBAN' : g.erkannt_ueber === 'kennung' ? 'Kennung' : 'Name'}
                            </span>
                          )}
                          {automatisch && g.erkannt_ueber && (
                            <span className="shrink-0 text-[11px] px-2 py-0.5 rounded-full bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-300">
                              erkannt über {g.erkannt_ueber === 'iban' ? 'IBAN' : g.erkannt_ueber === 'kennung' ? 'Kennung' : 'Name'}
                            </span>
                          )}
                        </div>
                        <select
                          aria-label={`Konto für ${g.quell_konto_name ?? g.quell_konto}`}
                          value={gruppenUeberspringen[g.quell_konto] ? 'skip' : (gruppenKonto[g.quell_konto] ?? '')}
                          onChange={e => {
                            const wert = e.target.value
                            if (wert === 'neu') {
                              setNeuesKontoFuer(g)
                              return
                            }
                            setGruppenUeberspringen(prev => ({ ...prev, [g.quell_konto]: wert === 'skip' }))
                            setGruppenKonto(prev => {
                              const next = { ...prev }
                              if (wert === 'skip' || wert === '') delete next[g.quell_konto]
                              else next[g.quell_konto] = Number(wert)
                              return next
                            })
                          }}
                          className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-slate-700 text-slate-800 dark:text-slate-100"
                        >
                          <option value="">– Konto wählen –</option>
                          <option value="skip">– Privat – nicht übernehmen –</option>
                          <option value="neu">＋ Fehlendes Konto anlegen …</option>
                          {geschaeftskonten.map(k => (
                            <option key={k.id} value={k.id}>
                              {k.name} ({k.anbieter}){k.iban ? ` · ${ibanFmt(k.iban)}` : k.kennung ? ` · ${k.kennung}` : ''}
                            </option>
                          ))}
                        </select>
                        {gruppenUeberspringen[g.quell_konto] && (
                          <p className="text-xs text-slate-500 dark:text-slate-400">
                            {g.anzahl} Buchungen werden nicht importiert.
                          </p>
                        )}
                        {status === 'neu' && (
                          <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
                            <input
                              type="checkbox"
                              className="h-3 w-3"
                              checked={gruppenSpeichern[g.quell_konto] !== false}
                              onChange={e => setGruppenSpeichern(prev => ({ ...prev, [g.quell_konto]: e.target.checked }))}
                            />
                            {g.art === 'iban' ? 'IBAN am Konto hinterlegen' : 'Kennung am Konto ergänzen'} (nächster Import erkennt das Konto automatisch)
                          </label>
                        )}
                        {status === 'konflikt' && (
                          <p className="text-xs text-amber-700 dark:text-amber-300">
                            Am gewählten Konto ist bereits eine andere IBAN hinterlegt – die Zuordnung gilt nur für diesen Import.
                          </p>
                        )}
                      </div>
                    )
                  })}
                  {vorschau && (
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      {txAuswahl.length} Transaktionen
                      {uebersprungeneGruppen.length > 0 && ` · ${uebersprungeneGruppen.length} Herkunftskonten nicht übernommen`}
                      {txDuplikate > 0 && ` · ${txDuplikate} bereits importiert`}
                    </p>
                  )}
                </div>
              )}

              {!istMultiKonto && (analyseStatus.art === 'email_auswahl' || analyseStatus.art === 'kein_iban') && (
                <div className="space-y-2">
                  <div className={`flex items-start gap-2 p-3 rounded-xl border ${
                    analyseStatus.art === 'kein_iban'
                      ? 'bg-blue-50 dark:bg-blue-900/20 border-blue-200 dark:border-blue-800'
                      : 'bg-green-50 dark:bg-green-900/20 border-green-200 dark:border-green-800'
                  }`}>
                    <span className={`text-base leading-none mt-0.5 ${analyseStatus.art === 'kein_iban' ? 'text-blue-500' : 'text-green-500'}`}>
                      {analyseStatus.art === 'kein_iban' ? 'ℹ' : '✓'}
                    </span>
                    <p className={`text-xs ${
                      analyseStatus.art === 'kein_iban'
                        ? 'text-blue-700 dark:text-blue-300'
                        : 'text-green-700 dark:text-green-300'
                    }`}>
                      {analyseStatus.art === 'kein_iban' && 'Kein Konto in der CSV erkannt. Bitte manuell auswählen.'}
                      {analyseStatus.art === 'email_auswahl' && `${analyseStatus.email} passt zu mehreren Konten. Bitte wähle das passende.`}
                    </p>
                  </div>
                  {analyseStatus.art === 'email_auswahl' && !freieKontoauswahl && (
                    <button
                      type="button"
                      onClick={() => setFreieKontoauswahl(true)}
                      className="text-xs font-medium text-green-700 dark:text-green-300 underline hover:no-underline"
                    >
                      Anderes Konto wählen
                    </button>
                  )}
                  <KontoSelect
                    konten={sichtbareKonten}
                    value={manuellKontoId}
                    mitLeerOption={analyseStatus.art === 'email_auswahl'}
                    onWahl={waehleKonto}
                  />
                  {vorschau && (
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      {vorschau.transaktionen.length} Transaktionen
                      {txDuplikate > 0 && ` · ${txDuplikate} bereits importiert`}
                    </p>
                  )}
                </div>
              )}

            </div>
          )}

          {/* ─── Schritt 2: Vorschau ─── */}
          {schritt === 2 && vorschau && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Template: <span className="font-medium text-slate-700 dark:text-slate-200">{vorschau.template_name}</span>
                  {' · '}{txAuswahl.length} von {vorschau.transaktionen.length} ausgewählt
                  {txDuplikate > 0 && <span className="text-amber-600 dark:text-amber-400"> · {txDuplikate} Duplikat{txDuplikate > 1 ? 'e' : ''}</span>}
                </p>
                <div className="flex gap-2">
                  <button
                    onClick={() => setAuswahl(new Set(vorschau.transaktionen.filter(t => !t.ist_duplikat).map(t => t.dedupe_hash)))}
                    className="text-xs text-blue-600 dark:text-blue-400 hover:underline"
                  >Alle</button>
                  <span className="text-slate-300 dark:text-slate-600">|</span>
                  <button onClick={() => setAuswahl(new Set())} className="text-xs text-blue-600 dark:text-blue-400 hover:underline">Keine</button>
                </div>
              </div>

              <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-700">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="bg-slate-50 dark:bg-slate-700/50 text-slate-500 dark:text-slate-400">
                      <th className="px-3 py-2 text-left w-8">
                        <input type="checkbox" className="h-3 w-3"
                          checked={auswahl.size === vorschau.transaktionen.filter(t => !t.ist_duplikat).length && auswahl.size > 0}
                          onChange={e => e.target.checked
                            ? setAuswahl(new Set(vorschau.transaktionen.filter(t => !t.ist_duplikat).map(t => t.dedupe_hash)))
                            : setAuswahl(new Set())} />
                      </th>
                      <th className="px-3 py-2 text-left">Datum</th>
                      <th className="px-3 py-2 text-right">Betrag</th>
                      <th className="px-3 py-2 text-left">Partner</th>
                      <th className="px-3 py-2 text-left">Verwendungszweck</th>
                    </tr>
                  </thead>
                  <tbody>
                    {vorschau.transaktionen.slice(0, VORSCHAU_MAX_ZEILEN).map(tx => (
                      <tr key={tx.dedupe_hash}
                        className={`border-t border-slate-100 dark:border-slate-700/50 ${
                          tx.ist_duplikat ? 'opacity-40' : 'hover:bg-slate-50 dark:hover:bg-slate-700/30'
                        }`}
                      >
                        <td className="px-3 py-1.5">
                          {tx.ist_duplikat
                            ? <span className="text-amber-500">↩</span>
                            : <input type="checkbox" className="h-3 w-3"
                                checked={auswahl.has(tx.dedupe_hash)}
                                onChange={() => toggleAuswahl(tx.dedupe_hash)} />
                          }
                        </td>
                        <td className="px-3 py-1.5 whitespace-nowrap text-slate-600 dark:text-slate-300">{datumFmt(tx.datum)}</td>
                        <td className={`px-3 py-1.5 text-right font-mono font-medium whitespace-nowrap ${
                          parseFloat(tx.betrag) >= 0 ? 'text-green-600 dark:text-green-400' : 'text-red-600 dark:text-red-400'
                        }`}>{euroFmt(tx.betrag)}</td>
                        <td className="px-3 py-1.5 text-slate-700 dark:text-slate-200 max-w-[180px] truncate">{tx.partner_name ?? '–'}</td>
                        <td className="px-3 py-1.5 text-slate-500 dark:text-slate-400 max-w-[200px] truncate">{tx.verwendungszweck ?? '–'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {vorschau.transaktionen.length > VORSCHAU_MAX_ZEILEN && (
                <p className="text-xs text-slate-400 dark:text-slate-500 text-center">
                  Zeige die ersten {VORSCHAU_MAX_ZEILEN} von {vorschau.transaktionen.length} Zeilen – die restlichen {vorschau.transaktionen.length - VORSCHAU_MAX_ZEILEN} werden beim Import ebenfalls berücksichtigt.
                </p>
              )}
            </div>
          )}

          {/* ─── Schritt 3: Ergebnis ─── */}
          {schritt === 3 && importMut.data && (
            <div className="space-y-4 py-2">
              <div className="text-center space-y-2">
                <div className="text-4xl">{autoBuchenMut.isPending ? '⏳' : '✅'}</div>
                <h3 className="text-lg font-semibold text-slate-800 dark:text-slate-100">
                  {autoBuchenMut.isPending ? 'Gleiche ab…' : 'Import abgeschlossen'}
                </h3>
                <p className="text-sm text-slate-500 dark:text-slate-400">
                  {importMut.data.erfolg} importiert · {importMut.data.duplikate} Duplikate
                  {importMut.data.fehler > 0 && ` · ${importMut.data.fehler} Fehler`}
                </p>
                {(importMut.data.konten?.length ?? 0) > 1 && (
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Auf {importMut.data.konten.length} Konten verteilt
                  </p>
                )}
                {(importMut.data.nicht_gespeichert?.length ?? 0) > 0 && (
                  <p className="text-xs text-amber-700 dark:text-amber-300">
                    Nicht am Konto hinterlegt (anderer Wert vorhanden): {importMut.data.nicht_gespeichert.join(', ')}
                  </p>
                )}
              </div>

              {autoBuchenMut.isPending && (
                <p className="text-sm text-slate-400 dark:text-slate-500 text-center animate-pulse">
                  Transaktionen werden automatisch abgeglichen…
                </p>
              )}

              {autoBuchenMut.data && (
                <div className="grid grid-cols-2 gap-3">
                  <div className="bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 rounded-xl p-4 text-center">
                    <div className="text-2xl font-bold text-green-600 dark:text-green-400">{autoBuchenMut.data.gebucht}</div>
                    <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">Automatisch gebucht</div>
                  </div>
                  <div className={`rounded-xl p-4 text-center border ${
                    autoBuchenMut.data.offen > 0
                      ? 'bg-amber-50 dark:bg-amber-900/20 border-amber-200 dark:border-amber-800'
                      : 'bg-slate-50 dark:bg-slate-700/50 border-slate-200 dark:border-slate-700'
                  }`}>
                    <div className={`text-2xl font-bold ${autoBuchenMut.data.offen > 0 ? 'text-amber-600 dark:text-amber-400' : 'text-slate-400'}`}>
                      {autoBuchenMut.data.offen}
                    </div>
                    <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">Zuordnung nötig</div>
                  </div>
                  {autoBuchenMut.data.forderungen > 0 && (
                    <div className="col-span-2 bg-orange-50 dark:bg-orange-900/20 border border-orange-200 dark:border-orange-800 rounded-xl p-3 text-center">
                      <p className="text-xs text-orange-700 dark:text-orange-300">
                        {autoBuchenMut.data.forderungen} Lieferantenguthaben angelegt – im Dashboard sichtbar
                      </p>
                    </div>
                  )}
                  {autoBuchenMut.data.hinweis && (
                    <div className="col-span-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-xl p-3">
                      <p className="text-xs text-amber-800 dark:text-amber-300">
                        ⚠️ {autoBuchenMut.data.hinweis}
                      </p>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between px-6 py-4 border-t border-slate-200 dark:border-slate-700">

          {schritt === 1 && (
            <>
              <button onClick={onClose} className="text-sm text-slate-500 dark:text-slate-400 hover:text-slate-700 dark:hover:text-slate-200">
                Abbrechen
              </button>
              <div className="flex gap-2">
                {analyseStatus.art === 'idle' || analyseStatus.art === 'laden' ? (
                  <button
                    disabled={!datei || analyseStatus.art === 'laden'}
                    onClick={analysiere}
                    className="px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-40"
                  >
                    {analyseStatus.art === 'laden' ? 'Analysiere…' : 'Analysieren'}
                  </button>
                ) : istMultiKonto || analyseStatus.art === 'iban_match' || analyseStatus.art === 'kein_iban' || analyseStatus.art === 'email_match' || analyseStatus.art === 'email_auswahl' ? (
                  <button
                    disabled={istMultiKonto ? offeneGruppen.length > 0 : !aktuellesKontoId}
                    onClick={() => setSchritt(2)}
                    className="px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-40"
                  >
                    Zur Vorschau →
                  </button>
                ) : null}
              </div>
            </>
          )}

          {schritt === 2 && (
            <>
              <button onClick={() => setSchritt(1)} className="text-sm text-slate-500 dark:text-slate-400 hover:text-slate-700 dark:hover:text-slate-200">
                ← Zurück
              </button>
              <button
                disabled={txAuswahl.length === 0 || importMut.isPending || offeneGruppen.length > 0}
                onClick={() => importMut.mutate()}
                className="px-4 py-2 text-sm bg-green-600 text-white rounded-lg hover:bg-green-700 disabled:opacity-40"
              >
                {importMut.isPending ? 'Importiere…' : `${txAuswahl.length} Transaktionen importieren`}
              </button>
            </>
          )}

          {schritt === 3 && (
            <button
              onClick={() => onErfolg(importMut.data?.konten?.[0]?.konto_id ?? aktuellesKontoId!)}
              className="ml-auto px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700"
            >
              {autoBuchenMut.isPending ? 'Zur Transaktionsliste (läuft noch…)' : 'Zur Transaktionsliste'}
            </button>
          )}
        </div>

        {/* Konto anlegen liegt über dem Import-Dialog; nach dem Speichern ist die Gruppe zugeordnet */}
        {neuesKontoFuer && (
          <KontoModal
            konto={null}
            zIndex="z-[60]"
            initialIban={neuesKontoFuer.art === 'iban' ? neuesKontoFuer.quell_konto : undefined}
            initialKennung={neuesKontoFuer.art === 'iban' ? undefined : neuesKontoFuer.quell_konto}
            initialName={neuesKontoFuer.quell_konto_name ?? ''}
            onGespeichert={konto => setGruppenKonto(prev => ({ ...prev, [neuesKontoFuer.quell_konto]: konto.id! }))}
            onClose={() => setNeuesKontoFuer(null)}
          />
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Transaktionsliste
// ---------------------------------------------------------------------------

function KlassifizierungBadge({ tx }: { tx: BankTransaktion }) {
  if (tx.ignoriert)          return <span className="text-xs bg-slate-100 dark:bg-slate-700 text-slate-400 dark:text-slate-500 rounded px-1.5 py-0.5 line-through">Ignoriert</span>
  if (tx.ist_privatentnahme) return <span className="text-xs bg-amber-100 dark:bg-amber-900/40 text-amber-700 dark:text-amber-300 rounded px-1.5 py-0.5">Privatentnahme</span>
  if (tx.ist_einlage)        return <span className="text-xs bg-purple-100 dark:bg-purple-900/40 text-purple-700 dark:text-purple-300 rounded px-1.5 py-0.5">Einlage</span>
  if (!tx.ist_geschaeftlich) return <span className="text-xs bg-slate-100 dark:bg-slate-700 text-slate-600 dark:text-slate-400 rounded px-1.5 py-0.5">Privat</span>
  return <span className="text-xs bg-green-100 dark:bg-green-900/40 text-green-700 dark:text-green-300 rounded px-1.5 py-0.5">Geschäftlich</span>
}

interface KlassifizierungAktionenProps {
  tx: BankTransaktion
  onSetzen: (tx: BankTransaktion, patch: { ist_geschaeftlich: boolean; ignoriert: boolean }) => void
  onUmbuchung: (tx: BankTransaktion) => void
  onUmbuchungRueckgaengig: (tx: BankTransaktion) => void
  onNotiz: (tx: BankTransaktion) => void
  pending: boolean
}

function KlassifizierungAktionen({ tx, onSetzen, onUmbuchung, onUmbuchungRueckgaengig, onNotiz, pending }: KlassifizierungAktionenProps) {
  const notizKnopf = (
    <button
      onClick={() => onNotiz(tx)}
      disabled={pending}
      title="Freie Notiz zu diesem Posten"
      className="text-[11px] text-slate-500 dark:text-slate-400 hover:underline disabled:opacity-40"
    >
      Notiz
    </button>
  )

  if (tx.journal_id || tx.ist_privatentnahme || tx.ist_einlage || tx.ist_rueckerstattung) {
    return (
      <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 mt-1">
        {tx.journal_id && tx.ist_umbuchung && (
          <button
            onClick={() => {
              if (window.confirm('Umbuchung rückgängig machen? Dabei wird eine Stornobuchung angelegt, auch für die Gegenseite. Das lässt sich nicht zurücknehmen.')) {
                onUmbuchungRueckgaengig(tx)
              }
            }}
            disabled={pending}
            className="text-[11px] text-amber-700 dark:text-amber-400 hover:underline disabled:opacity-40"
          >
            Umbuchung rückgängig
          </button>
        )}
        {notizKnopf}
      </div>
    )
  }

  const umbuchungKnopf = (
    <button
      onClick={() => onUmbuchung(tx)}
      disabled={pending}
      title="Geld zwischen deinen eigenen Konten, z. B. aufs Rücklagenkonto, zu PayPal oder in die Kasse"
      className="text-[11px] text-blue-600 dark:text-blue-400 hover:underline disabled:opacity-40"
    >
      Umbuchung
    </button>
  )

  if (!tx.ist_geschaeftlich || tx.ignoriert) {
    return (
      <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 mt-1">
        <button
          onClick={() => onSetzen(tx, { ist_geschaeftlich: true, ignoriert: false })}
          disabled={pending}
          className="text-[11px] text-blue-600 dark:text-blue-400 hover:underline disabled:opacity-40"
        >
          Zurücksetzen
        </button>
        {/* Bisher wurden Umbuchungen ignoriert - so lassen sie sich nachträglich buchen */}
        {tx.ignoriert && umbuchungKnopf}
        {notizKnopf}
      </div>
    )
  }

  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 mt-1">
      <button
        onClick={() => onSetzen(tx, { ist_geschaeftlich: false, ignoriert: false })}
        disabled={pending}
        className="text-[11px] text-slate-500 dark:text-slate-400 hover:underline disabled:opacity-40"
      >
        Privat
      </button>
      {umbuchungKnopf}
      <button
        onClick={() => onSetzen(tx, { ist_geschaeftlich: true, ignoriert: true })}
        disabled={pending}
        className="text-[11px] text-slate-500 dark:text-slate-400 hover:underline disabled:opacity-40"
      >
        Ignorieren
      </button>
      {notizKnopf}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Umbuchung zwischen eigenen Konten (Geldtransit)
// ---------------------------------------------------------------------------

type UmbuchungWahl = { art: 'transaktion'; txId: number } | { art: 'kasse' } | { art: 'keine' }

function UmbuchungDialog({ tx, onBuchen, onClose, pending }: {
  tx: BankTransaktion
  onBuchen: (wahl: UmbuchungWahl) => void
  onClose: () => void
  pending: boolean
}) {
  const { data, isLoading } = useQuery({
    queryKey: ['umbuchung-vorschlag', tx.id],
    queryFn: () => getUmbuchungVorschlag(tx.id),
  })
  const [wahl, setWahl] = useState<UmbuchungWahl | null>(null)
  const gegenstuecke = data?.gegenstuecke ?? []
  // Vorauswahl: das passende Gegenstück, sonst nur diese Seite
  const aktiv: UmbuchungWahl = wahl ?? (gegenstuecke[0] ? { art: 'transaktion', txId: gegenstuecke[0].tx_id } : { art: 'keine' })
  const ab = parseFloat(tx.betrag) < 0
  const kasseReicht = ab || parseFloat(data?.kassenstand ?? '0') >= parseFloat(tx.betrag)
  const ist = (w: UmbuchungWahl) => aktiv.art === w.art && (w.art !== 'transaktion' || (aktiv.art === 'transaktion' && aktiv.txId === w.txId))
  const option = 'flex items-start gap-2 rounded-lg border px-3 py-2 text-sm cursor-pointer'
  const optionCls = (w: UmbuchungWahl) => `${option} ${ist(w) ? 'border-blue-400 bg-blue-50 dark:bg-blue-950/40' : 'border-slate-200 dark:border-slate-700'}`

  const hintergrund = useHintergrundSchliessen(onClose)  // Issue #688
  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-4 bg-black/40" {...hintergrund}>
      <div role="dialog" aria-modal="true" aria-labelledby="umbuchung-titel"
        className="bg-white dark:bg-slate-800 rounded-2xl shadow-2xl w-full max-w-lg px-6 py-5 space-y-4">
        <div>
          <h2 id="umbuchung-titel" className="text-base font-semibold text-slate-800 dark:text-slate-100">
            Umbuchung {ab ? 'von' : 'auf'} diesem Konto: {euroFmt(Math.abs(parseFloat(tx.betrag)))}
          </h2>
          <p className="text-sm text-slate-600 dark:text-slate-300 mt-1">
            Geld zwischen deinen eigenen Konten ist weder Einnahme noch Ausgabe. Beide Seiten werden auf
            „Geldtransit“ gebucht, damit die Konten im DATEV-Export zum Kontoauszug passen. Wo ist die Gegenseite?
          </p>
        </div>

        {isLoading ? (
          <p className="text-sm text-slate-400">Suche Gegenstück…</p>
        ) : (
          <fieldset className="space-y-2">
            <legend className="sr-only">Gegenseite der Umbuchung</legend>
            {gegenstuecke.map(g => (
              <label key={g.tx_id} className={optionCls({ art: 'transaktion', txId: g.tx_id })}>
                <input type="radio" name="umbuchung" className="mt-0.5"
                  checked={ist({ art: 'transaktion', txId: g.tx_id })}
                  onChange={() => setWahl({ art: 'transaktion', txId: g.tx_id })} />
                <span>
                  <strong>{g.konto_name}</strong>: {euroFmt(g.betrag)} am {datumFmt(g.datum)}
                  {(g.partner_name || g.verwendungszweck) && (
                    <span className="block text-xs text-slate-500 dark:text-slate-400">
                      {[g.partner_name, g.verwendungszweck].filter(Boolean).join(' / ')}
                    </span>
                  )}
                  <span className="block text-xs text-slate-500 dark:text-slate-400">Beide Seiten werden zusammen gebucht.</span>
                </span>
              </label>
            ))}
            <label className={`${optionCls({ art: 'kasse' })} ${kasseReicht ? '' : 'opacity-50 cursor-not-allowed'}`}>
              <input type="radio" name="umbuchung" className="mt-0.5" disabled={!kasseReicht}
                checked={ist({ art: 'kasse' })} onChange={() => setWahl({ art: 'kasse' })} />
              <span>
                {ab ? 'Abhebung in die Kasse' : 'Einzahlung aus der Kasse'}
                <span className="block text-xs text-slate-500 dark:text-slate-400">
                  {kasseReicht
                    ? `Die Gegenseite wird als Bar-${ab ? 'Einnahme' : 'Ausgabe'} im Journal gebucht.`
                    : `Der Kassenbestand (${euroFmt(data?.kassenstand ?? '0')}) reicht dafür nicht.`}
                </span>
              </span>
            </label>
            <label className={optionCls({ art: 'keine' })}>
              <input type="radio" name="umbuchung" className="mt-0.5"
                checked={ist({ art: 'keine' })} onChange={() => setWahl({ art: 'keine' })} />
              <span>
                Nur diese Seite buchen
                <span className="block text-xs text-slate-500 dark:text-slate-400">
                  Die Gegenseite buchst du später selbst, z. B. wenn das andere Konto noch nicht importiert ist.
                  Dort dann ebenfalls „Umbuchung“ wählen.
                </span>
              </span>
            </label>
          </fieldset>
        )}

        <div className="flex justify-end gap-2">
          <button onClick={onClose}
            className="px-4 py-2 text-sm text-slate-600 dark:text-slate-300 border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700">
            Abbrechen
          </button>
          <button onClick={() => onBuchen(aktiv)} disabled={isLoading || pending}
            className="px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-40 font-medium">
            {pending ? 'Buche…' : 'Als Umbuchung buchen'}
          </button>
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Abgleich-Dialog
// ---------------------------------------------------------------------------

interface AbgleichDialogProps {
  tx: BankTransaktion
  vorschlaege: BankAbgleichVorschlag[]
  onZuordnen: (rechnungId: number, restPrivat: boolean) => void
  onSammel: (rechnungIds: number[]) => void
  onOhneRechnung: () => void
  onClose: () => void
  buchePending: boolean
}

function AbgleichDialog({ tx, vorschlaege, onZuordnen, onSammel, onOhneRechnung, onClose, buchePending }: AbgleichDialogProps) {
  // Issue #502: Rest einer Abbuchung über den offenen Betrag hinaus – Guthaben oder privater Anteil.
  // State hier statt in VorschlagKarte, die bei jedem Rendern neu definiert wird.
  const [restPrivat, setRestPrivat] = useState<Record<number, boolean>>({})
  // Issue #686: Sammelzahlung – mehrere Rechnungen ankreuzen, Verteilung (inkl. Skonto) vom Server
  const [auswahl, setAuswahl] = useState<number[]>([])
  const sammelIds = [...auswahl].sort((a, b) => a - b)
  const { data: sammel, error: sammelFehler, isFetching: sammelLaedt } = useQuery({
    queryKey: ['sammel-vorschau', tx.id, sammelIds],
    queryFn: () => sammelVorschau(tx.id, sammelIds),
    enabled: sammelIds.length >= 2,
  })
  const umschalten = (id: number) => setAuswahl(a => a.includes(id) ? a.filter(x => x !== id) : [...a, id])
  const ausgewaehlt = vorschlaege.filter(v => auswahl.includes(v.rechnung_id))
  const offenSumme = ausgewaehlt.reduce((s, v) => s + Math.abs(parseFloat(v.restbetrag)), 0)
  const sammelMoeglich = vorschlaege.filter(v => v.sammel_moeglich !== false).length >= 2
  const hatScore3 = vorschlaege.some(v => v.score === 3)
  const guteMatches = vorschlaege.filter(v => hatScore3 ? v.score === 3 : v.score >= 2)
  const schwacheMatches = hatScore3 ? [] : vorschlaege.filter(v => v.score === 1)

  function Chip({ label, aktiv }: { label: string; aktiv: boolean }) {
    return (
      <span className={`text-[10px] rounded px-1.5 py-0.5 font-medium ${
        aktiv
          ? 'bg-green-100 dark:bg-green-900/40 text-green-700 dark:text-green-300'
          : 'bg-slate-100 dark:bg-slate-700 text-slate-400 dark:text-slate-500 line-through'
      }`}>{label}</span>
    )
  }

  function VorschlagKarte({ v }: { v: BankAbgleichVorschlag }) {
    const rest = Math.abs(parseFloat(tx.betrag)) - parseFloat(v.restbetrag)
    const zeigeRestWahl = parseFloat(tx.betrag) < 0 && v.typ === 'eingang' && v.dokument_typ !== 'Gutschrift' && rest > 0.02
    const privat = restPrivat[v.rechnung_id] ?? false
    return (
      <div className={`border rounded-xl p-3 space-y-2 ${auswahl.includes(v.rechnung_id)
        ? 'border-blue-400 dark:border-blue-500' : 'border-slate-200 dark:border-slate-600'}`}>
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-start gap-2">
            {sammelMoeglich && v.sammel_moeglich !== false && (
              <input type="checkbox" checked={auswahl.includes(v.rechnung_id)} onChange={() => umschalten(v.rechnung_id)}
                aria-label={`${v.rechnungsnummer} in Sammelzahlung aufnehmen`}
                className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600" />
            )}
            <div>
            <p className="text-sm font-semibold text-slate-800 dark:text-slate-100">{v.rechnungsnummer}</p>
            {v.externe_belegnr && (
              <p className="text-xs font-mono text-slate-400 dark:text-slate-500">Lief.-Nr. {v.externe_belegnr}</p>
            )}
            <p className="text-xs text-slate-500 dark:text-slate-400">{v.partner} · {datumFmt(v.datum)}</p>
            </div>
          </div>
          <div className="text-right shrink-0">
            <p className="text-sm font-mono font-bold text-slate-700 dark:text-slate-200">{euroFmt(v.restbetrag)} offen</p>
            <p className="text-[10px] text-slate-400 dark:text-slate-500">von {euroFmt(v.brutto_gesamt)}</p>
            {v.skonto_betrag && v.skonto_bis && (
              <p className="text-[10px] text-slate-500 dark:text-slate-400">mit Skonto bis {datumFmt(v.skonto_bis)}: {euroFmt(v.skonto_betrag)}</p>
            )}
          </div>
        </div>
        <div className="flex items-center gap-1.5 flex-wrap">
          <Chip label="Betrag" aktiv={v.betrag_match} />
          <Chip label="Rechnungsnr." aktiv={v.nummer_match} />
          <Chip label="Name" aktiv={v.name_match} />
        </div>
        {zeigeRestWahl && (
          <fieldset className="rounded-lg bg-slate-50 dark:bg-slate-700/40 px-3 py-2 space-y-1">
            <legend className="sr-only">Was ist der Rest von {euroFmt(rest)}?</legend>
            <p className="text-xs text-slate-600 dark:text-slate-300">
              Abgebucht wurden {euroFmt(rest)} mehr als offen. Der Rest ist …
            </p>
            <label className="flex items-center gap-2 text-xs text-slate-700 dark:text-slate-200">
              <input type="radio" name={`rest-${v.rechnung_id}`} checked={!privat}
                onChange={() => setRestPrivat(s => ({ ...s, [v.rechnung_id]: false }))} />
              Guthaben beim Lieferanten (Überzahlung, kommt zurück)
            </label>
            <label className="flex items-center gap-2 text-xs text-slate-700 dark:text-slate-200">
              <input type="radio" name={`rest-${v.rechnung_id}`} checked={privat}
                onChange={() => setRestPrivat(s => ({ ...s, [v.rechnung_id]: true }))} />
              privater Anteil (wird als Privatentnahme gebucht)
            </label>
          </fieldset>
        )}
        <button
          onClick={() => onZuordnen(v.rechnung_id, zeigeRestWahl && privat)}
          disabled={buchePending}
          className="w-full mt-1 px-3 py-1.5 text-xs bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-40 font-medium transition-colors"
        >
          {buchePending ? 'Buche…' : 'Als bezahlt markieren'}
        </button>
      </div>
    )
  }

  const hintergrund = useHintergrundSchliessen(onClose)  // Issue #688
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40" {...hintergrund}>
      <div className="bg-white dark:bg-slate-800 rounded-2xl shadow-2xl w-full max-w-lg max-h-[90vh] flex flex-col">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-700">
          <div>
            <h2 className="text-base font-semibold text-slate-800 dark:text-slate-100">Zahlungsabgleich</h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              {euroFmt(tx.betrag)} · {tx.partner_name ?? '–'}
            </p>
          </div>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 text-xl leading-none">×</button>
        </div>
        <div className="flex-1 overflow-y-auto px-6 py-4 space-y-4">
          {guteMatches.length === 1 && schwacheMatches.length === 0 && (
            <p className="text-xs text-blue-600 dark:text-blue-400 bg-blue-50 dark:bg-blue-900/30 rounded-lg px-3 py-2">
              1 eindeutiger Treffer gefunden – bitte bestätigen.
            </p>
          )}
          {guteMatches.length > 0 && (
            <div className="space-y-2">
              <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Treffer (≥ 2 Kriterien)</p>
              {guteMatches.map(v => <VorschlagKarte key={v.rechnung_id} v={v} />)}
            </div>
          )}
          {schwacheMatches.length > 0 && (
            <div className="space-y-2">
              <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Mögliche Treffer (1 Kriterium)</p>
              {schwacheMatches.map(v => <VorschlagKarte key={v.rechnung_id} v={v} />)}
            </div>
          )}
          {vorschlaege.length === 0 && (
            <p className="text-sm text-slate-500 dark:text-slate-400 text-center py-4">Keine passenden offenen Rechnungen gefunden.</p>
          )}
        </div>
        <div className="px-6 py-4 border-t border-slate-200 dark:border-slate-700 space-y-3">
          {sammelMoeglich && auswahl.length < 2 && (
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Bezahlt die Zahlung mehrere Rechnungen, kreuze sie an.
            </p>
          )}
          {auswahl.length >= 2 && (
            <div className="rounded-lg bg-blue-50 dark:bg-blue-900/30 px-3 py-2 space-y-1.5">
              <p className="text-xs text-slate-700 dark:text-slate-200">
                {auswahl.length} Rechnungen · {euroFmt(offenSumme)} offen · Zahlung {euroFmt(Math.abs(parseFloat(tx.betrag)))}
              </p>
              {sammel && <p className="text-xs text-slate-600 dark:text-slate-300">{sammel.text}</p>}
              {sammelFehler && <p className="text-xs text-red-600 dark:text-red-400">{(sammelFehler as Error).message}</p>}
              <button
                onClick={() => onSammel(sammelIds)}
                disabled={buchePending || sammelLaedt || !sammel}
                className="w-full px-3 py-1.5 text-xs bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-40 font-medium transition-colors"
              >
                {buchePending ? 'Buche…' : `${auswahl.length} Rechnungen als bezahlt markieren`}
              </button>
            </div>
          )}
          <button
            onClick={onOhneRechnung}
            disabled={buchePending}
            className="w-full py-2 text-sm text-slate-600 dark:text-slate-300 border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-40 transition-colors"
          >
            Ohne Rechnungsbezug buchen
          </button>
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Kategorie-Dialog (Issue #546): Eingangsrechnung ohne Kategorie – vor dem Kategorie-Stichtag
// finalisiert, die Kategorie wird wie im Dialog „Zahlung buchen“ erst beim Bezahlen gewählt
// ---------------------------------------------------------------------------

function KategorieWahlDialog({ onBuchen, onClose, pending }: {
  onBuchen: (kategorieId: number) => void
  onClose: () => void
  pending: boolean
}) {
  const [kategorieId, setKategorieId] = useState('')
  const { data: kategorien } = useQuery({ queryKey: ['kategorien', 'aktiv'], queryFn: () => getKategorien(true) })
  const aufwandKat = (kategorien ?? []).filter(k => k.kontenart === 'Aufwand')
  const anlageKat = (kategorien ?? []).filter(k => k.kontenart === 'Anlage')
  const hintergrund = useHintergrundSchliessen(onClose)  // Issue #688
  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-4 bg-black/40" {...hintergrund}>
      <div role="dialog" aria-modal="true" aria-labelledby="kat-wahl-titel"
        className="bg-white dark:bg-slate-800 rounded-2xl shadow-2xl w-full max-w-md px-6 py-5 space-y-4">
        <div>
          <h2 id="kat-wahl-titel" className="text-base font-semibold text-slate-800 dark:text-slate-100">Kategorie wählen</h2>
          <p className="text-sm text-slate-600 dark:text-slate-300 mt-1">
            Die Rechnung hat noch keine Kategorie. Wähle aus, worauf die Zahlung gebucht wird –
            die Kategorie wird auch an der Rechnung gespeichert.
          </p>
        </div>
        <select
          value={kategorieId}
          onChange={e => setKategorieId(e.target.value)}
          aria-label="Kategorie"
          className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
        >
          <option value="">— Kategorie wählen —</option>
          <optgroup label="Betriebsausgaben">
            {aufwandKat.map(k => <option key={k.id} value={String(k.id)}>{k.name}</option>)}
          </optgroup>
          {anlageKat.length > 0 && (
            <optgroup label="Investitionen">
              {anlageKat.map(k => <option key={k.id} value={String(k.id)}>{k.name}</option>)}
            </optgroup>
          )}
        </select>
        <div className="flex justify-end gap-2">
          <button onClick={onClose}
            className="px-4 py-2 text-sm text-slate-600 dark:text-slate-300 border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700">
            Abbrechen
          </button>
          <button onClick={() => onBuchen(Number(kategorieId))} disabled={!kategorieId || pending}
            className="px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-40 font-medium">
            {pending ? 'Buche…' : 'Buchen'}
          </button>
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Überzahlungs-Dialog (Ausgangsrechnung)
// ---------------------------------------------------------------------------

interface UeberzahlungDialogProps {
  rechnungId: number
  rechnungsnummer: string
  partner: string
  ueberzahlung: number
  onGutschrift: () => void
  onSpaeter: () => void
  onKeinHandlungsbedarf: () => void
}

function UeberzahlungDialog({ rechnungsnummer, partner, ueberzahlung, onGutschrift, onSpaeter, onKeinHandlungsbedarf }: UeberzahlungDialogProps) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40">
      <div className="bg-white dark:bg-slate-800 rounded-2xl shadow-2xl w-full max-w-md">
        <div className="px-6 py-5 space-y-4">
          <div className="flex items-start gap-3">
            <span className="text-2xl leading-none mt-0.5">⚠️</span>
            <div>
              <h2 className="text-base font-semibold text-slate-800 dark:text-slate-100">Überzahlung erkannt</h2>
              <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
                <span className="font-medium text-slate-700 dark:text-slate-200">{partner}</span> hat{' '}
                <span className="font-semibold text-amber-600 dark:text-amber-400">
                  {new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(ueberzahlung)}
                </span>{' '}
                mehr gezahlt als Rechnung {rechnungsnummer} ausweist.
              </p>
            </div>
          </div>
          <div className="space-y-2 pt-1">
            <button onClick={onGutschrift} className="w-full px-4 py-2.5 text-sm font-medium bg-blue-600 text-white rounded-xl hover:bg-blue-700 transition-colors text-left">
              Gutschrift erstellen
              <span className="block text-xs font-normal opacity-80 mt-0.5">Öffnet die Rechnung – Gutschrift-Button ist dort verfügbar</span>
            </button>
            <button onClick={onSpaeter} className="w-full px-4 py-2.5 text-sm font-medium border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 rounded-xl hover:bg-slate-50 dark:hover:bg-slate-700 transition-colors text-left">
              Später erinnern
              <span className="block text-xs font-normal text-slate-400 dark:text-slate-500 mt-0.5">Erscheint als offene Aufgabe im Dashboard</span>
            </button>
            <button onClick={onKeinHandlungsbedarf} className="w-full px-4 py-2.5 text-sm text-slate-500 dark:text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 transition-colors text-left">
              Kein Handlungsbedarf
              <span className="block text-xs text-slate-400 dark:text-slate-500 mt-0.5">Z.B. Trinkgeld – nicht mehr anzeigen</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Buchungs-Zelle
// ---------------------------------------------------------------------------

interface BuchungsCelleProps {
  tx: BankTransaktion
  ladendeTxId: number | null
  buchePending: boolean
  onBuchen: (tx: BankTransaktion) => void
}

function BuchungsCelle({ tx, ladendeTxId, buchePending, onBuchen }: BuchungsCelleProps) {
  if (tx.ist_rueckerstattung) {
    return <span className="text-xs bg-slate-100 dark:bg-slate-700 text-slate-500 dark:text-slate-400 rounded px-1.5 py-0.5">Rückerstattung</span>
  }

  if (tx.journal_id) {
    const info = tx.rechnung_info
    if (info) {
      const gleichBetrag = Math.abs(parseFloat(info.gebuchter_betrag) - parseFloat(info.brutto_gesamt)) < 0.02
      return (
        <div className="space-y-0.5">
          <div className="flex items-center gap-1.5">
            <span className="text-xs bg-green-100 dark:bg-green-900/40 text-green-700 dark:text-green-300 rounded px-1.5 py-0.5">Bezahlt</span>
            <span className="text-xs font-medium text-slate-700 dark:text-slate-200">{info.rechnungsnummer}</span>
            {!!tx.weitere_rechnungen?.length && (
              <span className="text-[10px] text-slate-500 dark:text-slate-400" title={tx.weitere_rechnungen.join(', ')}>
                + {tx.weitere_rechnungen.length} weitere
              </span>
            )}
          </div>
          <p className="text-[10px] text-slate-500 dark:text-slate-400 truncate max-w-[220px]">{info.partner}</p>
          <p className="text-[10px] text-slate-400 dark:text-slate-500">
            {tx.weitere_rechnungen?.length ? `Sammelzahlung: ${tx.weitere_rechnungen.join(', ')}` : <>Rechnung: {euroFmt(info.brutto_gesamt)}</>}
            {!gleichBetrag && !tx.weitere_rechnungen?.length && <span className="text-amber-600 dark:text-amber-400"> · gebucht: {euroFmt(info.gebuchter_betrag)}</span>}
          </p>
        </div>
      )
    }
    return <span className="text-xs bg-green-100 dark:bg-green-900/40 text-green-700 dark:text-green-300 rounded px-1.5 py-0.5">Gebucht</span>
  }

  if (tx.ist_geschaeftlich && !tx.ist_privatentnahme && !tx.ist_einlage && !tx.ignoriert) {
    return (
      <div className="flex items-center gap-2">
        <span className="text-xs bg-amber-100 dark:bg-amber-900/40 text-amber-700 dark:text-amber-300 rounded px-1.5 py-0.5 shrink-0">
          Zuordnung nötig
        </span>
        <button
          onClick={() => onBuchen(tx)}
          disabled={ladendeTxId === tx.id || buchePending}
          className="text-xs px-2.5 py-1 bg-blue-50 dark:bg-blue-900/30 text-blue-600 dark:text-blue-400 border border-blue-200 dark:border-blue-700 rounded hover:bg-blue-100 dark:hover:bg-blue-900/50 disabled:opacity-40 transition-colors whitespace-nowrap"
        >
          {ladendeTxId === tx.id ? 'Suche…' : 'Abgleichen'}
        </button>
      </div>
    )
  }

  return null
}

// ---------------------------------------------------------------------------
// Notiz-Zelle
// ---------------------------------------------------------------------------

function NotizZelle({ tx, bearbeiten, onBearbeiten, onFertig, onSpeichern, pending }: {
  tx: BankTransaktion
  bearbeiten: boolean
  onBearbeiten: () => void
  onFertig: () => void
  onSpeichern: (tx: BankTransaktion, notiz: string) => void
  pending: boolean
}) {
  // Der Serverwert kommt über den key der Zelle (siehe Aufruf) – kein Effect nötig, damit
  // beim Tippen nichts überschrieben wird.
  const [wert, setWert] = useState(tx.notiz ?? '')

  if (!bearbeiten) {
    if (!tx.notiz) return null
    return (
      <button
        onClick={onBearbeiten}
        title="Notiz bearbeiten"
        className="block w-full min-w-0 text-left text-xs italic text-slate-400 dark:text-slate-500 truncate hover:text-slate-600 dark:hover:text-slate-300"
      >
        {tx.notiz}
      </button>
    )
  }

  const speichern = () => {
    const neu = wert.trim()
    onFertig()
    if (neu === (tx.notiz ?? '').trim()) return
    onSpeichern(tx, neu)
  }

  return (
    <input
      value={wert}
      autoFocus
      onChange={e => setWert(e.target.value)}
      onBlur={speichern}
      onKeyDown={e => {
        if (e.key === 'Enter') e.currentTarget.blur()
        if (e.key === 'Escape') { setWert(tx.notiz ?? ''); e.currentTarget.blur() }
      }}
      placeholder="Notiz ..."
      disabled={pending}
      aria-label={`Notiz zu ${tx.partner_name ?? 'Buchung'} vom ${datumFmt(tx.datum)}`}
      className="w-full min-w-0 bg-transparent border border-transparent hover:border-slate-300 dark:hover:border-slate-600 focus:border-blue-400 dark:focus:border-blue-500 focus:bg-white dark:focus:bg-slate-800 rounded px-2 py-1 text-xs text-slate-700 dark:text-slate-200 placeholder:text-slate-300 dark:placeholder:text-slate-600 outline-none transition-colors disabled:opacity-50"
    />
  )
}

// ---------------------------------------------------------------------------
// Bereinigungslogik
// ---------------------------------------------------------------------------

type BereinigungKonfig = { tage: number | null; maxN: number | null }

function bereinigungsIds(txs: BankTransaktion[], k: BereinigungKonfig): number[] {
  const gebuchte = [...txs.filter(tx => !!tx.journal_id)]
    .sort((a, b) => a.datum.localeCompare(b.datum)) // älteste zuerst
  const ids = new Set<number>()
  if (k.tage) {
    const grenze = new Date(Date.now() - k.tage * 86400000).toISOString().slice(0, 10)
    gebuchte.forEach(tx => { if (tx.datum < grenze) ids.add(tx.id) })
  }
  if (k.maxN !== null && gebuchte.length > k.maxN) {
    gebuchte.slice(0, gebuchte.length - k.maxN).forEach(tx => ids.add(tx.id))
  }
  return [...ids]
}

// ---------------------------------------------------------------------------
// Transaktionsliste
// ---------------------------------------------------------------------------

function Transaktionsliste({ konto }: { konto: Konto }) {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [buchungTx, setBuchungTx] = useState<BankTransaktion | null>(null)
  const [abgleichDialog, setAbgleichDialog] = useState<{ tx: BankTransaktion; vorschlaege: BankAbgleichVorschlag[] } | null>(null)
  const [ueberzahlungInfo, setUeberzahlungInfo] = useState<{
    rechnungId: number; rechnungsnummer: string; partner: string; ueberzahlung: number
  } | null>(null)
  const [toast, setToast] = useState<{ text: string; ok: boolean } | null>(null)
  const [buchungsHinweis, setBuchungsHinweis] = useState<string | null>(null)  // Issue #497
  // Issue #546: Eingangsrechnung ohne Kategorie – Buchung mit gewählter Kategorie wiederholen
  const [kategorieWahl, setKategorieWahl] = useState<{ txId: number; rechnungId: number; restPrivat: boolean } | null>(null)
  const [suche, setSuche] = useState('')
  const [statusFilter, setStatusFilter] = useState<'alle' | 'offen' | 'gebucht' | 'privat' | 'ignoriert'>('alle')

  const [limit, setLimit] = useState(200)

  // Zeitraum-Filter – Session-persistent über filterStore.ts, gleiches Muster wie Journal/Dashboard/Rechnungen
  const [filterModus, _setFilterModus] = useState<BankImportFilterModus>(() => bankImportFilter.modus)
  const setFilterModus = (m: BankImportFilterModus) => { bankImportFilter.modus = m; _setFilterModus(m); setLimit(200) }
  const [monat, _setMonat] = useState<string>(() => bankImportFilter.monat)
  const setMonat = (m: string) => { bankImportFilter.monat = m; _setMonat(m); setLimit(200) }
  const [datum, _setDatum] = useState<string>(() => bankImportFilter.datum)
  const setDatum = (d: string) => { bankImportFilter.datum = d; _setDatum(d); setLimit(200) }
  const [datumVon, _setDatumVon] = useState<string>(() => bankImportFilter.datumVon)
  const setDatumVon = (d: string) => { bankImportFilter.datumVon = d; _setDatumVon(d); setLimit(200) }
  const [datumBis, _setDatumBis] = useState<string>(() => bankImportFilter.datumBis)
  const setDatumBis = (d: string) => { bankImportFilter.datumBis = d; _setDatumBis(d); setLimit(200) }

  // Issue #565: Jahr wählbar statt fest das aktuelle Jahr
  const [jahr, _setJahr] = useState<number>(() => bankImportFilter.jahr)
  const setJahr = (j: number) => { bankImportFilter.jahr = j; _setJahr(j); setLimit(200) }
  const aktivesJahr = jahr
  function monatsEnde(monatStr: string): string {
    const [y, m] = monatStr.split('-').map(Number)
    const letzterTag = new Date(y, m, 0).getDate()
    return `${y}-${String(m).padStart(2, '0')}-${String(letzterTag).padStart(2, '0')}`
  }
  const { von: effektivVon, bis: effektivBis }: { von?: string; bis?: string } =
    filterModus === 'monat'
      ? { von: `${monat}-01`, bis: monatsEnde(monat) }
      : filterModus === 'datum'
        ? { von: datum, bis: datum }
        : filterModus === 'zeitraum'
          ? { von: datumVon, bis: datumBis }
          : filterModus === 'jahr'
            ? { von: `${aktivesJahr}-01-01`, bis: `${aktivesJahr}-12-31` }
            : { von: undefined, bis: undefined } // 'alle'

  const [berKonfig, setBerKonfig] = useState<BereinigungKonfig>(() => {
    try { return JSON.parse(localStorage.getItem('bankBereinigung') ?? 'null') ?? { tage: null, maxN: null } }
    catch { return { tage: null, maxN: null } }
  })
  const [zahnradOffen, setZahnradOffen] = useState(false)
  const autoCleanupRan = useRef(false)

  const { data: txListe, isLoading } = useQuery({
    // jahr gehört in den Schlüssel (Issue #603-Folgemeldung, gleicher Fehler wie im Journal)
    queryKey: ['bank-transaktionen', konto.id, limit, filterModus, monat, datum, datumVon, datumBis, jahr],
    queryFn: () => getBankTransaktionen(konto.id!, { limit, von: effektivVon, bis: effektivBis }),
    enabled: !!konto.id,
  })
  const txs = txListe?.transaktionen ?? []
  const txsGesamt = txListe?.total ?? 0
  // Issue #565: Jahresauswahl nur mit Jahren, in denen es Transaktionen gibt
  const { data: bebuchteJahre } = useQuery({
    queryKey: ['bank-transaktionen', konto.id, 'jahre'],
    queryFn: () => getBankTransaktionsJahre(konto.id!),
    enabled: !!konto.id,
  })

  const anerkenneMut = useMutation({
    mutationFn: (rechnungId: number) => ueberzahlungAnerkennen(rechnungId),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['ueberzahlungen'] }); setUeberzahlungInfo(null) },
  })

  const bucheMut = useMutation({
    mutationFn: ({ txId, rechnungId, restPrivat = false, kategorieId }: {
      txId: number; rechnungId: number | null; restPrivat?: boolean; kategorieId?: number
    }) =>
      bucheTransaktion(txId, rechnungId, undefined, restPrivat, kategorieId),
    onSuccess: (tx, { rechnungId, restPrivat }) => {
      qc.invalidateQueries({ queryKey: ['bank-transaktionen', konto.id] })
      qc.invalidateQueries({ queryKey: ['ueberzahlungen'] })
      qc.invalidateQueries({ queryKey: ['zm-pruefen'] })
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      setAbgleichDialog(null)
      setBuchungTx(null)
      setKategorieWahl(null)
      if (tx.hinweis) setBuchungsHinweis(tx.hinweis)  // Issue #497: freie ig. Lieferung ab Stichtag

      if (tx.forderung_id) {
        qc.invalidateQueries({ queryKey: ['forderungen'] })
        zeigToast('Lieferantenguthaben angelegt – im Dashboard sichtbar', true)
        return
      }
      if (restPrivat) {
        zeigToast('Rechnung als bezahlt markiert – privater Anteil als Privatentnahme gebucht', true)
        return
      }

      if (rechnungId && abgleichDialog) {
        const vorschlag = abgleichDialog.vorschlaege.find(v => v.rechnung_id === rechnungId)
        if (vorschlag) {
          const diff = Math.abs(parseFloat(abgleichDialog.tx.betrag)) - parseFloat(vorschlag.restbetrag)
          if (diff > 0.02 && parseFloat(abgleichDialog.tx.betrag) > 0) {
            setUeberzahlungInfo({ rechnungId, rechnungsnummer: vorschlag.rechnungsnummer, partner: vorschlag.partner, ueberzahlung: diff })
            return
          }
        }
      }
      zeigToast(rechnungId ? 'Rechnung als bezahlt markiert' : 'Buchung erstellt', true)
    },
    onError: (e: Error, { txId, rechnungId, restPrivat = false }) => {
      if (e.message === 'keine_kategorie' && rechnungId) {
        setKategorieWahl({ txId, rechnungId, restPrivat })
        return
      }
      zeigToast(e.message === 'keine_kategorie' ? 'Bitte eine Kategorie für die Buchung wählen.' : (e.message || 'Fehler beim Buchen.'), false)
    },
  })

  const sammelMut = useMutation({
    mutationFn: ({ txId, rechnungIds }: { txId: number; rechnungIds: number[] }) => bucheSammel(txId, rechnungIds),
    onSuccess: (tx, { rechnungIds }) => {
      qc.invalidateQueries({ queryKey: ['bank-transaktionen', konto.id] })
      qc.invalidateQueries({ queryKey: ['ueberzahlungen'] })
      qc.invalidateQueries({ queryKey: ['zm-pruefen'] })
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      setAbgleichDialog(null)
      if (tx.forderung_id) qc.invalidateQueries({ queryKey: ['forderungen'] })
      zeigToast(tx.forderung_id
        ? `${rechnungIds.length} Rechnungen bezahlt – Rest als Guthaben erfasst`
        : `${rechnungIds.length} Rechnungen als bezahlt markiert`, true)
    },
    onError: (e: Error) => zeigToast(e.message || 'Fehler beim Buchen.', false),
  })

  const bereinigeMut = useMutation({
    mutationFn: async (ids: number[]) => { for (const id of ids) await loescheTransaktion(id) },
    onSuccess: (_, ids) => {
      qc.invalidateQueries({ queryKey: ['bank-transaktionen', konto.id] })
      zeigToast(`${ids.length} gebuchte Transaktionen bereinigt`, true)
    },
    onError: () => zeigToast('Fehler beim Bereinigen', false),
  })

  const loescheUngebuechteMut = useMutation({
    mutationFn: () => loescheUngebuchte(konto.id!),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['bank-transaktionen', konto.id] })
      zeigToast('Ungebuchte Transaktionen gelöscht', true)
    },
    onError: () => zeigToast('Fehler beim Löschen', false),
  })

  const klassifiziereMut = useMutation({
    mutationFn: ({ tx, patch }: { tx: BankTransaktion; patch: { ist_geschaeftlich: boolean; ignoriert: boolean } }) =>
      klassifiziereBankTransaktion(tx.id, {
        ist_geschaeftlich: patch.ist_geschaeftlich,
        ist_privatentnahme: false,
        ist_einlage: false,
        ignoriert: patch.ignoriert,
        kategorie_id: tx.kategorie_id,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['bank-transaktionen', konto.id] })
    },
    onError: (e: Error) => zeigToast(e.message || 'Fehler beim Klassifizieren.', false),
  })

  const notizMut = useMutation({
    mutationFn: ({ tx, notiz }: { tx: BankTransaktion; notiz: string }) =>
      // Nur die Notiz schicken: sonst setzt der Server user_ueberschrieben und die Transaktion
      // gilt als von Hand klassifiziert, obwohl sich an der Klassifizierung nichts geändert hat.
      klassifiziereBankTransaktion(tx.id, { notiz }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['bank-transaktionen', konto.id] })
    },
    onError: (e: Error) => zeigToast(e.message || 'Notiz konnte nicht gespeichert werden.', false),
  })

  const [notizEditId, setNotizEditId] = useState<number | null>(null)

  const [umbuchungTx, setUmbuchungTx] = useState<BankTransaktion | null>(null)
  const umbuchungMut = useMutation({
    mutationFn: ({ tx, wahl }: { tx: BankTransaktion; wahl: UmbuchungWahl }) =>
      bucheUmbuchung(tx.id, wahl.art, wahl.art === 'transaktion' ? wahl.txId : undefined),
    onSuccess: (_, { wahl }) => {
      // Gegenstück kann auf einem anderen Konto liegen → alle Kontolisten neu laden
      qc.invalidateQueries({ queryKey: ['bank-transaktionen'] })
      qc.invalidateQueries({ queryKey: ['journal'] })
      qc.invalidateQueries({ queryKey: ['kassenstand'] })
      setUmbuchungTx(null)
      zeigToast(wahl.art === 'keine' ? 'Umbuchung gebucht (nur diese Seite)' : 'Umbuchung mit Gegenseite gebucht', true)
    },
    onError: (e: Error) => zeigToast(e.message || 'Fehler beim Buchen der Umbuchung.', false),
  })

  const umbuchungRueckgaengigMut = useMutation({
    mutationFn: (tx: BankTransaktion) => macheUmbuchungRueckgaengig(tx.id),
    onSuccess: (seiten) => {
      qc.invalidateQueries({ queryKey: ['bank-transaktionen'] })
      qc.invalidateQueries({ queryKey: ['journal'] })
      qc.invalidateQueries({ queryKey: ['kassenstand'] })
      zeigToast(
        seiten.length > 1
          ? 'Umbuchung rückgängig gemacht, beide Seiten storniert'
          : 'Umbuchung rückgängig gemacht (Stornobuchung angelegt)',
        true,
      )
    },
    onError: (e: Error) => zeigToast(e.message || 'Fehler beim Rückgängigmachen der Umbuchung.', false),
  })

  const abgleichMut = useMutation({
    mutationFn: (tx: BankTransaktion) => abgleichTransaktion(tx.id),
    onSuccess: (vorschlaege, tx) => {
      if (vorschlaege.length === 1 && vorschlaege[0].score === 3) {
        bucheMut.mutate({ txId: tx.id, rechnungId: vorschlaege[0].rechnung_id })
        return
      }
      if (vorschlaege.length > 0) setAbgleichDialog({ tx, vorschlaege })
      else proceedOhneAbgleich(tx)
    },
    onError: (_, tx) => proceedOhneAbgleich(tx),
  })

  function proceedOhneAbgleich(tx: BankTransaktion) {
    if (tx.kategorie_id) bucheMut.mutate({ txId: tx.id, rechnungId: null })
    else setBuchungTx(tx)
  }

  function zeigToast(text: string, ok: boolean) {
    setToast({ text, ok })
    setTimeout(() => setToast(null), 3500)
  }

  function saveBerKonfig(k: BereinigungKonfig) {
    setBerKonfig(k)
    localStorage.setItem('bankBereinigung', JSON.stringify(k))
  }

  // Auto-Bereinigung einmalig beim ersten Laden (wenn Regeln konfiguriert)
  useEffect(() => {
    if (autoCleanupRan.current || !txs.length) return
    if (!berKonfig.tage && berKonfig.maxN === null) return
    autoCleanupRan.current = true
    const ids = bereinigungsIds(txs, berKonfig)
    if (ids.length) bereinigeMut.mutate(ids)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [txs.length])

  const offene = txs.filter(tx => tx.ist_geschaeftlich && !tx.ist_privatentnahme && !tx.ist_einlage && !tx.ignoriert && !tx.journal_id)
  const gebuchteList = txs.filter(tx => !!tx.journal_id)
  const gebuchte = gebuchteList.length
  const ungebuchteAnzahl = txs.filter(tx => !tx.journal_id).length
  const berVorschauIds = bereinigungsIds(txs, berKonfig)
  const bereinigenAnzahl = (berKonfig.tage || berKonfig.maxN !== null) ? berVorschauIds.length : gebuchte
  const ladendeTxId = abgleichMut.isPending && abgleichMut.variables ? abgleichMut.variables.id : null

  const gefilterteTxs = txs.filter(tx => {
    if (statusFilter === 'offen' && !(tx.ist_geschaeftlich && !tx.ist_privatentnahme && !tx.ist_einlage && !tx.ignoriert && !tx.journal_id)) return false
    if (statusFilter === 'gebucht' && !tx.journal_id) return false
    if (statusFilter === 'privat' && (tx.ist_geschaeftlich && !tx.ist_privatentnahme && !tx.ist_einlage)) return false
    if (statusFilter === 'ignoriert' && !tx.ignoriert) return false
    if (suche) {
      const s = suche.toLowerCase()
      // Issue #565: auch nach Betrag suchen (119 / 119,00 / -119,00)
      if (!((tx.partner_name ?? '').toLowerCase().includes(s) ||
            (tx.verwendungszweck ?? '').toLowerCase().includes(s) ||
            (tx.buchungstext ?? '').toLowerCase().includes(s) ||
            (tx.notiz ?? '').toLowerCase().includes(s) ||
            betragPasst(s, tx.betrag))) return false
    }
    return true
  })

  return (
    <>
      <div className="flex flex-col gap-2 mb-3">
        <div className="flex items-center gap-3 flex-wrap">
          <input
            type="search"
            placeholder="Partner, Verwendungszweck, Betrag…"
            value={suche}
            onChange={e => setSuche(e.target.value)}
            className="flex-1 min-w-[180px] text-sm px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 placeholder:text-slate-400"
          />
          <div className="flex rounded-lg border border-slate-300 dark:border-slate-600 overflow-hidden text-sm">
            {(['alle', 'jahr', 'monat', 'datum', 'zeitraum'] as BankImportFilterModus[]).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setFilterModus(m)}
                className={`px-3 py-1.5 capitalize transition-colors ${
                  filterModus === m
                    ? 'bg-blue-600 text-white'
                    : 'bg-white text-slate-600 hover:bg-slate-50 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700'
                }`}
              >
                {m === 'alle' ? 'Alle' : m === 'jahr' ? 'Jahr' : m === 'monat' ? 'Monat' : m === 'datum' ? 'Tag' : 'Zeitraum'}
              </button>
            ))}
          </div>
          {filterModus === 'jahr' && (
            <select
              value={jahr}
              onChange={e => setJahr(Number(e.target.value))}
              aria-label="Jahr"
              className="text-sm px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200"
            >
              {jahresAuswahl(bebuchteJahre, jahr).map(j => <option key={j} value={j}>{j}</option>)}
            </select>
          )}
          {filterModus === 'monat' && (
            <input
              type="month"
              value={monat}
              onChange={e => setMonat(e.target.value)}
              className="text-sm px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200"
            />
          )}
          {filterModus === 'datum' && (
            <DateInput
              value={datum}
              onChange={setDatum}
              className="text-sm px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200"
            />
          )}
          {filterModus === 'zeitraum' && (
            <div className="flex items-center gap-2">
              <DateInput
                value={datumVon}
                onChange={setDatumVon}
                className="text-sm px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200"
              />
              <span className="text-xs text-slate-400">–</span>
              <DateInput
                value={datumBis}
                min={datumVon}
                onChange={setDatumBis}
                className="text-sm px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200"
              />
            </div>
          )}
          <select
            value={statusFilter}
            onChange={e => setStatusFilter(e.target.value as typeof statusFilter)}
            className="text-sm px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200"
          >
            <option value="alle">Alle</option>
            <option value="offen">Offen</option>
            <option value="gebucht">Gebucht</option>
            <option value="privat">Privat</option>
            <option value="ignoriert">Ignoriert</option>
          </select>
          <button
            onClick={() => setZahnradOffen(v => !v)}
            title="Bereinigungseinstellungen"
            className={`p-1.5 rounded-lg border transition-colors ${zahnradOffen ? 'bg-blue-50 dark:bg-blue-900/30 border-blue-300 dark:border-blue-700 text-blue-600 dark:text-blue-400' : 'border-slate-200 dark:border-slate-600 text-slate-400 hover:text-slate-600 dark:hover:text-slate-300 bg-white dark:bg-slate-800'}`}
          >
            <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z" />
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
            </svg>
          </button>
        </div>
        {!isLoading && txs.length > 0 && (
        <div className="flex items-center gap-3 text-xs text-slate-500 dark:text-slate-400">
          <span>{gefilterteTxs.length} von {txsGesamt} Transaktionen</span>
          {gebuchte > 0 && <span className="text-green-600 dark:text-green-400">{gebuchte} gebucht</span>}
          {offene.length > 0 && <span className="text-amber-600 dark:text-amber-400">{offene.length} offen</span>}
          {txs.length < txsGesamt && (
            <button
              onClick={() => setLimit(l => l + 200)}
              className="text-blue-600 dark:text-blue-400 hover:underline"
            >
              Weitere laden ({txsGesamt - txs.length})
            </button>
          )}
        </div>
        )}

        {zahnradOffen && (
          <div className="mt-1 p-4 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/60">
            <p className="text-sm font-semibold text-slate-700 dark:text-slate-200 mb-3">Bereinigung gebuchter Transaktionen</p>
            <div className="flex flex-wrap gap-x-6 gap-y-2 mb-4">
              <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
                Automatisch löschen nach
                <input
                  type="number" min="1" placeholder="—"
                  value={berKonfig.tage ?? ''}
                  onChange={e => saveBerKonfig({ ...berKonfig, tage: e.target.value ? parseInt(e.target.value) : null })}
                  className="w-16 text-sm px-2 py-1 rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-700 text-slate-700 dark:text-slate-200 text-center"
                />
                Tagen
              </label>
              <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
                Maximal
                <input
                  type="number" min="0" placeholder="—"
                  value={berKonfig.maxN ?? ''}
                  onChange={e => saveBerKonfig({ ...berKonfig, maxN: e.target.value ? parseInt(e.target.value) : null })}
                  className="w-16 text-sm px-2 py-1 rounded-lg border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-700 text-slate-700 dark:text-slate-200 text-center"
                />
                gebuchte behalten
              </label>
            </div>
            {(berKonfig.tage || berKonfig.maxN !== null) && (
              <p className="text-xs text-slate-400 dark:text-slate-500 mb-3">
                {berVorschauIds.length > 0
                  ? `${berVorschauIds.length} Einträge würden bei der nächsten automatischen Bereinigung gelöscht`
                  : 'Kein Eintrag erfüllt die Regeln – nichts zu bereinigen'}
              </p>
            )}
            <div className="flex gap-2 flex-wrap">
              <button
                disabled={bereinigenAnzahl === 0 || bereinigeMut.isPending}
                onClick={() => bereinigeMut.mutate(
                  (berKonfig.tage || berKonfig.maxN !== null) ? berVorschauIds : gebuchteList.map(t => t.id)
                )}
                className="text-sm px-3 py-1.5 bg-amber-50 dark:bg-amber-900/30 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-700 rounded-lg hover:bg-amber-100 dark:hover:bg-amber-900/50 disabled:opacity-40 transition-colors"
              >
                {bereinigeMut.isPending ? 'Bereinige…' : `Jetzt bereinigen (${bereinigenAnzahl} Einträge)`}
              </button>
              {ungebuchteAnzahl > 0 && (
                <button
                  disabled={loescheUngebuechteMut.isPending}
                  onClick={() => loescheUngebuechteMut.mutate()}
                  className="text-sm px-3 py-1.5 bg-red-50 dark:bg-red-900/30 text-red-600 dark:text-red-400 border border-red-200 dark:border-red-700 rounded-lg hover:bg-red-100 dark:hover:bg-red-900/50 disabled:opacity-40 transition-colors"
                >
                  {loescheUngebuechteMut.isPending ? 'Lösche…' : `Ungebuchte löschen (${ungebuchteAnzahl})`}
                </button>
              )}
            </div>
          </div>
        )}
      </div>

      {toast && (
        <div className={`mb-3 px-4 py-2.5 rounded-lg text-sm font-medium ${
          toast.ok
            ? 'bg-green-50 dark:bg-green-950 border border-green-200 dark:border-green-800 text-green-700 dark:text-green-300'
            : 'bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-300'
        }`}>{toast.text}</div>
      )}

      {isLoading && (
        <p className="text-sm text-slate-500 dark:text-slate-400 py-4">Lade Transaktionen…</p>
      )}

      {!isLoading && txs.length === 0 && (
        <div className="py-12 text-center text-slate-400 dark:text-slate-500 text-sm">
          {filterModus === 'alle' ? 'Noch keine Transaktionen importiert.' : 'Keine Transaktionen im gewählten Zeitraum.'}
        </div>
      )}

      {!isLoading && txs.length > 0 && (
      <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-700">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-slate-50 dark:bg-slate-700/50 text-slate-500 dark:text-slate-400 text-xs">
              <th className="px-4 py-2.5 text-left">Datum</th>
              <th className="px-4 py-2.5 text-right">Bankbetrag</th>
              <th className="px-4 py-2.5 text-left">Partner / Verwendungszweck</th>
              <th className="px-4 py-2.5 text-left">Art</th>
              <th className="px-4 py-2.5 text-left">Buchung / Zuordnung</th>
            </tr>
          </thead>
          <tbody>
            {gefilterteTxs.map(tx => (
              <tr key={tx.id} className="border-t border-slate-100 dark:border-slate-700/50 hover:bg-slate-50 dark:hover:bg-slate-700/30">
                <td className="px-4 py-2.5 whitespace-nowrap text-slate-600 dark:text-slate-300 text-xs">{datumFmt(tx.datum)}</td>
                <td className={`px-4 py-2.5 text-right font-mono font-medium whitespace-nowrap text-sm ${
                  parseFloat(tx.betrag) >= 0 ? 'text-green-600 dark:text-green-400' : 'text-red-600 dark:text-red-400'
                }`}>{euroFmt(tx.betrag)}</td>
                <td className="px-4 py-2.5 max-w-[240px]">
                  <p className="text-slate-700 dark:text-slate-200 truncate">{tx.partner_name ?? '–'}</p>
                  <p className="text-xs text-slate-400 dark:text-slate-500 truncate">{tx.verwendungszweck ?? ''}</p>
                  <NotizZelle
                    key={`${tx.id}:${tx.notiz ?? ''}`}
                    tx={tx}
                    bearbeiten={notizEditId === tx.id}
                    onBearbeiten={() => setNotizEditId(tx.id)}
                    onFertig={() => setNotizEditId(null)}
                    pending={notizMut.isPending && notizMut.variables?.tx.id === tx.id}
                    onSpeichern={(t, notiz) => notizMut.mutate({ tx: t, notiz })}
                  />
                </td>
                <td className="px-4 py-2.5">
                  <KlassifizierungBadge tx={tx} />
                  <KlassifizierungAktionen
                    tx={tx}
                    pending={klassifiziereMut.isPending || umbuchungMut.isPending || umbuchungRueckgaengigMut.isPending}
                    onSetzen={(t, patch) => klassifiziereMut.mutate({ tx: t, patch })}
                    onUmbuchung={setUmbuchungTx}
                    onUmbuchungRueckgaengig={t => umbuchungRueckgaengigMut.mutate(t)}
                    onNotiz={t => setNotizEditId(t.id)}
                  />
                </td>
                <td className="px-4 py-2.5">
                  <BuchungsCelle tx={tx} ladendeTxId={ladendeTxId} buchePending={bucheMut.isPending} onBuchen={t => abgleichMut.mutate(t)} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      )}

      {abgleichDialog && (
        <AbgleichDialog
          tx={abgleichDialog.tx}
          vorschlaege={abgleichDialog.vorschlaege}
          buchePending={bucheMut.isPending || sammelMut.isPending}
          onZuordnen={(rechnungId, restPrivat) => bucheMut.mutate({ txId: abgleichDialog.tx.id, rechnungId, restPrivat })}
          onSammel={rechnungIds => sammelMut.mutate({ txId: abgleichDialog.tx.id, rechnungIds })}
          onOhneRechnung={() => { setAbgleichDialog(null); proceedOhneAbgleich(abgleichDialog.tx) }}
          onClose={() => setAbgleichDialog(null)}
        />
      )}

      {umbuchungTx && (
        <UmbuchungDialog
          tx={umbuchungTx}
          pending={umbuchungMut.isPending}
          onBuchen={wahl => umbuchungMut.mutate({ tx: umbuchungTx, wahl })}
          onClose={() => setUmbuchungTx(null)}
        />
      )}

      {kategorieWahl && (
        <KategorieWahlDialog
          pending={bucheMut.isPending}
          onBuchen={kategorieId => bucheMut.mutate({ ...kategorieWahl, kategorieId })}
          onClose={() => setKategorieWahl(null)}
        />
      )}

      {ueberzahlungInfo && (
        <UeberzahlungDialog
          {...ueberzahlungInfo}
          onGutschrift={() => { setUeberzahlungInfo(null); navigate(`/rechnungen/${ueberzahlungInfo.rechnungId}`) }}
          onSpaeter={() => { setUeberzahlungInfo(null); zeigToast('Überzahlung im Dashboard vorgemerkt', true) }}
          onKeinHandlungsbedarf={() => anerkenneMut.mutate(ueberzahlungInfo.rechnungId)}
        />
      )}

      {buchungTx && (
        <BuchungForm
          initialWerte={{
            datum: buchungTx.datum,
            art: parseFloat(buchungTx.betrag) >= 0 ? 'Einnahme' : 'Ausgabe',
            brutto_betrag: String(Math.abs(parseFloat(buchungTx.betrag))),
            zahlungsart: 'Bank',
            beschreibung: [buchungTx.partner_name, buchungTx.verwendungszweck].filter(Boolean).join(' / ').slice(0, 255) || 'Bank-Transaktion',
            kategorie_id: buchungTx.kategorie_id ? String(buchungTx.kategorie_id) : '',
          }}
          onClose={() => setBuchungTx(null)}
          onSuccess={(journalId, hinweis) => {
            const tx = buchungTx
            setBuchungTx(null)
            if (hinweis) setBuchungsHinweis(hinweis)  // Issue #497
            qc.invalidateQueries({ queryKey: ['bank-transaktionen', konto.id] })
            zeigToast('Buchung erstellt', true)
            if (tx && journalId) {
              verknuepfeBankTransaktionMitJournal(tx.id, journalId)
                .then(() => qc.invalidateQueries({ queryKey: ['bank-transaktionen', konto.id] }))
                .catch(() => {/* Buchung ist ok, Verknüpfung fehlgeschlagen */})
            }
          }}
        />
      )}

      {buchungsHinweis && (
        <BuchungsHinweisDialog text={buchungsHinweis} onClose={() => setBuchungsHinweis(null)} />
      )}
    </>
  )
}

// ---------------------------------------------------------------------------
// Hauptseite
// ---------------------------------------------------------------------------

export function BankImportPage() {
  const mxAuto = useMxAuto()
  const qc = useQueryClient()
  const [dialogOffen, setDialogOffen] = useState(false)
  const [aktivesKontoId, setAktivesKontoId] = useState<number | null>(null)

  const { data: konten = [] } = useQuery({ queryKey: ['konten'], queryFn: getKonten })
  const { data: templates = [] } = useQuery({ queryKey: ['bank-templates'], queryFn: getBankTemplates })

  const geschaeftskonten = konten.filter(k => k.kontotyp !== 'privat' && k.kontoart !== 'kasse' && k.aktiv !== false)
  const aktivesKonto = geschaeftskonten.find(k => k.id === aktivesKontoId) ?? geschaeftskonten[0]

  const handleErfolg = useCallback((kontoId: number) => {
    setDialogOffen(false)
    setAktivesKontoId(kontoId)
    qc.invalidateQueries({ queryKey: ['bank-transaktionen', kontoId] })
    qc.invalidateQueries({ queryKey: ['forderungen'] })
  }, [qc])

  return (
    <div className={`max-w-5xl ${mxAuto} px-6 py-8`}>
      <div className="flex items-start justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold text-slate-800 dark:text-slate-100 mb-1">Bank-Import</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">Kontoauszüge importieren und als Journal-Buchungen übernehmen.</p>
        </div>
        <button
          onClick={() => setDialogOffen(true)}
          disabled={geschaeftskonten.length === 0}
          className="flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg text-sm font-medium hover:bg-blue-700 disabled:opacity-40"
        >
          <span>+</span> CSV importieren
        </button>
      </div>

      {geschaeftskonten.length === 0 ? (
        <div className="bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-xl p-4 text-sm text-amber-700 dark:text-amber-300">
          Bitte zuerst ein Konto unter <strong>Einstellungen → Konten</strong> anlegen.
        </div>
      ) : (
        <>
          {geschaeftskonten.length > 1 && (
            <div className="flex gap-2 mb-4 flex-wrap">
              {geschaeftskonten.map(k => (
                <button
                  key={k.id}
                  onClick={() => setAktivesKontoId(k.id!)}
                  className={`px-3 py-1.5 rounded-lg text-sm font-medium transition-colors ${
                    aktivesKonto?.id === k.id
                      ? 'bg-blue-600 text-white'
                      : 'bg-slate-100 dark:bg-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-600'
                  }`}
                >
                  {k.name}
                  {k.kontotyp === 'mischkonto' && <span className="ml-1 text-xs opacity-70">Mischkonto</span>}
                </button>
              ))}
            </div>
          )}
          {aktivesKonto && <Transaktionsliste konto={aktivesKonto} />}
        </>
      )}

      {dialogOffen && (
        <ImportDialog
          konten={geschaeftskonten}
          templates={templates}
          onClose={() => setDialogOffen(false)}
          onErfolg={handleErfolg}
        />
      )}
    </div>
  )
}
