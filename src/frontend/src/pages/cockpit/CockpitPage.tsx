import { useState, useRef } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  BarChart, Bar, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip as RechartsTip,
  ResponsiveContainer,
} from 'recharts'
import { getCockpit, type CockpitDaten } from '../../api/client'
import { useBuchungsjahre } from '../../hooks/useBuchungsjahre'
import { OffeneAnschaffungenHinweis } from '../../components/OffeneAnschaffungenHinweis'
import { SelectFeld } from '@/components/SelectFeld'
import { InfoTooltip } from '@/components/InfoTooltip'
import { PageContainer, PageHeader } from '@/components/page/page'
import { TitleCard } from '@/components/card/components/title-card'
import { Alert } from '@/components/alert/components/alert'
import { cn } from 'cn'
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from '@/components/table/components/table'
import { HugeiconsIcon } from '@hugeicons/react'
import { ArrowDown01Icon } from '@hugeicons/core-free-icons'
import {
  MetricPanel, MetricPanelChart, MetricPanelChartHeader, MetricPanelChartTitle, MetricPanelContent,
  MetricPanelDelta, MetricPanelItem, MetricPanelToggle, MetricPanelToggleGroup, MetricPanelValue,
} from '@/components/metric-panel/components/metric-panel'

// ── Hilfsfunktionen ────────────────────────────────────────────────────────────

const eur = (v: number) =>
  new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(v)

const pct = (v: number) =>
  new Intl.NumberFormat('de-DE', { style: 'decimal', maximumFractionDigits: 1 }).format(v) + ' %'

// Y-Achse: unter 1.000 € volle Beträge, darüber in Tausend mit max. einer Nachkommastelle
// (vorher immer toFixed(0) in Tausend → Werte unter 500 € erschienen alle als „0k“, Issue #472)
const achse = (v: number) =>
  Math.abs(v) < 1000
    ? new Intl.NumberFormat('de-DE', { maximumFractionDigits: 0 }).format(v)
    : new Intl.NumberFormat('de-DE', { maximumFractionDigits: 1 }).format(v / 1000) + 'k'

const DONUT_FARBEN = [
  '#6366f1','#8b5cf6','#ec4899','#f59e0b','#10b981','#3b82f6',
  '#14b8a6','#f97316','#84cc16','#06b6d4','#a855f7','#ef4444',
]

// ── Kennzahlen mit Jahresverlauf ───────────────────────────────────────────────

type KennzahlKey = 'einnahmen' | 'ausgaben' | 'gewinn' | 'marge'

const KENNZAHLEN: { key: KennzahlKey; label: string; farbe: string; hell: string; hinweis: string }[] = [
  { key: 'einnahmen', label: 'Einnahmen', farbe: '#10b981', hell: '#d1fae5',
    hinweis: 'Summe aller Zahlungseingänge ohne Umsatzsteuer im gewählten Zeitraum.' },
  { key: 'ausgaben', label: 'Ausgaben', farbe: '#f87171', hell: '#fee2e2',
    hinweis: 'Summe aller Betriebsausgaben ohne abzugsfähige Vorsteuer im gewählten Zeitraum. Anschaffungen wie Software, Computer oder Fahrzeuge zählen über die Abschreibung (AfA) aus dem Anlagenverzeichnis, nicht mit dem Kaufpreis.' },
  { key: 'gewinn', label: 'Gewinn', farbe: '#3b82f6', hell: '#dbeafe',
    hinweis: 'Einnahmen minus Ausgaben (netto). Entspricht dem Überschuss in deiner EÜR für den gewählten Zeitraum.' },
  { key: 'marge', label: 'Gewinnmarge', farbe: '#8b5cf6', hell: '#ede9fe',
    hinweis: 'Anteil des Gewinns an den Einnahmen in Prozent. Je höher, desto effizienter wirtschaftest du.' },
]

