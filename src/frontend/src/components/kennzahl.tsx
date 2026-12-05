import type { ComponentProps, ReactNode } from 'react'
import { cn } from 'cn'
import {
  MetricPanel,
  MetricPanelChart,
  MetricPanelChartHeader,
  MetricPanelChartTitle,
  MetricPanelContent,
  MetricPanelGrid,
  MetricPanelItem,
  MetricPanelLabel,
  MetricPanelValue,
} from '@/components/metric-panel/components/metric-panel'

interface KennzahlProps {
  label: ReactNode
  wert: ReactNode
  /** Erklärung neben der Beschriftung, z. B. ein Info-Tooltip */
  hinweis?: ReactNode
  /** Wert in Warnfarbe, z. B. bei Verlust */
  negativ?: boolean
  /** Macht die Kachel zum Button, z. B. „im Journal anzeigen“ */
  onClick?: () => void
  /** Kurzer Hilfetext beim Überfahren */
  title?: string
  /** Kleiner Zusatz neben dem Wert, z. B. die Veränderung zum Vorjahr */
  zusatz?: ReactNode
}

/** Eine Kennzahl im Notra-MetricPanel: Beschriftung und Wert. */
export function Kennzahl({ label, wert, hinweis, negativ = false, onClick, title, zusatz }: KennzahlProps) {
  return (
    <MetricPanelItem
      title={title}
      render={onClick ? <button type="button" onClick={onClick} /> : undefined}
      className={cn(
        onClick &&
          'cursor-pointer text-left outline-none transition-colors hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset',
      )}
    >
      <MetricPanelLabel className={hinweis ? 'flex items-center gap-1' : undefined}>
        {label}
        {hinweis}
      </MetricPanelLabel>
      <MetricPanelContent>
        <MetricPanelValue className={cn(negativ && 'text-destructive')}>{wert}</MetricPanelValue>
        {zusatz && <span className="text-muted-foreground text-xs tabular-nums">{zusatz}</span>}
      </MetricPanelContent>
    </MetricPanelItem>
  )
}

/**
 * Raster für genau zwei Kennzahlen. Notra kennt nur 3 oder 4 Spalten;
 * die Trennlinien der 3er-Variante passen auch für zwei Spalten.
 */
export function KennzahlenZweispaltig({ className, ...props }: ComponentProps<typeof MetricPanelGrid>) {
  return <MetricPanelGrid {...props} columns={3} className={cn('@sm/metric-panel:grid-cols-2', className)} />
}

/**
 * Das Notra-Kennzahlenraster ohne eigenen grauen Rahmen, zum Einsetzen in eine
 * TitleCard (contentClassName="p-0"). Der Container liefert die Breiten-Abfragen
 * (@container/metric-panel), die sonst der MetricPanel-Rahmen setzt.
 */
export function KennzahlenRaster({ className, ...props }: ComponentProps<typeof MetricPanelGrid>) {
  return (
    <div className="@container/metric-panel min-w-0">
      <MetricPanelGrid {...props} className={className} />
    </div>
  )
}

export { MetricPanel, MetricPanelChart, MetricPanelChartHeader, MetricPanelChartTitle, MetricPanelGrid }
