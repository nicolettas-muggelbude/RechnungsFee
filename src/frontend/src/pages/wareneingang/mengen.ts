/** Dezimalwerte kommen als String aus der API (Pydantic/Decimal) – hier zentral umrechnen. */
export function zahl(wert: string | number | null | undefined): number {
  if (wert === null || wert === undefined || wert === '') return 0
  const n = typeof wert === 'number' ? wert : parseFloat(String(wert).replace(',', '.'))
  return Number.isFinite(n) ? n : 0
}

export function mengeFmt(wert: string | number | null | undefined): string {
  return new Intl.NumberFormat('de-DE', { maximumFractionDigits: 3 }).format(zahl(wert))
}

export function datumFmt(iso: string): string {
  const [jahr, monat, tag] = iso.split('-')
  return `${tag}.${monat}.${jahr}`
}
