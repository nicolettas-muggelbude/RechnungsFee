import type { ComponentProps, ReactNode } from 'react'
import { cn } from 'cn'
import { useMxAuto } from '@/hooks/useAnsicht'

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
  return (
    <div
      data-slot="page-container"
      className={cn('flex min-h-full w-full max-w-6xl flex-col gap-6 px-4 pt-10 pb-6 lg:px-6', mxAuto, className)}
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
  return (
    <header data-slot="page-header" className={cn('mb-2 flex shrink-0 flex-col gap-6', className)} {...props}>
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="flex min-w-0 flex-col gap-2">
          <h1 className="text-foreground text-5xl font-normal tracking-tight text-balance">{title}</h1>
          {description && <p className="text-muted-foreground max-w-prose text-sm text-pretty">{description}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </header>
  )
}
