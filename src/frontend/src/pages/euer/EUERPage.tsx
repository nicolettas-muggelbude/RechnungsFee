import { Fragment, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { berechneEUER, berechneEUERDetail, getEUERPdfUrl, getJournalBelegUrl, getUnternehmen, openUrl, type EUERErgebnis, type EUERDetailErgebnis, type EUERKatBuchung } from '../../api/client'
import { ExportButtons } from '../../components/ExportButtons'
import { OffeneAnschaffungenHinweis } from '../../components/OffeneAnschaffungenHinweis'
import { formatWirtschaftsjahrLabel } from '../../utils/wirtschaftsjahr'
import { useBuchungsjahre } from '../../hooks/useBuchungsjahre'
import { SelectFeld } from '@/components/SelectFeld'
import { Field, FieldLabel } from '@/components/ui/field'
import { PageContainer, PageHeader } from '@/components/page/page'
import { Button } from '@/components/button/components/button'
import { TitleCard } from '@/components/card/components/title-card'
import { TableCell, TableRow } from '@/components/table/components/table'
import { ZeilenTabelle, Zeile, SummenZeile, ErgebnisZeile } from '@/components/zeilen-tabelle'
import { HugeiconsIcon } from '@hugeicons/react'
import { ArrowUpRight01Icon, CreditCardIcon, Invoice01Icon } from '@hugeicons/core-free-icons'

const ABSCHNITT_LABEL: Record<string, string> = {
  A: 'A – Betriebseinnahmen',
  B: 'B – Betriebsausgaben',
  H: 'Entnahmen / Einlagen (nachrichtlich)',
}

function euroFmt(v: string | number): string {
  const n = typeof v === 'string' ? parseFloat(v) : v
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
}

function formatDatumKurz(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

/** Einzelposten einer Kategorie als Tabellenzeile: Rechnungs- und Zahlungsnummer mit Link. Storno-Gegenbuchungen
 *  werden als eingerückte Unterzeile direkt unter ihr Original gebündelt (Badge „storniert"
 *  am Original); mit stornierteAusblenden werden komplette Paare (Original + Gegenbuchung)
 *  zusammen ausgeblendet, nie einzeln - nur so summiert die Liste weiterhin zur Kategorie-Summe. */
function KatBuchungen({ buchungen, stornierteAusblenden }: { buchungen: EUERKatBuchung[]; stornierteAusblenden: boolean }) {
  const navigate = useNavigate()
  const [fehler, setFehler] = useState<string | null>(null)

  async function oeffneZahlungsbeleg(id: number) {
    setFehler(null)
    try { await openUrl(await getJournalBelegUrl(id)) }
    catch (e) { setFehler(e instanceof Error ? e.message : 'Zahlungsbeleg konnte nicht geöffnet werden') }
  }

  // Paarbildung: Gegenbuchung -> ihr Original (über storno_von_belegnr = Belegnr. des Originals)
  const eintraege = new Map(buchungen.map(b => [b.belegnr, b]))
  const gruppiert: { original: EUERKatBuchung; gegenbuchung: EUERKatBuchung | null }[] = []
  for (const b of buchungen) {
    if (b.ist_storno) {
      const original = b.storno_von_belegnr ? eintraege.get(b.storno_von_belegnr) : undefined
      if (original) {
        const paar = gruppiert.find(g => g.original === original)
        if (paar) paar.gegenbuchung = b
        else gruppiert.push({ original, gegenbuchung: b })
        continue
      }
      // Original nicht in derselben Kategorie/Zeitrums-Sicht (z. B. Storno in anderem Jahr):
      // Gegenbuchung bleibt als eigene Zeile sichtbar.
      gruppiert.push({ original: b, gegenbuchung: null })
    } else {
      gruppiert.push({ original: b, gegenbuchung: null })
    }
  }
  // Original hat die Gegenbuchung als Eigenschaft (storniert/storno_belegnr) - nachträglich verdrahten,
  // falls die Gegenbuchung im gleichen Durchlauf schon einer anderen Original-Referenz zugeordnet war
  for (const g of gruppiert) {
    if (!g.gegenbuchung && g.original.storniert && g.original.storno_belegnr) {
      g.gegenbuchung = eintraege.get(g.original.storno_belegnr) ?? null
    }
  }

  const sichtbar = stornierteAusblenden
    ? gruppiert.filter(g => !(g.original.storniert || (g.original.ist_storno && g.gegenbuchung == null)))
    : gruppiert

  if (sichtbar.length === 0) return null

  const zeile = (b: EUERKatBuchung, stornoVariante: boolean, durchgestrichen: boolean) => (
    <div key={`${b.id}-${stornoVariante}`} className={`flex items-center gap-2 py-0.5 text-[11px] ${stornoVariante ? 'pl-12' : 'pl-6'}`}>
      <span className="text-muted-foreground shrink-0 tabular-nums">{formatDatumKurz(b.datum)}</span>
      <span className={`min-w-0 flex-1 truncate ${durchgestrichen ? 'text-muted-foreground line-through' : 'text-muted-foreground'}`}>
        {b.beschreibung}
        {durchgestrichen && b.storno_belegnr && (
          <span className="ml-1.5 inline-block align-baseline rounded bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-400 text-[9px] px-1 py-px not-italic">
            storniert durch {b.storno_belegnr}
          </span>
        )}
      </span>
      <span className="shrink-0 flex items-center gap-1.5">
        {b.rechnung_id != null && b.rechnungsnummer && (
          <Button variant="ghost" size="xs"
            type="button"
            title="Zur Rechnung springen"
            onClick={() => navigate(`/rechnungen?open=${b.rechnung_id}`)}
          >
            <HugeiconsIcon icon={Invoice01Icon} size={12} />
            {b.rechnungsnummer}
            <HugeiconsIcon icon={ArrowUpRight01Icon} size={12} />
          </Button>
        )}
        <Button variant="ghost" size="xs"
          type="button"
          title="Zahlungsbeleg öffnen"
          onClick={() => oeffneZahlungsbeleg(b.id)}
          className="font-mono"
        >
          <HugeiconsIcon icon={CreditCardIcon} size={12} />
          {b.belegnr}
          <HugeiconsIcon icon={ArrowUpRight01Icon} size={12} />
        </Button>
      </span>
      <span className={`shrink-0 tabular-nums ${parseFloat(b.betrag) < 0 ? 'text-destructive' : 'text-muted-foreground'}`}>
        {euroFmt(b.betrag)}
      </span>
    </div>
  )

  return (
    <TableRow>
      <TableCell className="h-auto" />
      <TableCell colSpan={2} className="h-auto pl-8">
        <div className="pb-1.5">
          {fehler && <p className="text-destructive pb-1 pl-6 text-[10px]">{fehler}</p>}
          {sichtbar.map(g => (
            <div key={g.original.id} className={g.original.storniert ? 'opacity-60' : ''}>
              {zeile(g.original, false, g.original.storniert)}
              {g.gegenbuchung && zeile(g.gegenbuchung, true, false)}
            </div>
          ))}
        </div>
      </TableCell>
    </TableRow>
  )
}

export function EUERPage() {
  const now = new Date()
  const [jahr, setJahr] = useState(now.getFullYear() - (now.getMonth() < 3 ? 1 : 0))
  const [pdfFehler, setPdfFehler] = useState<string | null>(null)
  const [detailansicht, setDetailansicht] = useState(false)
  const [stornierteAusblenden, setStornierteAusblenden] = useState(false)
  const jahre = useBuchungsjahre()  // Issue #589: nur Jahre mit Buchungen + aktuelles
  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen })

  const { data: ergebnis, isLoading, error } = useQuery<EUERErgebnis>({
    queryKey: ['euer-berechnen', jahr],
    queryFn: () => berechneEUER(jahr),
  })

  const { data: detail } = useQuery<EUERDetailErgebnis>({
    queryKey: ['euer-kategorien', jahr],
    queryFn: () => berechneEUERDetail(jahr),
    enabled: detailansicht,
  })

  async function handlePdf() {
    setPdfFehler(null)
    try { await openUrl(await getEUERPdfUrl(jahr)) }
    catch (e: any) { setPdfFehler(e?.message ?? 'PDF-Export fehlgeschlagen') }
  }

  // Zeilen nach Abschnitt gruppieren
  const abschnitte = ergebnis
    ? Object.entries(
        ergebnis.zeilen.reduce<Record<string, typeof ergebnis.zeilen>>((acc, z) => {
          ;(acc[z.abschnitt] ??= []).push(z)
          return acc
        }, {})
      ).sort(([a], [b]) => a.localeCompare(b))
    : []

  // Detail-Index für schnellen Zugriff per Zeilen-Nr.
  const detailByZeile = detail
    ? Object.fromEntries(detail.zeilen.map(z => [z.zeile, z]))
    : {}

  return (
    <PageContainer>
      <PageHeader title="EÜR – Einnahmen-Überschuss-Rechnung" description="Berechnet aus Journalbuchungen nach Ist-Versteuerung (Zuflussprinzip). Anzeigehilfe für ELSTER oder Steuerberater." />

      {/* Jahresauswahl + PDF */}
      <TitleCard heading="Wirtschaftsjahr" headingAs="h2" contentClassName="flex items-center gap-4">
        <Field>
          <FieldLabel htmlFor="euerpage-wirtschaftsjahr">Wirtschaftsjahr</FieldLabel>
          <SelectFeld id="euerpage-wirtschaftsjahr" value={jahr} onChange={e => setJahr(Number(e.target.value))}>
            {jahre.map(j => <option key={j} value={j}>{formatWirtschaftsjahrLabel(j, unternehmen?.geschaeftsjahr_beginn)}</option>)}
          </SelectFeld>
        </Field>
        {isLoading && <span className="text-sm text-slate-500 dark:text-slate-400">Berechne…</span>}
        {ergebnis && (
          <div className="flex items-center gap-2 ml-auto">
            <button
              onClick={() => setDetailansicht(v => !v)}
              className={`px-3 py-1.5 text-xs font-medium border rounded-lg transition-colors ${
                detailansicht
                  ? 'bg-blue-600 border-blue-600 text-white hover:bg-blue-700'
                  : 'border-slate-200 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700'
              }`}>
              🔍 Aufschlüsselung
            </button>
            {detailansicht && (
              <label className="flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={stornierteAusblenden}
                  onChange={e => setStornierteAusblenden(e.target.checked)}
                  className="accent-blue-600"
                />
                Stornierte ausblenden
              </label>
            )}
            <ExportButtons formats={['pdf']} onExport={handlePdf} />
            {pdfFehler && <span className="text-xs text-red-600 dark:text-red-400">{pdfFehler}</span>}
          </div>
        )}
      </TitleCard>

      {error && (
        <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-xl p-4 mb-6 text-sm text-red-700 dark:text-red-300">
          {(error as Error).message}
        </div>
      )}

      {ergebnis && (
        <div className="space-y-4">
          {ergebnis.ist_kleinunternehmer && (
            <div className="bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 rounded-xl p-4 text-sm text-amber-800 dark:text-amber-200">
              Kleinunternehmer §19 UStG – Umsatzsteuer-Zeilen (15, 48) sind 0.
            </div>
          )}

          {/* Issue #470: Beträge auf unbekannten Zeilen fließen in keine Summe ein */}
          {(ergebnis.nicht_zugeordnet ?? []).map(nz => (
            <div key={nz.zeile} role="alert" className="bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-800 rounded-xl p-4 text-sm text-red-800 dark:text-red-200">
              <strong>Nicht in der Summe enthalten:</strong> {euroFmt(nz.betrag)} aus {nz.kategorien.length === 1 ? 'der Kategorie' : 'den Kategorien'} „{nz.kategorien.join('“, „')}“ stehen auf EÜR-Zeile {nz.zeile}, die RechnungsFee nicht kennt. Der Gewinn ist dadurch falsch. Ordne unter <strong>Stammdaten → Kategorien</strong> eine Zeile aus der Liste zu.
            </div>
          ))}

          {abschnitte.length === 0 && (
            <ZeilenTabelle titel="Betriebseinnahmen und -ausgaben" leerText={`Keine Buchungen für ${jahr} gefunden.`} />
          )}
          {abschnitte.map(([abschnitt, zeilen]) => (
            <ZeilenTabelle key={abschnitt} titel={ABSCHNITT_LABEL[abschnitt] ?? abschnitt} className="mb-0"
              fuss={abschnitt === 'A' ? (
                <SummenZeile label={`Summe Betriebseinnahmen (Z. ${ergebnis.zeile_summe_einnahmen})`}
                  wert={euroFmt(ergebnis.summe_einnahmen)} negativ={parseFloat(ergebnis.summe_einnahmen) < 0} />
              ) : abschnitt === 'B' ? (
                <SummenZeile label={`Summe Betriebsausgaben (Z. ${ergebnis.zeile_summe_ausgaben})`}
                  wert={euroFmt(ergebnis.summe_ausgaben)} negativ={parseFloat(ergebnis.summe_ausgaben) < 0} />
              ) : undefined}
            >
              {zeilen.map(z => {
                const d = detailByZeile[z.zeile]
                return (
                  <Fragment key={z.zeile}>
                    <Zeile nr={z.zeile} label={z.bezeichnung} wert={euroFmt(z.betrag)} negativ={parseFloat(z.betrag) < 0} />
                    {detailansicht && d && d.kategorien.map(k => (
                      <Fragment key={k.name}>
                        <TableRow>
                          <TableCell className="h-9" />
                          <TableCell className="text-muted-foreground h-9 pl-8 text-xs">{k.name}</TableCell>
                          <TableCell className={`h-9 text-right text-xs ${parseFloat(k.betrag) < 0 ? 'text-destructive' : 'text-muted-foreground'}`}>
                            {euroFmt(k.betrag)}
                          </TableCell>
                        </TableRow>
                        {/* Einzelposten: Rechnungsnummer (→ Rechnung) und Zahlungsnummer (→ Zahlungsbeleg) */}
                        <KatBuchungen buchungen={k.buchungen} stornierteAusblenden={stornierteAusblenden} />
                      </Fragment>
                    ))}
                  </Fragment>
                )
              })}
            </ZeilenTabelle>
          ))}

          {/* Issue #567: Gewinnermittlung – steuerfreie Einnahmen § 3 Nr. 26/26a wieder abziehen */}
          {parseFloat(ergebnis.abzug_steuerfrei) > 0 && (
            <div>
              <ZeilenTabelle titel="Ermittlung des Gewinns" className="mb-2">
                <Zeile label="Überschuss (Betriebseinnahmen − Betriebsausgaben)" wert={euroFmt(ergebnis.ueberschuss)}
                  negativ={parseFloat(ergebnis.ueberschuss) < 0} />
                <Zeile nr={ergebnis.zeile_steuerfrei}
                  label={<>
                    abzüglich steuerfreier Einnahmen nach § 3 Nr. 26, 26a, 26b EStG
                    <span className="text-muted-foreground block text-xs">
                      {ergebnis.steuerfrei_taetigkeiten.map(t =>
                        `${t.taetigkeit}: ${euroFmt(t.steuerfrei)} von ${euroFmt(t.einnahmen)} (Freibetrag ${euroFmt(t.freibetrag)})`
                      ).join(' · ')}
                    </span>
                  </>}
                  wert={`−${euroFmt(ergebnis.abzug_steuerfrei)}`} negativ />
              </ZeilenTabelle>
              <p className="text-muted-foreground px-1 text-xs">
                Der Freibetrag gilt je Person und Jahr für alle begünstigten Tätigkeiten zusammen. Hast du ihn schon anderweitig genutzt (z. B. als Arbeitnehmer im Verein), passe den Betrag in ELSTER an. Betriebsausgaben, die mit den steuerfreien Einnahmen zusammenhängen, sind nur abziehbar, soweit sie den Freibetrag übersteigen.
              </p>
            </div>
          )}

          {/* Gewinn / Verlust */}
          <ErgebnisZeile
            label={parseFloat(ergebnis.gewinn_verlust) >= 0 ? 'Gewinn' : 'Verlust'}
            wert={euroFmt(ergebnis.gewinn_verlust)}
            negativ={parseFloat(ergebnis.gewinn_verlust) < 0}
          />

          {/* Anlage AVEÜR – AfA automatisch oder Hinweis */}
          {parseFloat(ergebnis.aveur_afa) > 0 ? (
            <div className="bg-blue-50 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-800 rounded-xl p-4 text-sm text-blue-800 dark:text-blue-200">
              <strong>Anlage AVEÜR:</strong> AfA {ergebnis.jahr} ({euroFmt(ergebnis.aveur_afa)}) wurde automatisch aus dem Anlagenverzeichnis in Zeile {ergebnis.zeile_afa} eingetragen.
              {parseFloat(ergebnis.anlage_zugaenge) > 0 && (
                <span className="ml-1">Anlagezugänge {ergebnis.jahr}: {euroFmt(ergebnis.anlage_zugaenge)}.</span>
              )}
            </div>
          ) : ergebnis.offene_anschaffungen?.length ? null : parseFloat(ergebnis.anlage_zugaenge) > 0 ? (
            <div className="bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 rounded-xl p-4 text-sm text-amber-800 dark:text-amber-200">
              <strong>Anlagezugänge {ergebnis.jahr}:</strong> {euroFmt(ergebnis.anlage_zugaenge)} (KFZ, EDV o.ä.) – erfasse die Wirtschaftsgüter unter <strong>Auswertung → Anlage AVEÜR</strong>, damit die AfA automatisch in Zeile {ergebnis.zeile_afa} einfließt.
            </div>
          ) : null}

          {/* Issue #607: konkrete Käufe ohne Eintrag, mit direktem Weg ins Anlagenverzeichnis */}
          <OffeneAnschaffungenHinweis liste={ergebnis.offene_anschaffungen} />

          <p className="text-xs text-slate-400 dark:text-slate-500">
            Grundlage: Journalbuchungen {ergebnis.jahr} · Ist-Versteuerung (Zahlungsdatum).
          </p>
        </div>
      )}

    </PageContainer>
  )
}
