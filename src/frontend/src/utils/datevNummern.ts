// Doppelt vergebene DATEV-Nummern erkennen: zwei Konten mit derselben Nummer landen im DATEV-Export
// zusammen auf einem Konto. Nur Warnung, gesperrt wird nichts.
// Gewollt gleich (keine Warnung): die globale Nummer für Bank/Karte am Bankkonto und die für
// PayPal/Karte am Zahlungsdienstleister, denn das ist dasselbe Geldkonto.
import type { Konto, Unternehmen } from '../api/client'

export type DatevGlobal = 'bar' | 'bank' | 'karte' | 'paypal'
export type DatevGlobaleNummern = Record<DatevGlobal, string | null | undefined>

const GLOBAL_LABEL: Record<DatevGlobal, string> = {
  bar: 'Bar (Handkasse)', bank: 'Bank / Überweisung', karte: 'Karte (EC / Kredit)', paypal: 'PayPal',
}
const GLEICHES_GELDKONTO: Record<Konto['kontoart'], DatevGlobal[]> = {
  bank: ['bank', 'karte'], zahlungsdienstleister: ['paypal', 'karte'], kasse: [],
}

const norm = (n: string | null | undefined) => (n ?? '').trim()

/** Nummer der Handkasse ohne eigenen Eintrag, wie im Export (datev.py::_DEFAULTS). */
export const datevStandardBar = (kontenrahmen: string | null | undefined) =>
  kontenrahmen === 'SKR04' || !kontenrahmen ? '1600' : '1000'

export function datevGlobaleNummern(unt: Partial<Unternehmen> | undefined): DatevGlobaleNummern {
  return {
    bar: norm(unt?.datev_konto_bar) || datevStandardBar(unt?.kontenrahmen),
    bank: unt?.datev_konto_bank, karte: unt?.datev_konto_karte, paypal: unt?.datev_konto_paypal,
  }
}

/** Wer nutzt die Nummer eines Kontos noch? */
export function datevDoppeltFuerKonto(
  nummer: string | null | undefined, kontoart: Konto['kontoart'], kontoId: number | undefined,
  konten: Konto[], global: DatevGlobaleNummern,
): string[] {
  const n = norm(nummer)
  if (!n) return []
  return [
    ...konten.filter(k => k.id !== kontoId && norm(k.datev_kontonummer) === n).map(k => `„${k.name}“`),
    ...(Object.keys(GLOBAL_LABEL) as DatevGlobal[])
      .filter(g => !GLEICHES_GELDKONTO[kontoart].includes(g) && norm(global[g]) === n)
      .map(g => `„${GLOBAL_LABEL[g]}“`),
  ]
}

/** Wer nutzt die globale Nummer einer Zahlungsart noch? Bank/Karte/PayPal untereinander nur gegen Bar. */
export function datevDoppeltFuerGlobal(art: DatevGlobal, konten: Konto[], global: DatevGlobaleNummern): string[] {
  const n = norm(global[art])
  if (!n) return []
  return [
    ...konten.filter(k => !GLEICHES_GELDKONTO[k.kontoart].includes(art) && norm(k.datev_kontonummer) === n)
      .map(k => `„${k.name}“`),
    ...(Object.keys(GLOBAL_LABEL) as DatevGlobal[])
      .filter(g => g !== art && (g === 'bar' || art === 'bar') && norm(global[g]) === n)
      .map(g => `„${GLOBAL_LABEL[g]}“`),
  ]
}

/** Nummer für Buchungen ohne Kontoangabe, wenn global nichts eingetragen ist - wie im Export
 *  (datev.py::_nummer_aus_konten, danach _DEFAULTS): Standardkonto, einziges Konto, sonst Vorgabe. */
export function datevNummerOhneKonto(art: 'bank' | 'karte' | 'paypal', konten: Konto[], kontenrahmen: string): string {
  const kontoart = art === 'paypal' ? 'zahlungsdienstleister' : 'bank'
  const passend = konten.filter(k => k.aktiv && k.kontoart === kontoart && norm(k.datev_kontonummer))
  const konto = (art !== 'paypal' ? passend.find(k => k.ist_standard) : undefined) ?? (passend.length === 1 ? passend[0] : undefined)
  if (konto) return norm(konto.datev_kontonummer)
  if (art === 'paypal') return kontenrahmen === 'SKR03' ? '1361' : '1460'
  return kontenrahmen === 'SKR03' ? '1200' : '1800'
}
