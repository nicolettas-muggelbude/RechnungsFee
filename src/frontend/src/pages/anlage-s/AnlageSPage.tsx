import { Fragment, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { berechneAnlageS, getAnlageSPdfUrl, getUnternehmen, openUrl, type AnlageSErgebnis } from '../../api/client'
import { ExportButtons } from '../../components/ExportButtons'
import { formatWirtschaftsjahrLabel } from '../../utils/wirtschaftsjahr'
import { useBuchungsjahre } from '../../hooks/useBuchungsjahre'
import { SelectFeld } from '@/components/SelectFeld'
import { Field, FieldLabel } from '@/components/ui/field'
import { PageContainer, PageHeader } from '@/components/page/page'
import { TitleCard } from '@/components/card/components/title-card'
import { ZeilenTabelle, Zeile, ErgebnisZeile } from '@/components/zeilen-tabelle'

function euroFmt(v: string | number): string {
  const n = typeof v === 'string' ? parseFloat(v) : v
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(Math.abs(n))
}

export function AnlageSPage() {
  const now = new Date()
  const [jahr, setJahr] = useState(now.getFullYear() - (now.getMonth() < 3 ? 1 : 0))
  const jahre = useBuchungsjahre()  // Issue #589: nur Jahre mit Buchungen + aktuelles
  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen })

  const [pdfFehler, setPdfFehler] = useState<string | null>(null)

  async function handlePdf() {
    setPdfFehler(null)
    try { await openUrl(await getAnlageSPdfUrl(jahr)) }
    catch (e: any) { setPdfFehler(e?.message ?? 'PDF-Export fehlgeschlagen') }
  }

  const { data, isLoading, error } = useQuery<AnlageSErgebnis>({
    queryKey: ['anlage-s', jahr],
    queryFn: () => berechneAnlageS(jahr),
  })

  const gv = data ? parseFloat(data.gewinn_verlust) : 0
  const istGewinn = gv >= 0
  const stammdatenUnvollstaendig = data && (!data.steuernummer || !data.finanzamt || !data.berufsbezeichnung)

  return (
    <PageContainer>
      <PageHeader title="Anlage S – Einkünfte aus selbstständiger Arbeit" description={<>Anzeigehilfe für die Einkommensteuererklärung (§18 EStG) · Gewinn/Verlust aus der EÜR. Übertrage die Werte in{' '}<span className="text-blue-600 dark:text-blue-400">ELSTER</span>{' '}oder gib sie an deinen Steuerberater.</>} />
      {data?.taetigkeitsart === 'gemischt' && (
        <div className="mb-6 rounded-xl border border-amber-200 bg-amber-50 dark:border-amber-800 dark:bg-amber-950 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
          <strong>Hinweis:</strong> Du hast gemischte Tätigkeit (freiberuflich + gewerblich) angegeben. Die Anlage S gilt nur für den freiberuflichen Anteil (§18 EStG). Für gewerbliche Einkünfte ist zusätzlich die <strong>Anlage G</strong> auszufüllen.
        </div>
      )}

      {/* Jahresauswahl */}
      <TitleCard heading="Wirtschaftsjahr" headingAs="h2" contentClassName="flex items-center gap-4">
        <Field>
          <FieldLabel htmlFor="anlage-spage-wirtschaftsjahr">Wirtschaftsjahr</FieldLabel>
          <SelectFeld id="anlage-spage-wirtschaftsjahr"
            value={jahr}
            onChange={e => setJahr(Number(e.target.value))}
          >
            {jahre.map(j => <option key={j} value={j}>{formatWirtschaftsjahrLabel(j, unternehmen?.geschaeftsjahr_beginn)}</option>)}
          </SelectFeld>
        </Field>
        {isLoading && <span className="text-sm text-slate-500 dark:text-slate-400">Berechne…</span>}
        {data && !isLoading && (
          <div className="ml-auto flex items-center gap-2">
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

      {data && (
        <div className="space-y-0">

          {/* Persönliche Angaben */}
          <ZeilenTabelle titel="Persönliche Angaben" nrKopf="Nr." bezeichnungKopf="Angabe" wertKopf="Wert">
            <Zeile nr="Z. 1" label="Name, Vorname"
              wert={[data.nachname, data.vorname].filter(Boolean).join(', ') || undefined} />
            <Zeile label="Finanzamt" wert={data.finanzamt || undefined} />
            <Zeile nr="Z. 3" label="Steuernummer" wert={data.steuernummer || undefined} />
            <Zeile nr="Z. 4" label="Art der Tätigkeit (Berufsbezeichnung)" wert={data.berufsbezeichnung || undefined} />
          </ZeilenTabelle>

          {/* Laufende Einkünfte */}
          <ZeilenTabelle titel="Laufende Einkünfte (aus EÜR)" nrKopf="Nr.">
            <Zeile nr="KZ 100"
              label={istGewinn ? 'Gewinn aus freiberuflicher Tätigkeit' : 'Verlust aus freiberuflicher Tätigkeit'}
              wert={<>{!istGewinn && '− '}{euroFmt(gv)}</>}
              negativ={!istGewinn} />
          </ZeilenTabelle>

          {/* Issue #567: Einnahmen aus nebenberuflicher Tätigkeit (§ 3 Nr. 26/26a EStG) */}
          {data.nebentaetigkeiten.length > 0 && (
            <ZeilenTabelle titel="Einnahmen aus nebenberuflicher Tätigkeit" nrKopf="Nr." wertKopf="Wert"
              className="mb-1">
              {data.nebentaetigkeiten.map(n => (
                <Fragment key={n.zeile}>
                  <Zeile nr={`Z. ${n.zeile}`}
                    label={n.zeile === 57 ? 'aus der Tätigkeit als' : 'aus allen weiteren Tätigkeiten'}
                    wert={n.taetigkeit} />
                  <Zeile label={`Gesamtbetrag (KZ ${n.zeile === 57 ? 191 : 193})`} wert={euroFmt(n.einnahmen)} />
                  <Zeile label={`davon als steuerfrei behandelt (KZ ${n.zeile === 57 ? 192 : 194})`} wert={euroFmt(n.steuerfrei)} />
                </Fragment>
              ))}
            </ZeilenTabelle>
          )}
          {data.nebentaetigkeiten.length > 0 && (
            <p className="text-muted-foreground mb-4 px-1 text-xs">
              Zeilen nach Vordruck 2025. Der Gewinn oben ist bereits um den steuerfreien Teil gemindert. In ELSTER zusätzlich angeben, in welcher Zeile der steuerpflichtige Rest enthalten ist.
            </p>
          )}

          {/* KFZ */}
          {data.kfz_hinweise.length > 0 && (
            <ZeilenTabelle titel="KFZ – Privatnutzung" nrKopf="Nr." wertKopf="Wert">
              {data.kfz_hinweise.map((k, i) => (
                <Zeile key={i} nr="Z. 18"
                  label={`${k.bezeichnung}${k.kennzeichen ? ` (${k.kennzeichen})` : ''} – ${parseFloat(k.privat_anteil_prozent).toFixed(0)} % Privatanteil`}
                  wert="Betrag manuell ermitteln"
                />
              ))}
            </ZeilenTabelle>
          )}

          {/* Ergebnis */}
          <ErgebnisZeile
            label={istGewinn ? `Gewinn ${jahr} (ELSTER KZ 100)` : `Verlust ${jahr} (ELSTER KZ 100)`}
            wert={euroFmt(gv)}
            negativ={gv < 0}
          />

          {/* KFZ-Hinweis */}
          {data.kfz_hinweise.length > 0 && (
            <div className="bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 rounded-xl px-4 py-3 text-sm text-amber-800 dark:text-amber-200 mt-4">
              <strong>Zeile 18 – KFZ-Privatnutzung:</strong> Bei der <strong>1 %-Methode</strong> ist der geldwerte Vorteil in Zeile 18 einzutragen. Bei der <strong>Fahrtenbuchmethode</strong> oder der <strong>km-Pauschale</strong> (Privatfahrzeug) entfällt Zeile 18.
            </div>
          )}

          {/* Fehlende Stammdaten */}
          {stammdatenUnvollstaendig && (
            <div className="bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-xl px-4 py-3 text-sm text-blue-800 dark:text-blue-300 mt-4">
              Einige Felder sind leer.{' '}
              <a href="/unternehmen" className="underline font-medium">Einstellungen → Unternehmen</a>{' '}
              → Steuernummer, Finanzamt und Berufsbezeichnung hinterlegen.
            </div>
          )}

          <p className="text-xs text-slate-400 dark:text-slate-500 mt-4">
            Grundlage: EÜR {jahr} (Ist-Versteuerung / Zuflussprinzip) · Zeilen- und KZ-Nummern nach Anlage S {jahr}.
            Diese Anzeigehilfe ersetzt keine Steuerberatung.
          </p>
        </div>
      )}
    </PageContainer>
  )
}
