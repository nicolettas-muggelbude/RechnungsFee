import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { berechneInventurliste, getInventurlisteExportUrl, openUrl, type InventurlisteErgebnis } from '../../api/client'
import { DateInput } from '../../components/DateInput'
import { ExportButtons } from '../../components/ExportButtons'
import { Field, FieldLabel } from '@/components/ui/field'
import { PageContainer, PageHeader } from '@/components/page/page'
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from '@/components/table/components/table'
import { TabelleLeer } from '@/components/tabelle-leer'
import { TitleCard } from '@/components/card/components/title-card'

function euroFmt(v: string): string {
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(parseFloat(v))
}

export function InventurlistePage() {
  const [stichtag, setStichtag] = useState(new Date().toISOString().slice(0, 10))

  const { data: ergebnis, isLoading, error } = useQuery<InventurlisteErgebnis>({
    queryKey: ['inventurliste-berechnen', stichtag],
    queryFn: () => berechneInventurliste(stichtag),
  })

  async function handleExport(format: 'pdf' | 'csv') {
    const url = await getInventurlisteExportUrl(stichtag, format)
    await openUrl(url)
  }

  return (
    <PageContainer>
      <PageHeader title="Inventurliste" description="Bestand und Wert aller Artikel mit aktiver Lagerführung zum gewählten Stichtag – als Nachweis für die Inventur (§240 HGB). Zeigt immer den aktuellen Bestand, keine rückwirkende Bestandshistorie." />

      <TitleCard heading="Stichtag" headingAs="h2">
        <Field className="flex-wrap">
          <FieldLabel htmlFor="inventurliste-page-stichtag">Stichtag</FieldLabel>
          <DateInput id="inventurliste-page-stichtag"
            value={stichtag}
            onChange={setStichtag}
          />

          {isLoading && <span className="text-sm text-slate-500 dark:text-slate-400">Berechne…</span>}

          {ergebnis && ergebnis.zeilen.length > 0 && (
            <div className="ml-auto">
              <ExportButtons onExport={handleExport} />
            </div>
          )}
        </Field>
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
              <TableHead>Artikelnr.</TableHead>
              <TableHead>Bezeichnung</TableHead>
              <TableHead className="text-right">Bestand</TableHead>
              <TableHead className="text-right" title="ohne MwSt">EK (netto)</TableHead>
              <TableHead className="text-right" title="ohne MwSt">Wert (netto)</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {ergebnis.zeilen.length === 0 && (
              <TabelleLeer spalten={5} text="Keine Artikel mit aktiver Lagerführung." />
            )}
            {ergebnis.zeilen.map(z => (
              <TableRow key={z.artikel_id}>
                <TableCell>{z.artikelnummer}</TableCell>
                <TableCell>{z.bezeichnung}</TableCell>
                <TableCell className="text-right">{z.bestand} {z.einheit}</TableCell>
                <TableCell className="text-muted-foreground text-right">
                  {z.ek_netto !== null ? euroFmt(z.ek_netto) : '–'}
                </TableCell>
                <TableCell className="text-right">{z.wert !== null ? euroFmt(z.wert) : '–'}</TableCell>
              </TableRow>
            ))}
          </TableBody>
          {ergebnis.zeilen.length > 0 && (
            <TableFooter>
              <TableRow>
                <TableCell colSpan={4} className="text-foreground font-semibold">Gesamtwert</TableCell>
                <TableCell className="text-foreground text-right font-semibold">{euroFmt(ergebnis.gesamtwert)}</TableCell>
              </TableRow>
            </TableFooter>
          )}
        </Table>
      )}
    </PageContainer>
  )
}
