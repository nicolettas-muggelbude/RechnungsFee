// PR #640: Datenschutzhinweis beim Einschalten der Adressvorschläge (OpenPLZ API).
// Die Funktion schickt Adressteile an einen Fremdanbieter – eingeschaltet wird sie erst nach
// ausdrücklicher Bestätigung. React-Modal statt window.confirm (native Dialoge erscheinen in
// Tauri/WebView nicht zuverlässig, vgl. NullbetragWarnungDialog). Vorauswahl „Abbrechen“.
import { openUrl } from '../api/client'

const DATENSCHUTZ_URL = 'https://www.stueber.de/legal/privacy.php'
const ANBIETER_URL = 'https://www.openplzapi.org/de/'

export function AdressvorschlaegeDatenschutzDialog({ onAntwort }: { onAntwort: (einschalten: boolean) => void }) {
  const link = 'text-blue-600 dark:text-blue-400 hover:underline'
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="adressvorschlaege-titel"
      onKeyDown={(e) => { if (e.key === 'Escape') onAntwort(false) }}
    >
      <div className="bg-white dark:bg-slate-800 rounded-xl shadow-xl border border-slate-200 dark:border-slate-700 w-full max-w-lg max-h-[90vh] overflow-y-auto p-6">
        <p id="adressvorschlaege-titel" className="font-semibold text-slate-800 dark:text-slate-100 mb-3">
          Adressvorschläge einschalten?
        </p>
        <div className="space-y-3 text-sm text-slate-600 dark:text-slate-300">
          <p>
            <strong className="font-medium text-slate-700 dark:text-slate-200">Was übertragen wird:</strong>{' '}
            Während du im Kunden- oder Lieferantenformular Straße, PLZ oder Ort eintippst, schickt RechnungsFee
            diese Angaben an die OpenPLZ API. Namen, E-Mail, Telefonnummern und andere Daten deiner Kunden und
            Lieferanten werden nicht übertragen. Wie bei jeder Abfrage im Internet erfährt der Dienst die
            IP-Adresse deines Rechners.
          </p>
          <p>
            <strong className="font-medium text-slate-700 dark:text-slate-200">An wen:</strong>{' '}
            Betreiber ist die STÜBER SYSTEMS GmbH in Berlin. Der Dienst läuft laut Anbieter auf Servern in
            Deutschland. Der Anbieter speichert Server-Logs mit IP-Adresse und Zeitpunkt der Abfrage. Details in
            seiner{' '}
            <button type="button" className={link} onClick={() => openUrl(DATENSCHUTZ_URL)}>Datenschutzerklärung</button>.
          </p>
          <p>
            <strong className="font-medium text-slate-700 dark:text-slate-200">Deine Verantwortung:</strong>{' '}
            Die Adressen deiner Kunden sind personenbezogene Daten. Auch ohne Namen kann eine Straße mit PLZ
            zusammen mit dem Zeitpunkt Rückschlüsse zulassen. Ob du die Funktion nutzt, entscheidest du. Du kannst
            sie hier jederzeit wieder ausschalten.
          </p>
          <p>
            <strong className="font-medium text-slate-700 dark:text-slate-200">Datenstand:</strong>{' '}
            Die Adressdaten werden nicht laufend aktualisiert, neue Straßen können fehlen. Ein Hinweis, dass der
            Ort nicht zur PLZ passt, ist deshalb nur ein Vorschlag – speichern kannst du immer.
          </p>
          <p className="text-xs text-slate-400 dark:text-slate-500">
            Adressdaten:{' '}
            <button type="button" className={link} onClick={() => openUrl(ANBIETER_URL)}>OpenPLZ API</button>,
            Lizenz Open Database License (ODbL).
          </p>
        </div>
        <div className="flex flex-wrap justify-end gap-2 mt-5">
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
            className="px-4 py-2 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700 font-medium"
          >
            Verstanden, einschalten
          </button>
        </div>
      </div>
    </div>
  )
}
