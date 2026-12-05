import { useState, useEffect, useId } from 'react'
import { useQuery } from '@tanstack/react-query'
import { cn } from 'cn'
import { sucheArtikel, type ArtikelSuche } from '../api/client'
import { artikelNrAnzeige } from '../utils/artikelnummer'
import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/popover'
import { usePortalImDialog } from '@/components/combobox/hooks/use-portal-im-dialog'
import { Badge } from '@/components/status-badge/components/ui/badge'
import { COMBOBOX_ITEM_CLASS_NAME, COMBOBOX_POPOVER_CLASS_NAME } from '@/components/combobox/constants/combobox'

interface Props {
  value: string
  onChange: (v: string) => void
  onArtikelWahl: (a: ArtikelSuche) => void
  placeholder?: string
  className?: string
  inputClassName?: string
}

export function ArtikelAutocomplete({ value, onChange, onArtikelWahl, placeholder = 'Beschreibung', className = '', inputClassName }: Props) {
  const [offen, setOffen] = useState(false)
  const [highlightIdx, setHighlightIdx] = useState(-1)
  const { feldRef: inputRef, setzeFeld, container: portalZiel } = usePortalImDialog<HTMLTextAreaElement>()
  const listId = useId()

  const { data: treffer } = useQuery({
    queryKey: ['artikel-suche', value],
    queryFn: () => sucheArtikel(value),
    enabled: value.length >= 2,
    staleTime: 1000 * 30,
  })

  // Textarea auto-resize
  useEffect(() => {
    const el = inputRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${el.scrollHeight}px`
  }, [value, inputRef])

  const liste = treffer ?? []
  const zeigeDropdown = offen && liste.length > 0

  function waehle(a: ArtikelSuche) {
    onArtikelWahl(a)
    setOffen(false)
    setHighlightIdx(-1)
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (!zeigeDropdown) {
      if (e.key === 'ArrowDown' && liste.length > 0) {
        setOffen(true)
        setHighlightIdx(0)
        e.preventDefault()
      }
      return
    }
    if (e.key === 'ArrowDown') {
      setHighlightIdx((i) => Math.min(i + 1, liste.length - 1))
      e.preventDefault()
    } else if (e.key === 'ArrowUp') {
      setHighlightIdx((i) => Math.max(i - 1, 0))
      e.preventDefault()
    } else if (e.key === 'Enter' && highlightIdx >= 0 && liste[highlightIdx]) {
      // Enter übernimmt nur einen per Pfeiltaste markierten Artikel, sonst bleibt es der Zeilenumbruch
      waehle(liste[highlightIdx])
      e.preventDefault()
    } else if (e.key === 'Escape') {
      setOffen(false)
      e.preventDefault()
    }
  }

  return (
    <Popover open={zeigeDropdown} onOpenChange={(o) => { if (!o) setOffen(false) }}>
      <PopoverAnchor asChild>
        <div className={cn('relative', className)}>
          <textarea
            ref={setzeFeld}
            rows={1}
            value={value}
            role="combobox"
            aria-expanded={zeigeDropdown}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={zeigeDropdown && highlightIdx >= 0 ? `${listId}-${highlightIdx}` : undefined}
            onChange={e => { onChange(e.target.value); setOffen(true); setHighlightIdx(-1) }}
            onFocus={() => value.length >= 2 && setOffen(true)}
            onKeyDown={handleKeyDown}
            placeholder={placeholder}
            className={cn(
              inputClassName ?? 'w-full rounded-lg border border-input bg-transparent px-3 py-2 text-sm outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 dark:bg-input/30',
              'resize-none overflow-hidden leading-snug',
            )}
          />
        </div>
      </PopoverAnchor>
      <PopoverContent
        container={portalZiel}
        id={listId}
        role="listbox"
        align="start"
        className={cn(COMBOBOX_POPOVER_CLASS_NAME, 'max-h-56 min-w-64')}
        onOpenAutoFocus={(e) => e.preventDefault()}
        onCloseAutoFocus={(e) => e.preventDefault()}
        onInteractOutside={(e) => {
          // Klicks ins eigene Textfeld lassen die Liste offen
          if (inputRef.current?.contains(e.target as Node)) e.preventDefault()
        }}
      >
        {liste.map((a, idx) => (
          <button
            key={a.id}
            id={`${listId}-${idx}`}
            type="button"
            role="option"
            aria-selected={idx === highlightIdx}
            tabIndex={-1}
            data-highlighted={idx === highlightIdx ? '' : undefined}
            onMouseEnter={() => setHighlightIdx(idx)}
            onMouseDown={e => {
              e.preventDefault() // verhindert blur am Input
              waehle(a)
            }}
            className={cn(COMBOBOX_ITEM_CLASS_NAME, 'flex-col items-start gap-0.5 py-1.5')}
          >
            <span className="flex items-center gap-1.5 font-medium">
              {a.bezeichnung}
              {a.differenzbesteuerung && (
                <Badge variant="warning" size="sm" shape="rounded">§25a</Badge>
              )}
            </span>
            <span className="text-xs text-muted-foreground">
              {artikelNrAnzeige(a)} · {a.einheit} · {parseFloat(String(a.vk_brutto)).toFixed(2).replace('.', ',')} € (brutto)
            </span>
          </button>
        ))}
      </PopoverContent>
    </Popover>
  )
}
