// Issue #647 Stufe 1: Artikel, Dienstleistungen, Kunden und Anfangsbestände aus helloCash übernehmen.
// Erst Vorschau (gleicher Lauf ohne Speichern), dann übernehmen. Vorhandene Einträge werden nur
// verknüpft, nie geändert; ein zweiter Lauf übernimmt nur, was in helloCash neu dazugekommen ist.
import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  helloCashLaden,
  helloCashLadenAbbrechen,
  helloCashLadeStand,
  helloCashUebernehmen,
  type HelloCashLadeStand,
  type HelloCashUebernahmeAuswahl,
  type HelloCashUebernahmeErgebnis,
  type HelloCashUebernahmeZeile,
} from '../api/client'

const BEREICHE: { key: 'artikel' | 'dienstleistungen' | 'kunden'; label: string }[] = [
  { key: 'artikel', label: 'Artikel' },
  { key: 'dienstleistungen', label: 'Dienstleistungen' },
  { key: 'kunden', label: 'Kunden' },
]

const AKTION_LABEL: Record<HelloCashUebernahmeZeile['aktion'], string> = {
  neu: 'neu angelegt',
  verknuepfen: 'mit vorhandenem verknüpft',
  verknuepft: 'schon verknüpft',
  uebersprungen: 'übersprungen',
}

function zeilenText(z: HelloCashUebernahmeZeile): string {
  const teile = [AKTION_LABEL[z.aktion]]
  if (z.ziel_nummer && z.aktion === 'verknuepfen') teile[0] += ` (${z.ziel_nummer})`
  if (z.grund) teile.push(z.grund)
  if (z.bestand_neu != null) {
    teile.push(z.bestand_alt != null ? `Bestand ${z.bestand_alt} → ${z.bestand_neu}` : `Bestand ${z.bestand_neu}`)
  }
  return teile.join(' · ')
}

