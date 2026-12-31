import { useEffect, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useForm, useWatch } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { createKonto, updateKonto, getUnternehmen, getKontenAlle, getKontoDatevVorschlag, type Konto } from '../api/client'
import { DatevDoppeltHinweis } from './DatevDoppeltHinweis'
import { datevDoppeltFuerKonto, datevGlobaleNummern } from '../utils/datevNummern'
import { InfoTooltip } from './InfoTooltip'
import { DateInput } from './DateInput'
import { validiereIban, ladeOpenIbanDaten, OPEN_IBAN_BANK_FALLBACK, OPEN_IBAN_BIC_FALLBACK, openIbanBankdatenFehlgeschlagen, OPEN_IBAN_LAND_TOOLTIP } from '../utils/iban'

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
  // Issue #647: Kassensystem (z. B. helloCash) als eigene Kasse neben der Barkasse
  z.object({
    kontoart:          z.literal('kasse'),
    name:              z.string().min(1, 'Name erforderlich'),
    anbieter:          z.string().min(1, 'Kassensystem erforderlich'),
    iban:              z.string().optional(),
    bic:               z.string().optional(),
    kennung:           z.string().optional(),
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

function defaultValuesWithKennung(kennung: string, name: string): FormValues {
  return { kontoart: 'zahlungsdienstleister', name, anbieter: '', iban: '', bic: '',
    kennung, kontotyp: 'geschaeftlich', ist_standard: false, datev_kontonummer: '', kontoinhaber: '' }
}

interface KontoModalProps {
  konto: Konto | null
  initialIban?: string
  initialKennung?: string
  initialName?: string
  /** Ebene über dem aufrufenden Dialog, z. B. 'z-[60]' im Bank-Import. */
  zIndex?: string
  /** Wird nach dem Anlegen mit dem neuen Konto aufgerufen, bevor der Dialog schließt. */
  onGespeichert?: (konto: Konto) => void
  onClose: () => void
}

export function KontoModal({ konto, initialIban, initialKennung, initialName, zIndex = 'z-50', onGespeichert, onClose }: KontoModalProps) {
  const qc = useQueryClient()
  const { register, handleSubmit, control, getValues, setValue, trigger, clearErrors, formState: { errors, dirtyFields } } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: konto
      ? defaultValues(konto)
      : initialIban
        ? defaultValuesWithIban(initialIban)
        : initialKennung
          ? defaultValuesWithKennung(initialKennung, initialName ?? '')
          : defaultValues(null),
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
  // Issue #647: Kontoart „Kasse“ nur mit helloCash-Anbindung (oder beim Bearbeiten einer Kasse)
  const kontoarten = (unternehmen?.hellocash_aktiv || konto?.kontoart === 'kasse')
    ? (['bank', 'zahlungsdienstleister', 'kasse'] as const)
    : (['bank', 'zahlungsdienstleister'] as const)
  const standardInhaber = (unternehmen?.firmenname ?? '').trim()
    || [unternehmen?.vorname, unternehmen?.nachname].filter(Boolean).join(' ')
  // Issue #670: Anfangsbestand (außerhalb des zod-Schemas, nur mit eingeschalteten Kontoständen)
  const { data: alleKonten = [] } = useQuery({ queryKey: ['konten'], queryFn: getKontenAlle })
  const datevNummer = useWatch({ control, name: 'datev_kontonummer' })
  const kontostaendeAktiv = !!unternehmen?.kontostaende_aktiv
  const [abBetrag, setAbBetrag] = useState(konto?.anfangsbestand != null ? String(konto.anfangsbestand).replace('.', ',') : '')
  const [abDatum, setAbDatum] = useState(konto?.anfangsbestand_datum ?? '')
  const [abFehler, setAbFehler] = useState<string | null>(null)
  const [bankFehler, setBankFehler] = useState<string | null>(null)
  const [bicFehler, setBicFehler] = useState<string | null>(null)

  const create = useMutation({
    mutationFn: createKonto,
    onSuccess: (neu) => { qc.invalidateQueries({ queryKey: ['konten'] }); onGespeichert?.(neu); onClose() },
  })
  const update = useMutation({
    mutationFn: (data: FormValues) => updateKonto(konto!.id!, data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['konten'] }); onClose() },
  })

  const mutation = konto ? update : create
  const serverFehler = (mutation.error as any)?.message ?? null

  // Seite dahinter darf nicht mitscrollen, solange das Fenster offen ist
  useEffect(() => {
    const vorher = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = vorher }
  }, [])

  function onSubmit(data: FormValues) {
    const kennung = (data.kennung ?? '').trim()
    // Issue #670: Anfangsbestand nur mit Schalter; beide leer = entfernen, sonst beide Pflicht
    let anfang: { anfangsbestand?: string | null; anfangsbestand_datum?: string | null } = {}
    if (kontostaendeAktiv) {
      const betrag = abBetrag.trim().replace(/\./g, '').replace(',', '.')
      if (!betrag && !abDatum) anfang = konto ? { anfangsbestand: null, anfangsbestand_datum: null } : {}
      else if (!betrag || !abDatum || isNaN(Number(betrag))) {
        setAbFehler('Bitte Stichtag und Betrag gemeinsam angeben.')
        return
      } else anfang = { anfangsbestand: Number(betrag).toFixed(2), anfangsbestand_datum: abDatum }
    }
    setAbFehler(null)
    const payload = {
      ...anfang,
      ...data,
      bic:               data.bic               || undefined,
      // Beim Bearbeiten leer mitsenden, damit sich die Kennung auch löschen lässt;
      // beim Anlegen bleibt ein leeres Feld weg (Bankkonten brauchen keine Kennung).
      kennung:           konto ? kennung : (kennung || undefined),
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

  const inp = 'w-full border border-slate-300 dark:border-slate-600 dark:bg-slate-700 dark:text-slate-100 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500'
  const err = (msg?: string) => msg ? <p className="text-xs text-red-500 mt-0.5">{msg}</p> : null

  return (
    <div className={`fixed inset-0 ${zIndex} overflow-y-auto overscroll-contain bg-black/50`}>
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="w-full max-w-md max-h-[90vh] flex flex-col bg-white dark:bg-slate-800 rounded-2xl shadow-2xl">
          <div className="shrink-0 flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-700">
            <h2 className="text-lg font-bold text-slate-900 dark:text-slate-100">
              {konto ? 'Konto bearbeiten' : 'Neues Konto'}
            </h2>
            <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 text-xl p-1">✕</button>
          </div>
          <form onSubmit={handleSubmit(onSubmit)} className="flex min-h-0 flex-1 flex-col">
            <div className="flex-1 overflow-y-auto overscroll-contain px-6 py-5 space-y-4">

          {/* Kontoart */}
          <div>
            <label className="block text-xs text-slate-500 dark:text-slate-400 mb-1">Kontoart</label>
            <div className="flex gap-2">
              {kontoarten.map(art => (
                <label key={art} className="flex-1 cursor-pointer">
                  <input type="radio" value={art} {...register('kontoart')} className="sr-only" />
                  <span className={`block text-center text-sm py-2 rounded-lg border transition-colors ${
                    kontoart === art
                      ? 'bg-blue-600 text-white border-blue-600'
                      : 'border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700'
                  }`}>
                    {art === 'bank' ? '🏦 Bankkonto' : art === 'kasse' ? '🧾 Kasse' : '💳 Zahlungsdienstleister'}
                  </span>
                </label>
              ))}
            </div>
          </div>

          {/* Name */}
          <div>
            <label className="block text-xs text-slate-500 dark:text-slate-400 mb-0.5">Bezeichnung</label>
            <input {...register('name')} placeholder="z.B. Geschäftskonto Sparkasse" className={inp} />
            {err(errors.name?.message)}
          </div>

          {/* Anbieter */}
          <div>
            <label className="block text-xs text-slate-500 dark:text-slate-400 mb-0.5">
              {kontoart === 'bank' ? 'Bank' : kontoart === 'kasse' ? 'Kassensystem' : 'Anbieter'}
            </label>
            <input
              {...register('anbieter')}
              placeholder={kontoart === 'bank' ? 'z.B. Sparkasse München' : kontoart === 'kasse' ? 'z.B. helloCash' : 'z.B. PayPal, Stripe'}
              className={inp}
            />
            {err(errors.anbieter?.message)}
          </div>

          {/* Bankfelder */}
          {kontoart === 'bank' && (
            <>
              {/* Issue #604: Kontoinhaber für QR-Code und E-Rechnung – zwischen Bank und IBAN wie im Onlinebanking */}
              <div>
                <label className="flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400 mb-0.5">
                  Kontoinhaber (optional)
                  <InfoTooltip text="So, wie der Name bei deiner Bank hinterlegt ist. Banken prüfen vor einer Überweisung, ob der Empfängername zum Konto passt. Ist dieses Konto die IBAN auf deinen Rechnungen, steht der Name im Überweisungs-QR-Code, im Zahlungsblock und in der E-Rechnung. Leer lassen: Firmenname bzw. dein Vor- und Nachname aus den Stammdaten." />
                </label>
                <input
                  {...register('kontoinhaber')}
                  placeholder={standardInhaber ? `Standard: ${standardInhaber}` : 'z.B. Max Mustermann'}
                  maxLength={70}
                  className={inp}
                />
                {err((errors as any).kontoinhaber?.message)}
                <p className="text-[10px] text-slate-400 dark:text-slate-500 mt-0.5">
                  Nur nötig, wenn das Konto nicht auf deinen Firmennamen läuft, z. B. als Einzelunternehmer mit Konto auf deinen eigenen Namen.
                </p>
              </div>
              <div className="flex gap-3">
                <div className="flex-1">
                  <label className="block text-xs text-slate-500 dark:text-slate-400 mb-0.5">IBAN</label>
                  <input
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
                    className={inp}
                  />
                  {err((errors as any).iban?.message)}
                  {bankFehler && <p className="mt-1 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400 inline-flex items-center gap-1">{bankFehler}{bankFehler.startsWith('Für IBANs') && <InfoTooltip text={OPEN_IBAN_LAND_TOOLTIP} />}</p>}
                </div>
            <div className="w-36">
                  <label className="block text-xs text-slate-500 dark:text-slate-400 mb-0.5">BIC (optional)</label>
              <input {...register('bic')} placeholder="COBADEFF" className={inp} />
              {bicFehler && <p className="mt-1 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400 inline-flex items-center gap-1">{bicFehler}{bicFehler.startsWith('Für IBANs') && <InfoTooltip text={OPEN_IBAN_LAND_TOOLTIP} />}</p>}
            </div>
          </div>
              <button
                type="button"
                onClick={handleOpenIbanLookup}
                className="w-full inline-flex items-center justify-center gap-2 rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm font-medium text-blue-700 hover:bg-blue-100 dark:border-blue-900 dark:bg-blue-950 dark:text-blue-300 dark:hover:bg-blue-900"
              >
                <span>↗</span>
                <span>Bankname und BIC aus IBAN per Web</span>
              </button>
              <p className="text-xs text-slate-400 dark:text-slate-500 text-center">Sendet deine IBAN an openiban.com (Fremdanbieter) zur Abfrage</p>
            </>
          )}

          {/* Kennung: bei Zahlungsdienstleistern Pflicht. Bei Bankkonten nur sichtbar, wenn schon
              eine hinterlegt ist (z. B. Konto-ID aus einem Finanzguru-Import, PR #637) – das normale
              Bankkonto-Formular bleibt so unverändert. */}
          {kontoart !== 'kasse' && (kontoart !== 'bank' || !!konto?.kennung || !!initialKennung) && (
          <div>
            <label className="flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400 mb-0.5">
              {kontoart === 'bank' ? 'Kennung / Konto-ID (optional)' : 'Kennung (E-Mail, Account-ID o.ä.)'}
              <InfoTooltip text="Mehrere Kennungen mit Komma trennen. Der Bank-Import erkennt das Konto darüber, wenn die Datei statt der IBAN eine E-Mail-Adresse oder Konto-ID enthält." />
            </label>
            <input {...register('kennung')} placeholder="z.B. meine@email.de" className={inp} />
            {err((errors as any).kennung?.message)}
          </div>
          )}

          {/* Kontotyp – eine Kasse ist immer geschäftlich */}
          {kontoart !== 'kasse' && (
          <div>
            <label className="block text-xs text-slate-500 dark:text-slate-400 mb-0.5">Verwendung</label>
            <select {...register('kontotyp')} className={inp}>
              <option value="geschaeftlich">Geschäftlich</option>
              <option value="mischkonto">Mischkonto (privat &amp; geschäftlich)</option>
              <option value="privat">Privat (nicht für Bank-Import verfügbar)</option>
            </select>
          </div>
          )}

          {/* DATEV-Kontonummer */}
          <div>
            <label htmlFor="konto-datev" className="block text-xs text-slate-500 dark:text-slate-400 mb-0.5">
              DATEV-Kontonummer
            </label>
            <input
              id="konto-datev"
              {...register('datev_kontonummer')}
              placeholder="z.B. 1200"
              maxLength={8}
              aria-describedby="konto-datev-hilfe"
              className={inp}
            />
            <DatevDoppeltHinweis nummer={datevNummer}
              andere={unternehmen ? datevDoppeltFuerKonto(datevNummer, kontoart, konto?.id, alleKonten, datevGlobaleNummern(unternehmen)) : []} />
            <p id="konto-datev-hilfe" className="text-[10px] text-slate-400 dark:text-slate-500 mt-0.5">
              Unter dieser Nummer erscheint das Konto im DATEV-Export für dein Steuerbüro. Neue Konten bekommen
              automatisch die nächste freie Nummer. Nennt dir dein Steuerbüro eine andere, trag sie hier ein.
              Ohne Steuerbüro kannst du sie so lassen.
            </p>
          </div>

          {/* Issue #670: Anfangsbestand, nur mit eingeschalteten Kontoständen */}
          {kontostaendeAktiv && (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <span className="block text-xs text-slate-500 dark:text-slate-400 mb-0.5">Stichtag</span>
                <DateInput value={abDatum} onChange={setAbDatum} className={inp} />
              </div>
              <div>
                <label htmlFor="konto-anfangsbestand" className="block text-xs text-slate-500 dark:text-slate-400 mb-0.5">
                  Anfangsbestand (€)
                </label>
                <input
                  id="konto-anfangsbestand"
                  type="text"
                  inputMode="decimal"
                  value={abBetrag}
                  onChange={e => setAbBetrag(e.target.value)}
                  placeholder="z. B. 1.234,56"
                  aria-describedby="konto-anfangsbestand-hilfe"
                  className={`${inp} text-right`}
                />
              </div>
              <p id="konto-anfangsbestand-hilfe" className="col-span-2 text-[10px] text-slate-400 dark:text-slate-500 -mt-2">
                Stand zu Beginn des Stichtags, also der Endstand des Vortags laut Kontoauszug. Buchungen vor dem
                Stichtag zählen nicht in den Kontostand. Beide Felder leer = kein Anfangsbestand.
              </p>
              {abFehler && <p className="col-span-2 text-xs text-red-600 dark:text-red-400">{abFehler}</p>}
            </div>
          )}

          <label className="flex items-center gap-2 cursor-pointer text-sm text-slate-700 dark:text-slate-300">
            <input type="checkbox" {...register('ist_standard')} className="h-4 w-4 rounded border-slate-300 dark:border-slate-600 accent-blue-600" />
            Als Standard-Konto verwenden
          </label>

          {serverFehler && <p className="text-sm text-red-600 dark:text-red-400">{serverFehler}</p>}
            </div>

            <div className="shrink-0 flex justify-end gap-3 border-t border-slate-200 dark:border-slate-700 px-6 py-4">
              <button type="button" onClick={onClose} className="px-4 py-2 text-sm text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700 rounded-lg transition-colors">
                Abbrechen
              </button>
              <button type="submit" disabled={mutation.isPending} className="px-5 py-2 text-sm font-medium bg-blue-600 hover:bg-blue-700 disabled:bg-blue-300 text-white rounded-lg transition-colors">
                {mutation.isPending ? 'Speichert…' : 'Speichern'}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  )
}
