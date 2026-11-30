import {
  Children,
  Fragment,
  isValidElement,
  useLayoutEffect,
  useRef,
  useState,
  type ChangeEvent,
  type ComponentProps,
  type FocusEvent,
  type ReactElement,
  type ReactNode,
} from 'react'
import { cn } from 'cn'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@/components/select/components/select'
import { usePortalImDialog } from '@/components/combobox/hooks/use-portal-im-dialog'

/**
 * shadcn-Select mit der API eines nativen <select>: nimmt <option>/<optgroup> als Kinder,
 * `value` + `onChange(e)` sowie `{...register('feld')}` aus react-hook-form. Ein verstecktes
 * natives <select> hält Wert, `name` und `ref`, damit Formulare und Handler (`e.target.value`)
 * unverändert funktionieren.
 */

// Radix erlaubt keinen leeren Item-Wert – "" (z. B. „Alle Status") wird intern ersetzt
const LEER = '__leer__'
const intern = (v: string) => (v === '' ? LEER : v)
const extern = (v: string) => (v === LEER ? '' : v)

type Option = { art: 'option'; wert: string; inhalt: ReactNode; disabled?: boolean }
type Gruppe = { art: 'gruppe'; label: ReactNode; optionen: Option[] }

type OptionProps = { value?: string | number; children?: ReactNode; disabled?: boolean }
type GruppeProps = { label?: ReactNode; children?: ReactNode }

function textVon(node: ReactNode): string {
  if (node == null || typeof node === 'boolean') return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(textVon).join('')
  if (isValidElement<{ children?: ReactNode }>(node)) return textVon(node.props.children)
  return ''
}

function leseOptionen(children: ReactNode): (Option | Gruppe)[] {
  const liste: (Option | Gruppe)[] = []
  Children.forEach(children, (kind) => {
    if (!isValidElement(kind)) return
    if (kind.type === Fragment) {
      liste.push(...leseOptionen((kind as ReactElement<{ children?: ReactNode }>).props.children))
    } else if (kind.type === 'option') {
      const p = (kind as ReactElement<OptionProps>).props
      liste.push({ art: 'option', wert: String(p.value ?? textVon(p.children)), inhalt: p.children, disabled: p.disabled })
    } else if (kind.type === 'optgroup') {
      const p = (kind as ReactElement<GruppeProps>).props
      liste.push({ art: 'gruppe', label: p.label, optionen: leseOptionen(p.children).filter((o): o is Option => o.art === 'option') })
    }
  })
  return liste
}

// Nur Layout-Klassen des alten <select> übernehmen, Farben/Rahmen kommen von shadcn
const LAYOUT = /^(w-|min-w-|max-w-|flex-|shrink|grow|basis-|col-|row-|m[trblxy]?-|-m[trblxy]?-|self-|order-|h-|font-mono|tabular-nums|truncate|text-(xs|sm|base|right|left|center)$)/
function layoutKlassen(className?: string) {
  return (className ?? '')
    .split(/\s+/)
    .filter((k) => LAYOUT.test(k.slice(k.lastIndexOf(':') + 1)))
    .join(' ')
}

type Props = Omit<ComponentProps<'select'>, 'value' | 'defaultValue' | 'multiple'> & {
  value?: string | number | null
  defaultValue?: string | number
  placeholder?: string
}

export function SelectFeld({
  value,
  defaultValue,
  onChange,
  onBlur,
  name,
  id,
  disabled,
  required,
  className,
  children,
  title,
  placeholder,
  ref,
  ...rest
}: Props) {
  const nativ = useRef<HTMLSelectElement | null>(null)
  // Optionsliste im umgebenden Dialog rendern (aria-modal), siehe usePortalImDialog
  const { setzeFeld: setzeTrigger, container: portalZiel } = usePortalImDialog<HTMLButtonElement>()
  const kontrolliert = value !== undefined
  const [eigenerWert, setEigenerWert] = useState(String(defaultValue ?? ''))
  const aktuell = kontrolliert ? String(value ?? '') : eigenerWert

  // Ungesteuert (react-hook-form): Wert übernehmen, den RHF per ref ins native Feld schreibt
  // (auch nach reset()) – läuft daher bewusst nach jedem Render, der Vergleich verhindert Schleifen
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useLayoutEffect(() => {
    if (!kontrolliert && nativ.current && nativ.current.value !== eigenerWert) {
      setEigenerWert(nativ.current.value)
    }
  })

  const optionen = leseOptionen(children)
  const klein = /\b(py-0\.5|py-1|text-xs|h-7)\b/.test(className ?? '')

  function waehle(neu: string) {
    const wert = extern(neu)
    const el = nativ.current
    if (!kontrolliert) setEigenerWert(wert)
    if (!el) return
    el.value = wert
    onChange?.({ target: el, currentTarget: el, type: 'change' } as unknown as ChangeEvent<HTMLSelectElement>)
  }

  const item = (o: Option) => (
    <SelectItem key={o.wert} value={intern(o.wert)} disabled={o.disabled}>
      {o.inhalt}
    </SelectItem>
  )

  return (
    <>
      <Select
        value={intern(aktuell)}
        onValueChange={waehle}
        onOpenChange={(offen) => {
          if (!offen && nativ.current) onBlur?.({ target: nativ.current, type: 'blur' } as unknown as FocusEvent<HTMLSelectElement>)
        }}
        disabled={disabled}
      >
        <SelectTrigger
          ref={setzeTrigger}
          id={id}
          title={title}
          size={klein ? 'sm' : 'default'}
          aria-invalid={rest['aria-invalid']}
          aria-label={rest['aria-label']}
          aria-labelledby={rest['aria-labelledby']}
          aria-describedby={rest['aria-describedby']}
          aria-required={required || rest['aria-required'] || undefined}
          className={cn('min-w-0 cursor-pointer', !klein && 'data-[size=default]:h-9', layoutKlassen(className))}
        >
          <SelectValue placeholder={placeholder} />
        </SelectTrigger>
        <SelectContent position="popper" className="max-h-80" container={portalZiel}>
          {optionen.map((o, i) =>
            o.art === 'option' ? item(o) : (
              <SelectGroup key={`g${i}`}>
                <SelectLabel>{o.label}</SelectLabel>
                {o.optionen.map(item)}
              </SelectGroup>
            ),
          )}
        </SelectContent>
      </Select>
      <select
        ref={(el) => {
          nativ.current = el
          if (typeof ref === 'function') ref(el)
          else if (ref) ref.current = el
        }}
        name={name}
        required={required}
        disabled={disabled}
        value={kontrolliert ? aktuell : undefined}
        defaultValue={kontrolliert ? undefined : defaultValue}
        onChange={() => {}}
        aria-hidden
        tabIndex={-1}
        className="sr-only"
      >
        {children}
      </select>
    </>
  )
}
