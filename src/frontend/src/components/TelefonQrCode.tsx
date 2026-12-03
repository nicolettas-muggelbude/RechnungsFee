import { useEffect, useState } from 'react'
import { QRCodeSVG } from 'qrcode.react'
import { telefonUri } from '../utils/telefon'

interface Props {
  telefon: string
  /** Kantenlänge des kleinen QR-Codes in px */
  groesse?: number
  className?: string
}

/**
 * Kleiner QR-Code neben einer Telefonnummer. Ein Klick vergrößert ihn,
 * damit ihn die Handykamera zuverlässig erfassen kann.
 */
export function TelefonQrCode({ telefon, groesse = 64, className = '' }: Props) {
  const [offen, setOffen] = useState(false)
  const uri = telefonUri(telefon)

  useEffect(() => {
    if (!offen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOffen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [offen])

  if (!telefon.trim()) return null

  return (
    <>
      <button
        type="button"
        onClick={() => setOffen(true)}
        title="QR-Code vergrößern – mit der Handykamera scannen und direkt anrufen"
        aria-label={`QR-Code für Telefonnummer ${telefon} vergrößern`}
        className={`shrink-0 rounded bg-white p-0.5 ring-1 ring-slate-200 dark:ring-slate-600 hover:ring-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500 ${className}`}
      >
        <QRCodeSVG value={uri} size={groesse} level="M" marginSize={1} bgColor="#ffffff" fgColor="#0f172a" />
      </button>

      {offen && (
        <div
          className="fixed inset-0 z-[70] flex items-center justify-center bg-black/60 p-4"
          onClick={() => setOffen(false)}
          role="dialog"
          aria-modal="true"
          aria-label="QR-Code für Telefonie"
        >
          <div
            className="w-full max-w-xs rounded-xl bg-white dark:bg-slate-800 p-5 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3 mb-3">
              <div>
                <p className="text-sm font-semibold text-slate-800 dark:text-slate-100">Telefonie per QR-Code</p>
                <p className="text-xs text-slate-500 dark:text-slate-400 break-all">{telefon}</p>
              </div>
              <button
                type="button"
                onClick={() => setOffen(false)}
                aria-label="Schließen"
                className="shrink-0 rounded p-1 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-700"
              >
                <span className="material-symbols-outlined text-[20px]">close</span>
              </button>
            </div>
            <div className="flex justify-center rounded-lg bg-white p-3">
              <QRCodeSVG value={uri} size={240} level="M" marginSize={2} bgColor="#ffffff" fgColor="#0f172a" />
            </div>
            <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
              Mit der Handykamera scannen – die Nummer wird direkt zum Anrufen geöffnet.
            </p>
          </div>
        </div>
      )}
    </>
  )
}
