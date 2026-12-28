/**
 * Issue #720: mehrere Mailadressen in einem Feld, getrennt durch Komma, Semikolon oder
 * Zeilenumbruch. Gegenstück zu utils/mailfelder.py::mail_adressen() im Backend - hier nötig, weil
 * Thunderbird und das Standard-Mailprogramm am Backend vorbei gehen.
 */
const ADRESSE = /^(?:[^<>]*<)?([^\s<>@,;]+@[^\s<>@,;]+\.[^\s<>@,;]+?)>?$/

function teile(text: string | null | undefined): string[] {
  return (text ?? '').split(/[,;\r\n]+/).map(t => t.trim()).filter(Boolean)
}

/** Adressen einheitlich mit Komma getrennt (ohne Leerzeichen, für mailto: und Thunderbird). */
export function mailAdressen(text: string | null | undefined): string {
  return teile(text).map(t => t.match(ADRESSE)?.[1] ?? t).join(',')
}

/** Meldung zur ersten ungültigen Adresse, sonst null. */
export function mailAdressenFehler(...felder: (string | null | undefined)[]): string | null {
  const falsch = felder.flatMap(teile).find(t => !ADRESSE.test(t))
  return falsch ? `„${falsch}“ ist keine gültige E-Mail-Adresse. Mehrere Adressen bitte mit Komma trennen.` : null
}

/** `cc=…&` für mailto-Adressen, leer ohne CC. */
export function mailtoCc(cc: string | null | undefined): string {
  const liste = mailAdressen(cc)
  return liste ? `cc=${encodeURIComponent(liste)}&` : ''
}

/** Empfänger für den Dokumentverlauf: An und CC. */
export function empfaengerText(an: string, cc?: string | null): string {
  return [...teile(an), ...teile(cc)].join(', ')
}
