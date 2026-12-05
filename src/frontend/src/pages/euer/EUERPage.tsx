import { Fragment, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { berechneEUER, berechneEUERDetail, getEUERPdfUrl, getUnternehmen, openUrl, type EUERErgebnis, type EUERDetailErgebnis, type EUERKatBuchung } from '../../api/client'
import { KatBuchungen } from '../../components/KatBuchungen'
import { ExportButtons } from '../../components/ExportButtons'
import { OffeneAnschaffungenHinweis } from '../../components/OffeneAnschaffungenHinweis'
import { formatWirtschaftsjahrLabel } from '../../utils/wirtschaftsjahr'
import { useBuchungsjahre } from '../../hooks/useBuchungsjahre'
import { SelectFeld } from '@/components/SelectFeld'
import { Field, FieldLabel } from '@/components/ui/field'
import { PageContainer, PageHeader } from '@/components/page/page'
import { TitleCard } from '@/components/card/components/title-card'
import { TableCell, TableRow } from '@/components/table/components/table'
import { ZeilenTabelle, Zeile, SummenZeile, ErgebnisZeile } from '@/components/zeilen-tabelle'
import { HugeiconsIcon } from '@hugeicons/react'
import { Search01Icon } from '@hugeicons/core-free-icons'
import { Toggle } from '@/components/ui/toggle'

const ABSCHNITT_LABEL: Record<string, string> = {
  A: 'A – Betriebseinnahmen',
  B: 'B – Betriebsausgaben',
  H: 'Entnahmen / Einlagen (nachrichtlich)',
}

function euroFmt(v: string | number): string {
  const n = typeof v === 'string' ? parseFloat(v) : v
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
}

/** Einzelposten einer Kategorie als Tabellenzeile unter der Kategorie (Liste: components/KatBuchungen). */
function KatBuchungenZeile({ buchungen, stornierteAusblenden }: { buchungen: EUERKatBuchung[]; stornierteAusblenden: boolean }) {
  return (
    <TableRow>
      <TableCell className="h-auto" />
      <TableCell colSpan={2} className="h-auto pl-8">
        <KatBuchungen buchungen={buchungen} stornierteAusblenden={stornierteAusblenden} />
      </TableCell>
    </TableRow>
  )
}

/** Issue #617: Zeile 63 „nicht abziehbar“ (Kz 165) – nachrichtlich, nicht in der Summe. */
function BewirtungNichtAbziehbar({ ergebnis }: { ergebnis: EUERErgebnis }) {
  const betrag = parseFloat(ergebnis.bewirtung_nicht_abziehbar ?? '0')
  if (!betrag) return null
  return (
    <Zeile nr={ergebnis.zeile_bewirtung} label="Bewirtung nicht abziehbar (Kz 165) – nicht in der Summe" wert={euroFmt(betrag)} klein />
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
            <Toggle
              variant="outline"
              size="sm"
              pressed={detailansicht}
              onPressedChange={() => setDetailansicht(v => !v)}
            >
              <HugeiconsIcon icon={Search01Icon} />
              Aufschlüsselung
            </Toggle>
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
                        <KatBuchungenZeile buchungen={k.buchungen} stornierteAusblenden={stornierteAusblenden} />
                      </Fragment>
                    ))}
                    {z.zeile === ergebnis.zeile_bewirtung && <BewirtungNichtAbziehbar ergebnis={ergebnis} />}
                  </Fragment>
                )
              })}
              {/* Issue #617: ohne abziehbaren Teil fehlt die Zeile selbst - Hinweis trotzdem zeigen */}
              {abschnitt === 'B' && !zeilen.some(z => z.zeile === ergebnis.zeile_bewirtung) && (
                <BewirtungNichtAbziehbar ergebnis={ergebnis} />
              )}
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
