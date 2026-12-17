import { useEffect, useState } from 'react'
import { QRCodeSVG } from 'qrcode.react'
import { telefonUri } from '../utils/telefon'
import { useHintergrundSchliessen } from '../hooks/useHintergrundSchliessen'

interface Props {
  telefon: string
  className?: string
}

/**
 * Kleines QR-Symbol neben einer Telefon- oder Mobilnummer. Erst ein Klick
 * öffnet den großen QR-Code – so bleibt die Ansicht übersichtlich.
 */
export function TelefonQrCode({ telefon, className = '' }: Props) {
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

  const hintergrund = useHintergrundSchliessen(() => setOffen(false))  // Issue #688
  if (!telefon.trim()) return null

  return (
    <>
      <button
        type="button"
        onClick={() => setOffen(true)}
        title="QR-Code anzeigen – mit der Handykamera scannen und direkt anrufen"
        aria-label={`QR-Code für Telefonnummer ${telefon} anzeigen`}
        className={`shrink-0 rounded p-0.5 text-slate-400 dark:text-slate-500 hover:text-blue-600 dark:hover:text-blue-400 hover:bg-slate-100 dark:hover:bg-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500 ${className}`}
      >
        <span className="material-symbols-outlined text-[18px] leading-none block">qr_code_2</span>
      </button>

      {offen && (
        <div
          className="fixed inset-0 z-[70] flex items-center justify-center bg-black/60 p-4"
          {...hintergrund}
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
