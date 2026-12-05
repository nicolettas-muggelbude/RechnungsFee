import { useRef, useState, type ButtonHTMLAttributes, type ReactNode, type TextareaHTMLAttributes } from 'react'

/**
 * Issue #583: Textfeld mit Formatierleiste statt reinem Markdown-Hinweis.
 * Knöpfe/Kürzel setzen die Markdown-Zeichen um die Auswahl (bzw. an die Schreibmarke) oder
 * entfernen sie wieder. Gespeichert wird weiter Markdown - PDF und Mail bleiben unverändert.
 * Optional eine kleine Vorschau (fett/kursiv/Zeilenumbruch, ohne HTML - kein innerHTML).
 */
type Props = Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, 'value' | 'onChange'> & {
  value: string
  onChange: (wert: string) => void
  /** Knopf für Links ([Text](URL)) - nur wo die Ausgabe Links kann (Mail-Signatur) */
  links?: boolean
  /** Vorschau unter dem Feld (fett, kursiv, Zeilenumbrüche) */
  vorschau?: boolean
  /** Issue #653: Knopf „Logo“ – fügt das Firmenlogo ein (nur Mail-Signatur, nur wenn ein Logo da ist) */
  logo?: boolean
  /** Issue #653: Knopf „Bild“ – lädt ein Bild hoch und fügt den gelieferten Markdown-Verweis ein */
  bildHochladen?: (datei: File) => Promise<string>
}

const KNOPF = 'min-w-7 h-7 px-1.5 text-xs rounded border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500 inline-flex items-center justify-center'

/** Knopf der Formatierleiste mit Beschriftung beim Überfahren und bei Tastaturfokus. Ersetzt das
 *  title-Attribut, das die Webview der App je nach System nicht oder erst spät anzeigt. */
function Knopf({ hinweis, className = '', children, ...rest }: {
  hinweis: string
  className?: string
  children: ReactNode
} & Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'className' | 'children' | 'type'>) {
  return (
    <span className="relative inline-flex group">
      <button type="button" className={`${KNOPF} ${className}`} onMouseDown={e => e.preventDefault()} {...rest}>
        {children}
      </button>
      <span role="tooltip"
            className="pointer-events-none absolute top-full left-1/2 -translate-x-1/2 mt-1 z-50 hidden group-hover:block group-focus-within:block whitespace-nowrap rounded bg-slate-700 px-2 py-1 text-[11px] font-normal not-italic text-white shadow-lg">
        {hinweis}
      </span>
    </span>
  )
}

/** Einfarbige Symbole in Schriftfarbe (statt Emoji, die jedes System anders und bunt zeichnet) */
function Symbol({ children }: { children: ReactNode }) {
  return (
    <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.5"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {children}
    </svg>
  )
}
const SYMBOL_LINK = (
  <Symbol>
    <path d="M6.5 9.5l3-3" />
    <path d="M7 4.5l1.2-1.2a2.5 2.5 0 0 1 3.5 3.5L10.5 8" />
    <path d="M9 11.5l-1.2 1.2a2.5 2.5 0 0 1-3.5-3.5L5.5 8" />
  </Symbol>
)
const SYMBOL_FIRMA = (
  <Symbol>
    <path d="M3 14V3.5L9 2v12" />
    <path d="M9 6h4v8" />
    <path d="M2 14h12" />
    <path d="M5 5.5h1.5M5 8h1.5M5 10.5h1.5M11 8.5h0.5M11 11h0.5" />
  </Symbol>
)
const SYMBOL_BILD = (
  <Symbol>
    <rect x="2" y="3" width="12" height="10" rx="1.5" />
    <circle cx="5.75" cy="6.25" r="1.1" />
    <path d="M2.5 12l3.5-3.5 2.5 2.5 2-2 3 3" />
  </Symbol>
)

