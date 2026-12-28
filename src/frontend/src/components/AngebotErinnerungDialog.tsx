/**
 * Issue #701: Erinnerung an ein Angebot vor Ablauf. Eigene Mailvorlage statt erneutem Versand der
 * Angebotsmail, Frist bei Bedarf gleich mit verlängern. Versandweg wie beim Angebot: SMTP (Backend
 * hängt das Angebot an und protokolliert), Thunderbird (mit PDF) oder Standard-Mailprogramm (ohne
 * Anhang – die Erinnerung braucht keinen).
 */
import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  angebotVerlaengern, getApiBase, isTauri, meldeVerlauf, openUrl, sendeMailMitAnhang, signaturAlsText,
  type Rechnung, type Unternehmen,
} from '../api/client'
import { DateInput } from './DateInput'
import { MailEmpfaengerFelder } from './MailEmpfaengerFelder'
import { ThunderbirdInstallHinweis } from './ThunderbirdInstallHinweis'
import { sendeUeberThunderbird, ThunderbirdNichtGefundenError } from '../utils/thunderbirdVersand'
import { angebotErinnerungErsetzen, angebotErinnerungVorlage } from '../utils/angebotErinnerung'
import { empfaengerText, mailAdressen, mailAdressenFehler, mailtoCc } from '../utils/mailAdressen'

interface Props {
  angebot: Rechnung
  unternehmen: Unternehmen | null | undefined
  onClose: () => void
}

function heuteIso(): string {
  const h = new Date()
  return `${h.getFullYear()}-${String(h.getMonth() + 1).padStart(2, '0')}-${String(h.getDate()).padStart(2, '0')}`
}

