import type { ReactNode } from 'react'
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
}

/** Eine Kennzahl im Notra-MetricPanel: Beschriftung und Wert. */
export function Kennzahl({ label, wert, hinweis, negativ = false }: KennzahlProps) {
  return (
    <MetricPanelItem>
      <MetricPanelLabel className={hinweis ? 'flex items-center gap-1' : undefined}>
        {label}
        {hinweis}
      </MetricPanelLabel>
      <MetricPanelContent>
        <MetricPanelValue className={cn(negativ && 'text-destructive')}>{wert}</MetricPanelValue>
      </MetricPanelContent>
    </MetricPanelItem>
  )
}

export { MetricPanel, MetricPanelChart, MetricPanelChartHeader, MetricPanelChartTitle, MetricPanelGrid }