export default function MarkdownTextfeld({
  value, onChange, links = false, vorschau = false, logo = false, bildHochladen, onKeyDown, ...rest
}: Props) {
  const ref = useRef<HTMLTextAreaElement>(null)
  const dateiRef = useRef<HTMLInputElement>(null)
  const [bildFehler, setBildFehler] = useState<string | null>(null)
  const [laedt, setLaedt] = useState(false)

  /** Fügt `text` an der Schreibmarke ein (ersetzt eine Auswahl). */
  function einfuegen(text: string) {
    const ta = ref.current
    const s = ta ? ta.selectionStart : value.length
    const e = ta ? ta.selectionEnd : value.length
    onChange(value.slice(0, s) + text + value.slice(e))
    setzeAuswahl(s + text.length, s + text.length)
  }

  async function bildGewaehlt(datei: File | undefined) {
    if (!datei || !bildHochladen) return
    setBildFehler(null)
    setLaedt(true)
    try {
      einfuegen(await bildHochladen(datei))
    } catch (err) {
      setBildFehler((err as Error).message)
    } finally {
      setLaedt(false)
      if (dateiRef.current) dateiRef.current.value = ''
    }
  }

  function setzeAuswahl(start: number, ende: number) {
    requestAnimationFrame(() => {
      const ta = ref.current
      if (!ta) return
      ta.focus()
      ta.setSelectionRange(start, ende)
    })
  }

  /** Umschließt die Auswahl mit `zeichen`; ist sie schon umschlossen, wird es entfernt. */
  function umschliessen(zeichen: string, platzhalter: string) {
    const ta = ref.current
    if (!ta) return
    const { selectionStart: s, selectionEnd: e } = ta
    const n = zeichen.length
    const davor = value.slice(s - n, s)
    const danach = value.slice(e, e + n)
    // bei * nicht in ein ** hinein greifen (fett ≠ kursiv)
    const echt = zeichen !== '*' || (value[s - n - 1] !== '*' && value[e + n] !== '*')
    if (davor === zeichen && danach === zeichen && echt) {
      onChange(value.slice(0, s - n) + value.slice(s, e) + value.slice(e + n))
      setzeAuswahl(s - n, e - n)
      return
    }
    const text = value.slice(s, e) || platzhalter
    onChange(value.slice(0, s) + zeichen + text + zeichen + value.slice(e))
    setzeAuswahl(s + n, s + n + text.length)
  }

  function link() {
    const ta = ref.current
    if (!ta) return
    const { selectionStart: s, selectionEnd: e } = ta
    const text = value.slice(s, e) || 'Linktext'
    const neu = `[${text}](https://)`
    onChange(value.slice(0, s) + neu + value.slice(e))
    const urlStart = s + text.length + 3
    setzeAuswahl(urlStart, urlStart + 8)
  }

  function tasten(ev: React.KeyboardEvent<HTMLTextAreaElement>) {
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && !ev.shiftKey) {
      const k = ev.key.toLowerCase()
      if (k === 'b') { ev.preventDefault(); umschliessen('**', 'fett') }
      else if (k === 'i') { ev.preventDefault(); umschliessen('*', 'kursiv') }
      else if (k === 'k' && links) { ev.preventDefault(); link() }
    }
    onKeyDown?.(ev)
  }

  return (
    <div>
      <div role="toolbar" aria-label="Formatierung" className="flex items-center gap-1 mb-1">
        <Knopf hinweis="Fett (Strg+B)" className="font-bold" aria-label="Fett"
          onClick={() => umschliessen('**', 'fett')}>F</Knopf>
        <Knopf hinweis="Kursiv (Strg+I)" className="italic font-serif" aria-label="Kursiv"
          onClick={() => umschliessen('*', 'kursiv')}>K</Knopf>
        {links && (
          <Knopf hinweis="Link einfügen (Strg+K)" aria-label="Link" onClick={link}>{SYMBOL_LINK}</Knopf>
        )}
        {logo && (
          <Knopf hinweis="Firmenlogo einfügen" aria-label="Firmenlogo einfügen"
            onClick={() => einfuegen('![Firmenlogo](logo)')}>{SYMBOL_FIRMA}</Knopf>
        )}
        {bildHochladen && (
          <>
            <Knopf hinweis="Bild von deinem Rechner einfügen" aria-label="Bild einfügen" disabled={laedt}
              onClick={() => dateiRef.current?.click()}>{laedt ? '…' : SYMBOL_BILD}</Knopf>
            <input ref={dateiRef} type="file" accept="image/png,image/jpeg,image/gif,image/webp,image/svg+xml" className="hidden"
              onChange={e => bildGewaehlt(e.target.files?.[0])} />
          </>
        )}
        <span className="ml-1 text-[11px] text-slate-400 dark:text-slate-500">Text markieren, dann Knopf oder Strg+B / Strg+I · Zeilenumbruch mit Enter</span>
      </div>
      {bildFehler && <p className="mb-1 text-xs text-red-600 dark:text-red-400">{bildFehler}</p>}
      <textarea ref={ref} value={value} onChange={e => onChange(e.target.value)} onKeyDown={tasten} {...rest} />
      {vorschau && value.trim() && (
        <div className="mt-1 rounded-lg border border-dashed border-slate-200 dark:border-slate-700 px-3 py-1.5 text-xs text-slate-600 dark:text-slate-300" aria-label="Vorschau">
          <span className="text-[10px] uppercase tracking-wide text-slate-400 dark:text-slate-500 mr-2">Vorschau</span>
          {markdownVorschau(value)}
        </div>
      )}
    </div>
  )
}

/** fett/kursiv/Zeilenumbruch als React-Elemente - gleiche Regeln wie im PDF (`_md()` im Backend). */
export function markdownVorschau(text: string): ReactNode[] {
  const zeilen = text.split('\n')
  return zeilen.flatMap((zeile, zi) => {
    const teile: ReactNode[] = []
    // ohne Lookbehind - ältere WebKitGTK-Versionen (Linux) brechen sonst beim Laden ab
    const re = /\*\*(.+?)\*\*|\*([^*\n]+?)\*/g
    let rest = 0
    let m: RegExpExecArray | null
    while ((m = re.exec(zeile))) {
      if (m.index > rest) teile.push(zeile.slice(rest, m.index))
      teile.push(m[1] !== undefined
        ? <strong key={`${zi}-${m.index}`}>{m[1]}</strong>
        : <em key={`${zi}-${m.index}`}>{m[2]}</em>)
      rest = m.index + m[0].length
    }
    if (rest < zeile.length) teile.push(zeile.slice(rest))
    return zi < zeilen.length - 1 ? [...teile, <br key={`br-${zi}`} />] : teile
  })
}
