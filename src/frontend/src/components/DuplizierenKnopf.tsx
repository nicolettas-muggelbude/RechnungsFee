import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { rechnungDuplizieren, type Rechnung } from '../api/client'

/** Issue #712: „⧉ Duplizieren“ für Angebot, Auftrag und Proforma – wie bei Rechnungen (#560).
 *  Fragt, ob die Positionen übernommen werden, und gibt den neuen Entwurf zurück. */
export default function DuplizierenKnopf({ dokument, className, onDupliziert, onFehler }: {
  dokument: Rechnung
  className: string
  onDupliziert: (neu: Rechnung) => void
  onFehler: (meldung: string) => void
}) {
  const [frage, setFrage] = useState(false)
  const mutation = useMutation({
    mutationFn: (mitPositionen: boolean) => rechnungDuplizieren(dokument.id, mitPositionen),
    onSuccess: (neu) => { setFrage(false); onDupliziert(neu) },
    onError: (e: Error) => onFehler(e.message),
  })

  if (!frage) {
    return (
      <button onClick={() => setFrage(true)} className={className}
        title="Kopie als neuen Entwurf anlegen (Datum heute)">
        ⧉ Duplizieren
      </button>
    )
  }
  return (
    <span className="flex items-center gap-1.5 text-sm">
      <span className="text-slate-500 dark:text-slate-400">Positionen übernehmen?</span>
      <button onClick={() => mutation.mutate(true)} disabled={mutation.isPending}
        className="px-2.5 py-1 border border-blue-300 dark:border-blue-700 rounded-lg hover:bg-blue-50 dark:hover:bg-blue-950 text-blue-700 dark:text-blue-400 disabled:opacity-50">
        Ja
      </button>
      <button onClick={() => mutation.mutate(false)} disabled={mutation.isPending}
        className="px-2.5 py-1 border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 disabled:opacity-50">
        Nein
      </button>
      <button onClick={() => setFrage(false)}
        className="px-1.5 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
        title="Abbrechen" aria-label="Duplizieren abbrechen">
        ✕
      </button>
    </span>
  )
}
