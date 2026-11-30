import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { zodResolver } from '@hookform/resolvers/zod'
import type { Unternehmen } from '../../api/client'
import { Input } from '@/components/ui/input'
import { Field, FieldLabel, FieldDescription, FieldError } from '@/components/ui/field'

// ---------------------------------------------------------------------------
// Berufsgruppen-Konfiguration
// ---------------------------------------------------------------------------

const BERUFSGRUPPEN = [
  { emoji: '💻', label: 'IT / Entwicklung',        wert: 'IT-Freelancer',        kammer: null },
  { emoji: '🎨', label: 'Design / Grafik',          wert: 'Designer/in',          kammer: null },
  { emoji: '✍️', label: 'Text / Journalismus',      wert: 'Journalist/in',        kammer: null },
  { emoji: '📊', label: 'Beratung / Coaching',      wert: 'Berater/in',           kammer: null },
  { emoji: '📣', label: 'Marketing / PR',           wert: 'Marketing-Freelancer', kammer: null },
  { emoji: '🔤', label: 'Übersetzung',              wert: 'Übersetzer/in',        kammer: null },
  { emoji: '⚖️', label: 'Rechtsanwalt/-anwältin',  wert: 'Rechtsanwältin',       kammer: 'Rechtsanwaltskammer' },
  { emoji: '🧮', label: 'Steuerberater/in',         wert: 'Steuerberaterin',      kammer: 'Steuerberaterkammer' },
  { emoji: '🏛️', label: 'Architekt/in',            wert: 'Architektin',          kammer: 'Architektenkammer' },
  { emoji: '🩺', label: 'Arzt / Ärztin',            wert: 'Ärztin',              kammer: 'Ärztekammer' },
  { emoji: '🔧', label: 'Handwerk / Gewerbe',       wert: 'Gewerbetreibende/r',   kammer: null },
  { emoji: '…',  label: 'Sonstiges',                wert: '',                     kammer: null },
] as const

