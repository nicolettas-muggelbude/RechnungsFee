/**
 * Mengeneinheiten – eine Quelle für Artikel, Rechnungspositionen und Wareneingang.
 * Vorher lag die Liste doppelt in ArtikelPage und RechnungenPage, wodurch neue Einheiten
 * nur an einer Stelle ankamen.
 */
export const EINHEITEN = [
  'Stück', 'Pack', 'Set', 'Palette', 'Karton', 'Sack', 'Rolle', 'Paar',
  'Lizenz', 'Stunde', 'Tag', 'Woche', 'Monat', 'Jahr', 'Pauschal',
  'km', 'm', 'cm', 'mm', 'm²', 'm³',
  'kg', 'g', 'mg', 't', 'l', 'ml', 'cl',
] as const

/**
 * Nur physisch lieferbare Einheiten – für den Wareneingang. Zeit-, Lizenz- und
 * Pauschaleinheiten (Stunde, Tag, Monat, Pauschal, Lizenz, km) können nicht auf einem
 * Lieferschein ankommen und würden dort nur zu Fehlbuchungen führen.
 */
export const LIEFEREINHEITEN = [
  'Stück', 'Pack', 'Set', 'Palette', 'Karton', 'Sack', 'Rolle', 'Paar',
  'm', 'cm', 'mm', 'm²', 'm³',
  'kg', 'g', 'mg', 't', 'l', 'ml', 'cl',
] as const

/** Für Gewicht/Volumen/Länge Dezimalschritt, für alles andere (Stück, Pack ...) ganzzahlig. */
export function stepFuerEinheit(einheit: string | undefined | null): number {
  const e = (einheit ?? '').trim().toLowerCase()
  return /^(kg|g|mg|t|l|ml|dl|cl|m[²³]|m|cm|mm)$/.test(e) ? 0.001 : 1
}
