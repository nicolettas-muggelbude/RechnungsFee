/** Issue #670: Kontoart je Zahlungsart (wie backend utils/kontostaende.py::ZAHLUNGSART_KONTOART).
 *  Bar, Privat und Keine laufen über kein Zahlungskonto. */
const ZAHLUNGSART_KONTOART: Record<string, string> = {
  Bank: 'bank',
  Karte: 'bank',
  PayPal: 'zahlungsdienstleister',
  Kasse: 'kasse',
}

export function kontoartFuerZahlungsart(zahlungsart: string): string | undefined {
  return ZAHLUNGSART_KONTOART[zahlungsart]
}
