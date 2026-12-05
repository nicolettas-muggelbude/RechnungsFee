import type { ReactNode } from 'react'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { InboxIcon } from '@hugeicons/core-free-icons'
import { cn } from 'cn'
import { Spinner } from '@/components/ui/spinner'
import { useKlassisch } from '@/hooks/useAnsicht'

interface LeerZustandProps {
  /** z. B. „Noch keine Bestellungen.“ */
  text: ReactNode
  /** Hugeicon auf der vorderen Karte, Standard ist der Posteingang */
  icon?: IconSvgElement
  /** Lädt noch: Spinner statt Icon */
  laedt?: boolean
  /** Optionaler Button unter dem Text */
  aktion?: ReactNode
  className?: string
}

const KARTE =
  'border-border bg-card absolute inset-0 rounded-xl border [corner-shape:squircle] transition-transform duration-300 ease-out motion-reduce:transition-none'

/**
 * Einheitlicher Leerzustand: drei gestapelte Karten mit Icon, darunter der Text.
 * Für leere Tabellen über TabelleLeer, sonst direkt.
 */
export function LeerZustand({ text, icon = InboxIcon, laedt = false, aktion, className }: LeerZustandProps) {
  const klassisch = useKlassisch()
  if (klassisch) {
    // Design „Klassisch“: nur der Text, grau und zentriert
    return (
      <div aria-busy={laedt || undefined} aria-live={laedt ? 'polite' : undefined}
        className={cn('flex flex-col items-center justify-center gap-3 px-4 py-10 text-center', className)}>
        {laedt && <Spinner className="text-slate-400" />}
        <p className="max-w-sm text-sm text-slate-500 dark:text-slate-400">{text}</p>
        {aktion && !laedt ? <div>{aktion}</div> : null}
      </div>
    )
  }
  return (
    <div
      aria-busy={laedt || undefined}
      aria-live={laedt ? 'polite' : undefined}
      className={cn('group/leer flex flex-col items-center justify-center gap-5 px-4 py-10 text-center', className)}
    >
      <div aria-hidden="true" className="relative size-14">
        {/* hintere Karten, leicht gedreht; beim Überfahren fächern sie weiter auf */}
        <div className={cn(KARTE, 'bg-muted/60 -translate-x-2 -rotate-12 opacity-70 group-hover/leer:-translate-x-4 group-hover/leer:-rotate-[20deg]')} />
        <div className={cn(KARTE, 'bg-muted/60 translate-x-2 rotate-12 opacity-70 group-hover/leer:translate-x-4 group-hover/leer:rotate-[20deg]')} />
        {/* vordere Karte mit Icon, hebt sich beim Überfahren leicht an */}
        <div className={cn(KARTE, 'text-foreground flex items-center justify-center shadow-sm group-hover/leer:-translate-y-1')}>
          {laedt ? <Spinner className="text-muted-foreground" /> : <HugeiconsIcon icon={icon} size={22} strokeWidth={1.75} />}
        </div>
      </div>
      <p className="text-muted-foreground max-w-sm text-sm text-pretty">{text}</p>
      {aktion && !laedt ? <div>{aktion}</div> : null}
    </div>
  )
}
