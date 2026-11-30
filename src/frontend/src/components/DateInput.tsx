import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { de } from 'react-day-picker/locale'
import type { DateRange, Modifiers } from 'react-day-picker'

import { cn } from 'cn'
import { Button } from '@/components/button/components/button'
import { Input } from '@/components/ui/input'
import { Calendar } from '@/components/calendar/components/calendar'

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
  if (parseInt(mm) < 1 || parseInt(mm) > 12) return ''
  if (parseInt(dd) < 1 || parseInt(dd) > 31) return ''
  const iso = `${y}-${mm}-${dd}`
  const dt = new Date(iso + 'T00:00:00')
  if (isNaN(dt.getTime())) return ''
  if (dt.getFullYear() !== parseInt(y) || dt.getMonth() + 1 !== parseInt(mm) || dt.getDate() !== parseInt(dd)) return ''
  return iso
}

function isoToDate(iso: string): Date | undefined {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return undefined
  const date = new Date(`${iso}T00:00:00`)
  return Number.isNaN(date.getTime()) ? undefined : date
}

function dateToIso(date: Date): string {
  const monat = String(date.getMonth() + 1).padStart(2, '0')
  const tag = String(date.getDate()).padStart(2, '0')
  return `${date.getFullYear()}-${monat}-${tag}`
}

function monatsanfang(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), 1)
}

function heuteLokal(): Date {
  const jetzt = new Date()
  return new Date(jetzt.getFullYear(), jetzt.getMonth(), jetzt.getDate())
}

function shift(date: Date, tage: number): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + tage)
}

// Dropdown reicht von Januar vor fünf Jahren bis zum Standard-Ende.
// Liegt ein bereits gesetztes Datum weiter außen, wächst das Fenster mit.
function dropdownFenster(standardEnde: Date, punkte: Array<Date | undefined>): { start: Date; ende: Date } {
  const jahr = new Date().getFullYear()
  let start = new Date(jahr - 5, 0, 1)
  let ende = monatsanfang(standardEnde)
  for (const punkt of punkte) {
    if (!punkt) continue
    const monat = monatsanfang(punkt)
    if (monat < start) start = monat
    if (monat > ende) ende = monat
  }
  return { start, ende }
}

const PRESETS = [
  { id: '7', label: 'Letzte 7 Tage', tage: 7 },
  { id: '14', label: 'Letzte 14 Tage', tage: 14 },
  { id: '30', label: 'Letzte 30 Tage', tage: 30 },
  { id: '90', label: 'Letzte 90 Tage', tage: 90 },
] as const

function presetId(range: DateRange | undefined): string {
  if (!range?.from || !range.to) return ''
  const von = dateToIso(range.from)
  const bis = dateToIso(range.to)
  const heute = heuteLokal()
  const heuteIso = dateToIso(heute)
  for (const preset of PRESETS) {
    if (von === dateToIso(shift(heute, 1 - preset.tage)) && bis === heuteIso) return preset.id
  }
  return ''
}

function tagesLabel(date: Date, modifiers: Modifiers): string {
  const name = new Intl.DateTimeFormat('de-DE', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  }).format(date)
  const rolle = modifiers.range_start && modifiers.range_end
    ? 'ausgewählt'
    : modifiers.range_start
      ? 'Beginn des Zeitraums'
      : modifiers.range_end
        ? 'Ende des Zeitraums'
        : modifiers.range_middle
          ? 'im Zeitraum'
          : modifiers.selected
            ? 'ausgewählt'
            : ''
  const heute = modifiers.today ? `Heute, ${name}` : name
  return rolle ? `${heute}, ${rolle}` : heute
}

function maskGermanDate(raw: string, previous: string): string {
  const adding = raw.length >= previous.length
  let s = raw.replace(/[^0-9.]/g, '').replace(/\.{2,}/g, '.')

  if (adding) {
    const digits = s.replace(/\./g, '')
    if (digits.length === 2 && !s.includes('.')) {
      s = s + '.'
    } else if (digits.length === 4 && s.split('.').length === 2 && !s.endsWith('.')) {
      s = s + '.'
    }
  }

  const parts = s.split('.')
  if (parts.length === 3 && parts[2].length > 4) {
    s = `${parts[0]}.${parts[1]}.${parts[2].slice(0, 4)}`
  }
  return s
}

const KALENDER_LABELS = {
  labelDayButton: tagesLabel,
  labelMonthDropdown: () => 'Monat wählen',
  labelNext: () => 'Nächster Monat',
  labelPrevious: () => 'Vorheriger Monat',
  labelYearDropdown: () => 'Jahr wählen',
}

const KALENDER_PICKER_LABELS = {
  nextYear: 'Nächstes Jahr',
  nextYears: 'Nächste Jahre',
  previousYear: 'Vorheriges Jahr',
  previousYears: 'Vorherige Jahre',
}

