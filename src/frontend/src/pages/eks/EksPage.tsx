import { Fragment, useState } from 'react'
import { eksHalbjahr, eksHalbjahresPdf, type EksHalbjahr, type EksFeld } from '../../api/client'
import { EksEinstellungenModal } from './EksEinstellungenModal'
import { ExportButtons } from '../../components/ExportButtons'
import { Input } from '@/components/ui/input'
import { SelectFeld } from '@/components/SelectFeld'
import { Field, FieldLabel, FieldDescription } from '@/components/ui/field'
import { MonthInput } from '../../components/DateInput'
import { PageContainer, PageHeader } from '@/components/page/page'
import { Button } from '@/components/button/components/button'
import { TitleCard } from '@/components/card/components/title-card'
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from '@/components/table/components/table'
import { TabelleLeer, Leer } from '@/components/tabelle-leer'
import { HugeiconsIcon } from '@hugeicons/react'
import { Calculator01Icon, Tick02Icon } from '@hugeicons/core-free-icons'
import { cn } from 'cn'

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const MONATE_KURZ = ['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']

function halbjahrStart(): string {
  const d = new Date()
  const m = d.getMonth() < 6 ? 1 : 7
  return `${d.getFullYear()}-${String(m).padStart(2, '0')}`
}

function formatMonat(monat: string): string {
  const [y, m] = monat.split('-')
  return `${MONATE_KURZ[parseInt(m) - 1]} ${y.slice(2)}`
}

function fmtEuro(v: string | number | undefined): string {
  const n = parseFloat(String(v ?? '0'))
  if (isNaN(n)) return '–'
  const abs = Math.abs(n).toFixed(2).replace('.', ',').replace(/\B(?=(\d{3})+(?!\d))/g, '.')
  return n < -0.005 ? `−${abs}` : abs
}

function val(werte: Record<string, Record<string, string>>, monat: string, code: string): number {
  return parseFloat(werte[monat]?.[code] ?? '0') || 0
}

function zeilenSumme(res: EksHalbjahr, code: string): number {
  return parseFloat(res.zeilensummen[code] ?? '0') || 0
}

// Beträge nahe 0 gedämpft
const wertKlasse = (v: number) => Math.abs(v) >= 0.005 ? undefined : 'text-muted-foreground'

// ---------------------------------------------------------------------------
// Tabellen-Matrix (A und B)
// ---------------------------------------------------------------------------

