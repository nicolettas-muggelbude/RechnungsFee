import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { getKontokorrentUebersicht, type PartnerSaldo } from '../../api/client'
import { PageContainer, PageHeader } from '@/components/page/page'
import { Kennzahl, KennzahlenZweispaltig, MetricPanel } from '@/components/kennzahl'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/table/components/table'
import { TabelleLeer } from '@/components/tabelle-leer'
import { UserMultipleIcon } from '@hugeicons/core-free-icons'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'

function formatEuro(val: number): string {
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(val)
}

type Filter = 'alle' | 'offen' | 'guthaben'
type TypFilter = 'alle' | 'kunde' | 'lieferant'

export function KontokorrentUebersichtPage() {
  const navigate = useNavigate()
  const [filter, setFilter] = useState<Filter>('alle')
  const [typFilter, setTypFilter] = useState<TypFilter>('alle')

  const { data = [], isLoading } = useQuery({
    queryKey: ['kontokorrent-uebersicht'],
    queryFn: getKontokorrentUebersicht,
    staleTime: 1000 * 30,
  })

  const gefiltert = data
    .filter(p => filter === 'alle' || p.status === filter)
    .filter(p => typFilter === 'alle' || p.partner_typ === typFilter)

  const summeOffen = data.filter(p => p.status === 'offen').reduce((s, p) => s + p.saldo, 0)
  const summeGuthaben = data.filter(p => p.status === 'guthaben').reduce((s, p) => s + Math.abs(p.saldo), 0)

  function oeffnen(p: PartnerSaldo) {
    const pfad = p.partner_typ === 'kunde' ? '/kunden' : '/lieferanten'
    navigate(`${pfad}?open=${p.partner_id}&tab=kontokorrent`)
  }

  return (
    <PageContainer>
      <PageHeader title="Kontokorrent-Übersicht" description="Alle Kunden und Lieferanten mit offenem Saldo auf einen Blick, statt jeden Partner einzeln zu öffnen." />

      <MetricPanel>
        <KennzahlenZweispaltig>
          <Kennzahl label="Offene Salden gesamt" wert={formatEuro(summeOffen)} />
          <Kennzahl label="Guthaben gesamt" wert={formatEuro(summeGuthaben)} />
        </KennzahlenZweispaltig>
      </MetricPanel>

      <div className="flex flex-wrap items-center gap-3">
        <ToggleGroup
          type="single"
          variant="outline"
          spacing={0}
          value={filter}
          onValueChange={(v) => { if (v) setFilter(v as Filter) }}
          aria-label="Nach Saldo filtern"
        >
          <ToggleGroupItem value="alle">Alle</ToggleGroupItem>
          <ToggleGroupItem value="offen">Offen</ToggleGroupItem>
          <ToggleGroupItem value="guthaben">Guthaben</ToggleGroupItem>
        </ToggleGroup>
        <ToggleGroup
          type="single"
          variant="outline"
          spacing={0}
          value={typFilter}
          onValueChange={(v) => { if (v) setTypFilter(v as TypFilter) }}
          aria-label="Nach Partnertyp filtern"
        >
          <ToggleGroupItem value="alle">Alle Typen</ToggleGroupItem>
          <ToggleGroupItem value="kunde">Kunden</ToggleGroupItem>
          <ToggleGroupItem value="lieferant">Lieferanten</ToggleGroupItem>
        </ToggleGroup>
      </div>

      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="text-left">Partner</TableHead>
            <TableHead className="text-left">Typ</TableHead>
            <TableHead className="text-right">Saldo</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {/* Laden und Leerzustand als Zeile, die Spaltenköpfe bleiben sichtbar */}
          {isLoading ? (
            <TabelleLeer spalten={3} laedt text="Lade…" />
          ) : gefiltert.length === 0 && (
            <TabelleLeer spalten={3} icon={UserMultipleIcon} text="Keine Partner mit offenem Saldo." />
          )}
          {gefiltert.map(p => (
            <TableRow
              key={`${p.partner_typ}-${p.partner_id}`}
              onClick={() => oeffnen(p)}
              className="cursor-pointer"
            >
              <TableCell>{p.name}</TableCell>
              <TableCell>
                <span className="text-[10px] px-1.5 py-0.5 rounded border border-border text-muted-foreground">
                  {p.partner_typ === 'kunde' ? 'Kunde' : 'Lieferant'}
                </span>
              </TableCell>
              <TableCell className={`text-right font-mono font-semibold ${p.status === 'guthaben' ? 'text-success' : ''}`}>
                {formatEuro(p.saldo)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </PageContainer>
  )
}
