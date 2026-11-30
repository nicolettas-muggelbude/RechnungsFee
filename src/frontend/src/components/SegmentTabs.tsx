import type { ReactNode } from 'react'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { cn } from 'cn'
import { IconTabs, IconTabsList, IconTabsTrigger } from '@/components/icon-tabs/components/icon-tabs'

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
