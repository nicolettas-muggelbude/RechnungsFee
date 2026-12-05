import { Fragment, useState } from 'react'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { Csv02Icon, MoreHorizontalIcon, Pdf02Icon, Xml02Icon } from '@hugeicons/core-free-icons'

import { Button } from '@/components/button/components/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/dropdown-menu/components/dropdown-menu'

type ExportFormat = 'pdf' | 'csv' | 'xml' | 'elster-csv'

const FORMAT: Record<ExportFormat, { label: string; icon: IconSvgElement }> = {
  pdf: { label: 'PDF', icon: Pdf02Icon },
  csv: { label: 'CSV', icon: Csv02Icon },
  xml: { label: 'ELSTER-XML', icon: Xml02Icon },
  'elster-csv': { label: 'ELSTER-CSV', icon: Csv02Icon },
}

interface ExportGruppe<F extends ExportFormat> {
  onExport: (format: F) => void | Promise<void>
  formats?: F[]
  /** Was exportiert wird, z. B. „Kassenbuch“: „Kassenbuch als PDF exportieren“ */
  was?: string
}

interface ExportButtonsProps<F extends ExportFormat = ExportFormat> extends ExportGruppe<F> {
  /** Weitere Exporte im selben Menü, durch eine Linie getrennt */
  zusatz?: ExportGruppe<F>
  /** Höhe passend zu den Nachbar-Knöpfen: icon-lg neben lg, icon-sm neben sm */
  size?: 'icon-sm' | 'icon' | 'icon-lg'
  className?: string
}

/** Export-Menü hinter einem Drei-Punkte-Knopf: „Als PDF exportieren“, „Als CSV exportieren“. Issue #259. */
export function ExportButtons<F extends ExportFormat = ExportFormat>({ onExport, formats, was, zusatz, size = 'icon-lg', className }: ExportButtonsProps<F>) {
  const [laedt, setLaedt] = useState(false)
  const gruppen = [{ onExport, formats, was }, ...(zusatz ? [zusatz] : [])]

  async function handle(gruppe: ExportGruppe<F>, format: F) {
    setLaedt(true)
    try {
      await gruppe.onExport(format)
    } finally {
      setLaedt(false)
    }
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button type="button" variant="outline" size={size} loading={laedt} aria-label="Exportieren" title="Exportieren" className={className}>
          <HugeiconsIcon icon={MoreHorizontalIcon} size={18} aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {gruppen.map((gruppe, i) => (
          <Fragment key={gruppe.was ?? i}>
            {i > 0 && <DropdownMenuSeparator />}
            {(gruppe.formats ?? (['pdf', 'csv'] as F[])).map((format) => (
              <DropdownMenuItem key={format} onSelect={() => handle(gruppe, format)}>
                <HugeiconsIcon icon={FORMAT[format].icon} size={16} aria-hidden="true" />
                {gruppe.was ? `${gruppe.was} als` : 'Als'} {FORMAT[format].label} exportieren
              </DropdownMenuItem>
            ))}
          </Fragment>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