function Kennzahlen({ data, jahr }: { data: CockpitDaten; jahr: number }) {
  const [gewaehlt, setGewaehlt] = useState<KennzahlKey>('einnahmen')
  const kennzahl = KENNZAHLEN.find((k) => k.key === gewaehlt) ?? KENNZAHLEN[0]
  const istProzent = gewaehlt === 'marge'

  const werte: Record<KennzahlKey, { text: string; negativ: boolean }> = {
    einnahmen: { text: eur(data.kpis.einnahmen), negativ: false },
    ausgaben: { text: eur(data.kpis.ausgaben), negativ: false },
    gewinn: { text: eur(data.kpis.gewinn), negativ: data.kpis.gewinn < 0 },
    marge: { text: pct(data.kpis.gewinn_marge_prozent), negativ: data.kpis.gewinn_marge_prozent < 0 },
  }

  const verlauf = data.monatsbalken.map((m) => ({
    monat: m.monat,
    in_periode: m.in_periode,
    wert: gewaehlt === 'marge'
      ? (m.einnahmen ? Math.round((m.gewinn / m.einnahmen) * 1000) / 10 : 0)
      : m[gewaehlt],
  }))

  return (
    <MetricPanel>
      <MetricPanelToggleGroup aria-label="Kennzahl im Diagramm" value={gewaehlt} onValueChange={setGewaehlt}>
        {KENNZAHLEN.map((k) => (
          <MetricPanelItem key={k.key}>
            {/* Toggle muss direktes Kind sein, sonst greift die Hervorhebung (has-[>[data-pressed]]) nicht */}
            <MetricPanelToggle value={k.key}>{k.label}</MetricPanelToggle>
            {/* Delta liegt über dem Toggle, so bleibt der Tooltip klickbar */}
            <MetricPanelDelta className="absolute top-4 right-4">
              <InfoTooltip text={k.hinweis} align="right" />
            </MetricPanelDelta>
            <MetricPanelContent>
              <MetricPanelValue className={cn(werte[k.key].negativ && 'text-destructive')}>
                {werte[k.key].text}
              </MetricPanelValue>
            </MetricPanelContent>
          </MetricPanelItem>
        ))}
      </MetricPanelToggleGroup>
      <MetricPanelChart aria-label={`${kennzahl.label} – Jahresverlauf ${jahr}`}>
        <MetricPanelChartHeader>
          <MetricPanelChartTitle>{kennzahl.label} – Jahresverlauf {jahr}</MetricPanelChartTitle>
        </MetricPanelChartHeader>
        <ResponsiveContainer width="100%" height={240}>
          <BarChart data={verlauf} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
            <XAxis dataKey="monat" tick={{ fontSize: 12, fill: '#94a3b8' }} axisLine={false} tickLine={false} />
            <YAxis
              tickFormatter={istProzent ? (v: number) => `${v} %` : achse}
              tick={{ fontSize: 11, fill: '#94a3b8' }}
              axisLine={false}
              tickLine={false}
              width={48}
            />
            <RechartsTip
              cursor={{ fill: 'var(--muted)', opacity: 0.4 }}
              formatter={(v) => [istProzent ? pct(Number(v)) : `${eur(Number(v))} (netto)`, kennzahl.label]}
            />
            <Bar dataKey="wert" name={kennzahl.label} radius={[3, 3, 0, 0]}>
              {verlauf.map((m, i) => (
                <Cell key={i} fill={m.wert < 0 ? '#ef4444' : m.in_periode ? kennzahl.farbe : kennzahl.hell} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </MetricPanelChart>
    </MetricPanel>
  )
}

// ── Zeitraum-Wahl ──────────────────────────────────────────────────────────────

type Zeitraum = 'monat' | 'quartal' | 'jahr'

function useZeitraum() {
  const jetzt = new Date()
  const aktJahr = jetzt.getFullYear()
  const aktMonat = jetzt.getMonth() + 1

  const [art, setArt] = useState<Zeitraum>('monat')
  const [jahr, setJahr] = useState(aktJahr)
  const [monat, setMonat] = useState(aktMonat)
  const [quartal, setQuartal] = useState(Math.ceil(aktMonat / 3))

  const wert =
    art === 'monat'   ? `${jahr}-${String(monat).padStart(2, '0')}` :
    art === 'quartal' ? `${jahr}-Q${quartal}` :
    String(jahr)

  const jahre = useBuchungsjahre()  // Issue #589: nur Jahre mit Buchungen + aktuelles

  return { art, setArt, jahr, setJahr, monat, setMonat, quartal, setQuartal, wert, jahre }
}

const MONATE_DE = ['Jan','Feb','Mär','Apr','Mai','Jun','Jul','Aug','Sep','Okt','Nov','Dez']

// ── Hauptseite ─────────────────────────────────────────────────────────────────

export function CockpitPage() {
  const zr = useZeitraum()

  const { data, isLoading, error } = useQuery<CockpitDaten>({
    queryKey: ['cockpit', zr.art, zr.wert],
    queryFn: () => getCockpit(zr.art, zr.wert),
    staleTime: 60_000,
  })

  return (
    <PageContainer>
      <PageHeader
        title="Unternehmer-Cockpit"
        description={<span className="inline-flex items-center gap-1">
          Alle Beträge netto (ohne Umsatzsteuer)
          <InfoTooltip text="Netto bedeutet: ohne Umsatzsteuer. Die USt, die du auf Rechnungen ausweist, gehört dem Finanzamt – sie ist kein Gewinn. Hier siehst du deinen tatsächlichen Umsatz und Gewinn." />
        </span>}
        actions={<>
          <SelectFeld
            value={zr.art}
            onChange={e => zr.setArt(e.target.value as Zeitraum)}
          >
            <option value="monat">Monat</option>
            <option value="quartal">Quartal</option>
            <option value="jahr">Jahr</option>
          </SelectFeld>

          {zr.art === 'monat' && (
            <SelectFeld
              value={zr.monat}
              onChange={e => zr.setMonat(Number(e.target.value))}
            >
              {MONATE_DE.map((m, i) => (
                <option key={i + 1} value={i + 1}>{m}</option>
              ))}
            </SelectFeld>
          )}

          {zr.art === 'quartal' && (
            <SelectFeld
              value={zr.quartal}
              onChange={e => zr.setQuartal(Number(e.target.value))}
            >
              <option value={1}>Q1 (Jan–Mär)</option>
              <option value={2}>Q2 (Apr–Jun)</option>
              <option value={3}>Q3 (Jul–Sep)</option>
              <option value={4}>Q4 (Okt–Dez)</option>
            </SelectFeld>
          )}

          <SelectFeld
            value={zr.jahr}
            onChange={e => zr.setJahr(Number(e.target.value))}
          >
            {zr.jahre.map(j => <option key={j} value={j}>{j}</option>)}
          </SelectFeld>
        </>}
      />

      {isLoading && (
        <div className="text-center text-slate-400 py-16">Lade Auswertung…</div>
      )}
      {error && <Alert variant="destructive">Fehler beim Laden der Daten</Alert>}

      {data && (
        <div className="space-y-6">

          {/* Issue #607: Anlage-Käufe im Zeitraum ohne Eintrag im Anlagenverzeichnis */}
          <OffeneAnschaffungenHinweis
            liste={data.offene_anschaffungen?.filter((o) => {
              const m = Number(o.datum.slice(5, 7))
              return zr.art === 'jahr' || (zr.art === 'monat' ? m === zr.monat : Math.ceil(m / 3) === zr.quartal)
            })}
          />

          {/* Kennzahlen: die gewählte Kachel bestimmt das Diagramm darunter */}
          <Kennzahlen data={data} jahr={zr.jahr} />

          <div className="grid grid-cols-1 gap-6">

            {/* Ausgaben nach Kategorie */}
            <TitleCard heading="Ausgaben nach Kategorie" headingAs="h2">
              {data.ausgaben_kategorien.length === 0 ? (
                <div className="flex items-center justify-center h-48 text-sm text-slate-400">
                  Keine Ausgaben im gewählten Zeitraum
                </div>
              ) : (
                <div className="flex items-center gap-4">
                  <ResponsiveContainer width={160} height={160}>
                    <PieChart>
                      <Pie
                        data={data.ausgaben_kategorien}
                        dataKey="betrag"
                        nameKey="name"
                        cx="50%"
                        cy="50%"
                        innerRadius={45}
                        outerRadius={72}
                        strokeWidth={0}
                      >
                        {data.ausgaben_kategorien.map((_, i) => (
                          <Cell key={i} fill={DONUT_FARBEN[i % DONUT_FARBEN.length]} />
                        ))}
                      </Pie>
                      <RechartsTip
                        formatter={((v: number, name: string) => [eur(v) + ' (netto)', name]) as any}
                      />
                    </PieChart>
                  </ResponsiveContainer>
                  <div className="flex-1 space-y-1.5 overflow-hidden">
                    {data.ausgaben_kategorien.slice(0, 8).map((k, i) => (
                      <div key={k.name} className="flex items-center gap-2 text-xs">
                        <span
                          className="w-2.5 h-2.5 rounded-full shrink-0"
                          style={{ background: DONUT_FARBEN[i % DONUT_FARBEN.length] }}
                        />
                        <span className="text-slate-600 dark:text-slate-300 truncate flex-1">{k.name}</span>
                        <span className="tabular-nums text-slate-500 dark:text-slate-400 shrink-0">{eur(k.betrag)}</span>
                      </div>
                    ))}
                    {data.ausgaben_kategorien.length > 8 && (
                      <p className="text-xs text-slate-400 pl-4">
                        + {data.ausgaben_kategorien.length - 8} weitere
                      </p>
                    )}
                  </div>
                </div>
              )}
            </TitleCard>
          </div>

          {/* Einnahmen nach USt-Satz */}
          {data.einnahmen_nach_ust.length > 0 && (
            <TitleCard heading={<span className="inline-flex items-center gap-1">Einnahmen nach Umsatzsteuersatz <InfoTooltip text="Zeigt welcher Anteil deiner Einnahmen mit welchem USt-Satz versteuert wird. Relevant für die UStVA." /></span>} headingAs="h2">
              <div className="flex flex-wrap gap-6">
                {data.einnahmen_nach_ust.map(u => (
                  <div key={u.satz} className="flex flex-col">
                    <span className="text-xs text-slate-500 dark:text-slate-400">{u.satz}</span>
                    <span className="text-lg font-semibold tabular-nums text-emerald-600 dark:text-emerald-400">
                      {eur(u.betrag)}
                    </span>
                  </div>
                ))}
              </div>
            </TitleCard>
          )}

          {/* Detailtabelle */}
          <KategorienTabelle
            einnahmen={data.einnahmen_nach_ust.reduce((s, u) => s + u.betrag, 0)}
            ausgaben_kategorien={data.ausgaben_kategorien}
            zeitraum_label={data.zeitraum_label}
          />

        </div>
      )}
    </PageContainer>
  )
}

// ── Detailtabelle ──────────────────────────────────────────────────────────────

function KategorienTabelle({
  einnahmen,
  ausgaben_kategorien,
  zeitraum_label,
}: {
  einnahmen: number
  ausgaben_kategorien: { name: string; betrag: number }[]
  zeitraum_label: string
}) {
  const [offen, setOffen] = useState(false)
  const contentRef = useRef<HTMLDivElement>(null)

  const ausgaben_gesamt = ausgaben_kategorien.reduce((s, k) => s + k.betrag, 0)
  const gewinn = einnahmen - ausgaben_gesamt

  const anteil = (v: number) => einnahmen > 0 ? ((v / einnahmen) * 100).toFixed(1) + ' %' : '—'

  return (
    <section>
      <h2>
        <button
          type="button"
          aria-expanded={offen}
          aria-controls="cockpit-detailansicht"
          onClick={() => setOffen(v => !v)}
          className="text-foreground hover:bg-muted flex w-full items-center justify-between rounded-lg px-1 py-2 text-left text-sm font-medium transition-colors"
        >
          Detailansicht – {zeitraum_label}
          <HugeiconsIcon icon={ArrowDown01Icon} size={18}
            className={cn('text-muted-foreground transition-transform duration-200', offen && 'rotate-180')} />
        </button>
      </h2>

      <div
        id="cockpit-detailansicht"
        ref={contentRef}
        className="overflow-hidden transition-all duration-200"
        style={{ maxHeight: offen ? (contentRef.current?.scrollHeight ?? 2000) + 'px' : '0px' }}
      >
        <div className="pt-2">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Kategorie</TableHead>
                <TableHead className="text-right" title="ohne MwSt">Betrag (netto)</TableHead>
                <TableHead className="text-right">Anteil</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {/* Einnahmen */}
              <TableRow>
                <TableCell colSpan={3} className="text-muted-foreground h-9 text-xs font-medium">Einnahmen</TableCell>
              </TableRow>
              <TableRow>
                <TableCell className="pl-7">Betriebseinnahmen gesamt</TableCell>
                <TableCell className="text-right font-medium">{eur(einnahmen)}</TableCell>
                <TableCell className="text-muted-foreground text-right">100 %</TableCell>
              </TableRow>

              {/* Ausgaben */}
              <TableRow>
                <TableCell colSpan={3} className="text-muted-foreground h-9 text-xs font-medium">Ausgaben</TableCell>
              </TableRow>
              {ausgaben_kategorien.map(k => (
                <TableRow key={k.name}>
                  <TableCell className="pl-7">{k.name}</TableCell>
                  <TableCell className="text-right">{eur(k.betrag)}</TableCell>
                  <TableCell className="text-muted-foreground text-right">{anteil(k.betrag)}</TableCell>
                </TableRow>
              ))}
              {ausgaben_kategorien.length === 0 && (
                <TableRow>
                  <TableCell colSpan={3} className="text-muted-foreground pl-7 text-xs">
                    Keine Ausgaben im gewählten Zeitraum
                  </TableCell>
                </TableRow>
              )}
            </TableBody>

            {/* Summenzeilen */}
            <TableFooter>
              <TableRow>
                <TableCell>Ausgaben gesamt</TableCell>
                <TableCell className="text-foreground text-right font-medium">{eur(ausgaben_gesamt)}</TableCell>
                <TableCell className="text-right">{anteil(ausgaben_gesamt)}</TableCell>
              </TableRow>
              <TableRow>
                <TableCell className="text-foreground font-semibold">Gewinn / Verlust</TableCell>
                <TableCell className={cn('text-right font-semibold', gewinn >= 0 ? 'text-foreground' : 'text-destructive')}>
                  {eur(gewinn)}
                </TableCell>
                <TableCell className={cn('text-right font-semibold', gewinn >= 0 ? 'text-foreground' : 'text-destructive')}>
                  {anteil(gewinn)}
                </TableCell>
              </TableRow>
            </TableFooter>
          </Table>
        </div>
      </div>
    </section>
  )
}
