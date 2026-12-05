import { Children, type ReactNode } from 'react'
import { cn } from 'cn'
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from '@/components/table/components/table'
import { TabelleLeer } from '@/components/tabelle-leer'

/** Formular-Abschnitt als Tabelle: Überschrift, Zeilen (Nr | Bezeichnung | Wert), optional Summen im Fuß */
export function ZeilenTabelle({
  titel, beschreibung, nrKopf = 'Zeile', bezeichnungKopf = 'Bezeichnung', wertKopf = 'Betrag',
  leerText, fuss, className, children,
}: {
  titel?: ReactNode
  beschreibung?: ReactNode
  nrKopf?: string
  bezeichnungKopf?: string
  wertKopf?: string
  /** Text, wenn keine Zeilen vorhanden sind */
  leerText?: ReactNode
  /** Summenzeilen (SummenZeile) für den Tabellenfuß */
  fuss?: ReactNode
  className?: string
  children?: ReactNode
}) {
  const leer = Children.toArray(children).length === 0
  return (
    <section className={cn('mb-4', className)}>
      {titel && <h2 className="text-foreground mb-2 px-1 text-sm font-medium">{titel}</h2>}
      {beschreibung && <p className="text-muted-foreground -mt-1 mb-2 px-1 text-xs">{beschreibung}</p>}
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="w-20">{nrKopf}</TableHead>
            <TableHead>{bezeichnungKopf}</TableHead>
            <TableHead className="text-right">{wertKopf}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {leer && leerText ? <TabelleLeer spalten={3} text={leerText} /> : children}
        </TableBody>
        {fuss && <TableFooter>{fuss}</TableFooter>}
      </Table>
    </section>
  )
}

/** Eine Formularzeile: Nummer (Kz./Zeile), Bezeichnung, Wert. Ohne Wert erscheint ein gedämpfter Strich. */
export function Zeile({ nr, label, wert, negativ = false, klein = false, hervorgehoben = false, className }: {
  nr?: ReactNode
  label: ReactNode
  wert?: ReactNode
  negativ?: boolean
  /** gedämpfte, kleinere Bezeichnung (z. B. Steuerbeträge) */
  klein?: boolean
  hervorgehoben?: boolean
  className?: string
}) {
  const leer = wert === undefined || wert === null || wert === ''
  return (
    <TableRow className={className}>
      <TableCell className="text-muted-foreground font-mono text-xs whitespace-nowrap">{nr}</TableCell>
      <TableCell className={cn(klein && 'text-muted-foreground text-xs', hervorgehoben && 'font-semibold')}>{label}</TableCell>
      <TableCell className={cn(
        'text-right whitespace-nowrap',
        hervorgehoben ? 'font-semibold' : 'font-medium',
        leer ? 'text-muted-foreground' : negativ && 'text-destructive',
      )}>
        {leer ? '—' : wert}
      </TableCell>
    </TableRow>
  )
}

/** Summenzeile für den Tabellenfuß (3 Spalten) */
export function SummenZeile({ label, wert, negativ = false }: { label: ReactNode; wert: ReactNode; negativ?: boolean }) {
  return (
    <TableRow>
      <TableCell colSpan={2} className="text-foreground font-semibold">{label}</TableCell>
      <TableCell className={cn('text-right font-semibold whitespace-nowrap', negativ ? 'text-destructive' : 'text-foreground')}>{wert}</TableCell>
    </TableRow>
  )
}

/** Einzelnes Endergebnis (Gewinn/Verlust) als hervorgehobene Tabellenzeile */
export function ErgebnisZeile({ label, wert, negativ = false, className }: {
  label: ReactNode; wert: ReactNode; negativ?: boolean; className?: string
}) {
  return (
    <div className={className}>
      <Table>
        <TableBody>
          <TableRow>
            <TableCell className="text-base font-semibold">{label}</TableCell>
            <TableCell className={cn('text-right text-base font-semibold whitespace-nowrap', negativ && 'text-destructive')}>{wert}</TableCell>
          </TableRow>
        </TableBody>
      </Table>
    </div>
  )
}
