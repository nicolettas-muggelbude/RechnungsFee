// Issue #647: neue Kunden aus helloCash abholen und offene Fälle klären. Ohne möglichen Treffer
// legt RechnungsFee den Kunden selbst an; gibt es einen (gleiche E-Mail, Firma oder Name), wird nie
// automatisch zusammengeführt – hier entscheidest du: zuordnen, eigener Kunde oder ignorieren.
import { useCallback, useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  getKunden, HELLOCASH_KUNDEN_KEY, helloCashAbweichungKlaeren, helloCashKundenAbgleich, helloCashKundeKlaeren,
  type HelloCashAbweichung, type HelloCashKundeFall, type HelloCashKundenAbgleich, type Kunde,
} from '../api/client'

const kundenName = (k: Kunde) => k.firmenname || [k.vorname, k.nachname].filter(Boolean).join(' ') || `Kunde ${k.id}`

function Fall({ fall, kunden, onErledigt }: {
  fall: HelloCashKundeFall
  kunden: Kunde[]
  onErledigt: (meldung: string | null) => void
}) {
  // bewusst ohne Vorbelegung: zuordnen erst nach eigener Wahl
  const [kundeId, setKundeId] = useState('')
  const [laeuft, setLaeuft] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const vorschlagIds = new Set(fall.vorschlaege.map(v => v.kunde_id))
  const weitere = kunden.filter(k => k.id != null && !vorschlagIds.has(k.id) && k.aktiv !== false)
    .sort((a, b) => kundenName(a).localeCompare(kundenName(b), 'de'))

  const gewaehlterKunde = kunden.find(k => String(k.id) === kundeId)
  const gewaehlterName = fall.vorschlaege.find(v => String(v.kunde_id) === kundeId)?.name
    ?? (gewaehlterKunde ? kundenName(gewaehlterKunde) : '')
  const gewaehlteAnschrift = gewaehlterKunde
    ? [[gewaehlterKunde.strasse, gewaehlterKunde.hausnummer].filter(Boolean).join(' '),
       [gewaehlterKunde.plz, gewaehlterKunde.ort].filter(Boolean).join(' ')].filter(Boolean).join(', ')
    : ''
  const andereAnschrift = !!fall.anschrift && fall.anschrift !== gewaehlteAnschrift

  async function klaeren(aktion: 'zuordnen' | 'anlegen' | 'ignorieren') {
    setLaeuft(true)
    setFehler(null)
    try {
      const erg = await helloCashKundeKlaeren(fall.hellocash_id, aktion, aktion === 'zuordnen' ? parseInt(kundeId) : undefined)
      const gewaehlt = kunden.find(k => String(k.id) === kundeId)
      const ziel = fall.vorschlaege.find(v => String(v.kunde_id) === kundeId)?.name
        ?? (gewaehlt ? kundenName(gewaehlt) : undefined)
      onErledigt(
        aktion === 'zuordnen'
          ? `${fall.name} → ${ziel ?? 'Kunde'}${erg.adresse_ergaenzt ? ' (Anschrift als zusätzliche Adresse)' : ''}`
          : aktion === 'anlegen' ? `${fall.name} als eigener Kunde angelegt` : `${fall.name} ignoriert`,
      )
    } catch (e) {
      const text = e instanceof Error ? e.message : 'Unbekannter Fehler'
      // schon an anderer Stelle geklärt (z. B. im Hintergrund) → Liste neu laden statt Fehler
      if (text.includes('schon zugeordnet oder ignoriert')) onErledigt(null)
      else setFehler(text)
      setLaeuft(false)
    }
  }

  return (
    <li className="px-3 py-3 space-y-2">
      <div>
        <p className="text-sm font-medium text-slate-800 dark:text-slate-100">
          {fall.name}
          {fall.hellocash_nummer && <span className="text-xs font-normal text-slate-400"> · helloCash-Nr. {fall.hellocash_nummer}</span>}
        </p>
        <p className="text-xs text-slate-500 dark:text-slate-400">
          {[fall.person, fall.anschrift, fall.email].filter(Boolean).join(' · ') || 'ohne Anschrift'}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <select value={kundeId} onChange={e => setKundeId(e.target.value)} disabled={laeuft}
          aria-label={`Kunde für ${fall.name}`}
          className="min-w-0 flex-1 px-2 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100">
          <option value="">– Kunde wählen –</option>
          <optgroup label="Ähnliche Kunden">
            {fall.vorschlaege.map(v => (
              <option key={v.kunde_id} value={v.kunde_id}>
                {v.name}{v.kundennummer ? ` (${v.kundennummer})` : ''}{v.anschrift ? ` – ${v.anschrift}` : ''}
              </option>
            ))}
          </optgroup>
          {weitere.length > 0 && (
            <optgroup label="Alle anderen Kunden">
              {weitere.map(k => (
                <option key={k.id} value={k.id}>
                  {kundenName(k)}{k.kundennummer ? ` (${k.kundennummer})` : ''}
                </option>
              ))}
            </optgroup>
          )}
        </select>
        <button type="button" onClick={() => klaeren('zuordnen')} disabled={laeuft || !kundeId}
          className="px-3 py-1.5 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700 font-medium disabled:opacity-50">
          Zuordnen
        </button>
        <button type="button" onClick={() => klaeren('anlegen')} disabled={laeuft}
          className="px-3 py-1.5 text-sm rounded-lg border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50">
          Eigener Kunde
        </button>
        <button type="button" onClick={() => klaeren('ignorieren')} disabled={laeuft}
          className="px-3 py-1.5 text-sm rounded-lg text-slate-500 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700 disabled:opacity-50">
          Ignorieren
        </button>
      </div>
      {kundeId && (
        <p className="text-xs text-slate-500 dark:text-slate-400">
          Zuordnen: gehört zu {gewaehlterName}.
          {andereAnschrift
            ? ` Die Anschrift ${fall.anschrift} kommt als zusätzliche Adresse dazu, falls es sie dort noch nicht gibt.`
            : ' Die Anschrift ist dieselbe, es kommt keine Adresse dazu.'}
        </p>
      )}
      {fehler && <p className="text-xs text-red-600 dark:text-red-400">{fehler}</p>}
    </li>
  )
}

