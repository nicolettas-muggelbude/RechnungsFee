import { useState, useEffect, useId } from 'react'
import { HugeiconsIcon } from '@hugeicons/react'
import { Tick02Icon, TextIcon } from '@hugeicons/core-free-icons'
import { CheckIcon, ChevronsUpDownIcon } from 'lucide-react'
import { cn } from 'cn'
import { Button } from '@/components/button/components/button'
import { StatusBadge } from '@/components/status-badge/components/status-badge'
import {
  COMBOBOX_EMPTY_CLASS_NAME,
  COMBOBOX_FOOTER_CLASS_NAME,
  COMBOBOX_INPUT_CLASS_NAME,
  COMBOBOX_ITEM_CLASS_NAME,
  COMBOBOX_POPOVER_CLASS_NAME,
} from '@/components/combobox/constants/combobox'
import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/popover'
import { usePortalImDialog } from '@/components/combobox/hooks/use-portal-im-dialog'

export function StammdatenCombobox({
  id,
  items,
  selectedId,
  freitext,
  onChange,
  placeholder = 'Suchen oder frei eingeben…',
}: {
  /** Für die Verknüpfung mit einem Label (htmlFor) */
  id?: string
  items: { id: number; label: string }[]
  selectedId: number | null
  freitext: string
  onChange: (id: number | null, freitext: string) => void
  placeholder?: string
}) {
  const [query, setQuery] = useState(() => {
    if (selectedId != null) {
      return items.find((i) => i.id === selectedId)?.label ?? ''
    }
    return freitext
  })
  const [offen, setOffen] = useState(false)
  const [highlightIdx, setHighlightIdx] = useState(0)
  const { feldRef: inputRef, setzeFeld, container: portalZiel } = usePortalImDialog<HTMLInputElement>()
  const listId = useId()

  // Wenn selectedId / freitext von außen geändert wird (z.B. Formular-Reset)
  useEffect(() => {
    if (selectedId != null) {
      const label = items.find((i) => i.id === selectedId)?.label ?? ''
      setQuery(label)
    } else {
      setQuery(freitext)
    }
  }, [selectedId, freitext, items])

  const q = query.trim()
  const gefiltert = q === ''
    ? []
    : items.filter((i) => i.label.toLowerCase().includes(q.toLowerCase())).slice(0, 50)

  const mehrVorhanden = q !== '' &&
    items.filter((i) => i.label.toLowerCase().includes(q.toLowerCase())).length > 50

  function handleInputChange(v: string) {
    setQuery(v)
    setOffen(v.trim() !== '')
    setHighlightIdx(0)
    onChange(null, v)
  }

  function handleSelect(item: { id: number; label: string }) {
    setQuery(item.label)
    setOffen(false)
    onChange(item.id, '')
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (!offen) {
      if ((e.key === 'ArrowDown' || e.key === 'Enter') && query.trim()) {
        setOffen(true)
        e.preventDefault()
      }
      return
    }
    if (e.key === 'ArrowDown') {
      setHighlightIdx((i) => Math.min(i + 1, gefiltert.length - 1))
      e.preventDefault()
    } else if (e.key === 'ArrowUp') {
      setHighlightIdx((i) => Math.max(i - 1, 0))
      e.preventDefault()
    } else if (e.key === 'Enter') {
      if (gefiltert[highlightIdx]) {
        handleSelect(gefiltert[highlightIdx])
      }
      e.preventDefault()
    } else if (e.key === 'Escape') {
      // Markiert: der umgebende Dialog bleibt offen, nur die Liste schließt
      setOffen(false)
      e.preventDefault()
    }
  }

  function handleBlur() {
    setTimeout(() => setOffen(false), 150)
  }

  const ausgewaehlt = selectedId != null

  return (
    <Popover open={offen} onOpenChange={(o) => { if (!o) setOffen(false) }}>
      <PopoverAnchor asChild>
      <div className="relative">
        <input
          ref={setzeFeld}
          id={id}
          type="text"
          role="combobox"
          aria-expanded={offen}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={offen && gefiltert[highlightIdx] ? `${listId}-${gefiltert[highlightIdx].id}` : undefined}
          value={query}
          onChange={(e) => handleInputChange(e.target.value)}
          onFocus={() => { if (query.trim()) setOffen(true) }}
          onBlur={handleBlur}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          className={cn(COMBOBOX_INPUT_CLASS_NAME, ausgewaehlt ? 'pr-36' : 'pr-10')}
        />
        <div className="absolute inset-y-0 right-1 flex items-center gap-1">
          {ausgewaehlt && (
            <StatusBadge
              label="Stammdaten"
              appearance={{ variant: 'success', icon: Tick02Icon }}
              className="pointer-events-none h-6 text-xs"
            />
          )}
          {query.trim() && (
            <Button
              variant="ghost-muted"
              size="icon-sm"
              type="button"
              tabIndex={-1}
              onClick={() => { setOffen((o) => !o); inputRef.current?.focus() }}
              aria-label={offen ? 'Liste schließen' : 'Liste öffnen'}
            >
              <ChevronsUpDownIcon className="size-4" />
            </Button>
          )}
        </div>
      </div>
      </PopoverAnchor>

      <PopoverContent
        container={portalZiel}
        id={listId}
        role="listbox"
        align="start"
        className={COMBOBOX_POPOVER_CLASS_NAME}
        onOpenAutoFocus={(e) => e.preventDefault()}
        onCloseAutoFocus={(e) => e.preventDefault()}
        onInteractOutside={(e) => { if (inputRef.current?.parentElement?.contains(e.target as Node)) e.preventDefault() }}
      >
          {gefiltert.length === 0 ? (
            <div className={COMBOBOX_EMPTY_CLASS_NAME}>
              <HugeiconsIcon icon={TextIcon} size={16} className="shrink-0" />
              <span>
                Kein Treffer – <span className="text-foreground">„{q}“</span> wird als Freitext übernommen
              </span>
            </div>
          ) : (
            <>
              {gefiltert.map((item, idx) => (
                <button
                  key={item.id}
                  id={`${listId}-${item.id}`}
                  type="button"
                  role="option"
                  aria-selected={item.id === selectedId}
                  tabIndex={-1}
                  data-highlighted={idx === highlightIdx ? '' : undefined}
                  onMouseDown={() => handleSelect(item)}
                  onMouseEnter={() => setHighlightIdx(idx)}
                  className={cn(COMBOBOX_ITEM_CLASS_NAME, 'pr-8')}
                >
                  {item.label}
                  {item.id === selectedId && (
                    <CheckIcon aria-hidden="true" className="absolute right-2.5 size-4 text-muted-foreground" />
                  )}
                </button>
              ))}
              {mehrVorhanden && (
                <div className={COMBOBOX_FOOTER_CLASS_NAME}>Weitere Treffer – Suche verfeinern</div>
              )}
            </>
          )}
      </PopoverContent>
    </Popover>
  )
}
