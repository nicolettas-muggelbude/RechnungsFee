import { useEffect, useRef, useState } from 'react'
import { de } from 'react-day-picker/locale'
import type { DateRange, Modifiers } from 'react-day-picker'
import { CalendarIcon } from 'lucide-react'

import { cn } from 'cn'
import { Button } from '@/components/button/components/button'
import { Input } from '@/components/ui/input'
import { Popover, PopoverAnchor, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Calendar } from '@/components/calendar/components/calendar'
import { MonthPicker } from '@/components/calendar/components/month-picker'
import { usePortalImDialog } from '@/components/combobox/hooks/use-portal-im-dialog'

// ---------------------------------------------------------------------------
// Datumsfelder auf dem Notra-Kalender
// ---------------------------------------------------------------------------
// DateInput (ein Tag), DateRangeInput (Zeitraum) und MonthInput (Monat) öffnen
// ihren Kalender im Popover, nicht im nativen Picker: Unter WebKitGTK (Tauri auf
// Linux) blieb der native Picker nach der Auswahl offen stehen (Issue #384/#386).
// Werte bleiben ISO-Strings: "JJJJ-MM-TT", beim Monat "JJJJ-MM".

function isoToGerman(iso: string): string {
  if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return ''
  return `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(0, 4)}`
}

function germanToIso(s: string): string {
  const m = s.match(/^(\d{1,2})\.(\d{1,2})\.(\d{2}|\d{4})$/)
  if (!m) return ''
  const dd = m[1].padStart(2, '0')
  const mm = m[2].padStart(2, '0')
  const y = m[3].length === 2 ? `20${m[3]}` : m[3]
  const dt = isoToDate(`${y}-${mm}-${dd}`)
  if (!dt || dt.getFullYear() !== +y || dt.getMonth() + 1 !== +mm || dt.getDate() !== +dd) return ''
  return `${y}-${mm}-${dd}`
}

function isoToDate(iso: string): Date | undefined {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return undefined
  const date = new Date(`${iso}T00:00:00`)
  return Number.isNaN(date.getTime()) ? undefined : date
}