export function AngebotErinnerungDialog({ angebot, unternehmen, onClose }: Props) {
  const qc = useQueryClient()
  const vorlage = angebotErinnerungVorlage(unternehmen)
  const smtp = !!unternehmen?.smtp_aktiv && !unternehmen?.thunderbird_aktiv
  const abgelaufen = !!angebot.gueltig_bis && angebot.gueltig_bis < heuteIso()
  const [neueFrist, setNeueFrist] = useState('')
  const [an, setAn] = useState(angebot.kunde_email ?? '')
  const [cc, setCc] = useState(angebot.kunde_email_cc ?? '')
  const [bcc, setBcc] = useState('')
  const [betreff, setBetreff] = useState(angebotErinnerungErsetzen(vorlage.betreff, angebot, unternehmen))
  const [text, setText] = useState(angebotErinnerungErsetzen(vorlage.text, angebot, unternehmen))
  const [textGeaendert, setTextGeaendert] = useState(false)
  const [sendet, setSendet] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const [tbDetails, setTbDetails] = useState<{ programm: string; fehler: string }[] | null>(null)
  const [fertig, setFertig] = useState<string | null>(null)

  function fristAendern(wert: string) {
    setNeueFrist(wert)
    // Text folgt der neuen Frist, solange er nicht von Hand geändert wurde
    if (!textGeaendert) {
      setBetreff(angebotErinnerungErsetzen(vorlage.betreff, angebot, unternehmen, wert || null))
      setText(angebotErinnerungErsetzen(vorlage.text, angebot, unternehmen, wert || null))
    }
  }

  async function senden() {
    const email = an.trim()
    if (!email) return
    const ungueltig = mailAdressenFehler(an, cc, bcc)
    if (ungueltig) { setFehler(ungueltig); return }
    if (abgelaufen && !neueFrist) {
      setFehler('Die Frist ist schon abgelaufen. Trag eine neue Frist ein, sonst erinnerst du an ein ungültiges Angebot.')
      return
    }
    setSendet(true)
    setFehler(null)
    setTbDetails(null)
    try {
      if (neueFrist && neueFrist !== angebot.gueltig_bis) {
        await angebotVerlaengern(angebot.id, neueFrist)
        qc.invalidateQueries({ queryKey: ['angebote'] })
      }
      const signatur = unternehmen?.mail_signatur ? '\n\n' + signaturAlsText(unternehmen.mail_signatur) : ''
      if (unternehmen?.thunderbird_aktiv) {
        const base = await getApiBase()
        await sendeUeberThunderbird({
          an: email, cc, betreff, text: text + signatur,
          anhaenge: [{ url: `${base}/rechnungen/${angebot.id}/pdf?download=1`, dateiname: `Angebot_${angebot.rechnungsnummer ?? angebot.id}.pdf` }],
        })
        await meldeVerlauf(angebot.id, { art: 'erinnerung_uebergeben', kanal: 'thunderbird', empfaenger: empfaengerText(email, cc), betreff })
        setFertig('Erinnerung an Thunderbird übergeben.')
      } else if (smtp) {
        const r = await sendeMailMitAnhang({ an: email, cc: cc.trim() || undefined, bcc: bcc.trim() || undefined, betreff, text, rechnung_id: angebot.id, erinnerung: true })
        setFertig(r?.hinweis ? `Erinnerung gesendet. ${r.hinweis}` : 'Erinnerung gesendet.')
      } else {
        const url = `mailto:${mailAdressen(email)}?${mailtoCc(cc)}subject=${encodeURIComponent(betreff)}&body=${encodeURIComponent(text + signatur)}`
        if (isTauri()) await openUrl(url)
        else window.location.href = url
        await meldeVerlauf(angebot.id, { art: 'erinnerung_uebergeben', kanal: 'mailprogramm', empfaenger: empfaengerText(email, cc), betreff })
        setFertig('Erinnerung an das Mailprogramm übergeben.')
      }
      qc.invalidateQueries({ queryKey: ['angebote'] })
    } catch (e) {
      if (e instanceof ThunderbirdNichtGefundenError) setTbDetails(e.details)
      else setFehler(e instanceof Error ? e.message : 'Unbekannter Fehler')
    } finally {
      setSendet(false)
    }
  }

  const inputCls = 'w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-400 dark:bg-slate-700 dark:text-slate-100'
  const labelCls = 'text-xs font-medium text-slate-500 dark:text-slate-400'

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div role="dialog" aria-modal="true" aria-labelledby="angebot-erinnerung-titel"
        className="bg-white dark:bg-slate-800 rounded-xl shadow-2xl w-full max-w-2xl flex flex-col gap-4 p-6 max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between">
          <h2 id="angebot-erinnerung-titel" className="text-base font-semibold text-slate-800 dark:text-slate-100">
            🔔 An Angebot {angebot.rechnungsnummer} erinnern
          </h2>
          <button onClick={onClose} aria-label="Schließen" className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-300 text-lg leading-none">✕</button>
        </div>

        {fertig ? (
          <div className="flex flex-col items-start gap-3 py-2">
            <p className="text-sm font-medium text-green-600 dark:text-green-400">✓ {fertig}</p>
            <button onClick={onClose} className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700">
              Schließen
            </button>
          </div>
        ) : (
          <>
            <MailEmpfaengerFelder an={an} setAn={setAn} cc={cc} setCc={setCc} bcc={bcc} setBcc={smtp ? setBcc : undefined} />

            <div className="grid grid-cols-2 gap-3">
              <div className="flex flex-col gap-1">
                <label className={labelCls}>
                  Frist verlängern bis{abgelaufen ? ' *' : ''}
                  <span className="font-normal"> (bisher {angebot.gueltig_bis ? angebot.gueltig_bis.split('-').reverse().join('.') : '—'})</span>
                </label>
                <DateInput value={neueFrist} onChange={fristAendern} min={heuteIso()} className={inputCls} />
              </div>
            </div>

            <div className="flex flex-col gap-1">
              <label htmlFor="erinnerung-betreff" className={labelCls}>Betreff</label>
              <input id="erinnerung-betreff" type="text" value={betreff}
                onChange={e => { setBetreff(e.target.value); setTextGeaendert(true) }} className={inputCls} />
            </div>

            <div className="flex flex-col gap-1">
              <label htmlFor="erinnerung-text" className={labelCls}>Text</label>
              <textarea id="erinnerung-text" value={text} rows={8}
                onChange={e => { setText(e.target.value); setTextGeaendert(true) }} className={inputCls + ' resize-y'} />
            </div>

            <p className="text-xs text-slate-400 dark:text-slate-500">
              {unternehmen?.thunderbird_aktiv || smtp
                ? `Anhang: Angebot_${angebot.rechnungsnummer ?? angebot.id}.pdf${neueFrist ? ' (mit neuer Frist)' : ''}`
                : 'Über das Standard-Mailprogramm geht die Erinnerung ohne Anhang raus.'}
            </p>

            {tbDetails && <ThunderbirdInstallHinweis onClose={() => setTbDetails(null)} details={tbDetails} />}
            {fehler && (
              <div className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/20 px-3 py-2 rounded-lg">{fehler}</div>
            )}

            <div className="flex gap-2 justify-end pt-1">
              <button onClick={onClose} className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700">
                Abbrechen
              </button>
              <button onClick={senden} disabled={!an.trim() || sendet} className="px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50">
                {sendet ? 'Wird gesendet…' : unternehmen?.thunderbird_aktiv ? 'In Thunderbird öffnen' : smtp ? '✉️ Senden' : 'Im Mailprogramm öffnen'}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