const formatKurz = new Intl.DateTimeFormat('de-DE', {
  day: 'numeric',
  month: 'short',
})

function bereichHinweis(range: DateRange | undefined): string {
  if (!range?.from) return 'Wähle den ersten Tag'
  const start = formatKurz.format(range.from)
  if (!range.to) return `${start} – wähle den letzten Tag`
  const tage = Math.round((range.to.getTime() - range.from.getTime()) / 86_400_000) + 1
  return `${start} – ${formatKurz.format(range.to)} (${tage} ${tage === 1 ? 'Tag' : 'Tage'})`
}

// ---------------------------------------------------------------------------
// Gerenderter Kalender statt nativem <input type="date">/showPicker()
// ---------------------------------------------------------------------------
// Unter WebKitGTK (Tauri auf Linux) blieb der native Picker nach der Auswahl offen
// stehen (Issue #384/#386). Ein im DOM gerenderter Kalender umgeht das, weil kein
// natives OS-Popup mehr im Spiel ist.

export function DateInput({ id, value, onChange, required, className, min, max }: DateInputProps) {
  const [text, setText] = useState(() => isoToGerman(value))
  const [invalid, setInvalid] = useState(false)
  const [pickerOffen, setPickerOffen] = useState(false)
  const prevValue = useRef(value)
  const rootRef = useRef<HTMLDivElement>(null)
  const ausgewaehlt = isoToDate(value)
  const fruehestens = isoToDate(min ?? '')
  const spaetestens = isoToDate(max ?? '')

  useEffect(() => {
    if (!pickerOffen) return
    function onDocClick(e: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setPickerOffen(false)
      }
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') setPickerOffen(false)
    }
    document.addEventListener('mousedown', onDocClick)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onDocClick)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [pickerOffen])

  useEffect(() => {
    if (value !== prevValue.current) {
      prevValue.current = value
      setText(isoToGerman(value))
      setInvalid(false)
    }
  }, [value])

  function handleChange(e: React.ChangeEvent<HTMLInputElement>) {
    const s = maskGermanDate(e.target.value, text)

    setText(s)
    setInvalid(false)

    if (!s) {
      prevValue.current = ''
      onChange('')
      return
    }

    const iso = germanToIso(s)
    if (iso && (!min || iso >= min) && (!max || iso <= max)) {
      prevValue.current = iso
      onChange(iso)
    }
  }

  function handleBlur() {
    if (!text) { setInvalid(false); return }
    const iso = germanToIso(text)
    if (iso) {
      setInvalid(false)
      setText(isoToGerman(iso))
    } else {
      setInvalid(true)
    }
  }

  function handlePickerSelect(iso: string) {
    prevValue.current = iso
    setText(isoToGerman(iso))
    setInvalid(false)
    onChange(iso)
    setPickerOffen(false)
  }

  const grenzen = [
    ...(fruehestens ? [{ before: fruehestens }] : []),
    ...(spaetestens ? [{ after: spaetestens }] : []),
  ]
  const fenster = dropdownFenster(
    new Date(new Date().getFullYear() + 2, 11, 1),
    [fruehestens, spaetestens, ausgewaehlt],
  )

  return (
    <div
      ref={rootRef}
      className="relative"
      onKeyDown={(e) => {
        // Markiert: der umgebende Dialog bleibt offen, nur der Kalender schließt
        if (pickerOffen && e.key === 'Escape') e.preventDefault()
      }}
    >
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
      <Button
        variant="ghost-muted"
        size="icon-xs"
        type="button"
        onClick={() => setPickerOffen(o => !o)}
        tabIndex={-1}
        title="Kalender öffnen"
        aria-label="Kalender öffnen"
        className="absolute inset-y-0 right-1 my-auto"
      >
        <svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <rect x="3" y="4" width="18" height="18" rx="2" ry="2"/>
          <line x1="16" y1="2" x2="16" y2="6"/>
          <line x1="8" y1="2" x2="8" y2="6"/>
          <line x1="3" y1="10" x2="21" y2="10"/>
        </svg>
      </Button>
      {pickerOffen && (
        <Calendar
          autoFocus
          captionLayout="dropdown"
          className="bg-card border-border absolute top-full right-0 z-50 mt-1 rounded-2xl border shadow-xs"
          defaultMonth={ausgewaehlt ?? fruehestens ?? new Date()}
          disabled={grenzen.length > 0 ? grenzen : undefined}
          endMonth={fenster.ende}
          labels={KALENDER_LABELS}
          locale={de}
          mode="single"
          onSelect={(tag) => {
            if (!tag) return
            handlePickerSelect(dateToIso(tag))
          }}
          pickerLabels={KALENDER_PICKER_LABELS}
          required
          selected={ausgewaehlt}
          startMonth={fenster.start}
        />
      )}
    </div>
  )
}

