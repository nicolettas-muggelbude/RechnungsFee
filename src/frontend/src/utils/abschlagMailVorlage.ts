import type { Unternehmen } from '../api/client'

/** Issue #609: Mailvorlage für Abschlagsrechnungen; fehlt ein Teil, gilt der der Rechnung. */
export function abschlagMailVorlage(u: Unternehmen | null | undefined, rechnung: { betreff: string; text: string }) {
  return {
    betreff: u?.mail_betreff_abschlag || rechnung.betreff,
    text: u?.mail_text_abschlag || rechnung.text,
  }
}