type Berufsgruppe = typeof BERUFSGRUPPEN[number]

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
  const [selectedBeruf, setSelectedBeruf] = useState<Berufsgruppe | null>(null)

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
  }

  return (
    <form
      onSubmit={handleSubmit((data) => onNext({
        ...data,
        // Issue #492: Heilberufe sind nach § 4 Nr. 14 UStG steuerfrei - im nächsten Schritt änderbar
        ...(selectedBeruf?.label === 'Arzt / Ärztin' ? { steuerbefreiung_4: '4_nr_14' as const } : {}),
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
              key={beruf.wert + beruf.label}
              type="button"
              onClick={() => handleBerufWahl(beruf)}
              className={`flex flex-col items-center gap-1 rounded-xl border px-2 py-2.5 text-xs font-medium transition-colors
                ${selectedBeruf?.label === beruf.label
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
      {selectedBeruf && (
        <div className="space-y-3 rounded-xl bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 px-4 py-3">
          <Field>
            <FieldLabel htmlFor="step-unternehmen-berufsbezeichnung">
              Berufsbezeichnung <span className="font-normal text-muted-foreground">(erscheint auf Rechnungen)</span>
            </FieldLabel>
            <Input id="step-unternehmen-berufsbezeichnung"
              {...register('berufsbezeichnung')}
              placeholder="z.B. Rechtsanwältin, IT-Berater, Grafikdesignerin"
            />
          </Field>
          {selectedBeruf.label === 'Handwerk / Gewerbe' && (
            <Field>
              <FieldLabel htmlFor="step-unternehmen-bezeichnung-des-gewerbes">
                Bezeichnung des Gewerbes <span className="font-normal text-muted-foreground">(z.B. Tischlerei, Buchhandlung – Anlage G Z. 4)</span>
              </FieldLabel>
              <Input id="step-unternehmen-bezeichnung-des-gewerbes"
                {...register('bezeichnung_des_gewerbes')}
                placeholder="z.B. Tischlerei, IT-Dienstleistungen, Buchhandlung"
              />
            </Field>
          )}
          {selectedBeruf.kammer && (
            <Field>
              <FieldLabel htmlFor="step-unternehmen-kammermitgliedschaft">
                Kammermitgliedschaft <span className="font-normal text-muted-foreground">(optional, erscheint im Rechnungs-Footer)</span>
              </FieldLabel>
              <Input id="step-unternehmen-kammermitgliedschaft"
                {...register('kammer_mitgliedschaft')}
                placeholder={`${selectedBeruf.kammer} [Stadt], Mitgl.-Nr. …`}
              />
            </Field>
          )}
        </div>
      )}

      {/* Firmendaten */}
      <div className="space-y-3">
        <p className="text-xs text-slate-500 dark:text-slate-400">
          Firmenname <span className="font-medium">oder</span> Vor- und Nachname ist erforderlich – beides zusammen möglich.
        </p>
        <Field>
          <FieldLabel htmlFor="step-unternehmen-firmen-oder-taetigkeitsname">
            Firmen- oder Tätigkeitsname
          </FieldLabel>
          <Input id="step-unternehmen-firmen-oder-taetigkeitsname"
            {...register('firmenname')}
            placeholder="z.B. Maria Muster Webdesign"
          />
          {errors.firmenname && <FieldError>{errors.firmenname.message}</FieldError>}
        </Field>
        <div className="grid grid-cols-2 gap-4">
          <Field>
            <FieldLabel htmlFor="step-unternehmen-vorname">Vorname</FieldLabel>
            <Input id="step-unternehmen-vorname" {...register('vorname')} placeholder="Maria" />
            {errors.vorname && <FieldError>{errors.vorname.message}</FieldError>}
          </Field>
          <Field>
            <FieldLabel htmlFor="step-unternehmen-nachname">Nachname</FieldLabel>
            <Input id="step-unternehmen-nachname" {...register('nachname')} placeholder="Muster" />
            {errors.nachname && <FieldError>{errors.nachname.message}</FieldError>}
          </Field>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-4">
        <Field className="col-span-2">
          <FieldLabel htmlFor="step-unternehmen-strasse">
            Straße <span className="text-red-500">*</span>
          </FieldLabel>
          <Input id="step-unternehmen-strasse" {...register('strasse')} placeholder="Musterstraße" />
          {errors.strasse && <FieldError>{errors.strasse.message}</FieldError>}
        </Field>
        <Field>
          <FieldLabel htmlFor="step-unternehmen-nr">
            Nr. <span className="text-red-500">*</span>
          </FieldLabel>
          <Input id="step-unternehmen-nr" {...register('hausnummer')} placeholder="1a" />
          {errors.hausnummer && <FieldError>{errors.hausnummer.message}</FieldError>}
        </Field>
      </div>

      <div className="grid grid-cols-3 gap-4">
        <Field>
          <FieldLabel htmlFor="step-unternehmen-plz">
            PLZ <span className="text-red-500">*</span>
          </FieldLabel>
          <Input id="step-unternehmen-plz" {...register('plz')} placeholder="12345" />
          {errors.plz && <FieldError>{errors.plz.message}</FieldError>}
        </Field>
        <Field className="col-span-2">
          <FieldLabel htmlFor="step-unternehmen-ort">
            Ort <span className="text-red-500">*</span>
          </FieldLabel>
          <Input id="step-unternehmen-ort" {...register('ort')} placeholder="Berlin" />
          {errors.ort && <FieldError>{errors.ort.message}</FieldError>}
        </Field>
      </div>

      <div className="grid grid-cols-2 gap-4">
        <Field>
          <FieldLabel htmlFor="step-unternehmen-e-mail">E-Mail</FieldLabel>
          <Input id="step-unternehmen-e-mail" {...register('email')} type="email" placeholder="maria@beispiel.de" />
          {errors.email && <FieldError>{errors.email.message}</FieldError>}
        </Field>
        <Field>
          <FieldLabel htmlFor="step-unternehmen-telefon">Telefon</FieldLabel>
          <Input id="step-unternehmen-telefon" {...register('telefon')} placeholder="+49 30 12345678" />
        </Field>
      </div>

      <div className="grid grid-cols-2 gap-4">
        <Field>
          <FieldLabel htmlFor="step-unternehmen-steuernummer">
            Steuernummer
          </FieldLabel>
          <Input id="step-unternehmen-steuernummer" {...register('steuernummer')} placeholder="12/345/67890" />
          {errors.steuernummer
            ? <FieldError>{errors.steuernummer.message}</FieldError>
            : <FieldDescription>Noch nicht vom Finanzamt zugeteilt? Kannst du leer lassen und später unter Einstellungen ergänzen – wird erst für Rechnungen nach §14 UStG benötigt.</FieldDescription>
          }
        </Field>
        <Field>
          <FieldLabel htmlFor="step-unternehmen-finanzamt">Finanzamt</FieldLabel>
          <Input id="step-unternehmen-finanzamt" {...register('finanzamt')} placeholder="Finanzamt Berlin-Mitte" />
        </Field>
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
