/**
 * Passt das Land des Lieferanten zur Kategorie einer Eingangsrechnung? (Issue #725, vorher #315/#325)
 *
 * Nur Hinweise, nie eine Sperre: es gibt berechtigte Ausnahmen, z. B. ein Lager im Inland oder
 * eine Lieferung aus einem anderen Land als dem Firmensitz. Zoll und Einfuhrumsatzsteuer sind
 * bewusst ausgenommen, die Rechnung dafür kommt meist von einem deutschen Paketdienst.
 */
import { istEuLand } from './laender'

type Kat = { name: string; konto_skr03?: string | null; ust_sonderfall?: string | null }

export type LandGebiet = 'inland' | 'eu' | 'drittland'

export function landGebiet(land: string): LandGebiet {
  if (land === 'DE') return 'inland'
  return istEuLand(land) ? 'eu' : 'drittland'
}

/** Für welches Gebiet eine Kategorie gedacht ist, null = nicht festgelegt. */
export function kategorieGebiet(kat: Kat): LandGebiet | null {
  if (kat.ust_sonderfall === '13b_abs1' || kat.ust_sonderfall === 'ig_erwerb') return 'eu'
  if (kat.name.startsWith('Wareneinkauf EU')) return 'eu'
  // §13b Abs. 2 gilt auch für Bauleistungen im Inland, deshalb nicht am Sonderfall erkennbar
  if (kat.name.startsWith('Drittland-Dienstleistungen') || kat.konto_skr03 === '3125') return 'drittland'
  if (kat.name.startsWith('Wareneinkauf Drittland') || kat.name === 'Wareneinkauf Nicht-EU') return 'drittland'
  return null
}

const ALLGEMEINER_WARENEINKAUF = ['Wareneinkauf', 'Wareneinkauf (7%)', 'Wareneinkauf Nicht-EU']

/**
 * 'allgemein' = Lieferant im Ausland, Kategorie ohne Auslandsbezug
 * 'widerspruch' = Kategorie gilt für ein anderes Gebiet als das des Lieferanten
 */
export function landKategorieHinweis(
  land: string, kat: Kat | undefined, ustSatz: number, lieferantUstIdnr?: string | null,
): 'allgemein' | 'widerspruch' | null {
  const gebiet = landGebiet(land)
  if (gebiet !== 'inland') {
    if (!kat || ALLGEMEINER_WARENEINKAUF.includes(kat.name)) return 'allgemein'
  }
  if (!kat) return null
  const soll = kategorieGebiet(kat)
  if (soll) return soll === gebiet ? null : 'widerspruch'
  if (gebiet === 'inland' || kat.ust_sonderfall) return null
  // Deutsche USt auf der Rechnung eines ausländischen Lieferanten: richtig nur, wenn er in
  // Deutschland registriert ist (deutsche USt-IdNr., z. B. große Versandhändler). 0 % bleibt ohne
  // Hinweis, z. B. Hotel oder Tanken im Ausland.
  if (ustSatz > 0 && !(lieferantUstIdnr ?? '').trim().toUpperCase().startsWith('DE')) return 'allgemein'
  return null
}
