import { useState, useEffect } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useForm, useWatch } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { getKontenAlle, createKonto, updateKonto, deleteKonto, getUnternehmen, getKontoDatevVorschlag, type Konto } from '../../api/client'
import { InfoTooltip } from '../../components/InfoTooltip'
import { validiereIban, ladeOpenIbanDaten, OPEN_IBAN_BANK_FALLBACK, OPEN_IBAN_BIC_FALLBACK, openIbanBankdatenFehlgeschlagen, OPEN_IBAN_LAND_TOOLTIP } from '../../utils/iban'
import { Input } from '@/components/ui/input'
import { SelectFeld } from '@/components/SelectFeld'
import { Field, FieldLabel, FieldDescription } from '@/components/ui/field'
import { PageContainer, PageHeader } from '@/components/page/page'
import { Button } from '@/components/button/components/button'
import { TitleCard } from '@/components/card/components/title-card'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { HugeiconsIcon } from '@hugeicons/react'
import { BankIcon, CreditCardIcon } from '@hugeicons/core-free-icons'

const KONTOARTEN: Record<Konto['kontoart'], { label: string; cls: string }> = {
  bank:                  { label: 'Bankkonto',             cls: 'bg-blue-100 text-blue-700 dark:bg-blue-900 dark:text-blue-300' },
  zahlungsdienstleister: { label: 'Zahlungsdienstleister', cls: 'bg-violet-100 text-violet-700 dark:bg-violet-900 dark:text-violet-300' },
}

const KONTOTYPEN: Record<Konto['kontotyp'], string> = {
  geschaeftlich: 'Geschäftlich',
  mischkonto:    'Mischkonto',
  privat:        'Privat',
}

const schema = z.discriminatedUnion('kontoart', [
  z.object({
    kontoart:          z.literal('bank'),
    name:              z.string().min(1, 'Name erforderlich'),
    anbieter:          z.string().min(1, 'Bank erforderlich'),
    iban: z
      .string()
      .min(1, 'IBAN erforderlich')
      .transform((v) => v.replace(/\s/g, '').toUpperCase())
      .superRefine((v, ctx) => {
        const fehler = validiereIban(v)
        if (fehler) ctx.addIssue({ code: 'custom', message: fehler })
      }),
    bic:               z.string().optional().or(z.literal('')),
    kennung:           z.string().optional(),
    kontotyp:          z.enum(['geschaeftlich', 'mischkonto', 'privat']),
    ist_standard:      z.boolean(),
    datev_kontonummer: z.string().optional().or(z.literal('')),
    kontoinhaber:      z.string().max(70, 'Höchstens 70 Zeichen (Grenze des QR-Codes)').optional().or(z.literal('')),
  }),
  z.object({
    kontoart:          z.literal('zahlungsdienstleister'),
    name:              z.string().min(1, 'Name erforderlich'),
    anbieter:          z.string().min(1, 'Anbieter erforderlich'),
    iban:              z.string().optional(),
    bic:               z.string().optional(),
    kennung:           z.string().min(1, 'Kennung erforderlich (z.B. E-Mail-Adresse)'),
    kontotyp:          z.enum(['geschaeftlich', 'mischkonto', 'privat']),
    ist_standard:      z.boolean(),
    datev_kontonummer: z.string().optional().or(z.literal('')),
    kontoinhaber:      z.string().optional().or(z.literal('')),
  }),
])
type FormValues = z.infer<typeof schema>

function defaultValues(konto: Konto | null): FormValues {
  if (konto) return {
    kontoart:          konto.kontoart,
    name:              konto.name,
    anbieter:          konto.anbieter,
    iban:              konto.iban ?? '',
    bic:               konto.bic ?? '',
    kennung:           konto.kennung ?? '',
    kontotyp:          konto.kontotyp,
    ist_standard:      konto.ist_standard,
    datev_kontonummer: konto.datev_kontonummer ?? '',
    kontoinhaber:      konto.kontoinhaber ?? '',
  }
  return {
    kontoart: 'bank', name: '', anbieter: '', iban: '', bic: '',
    kennung: '', kontotyp: 'geschaeftlich', ist_standard: false,
    datev_kontonummer: '', kontoinhaber: '',
  }
}

