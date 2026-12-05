import { useState, useEffect, useId } from 'react'
import { CheckIcon, ChevronsUpDownIcon } from 'lucide-react'
import { cn } from 'cn'
import { Button } from '@/components/button/components/button'
import {
  COMBOBOX_EMPTY_CLASS_NAME,
  COMBOBOX_FOOTER_CLASS_NAME,
  COMBOBOX_INPUT_CLASS_NAME,
  COMBOBOX_ITEM_CLASS_NAME,
  COMBOBOX_POPOVER_CLASS_NAME,
} from '@/components/combobox/constants/combobox'
import { Popover, PopoverAnchor, PopoverContent } from '@/components/ui/popover'
import { usePortalImDialog } from '@/components/combobox/hooks/use-portal-im-dialog'
import { LAENDER, type Land } from '../utils/laender'

/**
 * Such-Combobox für die Länderauswahl (Issue #401) - Interaktionsmuster von
 * StammdatenCombobox.tsx übernommen (Filter, Pfeiltasten, Enter/Escape, Außenklick),
 * aber bewusst eine eigenständige Komponente statt Wiederverwendung: Ein Land ist immer
 * eines aus der festen Liste, der dortige Freitext-Fallback ("Kein Treffer - wird als
 * Freitext übernommen", für offene Einmalkunden-Namen gedacht) wäre hier falsch - ein
 * Tippfehler dürfte nie als "gültiges" Land durchgehen.
 */
export function LandCombobox({
  id,
  value,
  onChange,
  placeholder = 'Land suchen…',
}: {
  /** Für die Verknüpfung mit einem Label (htmlFor) */
  id?: string
  value: string
  onChange: (code: string) => void
  placeholder?: string
}) {
  const aktuellesLand = () => LAENDER.find((l) => l.code === value)
  const [query, setQuery] = useState(() => aktuellesLand()?.name ?? '')
  const [offen, setOffen] = useState(false)
  const [highlightIdx, setHighlightIdx] = useState(0)
  const { feldRef: inputRef, setzeFeld, container: portalZiel } = usePortalImDialog<HTMLInputElement>()
  const listId = useId()

  // Wenn value von außen geändert wird (z.B. Formular-Reset)
  useEffect(() => {
    setQuery(aktuellesLand()?.name ?? '')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value])

  const q = query.trim().toLowerCase()
  const alleTreffer = q === ''
    ? LAENDER
    : LAENDER.filter((l) => l.name.toLowerCase().includes(q) || l.code.toLowerCase().includes(q))
  const gefiltert = alleTreffer.slice(0, q === '' ? 20 : 50)
  const mehrVorhanden = alleTreffer.length > gefiltert.length

  function handleInputChange(v: string) {
    setQuery(v)
    setOffen(true)
    setHighlightIdx(0)
  }

  function handleSelect(land: Land) {
    setQuery(land.name)
    setOffen(false)
    onChange(land.code)
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (!offen) {
      if (e.key === 'ArrowDown' || e.key === 'Enter') {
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
    setTimeout(() => {
      setOffen(false)
      // Kein Freitext-Fallback: ohne gültige Auswahl auf den zuletzt gültigen Code
      // zurückspringen, damit kein Tippfehler als "Land" stehen bleibt.
      setQuery(aktuellesLand()?.name ?? '')
    }, 150)
  }

  return (
    <Popover open={offen} onOpenChange={(o) => { if (!o) setOffen(false) }}>
      <PopoverAnchor asChild>
      <div className="relative">
        <input
          ref={setzeFeld}
          type="text"
          id={id}
          role="combobox"
          // Ohne verknüpftes Label heißt das Feld für Screenreader „Land“
          aria-label={id ? undefined : 'Land'}
          aria-expanded={offen}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={offen && gefiltert[highlightIdx] ? `${listId}-${gefiltert[highlightIdx].code}` : undefined}
          value={query}
          onChange={(e) => handleInputChange(e.target.value)}
          onFocus={() => setOffen(true)}
          onBlur={handleBlur}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          className={cn(COMBOBOX_INPUT_CLASS_NAME, 'pr-10')}
        />
        <Button
          variant="ghost-muted"
          size="icon-sm"
          type="button"
          tabIndex={-1}
          onClick={() => { setOffen((o) => !o); inputRef.current?.focus() }}
          aria-label={offen ? 'Liste schließen' : 'Liste öffnen'}
          className="absolute inset-y-0 right-1 my-auto"
        >
          <ChevronsUpDownIcon className="size-4" />
        </Button>
      </div>
      </PopoverAnchor>

      <PopoverContent
        container={portalZiel}
        id={listId}
        role="listbox"
        align="start"
        className={cn(COMBOBOX_POPOVER_CLASS_NAME, 'min-w-48')}
        onOpenAutoFocus={(e) => e.preventDefault()}
        onCloseAutoFocus={(e) => e.preventDefault()}
        onInteractOutside={(e) => { if (inputRef.current?.parentElement?.contains(e.target as Node)) e.preventDefault() }}
      >
          {gefiltert.length === 0 ? (
            <div className={COMBOBOX_EMPTY_CLASS_NAME}>Kein Treffer</div>
          ) : (
            <>
              {gefiltert.map((land, idx) => (
                <button
                  key={land.code}
                  id={`${listId}-${land.code}`}
                  type="button"
                  role="option"
                  aria-selected={land.code === value}
                  tabIndex={-1}
                  data-highlighted={idx === highlightIdx ? '' : undefined}
                  onMouseDown={() => handleSelect(land)}
                  onMouseEnter={() => setHighlightIdx(idx)}
                  className={cn(COMBOBOX_ITEM_CLASS_NAME, 'pr-8')}
                >
                  <span aria-hidden="true" className="w-6 shrink-0 text-xs text-muted-foreground tabular-nums">{land.code}</span>
                  {land.name}
                  {land.code === value && (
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
