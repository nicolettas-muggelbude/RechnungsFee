import { useState } from 'react'
import { InformationCircleIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { cn } from 'cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/tooltip/components/tooltip'

type HAlign = 'left' | 'center' | 'right'

interface Props {
  text: string
  side?: 'top' | 'bottom'
  align?: HAlign
  className?: string
}

const ALIGN = { left: 'start', center: 'center', right: 'end' } as const

/** Info-Symbol mit Erklärung im Notra-Tooltip (Hover, Fokus oder Klick/Tippen) */
export function InfoTooltip({ text, side = 'top', align = 'left', className }: Props) {
  const [offen, setOffen] = useState(false)

  return (
    <Tooltip open={offen} onOpenChange={setOffen}>
      <TooltipTrigger
        aria-label="Mehr Informationen"
        className={cn(
          'inline-flex cursor-help items-center rounded-full text-muted-foreground outline-none transition-colors hover:text-foreground focus-visible:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50',
          className,
        )}
        onClick={(e) => {
          // Info-Symbole sitzen oft in klickbaren Zeilen/Karten
          e.stopPropagation()
          setOffen((o) => !o)
        }}
      >
        <HugeiconsIcon icon={InformationCircleIcon} size={14} />
      </TooltipTrigger>
      <TooltipContent side={side} align={ALIGN[align]} sideOffset={6}>
        <div className="max-w-72 py-0.5 text-xs leading-relaxed text-pretty">{text}</div>
      </TooltipContent>
    </Tooltip>
  )
}
