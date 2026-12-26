import type { Rechnungsposition } from '../api/client'

/** Issue #713: Positionsrabatt in % oder € (auf die ganze Position, in der Eingaberichtung des
 *  Dokuments). Hilfsfunktionen für Rechnung, Angebot, Auftrag und Proforma. */

export const rabattZahl = (s: string | undefined | null) => parseFloat(String(s ?? '').replace(',', '.'))
export const runde2 = (n: number) => Math.round(n * 100) / 100
export const rabattAnzeige = (n: number) => String(runde2(n)).replace('.', ',')

/** Werte einer gespeicherten Position für das Formular */
export function rabattAusPosition(p: Pick<Rechnungsposition, 'rabatt_prozent' | 'rabatt_betrag'>): { rabatt_prozent: string; rabatt_betrag: string } {
  const betrag = rabattZahl(p.rabatt_betrag)
  const prozent = rabattZahl(p.rabatt_prozent)
  return {
    rabatt_betrag: betrag > 0 ? rabattAnzeige(betrag) : '',
    rabatt_prozent: !(betrag > 0) && prozent > 0 ? String(prozent).replace('.', ',') : '',
  }
}

/** Felder für Speichern und Vorschau: € hat Vorrang, sonst % */
export function rabattPayload(p: { rabatt_prozent?: string; rabatt_betrag?: string }): { rabatt_prozent?: number; rabatt_betrag?: number } {
  const betrag = rabattZahl(p.rabatt_betrag)
  if (betrag > 0) return { rabatt_betrag: runde2(betrag) }
  const prozent = rabattZahl(p.rabatt_prozent)
  return prozent > 0 ? { rabatt_prozent: prozent } : {}
}

/** Kurztext für Detailansichten: „− 10 %“ bzw. „− 30,00 €“, sonst null */
export function rabattHinweis(p: Pick<Rechnungsposition, 'rabatt_prozent' | 'rabatt_betrag'>): string | null {
  const betrag = rabattZahl(p.rabatt_betrag)
  if (betrag > 0) return `− ${betrag.toFixed(2).replace('.', ',')} €`
  const prozent = rabattZahl(p.rabatt_prozent)
  return prozent > 0 ? `− ${String(prozent).replace('.', ',')} %` : null
}
