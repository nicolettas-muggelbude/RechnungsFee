/** Issue #701: Erinnerung an ein Angebot vor Ablauf – Vorgabe der Mailvorlage und Platzhalter. */
import type { Rechnung, Unternehmen } from '../api/client'

export const ANGEBOT_ERINNERUNG_DEFAULT = {
  betreff: 'Erinnerung: Angebot {rechnungsnummer}',
  text: 'Hallo {kunde},\n\nich wollte dich an unser Angebot {rechnungsnummer} vom {datum} über {betrag} € erinnern. Es ist noch bis zum {gueltig_bis} gültig.\n\nHast du noch Fragen dazu? Ich freue mich auf deine Rückmeldung.\n\nViele Grüße\n{firmenname}',
}

/** Gespeicherte Vorlage, sonst Vorgabe. */
export function angebotErinnerungVorlage(u: Unternehmen | null | undefined): { betreff: string; text: string } {
  return {
    betreff: u?.mail_betreff_angebot_erinnerung || ANGEBOT_ERINNERUNG_DEFAULT.betreff,
    text: u?.mail_text_angebot_erinnerung || ANGEBOT_ERINNERUNG_DEFAULT.text,
  }
}

const deDatum = (iso?: string | null) => (iso ? iso.split('-').reverse().join('.') : '—')

/** Platzhalter wie in MailDialog; gueltigBis überschreibt die Frist des Angebots (Verlängerung). */
export function angebotErinnerungErsetzen(
  vorlage: string, a: Rechnung, u: Unternehmen | null | undefined, gueltigBis?: string | null,
): string {
  const firma = u?.firmenname || [u?.vorname, u?.nachname].filter(Boolean).join(' ')
  return vorlage
    .replace(/\{rechnungsnummer\}/g, a.rechnungsnummer ?? '—')
    .replace(/\{datum\}/g, deDatum(a.datum))
    .replace(/\{betrag\}/g, (parseFloat(a.brutto_gesamt as any) || 0).toFixed(2).replace('.', ','))
    .replace(/\{gueltig_bis\}/g, deDatum(gueltigBis || a.gueltig_bis))
    .replace(/\{faellig_am\}/g, deDatum(a.faellig_am))
    .replace(/\{kunde\}/g, a.kunde_name ?? a.partner_freitext ?? '')
    .replace(/\{firmenname\}/g, firma)
}

/** Läuft das offene Angebot innerhalb von `tage` Tagen ab? Abgelaufene (der Status springt automatisch
 *  um) bleiben noch ebenso lange nach Fristende dabei, damit keines unbemerkt verschwindet. */
export function angebotLaeuftAb(a: Rechnung, tage: number, heute = new Date()): boolean {
  if (a.ist_entwurf || !a.gueltig_bis || a.rechnung_zu_angebot_id) return false
  const frist = new Date(a.gueltig_bis + 'T00:00:00')
  const grenze = new Date(heute)
  if (a.angebot_status === 'abgelaufen') {
    grenze.setHours(0, 0, 0, 0)
    grenze.setDate(grenze.getDate() - tage)
    return frist >= grenze
  }
  if (a.angebot_status !== 'offen') return false
  grenze.setDate(grenze.getDate() + tage)
  return frist <= grenze
}
