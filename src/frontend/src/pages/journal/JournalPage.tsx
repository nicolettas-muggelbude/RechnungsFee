import { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { getJournal, getJournalJahre, getKategorien, getKassenbuchExportUrl, getJournalExportUrl, openUrl, type JournalEintrag, type Schnellbuchung } from '../../api/client'
import { BuchungForm } from './BuchungForm'
import { BuchungsHinweisDialog } from '../../components/BuchungsHinweisDialog'
import { TagesabschlussDialog } from './TagesabschlussDialog'
import { BuchungDetail } from './BuchungDetail'
import { SchnellbuchungenLeiste } from './SchnellbuchungenLeiste'
import { DateInput } from '../../components/DateInput'
import { journalFilter } from '../../store/filterStore'
import { betragPasst, jahresAuswahl } from '../../utils/betragssuche'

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

// Issue #689: Gruppen im Kategorie-Filter (Kontenart → Überschrift), '' = unbekannte Kontenart
const FILTER_GRUPPEN: [string, string][] = [
  ['Erlös', 'Erlöse'],
  ['Aufwand', 'Betriebsausgaben'],
  ['Anlage', 'Investitionen'],
  ['Privat', 'Privat'],
  ['Neutral', 'Durchlaufende Posten'],
  ['', 'Sonstige'],
]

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
  const [kassenbuchLaedt, setKassenbuchLaedt] = useState(false)
  const [exportLaedt, setExportLaedt] = useState(false)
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
    setKassenbuchLaedt(true)
    setCsvErfolg(null)
    try {
      const { von, bis } = kassenbuchDatumsbereich()
      const url = await getKassenbuchExportUrl(von, bis, format)
      await openUrl(url)
      if (format === 'csv') setCsvErfolg('Kassenbuch als CSV exportiert und in deinen Downloads gespeichert.')
    } finally {
      setKassenbuchLaedt(false)
    }
  }

  async function handleJournalExport(format: 'pdf' | 'csv') {
    setExportLaedt(true)
    setCsvErfolg(null)
    try {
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
      if (suche.trim()) p.suche = suche.trim()  // Issue #687
      const url = await getJournalExportUrl(p)
      await openUrl(url)
      if (format === 'csv') setCsvErfolg('Journal als CSV exportiert und in deinen Downloads gespeichert.')
    } finally {
      setExportLaedt(false)
    }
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
    <div className="h-full flex flex-col">
      {/* Kopf + Filter – bleibt stehen */}
      <div className="shrink-0 px-6 pt-6 pb-4">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-2xl font-bold text-slate-800 dark:text-slate-100">Journal</h2>
        <div className="flex flex-wrap items-center gap-2">
          {/* Journal-Export immer sichtbar */}
          <div className="flex rounded-lg overflow-hidden border border-slate-300 dark:border-slate-600">
            <button
              onClick={() => handleJournalExport('pdf')}
              disabled={exportLaedt}
              title="Journal als PDF exportieren"
              className="px-3 py-2 text-sm text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50"
            >
              {exportLaedt ? '⏳' : '📄'} PDF
            </button>
            <div className="w-px bg-slate-300 dark:bg-slate-600" />
            <button
              onClick={() => handleJournalExport('csv')}
              disabled={exportLaedt}
              title="Journal als CSV exportieren"
              className="px-3 py-2 text-sm text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50"
            >
              CSV
            </button>
          </div>
          {zahlungsartTyp === 'bar' && (
            <div className="flex rounded-lg overflow-hidden border border-slate-300 dark:border-slate-600">
              <button
                onClick={() => handleKassenbuchExport('pdf')}
                disabled={kassenbuchLaedt}
                title="Kassenbuch als PDF exportieren"
                className="px-3 py-2 text-sm text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50"
              >
                {kassenbuchLaedt ? '⏳' : '📒'} Kassenbuch PDF
              </button>
              <div className="w-px bg-slate-300 dark:bg-slate-600" />
              <button
                onClick={() => handleKassenbuchExport('csv')}
                disabled={kassenbuchLaedt}
                title="Kassenbuch als CSV exportieren"
                className="px-3 py-2 text-sm text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50"
              >
                CSV
              </button>
            </div>
          )}
          <button
            onClick={() => setShowAbschluss(true)}
            className="border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg px-4 py-2 text-sm hover:bg-slate-50 dark:hover:bg-slate-800"
          >
            Tagesabschluss
          </button>
          <button
            onClick={() => setShowBuchung(true)}
            className="bg-blue-600 text-white rounded-lg px-4 py-2 text-sm font-medium hover:bg-blue-700"
          >
            + Neue Buchung
          </button>
          <SchnellbuchungenLeiste onAuswahl={handleSchnellbuchung} />
        </div>
      </div>

      {/* Filter */}
      <div className="flex flex-wrap gap-3 mb-4 items-center">
        {/* Suche (Issue #565) – Strg+F fokussiert sie */}
        <input
          type="search"
          data-search-input
          value={suche}
          onChange={(e) => setSuche(e.target.value)}
          placeholder="Suchen: Text, Belegnr., Betrag…"
          aria-label="Journal durchsuchen"
          className={`min-w-[200px] rounded-lg px-3 py-1.5 text-sm focus:outline-none border border-slate-300 dark:border-slate-600 dark:bg-slate-700 dark:text-slate-100 placeholder:text-slate-400 ${
            suche ? 'ring-2 ring-blue-500' : 'focus:ring-2 focus:ring-blue-500'
          }`}
        />
        {/* Modus-Umschalter */}
        <div className="flex rounded-lg border border-slate-300 dark:border-slate-600 overflow-hidden text-sm">
          {(['monat', 'datum', 'zeitraum', 'alle'] as FilterModus[]).map((m) => (
            <button
              key={m}
              onClick={() => setFilterModus(m)}
              className={`px-3 py-1.5 capitalize transition-colors ${
                filterModus === m
                  ? 'bg-blue-600 text-white'
                  : 'bg-white text-slate-600 hover:bg-slate-50 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700'
              }`}
            >
              {m === 'monat' ? 'Monat' : m === 'datum' ? 'Tag' : m === 'zeitraum' ? 'Zeitraum' : 'Jahr'}
            </button>
          ))}
        </div>

        {/* Datums-Eingabe je nach Modus */}
        {filterModus === 'monat' && (
          <input
            type="month"
            value={monat}
            onChange={(e) => setMonat(e.target.value)}
            className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
          />
        )}
        {filterModus === 'alle' && (
          <select
            value={jahr}
            onChange={(e) => setJahr(Number(e.target.value))}
            aria-label="Jahr"
            className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
          >
            {jahresAuswahl(bebuchteJahre, jahr).map((j) => <option key={j} value={j}>{j}</option>)}
          </select>
        )}
        {filterModus === 'datum' && (
          <DateInput
            value={datum}
            onChange={setDatum}
            className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
          />
        )}
        {filterModus === 'zeitraum' && (
          <div className="flex items-center gap-2">
            <DateInput
              value={datumVon}
              onChange={setDatumVon}
              className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
            />
            <span className="text-slate-400 dark:text-slate-500 text-sm">bis</span>
            <DateInput
              value={datumBis}
              min={datumVon}
              onChange={setDatumBis}
              className="border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100"
            />
          </div>
        )}

        {/* Art */}
        <select
          value={art}
          onChange={(e) => setArt(e.target.value as '' | 'Einnahme' | 'Ausgabe')}
          className={`rounded-lg px-3 py-1.5 text-sm focus:outline-none border border-slate-300 dark:border-slate-600 dark:bg-slate-700 dark:text-slate-100 transition-shadow ${
            art === 'Einnahme'
              ? 'ring-2 ring-green-500'
              : art === 'Ausgabe'
              ? 'ring-2 ring-red-500'
              : 'focus:ring-2 focus:ring-blue-500'
          }`}
        >
          <option value="">Alle Arten</option>
          <option value="Einnahme">Einnahmen</option>
          <option value="Ausgabe">Ausgaben</option>
        </select>

        {/* Kategorie + Nur-bebuchte-Toggle als Button-Group */}
        <div className="flex">
          <select
            value={kategorieId}
            onChange={(e) => setKategorieId(e.target.value)}
            className={`rounded-l-lg px-3 py-1.5 text-sm focus:outline-none border border-r-0 border-slate-300 dark:border-slate-600 dark:bg-slate-700 dark:text-slate-100 transition-shadow ${
              kategorieId !== ''
                ? 'ring-2 ring-blue-500'
                : 'focus:ring-2 focus:ring-blue-500'
            }`}
          >
            <option value="">Alle Kategorien</option>
            {/* Issue #689: nach Kontenart gruppiert, je Gruppe A–Z */}
            {FILTER_GRUPPEN.map(([art, label]) => {
              const liste = (kategorien ?? [])
                .filter((k) => (FILTER_GRUPPEN.some(([a]) => a === k.kontenart) ? k.kontenart : '') === art)
                .sort((a, b) => a.name.localeCompare(b.name, 'de'))
              return liste.length > 0 && (
                <optgroup key={art} label={label}>
                  {liste.map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}
                </optgroup>
              )
            })}
          </select>
          <button
            onClick={() => { setNurBebuchte(!nurBebuchte); setKategorieId('') }}
            title="Nur Kategorien anzeigen, die mindestens eine Buchung haben"
            className={`rounded-r-lg px-3 py-1.5 text-sm border transition-colors whitespace-nowrap ${
              nurBebuchte
                ? 'bg-blue-600 text-white border-blue-600'
                : 'border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700'
            }`}
          >
            Nur bebuchte
          </button>
        </div>

        {/* Zahlungsart */}
        <select
          value={zahlungsartTyp}
          onChange={(e) => setZahlungsartTyp(e.target.value as '' | 'bar' | 'unbar')}
          className={`rounded-lg px-3 py-1.5 text-sm focus:outline-none border border-slate-300 dark:border-slate-600 dark:bg-slate-700 dark:text-slate-100 transition-shadow ${
            zahlungsartTyp !== ''
              ? 'ring-2 ring-blue-500'
              : 'focus:ring-2 focus:ring-blue-500'
          }`}
        >
          <option value="">Bar &amp; Unbar</option>
          <option value="bar">Nur Bar</option>
          <option value="unbar">Nur Unbar</option>
        </select>

        {/* Issue #602: stornierte Buchungen ausblenden (nur Ansicht) */}
        <button
          onClick={() => setStornosAusblenden(!stornosAusblenden)}
          aria-pressed={stornosAusblenden}
          title="Stornierte Buchungen und ihre Stornos ausblenden. Summen, Exporte und die Korrektur-Kette bleiben vollständig."
          className={`rounded-lg px-3 py-1.5 text-sm border transition-colors whitespace-nowrap ${
            stornosAusblenden
              ? 'bg-blue-600 text-white border-blue-600'
              : 'border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700'
          }`}
        >
          Stornierte ausblenden
        </button>

        {/* Reset */}
        {hatAktiveFilter && (
          <button
            onClick={resetFilter}
            title="Filter zurücksetzen"
            className="border border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 rounded-lg px-2.5 py-1.5 text-sm hover:bg-slate-100 dark:hover:bg-slate-700 hover:text-slate-700 dark:hover:text-slate-200 transition-colors"
          >
            ✕
          </button>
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
      </div>{/* Ende Kopf+Filter */}

      {csvErfolg && (
        <div className="shrink-0 px-6 pb-3">
          <div className="flex items-center gap-3 bg-green-50 dark:bg-green-950 border border-green-200 dark:border-green-800 rounded-lg px-4 py-2.5 text-sm text-green-800 dark:text-green-300">
            <span className="shrink-0">✓</span>
            <span>{csvErfolg}</span>
            <button onClick={() => setCsvErfolg(null)} className="ml-auto text-green-600 dark:text-green-400 hover:text-green-800 dark:hover:text-green-200">✕</button>
          </div>
        </div>
      )}

      {anzahlAusgeblendet > 0 && (
        <div className="shrink-0 px-6 pb-3">
          <div className="flex items-center gap-3 bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg px-4 py-2 text-sm text-slate-600 dark:text-slate-300">
            <span>
              {anzahlAusgeblendet === 1 ? '1 Buchung ist' : `${anzahlAusgeblendet} Buchungen sind`} ausgeblendet (stornierte Buchungen und ihre Stornos). Die Summen oben zählen sie weiterhin mit.
            </span>
            <button onClick={() => setStornosAusblenden(false)} className="ml-auto text-blue-600 dark:text-blue-400 hover:text-blue-800 dark:hover:text-blue-200 font-medium whitespace-nowrap">
              Einblenden
            </button>
          </div>
        </div>
      )}

      {gruppeIdFilter !== null && (
        <div className="shrink-0 px-6 pb-3">
          <div className="flex items-center gap-3 bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-lg px-4 py-2.5 text-sm text-blue-800 dark:text-blue-300">
            <span className="shrink-0">🔗</span>
            <span>Zeigt nur die Korrektur-Kette dieser Buchung – andere Filter (Datum/Kategorie/Art) sind währenddessen deaktiviert.</span>
            <button onClick={() => setGruppeIdFilter(null)} className="ml-auto text-blue-600 dark:text-blue-400 hover:text-blue-800 dark:hover:text-blue-200 font-medium">
              Zurücksetzen ✕
            </button>
          </div>
        </div>
      )}

      {/* Tabelle – scrollbar */}
      <div className="flex-1 overflow-y-auto min-h-0 px-6 pb-6">
      <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 overflow-hidden">
        {isLoading ? (
          <p className="text-slate-400 dark:text-slate-500 text-sm p-5">Lade…</p>
        ) : !eintraegeSichtbar?.length ? (
          <p className="text-slate-400 dark:text-slate-500 text-sm p-5">
            {anzahlAusgeblendet > 0
              ? 'Im gewählten Zeitraum gibt es nur stornierte Buchungen, sie sind ausgeblendet.'
              : sucheText && eintraege?.length
              ? `Keine Buchung zu „${suche.trim()}“ im gewählten Zeitraum gefunden.`
              : 'Keine Buchungen gefunden.'}
          </p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-left">
                <th
                  className="px-4 py-3 text-xs font-semibold text-slate-500 dark:text-slate-400 w-28 cursor-pointer select-none hover:text-slate-700 dark:hover:text-slate-200"
                  onClick={() => toggleSort('datum')}
                  title="Nach Buchungsdatum sortieren"
                >
                  Datum {sortSpalte === 'datum' && (sortRichtung === 'asc' ? '↑' : '↓')}
                </th>
                <th
                  className="px-4 py-3 text-xs font-semibold text-slate-500 dark:text-slate-400 w-28 cursor-pointer select-none hover:text-slate-700 dark:hover:text-slate-200"
                  onClick={() => toggleSort('belegdatum')}
                  title="Nach Belegdatum sortieren (Rechnungsdatum, sofern vorhanden)"
                >
                  Belegdatum {sortSpalte === 'belegdatum' && (sortRichtung === 'asc' ? '↑' : '↓')}
                </th>
                <th className="px-4 py-3 text-xs font-semibold text-slate-500 dark:text-slate-400 w-36">Belegnr.</th>
                <th className="px-4 py-3 text-xs font-semibold text-slate-500 dark:text-slate-400">Beschreibung</th>
                <th className="px-4 py-3 text-xs font-semibold text-slate-500 dark:text-slate-400 w-24">Zahlung</th>
                <th className="px-4 py-3 text-xs font-semibold text-slate-500 dark:text-slate-400 text-right w-28">Einnahme</th>
                <th className="px-4 py-3 text-xs font-semibold text-slate-500 dark:text-slate-400 text-right w-28">Ausgabe</th>
              </tr>
            </thead>
            <tbody>
              {eintraegeSichtbar!.map((e) => {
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
                const rowClass = `border-b border-slate-100 dark:border-slate-700 cursor-pointer select-none transition-colors ${
                  istAktiv ? 'bg-blue-50 dark:bg-blue-950' : istStorno ? 'hover:bg-slate-50 dark:hover:bg-slate-700 opacity-60' : 'hover:bg-slate-50 dark:hover:bg-slate-700'
                }`
                return (
                  <>
                    {/* Netto-Zeile */}
                    <tr key={e.id} onClick={() => toggleEintrag(e.id)} className={rowClass}>
                      <td className="px-4 py-3 text-slate-500 dark:text-slate-400">{formatDatum(e.datum)}</td>
                      <td className="px-4 py-3 text-slate-500 dark:text-slate-400">{e.rechnung_datum ? formatDatum(e.rechnung_datum) : '–'}</td>
                      <td className="px-4 py-3 font-mono text-xs text-slate-400 dark:text-slate-500 flex items-center gap-1">
                        <span className={`inline-block w-3 text-slate-300 dark:text-slate-600 transition-transform ${istAktiv ? 'rotate-90' : ''}`}>▶</span>
                        {e.belegnr}
                      </td>
                      <td className="px-4 py-3 text-slate-700 dark:text-slate-200">
                        {e.beschreibung}
                        {e.rechnung_nr && e.rechnung_id && (
                          <button
                            type="button"
                            title="Zur Rechnung springen"
                            onClick={(ev) => { ev.stopPropagation(); navigate(`/rechnungen?open=${e.rechnung_id}`) }}
                            className="ml-2 text-xs bg-blue-50 dark:bg-blue-950 text-blue-600 dark:text-blue-400 rounded px-1.5 py-0.5 hover:bg-blue-100 dark:hover:bg-blue-900 transition-colors"
                          >
                            🧾 {e.rechnung_nr} ↗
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
                            className="ml-2 text-xs bg-blue-50 dark:bg-blue-950 text-blue-600 dark:text-blue-400 rounded px-1.5 py-0.5 hover:bg-blue-100 dark:hover:bg-blue-900 transition-colors"
                          >
                            🔗 Kette anzeigen
                          </button>
                        )}
                      </td>
                      <td className="px-4 py-3 text-slate-500 dark:text-slate-400">{e.zahlungsart}</td>
                      <td className="px-4 py-3 text-right font-medium text-green-600">
                        {e.art === 'Einnahme' ? formatEuro(hatUst ? e.netto_betrag : e.brutto_betrag) : ''}
                      </td>
                      <td className="px-4 py-3 text-right font-medium text-red-600">
                        {e.art === 'Ausgabe' ? formatEuro(hatUst ? e.netto_betrag : e.brutto_betrag) : ''}
                      </td>
                    </tr>
                    {/* USt-Zeile */}
                    {hatUst && (
                      <tr key={`${e.id}-ust`} onClick={() => toggleEintrag(e.id)} className={rowClass}>
                        <td className="px-4 py-2 text-slate-400 dark:text-slate-500 text-xs"></td>
                        <td className="px-4 py-2 text-slate-400 dark:text-slate-500 text-xs"></td>
                        <td className="px-4 py-2 font-mono text-xs text-slate-300 dark:text-slate-600">
                          {e.konto_ust_skr03 ?? ''}
                        </td>
                        <td className="px-4 py-2 text-xs text-slate-400 dark:text-slate-500 italic">
                          {/* 1776/1771 = Umsatzsteuer-Konto (auch bei Forderungsausfall art='Ausgabe', Issue #113) */}
                          {(e.art === 'Einnahme' || e.konto_ust_skr03 === '1776' || e.konto_ust_skr03 === '1771')
                            ? `Umsatzsteuer ${e.ust_satz} %`
                            : `Vorsteuer ${e.ust_satz} %`}
                        </td>
                        <td className="px-4 py-2"></td>
                        <td className="px-4 py-2 text-right text-xs font-medium text-green-500 dark:text-green-700">
                          {e.art === 'Einnahme' ? formatEuro(e.ust_betrag) : ''}
                        </td>
                        <td className="px-4 py-2 text-right text-xs font-medium text-red-500 dark:text-red-700">
                          {e.art === 'Ausgabe' ? formatEuro(e.ust_betrag) : ''}
                        </td>
                      </tr>
                    )}
                    {istAktiv && (
                      <BuchungDetail
                        key={`detail-${e.id}`}
                        eintrag={e}
                        bereitsStorniert={bereitsStorniert}
                        onClose={() => setAktiverEintragId(null)}
                        onBearbeiten={(eintrag) => {
                          setAktiverEintragId(null)
                          setBearbeitenEintrag(eintrag)
                          setShowBuchung(true)
                        }}
                      />
                    )}
                  </>
                )
              })}
            </tbody>
          </table>
        )}
      </div>
      </div>{/* Ende Tabellen-Wrapper */}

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
    </div>
  )
}
