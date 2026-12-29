import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  berechneUStVA, speichereUStVA, getUStVAHistorie, getUStVAPdfUrl, getUStVAPosten,
  getJournalBelegUrl, getUnternehmen, openUrl, downloadUstvaXml,
  type UStVAErgebnis, type UStVAPosten,
} from '../../api/client'
import { useMxAuto } from '../../hooks/useAnsicht'
import { ExportButtons } from '../../components/ExportButtons'
import { BuchungsPruefungHinweis } from '../../components/BuchungsPruefungHinweis'
import { useBuchungsjahre } from '../../hooks/useBuchungsjahre'

// ---------------------------------------------------------------------------
// KZ-Metadaten – Reihenfolge wie im amtlichen Formular USt 1 A 2026
// [abschnitt, kz_nr, bezeichnung, ist_steuer, auto_berechenbar]
// ---------------------------------------------------------------------------
type KZMeta = [string, string, string, boolean, boolean]
const KZ_META: KZMeta[] = [
  ['A. Steuerpflichtige Ausgangsumsätze', '81', 'Umsätze 19 % – Bemessungsgrundlage', false, true],
  ['', '86', 'Umsätze 7 % – Bemessungsgrundlage', false, true],
  // Issue #457: KZ 87 laut Vordruck = steuerpflichtige Umsätze zu 0 % (nicht Ausfuhr) – manuell
  ['', '87', 'Umsätze zum Steuersatz von 0 % (§12 Abs. 3 UStG, z. B. Photovoltaik)', false, false],
  ['B. Steuerfreie Umsätze mit Vorsteuerabzug', '41', 'Innergemeinschaftliche Lieferungen (§4 Nr. 1b) an Abnehmer mit USt-IdNr.', false, true],
  ['', '43', 'Weitere steuerfreie Umsätze mit Vorsteuerabzug (z. B. Ausfuhrlieferungen, §4 Nr. 1a i. V. m. §6 UStG)', false, true],
  // Issue #492
  ['Steuerfreie Umsätze ohne Vorsteuerabzug', '48', 'Umsätze nach §4 Nr. 8 bis 29 UStG (z. B. Heilberufe, Unterricht)', false, true],
  ['Nicht im Inland steuerbare Umsätze', '21', 'Nicht steuerbare sonstige Leistungen im übrigen Gemeinschaftsgebiet (§3a Abs. 2 UStG)', false, true],
  ['', '45', 'Übrige nicht im Inland steuerbare Umsätze (u. a. §3a Abs. 2 UStG Drittland)', false, true],
  // Migration 221: eigene Bau-/Reinigungsleistungen u. a., Kunde schuldet die Steuer
  ['Ergänzende Angaben zu Umsätzen', '60', 'Steuerpflichtige Umsätze, für die der Leistungsempfänger die Steuer nach §13b Abs. 5 UStG schuldet', false, true],
  ['C. Innergemeinschaftliche Erwerbe', '89', 'Steuerpflichtige Erwerbe 19 % – Bemessungsgrundlage', false, true],
  ['', '93', 'Steuerpflichtige Erwerbe 7 % – Bemessungsgrundlage', false, true],
  ['', '90', 'Steuerpflichtige Erwerbe 0 % – Bemessungsgrundlage', false, true],
  ['', '95', 'Steuerpflichtige Erwerbe zu anderen Steuersätzen – Bemessungsgrundlage', false, true],
  ['', '98', 'Umsatzsteuer zu anderen Steuersätzen (ig. Erwerb)', true, true],
  ['D. Leistungsempfänger als Steuerschuldner (§13b UStG)', '46', 'Sonstige Leistungen EU-Unternehmer (§13b Abs. 1)', false, true],
  ['', '47', 'Umsatzsteuer §13b Abs. 1', true, true],
  ['', '84', 'Andere §13b-Leistungen (Abs. 2 Nr. 1, 2, 4–12)', false, true],
  ['', '85', 'Umsatzsteuer §13b Abs. 2', true, true],
  ['F. Abziehbare Vorsteuerbeträge', '66', 'Vorsteuer aus Rechnungen (§15 Abs. 1 Satz 1 Nr. 1 UStG)', false, true],
  ['', '61', 'Vorsteuer ig. Erwerb (§15 Abs. 1 Satz 1 Nr. 3 UStG)', false, true],
  ['', '62', 'Entstandene Einfuhrumsatzsteuer (§15 Abs. 1 Satz 1 Nr. 2 UStG)', false, true],
  ['', '67', 'Vorsteuer aus §13b-Leistungen (§15 Abs. 1 Satz 1 Nr. 4 UStG)', false, true],
]

