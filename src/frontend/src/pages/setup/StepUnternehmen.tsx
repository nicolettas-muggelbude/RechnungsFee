import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { zodResolver } from '@hookform/resolvers/zod'
import { getBranchen, type Branche, type Unternehmen } from '../../api/client'

// ---------------------------------------------------------------------------
// Branchen kommen seit Migration 222 aus den Vorlagendateien (src/backend/vorlagen/branchen/);
// „Sonstiges“ = keine Branche
// ---------------------------------------------------------------------------

type Berufsgruppe = {
  schluessel: string | null
  emoji: string
  label: string
  wert: string
  kammer: string | null
  gewerbe: boolean
  bezeichnung_des_gewerbes: string
  steuerbefreiung_4: string | null
}

const SONSTIGES: Berufsgruppe = {
  schluessel: null, emoji: '…', label: 'Sonstiges', wert: '', kammer: null, gewerbe: false,
  bezeichnung_des_gewerbes: '', steuerbefreiung_4: null,
}

const ausVorlage = (b: Branche): Berufsgruppe => ({
  schluessel: b.schluessel, emoji: b.symbol, label: b.name, wert: b.berufsbezeichnung, kammer: b.kammer,
  gewerbe: b.gewerbe, bezeichnung_des_gewerbes: b.bezeichnung_des_gewerbes, steuerbefreiung_4: b.steuerbefreiung_4,
})

// ---------------------------------------------------------------------------

// Erlaubte Zeichen für ZUGFeRD/XRechnung: keine XML-Steuerzeichen (außer Tab, LF, CR)
const xmlSauber = (label: string) =>
  // eslint-disable-next-line no-control-regex -- Steuerzeichen bewusst ausgeschlossen (siehe oben)
  z.string().regex(/^[^\x00-\x08\x0B\x0C\x0E-\x1F\x7F]*$/, `${label} enthält ungültige Zeichen`)

const schema = z.object({
  firmenname:            xmlSauber('Firmenname').max(200, 'Maximal 200 Zeichen').optional().or(z.literal('')),
  vorname:               xmlSauber('Vorname').max(100, 'Maximal 100 Zeichen').optional().or(z.literal('')),
  nachname:              xmlSauber('Nachname').max(100, 'Maximal 100 Zeichen').optional().or(z.literal('')),
  strasse:               xmlSauber('Straße').min(1, 'Straße ist erforderlich').max(200, 'Maximal 200 Zeichen'),
  hausnummer:            z.string().min(1, 'Hausnummer ist erforderlich').max(10, 'Maximal 10 Zeichen'),
  plz:                   z.string()
    .min(4, 'PLZ ist erforderlich')
    .max(10, 'Maximal 10 Zeichen')
    .regex(/^[0-9A-Za-z\s-]+$/, 'PLZ enthält ungültige Zeichen'),
  ort:                   xmlSauber('Ort').min(1, 'Ort ist erforderlich').max(200, 'Maximal 200 Zeichen'),
  email:                 z.string().email('Ungültige E-Mail').optional().or(z.literal('')),
  telefon:               z.string().optional(),
  steuernummer:          z.string().optional(),
  finanzamt:             z.string().optional(),
  berufsbezeichnung:        z.string().optional(),
  bezeichnung_des_gewerbes: z.string().optional(),
  kammer_mitgliedschaft:    z.string().optional(),
}).superRefine((data, ctx) => {
  const hatFirma = !!(data.firmenname?.trim())
  const hatName  = !!(data.vorname?.trim() || data.nachname?.trim())
  if (!hatFirma && !hatName) {
    ctx.addIssue({ code: 'custom', path: ['firmenname'], message: 'Firmenname oder Vor- und Nachname ist erforderlich' })
  }
})

type FormData = z.infer<typeof schema>

type Props = {
  onNext: (data: Partial<Unternehmen>) => void
  defaultValues?: Partial<Unternehmen>
}

