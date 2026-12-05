import type { ReactNode } from 'react'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { cn } from 'cn'
import { IconTabs, IconTabsList, IconTabsTrigger } from '@/components/icon-tabs/components/icon-tabs'
import { useKlassisch } from '@/hooks/useAnsicht'

export type SegmentTab<T extends string | number> = {
  value: T
  label: ReactNode
  /** Erscheint nur beim aktiven Tab neben dem Text */
  icon: IconSvgElement
  disabled?: boolean
}

type Props<T extends string | number> = {
  value: T
  onChange: (value: T) => void
  tabs: SegmentTab<T>[]
  /** Volle Breite, Tabs teilen sich den Platz gleichmäßig */
  breit?: boolean
  className?: string
  'aria-label'?: string
}

/** Notra-Icon-Tabs als einheitliche Tab-Leiste bzw. Umschalter (z. B. Monat | Tag | Zeitraum | Jahr). */
export function SegmentTabs<T extends string | number>({ value, onChange, tabs, breit, className, 'aria-label': ariaLabel }: Props<T>) {
  const klassisch = useKlassisch()
  if (klassisch) {
    // Design „Klassisch“: Knopfreihe, der aktive Knopf blau gefüllt
    return (
      <div role="group" aria-label={ariaLabel} className={cn('flex flex-wrap gap-1.5', breit ? 'w-full' : 'w-fit', className)}>
        {tabs.map((t) => {
          const aktiv = t.value === value
          return (
            <button
              key={String(t.value)}
              type="button"
              aria-pressed={aktiv}
              disabled={t.disabled}
              onClick={() => onChange(t.value)}
              className={cn(
                'rounded-lg border px-3 py-1.5 text-sm font-medium transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50',
                breit && 'flex-1',
                aktiv
                  ? 'border-primary bg-primary text-primary-foreground'
                  : 'border-slate-300 text-slate-600 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-300 dark:hover:bg-slate-700',
              )}
            >
              {t.label}
            </button>
          )
        })}
      </div>
    )
  }
  return (
    <IconTabs value={value} onValueChange={(v) => onChange(v as T)} className={cn(breit ? 'w-full' : 'w-fit', className)}>
      <IconTabsList value={String(value)} aria-label={ariaLabel} className={cn(breit && 'w-full', 'max-w-full overflow-x-auto')}>
        {tabs.map((t) => (
          <IconTabsTrigger
            key={String(t.value)}
            value={t.value}
            disabled={t.disabled}
            icon={<HugeiconsIcon icon={t.icon} size={16} />}
          >
            {t.label}
          </IconTabsTrigger>
        ))}
      </IconTabsList>
    </IconTabs>
  )
}
