import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { berechneAnlageG, getAnlageGPdfUrl, getUnternehmen, openUrl, type AnlageGErgebnis } from '../../api/client'
import { ExportButtons } from '../../components/ExportButtons'
import { formatWirtschaftsjahrLabel } from '../../utils/wirtschaftsjahr'
import { useBuchungsjahre } from '../../hooks/useBuchungsjahre'
import { SelectFeld } from '@/components/SelectFeld'
import { Input } from '@/components/ui/input'
import { Field, FieldLabel } from '@/components/ui/field'
import { PageContainer, PageHeader } from '@/components/page/page'
import { TitleCard } from '@/components/card/components/title-card'
import { ZeilenTabelle, Zeile, ErgebnisZeile } from '@/components/zeilen-tabelle'

function euroFmt(v: string | number): string {
  const n = typeof v === 'string' ? parseFloat(v) : v
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(Math.abs(n))
}

export function AnlageGPage() {
  const now = new Date()
  const [jahr, setJahr] = useState(now.getFullYear() - (now.getMonth() < 3 ? 1 : 0))
  const jahre = useBuchungsjahre()  // Issue #589: nur Jahre mit Buchungen + aktuelles
  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen })
  const [messbetragInput, setMessbetragInput] = useState('')
  const [hebesatzInput, setHebesatzInput] = useState('')

  const [pdfFehler, setPdfFehler] = useState<string | null>(null)

  const { data, isLoading, error } = useQuery<AnlageGErgebnis>({
    queryKey: ['anlage-g', jahr],
    queryFn: () => berechneAnlageG(jahr),
  })

  const gewstGezahlt = data ? parseFloat(data.gewst_gezahlt) : 0
  // Richtwert aus EÜR-Schätzung als Vorschlagswert; wird mit echtem Bescheid-Wert überschrieben
  const richtwertMessbetrag = data ? parseFloat(data.gewst_messbetrag_approx) : 0
  const messbetrag = messbetragInput
    ? parseFloat(messbetragInput.replace(',', '.')) || 0
    : richtwertMessbetrag
  const hebesatz = parseFloat(hebesatzInput.replace(',', '.')) || 0
  // §35 EStG: anrechenbarer Betrag = Messbetrag × 4,0, aber max. tatsächlich gezahlte GewSt
  // tatsächlich gezahlte GewSt = Messbetrag × Hebesatz/100 → Deckelung wenn Hebesatz < 400 %
  const anrechnungsFaktor = hebesatz > 0 ? Math.min(4.0, hebesatz / 100) : 4.0
  const anrechnungsbetrag = messbetrag * anrechnungsFaktor

  const gv = data ? parseFloat(data.gewinn_verlust) : 0
  const istGewinn = gv >= 0
  const stammdatenUnvollstaendig = data && (!data.steuernummer || !data.finanzamt || !data.art_des_gewerbes)

  async function handlePdf() {
    setPdfFehler(null)
    try {
      // Direkt über die URL wie Anlage S/EÜR – eine blob:-URL zeigt in einem eigenen
      // Fenster unter Linux (WebKitGTK) nur eine weiße Seite (vgl. Issue #371).
      await openUrl(await getAnlageGPdfUrl(jahr, messbetrag, hebesatz))
    }
    catch (e: any) { setPdfFehler(e?.message ?? 'PDF-Export fehlgeschlagen') }
  }

  return (
    <PageContainer>
      <PageHeader title="Anlage G – Einkünfte aus Gewerbebetrieb" description={<>Anzeigehilfe für die Einkommensteuererklärung (§15 EStG) · Gewinn/Verlust aus der EÜR. Übertrage die Werte in{' '}<span className="text-blue-600 dark:text-blue-400">ELSTER</span>{' '}oder gib sie an deinen Steuerberater.</>} />
      {data?.taetigkeitsart === 'gemischt' && (
        <div className="mb-6 rounded-xl border border-amber-200 bg-amber-50 dark:border-amber-800 dark:bg-amber-950 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
          <strong>Hinweis:</strong> Du hast gemischte Tätigkeit angegeben. Die Anlage G gilt nur für den gewerblichen Anteil (§15 EStG). Für freiberufliche Einkünfte ist zusätzlich die <strong>Anlage S</strong> auszufüllen.
        </div>
      )}

      {/* Jahresauswahl */}
      <TitleCard heading="Wirtschaftsjahr" headingAs="h2" contentClassName="flex items-center gap-4 flex-wrap">
        <Field>
          <FieldLabel htmlFor="anlage-gpage-wirtschaftsjahr">Wirtschaftsjahr</FieldLabel>
          <SelectFeld id="anlage-gpage-wirtschaftsjahr"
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
            <Zeile nr="Z. 4" label="genaue Bezeichnung des Gewerbes" wert={data.art_des_gewerbes || undefined} />
          </ZeilenTabelle>

          {/* Laufende Einkünfte */}
          <ZeilenTabelle titel="Laufende Einkünfte (aus EÜR §4 Abs. 3 EStG)" nrKopf="Nr.">
            <Zeile nr={istGewinn ? 'KZ 10' : 'KZ 11'}
              label={istGewinn ? 'Gewinn 1. Betrieb' : 'Verlust 1. Betrieb'}
              wert={<>{!istGewinn && '− '}{euroFmt(gv)}</>}
              negativ={!istGewinn} />
          </ZeilenTabelle>

          {/* KFZ */}
          {data.kfz_hinweise.length > 0 && (
            <ZeilenTabelle titel="KFZ – Privatnutzung" nrKopf="Nr." wertKopf="Wert">
              {data.kfz_hinweise.map((k, i) => (
                <Zeile key={i}
                  label={`${k.bezeichnung}${k.kennzeichen ? ` (${k.kennzeichen})` : ''} – ${parseFloat(k.privat_anteil_prozent).toFixed(0)} % Privatanteil`}
                  wert="Betrag manuell ermitteln"
                />
              ))}
            </ZeilenTabelle>
          )}

          {/* Gewerbesteuer §35 EStG */}
          <ZeilenTabelle titel="Gewerbesteuer-Anrechnung §35 EStG" nrKopf="Nr." wertKopf="Wert">
            <Zeile label="Freibetrag Einzelunternehmer" wert="24.500,00 €" />
            {data.gewst_pflichtig ? (
              <>
                <Zeile nr="Z. 52"
                  label="Gewerbesteuer-Vorauszahlungen lt. Journal"
                  wert={gewstGezahlt > 0 ? euroFmt(gewstGezahlt) : undefined}
                />
                {/* Z.51 Messbetrag: Richtwert als Vorschlag, überschreibbar mit Bescheid-Wert */}
                <Zeile nr="Z. 51"
                  label={<>
                    Gewerbesteuer-Messbetrag (Z. 51)
                    {richtwertMessbetrag > 0 && !messbetragInput && (
                      <span className="text-muted-foreground ml-2 text-xs">
                        Schätzwert aus Jahresgewinn – optional mit Bescheid-Wert überschreiben
                      </span>
                    )}
                  </>}
                  wert={<Input
                    type="text"
                    inputMode="decimal"
                    placeholder={richtwertMessbetrag > 0 ? euroFmt(richtwertMessbetrag) : '0,00'}
                    value={messbetragInput}
                    onChange={e => setMessbetragInput(e.target.value)}
                    className="ml-auto w-28 text-right"
                  />}
                />
                {/* Hebesatz: optional, für korrekte §35-Deckelung bei Hebesatz < 400 % */}
                <Zeile
                  label={<>
                    Hebesatz der Gemeinde (%)
                    <span className="text-muted-foreground ml-2 text-xs">optional</span>
                  </>}
                  wert={<Input
                    type="text"
                    inputMode="decimal"
                    placeholder="z. B. 400"
                    value={hebesatzInput}
                    onChange={e => setHebesatzInput(e.target.value)}
                    className="ml-auto w-28 text-right"
                  />}
                />
                {messbetrag > 0 && hebesatz > 0 && (
                  <Zeile
                    label={`Anrechenbarer Betrag (Messbetrag × ${anrechnungsFaktor.toFixed(1).replace('.', ',')}, §35 EStG)`}
                    wert={euroFmt(anrechnungsbetrag)}
                  />
                )}
              </>
            ) : (
              <Zeile label="Gewinn unter Freibetrag – voraussichtlich keine Gewerbesteuer" />
            )}
          </ZeilenTabelle>

          {/* Ergebnis */}
          <ErgebnisZeile
            label={istGewinn ? `Gewinn ${jahr} (ELSTER KZ 10/11)` : `Verlust ${jahr} (ELSTER KZ 10/11)`}
            wert={euroFmt(gv)}
            negativ={gv < 0}
          />

          {/* KFZ-Hinweis */}
          {data.kfz_hinweise.length > 0 && (
            <div className="bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 rounded-xl px-4 py-3 text-sm text-amber-800 dark:text-amber-200 mt-4">
              <strong>KFZ-Privatnutzung:</strong> Bei der <strong>1 %-Methode</strong> ist der geldwerte Vorteil einzutragen. Bei der <strong>Fahrtenbuchmethode</strong> oder der <strong>km-Pauschale</strong> (Privatfahrzeug) entfällt dieser Eintrag.
            </div>
          )}

          {/* Gewerbesteuer-Hinweis */}
          {data.gewst_pflichtig && (
            <div className="bg-green-50 dark:bg-green-950/40 border border-green-200 dark:border-green-800 rounded-xl px-4 py-3 text-sm text-green-800 dark:text-green-200 mt-4">
              <strong>Gewerbesteuer-Messbetrag (Z. 51):</strong> Der vorausgefüllte Schätzwert ergibt sich aus dem Jahresgewinn geteilt durch 400 (ohne Hinzurechnungen/Kürzungen nach §§ 8, 9 GewStG) – ausreichend für eine Vorabschätzung. Gib zusätzlich den <strong>Hebesatz deiner Gemeinde</strong> ein, um den anrechenbaren Betrag nach §35 EStG zu berechnen. Liegt dir der <strong>Gewerbesteuer-Festsetzungsbescheid</strong> vor, kannst du den amtlichen Messbetrag eintragen, um das exakte Ergebnis zu erhalten.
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
            Grundlage: EÜR {jahr} (Ist-Versteuerung / Zuflussprinzip) · Zeilennummern nach Anlage G {jahr}.
            Diese Anzeigehilfe ersetzt keine Steuerberatung.
          </p>
        </div>
      )}
    </PageContainer>
  )
}