const MONATE = ['', 'Januar', 'Februar', 'März', 'April', 'Mai', 'Juni',
  'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember']

function zeitraumLabel(zeitraum: string): string {
  if (zeitraum.includes('-Q')) {
    const [jahr, q] = zeitraum.split('-Q')
    return `Q${q}/${jahr}`
  }
  try {
    const [jahr, mon] = zeitraum.split('-')
    return `${MONATE[parseInt(mon)]} ${jahr}`
  } catch { return zeitraum }
}

function euroFmt(v: string | number): string {
  const n = typeof v === 'string' ? parseFloat(v) : v
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
}

function kzKey(nr: string): keyof UStVAErgebnis {
  return `kz_${nr}` as keyof UStVAErgebnis
}

function formatDatumKurz(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

/** Aufklappbare KZ-Zeile (Issue #353) - zeigt bei Klick die einzelnen Journaleinträge/
 * Vorsteuer-Ansprüche, die zur Summe beigetragen haben. Nur aufklappbar wenn ein zeitraum
 * mitgegeben wurde (Zahllast-Zeile z.B. hat keine eigene KZ und bleibt starr).
 * Storno-Bündelung wie EÜR-Aufschlüsselung: Gegenbuchung eingerückt unter dem Original,
 * Badge „storniert"; stornierteAusblenden entfernt beide Paar-Hälften aus ihren KZ-Listen
 * (jeweils eine Zeile, Summen bleiben konsistent). */
function KZZeile({ kz, label, wert, istSteuer = false, bold = false, zeitraum, gerundetWert, stornierteAusblenden = false }:
  { kz: string; label: string; wert: string; istSteuer?: boolean; bold?: boolean; zeitraum?: string; gerundetWert?: string; stornierteAusblenden?: boolean }) {
  const navigate = useNavigate()
  const [offen, setOffen] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const n = parseFloat(wert)
  const negativ = n < 0
  const aufklappbar = !!zeitraum && kz !== '—' && n !== 0

  const { data: posten, isLoading } = useQuery({
    queryKey: ['ustva-posten', zeitraum, kz],
    queryFn: () => getUStVAPosten(zeitraum!, kz),
    enabled: offen && aufklappbar,
  })

  // Paarbildung innerhalb dieser KZ-Liste: Gegenbuchung → Original (referenz = Belegnr.)
  const sichtbar: { original: UStVAPosten; gegenbuchung: UStVAPosten | null }[] = []
  if (posten?.length) {
    const nachReferenz = new Map(posten.map(p => [p.referenz, p]))
    for (const p of posten) {
      if (p.ist_storno) {
        const original = p.storno_von_belegnr ? nachReferenz.get(p.storno_von_belegnr) : undefined
        if (original) {
          const paar = sichtbar.find(g => g.original === original)
          if (paar) paar.gegenbuchung = p
          else sichtbar.push({ original, gegenbuchung: p })
          continue
        }
      }
      sichtbar.push({ original: p, gegenbuchung: null })
    }
  }
  // Filter: komplette Paar-Hälften ausblenden (Original und Gegenbuchung können in
  // unterschiedlichen KZ-Listen liegen - beide verschwinden, keine Liste verliert Konsistenz)
  const gefiltert = stornierteAusblenden
    ? sichtbar.filter(g => !(g.original.storniert || (g.original.ist_storno && !g.gegenbuchung)))
    : sichtbar

  async function oeffneZahlungsbeleg(id: number) {
    setFehler(null)
    try { await openUrl(await getJournalBelegUrl(id)) }
    catch (e) { setFehler(e instanceof Error ? e.message : 'Zahlungsbeleg konnte nicht geöffnet werden') }
  }

  const postenZeile = (p: UStVAPosten, istGegenbuchung: boolean) => (
    <div
      key={`${p.quelle}-${p.quelle_id}`}
      className={`flex items-center justify-between gap-2 text-xs bg-slate-50 dark:bg-slate-900 rounded-lg px-2.5 py-1.5 ${istGegenbuchung ? 'ml-5' : ''}`}
    >
      <div className="min-w-0 truncate">
        <span className="text-slate-400 dark:text-slate-500 mr-2 tabular-nums">{formatDatumKurz(p.datum)}</span>
        <span className={p.storniert ? 'text-slate-400 dark:text-slate-500 line-through' : 'text-slate-600 dark:text-slate-300'}>{p.beschreibung}</span>
        {p.storniert && p.storno_belegnr && (
          <span className="ml-1.5 inline-block align-baseline rounded bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-400 text-[9px] px-1 py-px">
            storniert ↯ {p.storno_belegnr}
          </span>
        )}
        {istGegenbuchung && p.storno_von_belegnr && (
          <span className="ml-1.5 inline-block align-baseline rounded bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-400 text-[9px] px-1 py-px">
            ↳ Storno zu {p.storno_von_belegnr}
          </span>
        )}
        {!istGegenbuchung && p.referenz && <span className="text-slate-400 dark:text-slate-500 ml-1">({p.referenz})</span>}
      </div>
      <div className="flex items-center gap-2 shrink-0">
        <span className={`tabular-nums font-medium ${parseFloat(p.betrag) < 0 ? 'text-red-500 dark:text-red-400' : 'text-slate-700 dark:text-slate-200'}`}>{euroFmt(p.betrag)}</span>
        {p.rechnung_id != null && p.rechnungsnummer && (
          <button
            type="button"
            title={`Zur Rechnung ${p.rechnungsnummer} springen`}
            onClick={(e) => { e.stopPropagation(); navigate(`/rechnungen?open=${p.rechnung_id}`) }}
            className="text-[10px] bg-blue-50 dark:bg-blue-950 text-blue-600 dark:text-blue-400 rounded px-1.5 py-0.5 hover:bg-blue-100 dark:hover:bg-blue-900 transition-colors"
          >
            🧾 {p.rechnungsnummer} ↗
          </button>
        )}
        {p.quelle === 'journal' && (
          <button
            type="button"
            title="Zahlungsbeleg öffnen"
            onClick={(e) => { e.stopPropagation(); oeffneZahlungsbeleg(p.quelle_id) }}
            className="text-[10px] bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400 rounded px-1.5 py-0.5 hover:bg-slate-200 dark:hover:bg-slate-700 transition-colors font-mono"
          >
            💳 {p.referenz} ↗
          </button>
        )}
      </div>
    </div>
  )

  return (
    <div>
      <div
        onClick={() => aufklappbar && setOffen(o => !o)}
        className={`flex items-center gap-3 py-2 ${bold ? 'border-t border-slate-200 dark:border-slate-600 mt-1 pt-3' : ''} ${aufklappbar ? 'cursor-pointer select-none' : ''}`}
      >
        <span className={`shrink-0 inline-flex items-center justify-center w-9 h-6 rounded text-xs font-bold text-white ${bold ? 'bg-slate-700 dark:bg-slate-500' : 'bg-blue-600 dark:bg-blue-700'}`}>
          {kz}
        </span>
        <span className={`flex-1 text-sm flex items-center gap-1.5 ${istSteuer ? 'text-slate-500 dark:text-slate-400 text-xs' : bold ? 'font-semibold text-slate-800 dark:text-slate-100' : 'text-slate-700 dark:text-slate-200'}`}>
          {label}
          {aufklappbar && <span className="text-slate-300 dark:text-slate-600 text-xs">{offen ? '▾' : '▸'}</span>}
        </span>
        <span className={`tabular-nums text-sm font-medium ${negativ ? 'text-green-600 dark:text-green-400' : bold ? 'text-slate-800 dark:text-slate-100' : 'text-slate-700 dark:text-slate-200'}`}>
          {n === 0 ? <span className="text-slate-300 dark:text-slate-600">—</span> : euroFmt(wert)}
        </span>
      </div>
      {gerundetWert !== undefined && gerundetWert !== wert && (
        <p className="pl-12 pr-1 -mt-1.5 pb-1.5 text-xs text-slate-400 dark:text-slate-500">
          ELSTER-Eingabewert (volle Euro, §123 AO): <span className="tabular-nums">{euroFmt(gerundetWert)}</span>
        </p>
      )}
      {offen && aufklappbar && (
        <div className="pb-2 pl-12 pr-1 space-y-1">
          {fehler && <p className="text-xs text-red-600 dark:text-red-400 py-1">{fehler}</p>}
          {isLoading ? (
            <p className="text-xs text-slate-400 dark:text-slate-500 py-1">Lade Posten...</p>
          ) : !posten?.length ? (
            <p className="text-xs text-slate-400 dark:text-slate-500 py-1">Keine Einzelposten gefunden.</p>
          ) : (
            // Index im Key: eine Rechnung ab dem Stichtag (Issue #497) kann im selben Monat mehrere
            // Posten mit gleicher quelle_id haben (Rechnung, Storno, Skonto)
            gefiltert.map((g, i) => (
              <div key={g.original.quelle + '-' + g.original.quelle_id + '-' + i} className={g.original.storniert ? 'opacity-60' : ''}>
                {postenZeile(g.original, false)}
                {g.gegenbuchung && postenZeile(g.gegenbuchung, true)}
              </div>
            ))
          )}
        </div>
      )}
    </div>
  )
}

function Abschnitt({ titel, children }: { titel: string; children: React.ReactNode }) {
  return (
    <div className="mb-4">
      <div className="bg-slate-100 dark:bg-slate-700 px-3 py-1.5 rounded-t text-xs font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">
        {titel}
      </div>
      <div className="bg-white dark:bg-slate-800 rounded-b border border-t-0 border-slate-200 dark:border-slate-700 px-4 divide-y divide-slate-100 dark:divide-slate-700">
        {children}
      </div>
    </div>
  )
}

export function UStVAPage() {
  const mxAuto = useMxAuto()
  const qc = useQueryClient()
  const now = new Date()
  const [modus, setModus] = useState<'monat' | 'quartal'>('quartal')
  const [modusInitialisiert, setModusInitialisiert] = useState(false)
  const [jahr, setJahr] = useState(now.getFullYear())
  const [monat, setMonat] = useState(now.getMonth() + 1)
  const [quartal, setQuartal] = useState(Math.ceil((now.getMonth() + 1) / 3))
  const [gespeichertMeldung, setGespeichertMeldung] = useState(false)
  const [exportFehler, setExportFehler] = useState<string | null>(null)
  const [pdfGeoeffnet, setPdfGeoeffnet] = useState(false)
  const [stornierteAusblenden, setStornierteAusblenden] = useState(false)
  // Manuelle Korrekturen für nicht-auto-berechnete KZs
  const [manuell, setManuell] = useState<Partial<Record<string, string>>>({})

  const zeitraum = modus === 'quartal'
    ? `${jahr}-Q${quartal}`
    : `${jahr}-${String(monat).padStart(2, '0')}`

  const { data: unt } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen })
  const { data: historie } = useQuery({ queryKey: ['ustva-historie'], queryFn: getUStVAHistorie })

  // Modus einmalig aus den Stammdaten übernehmen, sobald sie geladen sind - State beim Laden
  // direkt im Rendern anpassen statt per Effekt (kein Zusatz-Render)
  if (unt && !modusInitialisiert) {
    setModusInitialisiert(true)
    const r = unt.voranmeldungsrhythmus
    if (r === 'monat' || r === 'quartal') setModus(r)
  }

  const { data: ergebnis, isLoading, error } = useQuery({
    queryKey: ['ustva-berechnen', zeitraum],
    queryFn: () => berechneUStVA(zeitraum),
    // Issue #430: zusätzlich zu Kleinunternehmern auch bei Finanzamt-Befreiung (§18 Abs. 2
    // Satz 3 UStG, voranmeldungsrhythmus="keine") die Berechnung nicht unnötig anstoßen.
    // Issue #459: Kleinunternehmer trotzdem berechnen lassen - das Backend meldet für sie nur
    // §13b/ig. Erwerb und sonst "befreit".
    enabled: !!unt && (!!unt.ist_kleinunternehmer || unt.voranmeldungsrhythmus !== 'keine'),
  })

  const speichernMut = useMutation({
    mutationFn: speichereUStVA,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['ustva-historie'] })
      setGespeichertMeldung(true)
      setTimeout(() => setGespeichertMeldung(false), 3000)
    },
  })

  async function handleExport(format: 'pdf' | 'xml') {
    setExportFehler(null); setPdfGeoeffnet(false)
    try {
      if (format === 'xml') {
        await downloadUstvaXml(zeitraum)
      } else {
        await openUrl(await getUStVAPdfUrl(zeitraum))
        setPdfGeoeffnet(true)
      }
    } catch (e) {
      setExportFehler(e instanceof Error ? e.message : 'Export fehlgeschlagen')
    }
  }

  // Wert aus Ergebnis + manuelle Überschreibung
  function kzWert(nr: string): string {
    if (manuell[nr] !== undefined) return manuell[nr]!
    if (!ergebnis) return '0'
    return String(ergebnis[kzKey(nr)] ?? '0')
  }

  // Alle KZ zusammenbauen (auto + manuell) für Speichern
  function alleKZ() {
    const base: Record<string, string> = {}
    for (const [,nr] of KZ_META) base[`kz_${nr}`] = kzWert(nr)
    base['zahllast'] = berechneZahllast()
    return base
  }

  // Speichern braucht zusätzlich den Zeitraum (Pflichtfeld im Backend) - fehlte bisher, versteckt
  // hinter einem „as any“: jede gespeicherte Voranmeldung scheiterte mit einem Validierungsfehler
  function speicherDaten(): Parameters<typeof speichereUStVA>[0] {
    return { ...alleKZ(), zeitraum } as unknown as Parameters<typeof speichereUStVA>[0]
  }

  function berechneZahllast(): string {
    // kz_89/93/90 sind reine Bemessungsgrundlagen (feste Sätze 19%/7%/0% – die Steuer wird
    // bei festen Sätzen nicht separat gemeldet, siehe Backend-Kommentar). Für die Zahllast
    // hier aus BG × Satz ableiten, analog zur Backend-Berechnung (Issue #272).
    const steuerIge = parseFloat(kzWert('89') || '0') * 0.19 + parseFloat(kzWert('93') || '0') * 0.07
    const ust = ['83','88','98','47','85'].reduce((s, nr) => s + parseFloat(kzWert(nr) || '0'), 0) + steuerIge
    const vst = ['66','61','62','67'].reduce((s, nr) => s + parseFloat(kzWert(nr) || '0'), 0)
    return (ust - vst).toFixed(2)
  }

  const jahre = useBuchungsjahre()  // Issue #589: nur Jahre mit Buchungen + aktuelles
  const rhythmus = unt?.voranmeldungsrhythmus ?? 'quartal'

  // Abschnitte mit mindestens einem Nicht-Null-Wert für die Anzeige ermitteln
  function renderKZTabelle() {
    const gruppen: { abschnitt: string; zeilen: KZMeta[] }[] = []
    let aktGruppe: { abschnitt: string; zeilen: KZMeta[] } | null = null

    // Abschnitt aus KZ_META mitführen, auch über KZs ohne Wert hinweg - sonst landet z. B. KZ 43
    // unter „A.“, wenn im Zeitraum nur KZ 81 und KZ 43 belegt sind
    let metaAbschnitt = ''
    for (const meta of KZ_META) {
      const [abschnitt, nr] = meta
      if (abschnitt) metaAbschnitt = abschnitt
      const wert = parseFloat(kzWert(nr) || '0')
      if (wert === 0) continue

      const effAbschnitt: string = metaAbschnitt
      if (!aktGruppe || effAbschnitt !== aktGruppe.abschnitt) {
        aktGruppe = { abschnitt: effAbschnitt, zeilen: [] }
        gruppen.push(aktGruppe)
      }
      aktGruppe.zeilen.push(meta)
    }
    return gruppen
  }

  const zahllast = ergebnis ? berechneZahllast() : null
  const gruppen = ergebnis && !ergebnis.befreit ? renderKZTabelle() : []
  // Issue #428: die vom Backend mitgelieferte ELSTER-Voraussicht berücksichtigt nur die
  // automatisch berechneten KZs - bei einer manuellen Ergänzung (z.B. KZ 41 EU-Lieferungen)
  // wäre der Vergleich irreführend, da zahllast_elster_voraussichtlich die Ergänzung nicht kennt.
  const hatManuelleUeberschreibung = Object.values(manuell).some(v => v !== undefined && v !== '')
  return (
    <div className={`max-w-2xl ${mxAuto} px-6 py-8`}>
      <h1 className="text-2xl font-bold text-slate-800 dark:text-slate-100 mb-1">UStVA – Anzeigehilfe</h1>
      <p className="text-sm text-slate-500 dark:text-slate-400 mb-6">
        Berechnet Kennziffern aus deinen Journalbuchungen (Ist-Versteuerung).
        Trage die Beträge in{' '}
        <button type="button" onClick={() => openUrl('https://www.elster.de')}
          className="text-blue-600 dark:text-blue-400 hover:underline">ELSTER</button>{' '}
        ein oder gib sie an deinen Steuerberater.
      </p>

      {/* Zeitraum-Auswahl */}
      <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-4 mb-6">
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label className="block text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">Typ</label>
            <div className="flex rounded-lg border border-slate-200 dark:border-slate-600 overflow-hidden">
              {(['quartal', 'monat'] as const).map(m => (
                <button key={m} type="button" onClick={() => setModus(m)}
                  className={`px-3 py-1.5 text-sm font-medium transition-colors ${modus === m ? 'bg-blue-600 text-white' : 'text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700'}`}>
                  {m === 'quartal' ? 'Vierteljährlich' : 'Monatlich'}
                </button>
              ))}
            </div>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">Jahr</label>
            <select value={jahr} onChange={e => setJahr(Number(e.target.value))}
              className="border border-slate-200 dark:border-slate-600 rounded-lg px-2 py-1.5 text-sm bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100">
              {jahre.map(j => <option key={j} value={j}>{j}</option>)}
            </select>
          </div>
          {modus === 'quartal' ? (
            <div>
              <label className="block text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">Quartal</label>
              <select value={quartal} onChange={e => setQuartal(Number(e.target.value))}
                className="border border-slate-200 dark:border-slate-600 rounded-lg px-2 py-1.5 text-sm bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100">
                {[1,2,3,4].map(q => <option key={q} value={q}>Q{q}</option>)}
              </select>
            </div>
          ) : (
            <div>
              <label className="block text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">Monat</label>
              <select value={monat} onChange={e => setMonat(Number(e.target.value))}
                className="border border-slate-200 dark:border-slate-600 rounded-lg px-2 py-1.5 text-sm bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100">
                {MONATE.slice(1).map((m, i) => <option key={i+1} value={i+1}>{m}</option>)}
              </select>
            </div>
          )}
          {isLoading && (
            <span className="px-4 py-1.5 text-sm text-slate-500 dark:text-slate-400">Berechne…</span>
          )}
          {ergebnis && (
            <div className="flex items-center gap-2 ml-auto">
              <label className="flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={stornierteAusblenden}
                  onChange={e => setStornierteAusblenden(e.target.checked)}
                  className="accent-blue-600"
                />
                Stornierte ausblenden
              </label>
              <ExportButtons formats={hatManuelleUeberschreibung ? ['pdf'] : ['pdf', 'xml']} onExport={handleExport} />
              {hatManuelleUeberschreibung && <span className="text-xs text-amber-600 dark:text-amber-400">ELSTER-XML nur ohne manuelle Felder – trag sie direkt in Mein ELSTER ein.</span>}
              {pdfGeoeffnet && <span className="text-xs text-emerald-600 dark:text-emerald-400">✓ geöffnet</span>}
              {exportFehler && <span className="text-xs text-red-600 dark:text-red-400">{exportFehler}</span>}
              <button type="button" onClick={() => speichernMut.mutate(speicherDaten())}
                disabled={speichernMut.isPending || ergebnis.befreit}
                className="px-3 py-1.5 text-xs font-medium bg-slate-800 dark:bg-slate-600 text-white rounded-lg hover:bg-slate-700 disabled:opacity-40 transition-colors">
                {gespeichertMeldung ? '✓ Gespeichert' : 'Speichern'}
              </button>
            </div>
          )}
        </div>
        {rhythmus !== modus && (
          <p className="text-xs text-amber-600 dark:text-amber-400 mt-2">
            Hinweis: Einstellung ist <strong>{rhythmus === 'quartal' ? 'Vierteljährlich' : 'Monatlich'}</strong>.
          </p>
        )}
      </div>

      {error && (
        <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-xl p-4 mb-6 text-sm text-red-700 dark:text-red-300">
          {(error as Error).message}
        </div>
      )}

      {ergebnis && (
        <>
          <h2 className="font-semibold text-slate-700 dark:text-slate-200 mb-3">{zeitraumLabel(zeitraum)}</h2>

          <BuchungsPruefungHinweis von={ergebnis.von} bis={ergebnis.bis} />

          {ergebnis.hinweis && (
            <div className="bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-xl p-4 mb-4 text-sm text-amber-800 dark:text-amber-200">
              {ergebnis.hinweis}
            </div>
          )}

          {!ergebnis.befreit && (
            <>
              {/* Auto-berechnete Felder – nur mit Wert */}
              {gruppen.length === 0 ? (
                <p className="text-sm text-slate-400 dark:text-slate-500 mb-4">Keine Buchungen im Zeitraum.</p>
              ) : gruppen.map(({ abschnitt, zeilen }) => (
                <Abschnitt key={abschnitt} titel={abschnitt}>
                  {zeilen.map(([, nr, bezeichnung, istSteuer]) => (
                    <KZZeile key={nr} kz={nr} label={bezeichnung}
                      wert={kzWert(nr)} istSteuer={istSteuer} zeitraum={zeitraum}
                      gerundetWert={manuell[nr] === undefined ? ergebnis.gerundet?.[nr] : undefined}
                      stornierteAusblenden={stornierteAusblenden} />
                  ))}
                </Abschnitt>
              ))}

              {/* Manuelle Felder – nicht für Kleinunternehmer (melden nur §13b/ig. Erwerb, Issue #459) */}
              {!ergebnis.ist_kleinunternehmer && <details className="mb-4">
                <summary className="cursor-pointer text-xs font-medium text-slate-500 dark:text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 mb-2 select-none">
                  Manuelle Felder (Umsätze 0 %) ▸
                </summary>
                <div className="mt-2 bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 divide-y divide-slate-100 dark:divide-slate-700">
                  {KZ_META.filter(([,,, , auto]) => !auto).map(([, nr, bezeichnung]) => (
                    <div key={nr} className="flex items-center gap-3 px-4 py-2">
                      <span className="shrink-0 inline-flex items-center justify-center w-9 h-6 rounded text-xs font-bold text-white bg-slate-500 dark:bg-slate-600">
                        {nr}
                      </span>
                      <span className="flex-1 text-sm text-slate-600 dark:text-slate-300 text-xs">{bezeichnung}</span>
                      <input
                        type="number" step="0.01" min="0"
                        value={manuell[nr] ?? ''}
                        onChange={e => setManuell(m => ({ ...m, [nr]: e.target.value }))}
                        placeholder="0,00"
                        className="w-28 text-right text-sm border border-slate-200 dark:border-slate-600 rounded px-2 py-1 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100"
                      />
                    </div>
                  ))}
                </div>
              </details>}

              {/* Zahllast */}
              {zahllast !== null && (
                <Abschnitt titel="H. Vorauszahlung / Überschuss">
                  <KZZeile kz="—"
                    label={`${parseFloat(zahllast) < 0 ? 'Verbleibender Überschuss (Erstattung)' : 'Umsatzsteuer-Vorauszahlung'} (centgenau laut Buchhaltung)`}
                    wert={zahllast} bold />
                  {!hatManuelleUeberschreibung && ergebnis.zahllast_rundungsdifferenz !== undefined
                    && parseFloat(ergebnis.zahllast_rundungsdifferenz) !== 0 && (
                    <KZZeile kz="—"
                      label={`${parseFloat(ergebnis.zahllast_elster_voraussichtlich ?? '0') < 0 ? 'Verbleibender Überschuss (Erstattung)' : 'Umsatzsteuer-Vorauszahlung'} (voraussichtlich laut ELSTER)`}
                      wert={ergebnis.zahllast_elster_voraussichtlich ?? '0'} istSteuer />
                  )}
                </Abschnitt>
              )}

              {!hatManuelleUeberschreibung && ergebnis.zahllast_rundungsdifferenz !== undefined
                && parseFloat(ergebnis.zahllast_rundungsdifferenz) !== 0 && (
                <p className="text-xs text-amber-600 dark:text-amber-400 -mt-2 mb-4">
                  ELSTER erwartet Bemessungsgrundlagen in vollen Euro (§123 AO) und berechnet die
                  Steuer bei festen Sätzen daraus selbst – die tatsächliche ELSTER-Zahllast weicht
                  dadurch um {euroFmt(ergebnis.zahllast_rundungsdifferenz)} von der hier centgenau
                  nach deinen Buchungen berechneten ab. Das ist normal und kein Fehler.
                </p>
              )}

              <p className="text-xs text-slate-400 dark:text-slate-500 mt-2">
                Grundlage: Journalbuchungen {ergebnis.von} bis {ergebnis.bis} (Ist-Versteuerung).
                Felder mit grauem KZ-Chip sind manuell einzutragen.
              </p>
            </>
          )}
        </>
      )}

      {/* Historie */}
      {historie && historie.length > 0 && (
        <div className="mt-8">
          <h2 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide mb-3">
            Gespeicherte Voranmeldungen
          </h2>
          <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 divide-y divide-slate-100 dark:divide-slate-700 overflow-hidden">
            {historie.map(e => (
              <div key={e.zeitraum} className="flex items-center justify-between px-4 py-3">
                <div>
                  <span className="text-sm font-medium text-slate-700 dark:text-slate-200">{zeitraumLabel(e.zeitraum)}</span>
                  <span className="text-xs text-slate-400 dark:text-slate-500 ml-2">{e.zeitraum_typ}</span>
                </div>
                <span className={`text-sm font-medium tabular-nums ${e.zahllast < 0 ? 'text-green-600 dark:text-green-400' : 'text-slate-700 dark:text-slate-200'}`}>
                  {euroFmt(e.zahllast)}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