function defaultValuesWithIban(iban: string): FormValues {
  return { kontoart: 'bank', name: '', anbieter: '', iban, bic: '',
    kennung: '', kontotyp: 'geschaeftlich', ist_standard: false, datev_kontonummer: '', kontoinhaber: '' }
}

function formatIban(iban: string) {
  return iban.replace(/(.{4})/g, '$1 ').trim()
}

// ---------------------------------------------------------------------------
// Modal
// ---------------------------------------------------------------------------

function KontoModal({ konto, initialIban, onClose }: { konto: Konto | null; initialIban?: string; onClose: () => void }) {
  const qc = useQueryClient()
  const { register, handleSubmit, control, getValues, setValue, trigger, clearErrors, formState: { errors, dirtyFields } } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: konto ? defaultValues(konto) : initialIban ? defaultValuesWithIban(initialIban) : defaultValues(null),
  })
  const kontoart = useWatch({ control, name: 'kontoart' })
  // Neues Konto: nächste freie DATEV-Nummer vorausfüllen, solange nichts Eigenes eingetragen ist
  const { data: datevVorschlag } = useQuery({
    queryKey: ['konto-datev-vorschlag', kontoart],
    queryFn: () => getKontoDatevVorschlag(kontoart),
    enabled: !konto,
  })
  useEffect(() => {
    if (!konto && datevVorschlag?.kontonummer && !dirtyFields.datev_kontonummer) {
      setValue('datev_kontonummer', datevVorschlag.kontonummer)
    }
  }, [konto, datevVorschlag, dirtyFields.datev_kontonummer, setValue])
  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 10 })
  const standardInhaber = (unternehmen?.firmenname ?? '').trim()
    || [unternehmen?.vorname, unternehmen?.nachname].filter(Boolean).join(' ')
  const [bankFehler, setBankFehler] = useState<string | null>(null)
  const [bicFehler, setBicFehler] = useState<string | null>(null)

  const create = useMutation({
    mutationFn: createKonto,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['konten'] }); onClose() },
  })
  const update = useMutation({
    mutationFn: (data: FormValues) => updateKonto(konto!.id!, data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['konten'] }); onClose() },
  })

  const mutation = konto ? update : create
  const serverFehler = (mutation.error as any)?.message ?? null

  function onSubmit(data: FormValues) {
    const payload = {
      ...data,
      bic:               data.bic               || undefined,
      kennung:           data.kennung           || undefined,
      iban:              data.iban              || undefined,
      datev_kontonummer: data.datev_kontonummer || undefined,
      // Issue #604: leer mitsenden, damit „zurück auf Standard“ beim Bearbeiten wirkt
      kontoinhaber:      data.kontoart === 'bank' ? (data.kontoinhaber ?? '').trim() : undefined,
    }
    if (konto) update.mutate(payload as FormValues)
    else create.mutate(payload as FormValues)
  }

  async function handleOpenIbanLookup() {
    const iban = getValues('iban')?.replace(/\s/g, '').toUpperCase()
    if (!iban) return

    setBankFehler(null)
    setBicFehler(null)

    try {
      const data = await ladeOpenIbanDaten(iban)
      if (data.valid) {
        const bic = data.bankData?.bic ?? ''
        const name = data.bankData?.name ?? ''
        if (!bic || !name) {
          const msg = openIbanBankdatenFehlgeschlagen(iban)
          setBankFehler(msg)
          setBicFehler(msg)
        }
        if (bic) setValue('bic', bic, { shouldDirty: true, shouldValidate: true })
        if (name) setValue('anbieter', name, { shouldDirty: true, shouldValidate: true })
        return
      }
    } catch {
      // bewusst still: lokale Validierung bleibt maßgeblich
    }

    setBankFehler(OPEN_IBAN_BANK_FALLBACK)
    setBicFehler(OPEN_IBAN_BIC_FALLBACK)
  }
  const err = (msg?: string) => msg ? <p className="text-xs text-red-500 mt-0.5">{msg}</p> : null

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 px-4">
      <div className="w-full max-w-md bg-white dark:bg-slate-800 rounded-2xl shadow-2xl">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-700">
          <h2 className="text-lg font-bold text-slate-900 dark:text-slate-100">
            {konto ? 'Konto bearbeiten' : 'Neues Konto'}
          </h2>
          <Button aria-label="Schließen" variant="ghost" size="icon-sm" onClick={onClose}>✕</Button>
        </div>

        <form onSubmit={handleSubmit(onSubmit)} className="px-6 py-5 space-y-4">

          {/* Kontoart */}
          <div>
            <label id="konto-modal-kontoart" className="block text-xs text-slate-500 dark:text-slate-400 mb-1">Kontoart</label>
            <input type="hidden" {...register('kontoart')} />
            <ToggleGroup
              type="single"
              variant="outline"
              spacing={0}
              value={kontoart}
              onValueChange={(v) => { if (v) setValue('kontoart', v as Konto['kontoart'], { shouldDirty: true }) }}
              aria-labelledby="konto-modal-kontoart"
              className="w-full"
            >
              <ToggleGroupItem value="bank" className="flex-1">
                <HugeiconsIcon icon={BankIcon} />
                Bankkonto
              </ToggleGroupItem>
              <ToggleGroupItem value="zahlungsdienstleister" className="flex-1">
                <HugeiconsIcon icon={CreditCardIcon} />
                Zahlungsdienstleister
              </ToggleGroupItem>
            </ToggleGroup>
          </div>

          {/* Name */}
          <Field>
            <FieldLabel htmlFor="konto-modal-bezeichnung">Bezeichnung</FieldLabel>
            <Input id="konto-modal-bezeichnung" {...register('name')} placeholder="z.B. Geschäftskonto Sparkasse" />
            {err(errors.name?.message)}
          </Field>

          {/* Anbieter */}
          <Field>
            <FieldLabel htmlFor="konto-modal-feld">
              {kontoart === 'bank' ? 'Bank' : 'Anbieter'}
            </FieldLabel>
            <Input id="konto-modal-feld"
              {...register('anbieter')}
              placeholder={kontoart === 'bank' ? 'z.B. Sparkasse München' : 'z.B. PayPal, Stripe'}
            />
            {err(errors.anbieter?.message)}
          </Field>

          {/* Bankfelder */}
          {kontoart === 'bank' && (
            <>
              {/* Issue #604: Kontoinhaber für QR-Code und E-Rechnung – zwischen Bank und IBAN wie im Onlinebanking */}
              <Field>
                <FieldLabel htmlFor="konto-modal-kontoinhaber-optional">
                  Kontoinhaber (optional)
                  <InfoTooltip text="So, wie der Name bei deiner Bank hinterlegt ist. Banken prüfen vor einer Überweisung, ob der Empfängername zum Konto passt. Ist dieses Konto die IBAN auf deinen Rechnungen, steht der Name im Überweisungs-QR-Code, im Zahlungsblock und in der E-Rechnung. Leer lassen: Firmenname bzw. dein Vor- und Nachname aus den Stammdaten." />
                </FieldLabel>
                <Input id="konto-modal-kontoinhaber-optional"
                  {...register('kontoinhaber')}
                  placeholder={standardInhaber ? `Standard: ${standardInhaber}` : 'z.B. Max Mustermann'}
                  maxLength={70}
                />
                {err((errors as any).kontoinhaber?.message)}
                <FieldDescription>
                  Nur nötig, wenn das Konto nicht auf deinen Firmennamen läuft, z. B. als Einzelunternehmer mit Konto auf deinen eigenen Namen.
                </FieldDescription>
              </Field>
              <div className="flex gap-3">
                <Field className="flex-1">
                  <FieldLabel htmlFor="konto-modal-iban">IBAN</FieldLabel>
                  <Input id="konto-modal-iban"
                    {...register('iban', {
                      onChange: (e) => {
                        const el = e.target
                        const ns = el.value.slice(0, el.selectionStart ?? el.value.length).replace(/\s/g, '').length
                        const raw = el.value.replace(/\s/g, '').toUpperCase()
                        const formatted = raw.replace(/(.{4})/g, '$1 ').trimEnd()
                        setValue('iban', formatted)
                        if (raw.length > 0) {
                          trigger('iban')
                        } else {
                          clearErrors('iban')
                        }
                        setBankFehler(null)
                        setBicFehler(null)
                        setTimeout(() => {
                          let p = 0, c = 0
                          for (let i = 0; i <= formatted.length; i++) {
                            if (c === ns) { p = i; break }
                            if (formatted[i] !== ' ') c++
                          }
                          el.setSelectionRange(p, p)
                        }, 0)
                      },
                    })}
                    placeholder="DE89 3704 0044 ..."
                  />
                  {err((errors as any).iban?.message)}
                  {bankFehler && <FieldDescription>{bankFehler}{bankFehler.startsWith('Für IBANs') && <InfoTooltip text={OPEN_IBAN_LAND_TOOLTIP} />}</FieldDescription>}
                </Field>
            <Field className="w-36">
                  <FieldLabel htmlFor="konto-modal-bic-optional">BIC (optional)</FieldLabel>
              <Input id="konto-modal-bic-optional" {...register('bic')} placeholder="COBADEFF" />
              {bicFehler && <FieldDescription>{bicFehler}{bicFehler.startsWith('Für IBANs') && <InfoTooltip text={OPEN_IBAN_LAND_TOOLTIP} />}</FieldDescription>}
            </Field>
          </div>
              <Button variant="outline" size="lg"
                type="button"
                onClick={handleOpenIbanLookup}
                className="w-full"
              >
                <span>↗</span>
                <span>Bankname und BIC aus IBAN per Web</span>
              </Button>
              <p className="text-xs text-slate-400 dark:text-slate-500 text-center">Sendet deine IBAN an openiban.com (Fremdanbieter) zur Abfrage</p>
            </>
          )}

          {/* Kennung für Zahlungsdienstleister */}
          {kontoart === 'zahlungsdienstleister' && (
            <Field>
              <FieldLabel htmlFor="konto-modal-kennung-e-mail-account">
                Kennung (E-Mail, Account-ID o.ä.)
              </FieldLabel>
              <Input id="konto-modal-kennung-e-mail-account" {...register('kennung')} placeholder="z.B. meine@email.de" />
              {err((errors as any).kennung?.message)}
            </Field>
          )}

          {/* Kontotyp */}
          <Field>
            <FieldLabel htmlFor="konto-modal-verwendung">Verwendung</FieldLabel>
            <SelectFeld id="konto-modal-verwendung" {...register('kontotyp')} className="w-full">
              <option value="geschaeftlich">Geschäftlich</option>
              <option value="mischkonto">Mischkonto (privat &amp; geschäftlich)</option>
              <option value="privat">Privat (nicht für Bank-Import verfügbar)</option>
            </SelectFeld>
          </Field>

          {/* DATEV-Kontonummer */}
          <Field>
            <FieldLabel htmlFor="konto-datev">
              DATEV-Kontonummer
            </FieldLabel>
            <Input
              id="konto-datev"
              {...register('datev_kontonummer')}
              placeholder="z.B. 1200"
              maxLength={8}
              aria-describedby="konto-datev-hilfe"
            />
            <FieldDescription id="konto-datev-hilfe">
              Unter dieser Nummer erscheint das Konto im DATEV-Export für dein Steuerbüro. Neue Konten bekommen
              automatisch die nächste freie Nummer. Nennt dir dein Steuerbüro eine andere, trag sie hier ein.
              Ohne Steuerbüro kannst du sie so lassen.
            </FieldDescription>
          </Field>

          <label className="flex items-center gap-2 cursor-pointer text-sm text-slate-700 dark:text-slate-300">
            <input type="checkbox" {...register('ist_standard')} className="h-4 w-4 rounded border-slate-300 dark:border-slate-600 accent-blue-600" />
            Als Standard-Konto verwenden
          </label>

          {serverFehler && <p className="text-sm text-red-600 dark:text-red-400">{serverFehler}</p>}

          <div className="flex justify-end gap-3 pt-2">
            <Button variant="ghost" size="lg" type="button" onClick={onClose}>
              Abbrechen
            </Button>
            <Button size="lg" type="submit" disabled={mutation.isPending}>
              {mutation.isPending ? 'Speichert…' : 'Speichern'}
            </Button>
          </div>
        </form>
      </div>
    </div>
  )
}

