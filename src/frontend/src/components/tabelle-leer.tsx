import type { ComponentProps } from 'react'
import { TableCell, TableRow } from '@/components/table/components/table'
import { LeerZustand } from '@/components/leer-zustand'

type TabelleLeerProps = ComponentProps<typeof LeerZustand> & {
  /** Anzahl Spalten der Tabelle, damit die Zeile über die volle Breite geht */
  spalten: number
}

/** Leerzustand als Zeile in der Tabelle: die Spaltenköpfe bleiben sichtbar */
export function TabelleLeer({ spalten, ...props }: TabelleLeerProps) {
  return (
    <TableRow className="hover:[&>td]:bg-table-card!">
      <TableCell colSpan={spalten} className="h-auto p-0">
        <LeerZustand {...props} />
      </TableCell>
    </TableRow>
  )
}

/** Leerzustand ohne Tabelle, z. B. statt einer leeren Liste */
export { LeerZustand as Leer }
