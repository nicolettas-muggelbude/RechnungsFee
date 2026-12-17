/**
 * Baut aus einer frei eingegebenen Telefonnummer einen tel:-URI.
 * Leerzeichen, Bindestriche, Klammern und Schrägstriche würden beim Scannen stören.
 * Die in internationalen Nummern übliche "(0)" fällt weg: +49 (0) 171 → +49171.
 */
export function telefonUri(telefon: string): string {
  const nummer = telefon
    .replace(/\(\s*0\s*\)/g, '')
    .replace(/[^\d+]/g, '')
  return `tel:${nummer}`
}
