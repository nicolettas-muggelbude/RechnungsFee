import { Fragment, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { KatBuchungen } from '../../components/KatBuchungen'
import { berechneKontenuebersicht, getKontenuebersichtExportUrl, openUrl, type KontenuebersichtErgebnis } from '../../api/client'
import { DateRangeInput, MonthInput } from '../../components/DateInput'
import { ExportButtons } from '../../components/ExportButtons'
import { useBuchungsjahre } from '../../hooks/useBuchungsjahre'
import { SelectFeld } from '@/components/SelectFeld'
import { SegmentTabs } from '@/components/SegmentTabs'
import { ArrowDown01Icon, ArrowRight01Icon, Calendar04Icon, Calendar03Icon, CalendarAdd01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from '@/components/table/components/table'
import { TabelleLeer } from '@/components/tabelle-leer'
import { TitleCard } from '@/components/card/components/title-card'
import { PageContainer, PageHeader } from '@/components/page/page'

function euroFmt(v: string): string {
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(parseFloat(v))
}

type FilterModus = 'jahr' | 'monat' | 'zeitraum'

function aktuellerMonat(): string {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`
}

function letzterTagDesMonats(monat: string): string {
  const [y, m] = monat.split('-').map(Number)
  return `${y}-${String(m).padStart(2, '0')}-${String(new Date(y, m, 0).getDate()).padStart(2, '0')}`
}

export function KontenuebersichtPage() {
  const now = new Date()
  const [filterModus, setFilterModus] = useState<FilterModus>('jahr')
  const [jahr, setJahr] = useState(now.getFullYear())
  const jahre = useBuchungsjahre()  // Issue #589: nur Jahre mit Buchungen + aktuelles
  const [monat, setMonat] = useState(aktuellerMonat())
  const [datumVon, setDatumVon] = useState(`${now.getFullYear()}-01-01`)
  const [datumBis, setDatumBis] = useState(now.toISOString().slice(0, 10))

  const { von, bis } = filterModus === 'monat'
    ? { von: `${monat}-01`, bis: letzterTagDesMonats(monat) }
    : filterModus === 'zeitraum'
      ? { von: datumVon, bis: datumBis }
      : { von: `${jahr}-01-01`, bis: `${jahr}-12-31` }

  const { data: ergebnis, isLoading, error } = useQuery<KontenuebersichtErgebnis>({
    queryKey: ['kontenuebersicht-berechnen', von, bis],
    queryFn: () => berechneKontenuebersicht(von, bis),
  })

  const gesamtsumme = ergebnis?.zeilen.reduce((s, z) => s + parseFloat(z.summe), 0) ?? 0

  const [aufgeklappt, setAufgeklappt] = useState<Set<number>>(new Set())
  function umschalten(kategorieId: number) {
    setAufgeklappt(prev => {
      const neu = new Set(prev)
      if (neu.has(kategorieId)) neu.delete(kategorieId)
      else neu.add(kategorieId)
      return neu
    })
  }

  async function handleExport(format: 'pdf' | 'csv') {
    const url = await getKontenuebersichtExportUrl(von, bis, format)
    await openUrl(url)
  }

  return (
    <PageContainer>
      <PageHeader title="Kontenübersicht" description={<>Alle im Zeitraum gebuchten Kategorien mit {ergebnis?.kontenrahmen ?? 'SKR'}-Kontonummer, Anzahl Buchungen und Summe. Ein Klick auf eine Kategorie zeigt ihre Buchungen.</>} />

      <TitleCard heading="Zeitraum" headingAs="h2">
        <div className="flex flex-wrap gap-3 items-center">
          <SegmentTabs<FilterModus>
            value={filterModus}
            onChange={setFilterModus}
            aria-label="Zeitfilter"
            tabs={[
              { value: 'jahr', label: 'Jahr', icon: Calendar04Icon },
              { value: 'monat', label: 'Monat', icon: Calendar03Icon },
              { value: 'zeitraum', label: 'Zeitraum', icon: CalendarAdd01Icon },
            ]}
          />

          {filterModus === 'jahr' && (
            <SelectFeld
              value={jahr}
              onChange={e => setJahr(Number(e.target.value))}
            >
              {jahre.map(j => <option key={j} value={j}>{j}</option>)}
            </SelectFeld>
          )}
          {filterModus === 'monat' && (
            <MonthInput value={monat} onChange={setMonat} />
          )}
          {filterModus === 'zeitraum' && (
            <DateRangeInput von={datumVon} bis={datumBis} onChange={(v, b) => { setDatumVon(v); setDatumBis(b) }} />
          )}

          {isLoading && <span className="text-sm text-slate-500 dark:text-slate-400">Berechne…</span>}

          {ergebnis && ergebnis.zeilen.length > 0 && (
            <div className="ml-auto">
              <ExportButtons onExport={handleExport} />
            </div>
          )}
        </div>
      </TitleCard>

      {error && (
        <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-xl p-4 mb-6 text-sm text-red-700 dark:text-red-300">
          {(error as Error).message}
        </div>
      )}

      {ergebnis && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Kategorie</TableHead>
              <TableHead>Konto</TableHead>
              <TableHead className="text-right">Buchungen</TableHead>
              <TableHead className="text-right">Summe</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {ergebnis.zeilen.length === 0 && (
              <TabelleLeer spalten={4} text="Keine Buchungen im gewählten Zeitraum." />
            )}
            {ergebnis.zeilen.map(z => {
              const offen = aufgeklappt.has(z.kategorie_id)
              return (
                <Fragment key={z.kategorie_id}>
                  {/* Issue #628: Klick klappt die Buchungen der Kategorie auf (wie in der EÜR) */}
                  <TableRow onClick={() => umschalten(z.kategorie_id)} aria-expanded={offen} className="cursor-pointer">
                    <TableCell>
                      <button
                        type="button"
                        onClick={(e) => { e.stopPropagation(); umschalten(z.kategorie_id) }}
                        className="inline-flex items-center gap-1 text-left"
                      >
                        <HugeiconsIcon icon={offen ? ArrowDown01Icon : ArrowRight01Icon} size={14} className="text-muted-foreground" />
                        {z.kategorie_name}
                      </button>
                    </TableCell>
                    <TableCell className="text-muted-foreground">{z.kontonummer ?? '–'}</TableCell>
                    <TableCell className="text-right">{z.anzahl}</TableCell>
                    <TableCell className="text-right">{euroFmt(z.summe)}</TableCell>
                  </TableRow>
                  {offen && (
                    <TableRow className="hover:bg-transparent">
                      <TableCell colSpan={4} className="h-auto pt-1">
                        <KatBuchungen buchungen={z.buchungen} />
                      </TableCell>
                    </TableRow>
                  )}
                </Fragment>
              )
            })}
          </TableBody>
          {ergebnis.zeilen.length > 0 && (
            <TableFooter>
              <TableRow>
                <TableCell colSpan={3} className="text-foreground font-semibold">Gesamtsumme</TableCell>
                <TableCell className="text-foreground text-right font-semibold">{euroFmt(gesamtsumme.toFixed(2))}</TableCell>
              </TableRow>
            </TableFooter>
          )}
        </Table>
      )}
    </PageContainer>
  )
}