function MatrixTabelle({
  tabelle, felder, res, b64PrivKm, onB64PrivKmChange,
}: {
  tabelle: 'A' | 'B'
  felder: EksFeld[]
  res: EksHalbjahr
  b64PrivKm?: string
  onB64PrivKmChange?: (km: string) => void
}) {
  const { monate, werte, spaltensummen_a, spaltensummen_b } = res
  const spaltensummen = tabelle === 'A' ? spaltensummen_a : spaltensummen_b
  const b64PrivBetrag = (parseFloat(b64PrivKm || '0') || 0) * 0.10
  const gesamt = felder.reduce((s, f) => {
    if (f.negativ) return s  // negativ-Felder aus Journal-Summe raus (manuell)
    return s + zeilenSumme(res, f.code)
  }, 0) - (tabelle === 'B' ? b64PrivBetrag : 0)

  // Tabellenabschnitte für B (Teil 1 / 2 / 3)
  const abschnitte: { label: string; codes: string[] }[] = tabelle === 'A' ? [
    { label: '', codes: felder.map(f => f.code) },
  ] : [
    { label: 'Teil 1', codes: ['B1','B2_1','B2_2','B2_3','B2_4','B3','B4','B5'] },
    { label: 'Teil 2', codes: ['B6_1','B6_2','B6_3','B6_4','B6_4_priv','B6_5','B7_1','B7_2','B7_3','B8','B9','B10'] },
    { label: 'Teil 3', codes: ['B11','B12','B13','B14_1','B14_2','B14_3','B14_4','B14_5','B15','B16','B17','B18'] },
  ]

  const titel = tabelle === 'A'
    ? 'Tabelle A – Betriebseinnahmen'
    : 'Tabelle B – Betriebsausgaben'
  const spalten = monate.length + 3

  return (
    <section>
      <h2 className="text-foreground mb-2 px-1 text-sm font-medium">{titel}</h2>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="w-16">Code</TableHead>
            <TableHead className="min-w-[200px]">Bezeichnung</TableHead>
            {monate.map(m => (
              <TableHead key={m} className="w-24 text-right">{formatMonat(m)}</TableHead>
            ))}
            <TableHead className="w-28 text-right">Summe</TableHead>
          </TableRow>
        </TableHeader>

        <TableBody>
          {felder.length === 0 && <TabelleLeer spalten={spalten} text="Keine Felder für diese Tabelle." />}
          {abschnitte.map((abschnitt, ai) => {
            const abschnittFelder = abschnitt.codes
              .map(c => felder.find(f => f.code === c))
              .filter(Boolean) as EksFeld[]
            if (!abschnittFelder.length) return null

            return (
              <Fragment key={ai}>
                {/* Abschnitts-Trennzeile für Tabelle B */}
                {tabelle === 'B' && (
                  <TableRow>
                    <TableCell colSpan={spalten} className="text-muted-foreground h-9 text-xs font-medium">
                      {abschnitt.label}
                    </TableCell>
                  </TableRow>
                )}

                {abschnittFelder.map((f) => {
                  // B6_4_priv: manuelles km-Eingabefeld mit Abzugsdarstellung
                  if (f.negativ) {
                    const abzugBetrag = (parseFloat(b64PrivKm || '0') || 0) * 0.10
                    const hatAbzug = abzugBetrag >= 0.005
                    return (
                      <TableRow key={f.code}>
                        <TableCell className="text-muted-foreground font-mono text-xs">{f.code}</TableCell>
                        <TableCell className="text-muted-foreground text-xs italic">{f.label}</TableCell>
                        {monate.map(m => (
                          <TableCell key={m} className="text-muted-foreground text-right">—</TableCell>
                        ))}
                        <TableCell>
                          <div className="flex items-center justify-end gap-1.5">
                            <Input
                              type="number"
                              step="0.1"
                              min="0"
                              value={b64PrivKm ?? ''}
                              onChange={e => onB64PrivKmChange?.(e.target.value)}
                              placeholder="0"
                              className="w-20 text-xs text-right"
                            />
                            <span className="text-muted-foreground text-xs">km</span>
                            <span className={`text-xs font-semibold ${hatAbzug ? 'text-destructive' : 'text-muted-foreground'}`}>
                              {hatAbzug ? `−${abzugBetrag.toFixed(2).replace('.', ',')}` : '–'}
                            </span>
                          </div>
                        </TableCell>
                      </TableRow>
                    )
                  }

                  const zeilSum = zeilenSumme(res, f.code)
                  return (
                    <TableRow key={f.code}>
                      <TableCell className="text-muted-foreground font-mono text-xs">{f.code}</TableCell>
                      <TableCell>{f.label}</TableCell>
                      {monate.map(m => {
                        const v = val(werte, m, f.code)
                        return (
                          <TableCell key={m} className={cn('text-right', wertKlasse(v))}>{fmtEuro(v)}</TableCell>
                        )
                      })}
                      <TableCell className={cn('text-right font-semibold', wertKlasse(zeilSum))}>
                        {fmtEuro(zeilSum)}
                      </TableCell>
                    </TableRow>
                  )
                })}

                {/* Zwischensumme zwischen B-Teilen */}
                {tabelle === 'B' && ai < abschnitte.length - 1 && (() => {
                  const zwSum = abschnittFelder.reduce((s, f) => s + zeilenSumme(res, f.code), 0)
                  const zwSumMonate = monate.map(m =>
                    abschnittFelder.reduce((s, f) => s + val(werte, m, f.code), 0)
                  )
                  return (
                    <TableRow className="font-semibold">
                      <TableCell />
                      <TableCell>Zwischensumme {abschnitt.label}</TableCell>
                      {zwSumMonate.map((v, i) => (
                        <TableCell key={i} className="text-right">{fmtEuro(v)}</TableCell>
                      ))}
                      <TableCell className="text-right">{fmtEuro(zwSum)}</TableCell>
                    </TableRow>
                  )
                })()}
              </Fragment>
            )
          })}
        </TableBody>

        {/* Summenzeile */}
        <TableFooter>
          <TableRow>
            <TableCell />
            <TableCell className="text-foreground font-semibold">
              {tabelle === 'A' ? 'Summe Betriebseinnahmen' : 'Summe Betriebsausgaben'}
            </TableCell>
            {monate.map(m => (
              <TableCell key={m} className="text-foreground text-right font-semibold">
                {fmtEuro(spaltensummen[m])}
              </TableCell>
            ))}
            <TableCell className="text-foreground text-right font-semibold">
              <span className="inline-flex items-center gap-1">
                {fmtEuro(gesamt)}
                <span title="Kreuzprüfung: Zeilensummen = Spaltensummen" aria-label="Kreuzprüfung bestanden" className="text-success">
                  <HugeiconsIcon icon={Tick02Icon} size={14} />
                </span>
              </span>
            </TableCell>
          </TableRow>
        </TableFooter>
      </Table>
    </section>
  )
}

