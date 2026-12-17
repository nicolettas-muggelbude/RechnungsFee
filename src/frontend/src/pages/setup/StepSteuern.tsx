import { useForm } from 'react-hook-form'
import { STEUERBEFREIUNGEN_4, type SteuerbefreiungSchluessel, type Unternehmen } from '../../api/client'

type FormData = {
  rechtsform: string
  taetigkeitsart: string
  ist_kleinunternehmer: boolean
  taetigkeit_beginn: string
  steuerbefreiung_4: SteuerbefreiungSchluessel | ''
  kontenrahmen: 'SKR03' | 'SKR04' | 'SKR49'
  bezieht_transferleistungen: boolean
  ust_idnr: string
}

type Props = {
  onNext: (data: Partial<Unternehmen>) => void
  onBack: () => void
  defaultValues?: Partial<Unternehmen>
}

export function StepSteuern({ onNext, onBack, defaultValues }: Props) {
  const { register, handleSubmit, watch, formState: { errors } } = useForm<FormData>({
    defaultValues: {
      rechtsform: defaultValues?.rechtsform ?? 'Einzelunternehmer',
      taetigkeitsart: defaultValues?.taetigkeitsart ?? 'freiberuflich',
      ist_kleinunternehmer: defaultValues?.ist_kleinunternehmer ?? false,
      taetigkeit_beginn: defaultValues?.taetigkeit_beginn ?? '',
      steuerbefreiung_4: defaultValues?.steuerbefreiung_4 ?? '',
      kontenrahmen: defaultValues?.kontenrahmen ?? 'SKR03',
      bezieht_transferleistungen: defaultValues?.bezieht_transferleistungen ?? false,
      ust_idnr: defaultValues?.ust_idnr ?? '',
    },
  })

  const istKleinunternehmer = watch('ist_kleinunternehmer')

  return (
    <form
      onSubmit={handleSubmit((data) => onNext({
        ...data,
        // leere Eingaben als null - das Backend erwartet ein Datum bzw. einen gültigen Schlüssel
        taetigkeit_beginn: data.taetigkeit_beginn || null,
        steuerbefreiung_4: data.steuerbefreiung_4 || null,
      }))}
      className="space-y-5"
    >
      <div className="grid grid-cols-2 gap-4">
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Rechtsform</label>
          <select {...register('rechtsform')}
            className="w-full rounded-lg border border-slate-300 dark:border-slate-600 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 bg-white dark:bg-slate-700 dark:text-slate-100">
            <option>Einzelunternehmer</option>
            <option>Freiberufler</option>
            <option>GbR</option>
            <option>UG (haftungsbeschränkt)</option>
            <option>GmbH</option>
            <option>AG</option>
            <option>e.K.</option>
            <option>Eingetragener Verein (e.V.)</option>
            <option>Privatperson</option>
            <option>Sonstige</option>
          </select>
        </div>
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Tätigkeitsart</label>
          <select {...register('taetigkeitsart')}
            className="w-full rounded-lg border border-slate-300 dark:border-slate-600 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 bg-white dark:bg-slate-700 dark:text-slate-100">
            <option value="freiberuflich">Freiberuflich</option>
            <option value="gewerbe">Gewerblich</option>
            <option value="gemischt">Gemischt</option>
          </select>
        </div>
      </div>

      <div className="rounded-lg border border-slate-200 dark:border-slate-700 p-4 space-y-3 dark:bg-slate-800/50">
        <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">Umsatzsteuer</h3>

        <label className="flex items-start gap-3 cursor-pointer">
          <input type="checkbox" {...register('ist_kleinunternehmer')}
            className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600" />
          <div>
            <span className="text-sm font-medium text-slate-700 dark:text-slate-200">Ich bin Kleinunternehmer (§19 UStG)</span>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              Umsatz im Vorjahr höchstens 25.000 €, im laufenden Jahr höchstens 100.000 € (im Gründungsjahr 25.000 €). Keine USt auf Rechnungen, kein Vorsteuerabzug.
            </p>
          </div>
        </label>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label htmlFor="setup-taetigkeit-beginn" className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
              Beginn der Tätigkeit
            </label>
            <input id="setup-taetigkeit-beginn" type="date" {...register('taetigkeit_beginn')}
              className="w-full rounded-lg border border-slate-300 dark:border-slate-600 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 bg-white dark:bg-slate-700 dark:text-slate-100" />
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">Für die Umsatzgrenze im Gründungsjahr.</p>
          </div>
          <div>
            <label htmlFor="setup-steuerbefreiung-4" className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
              Steuerfreie Umsätze (§ 4 UStG)
            </label>
            <select id="setup-steuerbefreiung-4" {...register('steuerbefreiung_4')}
              className="w-full rounded-lg border border-slate-300 dark:border-slate-600 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 bg-white dark:bg-slate-700 dark:text-slate-100">
              <option value="">keine</option>
              {STEUERBEFREIUNGEN_4.map(s => (
                <option key={s.wert} value={s.wert}>{s.paragraph} – {s.label.split(' (')[0]}</option>
              ))}
            </select>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">z. B. Heilberufe oder Unterricht.</p>
          </div>
        </div>

        {!istKleinunternehmer && (
          <>
            <div>
              <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
                Umsatzsteuer-Identifikationsnummer
              </label>
              <input {...register('ust_idnr', {
                validate: (v) => {
                  if (!v?.trim()) return true
                  const id = v.trim().toUpperCase()
                  if (!/^[A-Z]{2}[A-Z0-9+*]{2,13}$/.test(id))
                    return 'Ungültiges Format (z.B. DE123456789)'
                  if (id.startsWith('DE') && !/^DE[0-9]{9}$/.test(id))
                    return 'Deutsche USt-IdNr.: DE + genau 9 Ziffern'
                  return true
                },
              })} placeholder="DE123456789"
                className="w-full rounded-lg border border-slate-300 dark:border-slate-600 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 dark:placeholder-slate-400" />
              {errors.ust_idnr && <p className="text-red-500 text-xs mt-1">{errors.ust_idnr.message}</p>}
            </div>

          </>
        )}
      </div>

      <div className="rounded-lg border border-slate-200 dark:border-slate-700 p-4 space-y-3 dark:bg-slate-800/50">
        <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">Kontenrahmen</h3>
        <div className="space-y-2">
          {[
            { value: 'SKR03', label: 'SKR03', desc: 'Empfohlen für Freiberufler, Dienstleister & Gewerbetreibende (Handwerk, Handel, kleine Betriebe)' },
            { value: 'SKR04', label: 'SKR04', desc: 'Empfohlen für Handels- & Industrieunternehmen (prozessorientiert)' },
            { value: 'SKR49', label: 'SKR49', desc: 'Empfohlen für eingetragene Vereine (e.V.) & Non-Profits' },
          ].map(({ value, label, desc }) => (
            <label key={value} className="flex items-start gap-3 cursor-pointer">
              <input type="radio" {...register('kontenrahmen')} value={value}
                className="mt-0.5 h-4 w-4 border-slate-300 text-blue-600" />
              <div>
                <span className="text-sm font-medium text-slate-700 dark:text-slate-200">{label}</span>
                <p className="text-xs text-slate-500 dark:text-slate-400">{desc}</p>
              </div>
            </label>
          ))}
        </div>
        <p className="text-xs text-slate-400 dark:text-slate-500 pt-1 border-t border-slate-200 dark:border-slate-700">
          Diese Zuordnungen sind Empfehlungen. Du kannst jeden Kontenrahmen unabhängig von deiner Tätigkeit verwenden – entscheidend ist, was dein Steuerberater oder dein Finanzamt erwartet.
        </p>
      </div>

      <label className="flex items-start gap-3 cursor-pointer">
        <input type="checkbox" {...register('bezieht_transferleistungen')}
          className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600" />
        <div>
          <span className="text-sm font-medium text-slate-700 dark:text-slate-200">Ich beziehe Transferleistungen (ALG II / Grundsicherung, früher Bürgergeld)</span>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
            Aktiviert den EKS-Export (Anlage EKS) für das Jobcenter.
          </p>
        </div>
      </label>

      <div className="pt-2 flex justify-between">
        <button type="button" onClick={onBack}
          className="text-slate-600 dark:text-slate-300 hover:text-slate-800 dark:hover:text-slate-100 font-medium px-4 py-2 rounded-lg transition-colors">
          ← Zurück
        </button>
        <button type="submit"
          className="bg-blue-600 hover:bg-blue-700 text-white font-medium px-6 py-2 rounded-lg transition-colors">
          Weiter →
        </button>
      </div>
    </form>
  )
}
