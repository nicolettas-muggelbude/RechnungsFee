import type { ComponentProps, ReactNode } from 'react'
import { cn } from 'cn'
import { useKlassisch, useMxAuto } from '@/hooks/useAnsicht'

// ---------------------------------------------------------------------------
// Seitengerüst: ein Container und ein Kopf für jede Seite
// ---------------------------------------------------------------------------
// Alle Seiten haben dieselbe Breite und dieselben Ränder. Der Titel steht im
// Seitenkopf (nicht in der oberen Leiste, die zeigt nur die Brotkrumen).

/**
 * Rahmen jeder Seite: einheitliche Breite und Abstände. Zentriert oder links,
 * je nach Einstellung „Ausrichtung“ unter Ansicht.
 */
export function PageContainer({ className, ...props }: ComponentProps<'div'>) {
  const mxAuto = useMxAuto()
  const klassisch = useKlassisch()
  return (
    <div
      data-slot="page-container"
      className={cn(
        klassisch
          ? 'flex w-full max-w-5xl flex-col gap-6 px-6 py-8'
          : 'flex min-h-full w-full max-w-6xl flex-col gap-6 px-4 pt-14 pb-6 lg:px-6',
        mxAuto,
        className,
      )}
      {...props}
    />
  )
}

interface PageHeaderProps extends Omit<ComponentProps<'header'>, 'title'> {
  title: ReactNode
  description?: ReactNode
  /** Aktionen rechts neben dem Titel, z. B. „Neue Rechnung“ */
  actions?: ReactNode
}

/** Kopf einer Seite: Titel, optionale Beschreibung und Aktionen. */
export function PageHeader({ title, description, actions, className, children, ...props }: PageHeaderProps) {
  const klassisch = useKlassisch()
  return (
    <header data-slot="page-header" className={cn(klassisch ? 'flex shrink-0 flex-col gap-4' : 'mb-4 flex shrink-0 flex-col gap-8', className)} {...props}>
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className={cn('flex min-w-0 flex-col', klassisch ? 'gap-1' : 'gap-3')}>
          <h1 className={klassisch
            ? 'text-2xl font-bold text-slate-800 dark:text-slate-100'
            : 'text-foreground text-5xl font-normal tracking-tight text-balance'}>{title}</h1>
          {description && <p className={klassisch
            ? 'max-w-prose text-sm text-slate-500 dark:text-slate-400'
            : 'text-muted-foreground max-w-prose text-sm text-pretty'}>{description}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </header>
  )
}