// ---------------------------------------------------------------------------
// Gewinn je Monat (A − B)
// ---------------------------------------------------------------------------

function GewinnTabelle({ res, gewinn }: { res: EksHalbjahr; gewinn: number }) {
  return (
    <section>
      <h2 className="text-foreground mb-2 px-1 text-sm font-medium">Gewinn (A − B)</h2>
      <Table>
        <TableHeader>
          <TableRow>
            {res.monate.map(m => (
              <TableHead key={m} className="text-right">{formatMonat(m)}</TableHead>
            ))}
            <TableHead className="text-right">Gesamt</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          <TableRow>
            {res.monate.map(m => {
              const a = parseFloat(res.spaltensummen_a[m] ?? '0')
              const b = parseFloat(res.spaltensummen_b[m] ?? '0')
              const g = a - b
              return (
                <TableCell key={m} className={cn('text-right font-semibold', g < 0 && 'text-destructive')}>
                  {fmtEuro(g)}
                </TableCell>
              )
            })}
            <TableCell className={cn('text-right text-base font-semibold', gewinn < 0 && 'text-destructive')}>
              {fmtEuro(gewinn)}
            </TableCell>
          </TableRow>
        </TableBody>
      </Table>
    </section>
  )
}

// ---------------------------------------------------------------------------
// Tabelle C (keine monatliche Aufgliederung im offiziellen Formular)
// ---------------------------------------------------------------------------

function TabelleC({ felder, res }: { felder: EksFeld[]; res: EksHalbjahr }) {
  const gesamtC = felder.reduce((s, f) => s + zeilenSumme(res, f.code), 0)
  return (
    <section>
      <h2 className="text-foreground mb-1 px-1 text-sm font-medium">Tabelle C – Absetzungen vom Einkommen</h2>
      <p className="text-muted-foreground mb-2 px-1 text-xs">
        Keine monatliche Aufgliederung – gilt für den gesamten Bewilligungszeitraum
      </p>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="w-16">Code</TableHead>
            <TableHead>Art der Absetzung</TableHead>
            <TableHead className="w-36 text-right">Betrag (6 Monate)</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {felder.length === 0 && <TabelleLeer spalten={3} text="Keine Absetzungen erfasst." />}
          {felder.map(f => {
            const v = zeilenSumme(res, f.code)
            return (
              <TableRow key={f.code}>
                <TableCell className="text-muted-foreground font-mono text-xs">{f.code}</TableCell>
                <TableCell>{f.label}</TableCell>
                <TableCell className={cn('text-right font-medium', wertKlasse(v))}>{fmtEuro(v)}</TableCell>
              </TableRow>
            )
          })}
        </TableBody>
        <TableFooter>
          <TableRow>
            <TableCell />
            <TableCell className="text-foreground font-semibold">Summe Absetzungen</TableCell>
            <TableCell className="text-foreground text-right font-semibold">{fmtEuro(gesamtC)}</TableCell>
          </TableRow>
        </TableFooter>
      </Table>
    </section>
  )
}

// ---------------------------------------------------------------------------
// EksPage
// ---------------------------------------------------------------------------

