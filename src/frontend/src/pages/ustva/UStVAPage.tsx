import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  berechneUStVA, speichereUStVA, getUStVAHistorie, getUStVAPdfUrl, getUStVAPosten,
  getJournalBelegUrl, getUnternehmen, openUrl, downloadUstvaXml,
  type UStVAErgebnis, type UStVAPosten,
} from '../../api/client'
import { ExportButtons } from '../../components/ExportButtons'
import { useBuchungsjahre } from '../../hooks/useBuchungsjahre'
import { SelectFeld } from '@/components/SelectFeld'
import { Input } from '@/components/ui/input'
import { Field, FieldLabel } from '@/components/ui/field'
import { SegmentTabs } from '@/components/SegmentTabs'
import { CalendarRangeIcon, Calendar03Icon, ArrowDown01Icon, ArrowRight01Icon, ArrowUpRight01Icon, CreditCardIcon, Invoice01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { PageContainer, PageHeader } from '@/components/page/page'
import { Button } from '@/components/button/components/button'
import { TitleCard } from '@/components/card/components/title-card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/table/components/table'
import { TabelleLeer } from '@/components/tabelle-leer'
import { ZeilenTabelle, Zeile } from '@/components/zeilen-tabelle'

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
      className={`bg-muted/60 flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-xs ${istGegenbuchung ? 'ml-5' : ''}`}
    >
      <div className="min-w-0 truncate">
        <span className="text-muted-foreground mr-2 tabular-nums">{formatDatumKurz(p.datum)}</span>
        <span className={p.storniert ? 'text-muted-foreground line-through' : 'text-foreground'}>{p.beschreibung}</span>
        {p.storniert && p.storno_belegnr && (
          <span className="ml-1.5 inline-block align-baseline rounded bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-400 text-[9px] px-1 py-px">
            storniert durch {p.storno_belegnr}
          </span>
        )}
        {istGegenbuchung && p.storno_von_belegnr && (
          <span className="ml-1.5 inline-block align-baseline rounded bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-400 text-[9px] px-1 py-px">
            Storno zu {p.storno_von_belegnr}
          </span>
        )}
        {!istGegenbuchung && p.referenz && <span className="text-muted-foreground ml-1">({p.referenz})</span>}
      </div>
      <div className="flex items-center gap-2 shrink-0">
        <span className={`tabular-nums font-medium ${parseFloat(p.betrag) < 0 ? 'text-destructive' : 'text-foreground'}`}>{euroFmt(p.betrag)}</span>
        {p.rechnung_id != null && p.rechnungsnummer && (
          <Button variant="ghost" size="xs"
            type="button"
            title={`Zur Rechnung ${p.rechnungsnummer} springen`}
            onClick={(e) => { e.stopPropagation(); navigate(`/rechnungen?open=${p.rechnung_id}`) }}
          >
            <HugeiconsIcon icon={Invoice01Icon} size={12} />
            {p.rechnungsnummer}
            <HugeiconsIcon icon={ArrowUpRight01Icon} size={12} />
          </Button>
        )}
        {p.quelle === 'journal' && (
          <Button variant="ghost" size="xs"
            type="button"
            title="Zahlungsbeleg öffnen"
            onClick={(e) => { e.stopPropagation(); oeffneZahlungsbeleg(p.quelle_id) }}
            className="font-mono"
          >
            <HugeiconsIcon icon={CreditCardIcon} size={12} />
            {p.referenz}
            <HugeiconsIcon icon={ArrowUpRight01Icon} size={12} />
          </Button>
        )}
      </div>
    </div>
  )

  const betrag = n === 0 ? undefined : <span className={negativ ? 'text-success' : undefined}>{euroFmt(wert)}</span>

  return (
    <>
      <Zeile nr={kz} klein={istSteuer} hervorgehoben={bold} wert={betrag}
        label={aufklappbar ? (
          <button
            type="button"
            aria-expanded={offen}
            onClick={() => setOffen(o => !o)}
            className="inline-flex items-center gap-1.5 text-left select-none hover:underline"
          >
            {label}
            <HugeiconsIcon icon={ArrowDown01Icon} size={14}
              className={`text-muted-foreground shrink-0 transition-transform duration-200 ${offen ? 'rotate-180' : ''}`} />
          </button>
        ) : label}
      />
      {gerundetWert !== undefined && gerundetWert !== wert && (
        <TableRow>
          <TableCell />
          <TableCell colSpan={2} className="text-muted-foreground h-8 text-xs">
            ELSTER-Eingabewert (volle Euro, §123 AO): <span className="tabular-nums">{euroFmt(gerundetWert)}</span>
          </TableCell>
        </TableRow>
      )}
      {offen && aufklappbar && (
        <TableRow>
          <TableCell />
          <TableCell colSpan={2} className="h-auto">
            <div className="space-y-1 py-2">
              {fehler && <p className="text-destructive py-1 text-xs">{fehler}</p>}
              {isLoading ? (
                <p className="text-muted-foreground py-1 text-xs">Lade Posten...</p>
              ) : !posten?.length ? (
                <p className="text-muted-foreground py-1 text-xs">Keine Einzelposten gefunden.</p>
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
          </TableCell>
        </TableRow>
      )}
    </>
  )
}

export function UStVAPage() {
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
    <PageContainer>
      <PageHeader title="UStVA – Anzeigehilfe" description={<>Berechnet Kennziffern aus deinen Journalbuchungen (Ist-Versteuerung). Trage die Beträge in{' '}<Button variant="link" type="button" onClick={() => openUrl('https://www.elster.de')}
          className="h-auto p-0">ELSTER</Button>{' '}ein oder gib sie an deinen Steuerberater.</>} />

      {/* Zeitraum-Auswahl */}
      <TitleCard heading="Zeitraum" headingAs="h2">
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label className="block text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">Typ</label>
            <SegmentTabs
              value={modus}
              onChange={setModus}
              aria-label="Voranmeldungszeitraum"
              tabs={[
                { value: 'quartal', label: 'Vierteljährlich', icon: CalendarRangeIcon },
                { value: 'monat', label: 'Monatlich', icon: Calendar03Icon },
              ]}
            />
          </div>
          <Field>
            <FieldLabel htmlFor="ust-vapage-jahr">Jahr</FieldLabel>
            <SelectFeld id="ust-vapage-jahr" value={jahr} onChange={e => setJahr(Number(e.target.value))}>
              {jahre.map(j => <option key={j} value={j}>{j}</option>)}
            </SelectFeld>
          </Field>
          {modus === 'quartal' ? (
            <Field>
              <FieldLabel htmlFor="ust-vapage-quartal">Quartal</FieldLabel>
              <SelectFeld id="ust-vapage-quartal" value={quartal} onChange={e => setQuartal(Number(e.target.value))}>
                {[1,2,3,4].map(q => <option key={q} value={q}>Q{q}</option>)}
              </SelectFeld>
            </Field>
          ) : (
            <Field>
              <FieldLabel htmlFor="ust-vapage-monat">Monat</FieldLabel>
              <SelectFeld id="ust-vapage-monat" value={monat} onChange={e => setMonat(Number(e.target.value))}>
                {MONATE.slice(1).map((m, i) => <option key={i+1} value={i+1}>{m}</option>)}
              </SelectFeld>
            </Field>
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
              <ExportButtons formats={hatManuelleUeberschreibung ? ['pdf'] : ['pdf', 'xml']} onExport={handleExport} size="icon-sm" />
              {hatManuelleUeberschreibung && <span className="text-xs text-amber-600 dark:text-amber-400">ELSTER-XML nur ohne manuelle Felder – trag sie direkt in Mein ELSTER ein.</span>}
              {pdfGeoeffnet && <span className="text-xs text-emerald-600 dark:text-emerald-400">✓ geöffnet</span>}
              {exportFehler && <span className="text-xs text-red-600 dark:text-red-400">{exportFehler}</span>}
              <Button size="sm" type="button" onClick={() => speichernMut.mutate(speicherDaten())}
                disabled={speichernMut.isPending || ergebnis.befreit}>
                {gespeichertMeldung ? '✓ Gespeichert' : 'Speichern'}
              </Button>
            </div>
          )}
        </div>
        {rhythmus !== modus && (
          <p className="text-xs text-amber-600 dark:text-amber-400 mt-2">
            Hinweis: Einstellung ist <strong>{rhythmus === 'quartal' ? 'Vierteljährlich' : 'Monatlich'}</strong>.
          </p>
        )}
      </TitleCard>

      {error && (
        <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-xl p-4 mb-6 text-sm text-red-700 dark:text-red-300">
          {(error as Error).message}
        </div>
      )}

      {ergebnis && (
        <>
          <h2 className="font-semibold text-slate-700 dark:text-slate-200 mb-3">{zeitraumLabel(zeitraum)}</h2>

          {ergebnis.hinweis && (
            <div className="bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-xl p-4 mb-4 text-sm text-amber-800 dark:text-amber-200">
              {ergebnis.hinweis}
            </div>
          )}

          {!ergebnis.befreit && (
            <>
              {/* Auto-berechnete Felder – nur mit Wert */}
              {gruppen.length === 0 ? (
                <ZeilenTabelle nrKopf="Kz." titel="Kennzahlen" leerText="Keine Buchungen im Zeitraum." />
              ) : gruppen.map(({ abschnitt, zeilen }) => (
                <ZeilenTabelle key={abschnitt} nrKopf="Kz." titel={abschnitt}>
                  {zeilen.map(([, nr, bezeichnung, istSteuer]) => (
                    <KZZeile key={nr} kz={nr} label={bezeichnung}
                      wert={kzWert(nr)} istSteuer={istSteuer} zeitraum={zeitraum}
                      gerundetWert={manuell[nr] === undefined ? ergebnis.gerundet?.[nr] : undefined}
                      stornierteAusblenden={stornierteAusblenden} />
                  ))}
                </ZeilenTabelle>
              ))}

              {/* Manuelle Felder – nicht für Kleinunternehmer (melden nur §13b/ig. Erwerb, Issue #459) */}
              {!ergebnis.ist_kleinunternehmer && <details className="group mb-4">
                <summary className="text-muted-foreground hover:text-foreground mb-2 inline-flex cursor-pointer list-none items-center gap-1 px-1 text-xs font-medium select-none [&::-webkit-details-marker]:hidden">
                  Manuelle Felder (Umsätze 0 %)
                  <HugeiconsIcon icon={ArrowRight01Icon} size={14} className="transition-transform duration-200 group-open:rotate-90" />
                </summary>
                <ZeilenTabelle nrKopf="Kz." className="mt-2">
                  {KZ_META.filter(([,,, , auto]) => !auto).map(([, nr, bezeichnung]) => (
                    <Zeile key={nr} nr={nr} label={bezeichnung} klein
                      wert={<Input
                        type="number" step="0.01" min="0"
                        value={manuell[nr] ?? ''}
                        onChange={e => setManuell(m => ({ ...m, [nr]: e.target.value }))}
                        placeholder="0,00"
                        className="ml-auto w-28 text-right"
                      />} />
                  ))}
                </ZeilenTabelle>
              </details>}

              {/* Zahllast */}
              {zahllast !== null && (
                <ZeilenTabelle nrKopf="Kz." titel="H. Vorauszahlung / Überschuss">
                  <KZZeile kz="—"
                    label={`${parseFloat(zahllast) < 0 ? 'Verbleibender Überschuss (Erstattung)' : 'Umsatzsteuer-Vorauszahlung'} (centgenau laut Buchhaltung)`}
                    wert={zahllast} bold />
                  {!hatManuelleUeberschreibung && ergebnis.zahllast_rundungsdifferenz !== undefined
                    && parseFloat(ergebnis.zahllast_rundungsdifferenz) !== 0 && (
                    <KZZeile kz="—"
                      label={`${parseFloat(ergebnis.zahllast_elster_voraussichtlich ?? '0') < 0 ? 'Verbleibender Überschuss (Erstattung)' : 'Umsatzsteuer-Vorauszahlung'} (voraussichtlich laut ELSTER)`}
                      wert={ergebnis.zahllast_elster_voraussichtlich ?? '0'} istSteuer />
                  )}
                </ZeilenTabelle>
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
                Felder unter „Manuelle Felder“ sind manuell einzutragen.
              </p>
            </>
          )}
        </>
      )}

      {/* Historie */}
      {historie && (
        <section className="mt-8">
          <h2 className="text-foreground mb-2 px-1 text-sm font-medium">Gespeicherte Voranmeldungen</h2>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Zeitraum</TableHead>
                <TableHead>Art</TableHead>
                <TableHead className="text-right">Zahllast</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {historie.length === 0 && <TabelleLeer spalten={3} text="Noch keine Voranmeldungen gespeichert." />}
              {historie.map(e => (
                <TableRow key={e.zeitraum}>
                  <TableCell className="font-medium">{zeitraumLabel(e.zeitraum)}</TableCell>
                  <TableCell className="text-muted-foreground">{e.zeitraum_typ}</TableCell>
                  <TableCell className={`text-right font-medium ${e.zahllast < 0 ? 'text-success' : ''}`}>
                    {euroFmt(e.zahllast)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </section>
      )}
    </PageContainer>
  )
}
