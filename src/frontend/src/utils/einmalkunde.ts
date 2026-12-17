import type { KundeVorbelegung } from '../components/KundeErstellenModal'

/** Issue #674: Angaben eines Einmalkunden aus dem Dokument – nur solange kein Stammkunde gewählt ist */
export function einmalkundeVorbelegung(
  partnerId: string,
  e: { name: string; strasse: string; hausnummer: string; plz: string; ort: string; land: string },
): KundeVorbelegung | undefined {
  if (partnerId || !e.name.trim()) return undefined
  return {
    firmenname: e.name.trim(), strasse: e.strasse, hausnummer: e.hausnummer,
    plz: e.plz, ort: e.ort, land: e.land,
  }
}
