// PLZ-/Ort-/Straßenvorschläge über die OpenPLZ API (openplzapi.org) - Fremdanbieter.
// Gesendet wird nur der eingegebene Suchbegriff (PLZ-Fragment, Orts- oder Straßenname), nichts
// aus dem übrigen Formular.
//
// Die API deckt vier Länder ab: Deutschland, Österreich, Schweiz und Liechtenstein. Jedes Land
// hat einen eigenen Pfad (/de, /at, /ch, /li), eigene PLZ-Längen (DE 5, AT/CH/LI 4) und andere
// Feldnamen in der Antwort (federalState / federalProvince / canton / commune). Alles davon
// steckt in OPENPLZ_LAENDER, damit die Komponente nur noch den Ländercode durchreichen muss.

export interface OpenPlzOrt {
  postalCode: string
  name: string
  municipality?: { key: string; name: string; type?: string }
  commune?: { key: string; name: string; shortName?: string }
  district?: { key: string; name: string; type?: string }
  federalState?: { key: string; name: string }
  federalProvince?: { key: string; name: string }
  canton?: { key: string; name: string; shortName?: string }
}

export interface OpenPlzStrasse {
  name: string
  postalCode: string
  locality?: string
  borough?: string
  suburb?: string
  municipality?: { key: string; name: string; type?: string }
  commune?: { key: string; name: string; shortName?: string }
  district?: { key: string; name: string; type?: string }
  federalState?: { key: string; name: string }
  federalProvince?: { key: string; name: string }
  canton?: { key: string; name: string; shortName?: string }
}

export interface OpenPlzLand {
  /** Pfadsegment der API, z. B. "de". */
  pfad: string
  /** Anzahl Ziffern einer vollständigen Postleitzahl. */
  plzLaenge: number
  /** Anzeigename für Hinweistexte. */
  name: string
}

const OPENPLZ_LAENDER: Record<string, OpenPlzLand> = {
  DE: { pfad: 'de', plzLaenge: 5, name: 'Deutschland' },
  AT: { pfad: 'at', plzLaenge: 4, name: 'Österreich' },
  CH: { pfad: 'ch', plzLaenge: 4, name: 'Schweiz' },
  LI: { pfad: 'li', plzLaenge: 4, name: 'Liechtenstein' },
}

/** Liefert die API-Konfiguration zum Ländercode, oder null wenn die API das Land nicht kennt. */
export function openPlzLand(land: string | null | undefined): OpenPlzLand | null {
  if (!land) return null
  return OPENPLZ_LAENDER[land.toUpperCase()] ?? null
}

/** True, wenn für dieses Land Vorschläge möglich sind (steuert die Checkbox im Formular). */
export function hatAdressvorschlaege(land: string | null | undefined): boolean {
  return openPlzLand(land) !== null
}

const BASIS = 'https://openplzapi.org'

/** Sucht Orte zu einer PLZ (auch Präfix, z. B. "7846") oder zu einem Ortsnamen (auch Präfix,
 *  z. B. "Konst"). Liefert höchstens 10 Treffer. */
export async function sucheOrte(suchbegriff: string, feld: 'plz' | 'ort', land: OpenPlzLand): Promise<OpenPlzOrt[]> {
  const params = new URLSearchParams({ page: '1', pageSize: '10' })
  if (feld === 'plz') params.set('postalCode', suchbegriff)
  else params.set('name', suchbegriff)

  const res = await fetch(`${BASIS}/${land.pfad}/Localities?${params.toString()}`)
  if (!res.ok) throw new Error('OpenPLZ-Request fehlgeschlagen')
  return res.json() as Promise<OpenPlzOrt[]>
}

/** Zusatzzeile im Orts-Dropdown: Region (Bundesland/Kanton) und Kreis, soweit vorhanden. */
export function openPlzZusatz(eintrag: OpenPlzOrt): string {
  const region = eintrag.federalState?.name ?? eintrag.federalProvince?.name ?? eintrag.canton?.name
  return [region, eintrag.district?.name].filter(Boolean).join(' · ')
}

/** Sucht Straßen zu einer PLZ (auch Präfix) und optional einem Namensfragment.
 *  Ohne PLZ antwortet die API mit 400 bzw. bundesweit - deshalb ist die PLZ hier Pflicht.
 *  Liefert höchstens 10 Treffer. */
export async function sucheStrassen(plz: string, name: string, land: OpenPlzLand): Promise<OpenPlzStrasse[]> {
  const params = new URLSearchParams({ postalCode: plz, page: '1', pageSize: '10' })
  if (name) params.set('name', name)

  const res = await fetch(`${BASIS}/${land.pfad}/Streets?${params.toString()}`)
  if (!res.ok) throw new Error('OpenPLZ-Request fehlgeschlagen')
  return res.json() as Promise<OpenPlzStrasse[]>
}