// Abweichende Felder: je Feld gilt RechnungsFee oder helloCash (Kunden und Artikel)
export type AbweichungAnzeige = Pick<HelloCashAbweichung, 'hellocash_id' | 'name' | 'kundennummer' | 'felder'>

const GEAENDERT_TEXT = { hellocash: 'geändert in helloCash', beide: 'in beiden geändert', neu: 'noch nie abgeglichen' }

function zeitText(iso: string | null | undefined) {
  if (!iso) return '–'
  const d = new Date(iso)
  return isNaN(d.getTime()) ? iso : d.toLocaleString('de-DE', { dateStyle: 'short', timeStyle: 'short' })
}

export function Abweichung({ abweichung, onErledigt, klaeren, zeiten }: {
  abweichung: AbweichungAnzeige
  onErledigt: () => void
  klaeren?: (auswahl: Record<string, 'rf' | 'hc'>) => Promise<void>
  // zuletzt geändert je Seite (Artikel), gezeigt nur bei „in beiden geändert“
  zeiten?: { rf: string | null; hc: string | null }
}) {
  const [auswahl, setAuswahl] = useState<Record<string, 'rf' | 'hc'>>({})
  const [laeuft, setLaeuft] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const vollstaendig = abweichung.felder.every(f => auswahl[f.feld])

  async function uebernehmen() {
    setLaeuft(true)
    setFehler(null)
    try {
      await (klaeren ? klaeren(auswahl) : helloCashAbweichungKlaeren(abweichung.hellocash_id, auswahl))
      onErledigt()
    } catch (e) {
      setFehler(e instanceof Error ? e.message : 'Unbekannter Fehler')
      setLaeuft(false)
    }
  }

  return (
    <li className="px-3 py-3 space-y-2">
      <p className="text-sm font-medium text-slate-800 dark:text-slate-100">
        {abweichung.name}
        {abweichung.kundennummer && <span className="text-xs font-normal text-slate-400"> · {abweichung.kundennummer}</span>}
      </p>
      <table className="w-full text-xs">
        <thead>
          <tr className="text-left text-slate-400">
            <th className="font-normal py-1 pr-2">Feld</th>
            <th className="font-normal py-1 pr-2">RechnungsFee</th>
            <th className="font-normal py-1">helloCash</th>
          </tr>
        </thead>
        <tbody>
          {abweichung.felder.map(f => (
            <tr key={f.feld} className="align-top">
              <td className="py-1 pr-2 text-slate-500 dark:text-slate-400">
                {f.label}
                {f.geaendert && (
                  <span className={`block text-[11px] ${f.geaendert === 'beide' ? 'text-amber-700 dark:text-amber-300' : 'text-slate-400'}`}>
                    {GEAENDERT_TEXT[f.geaendert]}
                  </span>
                )}
              </td>
              {(['rf', 'hc'] as const).map(seite => (
                <td key={seite} className="py-1 pr-2">
                  <label className="flex items-start gap-1.5 cursor-pointer text-slate-700 dark:text-slate-200">
                    <input type="radio" name={`${abweichung.hellocash_id}-${f.feld}`} checked={auswahl[f.feld] === seite}
                      onChange={() => setAuswahl(a => ({ ...a, [f.feld]: seite }))} disabled={laeuft} className="mt-0.5" />
                    <span className="break-all">{seite === 'rf' ? f.rechnungsfee : f.hellocash}</span>
                  </label>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {zeiten && abweichung.felder.some(f => f.geaendert === 'beide') && (
        <p className="text-[11px] text-slate-400">
          Zuletzt geändert (ganzer Artikel, auch Bestand): RechnungsFee {zeitText(zeiten.rf)} · helloCash {zeitText(zeiten.hc)}
        </p>
      )}
      <div className="flex justify-end">
        <button type="button" onClick={uebernehmen} disabled={laeuft || !vollstaendig}
          className="px-3 py-1.5 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700 font-medium disabled:opacity-50">
          {laeuft ? 'Übernehme…' : 'Übernehmen'}
        </button>
      </div>
      {fehler && <p className="text-xs text-red-600 dark:text-red-400">{fehler}</p>}
    </li>
  )
}

export function HelloCashKundenDialog({ onSchliessen }: { onSchliessen: () => void }) {
  const qc = useQueryClient()
  const [ergebnis, setErgebnis] = useState<HelloCashKundenAbgleich | null>(null)
  const [fehler, setFehler] = useState<string | null>(null)
  const [erledigt, setErledigt] = useState<string[]>([])
  const [angelegt, setAngelegt] = useState<string[]>([])
  const [geaendert, setGeaendert] = useState<string[]>([])
  const { data: kunden = [] } = useQuery({ queryKey: ['kunden'], queryFn: getKunden })

  // Abgleich laden; nach jeder Entscheidung erneut, damit die Vorschläge stimmen (ein gerade
  // angelegter Kunde ist sofort als Vorschlag für die übrigen Fälle da)
  // von Hand immer der schnelle Lauf; Zusatzfelder verknüpfter Kunden holt der Hintergrund in Etappen
  const laden = useCallback(() => {
    helloCashKundenAbgleich()
      .then((erg) => {
        setErgebnis(erg)
        setAngelegt(a => [...a, ...erg.angelegt.map(x => x.name)])
        setGeaendert(g => [...g, ...erg.geaendert.map(x => {
          const teile = [
            x.aus_hellocash.length ? `aus helloCash: ${x.aus_hellocash.join(', ')}` : '',
            x.nach_hellocash.length ? `an helloCash: ${x.nach_hellocash.join(', ')}` : '',
          ].filter(Boolean)
          return `${x.name} – ${teile.join('; ')}`
        })])
        qc.setQueryData(HELLOCASH_KUNDEN_KEY, erg)
        qc.invalidateQueries({ queryKey: ['kunden'] })
        qc.invalidateQueries({ queryKey: ['hellocash-verknuepfungen'] })
      })
      .catch((e) => setFehler(e instanceof Error ? e.message : 'Unbekannter Fehler'))
  }, [qc])

  // beim Öffnen auch die Zusatzfelder abgleichen, nach Entscheidungen nur noch Stammdaten
  useEffect(() => { laden() }, [laden])

  function fallErledigt(meldung: string | null) {
    if (meldung) setErledigt(m => [...m, meldung])
    laden()
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="hellocash-kunden-titel"
      onKeyDown={(e) => { if (e.key === 'Escape') onSchliessen() }}
    >
      <div className="bg-white dark:bg-slate-800 rounded-xl shadow-xl border border-slate-200 dark:border-slate-700 w-full max-w-2xl max-h-[90vh] overflow-y-auto p-6 space-y-4">
        <p id="hellocash-kunden-titel" className="font-semibold text-slate-800 dark:text-slate-100">Kunden aus helloCash</p>

        {!ergebnis && !fehler && <p className="text-sm text-slate-500 dark:text-slate-400">Lade aus helloCash…</p>}
        {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}

        {ergebnis && (
          <>
            <p className="text-sm text-slate-700 dark:text-slate-200">
              {angelegt.length === 0
                ? 'Keine neuen Kunden zum Anlegen.'
                : `${angelegt.length} neue${angelegt.length === 1 ? 'r Kunde' : ' Kunden'} angelegt: ${angelegt.join(', ')}.`}
            </p>
            {geaendert.length > 0 && (
              <div className="text-sm text-slate-700 dark:text-slate-200">
                <p>Geänderte Kundendaten abgeglichen:</p>
                <ul className="mt-1 text-xs text-slate-500 dark:text-slate-400 space-y-0.5">
                  {geaendert.map(g => <li key={g}>{g}</li>)}
                </ul>
              </div>
            )}
            {ergebnis.hinweise.map(h => <p key={h} className="text-xs text-amber-700 dark:text-amber-300">{h}</p>)}

            {ergebnis.abweichungen.length > 0 && (
              <div className="space-y-2">
                <p className="text-sm text-slate-600 dark:text-slate-300">
                  Bei diesen Kunden wurde dasselbe Feld in RechnungsFee und in helloCash unterschiedlich geändert (oder sie
                  wurden mit abweichenden Daten zugeordnet). Wähle je Feld, welcher Wert gilt. Er wird auf beiden Seiten
                  eingetragen.
                </p>
                <ul className="divide-y divide-slate-200 dark:divide-slate-700 border border-slate-200 dark:border-slate-700 rounded-lg">
                  {ergebnis.abweichungen.map(a => (
                    <Abweichung key={a.hellocash_id + ':' + a.felder.map(f => f.feld).join(',')} abweichung={a}
                      onErledigt={() => fallErledigt(`${a.name}: Abweichung geklärt`)} />
                  ))}
                </ul>
              </div>
            )}

            {ergebnis.offen.length > 0 && (
              <div className="space-y-2">
                <p className="text-sm text-slate-600 dark:text-slate-300">
                  Diese Einträge ähneln einem vorhandenen Kunden (gleiche E-Mail, Firma oder Name). Ordne sie zu, lege sie
                  als eigenen Kunden an oder ignoriere sie. Beim Zuordnen kommt eine abweichende Anschrift als zusätzliche
                  Adresse zum Kunden.
                </p>
                <ul className="divide-y divide-slate-200 dark:divide-slate-700 border border-slate-200 dark:border-slate-700 rounded-lg">
                  {ergebnis.offen.map(f => (
                    // key mit Vorschlägen: nach dem Neuladen startet die Auswahl beim aktuellen ersten Vorschlag
                    <Fall key={f.hellocash_id + ':' + f.vorschlaege.map(v => v.kunde_id).join(',')}
                      fall={f} kunden={kunden} onErledigt={fallErledigt} />
                  ))}
                </ul>
              </div>
            )}
            {erledigt.length > 0 && (
              <ul className="text-xs text-green-700 dark:text-green-400 space-y-0.5">
                {erledigt.map(m => <li key={m}>✓ {m}</li>)}
              </ul>
            )}
          </>
        )}

        <div className="flex justify-end">
          <button type="button" onClick={onSchliessen}
            className="px-4 py-2 text-sm rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700">
            Schließen
          </button>
        </div>
      </div>
    </div>
  )
}