/** Bestehender Zahlungsdienstleister ohne DATEV-Nummer: der Export bucht ihn sonst auf den
 *  globalen PayPal-Standard - in SKR04 ist das 1460, das Konto für Geldtransit. Ein Klick
 *  übernimmt die nächste freie Nummer, niemand muss den Kontenrahmen kennen. */
function DatevNummerVorschlag({ konto }: { konto: Konto }) {
  const qc = useQueryClient()
  const { data } = useQuery({
    queryKey: ['konto-datev-vorschlag', konto.kontoart, konto.id],
    queryFn: () => getKontoDatevVorschlag(konto.kontoart, konto.id),
  })
  const uebernehmen = useMutation({
    mutationFn: (nummer: string) => updateKonto(konto.id!, { datev_kontonummer: nummer }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['konten'] })
      qc.invalidateQueries({ queryKey: ['konto-datev-vorschlag'] })
    },
  })
  if (!data?.kontonummer) return null
  return (
    <div role="status" className="mt-2 text-xs bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 text-amber-900 dark:text-amber-100 rounded-lg px-3 py-2">
      <p>
        Dieses Konto hat noch keine eigene DATEV-Nummer. Im DATEV-Export landen die Umsätze dann
        womöglich auf dem Konto für Geldtransit ({data.geldtransit}), wo sie sich mit Umbuchungen vermischen.
        Vorschlag: <strong>{data.kontonummer}</strong>.
      </p>
      <Button size="sm"
        type="button"
        onClick={() => uebernehmen.mutate(data.kontonummer!)}
        disabled={uebernehmen.isPending}
        className="mt-1.5"
      >
        {data.kontonummer} übernehmen
      </Button>
    </div>
  )
}

