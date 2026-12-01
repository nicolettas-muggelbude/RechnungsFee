import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { getRechnungen, type Rechnung } from '../../api/client'
import { PageContainer, PageHeader } from '@/components/page/page'
import { Kennzahl, KennzahlenZweispaltig, MetricPanel } from '@/components/kennzahl'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/table/components/table'
import { TabelleLeer } from '@/components/tabelle-leer'
import { Invoice01Icon } from '@hugeicons/core-free-icons'

function formatEuro(val: number): string {
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(val)
}

function formatDatum(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

function addTage(iso: string, tage: number): string {
  const d = new Date(iso)
  d.setDate(d.getDate() + tage)
  return d.toISOString().slice(0, 10)
}

type Filter = 'alle' | 'ueberfaellig' | 'diese_woche' | 'skonto'

type Zeile = Rechnung & {
  restbetrag: number
  skontoFrist: string | null
  ueberfaellig: boolean
  faelligDieseWoche: boolean
  skontoNochMoeglich: boolean
}

export function VerbindlichkeitenPage() {
  const navigate = useNavigate()
  const [filter, setFilter] = useState<Filter>('alle')

  const heute = new Date().toISOString().slice(0, 10)
  const inSiebenTagen = addTage(heute, 7)

  const { data = [], isLoading } = useQuery({
    queryKey: ['verbindlichkeiten'],
    queryFn: () => getRechnungen({
      typ: 'eingang', dokument_typ: 'Rechnung', zahlungsstatus: ['offen', 'teilweise'],
    }),
    staleTime: 1000 * 30,
  })

  const zeilen: Zeile[] = data
    .filter(r => !r.ist_entwurf)
    .map(r => {
      const restbetrag = parseFloat(r.brutto_gesamt) - parseFloat(r.bezahlt_betrag)
      const skontoFrist = r.skonto_tage ? addTage(r.datum, r.skonto_tage) : null
      return {
        ...r,
        restbetrag,
        skontoFrist,
        ueberfaellig: !!r.faellig_am && r.faellig_am < heute,
        faelligDieseWoche: !!r.faellig_am && r.faellig_am >= heute && r.faellig_am <= inSiebenTagen,
        skontoNochMoeglich: !!skontoFrist && skontoFrist >= heute,
      }
    })
    .sort((a, b) => (a.faellig_am ?? '9999-99-99').localeCompare(b.faellig_am ?? '9999-99-99'))

  const gefiltert = zeilen.filter(z => {
    if (filter === 'ueberfaellig') return z.ueberfaellig
    if (filter === 'diese_woche') return z.faelligDieseWoche
    if (filter === 'skonto') return z.skontoNochMoeglich
    return true
  })

  const summeGesamt = zeilen.reduce((s, z) => s + z.restbetrag, 0)
  const dieseWoche = zeilen.filter(z => z.faelligDieseWoche)
  const summeDieseWoche = dieseWoche.reduce((s, z) => s + z.restbetrag, 0)

  return (
    <PageContainer>
      <PageHeader title="Offene Verbindlichkeiten" description="Alle unbezahlten Eingangsrechnungen mit Fälligkeit und Skonto-Frist – als Zahlungsvorschlag für die nächsten Tage." />

      <MetricPanel>
        <KennzahlenZweispaltig>
          <Kennzahl label="Offene Verbindlichkeiten gesamt" wert={formatEuro(summeGesamt)} />
          <Kennzahl
            label="Diese Woche fällig"
            wert={<>{formatEuro(summeDieseWoche)} <span className="text-sm font-normal text-muted-foreground">({dieseWoche.length})</span></>}
          />
        </KennzahlenZweispaltig>
      </MetricPanel>

      <div className="flex flex-wrap gap-2">
        {([
          ['alle', 'Alle'],
          ['ueberfaellig', 'Überfällig'],
          ['diese_woche', 'Diese Woche fällig'],
          ['skonto', 'Skonto noch möglich'],
        ] as [Filter, string][]).map(([f, label]) => (
          <button
            key={f}
            type="button"
            onClick={() => setFilter(f)}
            className={`px-3 py-1.5 text-xs rounded-lg border transition-colors ${
              filter === f
                ? 'bg-blue-600 border-blue-600 text-white'
                : 'border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="text-left">Lieferant</TableHead>
            <TableHead className="text-left hidden sm:table-cell">Rechnungsdatum</TableHead>
            <TableHead className="text-left">Fällig am</TableHead>
            <TableHead className="text-left hidden md:table-cell">Skonto-Frist</TableHead>
            <TableHead className="text-right">Restbetrag</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {/* Laden und Leerzustand als Zeile, die Spaltenköpfe bleiben sichtbar */}
          {isLoading ? (
            <TabelleLeer spalten={5} laedt text="Lade…" />
          ) : gefiltert.length === 0 && (
            <TabelleLeer spalten={5} icon={Invoice01Icon} text="Keine offenen Verbindlichkeiten in dieser Auswahl." />
          )}
          {gefiltert.map(z => (
            <TableRow
              key={z.id}
              onClick={() => navigate(`/rechnungen?open=${z.id}`)}
              className="cursor-pointer"
            >
              <TableCell>
                {z.lieferant_name ?? z.partner_freitext ?? '—'}
                <span className="block text-[10px] text-muted-foreground font-mono">
                  {z.rechnungsnummer ?? z.externe_belegnr ?? ''}
                </span>
              </TableCell>
              <TableCell className="text-muted-foreground hidden sm:table-cell whitespace-nowrap">
                {formatDatum(z.datum)}
              </TableCell>
              <TableCell className={`whitespace-nowrap ${z.ueberfaellig ? 'text-destructive font-medium' : ''}`}>
                {z.faellig_am ? formatDatum(z.faellig_am) : '—'}
              </TableCell>
              <TableCell className="hidden md:table-cell whitespace-nowrap">
                {z.skontoFrist ? (
                  <span className={z.skontoNochMoeglich ? 'text-success' : 'text-muted-foreground'}>
                    {z.skonto_prozent}% bis {formatDatum(z.skontoFrist)}
                  </span>
                ) : (
                  <span className="text-muted-foreground">—</span>
                )}
              </TableCell>
              <TableCell className="text-right font-mono font-semibold whitespace-nowrap">
                {formatEuro(z.restbetrag)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </PageContainer>
  )
}