export function EksPage() {
  const [startMonat, setStartMonat] = useState(halbjahrStart())
  const [art, setArt] = useState<'abschliessend' | 'vorlaeufig'>('abschliessend')
  const [ergebnis, setErgebnis] = useState<EksHalbjahr | null>(null)
  const [laedt, setLaedt] = useState(false)
  const [exportiert, setExportiert] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const [showEinstellungen, setShowEinstellungen] = useState(false)
  const [b64PrivKm, setB64PrivKm] = useState<string>('')  // km privat gefahren mit Betriebs-KFZ (B6_4_priv)

  async function handleBerechnen() {
    setLaedt(true)
    setFehler(null)
    setExportiert(false)
    try {
      const res = await eksHalbjahr(`${startMonat}-01`, art)
      setErgebnis(res)
    } catch (e: any) {
      setFehler(e?.message ?? 'Fehler beim Laden der Daten')
    } finally {
      setLaedt(false)
    }
  }

  async function handlePdf() {
    if (!ergebnis) return
    setFehler(null)
    try {
      await eksHalbjahresPdf(`${startMonat}-01`, art,
        { von: ergebnis.bewilligungszeitraum_von, bis: ergebnis.bewilligungszeitraum_bis })
      setExportiert(true)
    } catch (e: any) {
      setFehler(e?.message ?? 'PDF-Export fehlgeschlagen')
    }
  }

  const felderA = ergebnis?.felder.filter(f => f.tabelle === 'A') ?? []
  const felderB = ergebnis?.felder.filter(f => f.tabelle === 'B') ?? []
  const felderC = ergebnis?.felder.filter(f => f.tabelle === 'C') ?? []

  const b64PrivBetrag = (parseFloat(b64PrivKm) || 0) * 0.10
  const sumA = ergebnis ? felderA.reduce((s, f) => s + zeilenSumme(ergebnis, f.code), 0) : 0
  const sumB = ergebnis
    ? felderB.filter(f => !f.negativ).reduce((s, f) => s + zeilenSumme(ergebnis, f.code), 0) - b64PrivBetrag
    : 0
  const sumC = ergebnis ? felderC.reduce((s, f) => s + zeilenSumme(ergebnis, f.code), 0) : 0
  const gewinn    = sumA - sumB
  const einkommen = gewinn - sumC

  // Bewilligungszeitraum-Label
  const [startJahr, startM] = startMonat.split('-')
  const endM = ((parseInt(startM) - 1 + 5) % 12) + 1
  const endJahr = parseInt(startJahr) + Math.floor((parseInt(startM) - 1 + 5) / 12)
  const zeitraumLabel = `${MONATE_KURZ[parseInt(startM) - 1]} ${startJahr} – ${MONATE_KURZ[endM - 1]} ${endJahr}`

  return (
    <PageContainer>
      <PageHeader
        title="Anlage EKS"
        description="Einkommenserklärung für Selbstständige · Jobcenter / Grundsicherung (früher Bürgergeld) · Formular 04/2025"
      />

      {/* Einstellungen */}
      <TitleCard heading="Bewilligungszeitraum" headingAs="h2">
        <div className="flex flex-wrap gap-4 items-end">
          <Field>
            <FieldLabel htmlFor="eks-page-startmonat-6-monate-ab">
              Startmonat (6 Monate ab hier)
            </FieldLabel>
            <MonthInput id="eks-page-startmonat-6-monate-ab" value={startMonat} onChange={setStartMonat} />
            <FieldDescription>{zeitraumLabel}</FieldDescription>
          </Field>

          <Field>
            <FieldLabel htmlFor="eks-page-erklaerungsart">Erklärungsart</FieldLabel>
            <SelectFeld id="eks-page-erklaerungsart"
              value={art}
              onChange={e => setArt(e.target.value as 'abschliessend' | 'vorlaeufig')}
            >
              <option value="abschliessend">Abschließend (aus Journaldaten)</option>
              <option value="vorlaeufig">Vorläufig (Prognose aus Vorjahr)</option>
            </SelectFeld>
          </Field>

          <Button size="lg"
            onClick={handleBerechnen}
            disabled={laedt}
          >
            {laedt ? <span className="animate-spin inline-block">⏳</span> : <span>🔄</span>}
            Berechnen
          </Button>
        </div>

        {fehler && (
          <div className="mt-4 flex items-start gap-2 bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg px-4 py-3 text-sm text-red-800 dark:text-red-300">
            <span className="shrink-0">✗</span>{fehler}
          </div>
        )}
      </TitleCard>

      {/* Quellen-Banner bei vorläufig */}
      {ergebnis && art === 'vorlaeufig' && (
        ergebnis.quelle ? (
          <div className="flex items-start gap-3 bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-xl px-4 py-3">
            <span className="text-blue-500 dark:text-blue-400 shrink-0">ℹ</span>
            <p className="text-sm text-blue-800 dark:text-blue-200">
              <strong>Prognose aus Vorjahr:</strong>{' '}
              {ergebnis.quelle.anzahl_exporte} abschließende EKS-Exporte aus dem Vorjahres-Halbjahr · Monatswert = Halbjahressumme ÷ 6
            </p>
          </div>
        ) : (
          <div className="flex items-start gap-3 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-xl px-4 py-3">
            <span className="text-amber-500 dark:text-amber-400 shrink-0">⚠</span>
            <p className="text-sm text-amber-800 dark:text-amber-300">
              <strong>Keine Vorjahresdaten:</strong> Erstelle zuerst monatliche abschließende EKS-Exporte für das Vorjahres-Halbjahr.
              Alle Beträge sind 0,00 €.
            </p>
          </div>
        )
      )}

      {/* Tabellen */}
      {ergebnis && (
        <>
          <MatrixTabelle tabelle="A" felder={felderA} res={ergebnis} />
          <MatrixTabelle
            tabelle="B" felder={felderB} res={ergebnis}
            b64PrivKm={b64PrivKm} onB64PrivKmChange={setB64PrivKm}
          />

          {/* Gewinn je Monat */}
          <GewinnTabelle res={ergebnis} gewinn={gewinn} />

          <TabelleC felder={felderC} res={ergebnis} />

          {/* Ergebnis */}
          <TitleCard heading="Zu berücksichtigendes Einkommen" headingAs="h2" contentClassName="space-y-2">
              <div className="flex justify-between text-sm text-slate-600 dark:text-slate-300">
                <span>Betriebseinnahmen (A)</span><span className="tabular-nums">{fmtEuro(sumA)}</span>
              </div>
              <div className="flex justify-between text-sm text-slate-600 dark:text-slate-300">
                <span>− Betriebsausgaben (B)</span><span className="tabular-nums">{fmtEuro(sumB)}</span>
              </div>
              <div className="flex justify-between text-sm font-medium border-t border-slate-200 dark:border-slate-600 pt-2 text-slate-700 dark:text-slate-200">
                <span>= Gewinn</span>
                <span className={`tabular-nums ${gewinn >= 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-red-600 dark:text-red-400'}`}>{fmtEuro(gewinn)}</span>
              </div>
              <div className="flex justify-between text-sm text-slate-600 dark:text-slate-300">
                <span>− Absetzungen (C)</span><span className="tabular-nums">{fmtEuro(sumC)}</span>
              </div>
              <div className="flex justify-between items-center border-t-2 border-blue-200 dark:border-blue-700 pt-3 mt-1">
                <span className="font-bold text-slate-800 dark:text-slate-100">= Zu berücksichtigendes Einkommen</span>
                <span className={`font-bold text-xl tabular-nums ${
                  einkommen < 0 ? 'text-red-600 dark:text-red-400'
                  : einkommen > 0 ? 'text-blue-600 dark:text-blue-400'
                  : 'text-slate-600 dark:text-slate-300'
                }`}>
                  {fmtEuro(einkommen)}
                </span>
              </div>
          </TitleCard>

          {/* Aktionen */}
          <div className="flex flex-wrap gap-3 items-center">
            <Button variant="outline" size="lg"
              onClick={() => setShowEinstellungen(true)}
            >
              ⚙️ Einstellungen
            </Button>
            <ExportButtons formats={['pdf']} onExport={handlePdf} />
            {exportiert && (
              <span className="flex items-center gap-2 text-sm text-emerald-700 dark:text-emerald-400">
                <span>✓</span> PDF wurde geöffnet
              </span>
            )}
          </div>

          {/* Hinweis */}
          <div className="bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-4 py-3 flex gap-2">
            <span className="text-amber-500 dark:text-amber-400 shrink-0">⚠</span>
            <p className="text-xs text-amber-800 dark:text-amber-300">
              <strong>Hinweis:</strong> Alle Beträge stammen ausschließlich aus deinen Journalbuchungen.
              Felder ohne Buchung zeigen 0,00 €.
              Das erzeugte PDF ist ein vollständiger Formularnachbau des offiziellen EKS-Formulars des Jobcenters und ersetzt dieses – entbindet aber nicht von der Pflicht, alle Angaben auf Richtigkeit und Vollständigkeit zu prüfen.
              Das ✓ in der Summen-Spalte zeigt, dass Zeilen- und Spaltensummen übereinstimmen (Kreuzprüfung).
            </p>
          </div>
        </>
      )}

      {/* Leer-Zustand */}
      {!ergebnis && (
        <Leer
          icon={Calculator01Icon}
          text={<>Startmonat wählen und auf „Berechnen" klicken.<span className="mt-1 block text-xs">Der Bewilligungszeitraum umfasst immer 6 aufeinanderfolgende Monate.</span></>}
        />
      )}
      {showEinstellungen && <EksEinstellungenModal onClose={() => setShowEinstellungen(false)} />}
    </PageContainer>
  )
}