interface DateRangeInputProps {
  von: string
  bis: string
  onChange: (von: string, bis: string) => void
  className?: string
}

function bereichAusIso(von: string, bis: string): DateRange | undefined {
  const from = isoToDate(von)
  if (!from) return undefined
  return { from, to: isoToDate(bis) }
}

// Zeitraum-Filter: ein Kalender im Bereichsmodus. Ein angefangener Bereich
// (nur der erste Tag) bleibt lokal, bis das Ende gewählt ist.
export function DateRangeInput({ von, bis, onChange, className }: DateRangeInputProps) {
  const [vonText, setVonText] = useState(() => isoToGerman(von))
  const [bisText, setBisText] = useState(() => isoToGerman(bis))
  const [vonInvalid, setVonInvalid] = useState(false)
  const [bisInvalid, setBisInvalid] = useState(false)
  const [offen, setOffen] = useState(false)
  const [waehltEnde, setWaehltEnde] = useState(false)
  const [entwurf, setEntwurf] = useState<DateRange | undefined>(() => bereichAusIso(von, bis))
  const [monat, setMonat] = useState<Date>(() => heuteLokal())
  const [vonLinks, setVonLinks] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const kalenderRef = useRef<HTMLDivElement>(null)
  const vorher = useRef({ von, bis })
  const texte = useRef({ von: vonText, bis: bisText })
  texte.current = { von: vonText, bis: bisText }

  const anzeige = offen ? entwurf : bereichAusIso(von, bis)
  const heute = heuteLokal()
  const fenster = dropdownFenster(heute, [anzeige?.from, anzeige?.to])
  const aktiv = presetId(anzeige)

  useLayoutEffect(() => {
    if (!offen || vonLinks) return
    const el = kalenderRef.current
    if (!el) return
    if (el.getBoundingClientRect().left < 8) setVonLinks(true)
  }, [offen, vonLinks])

  // Von außen geänderte Werte (z. B. Formular-Reset) in die Textfelder übernehmen
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (von === vorher.current.von && bis === vorher.current.bis) return
    vorher.current = { von, bis }
    if (waehltEnde) return
    if (germanToIso(texte.current.von) !== von) setVonText(isoToGerman(von))
    if (germanToIso(texte.current.bis) !== bis) setBisText(isoToGerman(bis))
    setVonInvalid(false)
    setBisInvalid(false)
  }, [von, bis, waehltEnde])
  /* eslint-enable react-hooks/set-state-in-effect */

  useEffect(() => {
    if (!offen) return
    function onDocClick(e: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) schliessen()
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') schliessen()
    }
    document.addEventListener('mousedown', onDocClick)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onDocClick)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [offen, von, bis, waehltEnde])

  function schliessen() {
    setOffen(false)
    if (waehltEnde) {
      setVonText(isoToGerman(von))
      setBisText(isoToGerman(bis))
      setVonInvalid(false)
      setBisInvalid(false)
      setWaehltEnde(false)
    }
    setEntwurf(bereichAusIso(von, bis))
    setVonLinks(false)
  }

  function uebernehmen(start: string, ende: string) {
    let vonIso = start
    let bisIso = ende
    if (vonIso && bisIso && bisIso < vonIso) {
      vonIso = ende
      bisIso = start
    }
    vorher.current = { von: vonIso, bis: bisIso }
    setVonText(isoToGerman(vonIso))
    setBisText(isoToGerman(bisIso))
    setVonInvalid(false)
    setBisInvalid(false)
    setWaehltEnde(false)
    setEntwurf(bereichAusIso(vonIso, bisIso))
    setOffen(false)
    onChange(vonIso, bisIso)
  }

  function handleVonChange(e: React.ChangeEvent<HTMLInputElement>) {
    const s = maskGermanDate(e.target.value, vonText)
    if (waehltEnde) {
      setWaehltEnde(false)
      setBisText(isoToGerman(bis))
    }
    setVonText(s)
    setVonInvalid(false)
    if (!s) {
      onChange('', bis)
      return
    }
    const iso = germanToIso(s)
    if (iso) onChange(iso, bis)
  }

  function handleBisChange(e: React.ChangeEvent<HTMLInputElement>) {
    const s = maskGermanDate(e.target.value, bisText)
    const start = waehltEnde && entwurf?.from ? dateToIso(entwurf.from) : von
    if (waehltEnde) setWaehltEnde(false)
    setBisText(s)
    setBisInvalid(false)
    if (!s) {
      onChange(start, '')
      return
    }
    const iso = germanToIso(s)
    if (!iso) return
    if (start && iso < start) {
      setBisInvalid(true)
      return
    }
    onChange(start, iso)
  }

  function handleBlur(wert: string, setText: (v: string) => void, setInvalid: (v: boolean) => void) {
    if (!wert) {
      setInvalid(false)
      return
    }
    const iso = germanToIso(wert)
    if (iso) {
      setInvalid(false)
      setText(isoToGerman(iso))
    } else {
      setInvalid(true)
    }
  }

  function toggle() {
    if (offen) {
      schliessen()
      return
    }
    const start = bereichAusIso(von, bis)
    setEntwurf(start)
    setMonat(start?.from ?? heuteLokal())
    setVonLinks(false)
    setWaehltEnde(false)
    setOffen(true)
  }

  function handlePreset(tage: number) {
    const ende = heuteLokal()
    const start = shift(ende, 1 - tage)
    setMonat(ende)
    uebernehmen(dateToIso(start), dateToIso(ende))
  }

  function handleRangeSelect(range: DateRange | undefined) {
    if (!range?.from) return
    if (!range.to) {
      setEntwurf({ from: range.from, to: undefined })
      setVonText(isoToGerman(dateToIso(range.from)))
      setBisText('')
      setVonInvalid(false)
      setBisInvalid(false)
      setWaehltEnde(true)
      return
    }
    uebernehmen(dateToIso(range.from), dateToIso(range.to))
  }


  return (
    <div ref={rootRef} className="relative flex items-center gap-2">
      <Input
        type="text"
        inputMode="numeric"
        aria-label="Von"
        value={vonText}
        onChange={handleVonChange}
        onBlur={() => handleBlur(vonText, setVonText, setVonInvalid)}
        placeholder="TT.MM.JJJJ"
        maxLength={10}
        aria-invalid={vonInvalid || undefined}
        className={className}
      />
      <span className="text-sm text-muted-foreground">bis</span>
      <Input
        type="text"
        inputMode="numeric"
        aria-label="Bis"
        value={bisText}
        onChange={handleBisChange}
        onBlur={() => handleBlur(bisText, setBisText, setBisInvalid)}
        placeholder="TT.MM.JJJJ"
        maxLength={10}
        aria-invalid={bisInvalid || undefined}
        className={cn(className, 'pr-8')}
      />
      <Button
        variant="ghost-muted"
        size="icon-xs"
        type="button"
        onMouseDown={(e) => e.preventDefault()}
        onClick={toggle}
        tabIndex={-1}
        title="Zeitraum im Kalender wählen"
        aria-label="Zeitraum im Kalender wählen"
        aria-expanded={offen}
        className="absolute inset-y-0 right-1 my-auto"
      >
        <svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <rect x="3" y="4" width="18" height="18" rx="2" ry="2"/>
          <line x1="16" y1="2" x2="16" y2="6"/>
          <line x1="8" y1="2" x2="8" y2="6"/>
          <line x1="3" y1="10" x2="21" y2="10"/>
        </svg>
      </Button>
      {offen && (
        <div
          ref={kalenderRef}
          className={`absolute top-full z-50 mt-1 max-h-[min(40rem,calc(100dvh-5rem))] w-max max-w-[calc(100vw-2rem)] overflow-auto ${vonLinks ? 'left-0' : 'right-0'}`}
        >
          <div className="bg-card border-border flex flex-col rounded-2xl border shadow-xs sm:flex-row">
            <div className="border-border flex flex-col gap-2 border-b p-3 sm:border-e sm:border-b-0">
              <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-1" role="group" aria-label="Schnellauswahl">
                {PRESETS.map((preset) => (
                  <Button
                    key={preset.id}
                    type="button"
                    size="sm"
                    variant={aktiv === preset.id ? 'outline' : 'ghost-muted'}
                    aria-pressed={aktiv === preset.id}
                    onClick={() => handlePreset(preset.tage)}
                    className="w-full justify-start"
                  >
                    {preset.label}
                  </Button>
                ))}
              </div>
            </div>
            <div className="flex flex-col">
              <Calendar
                autoFocus
                captionLayout="dropdown"
                className="bg-transparent shadow-none sm:[--cell-size:--spacing(10)]"
                disabled={{ after: heute }}
                endMonth={fenster.ende}
                labels={KALENDER_LABELS}
                locale={de}
                mode="range"
                month={monat}
                onMonthChange={setMonat}
                onSelect={handleRangeSelect}
                pickerLabels={KALENDER_PICKER_LABELS}
                required
                resetOnSelect
                selected={anzeige}
                startMonth={fenster.start}
              />
              <p className="text-muted-foreground px-3 pb-3 text-sm tabular-nums" aria-live="polite">
                {bereichHinweis(anzeige)}
              </p>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
