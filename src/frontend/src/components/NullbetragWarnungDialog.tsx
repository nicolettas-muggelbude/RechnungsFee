// Warnung vor dem Finalisieren eines Abrechnungsdokuments über 0,00 €.
// React-Modal statt window.confirm(): native Dialoge erscheinen in Tauri/WebView nicht
// zuverlässig (vgl. Issue #156, #158). Vorauswahl ist „Abbrechen" – wer mit Enter durch die
// Finalisieren-Dialoge geht, soll keine 0-€-Rechnung festschreiben.
// Aufruf über hooks/useNullbetragWarnung.tsx.

/** true = trotzdem finalisieren, false = abbrechen */
export interface NullbetragFrage {
  betrag: string
  /** Dokumentbezeichnung für den Titel, z. B. „Rechnung" oder „Auftrag" */
  dokument: string
  resolve: (weiter: boolean) => void
}

export function NullbetragWarnungDialog({
  frage,
  onAntwort,
}: {
  frage: NullbetragFrage
  onAntwort: (weiter: boolean) => void
}) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="nullbetrag-titel"
      onKeyDown={(e) => { if (e.key === 'Escape') onAntwort(false) }}
    >
      <div className="bg-white dark:bg-slate-800 rounded-xl shadow-xl border border-slate-200 dark:border-slate-700 w-full max-w-md mx-4 p-6">
        <div className="flex items-start gap-3 mb-4">
          <span className="text-2xl shrink-0">⚠️</span>
          <div>
            <p id="nullbetrag-titel" className="font-semibold text-slate-800 dark:text-slate-100 mb-1">
              {frage.dokument} über {frage.betrag} finalisieren?
            </p>
            <p className="text-sm text-slate-600 dark:text-slate-300">
              Der Gesamtbetrag ist <strong>{frage.betrag}</strong>.{' '}
              {frage.dokument === 'Rechnung'
                ? 'Nach dem Finalisieren bekommt das Dokument seine offizielle Nummer und lässt sich nicht mehr ändern – eine Korrektur geht dann nur noch über Storno und neue Rechnung.'
                : `Nach dem Finalisieren ist ${frage.dokument === 'Auftrag' ? 'der Auftrag' : 'das Dokument'} freigegeben und lässt sich nicht mehr löschen.`}
            </p>
            <p className="text-sm text-slate-600 dark:text-slate-300 mt-2">
              {frage.dokument === 'Rechnung'
                ? 'Wenn das so gewollt ist (z. B. unentgeltliche Leistung oder Nullrechnung für das Finanzamt), kannst du trotzdem finalisieren. Sonst prüfe vorher Mengen und Preise der Positionen.'
                : 'Wenn das so gewollt ist (z. B. unentgeltliche Leistung oder ein Auftrag ohne Berechnung), kannst du trotzdem finalisieren. Sonst prüfe vorher Mengen und Preise der Positionen.'}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap justify-end gap-2">
          <button
            type="button"
            onClick={() => onAntwort(false)}
            autoFocus
            className="px-4 py-2 text-sm rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700"
          >
            Abbrechen
          </button>
          <button
            type="button"
            onClick={() => onAntwort(true)}
            className="px-4 py-2 text-sm rounded-lg bg-amber-600 text-white hover:bg-amber-700 font-medium"
          >
            Trotzdem finalisieren
          </button>
        </div>
      </div>
    </div>
  )
}
