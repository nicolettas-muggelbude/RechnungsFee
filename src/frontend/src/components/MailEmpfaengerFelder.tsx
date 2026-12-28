/** Issue #720: An, CC und BCC für die Mail-Dialoge - je Feld mehrere Adressen, mit Komma getrennt.
 *  BCC nur beim SMTP-Versand (setBcc weglassen = Feld ausgeblendet): Thunderbird und das
 *  Mailprogramm öffnen ohnehin ein eigenes Fenster, dort lässt es sich ergänzen. */
import { useId } from 'react'

interface Props {
  an: string
  setAn: (wert: string) => void
  cc: string
  setCc: (wert: string) => void
  bcc?: string
  setBcc?: (wert: string) => void
  kompakt?: boolean
}

export function MailEmpfaengerFelder({ an, setAn, cc, setCc, bcc = '', setBcc, kompakt }: Props) {
  const id = useId()
  const inputCls = kompakt
    ? 'w-full text-xs border border-slate-300 dark:border-slate-600 rounded px-2 py-1 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200'
    : 'w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-400 dark:bg-slate-700 dark:text-slate-100'
  const labelCls = kompakt ? 'text-[10px] text-slate-400' : 'text-xs font-medium text-slate-500 dark:text-slate-400'

  function feld(name: string, label: string, wert: string, setzen: (w: string) => void, platzhalter: string, breit = false) {
    return (
      <div className={`flex flex-col ${kompakt ? 'gap-0.5' : 'gap-1'} ${breit ? 'col-span-2' : ''}`}>
        <label htmlFor={`${id}-${name}`} className={labelCls}>{label}</label>
        <input id={`${id}-${name}`} type="text" inputMode="email" autoComplete="off" aria-required={name === 'an' || undefined} value={wert}
          onChange={e => setzen(e.target.value)} className={inputCls} placeholder={platzhalter} />
      </div>
    )
  }

  return (
    <div className={`grid grid-cols-2 ${kompakt ? 'gap-2' : 'gap-3'}`}>
      {feld('an', 'An *', an, setAn, 'empfaenger@beispiel.de, …', true)}
      {feld('cc', 'CC', cc, setCc, 'optional', !setBcc)}
      {setBcc && feld('bcc', 'BCC', bcc, setBcc, 'optional')}
    </div>
  )
}