// ---------------------------------------------------------------------------
// KontenPage
// ---------------------------------------------------------------------------

export function KontenPage() {
  const qc = useQueryClient()
  const [modal, setModal] = useState<'neu' | Konto | null>(null)
  const [initialIban, setInitialIban] = useState<string | undefined>()
  const [zuLoeschen, setZuLoeschen] = useState<Konto | null>(null)
  const [loeschFehler, setLoeschFehler] = useState<string | null>(null)
  const [searchParams] = useSearchParams()

  useEffect(() => {
    const iban = searchParams.get('iban')
    if (iban) { setInitialIban(iban); setModal('neu') }
  }, [])

  const { data: konten = [], isLoading } = useQuery({
    queryKey: ['konten'],
    queryFn: getKontenAlle,
  })

  const toggleAktiv = useMutation({
    mutationFn: (k: Konto) => updateKonto(k.id!, { aktiv: !k.aktiv }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['konten'] }),
  })

  const loeschen = useMutation({
    mutationFn: (id: number) => deleteKonto(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['konten'] })
      setZuLoeschen(null)
      setLoeschFehler(null)
    },
    onError: (e: any) => setLoeschFehler(e?.message ?? 'Löschen fehlgeschlagen'),
  })

  return (
    <PageContainer>
      <PageHeader
        title="Bankkonten"
        description="Bankkonten und Zahlungsdienstleister für den Bank-Import"
        actions={
          <Button size="lg"
            onClick={() => setModal('neu')}
          >
            + Neues Konto
          </Button>
        }
      />

      {isLoading && <p className="text-slate-400 text-sm">Lade…</p>}

      {!isLoading && konten.length === 0 && (
        <div className="text-center py-16 text-slate-400 dark:text-slate-500">
          <p className="text-4xl mb-3">🏦</p>
          <p className="font-medium">Noch keine Konten hinterlegt</p>
          <p className="text-xs mt-1 opacity-70">
            Füge dein Geschäftskonto oder einen Zahlungsdienstleister hinzu.
          </p>
        </div>
      )}

      <div className="space-y-3">
        {konten.map(k => (
          <TitleCard
            key={k.id}
            heading={k.name}
            className={`transition-opacity ${k.aktiv ? '' : 'opacity-50'}`}
            action={
              <div className="flex items-center gap-1">
                <Button variant="ghost"
                  onClick={() => setModal(k)}
                  title="Bearbeiten"
                >✏️</Button>
                <Button variant="ghost"
                  onClick={() => toggleAktiv.mutate(k)}
                  title={k.aktiv ? 'Deaktivieren' : 'Aktivieren'}
                >{k.aktiv ? '🔒' : '🔓'}</Button>
                <Button variant="ghost"
                  onClick={() => { setZuLoeschen(k); setLoeschFehler(null) }}
                  title="Löschen"
                >🗑️</Button>
              </div>
            }
          >
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                {k.ist_standard && (
                  <span className="text-xs bg-emerald-100 text-emerald-700 dark:bg-emerald-900 dark:text-emerald-300 px-2 py-0.5 rounded-full font-medium">
                    Standard
                  </span>
                )}
                <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${KONTOARTEN[k.kontoart].cls}`}>
                  {KONTOARTEN[k.kontoart].label}
                </span>
                <span className="text-xs text-slate-400 dark:text-slate-500">
                  {KONTOTYPEN[k.kontotyp]}
                </span>
                {!k.aktiv && (
                  <span className="text-xs bg-slate-100 text-slate-500 dark:bg-slate-700 dark:text-slate-400 px-2 py-0.5 rounded-full">
                    Inaktiv
                  </span>
                )}
              </div>
              <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">{k.anbieter}</p>
              {k.iban && (
                <p className="font-mono text-sm text-slate-700 dark:text-slate-300 mt-1">{formatIban(k.iban)}</p>
              )}
              {k.bic && <p className="text-xs text-slate-400 dark:text-slate-500 mt-0.5">BIC: {k.bic}</p>}
              {k.kennung && (
                <p className="text-sm text-slate-600 dark:text-slate-400 mt-1 font-mono">{k.kennung}</p>
              )}
              {k.datev_kontonummer && (
                <p className="text-xs text-slate-400 dark:text-slate-500 mt-0.5">DATEV-Konto: {k.datev_kontonummer}</p>
              )}
              {!k.datev_kontonummer && k.aktiv && k.kontoart === 'zahlungsdienstleister' && <DatevNummerVorschlag konto={k} />}
            </div>
          </TitleCard>
        ))}
      </div>

      {/* Neu / Bearbeiten Modal */}
      {modal !== null && (
        <KontoModal
          konto={modal === 'neu' ? null : modal}
          initialIban={modal === 'neu' ? initialIban : undefined}
          onClose={() => { setModal(null); setInitialIban(undefined) }}
        />
      )}

      {/* Löschen-Bestätigung */}
      {zuLoeschen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 px-4">
          <div className="w-full max-w-sm bg-white dark:bg-slate-800 rounded-2xl shadow-2xl p-6">
            <h3 className="text-lg font-bold text-slate-900 dark:text-slate-100 mb-2">Konto löschen?</h3>
            <p className="text-sm text-slate-600 dark:text-slate-400 mb-1">
              <strong>{zuLoeschen.name}</strong> wird unwiderruflich gelöscht.
            </p>
            <p className="text-xs text-slate-400 dark:text-slate-500 mb-4">
              Konten mit verknüpften Transaktionen können nicht gelöscht werden – deaktiviere sie stattdessen.
            </p>
            {loeschFehler && <p className="text-sm text-red-600 dark:text-red-400 mb-3">{loeschFehler}</p>}
            <div className="flex justify-end gap-3">
              <Button variant="ghost" size="lg" onClick={() => setZuLoeschen(null)}>
                Abbrechen
              </Button>
              <Button variant="destructive" size="lg"
                onClick={() => loeschen.mutate(zuLoeschen.id!)}
                disabled={loeschen.isPending}
              >{loeschen.isPending ? 'Löscht…' : 'Löschen'}</Button>
            </div>
          </div>
        </div>
      )}
    </PageContainer>
  )
}
