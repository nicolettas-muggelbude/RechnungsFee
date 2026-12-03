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
