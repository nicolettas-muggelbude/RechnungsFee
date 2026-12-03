// PLZ-/Ort-Vorschläge über die OpenPLZ API (openplzapi.org) - Fremdanbieter.
// Gesendet wird nur der eingegebene Suchbegriff (PLZ-Fragment oder Ortsname), nichts aus dem
// übrigen Formular. Die API kennt ausschließlich deutsche Orte, deshalb wird sie nur bei Land = DE
// abgefragt (siehe PlzOrtAutocomplete).

export interface OpenPlzOrt {
  postalCode: string
  name: string
  municipality?: { key: string; name: string; type?: string }
  district?: { key: string; name: string; type?: string }
  federalState?: { key: string; name: string }
}

const BASIS = 'https://openplzapi.org/de/Localities'
const STRASSEN_BASIS = 'https://openplzapi.org/de/Streets'

/** Sucht Orte zu einer PLZ (auch Präfix, z. B. "7846") oder zu einem Ortsnamen (auch Präfix,
 *  z. B. "Konst"). Liefert höchstens 10 Treffer. */
export async function sucheOrte(suchbegriff: string, feld: 'plz' | 'ort'): Promise<OpenPlzOrt[]> {
  const params = new URLSearchParams({ page: '1', pageSize: '10' })
  if (feld === 'plz') params.set('postalCode', suchbegriff)
  else params.set('name', suchbegriff)

  const res = await fetch(`${BASIS}?${params.toString()}`)
  if (!res.ok) throw new Error('OpenPLZ-Request fehlgeschlagen')
  return res.json() as Promise<OpenPlzOrt[]>
}

/** Zusatzzeile im Dropdown: Bundesland und Kreis, soweit vorhanden. */
export function openPlzZusatz(eintrag: OpenPlzOrt): string {
  return [eintrag.federalState?.name, eintrag.district?.name].filter(Boolean).join(' · ')
}

export interface OpenPlzStrasse {
  name: string
  postalCode: string
  locality?: string
  borough?: string
  suburb?: string
  municipality?: { key: string; name: string; type?: string }
  district?: { key: string; name: string; type?: string }
  federalState?: { key: string; name: string }
}

/** Sucht Straßen zu einer PLZ (auch Präfix, z. B. "7846") und optional einem Namensfragment.
 *  Ohne PLZ antwortet die API mit 400 bzw. bundesweit - deshalb ist die PLZ hier Pflicht.
 *  Liefert höchstens 10 Treffer. */
export async function sucheStrassen(plz: string, name: string): Promise<OpenPlzStrasse[]> {
  const params = new URLSearchParams({ postalCode: plz, page: '1', pageSize: '10' })
  if (name) params.set('name', name)

  const res = await fetch(`${STRASSEN_BASIS}?${params.toString()}`)
  if (!res.ok) throw new Error('OpenPLZ-Request fehlgeschlagen')
  return res.json() as Promise<OpenPlzStrasse[]>
}

/** Zusatzzeile im Straßen-Dropdown: PLZ, Ort und Ortsteil, soweit vorhanden. */
export function strasseZusatz(eintrag: OpenPlzStrasse): string {
  return [eintrag.postalCode, eintrag.locality, eintrag.borough ?? eintrag.suburb].filter(Boolean).join(' · ')
}

/** Vergleichsform für Ortsnamen: Kleinschreibung, einfache Leerzeichen, ohne Satzzeichen am Rand. */
function normalisiereOrt(name: string): string {
  return name.trim().toLowerCase().replace(/\s+/g, ' ')
}

/** Prüft, ob der eingegebene Ort zu den Orten der PLZ passt. Drei Zustände: exakt passend,
 *  unvollständig (der Ort ist ein Präfix eines Treffers, z. B. "K" zu "Konstanz") oder
 *  Widerspruch (der Ort kommt zur PLZ nicht vor). */
export type OrtPruefung = 'ok' | 'unvollstaendig' | 'widerspruch'

export function pruefeOrtZurPlz(orte: OpenPlzOrt[], ort: string): OrtPruefung {
  const gesucht = normalisiereOrt(ort)
  if (!gesucht) return 'ok'
  const namen = orte.map((eintrag) => normalisiereOrt(eintrag.name))
  if (namen.includes(gesucht)) return 'ok'
  if (namen.some((name) => name.startsWith(gesucht))) return 'unvollstaendig'
  return 'widerspruch'
}