/** Zusatzzeile im Straßen-Dropdown: PLZ, Ort und Ortsteil, soweit vorhanden. */
export function strasseZusatz(eintrag: OpenPlzStrasse): string {
  return [eintrag.postalCode, eintrag.locality, eintrag.borough ?? eintrag.suburb].filter(Boolean).join(' · ')
}

/** Lädt alle Straßen einer PLZ. Die API liefert höchstens 50 je Seite (78462 hat 132, Wien 1010
 *  hat 306), deshalb werden die Seiten nacheinander geholt - begrenzt auf 20 Seiten, damit ein
 *  Ausreißer nicht unbegrenzt Anfragen auslöst. Ein zu niedriges Limit würde Straßen abschneiden
 *  und sie fälschlich als Widerspruch melden. */
export async function ladeStrassenZurPlz(plz: string, land: OpenPlzLand): Promise<OpenPlzStrasse[]> {
  const alle: OpenPlzStrasse[] = []
  for (let seite = 1; seite <= 20; seite++) {
    const params = new URLSearchParams({ postalCode: plz, page: String(seite), pageSize: '50' })
    const res = await fetch(`${BASIS}/${land.pfad}/Streets?${params.toString()}`)
    if (!res.ok) throw new Error('OpenPLZ-Request fehlgeschlagen')
    const seiteDaten = await res.json() as OpenPlzStrasse[]
    alle.push(...seiteDaten)
    if (seiteDaten.length < 50) break
  }
  return alle
}

/** Vergleichsform für Ortsnamen: Kleinschreibung, einfache Leerzeichen, ohne Satzzeichen am Rand. */
function normalisiereOrt(name: string): string {
  return name.trim().toLowerCase().replace(/\s+/g, ' ')
}

/** Zulässige Schreibweisen eines Orts zu einer PLZ. Neben dem Ortsnamen (in Österreich die
 *  Ortschaft, z. B. "Damtschach") zählen auch Gemeinde bzw. Kommune ("Wernberg") - sonst gälte
 *  die übliche Eingabe der Gemeinde als Widerspruch. Der Zusatz nach dem Komma ("Konstanz,
 *  Universitätsstadt") wird dabei abgeschnitten. */
function ortsnamen(eintrag: OpenPlzOrt): string[] {
  const roh = [eintrag.name, eintrag.municipality?.name, eintrag.commune?.name].filter(Boolean) as string[]
  const namen: string[] = []
  for (const name of roh) {
    namen.push(normalisiereOrt(name))
    const kurz = name.split(',')[0]
    if (kurz !== name) namen.push(normalisiereOrt(kurz))
  }
  return namen
}

/** Prüft, ob der eingegebene Ort zu den Orten der PLZ passt. Drei Zustände: exakt passend,
 *  unvollständig (der Ort ist ein Präfix eines Treffers, z. B. "K" zu "Konstanz") oder
 *  Widerspruch (der Ort kommt zur PLZ nicht vor). */
export type OrtPruefung = 'ok' | 'unvollstaendig' | 'widerspruch'

export function pruefeOrtZurPlz(orte: OpenPlzOrt[], ort: string): OrtPruefung {
  const gesucht = normalisiereOrt(ort)
  if (!gesucht) return 'ok'
  const namen = orte.flatMap(ortsnamen)
  if (namen.includes(gesucht)) return 'ok'
  if (namen.some((name) => name.startsWith(gesucht))) return 'unvollstaendig'
  return 'widerspruch'
}

/** Vergleichsform für Straßennamen: Kleinschreibung, "Straße"/"Strasse"/"Str." einheitlich auf
 *  "str", Bindestriche und Punkte als Trenner. So gilt "Alfred-Wachtel-Straße" wie
 *  "Alfred-Wachtel-Str." aus der API. */
function normalisiereStrasse(name: string): string {
  return name
    .trim()
    .toLowerCase()
    .replace(/ß/g, 'ss')
    .replace(/strasse/g, 'str')
    .replace(/[.\-–]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

/** Prüft, ob der eingegebene Straßenname zu den Straßen der PLZ passt. Drei Zustände: exakt
 *  passend, unvollständig (Präfix eines Treffers, z. B. "Markt" zu "Marktstätte") oder
 *  Widerspruch (die Straße kommt zur PLZ nicht vor). */
export function pruefeStrasseZurPlz(strassen: OpenPlzStrasse[], strasse: string): OrtPruefung {
  const gesucht = normalisiereStrasse(strasse)
  if (!gesucht) return 'ok'
  const namen = strassen.map((eintrag) => normalisiereStrasse(eintrag.name))
  if (namen.includes(gesucht)) return 'ok'
  if (namen.some((name) => name.startsWith(gesucht))) return 'unvollstaendig'
  return 'widerspruch'
}
