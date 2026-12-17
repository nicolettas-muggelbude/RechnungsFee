import type { Kategorie } from '../api/client'

// Issue #567: Erlös-Kategorien, die RechnungsFee selbst wählt (Steuersatz/Steuerfall-Haken) oder
// die nicht aus einer Rechnung entstehen - nicht als Positionskategorie anbieten.
// Gegenstück im Backend: api/rechnungen.py AUSGANG_KATEGORIEN_NICHT_WAEHLBAR.
export const AUSGANG_KATEGORIEN_NICHT_WAEHLBAR = new Set([
  'Betriebseinnahmen', 'Betriebseinnahmen (7%)', 'Betriebseinnahmen (0%)',
  'Betriebseinnahmen (Kleinunternehmer)', 'Differenzbesteuerung (§25a)',
  'Innergemeinschaftliche Lieferungen', 'Nicht steuerbare Auslandsumsätze (Drittland)',
  'Steuerfreie Ausfuhrlieferungen (Drittland)', 'Erlöse § 13b UStG (Kunde schuldet die Steuer)',
  'Gewährte Skonti', 'Umsatzsteuer-Erstattung FA', 'Vorsteuererstattung FA',
])

/** Erlös-Kategorien, die in einer Ausgangsrechnung je Position wählbar sind (Issue #567, #678). */
export function waehlbareErloesKategorien(kategorien: Kategorie[] | undefined): Kategorie[] {
  return (kategorien ?? []).filter((k) => k.kontenart === 'Erlös' && !AUSGANG_KATEGORIEN_NICHT_WAEHLBAR.has(k.name))
}
