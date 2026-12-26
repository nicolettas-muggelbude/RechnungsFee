import type { Kategorie } from '../api/client'

/**
 * Issue #709: Kategorien, die zur Buchungsart passen – gleiche Regel wie im Buchungsformular
 * (BuchungForm.tsx): Einnahme = Erlös, Privateinlage, Neutral; Ausgabe = Aufwand, Anlage,
 * Privatentnahme, Neutral. Privat ohne euer_zeile 106/107 erscheint auf beiden Seiten.
 */
export function passtZurArt(k: Kategorie, art: 'Einnahme' | 'Ausgabe'): boolean {
  if (k.kontenart === 'Neutral') return true
  if (k.kontenart === 'Privat') return art === 'Einnahme' ? k.euer_zeile !== 106 : k.euer_zeile !== 107
  return art === 'Einnahme' ? k.kontenart === 'Erlös' : k.kontenart === 'Aufwand' || k.kontenart === 'Anlage'
}