function Bereich({ label, zeilen, vorschau }: { label: string; zeilen: HelloCashUebernahmeZeile[]; vorschau: boolean }) {
  const anzahl = (a: HelloCashUebernahmeZeile['aktion']) => zeilen.filter(z => z.aktion === a).length
  // schon verknüpfte nur zeigen, wenn etwas ergänzt wurde (Telefon, Zusatzfelder)
  const relevant = zeilen.filter(z => z.aktion !== 'verknuepft' || z.grund)
  const teile = [
    `${anzahl('neu')} ${vorschau ? 'neu' : 'angelegt'}`,
    `${anzahl('verknuepfen')} verknüpft`,
    anzahl('verknuepft') ? `${anzahl('verknuepft')} schon übernommen` : '',
    anzahl('uebersprungen') ? `${anzahl('uebersprungen')} übersprungen` : '',
  ].filter(Boolean)
  return (
    <div className="border border-slate-200 dark:border-slate-700 rounded-lg p-3">
      <p className="text-sm text-slate-700 dark:text-slate-200">
        <span className="font-medium">{label}:</span> {zeilen.length === 0 ? 'keine Einträge in helloCash' : teile.join(', ')}
      </p>
      {relevant.length > 0 && (
        <details className="mt-1">
          <summary className="text-xs text-blue-600 dark:text-blue-400 cursor-pointer">Einzeln anzeigen</summary>
          <ul className="mt-2 space-y-1 max-h-60 overflow-y-auto">
            {relevant.map(z => (
              <li key={z.hellocash_id + z.name} className="text-xs">
                <span className={z.aktion === 'uebersprungen' ? 'text-amber-700 dark:text-amber-300' : 'text-slate-700 dark:text-slate-200'}>
                  {z.name}
                </span>
                <span className="text-slate-500 dark:text-slate-400"> – {zeilenText(z)}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}

export function HelloCashUebernahmeDialog({ lagerfuehrung, onSchliessen }: {
  lagerfuehrung: boolean
  onSchliessen: () => void
}) {
  const qc = useQueryClient()
  const [auswahl, setAuswahl] = useState<HelloCashUebernahmeAuswahl>({
    artikel: true, dienstleistungen: true, kunden: true, bestaende: lagerfuehrung,
  })
  const [ergebnis, setErgebnis] = useState<HelloCashUebernahmeErgebnis | null>(null)
  const [laeuft, setLaeuft] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const [stand, setStand] = useState<HelloCashLadeStand | null>(null)   // nur während des Ladens
  const ladeNr = useRef(0)   // zählt hoch bei Abbrechen/Schließen, ein altes Warten endet dann
  const fertig = ergebnis != null && !ergebnis.vorschau
  const nichtsGewaehlt = !auswahl.artikel && !auswahl.dienstleistungen && !auswahl.kunden

  function aendern(teil: Partial<HelloCashUebernahmeAuswahl>) {
    setAuswahl(a => ({ ...a, ...teil }))
    setErgebnis(null)   // Vorschau passt nicht mehr zur Auswahl
  }

  // Holt die Daten im Hintergrund (unter dem Minutenlimit von helloCash) und wartet auf das Ende
  // false = zwischendurch abgebrochen oder Fenster geschlossen
  async function laden(nr: number, s: HelloCashLadeStand): Promise<boolean> {
    while (ladeNr.current === nr && s.laeuft) {
      setStand(s)
      await new Promise(r => setTimeout(r, 1000))
      if (ladeNr.current === nr) s = await helloCashLadeStand()
    }
    if (ladeNr.current !== nr) return false
    if (!s.fertig) throw new Error(s.fehler ?? 'Das Laden aus helloCash wurde beendet. Bitte noch einmal versuchen.')
    setStand(null)
    return true
  }

  function abbrechen() {
    ladeNr.current++
    helloCashLadenAbbrechen().catch(() => {})
    setStand(null)
    setLaeuft(false)
  }

  // Beim Öffnen: im Hintergrund weitergelaufenes oder fertiges Laden aufgreifen
  useEffect(() => {
    let offen = true
    helloCashLadeStand().then(s => {
      if (!offen) return
      if (s.fehler) setFehler(s.fehler)   // im Hintergrund abgebrochen: beim nächsten Versuch geht es weiter
      if (!s.laeuft && !s.fertig) return
      const gewaehlt = {
        artikel: s.bereiche.includes('artikel'), dienstleistungen: s.bereiche.includes('dienstleistungen'),
        kunden: s.bereiche.includes('kunden'), bestaende: lagerfuehrung,
      }
      setAuswahl(gewaehlt)
      ausfuehren(true, gewaehlt, s)
    }).catch(() => {})
    return () => { offen = false; ladeNr.current++ }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  async function ausfuehren(vorschau: boolean, auswahlJetzt = auswahl, schonGestartet?: HelloCashLadeStand) {
    const nr = ++ladeNr.current
    setLaeuft(true)
    setFehler(null)
    try {
      if (vorschau && !await laden(nr, schonGestartet ?? await helloCashLaden(auswahlJetzt))) return
      const erg = await helloCashUebernehmen(auswahlJetzt, vorschau)
      setErgebnis(erg)
      if (!vorschau) {
        qc.invalidateQueries({ queryKey: ['artikel'] })
        qc.invalidateQueries({ queryKey: ['kunden'] })
      }
    } catch (e) {
      setFehler(e instanceof Error ? e.message : 'Unbekannter Fehler')
      if (!vorschau) setErgebnis(null)   // zurück zu „Vorschau anzeigen“, falls die Daten zu alt sind
    } finally {
      if (ladeNr.current === nr) {
        setStand(null)
        setLaeuft(false)
      }
    }
  }

  const checkbox = (key: keyof HelloCashUebernahmeAuswahl, label: string, disabled = false) => (
    <label className={`flex items-center gap-2 text-sm ${disabled ? 'text-slate-400' : 'text-slate-700 dark:text-slate-200'}`}>
      <input type="checkbox" checked={auswahl[key]} disabled={disabled || fertig || laeuft}
        onChange={e => aendern({ [key]: e.target.checked })}
        className="h-4 w-4 rounded border-slate-300 text-blue-600" />
      {label}
    </label>
  )

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="hellocash-uebernahme-titel"
      onKeyDown={(e) => { if (e.key === 'Escape' && (!laeuft || stand)) onSchliessen() }}
    >
      <div className="bg-white dark:bg-slate-800 rounded-xl shadow-xl border border-slate-200 dark:border-slate-700 w-full max-w-2xl max-h-[90vh] overflow-y-auto p-6 space-y-4">
        <p id="hellocash-uebernahme-titel" className="font-semibold text-slate-800 dark:text-slate-100">
          Stammdaten aus helloCash übernehmen
        </p>
        <p className="text-sm text-slate-600 dark:text-slate-300">
          RechnungsFee gleicht die Einträge aus helloCash mit deinen ab. Was es schon gibt (gleicher Artikelcode,
          gleiche EAN, gleiche E-Mail oder gleicher Name), wird nur verknüpft und bleibt unverändert. Alles andere wird
          neu angelegt. Danach führt RechnungsFee Artikel, Kunden und Lager.
        </p>

        <div className="space-y-2">
          {checkbox('artikel', 'Artikel')}
          {checkbox('dienstleistungen', 'Dienstleistungen')}
          {checkbox('kunden', 'Kunden')}
          {auswahl.kunden && (
            <p className="text-xs text-slate-500 dark:text-slate-400 ml-6">
              Die Kundennummer vergibt RechnungsFee aus deinem Nummernkreis. helloCash kann keine eigenen Nummern
              übernehmen, die Nummer der Kasse steht deshalb zusätzlich als „helloCash-Nr.“ beim Kunden.
              Die Telefonnummer aus helloCash kommt unter Mobil, ein Zusatzfeld „Festnetz“ unter Telefon. Weitere
              Zusatzfelder werden zu Kundenfeldern. Ausgefülltes in RechnungsFee bleibt unverändert.
            </p>
          )}
          {checkbox('bestaende', 'Lagerbestände als Anfangsbestand übernehmen', !lagerfuehrung || !auswahl.artikel)}
          {!lagerfuehrung && (
            <p className="text-xs text-slate-500 dark:text-slate-400">Für Lagerbestände die Lagerführung unter Funktionen einschalten.</p>
          )}
        </div>

        {ergebnis && (
          <div className="space-y-2">
            <p className="text-sm font-medium text-slate-700 dark:text-slate-200">
              {ergebnis.vorschau ? 'Vorschau – noch nichts gespeichert' : '✓ Übernommen'}
            </p>
            {BEREICHE.filter(b => auswahl[b.key]).map(b => (
              <Bereich key={b.key} label={b.label} zeilen={ergebnis[b.key]} vorschau={ergebnis.vorschau} />
            ))}
            {ergebnis.hinweise.map(h => <p key={h} className="text-xs text-amber-700 dark:text-amber-300">{h}</p>)}
          </div>
        )}

        {stand && (
          <div role="status" className="space-y-1">
            <p className="text-sm text-slate-700 dark:text-slate-200">
              {BEREICHE.find(b => b.key === stand.bereich)?.label ?? 'Daten'} werden geladen
              {stand.gesamt > 0 && `: ${stand.geholt.toLocaleString('de-DE')} von ${stand.gesamt.toLocaleString('de-DE')}`}
            </p>
            <progress className="w-full h-2" max={stand.gesamt || 1} value={stand.geholt} aria-label="Fortschritt" />
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {stand.rest_minuten > 1 && `Noch etwa ${stand.rest_minuten} Minuten, helloCash erlaubt nur 60 Abfragen pro Minute. `}
              Du kannst das Fenster schließen und weiterarbeiten, solange RechnungsFee geöffnet bleibt.
            </p>
          </div>
        )}

        {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}

        <div className="flex flex-wrap justify-end gap-2">
          {stand && (
            <button type="button" onClick={abbrechen}
              className="px-4 py-2 text-sm rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700">
              Laden abbrechen
            </button>
          )}
          <button type="button" onClick={onSchliessen} disabled={laeuft && !stand}
            className="px-4 py-2 text-sm rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700 disabled:opacity-50">
            {fertig || stand ? 'Schließen' : 'Abbrechen'}
          </button>
          {!fertig && !ergebnis && (
            <button type="button" onClick={() => ausfuehren(true)} disabled={laeuft || nichtsGewaehlt}
              className="px-4 py-2 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700 font-medium disabled:opacity-50">
              {laeuft ? 'Lade aus helloCash…' : 'Vorschau anzeigen'}
            </button>
          )}
          {!fertig && ergebnis && (
            <button type="button" onClick={() => ausfuehren(false)} disabled={laeuft}
              className="px-4 py-2 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700 font-medium disabled:opacity-50">
              {laeuft ? 'Übernehme…' : 'Übernehmen'}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