function monatIso(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`
}

function dateToIso(date: Date): string {
  return `${monatIso(date)}-${String(date.getDate()).padStart(2, '0')}`
}

function heuteLokal(): Date {
  const jetzt = new Date()
  return new Date(jetzt.getFullYear(), jetzt.getMonth(), jetzt.getDate())
}

// Die Monats-/Jahresauswahl reicht von Januar vor fünf Jahren bis Ende des
// übernächsten Jahres. Liegt ein gesetztes Datum weiter außen, wächst sie mit.
function fenster(punkte: Array<Date | undefined>): { startMonth: Date; endMonth: Date } {
  const jahr = new Date().getFullYear()
  let startMonth = new Date(jahr - 5, 0, 1)
  let endMonth = new Date(jahr + 2, 11, 1)
  for (const punkt of punkte) {
    if (!punkt) continue
    const monat = new Date(punkt.getFullYear(), punkt.getMonth(), 1)
    if (monat < startMonth) startMonth = monat
    if (monat > endMonth) endMonth = monat
  }
  return { startMonth, endMonth }
}

function tagesLabel(date: Date, modifiers: Modifiers): string {
  const name = new Intl.DateTimeFormat('de-DE', {
    weekday: 'long', day: 'numeric', month: 'long', year: 'numeric',
  }).format(date)
  const rolle = modifiers.range_start && modifiers.range_end ? 'ausgewählt'
    : modifiers.range_start ? 'Beginn des Zeitraums'
      : modifiers.range_end ? 'Ende des Zeitraums'
        : modifiers.range_middle ? 'im Zeitraum'
          : modifiers.selected ? 'ausgewählt' : ''
  const tag = modifiers.today ? `Heute, ${name}` : name
  return rolle ? `${tag}, ${rolle}` : tag
}

function maskGermanDate(raw: string, previous: string): string {
  let s = raw.replace(/[^0-9.]/g, '').replace(/\.{2,}/g, '.')
  if (raw.length >= previous.length) {
    const digits = s.replace(/\./g, '')
    if (digits.length === 2 && !s.includes('.')) s += '.'
    else if (digits.length === 4 && s.split('.').length === 2 && !s.endsWith('.')) s += '.'
  }
  const parts = s.split('.')
  if (parts.length === 3 && parts[2].length > 4) s = `${parts[0]}.${parts[1]}.${parts[2].slice(0, 4)}`
  return s
}

// Gemeinsame Kalender-Einstellungen: deutsche Namen, Monats-/Jahresauswahl im Titel
const KALENDER = {
  captionLayout: 'dropdown',
  locale: de,
  labels: {
    labelDayButton: tagesLabel,
    labelMonthDropdown: () => 'Monat wählen',
    labelNext: () => 'Nächster Monat',
    labelPrevious: () => 'Vorheriger Monat',
    labelYearDropdown: () => 'Jahr wählen',
  },
  pickerLabels: {
    nextYear: 'Nächstes Jahr',
    nextYears: 'Nächste Jahre',
    previousYear: 'Vorheriges Jahr',
    previousYears: 'Vorherige Jahre',
  },
} as const

const POPOVER = 'w-auto gap-0 rounded-2xl bg-card p-0'
const DATUM = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' })
const KURZ = new Intl.DateTimeFormat('de-DE', { day: 'numeric', month: 'short' })
const MONAT = new Intl.DateTimeFormat('de-DE', { month: 'long', year: 'numeric' })

// Escape schließt nur den Kalender: markiert, damit der umgebende Dialog offen bleibt
function escapeMarkieren(e: React.KeyboardEvent) {
  if (e.key === 'Escape') e.preventDefault()
}

// ---------------------------------------------------------------------------
// Ein Tag: Textfeld (TT.MM.JJJJ) mit Kalender-Knopf
// ---------------------------------------------------------------------------

interface DateInputProps {
  /** Für die Verknüpfung mit einem Label (htmlFor) */
  id?: string
  value: string
  onChange: (value: string) => void
  required?: boolean
  className?: string
  min?: string
  max?: string
}

export function DateInput({ id, value, onChange, required, className, min, max }: DateInputProps) {
  const [text, setText] = useState(() => isoToGerman(value))
  const [invalid, setInvalid] = useState(false)
  const [offen, setOffen] = useState(false)
  const prevValue = useRef(value)
  const { setzeFeld, container } = usePortalImDialog<HTMLDivElement>()
  const ausgewaehlt = isoToDate(value)
  const fruehestens = isoToDate(min ?? '')
  const spaetestens = isoToDate(max ?? '')

  // Von außen geänderte Werte (z. B. Formular-Reset) ins Textfeld übernehmen
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (value === prevValue.current) return
    prevValue.current = value
    setText(isoToGerman(value))
    setInvalid(false)
  }, [value])
  /* eslint-enable react-hooks/set-state-in-effect */

  function uebernehmen(iso: string) {
    prevValue.current = iso
    onChange(iso)
  }

  function handleChange(e: React.ChangeEvent<HTMLInputElement>) {
    const s = maskGermanDate(e.target.value, text)
    setText(s)
    setInvalid(false)
    const iso = germanToIso(s)
    if (!s) uebernehmen('')
    else if (iso && (!min || iso >= min) && (!max || iso <= max)) uebernehmen(iso)
  }

  function handleBlur() {
    const iso = germanToIso(text)
    if (iso) setText(isoToGerman(iso))
    setInvalid(Boolean(text) && !iso)
  }

  const grenzen = [
    ...(fruehestens ? [{ before: fruehestens }] : []),
    ...(spaetestens ? [{ after: spaetestens }] : []),
  ]

  return (
    <Popover open={offen} onOpenChange={setOffen}>
      <PopoverAnchor asChild>
        <div ref={setzeFeld} className="relative" onKeyDown={(e) => offen && escapeMarkieren(e)}>
          <Input
            id={id}
            type="text"
            inputMode="numeric"
            value={text}
            onChange={handleChange}
            onBlur={handleBlur}
            required={required}
            placeholder="TT.MM.JJJJ"
            maxLength={10}
            aria-invalid={invalid || undefined}
            className={cn(className, 'pr-8')}
          />
          <PopoverTrigger asChild>
            <Button
              variant="ghost-muted"
              size="icon-xs"
              type="button"
              tabIndex={-1}
              title="Kalender öffnen"
              aria-label="Kalender öffnen"
              className="absolute inset-y-0 right-1 my-auto"
            >
              <CalendarIcon />
            </Button>
          </PopoverTrigger>
        </div>
      </PopoverAnchor>
      <PopoverContent container={container} align="end" className={POPOVER} onKeyDown={escapeMarkieren}>
        <Calendar
          {...KALENDER}
          {...fenster([fruehestens, spaetestens, ausgewaehlt])}
          autoFocus
          defaultMonth={ausgewaehlt ?? fruehestens ?? new Date()}
          disabled={grenzen.length > 0 ? grenzen : undefined}
          mode="single"
          required
          selected={ausgewaehlt}
          onSelect={(tag) => {
            const iso = dateToIso(tag)
            setText(isoToGerman(iso))
            setInvalid(false)
            uebernehmen(iso)
            setOffen(false)
          }}
        />
      </PopoverContent>
    </Popover>
  )
}

// ---------------------------------------------------------------------------
// Zeitraum: Kalender im Bereichsmodus mit Schnellauswahl
// ---------------------------------------------------------------------------

type Bereich = { from: Date; to: Date }

function monatsBereich(jahr: number, monat: number, monate = 1): Bereich {
  return { from: new Date(jahr, monat, 1), to: new Date(jahr, monat + monate, 0) }
}

const SCHNELLAUSWAHL: Array<{ label: string; bereich: (h: Date) => Bereich }> = [
  { label: 'Letzte 30 Tage', bereich: (h) => ({ from: new Date(h.getFullYear(), h.getMonth(), h.getDate() - 29), to: h }) },
  { label: 'Dieser Monat', bereich: (h) => monatsBereich(h.getFullYear(), h.getMonth()) },
  { label: 'Letzter Monat', bereich: (h) => monatsBereich(h.getFullYear(), h.getMonth() - 1) },
  { label: 'Dieses Quartal', bereich: (h) => monatsBereich(h.getFullYear(), h.getMonth() - (h.getMonth() % 3), 3) },
  { label: 'Letztes Quartal', bereich: (h) => monatsBereich(h.getFullYear(), h.getMonth() - (h.getMonth() % 3) - 3, 3) },
  { label: 'Dieses Jahr', bereich: (h) => monatsBereich(h.getFullYear(), 0, 12) },
  { label: 'Letztes Jahr', bereich: (h) => monatsBereich(h.getFullYear() - 1, 0, 12) },
]

function bereichAusIso(von: string, bis: string): DateRange | undefined {
  const from = isoToDate(von)
  return from ? { from, to: isoToDate(bis) } : undefined
}

function bereichHinweis(range: DateRange | undefined): string {
  if (!range?.from) return 'Wähle den ersten Tag'
  const start = KURZ.format(range.from)
  if (!range.to) return `${start} – wähle den letzten Tag`
  const tage = Math.round((range.to.getTime() - range.from.getTime()) / 86_400_000) + 1
  return `${start} – ${KURZ.format(range.to)} (${tage} ${tage === 1 ? 'Tag' : 'Tage'})`
}

interface DateRangeInputProps {
  /** Für die Verknüpfung mit einem Label (htmlFor) */
  id?: string
  von: string
  bis: string
  onChange: (von: string, bis: string) => void
  /** Knöpfe wie „Letzter Monat“ neben dem Kalender (Standard: an) */
  schnellauswahl?: boolean
  className?: string
}

export function DateRangeInput({ id, von, bis, onChange, schnellauswahl = true, className }: DateRangeInputProps) {
  const [offen, setOffen] = useState(false)
  const [entwurf, setEntwurf] = useState<DateRange | undefined>()
  const [monat, setMonat] = useState(heuteLokal)
  const { setzeFeld, container } = usePortalImDialog<HTMLButtonElement>()
  const auswahl = bereichAusIso(von, bis)
  const anzeige = offen ? entwurf : auswahl
  const heute = heuteLokal()

  function oeffnen(auf: boolean) {
    if (auf) {
      setEntwurf(auswahl)
      setMonat(auswahl?.from ?? heute)
    }
    setOffen(auf)
  }

  function uebernehmen(bereich: Bereich) {
    onChange(dateToIso(bereich.from), dateToIso(bereich.to))
    setOffen(false)
  }

  return (
    <Popover open={offen} onOpenChange={oeffnen}>
      <PopoverTrigger asChild>
        <Button
          ref={setzeFeld}
          id={id}
          type="button"
          variant="outline"
          className={cn('justify-start font-normal tabular-nums', !auswahl && 'text-muted-foreground', className)}
        >
          <CalendarIcon className="text-muted-foreground" />
          {auswahl?.from
            ? `${DATUM.format(auswahl.from)} – ${auswahl.to ? DATUM.format(auswahl.to) : '…'}`
            : 'Zeitraum wählen'}
        </Button>
      </PopoverTrigger>
      <PopoverContent container={container} align="start" className={cn(POPOVER, 'sm:flex-row')} onKeyDown={escapeMarkieren}>
        {schnellauswahl && (
          <div role="group" aria-label="Schnellauswahl" className="grid grid-cols-2 content-start gap-1 border-b p-3 sm:grid-cols-1 sm:border-e sm:border-b-0">
            {SCHNELLAUSWAHL.map(({ label, bereich }) => {
              const b = bereich(heute)
              const aktiv = von === dateToIso(b.from) && bis === dateToIso(b.to)
              return (
                <Button
                  key={label}
                  type="button"
                  size="sm"
                  variant={aktiv ? 'outline' : 'ghost-muted'}
                  aria-pressed={aktiv}
                  className="justify-start"
                  onClick={() => uebernehmen(b)}
                >
                  {label}
                </Button>
              )
            })}
          </div>
        )}
        <div>
          <Calendar
            {...KALENDER}
            {...fenster([anzeige?.from, anzeige?.to])}
            autoFocus
            mode="range"
            numberOfMonths={2}
            rangePreview
            month={monat}
            onMonthChange={setMonat}
            selected={anzeige}
            onSelect={(bereich) => {
              // Der zweite Klick schließt den Zeitraum ab und übernimmt ihn
              if (bereich?.from && bereich.to && entwurf?.from && !entwurf.to) uebernehmen({ from: bereich.from, to: bereich.to })
              else setEntwurf(bereich)
            }}
          />
          <p className="text-muted-foreground px-3 pb-3 text-sm tabular-nums" aria-live="polite">
            {bereichHinweis(anzeige)}
          </p>
        </div>
      </PopoverContent>
    </Popover>
  )
}

// ---------------------------------------------------------------------------
// Monat: Monatsraster im Stil des Kalenders, Wert "JJJJ-MM"
// ---------------------------------------------------------------------------

interface MonthInputProps {
  id?: string
  value: string
  onChange: (value: string) => void
  className?: string
  'aria-label'?: string
}

export function MonthInput({ id, value, onChange, className, 'aria-label': ariaLabel }: MonthInputProps) {
  const [offen, setOffen] = useState(false)
  const { setzeFeld, container } = usePortalImDialog<HTMLButtonElement>()
  const ausgewaehlt = /^\d{4}-\d{2}$/.test(value) ? isoToDate(`${value}-01`) : undefined

  return (
    <Popover open={offen} onOpenChange={setOffen}>
      <PopoverTrigger asChild>
        <Button
          ref={setzeFeld}
          id={id}
          type="button"
          variant="outline"
          aria-label={ariaLabel}
          className={cn('justify-start font-normal', !ausgewaehlt && 'text-muted-foreground', className)}
        >
          <CalendarIcon className="text-muted-foreground" />
          {ausgewaehlt ? MONAT.format(ausgewaehlt) : 'Monat wählen'}
        </Button>
      </PopoverTrigger>
      <PopoverContent container={container} align="start" className={POPOVER} onKeyDown={escapeMarkieren}>
        <MonthPicker
          {...fenster([ausgewaehlt])}
          labels={{ grid: 'Monat wählen', previousYear: 'Vorheriges Jahr', nextYear: 'Nächstes Jahr' }}
          locale="de-DE"
          selected={ausgewaehlt}
          onSelect={(monat) => {
            onChange(monatIso(monat))
            setOffen(false)
          }}
        />
      </PopoverContent>
    </Popover>
  )
}
