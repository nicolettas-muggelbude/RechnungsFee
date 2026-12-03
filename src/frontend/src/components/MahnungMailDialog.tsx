import { useState } from 'react'
import {
  sendeMailMitAnhang, type MahnungHistorieItem, type Mahnstufe, type Unternehmen, type MailSendenRequest,
} from '../api/client'
import { Modal } from './Modal'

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

  const inputCls = 'w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-400 dark:bg-slate-700 dark:text-slate-100'

  return (
    <Modal
      title={<>✉️ {mahnung.bezeichnung ?? 'Mahnung'} per Mail senden</>}
      onClose={onClose}
      panelClassName="bg-white dark:bg-slate-800 rounded-xl shadow-2xl w-full max-w-2xl flex flex-col gap-4 p-6 max-h-[90vh] overflow-y-auto"
     
    >
      <div className="flex items-center justify-end">
        <button onClick={onClose} aria-label="Dialog schließen" className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-300 text-lg leading-none">✕</button>
      </div>

      {gesendet ? (
        <div className="flex flex-col items-start gap-2 text-green-600 dark:text-green-400 text-sm font-medium py-4" role="status">
          <span>✓ Mail wurde gesendet</span>
          {hinweis && <span className="font-normal text-amber-700 dark:text-amber-300">{hinweis}</span>}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3">
            <div className="flex flex-col gap-1">
              <label htmlFor="mahnung-mail-an" className="text-xs font-medium text-slate-500 dark:text-slate-400">An *</label>
              <input id="mahnung-mail-an" aria-required="true" type="email" value={an} onChange={e => setAn(e.target.value)} className={inputCls} placeholder="empfaenger@beispiel.de" />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="mahnung-mail-cc" className="text-xs font-medium text-slate-500 dark:text-slate-400">CC</label>
              <input id="mahnung-mail-cc" type="email" value={cc} onChange={e => setCc(e.target.value)} className={inputCls} placeholder="optional" />
            </div>
          </div>

          <div className="flex flex-col gap-1">
            <label htmlFor="mahnung-mail-betreff" className="text-xs font-medium text-slate-500 dark:text-slate-400">Betreff</label>
            <input id="mahnung-mail-betreff" type="text" value={betreff} onChange={e => setBetreff(e.target.value)} className={inputCls} />
          </div>

          <div className="flex flex-col gap-1">
            <label htmlFor="mahnung-mail-text" className="text-xs font-medium text-slate-500 dark:text-slate-400">Text</label>
            <textarea id="mahnung-mail-text" value={text} onChange={e => setText(e.target.value)} rows={8} className={inputCls + ' resize-y'} />
          </div>

          <div className="text-xs text-slate-400 dark:text-slate-500">
            Anhang: <span className="font-medium text-slate-600 dark:text-slate-300">{mahnung.mahnnummer ?? 'Mahnung'}.pdf</span>
            <span className="ml-2 text-amber-600 dark:text-amber-400">Gilt nach dem Versand als zugestellt – kein Entwurf mehr.</span>
            {!mahnung.mahnnummer && (
              <span className="block mt-1">Die Mahnnummer wird beim Senden vergeben und für {'{mahnnummer}'} eingesetzt.</span>
            )}
          </div>

          {fehler && (
            <div className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/20 px-3 py-2 rounded-lg">{fehler}</div>
          )}

          <div className="flex gap-2 justify-end pt-1">
            <button onClick={onClose} className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700">
              Abbrechen
            </button>
            <button onClick={senden} disabled={!an.trim() || sendet} className="px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50">
              {sendet ? 'Wird gesendet…' : '✉️ Senden'}
            </button>
          </div>
        </>
      )}
    </Modal>
  )
}
