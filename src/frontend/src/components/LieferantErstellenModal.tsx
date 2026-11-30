import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { createLieferant, type Lieferant } from '../api/client'
import { LandCombobox } from './LandCombobox'
import { Modal } from './Modal'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Field, FieldLabel, FieldError } from '@/components/ui/field'

const schema = z.object({
  firmenname: z.string().min(1, 'Firmenname erforderlich'),
  vorname: z.string().optional(),
  nachname: z.string().optional(),
  strasse: z.string().optional(),
  hausnummer: z.string().optional(),
  plz: z.string().optional(),
  ort: z.string().optional(),
  land: z.string().optional(),
  ust_idnr: z.string().optional(),
  email: z.string().email('Ungültige E-Mail').optional().or(z.literal('')),
  telefon: z.string().optional(),
  lieferantennummer: z.string().optional(),
  z_hd: z.string().optional(),
  notizen: z.string().optional(),
})

type FormValues = z.infer<typeof schema>

const EMPTY: FormValues = {
  firmenname: '', vorname: '', nachname: '', strasse: '', hausnummer: '',
  plz: '', ort: '', land: 'DE', ust_idnr: '', email: '', telefon: '',
  lieferantennummer: '', z_hd: '', notizen: '',
}

export type LieferantVorbelegung = Partial<FormValues>

interface Props {
  onSave: (neuLieferant: Lieferant) => void
  onClose: () => void
  /** Issue #438: z. B. aus dem PDF-Import erkannte Daten */
  initial?: LieferantVorbelegung
}

export function LieferantErstellenModal({ onSave, onClose, initial }: Props) {
  const qc = useQueryClient()
  const { register, handleSubmit, watch, setValue, formState: { errors } } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      ...EMPTY,
      ...Object.fromEntries(Object.entries(initial ?? {}).filter(([, v]) => v)),
    },
  })

  const mut = useMutation({
    mutationFn: (values: FormValues) => {
      const clean = Object.fromEntries(
        Object.entries(values).map(([k, v]) => [k, v === '' ? undefined : v])
      ) as Omit<Lieferant, 'id' | 'aktiv' | 'ust_idnr_validiert' | 'ust_idnr_validierung_datum'>
      return createLieferant({ ...clean, firmenname: values.firmenname, land: values.land ?? 'DE' })
    },
    onSuccess: (neu) => {
      qc.invalidateQueries({ queryKey: ['lieferanten'] })
      onSave(neu)
    },
  })

  return (
    <Modal
      title="Neuer Lieferant"
      onClose={onClose}
      panelClassName="bg-white dark:bg-slate-800 rounded-2xl shadow-2xl w-full max-w-lg p-6 max-h-[90vh] overflow-y-auto"
    >
      <form onSubmit={(e) => { e.preventDefault(); e.stopPropagation() }} className="space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <Field className="col-span-2">
            <FieldLabel htmlFor="lieferant-firmenname">Firmenname *</FieldLabel>
            <Input
              id="lieferant-firmenname"
              autoFocus
              type="text"
              {...register('firmenname')}
              aria-required={true}
              aria-describedby={errors.firmenname ? 'lieferant-firmenname-error' : undefined}
            />
            {errors.firmenname && <FieldError id="lieferant-firmenname-error">{errors.firmenname.message}</FieldError>}
          </Field>

          <Field>
            <FieldLabel htmlFor="lieferant-vorname">Vorname</FieldLabel>
            <Input id="lieferant-vorname" type="text" {...register('vorname')} />
          </Field>
          <Field>
            <FieldLabel htmlFor="lieferant-nachname">Nachname</FieldLabel>
            <Input id="lieferant-nachname" type="text" {...register('nachname')} />
          </Field>

          <div className="col-span-2">
            <label htmlFor="lieferant-strasse" className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Adresse</label>
            <div className="grid grid-cols-3 gap-2">
              <Input id="lieferant-strasse" type="text" {...register('strasse')} placeholder="Straße" className="col-span-2" />
              <Input id="lieferant-hausnummer" type="text" {...register('hausnummer')} placeholder="Nr." />
              <Input id="lieferant-plz" type="text" {...register('plz')} placeholder="PLZ" />
              <Input id="lieferant-ort" type="text" {...register('ort')} placeholder="Ort" className="col-span-2" />
              <div className="col-span-3">
                <LandCombobox value={watch('land') ?? ''} onChange={(code) => setValue('land', code)} />
              </div>
            </div>
          </div>

          <Field>
            <FieldLabel htmlFor="lieferant-email">E-Mail</FieldLabel>
            <Input id="lieferant-email" type="email" {...register('email')} aria-describedby={errors.email ? 'lieferant-email-error' : undefined} />
            {errors.email && <FieldError id="lieferant-email-error">{errors.email.message}</FieldError>}
          </Field>
          <Field>
            <FieldLabel htmlFor="lieferant-telefon">Telefon</FieldLabel>
            <Input id="lieferant-telefon" type="text" {...register('telefon')} />
          </Field>

          <Field>
            <FieldLabel htmlFor="lieferant-lieferantennummer">Lieferantennummer</FieldLabel>
            <Input id="lieferant-lieferantennummer" type="text" {...register('lieferantennummer')} placeholder="Wird automatisch vergeben" />
          </Field>
          <Field>
            <FieldLabel htmlFor="lieferant-ust-idnr">USt-IdNr.</FieldLabel>
            <Input id="lieferant-ust-idnr" type="text" {...register('ust_idnr')} />
          </Field>

          <Field className="col-span-2">
            <FieldLabel htmlFor="lieferant-z-hd">z.Hd. von</FieldLabel>
            <Input id="lieferant-z-hd" type="text" {...register('z_hd')} placeholder="z.B. Max Mustermann oder Buchhaltung" />
          </Field>

          <Field className="col-span-2">
            <FieldLabel htmlFor="lieferant-notizen">Notizen</FieldLabel>
            <Textarea id="lieferant-notizen" {...register('notizen')} rows={2} />
          </Field>
        </div>

        {mut.isError && (
          <p className="text-red-600 text-xs">{(mut.error as Error).message}</p>
        )}

        <div className="flex gap-3 pt-2">
          <button
            type="button"
            onClick={onClose}
            className="flex-1 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg py-2 text-sm hover:bg-slate-50 dark:hover:bg-slate-700"
          >
            Abbrechen
          </button>
          <button
            type="button"
            disabled={mut.isPending}
            onClick={() => handleSubmit(v => mut.mutate(v))()}
            className="flex-1 bg-blue-600 text-white rounded-lg py-2 text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
          >
            {mut.isPending ? 'Wird angelegt…' : 'Anlegen'}
          </button>
        </div>
      </form>
    </Modal>
  )
}