export function StepUnternehmen({ onNext, defaultValues }: Props) {
  const { data: branchen = [] } = useQuery({ queryKey: ['branchen'], queryFn: getBranchen, staleTime: Infinity })
  const BERUFSGRUPPEN: Berufsgruppe[] = [...branchen.map(ausVorlage), SONSTIGES]
  // Zurück aus Schritt 2: zuvor gewählte Branche wieder markieren
  const [selectedBeruf, setSelectedBeruf] = useState<Berufsgruppe | null>(null)
  const markiert = selectedBeruf
    ?? (defaultValues?.branche ? BERUFSGRUPPEN.find(b => b.schluessel === defaultValues.branche) ?? null : null)

  const { register, handleSubmit, setValue, formState: { errors } } = useForm<FormData>({
    resolver: zodResolver(schema),
    defaultValues: {
      ...defaultValues,
      berufsbezeichnung:        defaultValues?.berufsbezeichnung ?? '',
      bezeichnung_des_gewerbes: defaultValues?.bezeichnung_des_gewerbes ?? '',
      kammer_mitgliedschaft:    defaultValues?.kammer_mitgliedschaft ?? '',
    },
  })

  function handleBerufWahl(beruf: Berufsgruppe) {
    setSelectedBeruf(beruf)
    if (beruf.wert) setValue('berufsbezeichnung', beruf.wert)
    if (beruf.kammer) setValue('kammer_mitgliedschaft', beruf.kammer + ' ')
    else setValue('kammer_mitgliedschaft', '')
    if (beruf.bezeichnung_des_gewerbes) setValue('bezeichnung_des_gewerbes', beruf.bezeichnung_des_gewerbes)
  }

  const inp = 'w-full rounded-lg border border-slate-300 dark:border-slate-600 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 dark:placeholder-slate-400'

  return (
    <form
      onSubmit={handleSubmit((data) => onNext({
        ...data,
        // Migration 222: Branche merken – beim Anlegen kommen ihre Formularfelder dazu
        branche: markiert?.schluessel ?? null,
        // Issue #492: Heilberufe sind nach § 4 Nr. 14 UStG steuerfrei - im nächsten Schritt änderbar
        ...(markiert?.steuerbefreiung_4 === '4_nr_14' ? { steuerbefreiung_4: '4_nr_14' as const } : {}),
      }))}
      className="space-y-5"
    >

      {/* Berufsauswahl */}
      <div>
        <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-2">
          Welche Tätigkeit übst du aus?
        </label>
        <div className="grid grid-cols-3 gap-2">
          {BERUFSGRUPPEN.map((beruf) => (
            <button
              key={beruf.schluessel ?? beruf.label}
              type="button"
              onClick={() => handleBerufWahl(beruf)}
              className={`flex flex-col items-center gap-1 rounded-xl border px-2 py-2.5 text-xs font-medium transition-colors
                ${markiert?.label === beruf.label
                  ? 'border-blue-500 bg-blue-50 dark:bg-blue-950 text-blue-700 dark:text-blue-300'
                  : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:border-blue-300 hover:bg-blue-50 dark:hover:bg-slate-700'}`}
            >
              <span className="text-lg leading-none">{beruf.emoji}</span>
              <span className="text-center leading-tight">{beruf.label}</span>
            </button>
          ))}
        </div>
      </div>

      {/* Berufsbezeichnung + Kammer (erscheinen nach Auswahl) */}
      {markiert && (
        <div className="space-y-3 rounded-xl bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 px-4 py-3">
          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
              Berufsbezeichnung <span className="text-slate-400 font-normal">(erscheint auf Rechnungen)</span>
            </label>
            <input
              {...register('berufsbezeichnung')}
              placeholder="z.B. Rechtsanwältin, IT-Berater, Grafikdesignerin"
              className={inp}
            />
          </div>
          {markiert.gewerbe && (
            <div>
              <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
                Bezeichnung des Gewerbes <span className="text-slate-400 font-normal">(z.B. Tischlerei, Buchhandlung – Anlage G Z. 4)</span>
              </label>
              <input
                {...register('bezeichnung_des_gewerbes')}
                placeholder="z.B. Tischlerei, IT-Dienstleistungen, Buchhandlung"
                className={inp}
              />
            </div>
          )}
          {markiert.kammer && (
            <div>
              <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
                Kammermitgliedschaft <span className="text-slate-400 font-normal">(optional, erscheint im Rechnungs-Footer)</span>
              </label>
              <input
                {...register('kammer_mitgliedschaft')}
                placeholder={`${markiert.kammer} [Stadt], Mitgl.-Nr. …`}
                className={inp}
              />
            </div>
          )}
        </div>
      )}

      {/* Firmendaten */}
      <div className="space-y-3">
        <p className="text-xs text-slate-500 dark:text-slate-400">
          Firmenname <span className="font-medium">oder</span> Vor- und Nachname ist erforderlich – beides zusammen möglich.
        </p>
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
            Firmen- oder Tätigkeitsname
          </label>
          <input
            {...register('firmenname')}
            placeholder="z.B. Maria Muster Webdesign"
            className={inp}
          />
          {errors.firmenname && <p className="text-red-500 text-xs mt-1">{errors.firmenname.message}</p>}
        </div>
        <div className="grid grid-cols-2 gap-4">
          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Vorname</label>
            <input {...register('vorname')} placeholder="Maria" className={inp} />
            {errors.vorname && <p className="text-red-500 text-xs mt-1">{errors.vorname.message}</p>}
          </div>
          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Nachname</label>
            <input {...register('nachname')} placeholder="Muster" className={inp} />
            {errors.nachname && <p className="text-red-500 text-xs mt-1">{errors.nachname.message}</p>}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-4">
        <div className="col-span-2">
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
            Straße <span className="text-red-500">*</span>
          </label>
          <input {...register('strasse')} placeholder="Musterstraße" className={inp} />
          {errors.strasse && <p className="text-red-500 text-xs mt-1">{errors.strasse.message}</p>}
        </div>
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
            Nr. <span className="text-red-500">*</span>
          </label>
          <input {...register('hausnummer')} placeholder="1a" className={inp} />
          {errors.hausnummer && <p className="text-red-500 text-xs mt-1">{errors.hausnummer.message}</p>}
        </div>
      </div>

      <div className="grid grid-cols-3 gap-4">
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
            PLZ <span className="text-red-500">*</span>
          </label>
          <input {...register('plz')} placeholder="12345" className={inp} />
          {errors.plz && <p className="text-red-500 text-xs mt-1">{errors.plz.message}</p>}
        </div>
        <div className="col-span-2">
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
            Ort <span className="text-red-500">*</span>
          </label>
          <input {...register('ort')} placeholder="Berlin" className={inp} />
          {errors.ort && <p className="text-red-500 text-xs mt-1">{errors.ort.message}</p>}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-4">
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">E-Mail</label>
          <input {...register('email')} type="email" placeholder="maria@beispiel.de" className={inp} />
          {errors.email && <p className="text-red-500 text-xs mt-1">{errors.email.message}</p>}
        </div>
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Telefon</label>
          <input {...register('telefon')} placeholder="+49 30 12345678" className={inp} />
        </div>
      </div>

      <div className="grid grid-cols-2 gap-4">
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
            Steuernummer
          </label>
          <input {...register('steuernummer')} placeholder="12/345/67890" className={inp} />
          {errors.steuernummer
            ? <p className="text-red-500 text-xs mt-1">{errors.steuernummer.message}</p>
            : <p className="text-xs text-slate-400 dark:text-slate-500 mt-1">Noch nicht vom Finanzamt zugeteilt? Kannst du leer lassen und später unter Einstellungen ergänzen – wird erst für Rechnungen nach §14 UStG benötigt.</p>
          }
        </div>
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Finanzamt</label>
          <input {...register('finanzamt')} placeholder="Finanzamt Berlin-Mitte" className={inp} />
        </div>
      </div>

      <div className="pt-2 flex justify-end">
        <button type="submit"
          className="bg-blue-600 hover:bg-blue-700 text-white font-medium px-6 py-2 rounded-lg transition-colors">
          Weiter →
        </button>
      </div>
    </form>
  )
}
