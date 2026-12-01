import type { ReactNode } from 'react'
import { InstrumentEmpty } from '@/components/card/components/instrument-module'
import { TableCell, TableRow } from '@/components/table/components/table'

interface TabelleLeerProps {
  /** z. B. „Keine Buchungen im Zeitraum“ */
  text: string
  /** Anzahl Spalten der Tabelle, damit die Zeile über die volle Breite geht */
  spalten: number
  /** Lädt noch: zeigt einen Spinner statt des Leerzustands */
  laedt?: boolean
  /** Optionaler Button, z. B. „Erste Buchung anlegen“ */
  aktion?: ReactNode
}

/** Leerzustand als Tabellenzeile (Notra InstrumentEmpty) */
export function TabelleLeer({ text, spalten, laedt = false, aktion }: TabelleLeerProps) {
  return (
    <TableRow>
      <TableCell colSpan={spalten} className="h-auto p-0">
        <InstrumentEmpty message={text} busy={laedt} action={aktion} className="min-h-40" />
      </TableCell>
    </TableRow>
  )
}

/** Leerzustand ohne Tabelle, z. B. statt einer leeren Liste */
export function Leer({ text, laedt = false, aktion, className }: Omit<TabelleLeerProps, 'spalten'> & { className?: string }) {
  return <InstrumentEmpty message={text} busy={laedt} action={aktion} className={className ?? 'min-h-40'} />
}
