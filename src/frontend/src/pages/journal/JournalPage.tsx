import { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { getJournal, getJournalJahre, getKategorien, getKassenbuchExportUrl, getJournalExportUrl, openUrl, type JournalEintrag, type Schnellbuchung } from '../../api/client'
import { BuchungForm } from './BuchungForm'
import { BuchungsHinweisDialog } from '../../components/BuchungsHinweisDialog'
import { TagesabschlussDialog } from './TagesabschlussDialog'
import { BuchungDetail } from './BuchungDetail'
import { SchnellbuchungenLeiste } from './SchnellbuchungenLeiste'
import { DateInput, DateRangeInput, MonthInput } from '../../components/DateInput'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/table/components/table'
import { TabelleLeer } from '@/components/tabelle-leer'
import { PageContainer, PageHeader } from '@/components/page/page'
import { ExportButtons } from '@/components/ExportButtons'
import { journalFilter } from '../../store/filterStore'
import { betragPasst, jahresAuswahl } from '../../utils/betragssuche'
import { Input } from '@/components/ui/input'
import { SelectFeld } from '@/components/SelectFeld'
import { SegmentTabs } from '@/components/SegmentTabs'
import { Toggle } from '@/components/ui/toggle'
import { Calendar03Icon, Calendar01Icon, CalendarAdd01Icon, Calendar04Icon, ArrowRight01Icon, ArrowUp01Icon, ArrowDown01Icon, Invoice03Icon, Link01Icon, LinkSquare02Icon, Cancel01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { Button } from '@/components/button/components/button'
import { Badge } from '@/components/status-badge/components/ui/badge'
import { SeitenPanel } from '@/components/seiten-panel'
import { useDetailBreite } from '../../hooks/useDetailBreite'
import { cn } from 'cn'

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

type FilterModus = 'monat' | 'datum' | 'zeitraum' | 'alle' | 'jahr'
const STORNOS_AUSBLENDEN_KEY = 'journal_stornos_ausblenden'

function heuteIso(): string {
  return new Date().toISOString().slice(0, 10)
}

export function JournalPage() {
  const navigate = useNavigate()

  // Filter: Lazy-Init aus Store → bleibt beim Navigieren erhalten bis Programmende
  const [filterModus, _setFilterModus] = useState<FilterModus>(() => journalFilter.modus)
  const setFilterModus = (m: FilterModus) => { journalFilter.modus = m; _setFilterModus(m) }

  const [monat, _setMonat] = useState<string>(() => journalFilter.monat)
  const setMonat = (m: string) => { journalFilter.monat = m; _setMonat(m) }

  const [datum, _setDatum] = useState<string>(() => journalFilter.datum)
  const setDatum = (d: string) => { journalFilter.datum = d; _setDatum(d) }

  const [datumVon, _setDatumVon] = useState<string>(() => journalFilter.datumVon)
  const setDatumVon = (d: string) => { journalFilter.datumVon = d; _setDatumVon(d) }

  const [datumBis, _setDatumBis] = useState<string>(() => journalFilter.datumBis)
  const setDatumBis = (d: string) => { journalFilter.datumBis = d; _setDatumBis(d) }

  const [art, _setArt] = useState<'' | 'Einnahme' | 'Ausgabe'>(() => journalFilter.art)
  const setArt = (a: '' | 'Einnahme' | 'Ausgabe') => { journalFilter.art = a; _setArt(a) }

  const [kategorieId, _setKategorieId] = useState<string>(() => journalFilter.kategorieId)
  const setKategorieId = (k: string) => { journalFilter.kategorieId = k; _setKategorieId(k) }

  const [zahlungsartTyp, _setZahlungsartTyp] = useState<'' | 'bar' | 'unbar'>(() => journalFilter.zahlungsartTyp)
  const setZahlungsartTyp = (z: '' | 'bar' | 'unbar') => { journalFilter.zahlungsartTyp = z; _setZahlungsartTyp(z) }

  const [nurBebuchte, _setNurBebuchte] = useState<boolean>(() => journalFilter.nurBebuchte)
  const setNurBebuchte = (v: boolean) => { journalFilter.nurBebuchte = v; _setNurBebuchte(v) }
  // Issue #565: Jahr wählbar statt fest das aktuelle Jahr, dazu Text-/Betragssuche
  const [jahr, _setJahr] = useState<number>(() => journalFilter.jahr)
  const setJahr = (j: number) => { journalFilter.jahr = j; _setJahr(j) }
  const [suche, _setSuche] = useState<string>(() => journalFilter.suche)
  const setSuche = (s: string) => { journalFilter.suche = s; _setSuche(s) }
  const [gruppeIdFilter, setGruppeIdFilter] = useState<number | null>(null)
  // Issue #602: stornierte Originale + Stornos nur in der Ansicht ausblenden (pro Gerät gespeichert,
  // Standard eingeblendet). Summen, Exporte und Korrektur-Kette bleiben vollständig.
  const [stornosAusblenden, _setStornosAusblenden] = useState<boolean>(() => {
    try { return localStorage.getItem(STORNOS_AUSBLENDEN_KEY) === '1' } catch { return false }
  })
  const setStornosAusblenden = (v: boolean) => {
    _setStornosAusblenden(v)
    try { localStorage.setItem(STORNOS_AUSBLENDEN_KEY, v ? '1' : '0') } catch {}
  }
  const [showBuchung, setShowBuchung] = useState(false)
  const [buchungsHinweis, setBuchungsHinweis] = useState<string | null>(null)  // Issue #497
  const [schnellbuchungWerte, setSchnellbuchungWerte] = useState<Schnellbuchung | null>(null)
  const [showAbschluss, setShowAbschluss] = useState(false)
  const [bearbeitenEintrag, setBearbeitenEintrag] = useState<JournalEintrag | null>(null)
  const [aktiverEintragId, setAktiverEintragId] = useState<number | null>(null)
  const detailBreite = useDetailBreite('journal')
  const [csvErfolg, setCsvErfolg] = useState<string | null>(null)

  const aktivesJahr = jahr

  // "+" öffnet "Neue Buchung" ohne Maus (Issue #356) - nur wenn kein Eingabefeld fokussiert
  // ist (sonst würde z.B. eine "+" im Notizfeld ungewollt den Dialog öffnen) und kein anderer
  // Dialog bereits offen ist.
  useEffect(() => {
    function handler(e: KeyboardEvent) {
      if (e.key !== '+') return
      if (showBuchung || showAbschluss || bearbeitenEintrag || aktiverEintragId !== null) return
      const el = document.activeElement as HTMLElement | null
      if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || el.isContentEditable)) return
      e.preventDefault()
      setSchnellbuchungWerte(null)
      setBearbeitenEintrag(null)
      setShowBuchung(true)
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [showBuchung, showAbschluss, bearbeitenEintrag, aktiverEintragId])

  function handleSchnellbuchung(preset: Schnellbuchung) {
    setSchnellbuchungWerte(preset)
    setBearbeitenEintrag(null)
    setShowBuchung(true)
  }

  function datumVorschlagFuerNeueBuchung(): string {
    const t = new Date().toISOString().slice(0, 10)
    if (filterModus === 'monat') return t.startsWith(monat) ? t : ''
    if (filterModus === 'datum') return datum === t ? t : ''
    if (filterModus === 'zeitraum') return datumVon <= t && t <= datumBis ? t : ''
    return t.startsWith(String(jahr)) ? t : '' // 'jahr' / 'alle' → gewähltes Jahr
  }

  const filterParams = filterModus === 'monat'
    ? { monat }
    : filterModus === 'datum'
      ? { datum_von: datum, datum_bis: datum }
      : filterModus === 'zeitraum'
        ? { datum_von: datumVon, datum_bis: datumBis }
        : { datum_von: `${aktivesJahr}-01-01`, datum_bis: `${aktivesJahr}-12-31` }

  function kassenbuchDatumsbereich(): { von: string; bis: string } {
    if (filterModus === 'monat') {
      const [y, m] = monat.split('-').map(Number)
      const von = `${y}-${String(m).padStart(2, '0')}-01`
      const letzterTag = new Date(y, m, 0).getDate()
      const bis = `${y}-${String(m).padStart(2, '0')}-${String(letzterTag).padStart(2, '0')}`
      return { von, bis }
    }
    if (filterModus === 'datum') return { von: datum, bis: datum }
    if (filterModus === 'zeitraum') return { von: datumVon, bis: datumBis }
    return { von: `${aktivesJahr}-01-01`, bis: `${aktivesJahr}-12-31` }
  }

  async function handleKassenbuchExport(format: 'pdf' | 'csv') {
    setCsvErfolg(null)
    const { von, bis } = kassenbuchDatumsbereich()
    const url = await getKassenbuchExportUrl(von, bis, format)
    await openUrl(url)
    if (format === 'csv') setCsvErfolg('Kassenbuch als CSV exportiert und in deinen Downloads gespeichert.')
  }

  async function handleJournalExport(format: 'pdf' | 'csv') {
    setCsvErfolg(null)
    const p: Parameters<typeof getJournalExportUrl>[0] = { format }
    if (filterModus === 'monat') {
      p.monat = monat
    } else if (filterModus === 'datum') {
      p.datum_von = datum
      p.datum_bis = datum
    } else if (filterModus === 'zeitraum') {
      p.datum_von = datumVon
      p.datum_bis = datumBis
    } else {
      p.datum_von = `${aktivesJahr}-01-01`
      p.datum_bis = `${aktivesJahr}-12-31`
    }
    if (art) p.art = art
    if (kategorieId) p.kategorie_id = Number(kategorieId)
    if (zahlungsartTyp) p.zahlungsart_typ = zahlungsartTyp
    const url = await getJournalExportUrl(p)
    await openUrl(url)
    if (format === 'csv') setCsvErfolg('Journal als CSV exportiert und in deinen Downloads gespeichert.')
  }

  const { data: eintraege, isLoading } = useQuery({
    // jahr gehört in den Schlüssel (Issue #603-Folgemeldung): sonst lud ein Jahreswechsel nichts neu
    queryKey: ['journal', filterModus, monat, datum, datumVon, datumBis, jahr, art, kategorieId, zahlungsartTyp, gruppeIdFilter],
    queryFn: () => gruppeIdFilter
      // Korrektur-Kette anzeigen: ignoriert Datum/Kategorie/Art-Filter bewusst, damit
      // Original+Storno+Neu auch bei abweichendem Datum vollstaendig sichtbar sind.
      ? getJournal({ gruppe_id: gruppeIdFilter })
      : getJournal({
          ...filterParams,
          art: art || undefined,
          kategorie_id: kategorieId ? Number(kategorieId) : undefined,
          zahlungsart_typ: zahlungsartTyp || undefined,
        }),
  })

  // Datum-/Belegdatum-Sortierung (Issue #357, erweitert um Belegdatum in #380) - Standard
  // "desc" entspricht der bisherigen Backend-Sortierung (neueste oben); "asc" für den
  // Vergleich mit Kontoauszügen, die chronologisch aufsteigend sortiert sind. Sekundär nach
  // id sortiert, damit die Reihenfolge bei gleichem Datum stabil bleibt (spiegelt die
  // Backend-Sortierung Journaleintrag.id.desc()). Buchungen ohne Rechnungsbezug haben kein
  // eigenes Belegdatum - beim Sortieren nach Belegdatum fällt das auf das Buchungsdatum
  // zurück, damit sie nicht willkürlich ans Ende/an den Anfang rutschen.
  const [sortSpalte, setSortSpalte] = useState<'datum' | 'belegdatum'>('datum')
  const [sortRichtung, setSortRichtung] = useState<'asc' | 'desc'>('desc')
  function toggleSort(spalte: 'datum' | 'belegdatum') {
    if (sortSpalte === spalte) setSortRichtung(r => r === 'asc' ? 'desc' : 'asc')
    else { setSortSpalte(spalte); setSortRichtung('desc') }
  }
  const eintraegeSortiert = eintraege
    ? [...eintraege].sort((a, b) => {
        const av = sortSpalte === 'belegdatum' ? (a.rechnung_datum ?? a.datum) : a.datum
        const bv = sortSpalte === 'belegdatum' ? (b.rechnung_datum ?? b.datum) : b.datum
        const cmp = av.localeCompare(bv)
        const richtung = sortRichtung === 'asc' ? 1 : -1
        return cmp !== 0 ? cmp * richtung : (a.id - b.id) * richtung
      })
    : eintraege

  // Issue #565: Suche in Beschreibung, Belegnummern, Rechnung, Kunde/Lieferant, Kategorie und Betrag
  const sucheText = suche.trim().toLowerCase()
  const eintraegeGefiltert = sucheText && eintraegeSortiert
    ? eintraegeSortiert.filter((e) =>
        [e.beschreibung, e.belegnr, e.externe_belegnr, e.rechnung_nr, e.kunde_name, e.lieferant_name,
         e.kategorie_name, e.storno_belegnr, e.storno_von_belegnr]
          .some((f) => (f ?? '').toLowerCase().includes(sucheText))
        || betragPasst(sucheText, e.brutto_betrag) || betragPasst(sucheText, e.netto_betrag))
    : eintraegeSortiert

  // Issue #602: Ausblenden gilt nicht in der Korrektur-Kette (dort soll alles sichtbar sein)
  const stornoAusgeblendet = (e: { storniert?: boolean; ist_storno?: boolean }) =>
    stornosAusblenden && gruppeIdFilter === null && (!!e.storniert || !!e.ist_storno)
  const eintraegeSichtbar = eintraegeGefiltert?.filter((e) => !stornoAusgeblendet(e))
  const anzahlAusgeblendet = (eintraegeGefiltert?.length ?? 0) - (eintraegeSichtbar?.length ?? 0)
  const aktiverEintrag = eintraegeSichtbar?.find((e) => e.id === aktiverEintragId) ?? null

  const gruppenWurzeln = new Set(
    (eintraege ?? []).map(e => e.gruppe_id).filter((g): g is number => g != null)
  )

  const { data: bebuchteJahre } = useQuery({ queryKey: ['journal', 'jahre'], queryFn: getJournalJahre })

  const { data: kategorien } = useQuery({
    queryKey: ['kategorien', nurBebuchte],
    queryFn: () => getKategorien(false, nurBebuchte),
  })

  const hatAktiveFilter = art !== '' || kategorieId !== '' || zahlungsartTyp !== '' || filterModus !== 'monat' || nurBebuchte || suche !== ''

  function resetFilter() {
    setArt('')
    setKategorieId('')
    setZahlungsartTyp('')
    setNurBebuchte(false)
    setSuche('')
    setJahr(new Date().getFullYear())
    setFilterModus('monat')
    setMonat(aktuellerMonat())
    setDatum(heuteIso())
    setDatumVon(heuteIso())
    setDatumBis(heuteIso())
  }

  function toggleEintrag(id: number) {
    setAktiverEintragId((prev) => (prev === id ? null : id))
  }

  const sumEinnahmen = (eintraegeGefiltert ?? []).reduce(
    (s, e) => e.art === 'Einnahme' ? s + parseFloat(e.brutto_betrag) : s, 0)
  const sumAusgaben = (eintraegeGefiltert ?? []).reduce(
    (s, e) => e.art === 'Ausgabe' ? s + parseFloat(e.brutto_betrag) : s, 0)
  const saldo = sumEinnahmen - sumAusgaben

  return (
    <PageContainer className="h-full">
      {/* Kopf + Filter – bleibt stehen */}
      <PageHeader
        title="Journal"
        actions={<>
          {/* Journal-Export immer, Kassenbuch nur bei „Nur Bar“ */}
          <ExportButtons
            onExport={handleJournalExport}
            zusatz={zahlungsartTyp === 'bar' ? { was: 'Kassenbuch', onExport: handleKassenbuchExport } : undefined}
          />
          <Button variant="outline" size="lg"
            onClick={() => setShowAbschluss(true)}
          >
            Tagesabschluss
          </Button>
          <Button size="lg"
            onClick={() => setShowBuchung(true)}
          >
            + Neue Buchung
          </Button>
          <SchnellbuchungenLeiste onAuswahl={handleSchnellbuchung} />
        </>}
      >
      {/* Filter */}
      <div className="flex flex-wrap gap-3 items-center">
        {/* Suche (Issue #565) – Strg+F fokussiert sie */}
        <Input
          type="search"
          data-search-input
          value={suche}
          onChange={(e) => setSuche(e.target.value)}
          placeholder="Suchen: Text, Belegnr., Betrag…"
          aria-label="Journal durchsuchen"
          className="min-w-[200px]"
        />
        {/* Modus-Umschalter */}
        <SegmentTabs<FilterModus>
          value={filterModus}
          onChange={setFilterModus}
          aria-label="Filtermodus"
          tabs={[
            { value: 'monat', label: 'Monat', icon: Calendar03Icon },
            { value: 'datum', label: 'Tag', icon: Calendar01Icon },
            { value: 'zeitraum', label: 'Zeitraum', icon: CalendarAdd01Icon },
            { value: 'alle', label: 'Jahr', icon: Calendar04Icon },
          ]}
        />

        {/* Datums-Eingabe je nach Modus */}
        {filterModus === 'monat' && (
          <MonthInput value={monat} onChange={setMonat} />
        )}
        {filterModus === 'alle' && (
          <SelectFeld
            value={jahr}
            onChange={(e) => setJahr(Number(e.target.value))}
            aria-label="Jahr"
          >
            {jahresAuswahl(bebuchteJahre, jahr).map((j) => <option key={j} value={j}>{j}</option>)}
          </SelectFeld>
        )}
        {filterModus === 'datum' && (
          <DateInput
            value={datum}
            onChange={setDatum}
          />
        )}
        {filterModus === 'zeitraum' && (
          <DateRangeInput von={datumVon} bis={datumBis} onChange={(v, b) => { setDatumVon(v); setDatumBis(b) }} />
        )}

        {/* Art */}
        <SelectFeld
          value={art}
          onChange={(e) => setArt(e.target.value as '' | 'Einnahme' | 'Ausgabe')}
        >
          <option value="">Alle Arten</option>
          <option value="Einnahme">Einnahmen</option>
          <option value="Ausgabe">Ausgaben</option>
        </SelectFeld>

        {/* Kategorie + Nur-bebuchte-Toggle als Button-Group */}
        <div className="flex">
          <SelectFeld
            value={kategorieId}
            onChange={(e) => setKategorieId(e.target.value)}
            className="rounded-l-lg border-r-0"
          >
            <option value="">Alle Kategorien</option>
            {(kategorien ?? []).map((k) => (
              <option key={k.id} value={k.id}>{k.name}</option>
            ))}
          </SelectFeld>
          <Toggle
            variant="outline"
            pressed={nurBebuchte}
            onPressedChange={() => { setNurBebuchte(!nurBebuchte); setKategorieId('') }}
            title="Nur Kategorien anzeigen, die mindestens eine Buchung haben"
            className="h-auto rounded-l-none"
          >
            Nur bebuchte
          </Toggle>
        </div>

        {/* Zahlungsart */}
        <SelectFeld
          value={zahlungsartTyp}
          onChange={(e) => setZahlungsartTyp(e.target.value as '' | 'bar' | 'unbar')}
        >
          <option value="">Bar &amp; Unbar</option>
          <option value="bar">Nur Bar</option>
          <option value="unbar">Nur Unbar</option>
        </SelectFeld>

        {/* Issue #602: stornierte Buchungen ausblenden (nur Ansicht) */}
        <Toggle
          variant="outline"
          pressed={stornosAusblenden}
          onPressedChange={() => setStornosAusblenden(!stornosAusblenden)}
          title="Stornierte Buchungen und ihre Stornos ausblenden. Summen, Exporte und die Korrektur-Kette bleiben vollständig."
        >
          Stornierte ausblenden
        </Toggle>

        {/* Reset */}
        {hatAktiveFilter && (
          <Button variant="outline" size="icon-sm"
            onClick={resetFilter}
            title="Filter zurücksetzen"
          >
            ✕
          </Button>
        )}

        {/* Summen: Saldo links, dann Zugänge/Abgänge über den jeweiligen Spalten */}
        {!!eintraegeGefiltert?.length && (
          <div className="ml-auto flex items-center text-sm">
            <span className="text-xs font-semibold text-slate-400 dark:text-slate-500 uppercase tracking-wide mr-1.5">Saldo</span>
            <span className={`font-bold mr-4 ${saldo >= 0 ? 'text-green-700 dark:text-green-400' : 'text-red-600 dark:text-red-400'}`}>
              {formatEuro(saldo)}
            </span>
            <div className="w-28 px-4 text-right font-medium text-green-600 dark:text-green-400">
              ↑ {formatEuro(sumEinnahmen)}
            </div>
            <div className="w-28 px-4 text-right font-medium text-red-600 dark:text-red-400">
              ↓ {formatEuro(sumAusgaben)}
            </div>
          </div>
        )}
      </div>
      </PageHeader>

      {csvErfolg && (
        <div className="shrink-0">
          <div className="flex items-center gap-3 bg-green-50 dark:bg-green-950 border border-green-200 dark:border-green-800 rounded-lg px-4 py-2.5 text-sm text-green-800 dark:text-green-300">
            <span className="shrink-0">✓</span>
            <span>{csvErfolg}</span>
            <button onClick={() => setCsvErfolg(null)} className="ml-auto text-green-600 dark:text-green-400 hover:text-green-800 dark:hover:text-green-200">✕</button>
          </div>
        </div>
      )}

      {anzahlAusgeblendet > 0 && (
        <div className="shrink-0">
          <div className="flex items-center gap-3 bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg px-4 py-2 text-sm text-slate-600 dark:text-slate-300">
            <span>
              {anzahlAusgeblendet === 1 ? '1 Buchung ist' : `${anzahlAusgeblendet} Buchungen sind`} ausgeblendet (stornierte Buchungen und ihre Stornos). Die Summen oben zählen sie weiterhin mit.
            </span>
            <Button variant="link" onClick={() => setStornosAusblenden(false)} className="h-auto p-0 ml-auto whitespace-nowrap">
              Einblenden
            </Button>
          </div>
        </div>
      )}

      {gruppeIdFilter !== null && (
        <div className="shrink-0">
          <div className="flex items-center gap-3 bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-lg px-4 py-2.5 text-sm text-blue-800 dark:text-blue-300">
            <HugeiconsIcon icon={Link01Icon} size={16} className="shrink-0" aria-hidden="true" />
            <span>Zeigt nur die Korrektur-Kette dieser Buchung – andere Filter (Datum/Kategorie/Art) sind währenddessen deaktiviert.</span>
            <Button variant="link" onClick={() => setGruppeIdFilter(null)} className="h-auto p-0 ml-auto">
              Zurücksetzen ✕
            </Button>
          </div>
        </div>
      )}

      {/* Tabelle – scrollbar */}
      <div className="flex-1 overflow-y-auto min-h-0">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead
              className="w-28 cursor-pointer select-none hover:text-foreground"
              onClick={() => toggleSort('datum')}
              title="Nach Buchungsdatum sortieren"
            >
              Datum {sortSpalte === 'datum' && <HugeiconsIcon icon={sortRichtung === 'asc' ? ArrowUp01Icon : ArrowDown01Icon} size={14} className="ml-0.5 inline align-[-2px]" aria-label={sortRichtung === 'asc' ? 'aufsteigend' : 'absteigend'} />}
            </TableHead>
            <TableHead
              className="w-28 cursor-pointer select-none hover:text-foreground"
              onClick={() => toggleSort('belegdatum')}
              title="Nach Belegdatum sortieren (Rechnungsdatum, sofern vorhanden)"
            >
              Belegdatum {sortSpalte === 'belegdatum' && <HugeiconsIcon icon={sortRichtung === 'asc' ? ArrowUp01Icon : ArrowDown01Icon} size={14} className="ml-0.5 inline align-[-2px]" aria-label={sortRichtung === 'asc' ? 'aufsteigend' : 'absteigend'} />}
            </TableHead>
            <TableHead className="w-36">Belegnr.</TableHead>
            <TableHead>Beschreibung</TableHead>
            <TableHead className="w-24">Zahlung</TableHead>
            <TableHead className="w-28 text-right">Einnahme</TableHead>
            <TableHead className="w-28 text-right">Ausgabe</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {/* Laden und Leerzustand als Zeile, die Spaltenköpfe bleiben sichtbar */}
          {isLoading ? (
            <TabelleLeer spalten={7} laedt text="Lade Buchungen…" />
          ) : !eintraegeSichtbar?.length ? (
            <TabelleLeer spalten={7} text={
              anzahlAusgeblendet > 0
                ? 'Im gewählten Zeitraum gibt es nur stornierte Buchungen, sie sind ausgeblendet.'
                : sucheText && eintraege?.length
                ? `Keine Buchung zu „${suche.trim()}“ im gewählten Zeitraum gefunden.`
                : 'Keine Buchungen gefunden.'
            } />
          ) : eintraegeSichtbar.map((e) => {
                const istAktiv = aktiverEintragId === e.id
                const bereitsStorniert = !!e.storniert
                const istStorno = !!e.ist_storno
                // Issue #424 Folgefund: eine Ausgabe ohne Vorsteuerabzug (Kleinunternehmer §19,
                // oder jede sonstige nicht abzugsfähige USt) zeigte trotzdem den irreführenden
                // Split "Netto + Vorsteuer X%" - als würde tatsächlich Vorsteuer abgezogen. Die
                // nicht erstattungsfähige USt ist für die Buchführung schlicht Teil der Ausgabe
                // (siehe EÜR/Dashboard-Fix), nicht separat ausgewiesen. Einnahme-Seite und
                // Storno-einer-Einnahme (konto_ust 1776/1771, art dabei "Ausgabe") bleiben
                // unverändert nach ust_betrag, da dort immer eine echte USt-Buchung vorliegt.
                const istAusgabeAufEinnahmeKonto = e.art === 'Ausgabe'
                  && (e.konto_ust_skr03 === '1776' || e.konto_ust_skr03 === '1771')
                const hatUst = (e.art === 'Einnahme' || istAusgabeAufEinnahmeKonto)
                  ? parseFloat(e.ust_betrag) > 0
                  : e.vorsteuerabzug && parseFloat(e.ust_betrag) > 0
                // Zellen haben die Kartenfarbe der Tabelle, darum die Hervorhebung auf den Zellen (!)
                const rowClass = `cursor-pointer select-none ${
                  istAktiv ? '[&>td]:bg-primary/10!' : istStorno ? 'opacity-60' : ''
                }`
                return (
                  <>
                    {/* Netto-Zeile */}
                    <TableRow key={e.id} onClick={() => toggleEintrag(e.id)} className={rowClass}>
                      <TableCell className="text-muted-foreground">{formatDatum(e.datum)}</TableCell>
                      <TableCell className="text-muted-foreground">{e.rechnung_datum ? formatDatum(e.rechnung_datum) : '–'}</TableCell>
                      <TableCell className="text-muted-foreground font-mono text-xs">
                        <HugeiconsIcon icon={ArrowRight01Icon} size={14} aria-hidden="true" className="mr-1 inline align-[-2px] opacity-60" />
                        {e.belegnr}
                      </TableCell>
                      <TableCell>
                        {e.beschreibung}
                        {e.rechnung_nr && e.rechnung_id && (
                          <button
                            type="button"
                            title="Zur Rechnung springen"
                            onClick={(ev) => { ev.stopPropagation(); navigate(`/rechnungen?open=${e.rechnung_id}`) }}
                            className="ml-2 inline-flex items-center gap-1 rounded-md bg-primary/10 px-1.5 py-0.5 text-xs text-primary transition-colors hover:bg-primary/20"
                          >
                            <HugeiconsIcon icon={Invoice03Icon} size={12} aria-hidden="true" />
                            {e.rechnung_nr}
                            <HugeiconsIcon icon={LinkSquare02Icon} size={12} aria-hidden="true" />
                          </button>
                        )}
                        {e.kategorie_name && (
                          <span className="ml-2 text-xs text-slate-400 dark:text-slate-500">· {e.kategorie_name}</span>
                        )}
                        {e.steuerbefreiung_grund && (
                          <span className="ml-2 text-xs text-slate-400 dark:text-slate-500">({e.steuerbefreiung_grund})</span>
                        )}
                        {bereitsStorniert && (
                          <span className="ml-2 text-xs bg-slate-100 dark:bg-slate-700 text-slate-400 dark:text-slate-500 rounded px-1">storniert</span>
                        )}
                        {(e.gruppe_id != null || gruppenWurzeln.has(e.id)) && (
                          <button
                            type="button"
                            title="Nur die Korrektur-Kette dieser Buchung anzeigen"
                            onClick={(ev) => { ev.stopPropagation(); setGruppeIdFilter(e.gruppe_id ?? e.id) }}
                            className="ml-2 inline-flex items-center gap-1 rounded-md bg-primary/10 px-1.5 py-0.5 text-xs text-primary transition-colors hover:bg-primary/20"
                          >
                            <HugeiconsIcon icon={Link01Icon} size={12} aria-hidden="true" />
                            Kette anzeigen
                          </button>
                        )}
                      </TableCell>
                      <TableCell className="text-muted-foreground">{e.zahlungsart}</TableCell>
                      <TableCell className="text-right font-medium text-green-600">
                        {e.art === 'Einnahme' ? formatEuro(hatUst ? e.netto_betrag : e.brutto_betrag) : ''}
                      </TableCell>
                      <TableCell className="text-right font-medium text-red-600">
                        {e.art === 'Ausgabe' ? formatEuro(hatUst ? e.netto_betrag : e.brutto_betrag) : ''}
                      </TableCell>
                    </TableRow>
                    {/* USt-Zeile */}
                    {hatUst && (
                      <TableRow key={`${e.id}-ust`} onClick={() => toggleEintrag(e.id)} className={`${rowClass} [&>td]:h-9`}>
                        <TableCell />
                        <TableCell />
                        <TableCell className="text-muted-foreground font-mono text-xs opacity-70">
                          {e.konto_ust_skr03 ?? ''}
                        </TableCell>
                        <TableCell className="text-muted-foreground text-xs italic">
                          {/* 1776/1771 = Umsatzsteuer-Konto (auch bei Forderungsausfall art='Ausgabe', Issue #113) */}
                          {(e.art === 'Einnahme' || e.konto_ust_skr03 === '1776' || e.konto_ust_skr03 === '1771')
                            ? `Umsatzsteuer ${e.ust_satz} %`
                            : `Vorsteuer ${e.ust_satz} %`}
                        </TableCell>
                        <TableCell />
                        <TableCell className="text-right text-xs font-medium text-green-600/80">
                          {e.art === 'Einnahme' ? formatEuro(e.ust_betrag) : ''}
                        </TableCell>
                        <TableCell className="text-right text-xs font-medium text-red-600/80">
                          {e.art === 'Ausgabe' ? formatEuro(e.ust_betrag) : ''}
                        </TableCell>
                      </TableRow>
                    )}
                  </>
                )
              })}
        </TableBody>
      </Table>
      </div>{/* Ende Tabellen-Wrapper */}

      {/* Buchungsdetails als eigene Karte rechts neben dem Seitenbereich */}
      {aktiverEintrag && (
        <SeitenPanel breite={detailBreite} className="shrink-0">
          <div className="min-h-0 flex-1 overflow-auto">
            <div className="flex shrink-0 flex-col px-5 pt-3 pb-4">
              <div className="flex justify-end">
                <Button onClick={() => setAktiverEintragId(null)} variant="ghost" size="icon" aria-label="Schließen" className="-mr-2">
                  <HugeiconsIcon icon={Cancel01Icon} size={18} />
                </Button>
              </div>
              <h2 className="text-foreground text-2xl font-normal tracking-tight">{aktiverEintrag.beschreibung}</h2>
              <p className="text-muted-foreground mt-0.5 text-xs tabular-nums">
                {formatDatum(aktiverEintrag.datum)} · <span className="font-mono">{aktiverEintrag.belegnr}</span>
              </p>
              <div className="mt-3 flex flex-wrap items-center gap-1.5">
                <Badge shape="rounded" variant={aktiverEintrag.art === 'Einnahme' ? 'success' : 'destructive'}>
                  {aktiverEintrag.art}
                </Badge>
                {aktiverEintrag.storniert && <Badge shape="rounded" variant="secondary">storniert</Badge>}
                {aktiverEintrag.ist_storno && <Badge shape="rounded" variant="destructive">Storno</Badge>}
              </div>
              <p className={cn(
                'mt-4 text-3xl leading-none font-semibold tracking-tight tabular-nums',
                aktiverEintrag.art === 'Einnahme' ? 'text-success' : 'text-destructive',
              )}>
                {formatEuro(aktiverEintrag.brutto_betrag)}
              </p>
            </div>
            {/* BuchungDetail rendert eine Tabellenzeile – hier in eine eigene Tabelle gesetzt und
                auf das Panel-Layout umgestellt (untereinander statt nebeneinander, ohne Zeilenrahmen) */}
            <table className="w-full text-sm [&_.gap-6]:flex-col [&_.gap-6]:gap-4 [&_.w-52]:w-full [&_td]:border-0 [&_td]:bg-transparent! [&_td]:px-5 [&_td]:pt-0 [&_td]:pb-5">
              <tbody>
                <BuchungDetail
                  key={aktiverEintrag.id}
                  eintrag={aktiverEintrag}
                  bereitsStorniert={!!aktiverEintrag.storniert}
                  onClose={() => setAktiverEintragId(null)}
                  onBearbeiten={(eintrag) => {
                    setAktiverEintragId(null)
                    setBearbeitenEintrag(eintrag)
                    setShowBuchung(true)
                  }}
                />
              </tbody>
            </table>
          </div>
        </SeitenPanel>
      )}

      {showBuchung && (
        <BuchungForm
          bearbeiten={bearbeitenEintrag ?? undefined}
          initialDatum={bearbeitenEintrag ? undefined : datumVorschlagFuerNeueBuchung()}
          initialWerte={schnellbuchungWerte ? {
            art: schnellbuchungWerte.art,
            zahlungsart: schnellbuchungWerte.zahlungsart,
            beschreibung: schnellbuchungWerte.beschreibung,
            kategorie_id: String(schnellbuchungWerte.kategorie_id),
          } : undefined}
          onClose={() => { setShowBuchung(false); setBearbeitenEintrag(null); setSchnellbuchungWerte(null) }}
          onSuccess={(_id, hinweis) => { setShowBuchung(false); setBearbeitenEintrag(null); setSchnellbuchungWerte(null); setBuchungsHinweis(hinweis ?? null) }}
        />
      )}
      {buchungsHinweis && (
        <BuchungsHinweisDialog text={buchungsHinweis} onClose={() => setBuchungsHinweis(null)} />
      )}
      {showAbschluss && (
        <TagesabschlussDialog
          onClose={() => setShowAbschluss(false)}
          onSuccess={() => setShowAbschluss(false)}
        />
      )}
    </PageContainer>
  )
}
