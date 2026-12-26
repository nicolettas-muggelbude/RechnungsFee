import { useState } from 'react'
import { rabattZahl as zahl, rabattAnzeige as anzeige } from '../utils/positionsRabatt'

/** Issue #713: Rabattfeld je Position in % oder € (auf die ganze Position, in der Eingaberichtung
 *  des Dokuments) plus Hilfe „Preis nach Rabatt“. Gemeinsam für Rechnung, Angebot, Auftrag, Proforma. */

interface RabattFelder {
  einzelpreis: string
  menge: string
  rabatt_prozent?: string
  rabatt_betrag?: string
}

export function RabattZelle({ pos, onChange, inputClassName }: {
  pos: RabattFelder
  onChange: (felder: { rabatt_prozent: string; rabatt_betrag: string }) => void
  inputClassName: string
}) {
  const istEuro = !!(pos.rabatt_betrag ?? '').trim()
  const [modusEuro, setModusEuro] = useState(istEuro)
  const [hilfe, setHilfe] = useState(false)
  const [ziel, setZiel] = useState<{ art: 'stueck_rabatt' | 'einzelpreis' | 'betrag'; wert: string }>({ art: 'einzelpreis', wert: '' })
  const euro = istEuro || modusEuro

  const ep = zahl(pos.einzelpreis) || 0
  const menge = Number.isNaN(zahl(pos.menge)) ? 1 : zahl(pos.menge)
  const vor = ep * menge

  function umschalten() {
    // Wert beim Wechsel umrechnen, damit der Rabatt gleich bleibt
    if (euro) {
      const b = zahl(pos.rabatt_betrag)
      onChange({ rabatt_betrag: '', rabatt_prozent: b > 0 && vor ? anzeige(b / vor * 100) : '' })
    } else {
      const p = zahl(pos.rabatt_prozent)
      onChange({ rabatt_prozent: '', rabatt_betrag: p > 0 && vor ? anzeige(vor * p / 100) : '' })
    }
    setModusEuro(!euro)
  }

  function uebernehmen() {
    const w = zahl(ziel.wert)
    if (Number.isNaN(w)) return
    const rabatt = ziel.art === 'stueck_rabatt' ? w * menge
      : ziel.art === 'einzelpreis' ? (ep - w) * menge
      : vor - w
    if (rabatt <= 0) { onChange({ rabatt_prozent: '', rabatt_betrag: '' }) }
    else { onChange({ rabatt_prozent: '', rabatt_betrag: anzeige(rabatt) }) }
    setModusEuro(true)
    setHilfe(false)
    setZiel({ ...ziel, wert: '' })
  }

  const wert = euro ? (pos.rabatt_betrag ?? '') : (pos.rabatt_prozent ?? '')
  const proz = euro && vor ? zahl(pos.rabatt_betrag) / vor * 100 : null

  return (
    <div className="relative flex items-center gap-0.5">
      <input
        value={wert}
        onChange={e => onChange(euro
          ? { rabatt_prozent: '', rabatt_betrag: e.target.value }
          : { rabatt_prozent: e.target.value, rabatt_betrag: '' })}
        type="text" placeholder="0" aria-label={euro ? 'Rabatt in Euro auf die Position' : 'Rabatt in Prozent'}
        title={proz && proz > 0 ? `entspricht ${anzeige(proz)} %` : undefined}
        className={`${inputClassName} text-right min-w-0`} />
      <button type="button" onClick={umschalten} tabIndex={-1}
        title={euro ? 'Rabatt in € auf die ganze Position – klicken für %' : 'Rabatt in % – klicken für € auf die ganze Position'}
        className="text-slate-400 hover:text-blue-600 dark:text-slate-500 dark:hover:text-blue-400 text-xs w-4 shrink-0">
        {euro ? '€' : '%'}
      </button>
      <button type="button" onClick={() => setHilfe(h => !h)} tabIndex={-1}
        title="Preis nach Rabatt eingeben" aria-label="Preis nach Rabatt eingeben"
        className="text-slate-300 hover:text-blue-600 dark:text-slate-600 dark:hover:text-blue-400 text-xs w-3 shrink-0">
        =
      </button>
      {hilfe && (
        <div className="absolute right-0 top-full mt-1 z-20 w-60 p-2.5 space-y-2 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg shadow-lg text-xs text-left">
          <select value={ziel.art} onChange={e => setZiel({ ...ziel, art: e.target.value as typeof ziel.art })}
            className="w-full border border-slate-300 dark:border-slate-600 rounded px-1.5 py-1 bg-white dark:bg-slate-700 text-slate-700 dark:text-slate-200">
            <option value="einzelpreis">Einzelpreis nach Rabatt</option>
            <option value="betrag">Positionsbetrag nach Rabatt</option>
            <option value="stueck_rabatt">Rabatt je Stück (€)</option>
          </select>
          <div className="flex gap-1.5">
            <input autoFocus value={ziel.wert} onChange={e => setZiel({ ...ziel, wert: e.target.value })}
              onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); uebernehmen() } if (e.key === 'Escape') setHilfe(false) }}
              placeholder="0,00" inputMode="decimal"
              className="flex-1 min-w-0 border border-slate-300 dark:border-slate-600 rounded px-1.5 py-1 text-right bg-white dark:bg-slate-700 text-slate-700 dark:text-slate-200" />
            <button type="button" onClick={uebernehmen}
              className="px-2 py-1 bg-blue-600 text-white rounded hover:bg-blue-700">OK</button>
          </div>
          <p className="text-slate-400 dark:text-slate-500">Der Rabatt wird in € auf die Position umgerechnet.</p>
        </div>
      )}
    </div>
  )
}
