import { useState } from 'react'
import {
  sendeMailMitAnhang, type MahnungHistorieItem, type Mahnstufe, type Unternehmen, type MailSendenRequest,
} from '../api/client'
import { Modal } from './Modal'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Field, FieldLabel } from '@/components/ui/field'
import { Button } from '@/components/button/components/button'

interface Props {
  mahnung: MahnungHistorieItem
  unternehmen: Unternehmen | null | undefined
  mahnstufen?: Mahnstufe[]
  onClose: () => void
  onGesendet?: () => void
}

function platzhalterErsetzen(vorlage: string, m: MahnungHistorieItem, unternehmen: Unternehmen | null | undefined): string {
  return vorlage
    .replace(/\{stufe\}/g, String(m.stufe ?? ''))
    // Issue #621: Entwürfe haben noch keine Nummer - der Platzhalter bleibt stehen und wird
    // beim Senden ersetzt (api/mail.py), wenn die Nummer vergeben ist
    .replace(/\{mahnnummer\}/g, m.mahnnummer ?? '{mahnnummer}')
    .replace(/\{bezeichnung\}/g, m.bezeichnung ?? 'Mahnung')
    .replace(/\{rechnungsnummer\}/g, m.rechnungsnummern || '—')
    .replace(/\{kunde\}/g, m.kunde_name)
    .replace(/\{firmenname\}/g, unternehmen?.firmenname ?? '')
}

const DEFAULT_BETREFF = '{bezeichnung} – Rechnung {rechnungsnummer}'
const DEFAULT_TEXT =
  'Guten Tag {kunde},\n\nanbei erhalten Sie unser Schreiben „{bezeichnung}" zu Rechnung {rechnungsnummer}.\n\n' +
  'Bitte entnehmen Sie die Details dem beigefügten PDF.\n\nMit freundlichen Grüßen\n{firmenname}'

/** Issue #561: Betreff und Text der Mahnungs-Mail. Betreff: Vorlage der Mahnstufe, sonst
 *  Mailvorlage „Mahnung“ (Einstellungen), sonst Standard. Text: Mailvorlage, sonst Standard.
 *  Gemeinsam genutzt vom SMTP-Dialog und vom Versand über das Mailprogramm. */
export function mahnungMailVorlage(
  m: MahnungHistorieItem, unternehmen: Unternehmen | null | undefined, mahnstufen?: Mahnstufe[],
): { betreff: string; text: string } {
  const stufenBetreff = mahnstufen?.find((s) => s.stufe === m.stufe)?.betreff_vorlage?.trim()
  const betreff = stufenBetreff || unternehmen?.mail_betreff_mahnung?.trim() || DEFAULT_BETREFF
  const text = unternehmen?.mail_text_mahnung?.trim() || DEFAULT_TEXT
  return {
    betreff: platzhalterErsetzen(betreff, m, unternehmen),
    text: platzhalterErsetzen(text, m, unternehmen),
  }
}

export function MahnungMailDialog({ mahnung, unternehmen, mahnstufen, onClose, onGesendet }: Props) {
  const vorlage = mahnungMailVorlage(mahnung, unternehmen, mahnstufen)
  const [an, setAn] = useState(mahnung.kunde_email ?? '')
  const [cc, setCc] = useState('')
  const [betreff, setBetreff] = useState(vorlage.betreff)
  const [text, setText] = useState(vorlage.text)
  const [sendet, setSendet] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const [gesendet, setGesendet] = useState(false)
  const [hinweis, setHinweis] = useState<string | null>(null)  // Issue #596: Ordner „Gesendet“

  async function senden() {
    if (!an.trim()) return
    setSendet(true)
    setFehler(null)
    try {
      const req: MailSendenRequest = {
        an: an.trim(),
        cc: cc.trim() || undefined,
        betreff,
        text,
        mahnung_id: mahnung.id,
      }
      const r = await sendeMailMitAnhang(req)
      setHinweis(r?.hinweis ?? null)
      setGesendet(true)
      onGesendet?.()
      if (!r?.hinweis) setTimeout(onClose, 1500)
    } catch (e: any) {
      setFehler(e?.message ?? 'Unbekannter Fehler')
    } finally {
      setSendet(false)
    }
  }

  return (
    <Modal
      title={<>✉️ {mahnung.bezeichnung ?? 'Mahnung'} per Mail senden</>}
      onClose={onClose}
      panelClassName="bg-card rounded-xl shadow-2xl w-full max-w-2xl flex flex-col gap-4 p-6 max-h-[90vh] overflow-y-auto"
     
    >
      <div className="flex items-center justify-end">
        <Button variant="ghost" size="icon-sm" onClick={onClose} aria-label="Dialog schließen">✕</Button>
      </div>

      {gesendet ? (
        <div className="flex flex-col items-start gap-2 text-green-600 dark:text-green-400 text-sm font-medium py-4" role="status">
          <span>✓ Mail wurde gesendet</span>
          {hinweis && <span className="font-normal text-amber-700 dark:text-amber-300">{hinweis}</span>}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3">
            <Field className="flex-col">
              <FieldLabel htmlFor="mahnung-mail-an">An *</FieldLabel>
              <Input id="mahnung-mail-an" aria-required="true" type="email" value={an} onChange={e => setAn(e.target.value)} placeholder="empfaenger@beispiel.de" />
            </Field>
            <Field className="flex-col">
              <FieldLabel htmlFor="mahnung-mail-cc">CC</FieldLabel>
              <Input id="mahnung-mail-cc" type="email" value={cc} onChange={e => setCc(e.target.value)} placeholder="optional" />
            </Field>
          </div>

          <Field className="flex-col">
            <FieldLabel htmlFor="mahnung-mail-betreff">Betreff</FieldLabel>
            <Input id="mahnung-mail-betreff" type="text" value={betreff} onChange={e => setBetreff(e.target.value)} />
          </Field>

          <Field className="flex-col">
            <FieldLabel htmlFor="mahnung-mail-text">Text</FieldLabel>
            <Textarea id="mahnung-mail-text" value={text} onChange={e => setText(e.target.value)} rows={8} className="resize-y" />
          </Field>

          <div className="text-xs text-muted-foreground">
            Anhang: <span className="font-medium text-muted-foreground">{mahnung.mahnnummer ?? 'Mahnung'}.pdf</span>
            <span className="ml-2 text-amber-600 dark:text-amber-400">Gilt nach dem Versand als zugestellt – kein Entwurf mehr.</span>
            {!mahnung.mahnnummer && (
              <span className="block mt-1">Die Mahnnummer wird beim Senden vergeben und für {'{mahnnummer}'} eingesetzt.</span>
            )}
          </div>

          {fehler && (
            <div className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/20 px-3 py-2 rounded-lg">{fehler}</div>
          )}

          <div className="flex gap-2 justify-end pt-1">
            <Button variant="outline" size="lg" onClick={onClose}>
              Abbrechen
            </Button>
            <Button size="lg" onClick={senden} disabled={!an.trim() || sendet}>
              {sendet ? 'Wird gesendet…' : '✉️ Senden'}
            </Button>
          </div>
        </>
      )}
    </Modal>
  )
}
