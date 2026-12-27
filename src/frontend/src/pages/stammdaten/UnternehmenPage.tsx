import { useState, useRef, useEffect } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useSearchParams, Link } from 'react-router-dom'
import {
  getUnternehmen, updateUnternehmen, uploadLogo, deleteLogo, getLogoUrl, sendeTestMail, postfachTesten, getProfile, isTauri,
  getKontenAlle, helloCashTesten, STEUERBEFREIUNGEN_4, type Unternehmen, type HelloCashTestErgebnis,
  helloCashZbonAbgleich, HELLOCASH_ZBON_KEY, type HelloCashZbonAbgleich,
  mollieTesten, mollieAbgleich, MOLLIE_KEY, type MollieAbgleich, sumupTesten, sumupAbgleich, SUMUP_KEY,
  uploadSignaturBild, getSignaturBildUrl, getMahnwesenEinstellungen,
} from '../../api/client'
import { InfoTooltip } from '../../components/InfoTooltip'
import { AdressvorschlaegeDatenschutzDialog } from '../../components/AdressvorschlaegeDatenschutzDialog'
import { KontostaendeEinrichtenDialog } from '../../components/KontostaendeEinrichtenDialog'
import { HelloCashUebernahmeDialog } from '../../components/HelloCashUebernahmeDialog'
import { ZbonErgebnis, MollieErgebnis } from '../../components/HelloCashZbonErgebnis'
import { GespeichertesPasswort } from '../../components/GespeichertesPasswort'
import { passwortPlatzhalter } from '../../utils/passwortPlatzhalter'
import { DateInput } from '../../components/DateInput'
import { KONTORAHMEN_LS_KEY, type KontorahmenModus } from '../../utils/kontorahmen'
import { LandCombobox } from '../../components/LandCombobox'
import { useMxAuto } from '../../hooks/useAnsicht'
import { validiereIban, ladeOpenIbanDaten, OPEN_IBAN_BANK_FALLBACK, OPEN_IBAN_BIC_FALLBACK, openIbanBankdatenFehlgeschlagen, OPEN_IBAN_LAND_TOOLTIP } from '../../utils/iban'
import MarkdownTextfeld from '../../components/MarkdownTextfeld'
import { BrancheFelderSektion } from './BrancheFelderSektion'
import { ANGEBOT_ERINNERUNG_DEFAULT } from '../../utils/angebotErinnerung'

// ---------------------------------------------------------------------------
// Hilfskomponenten
// ---------------------------------------------------------------------------

function Field({ label, children }: { label: React.ReactNode; children: React.ReactNode }) {
  return (
    <div>
      <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">{label}</label>
      {children}
    </div>
  )
}

const inputCls = "w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100 dark:placeholder-slate-400"
const selectCls = `${inputCls} bg-white dark:bg-slate-700`

// Entspricht dem Standardsatz in utils/pdf_rechnung.py (BIC-Teil entfällt dort, wenn keine BIC hinterlegt ist)
// Issue #440 – identisch mit ANREDE_STANDARD/ANREDE_FALLBACK_STANDARD in utils/pdf_rechnung_base.py
const ANREDE_STANDARD = 'Hallo {vorname} {nachname},'
const ANREDE_FALLBACK_STANDARD = 'Hallo,'
const ZAHLUNGSHINWEIS_STANDARD ="Bitte überweisen Sie {betrag} bis {faellig_am} unter Angabe der Rechnungsnummer {rechnungsnummer} auf IBAN {iban}  ·  BIC {bic}."

// ---------------------------------------------------------------------------
// Tab-Navigation
// ---------------------------------------------------------------------------

type TabId = 'firma' | 'steuer' | 'rechnungen' | 'pos' | 'artikel' | 'felder' | 'email' | 'unterschrift'

const TABS: { id: TabId; label: string }[] = [
  { id: 'firma',        label: 'Firma' },
  { id: 'steuer',       label: 'Steuer & Recht' },
  { id: 'rechnungen',   label: 'Funktionen' },
  { id: 'pos',          label: 'POS' },   // Kassensystem (helloCash), Mollie, SumUp
  { id: 'artikel',      label: 'Artikel' },
  { id: 'felder',       label: 'Branche & Felder' },  // Migration 222
  { id: 'email',        label: 'E-Mail' },
  { id: 'unterschrift', label: 'Unterschrift' },
]

function TabNav({ active, onChange }: { active: TabId; onChange: (t: TabId) => void }) {
  return (
    // Issue #699: umbrechen statt overflow-x-auto - ein eigener Scrollbereich innerhalb der
    // scrollenden Seite ließ WebKitGTK (Linux) die ganze Seite bei jedem Scrollschritt neu zeichnen
    <div className="flex flex-wrap gap-0 border-b border-slate-200 dark:border-slate-700">
      {TABS.map(t => (
        <button
          key={t.id}
          type="button"
          onClick={() => onChange(t.id)}
          className={`px-5 py-3 text-sm font-medium border-b-2 whitespace-nowrap transition-colors ${
            active === t.id
              ? 'border-blue-600 text-blue-600 dark:text-blue-400'
              : 'border-transparent text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200'
          }`}
        >
          {t.label}
        </button>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Logo-Sektion
// ---------------------------------------------------------------------------

function LogoSektion({
  logoVorhanden,
  onUploaded,
  onDeleted,
}: {
  logoVorhanden: boolean
  onUploaded: (u: Unternehmen) => void
  onDeleted: () => void
}) {
  const qc = useQueryClient()
  const fileRef = useRef<HTMLInputElement>(null)
  const [fehler, setFehler] = useState<string | null>(null)
  const [cacheBust, setCacheBust] = useState(() => Date.now())
  const [logoSrc, setLogoSrc] = useState<string>('')
  // Issue #454: Logo hinterlegt, Datei aber nicht auffindbar (z. B. nach Wiederherstellung nur der
  // Datenbank) - einmal neu versuchen, dann Hinweis statt endloser Neuladeversuche
  const [ladeVersuch, setLadeVersuch] = useState(0)
  const logoFehlt = logoVorhanden && ladeVersuch >= 2
  useEffect(() => {
    getLogoUrl(cacheBust).then(setLogoSrc)
  }, [cacheBust])

  const uploadMut = useMutation({
    mutationFn: (file: File) => uploadLogo(file),
    onSuccess: (u) => {
      setFehler(null)
      setLadeVersuch(0)
      setCacheBust(Date.now())
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
      onUploaded(u)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const deleteMut = useMutation({
    mutationFn: () => deleteLogo(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
      onDeleted()
    },
    onError: (e: Error) => setFehler(e.message),
  })

  function handleDatei(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    if (!file) return
    uploadMut.mutate(file)
    e.target.value = ''
  }

  return (
    <div className="flex items-start gap-6">
      <div className="w-28 h-20 rounded-xl border-2 border-dashed border-slate-300 dark:border-slate-600 flex items-center justify-center overflow-hidden bg-slate-50 dark:bg-slate-900 flex-shrink-0">
        {logoFehlt ? (
          <span className="text-amber-500 text-3xl" title="Logo-Datei nicht gefunden">⚠</span>
        ) : logoVorhanden ? (
          <img
            src={logoSrc}
            alt="Firmenlogo"
            className="max-w-full max-h-full object-contain"
            onLoad={() => setLadeVersuch(0)}
            onError={() => {
              setLadeVersuch(v => v + 1)
              if (ladeVersuch < 1) setCacheBust(Date.now())
            }}
          />
        ) : (
          <span className="text-slate-300 text-3xl">🏢</span>
        )}
      </div>

      <div className="flex flex-col gap-2">
        <input
          ref={fileRef}
          type="file"
          accept="image/png,image/jpeg,image/webp,image/svg+xml"
          className="hidden"
          onChange={handleDatei}
        />
        <button
          type="button"
          onClick={() => fileRef.current?.click()}
          disabled={uploadMut.isPending}
          className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 disabled:opacity-50"
        >
          {uploadMut.isPending ? 'Lädt…' : logoVorhanden ? 'Logo ändern' : 'Logo hochladen'}
        </button>
        {logoVorhanden && (
          <button
            type="button"
            onClick={() => deleteMut.mutate()}
            disabled={deleteMut.isPending}
            className="px-4 py-2 text-sm border border-red-200 dark:border-red-800 rounded-lg hover:bg-red-50 dark:hover:bg-red-950 text-red-600 dark:text-red-400 disabled:opacity-50"
          >
            {deleteMut.isPending ? '…' : 'Entfernen'}
          </button>
        )}
        <p className="text-xs text-slate-400 dark:text-slate-500">PNG, JPEG, WEBP oder SVG · max. 2 MB</p>
        {logoFehlt && (
          <p className="text-xs text-amber-700 dark:text-amber-400 max-w-xs">
            Die Logo-Datei wurde nicht gefunden – z. B. nach der Wiederherstellung nur der Datenbank.
            Bitte das Logo neu hochladen, sonst fehlt es auf Rechnungen und Mahnungen.
          </p>
        )}
        {fehler && <p className="text-xs text-red-600 dark:text-red-400">{fehler}</p>}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Firmendaten-Sektion (Firma + Steuer + Rechnungen – geteilt via activeTab)
// ---------------------------------------------------------------------------

function FirmendatenSektion({ data, activeTab }: { data: Unternehmen; activeTab: TabId }) {
  const qc = useQueryClient()
  // Sobald mehr als ein Profil existiert, bleibt der Menüpunkt "Profile" unabhängig vom
  // Schalter sichtbar (siehe AppLayout.tsx) - der Schalter selbst muss dann als dauerhaft
  // aktiv erkennbar sein, sonst wirkt er deaktivierbar, obwohl das Ausschalten wirkungslos wäre.
  const { data: profilListe } = useQuery({
    queryKey: ['profile'],
    queryFn: getProfile,
    staleTime: 1000 * 60 * 5,
  })
  const mehrereProfile = (profilListe?.profile.length ?? 0) > 1
  // PR #640: Adressvorschläge erst nach bestätigtem Datenschutzhinweis einschalten
  const [adressDatenschutz, setAdressDatenschutz] = useState(false)
  const [kontostaendeEinrichten, setKontostaendeEinrichten] = useState(false)
  const [form, setForm] = useState<Partial<Unternehmen>>(() => {
    // logo_pfad gehört nicht ins Formular (eigener Upload-Weg)
    const rest: Partial<Unternehmen> = { ...data }
    delete rest.logo_pfad
    if (rest.iban) {
      const raw = rest.iban.replace(/\s/g, '').toUpperCase()
      rest.iban = raw.replace(/(.{4})/g, '$1 ').trimEnd()
    }
    return rest
  })
  const [gespeichert, setGespeichert] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const [bankFehler, setBankFehler] = useState<string | null>(null)
  const [bicFehler, setBicFehler] = useState<string | null>(null)
  const [kontorahmenModus, setKontorahmenModus] = useState<KontorahmenModus>(
    () => (localStorage.getItem(KONTORAHMEN_LS_KEY) ?? '') as KontorahmenModus
  )

  function handleKontorahmenChange(modus: KontorahmenModus) {
    setKontorahmenModus(modus)
    if (modus) localStorage.setItem(KONTORAHMEN_LS_KEY, modus)
    else localStorage.removeItem(KONTORAHMEN_LS_KEY)
    window.dispatchEvent(new StorageEvent('storage', { key: KONTORAHMEN_LS_KEY, newValue: modus || null }))
  }

  const mut = useMutation({
    mutationFn: (d: Partial<Unternehmen>) => updateUnternehmen(d),
    onSuccess: (_res, gesendet) => {
      gespeicherterStand.current = gesendet
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
      qc.invalidateQueries({ queryKey: ['fristen'] })
      setGespeichert(true)
      setFehler(null)
      setTimeout(() => setGespeichert(false), 2500)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  async function handleBankLookup() {
    const iban = (form.iban ?? '').replace(/\s/g, '').toUpperCase()
    if (!iban) {
      setBankFehler('IBAN ist erforderlich.')
      setBicFehler('IBAN ist erforderlich.')
      return
    }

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
        if (bic) set('bic', bic)
        if (name) set('bank_name', name)
        return
      }
    } catch {
      // bewusst still: lokale Validierung bleibt maßgeblich
    }

    setBankFehler(OPEN_IBAN_BANK_FALLBACK)
    setBicFehler(OPEN_IBAN_BIC_FALLBACK)
  }

  function set(key: keyof Unternehmen, value: string | boolean | number | null) {
    setForm(f => ({ ...f, [key]: value }))
  }

  // Issue #368: Standard-Einleitungs-/Schlusstext je Dokumenttyp - ein Textfeld-Paar pro Typ,
  // Rechnung immer sichtbar, die anderen nur wenn der jeweilige Dokumenttyp aktiviert ist.
  function textfeldPaar(typLabel: string, einleitungKey: keyof Unternehmen, schlussKey: keyof Unternehmen,
                        hinweis = 'Leer lassen wenn kein Standardtext gewünscht. Pro Dokument überschreibbar.') {
    return (
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="space-y-1.5">
          <label className="text-sm font-medium text-slate-700 dark:text-slate-200 block">
            Einleitungstext für {typLabel}
          </label>
          <MarkdownTextfeld
            value={(form[einleitungKey] as string | null | undefined) ?? ''}
            onChange={v => set(einleitungKey, v || null)}
            vorschau
            aria-label={`Einleitungstext für ${typLabel}`}
            rows={3}
            placeholder="Erscheint vor der Positionstabelle."
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 resize-y"
          />
        </div>
        <div className="space-y-1.5">
          <label className="text-sm font-medium text-slate-700 dark:text-slate-200 block">
            Schlusstext für {typLabel}
          </label>
          <MarkdownTextfeld
            value={(form[schlussKey] as string | null | undefined) ?? ''}
            onChange={v => set(schlussKey, v || null)}
            vorschau
            aria-label={`Schlusstext für ${typLabel}`}
            rows={3}
            placeholder="Erscheint nach Positionen/Summen."
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 resize-y"
          />
        </div>
        <p className="text-xs text-slate-400 dark:text-slate-500 md:col-span-2 -mt-2">
          {hinweis}
        </p>
      </div>
    )
  }

  // Stand beim letzten Laden/Speichern - damit Pflichtprüfungen eines anderen Tabs nur dann
  // greifen, wenn dort tatsächlich etwas geändert wurde (Issue #440-Folgefund)
  const gespeicherterStand = useRef(form)

  function geaendert(keys: (keyof Unternehmen)[]) {
    return keys.some(k => (form[k] ?? '') !== (gespeicherterStand.current[k] ?? ''))
  }

  // Firma-Tab: Name, Anschrift, IBAN. Gibt eine Fehlermeldung zurück oder null.
  function pruefeFirma(): string | null {
    // Steuerzeichen bewusst gesucht: in ZUGFeRD/XRechnung (XML) ungültig
    // eslint-disable-next-line no-control-regex
    const steuerzeichen = /[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/

    const hatFirma = !!(form.firmenname?.trim())
    const hatName  = !!(form.vorname?.trim() || form.nachname?.trim())
    if (!hatFirma && !hatName) return 'Firmenname oder Vor- und Nachname ist erforderlich.'
    if (hatFirma && steuerzeichen.test(form.firmenname!)) return 'Firmenname enthält ungültige Zeichen.'
    if ((form.firmenname ?? '').length > 200) return 'Firmenname: maximal 200 Zeichen.'

    if (!form.strasse?.trim()) return 'Straße ist erforderlich.'
    if (steuerzeichen.test(form.strasse)) return 'Straße enthält ungültige Zeichen.'
    if ((form.strasse ?? '').length > 200) return 'Straße: maximal 200 Zeichen.'

    if (!form.hausnummer?.trim()) return 'Hausnummer ist erforderlich.'
    if ((form.hausnummer ?? '').length > 10) return 'Hausnummer: maximal 10 Zeichen.'

    if (!form.plz?.trim()) return 'PLZ ist erforderlich.'
    const land = (form.land ?? 'DE').toUpperCase()
    const plzRegeln: Record<string, { re: RegExp; hint: string }> = {
      DE: { re: /^[0-9]{5}$/,              hint: '5 Ziffern (z.B. 10115)' },
      AT: { re: /^[0-9]{4}$/,              hint: '4 Ziffern (z.B. 1010)' },
      CH: { re: /^[0-9]{4}$/,              hint: '4 Ziffern (z.B. 8001)' },
      LI: { re: /^[0-9]{4}$/,              hint: '4 Ziffern (z.B. 9490)' },
      NL: { re: /^[0-9]{4}\s?[A-Z]{2}$/i, hint: '4 Ziffern + 2 Buchstaben (z.B. 1234 AB)' },
    }
    const plzRegel = plzRegeln[land]
    if (plzRegel && !plzRegel.re.test(form.plz.trim())) {
      return `PLZ für ${land} hat ein ungültiges Format – erwartet: ${plzRegel.hint}.`
    }
    if (!plzRegel && !/^[0-9A-Za-z\s-]{4,10}$/.test(form.plz.trim())) {
      return 'PLZ hat ein ungültiges Format (4–10 alphanumerische Zeichen).'
    }

    if (!form.ort?.trim()) return 'Ort ist erforderlich.'
    if (steuerzeichen.test(form.ort)) return 'Ort enthält ungültige Zeichen.'
    if ((form.ort ?? '').length > 200) return 'Ort: maximal 200 Zeichen.'

    const iban = (form.iban ?? '').replace(/\s/g, '').toUpperCase()
    if (!iban) return 'IBAN ist erforderlich.'
    const ibanFehler = validiereIban(iban)
    if (ibanFehler) return `IBAN: ${ibanFehler}`
    return null
  }

  // Steuer-Tab: Steuernummer / USt-IdNr.
  function pruefeSteuer(): string | null {
    const stNr = (form.steuernummer ?? '').trim()
    const ustId = (form.ust_idnr ?? '').trim()
    if (!stNr && !ustId) return 'Steuernummer oder USt-IdNr. ist erforderlich (§14 UStG).'
    if (ustId) {
      if (!/^[A-Z]{2}[A-Z0-9+*]{2,13}$/i.test(ustId)) {
        return 'USt-IdNr. hat ein ungültiges Format (z.B. DE123456789).'
      }
      if (ustId.toUpperCase().startsWith('DE') && !/^DE[0-9]{9}$/i.test(ustId)) {
        return 'Deutsche USt-IdNr. muss das Format DE + 9 Ziffern haben (z.B. DE123456789).'
      }
    }
    return null
  }

  const FIRMA_FELDER: (keyof Unternehmen)[] = ['firmenname', 'vorname', 'nachname', 'strasse', 'hausnummer', 'plz', 'ort', 'land', 'iban']
  const STEUER_FELDER: (keyof Unternehmen)[] = ['steuernummer', 'ust_idnr']

  function handleSpeichern(e: React.FormEvent) {
    e.preventDefault()

    // Jeder Tab prüft nur seine eigenen Pflichtfelder - die eines anderen Tabs nur, wenn dort
    // ungespeicherte Änderungen liegen (sonst ließe sich z.B. eine fehlerhafte IBAN über das
    // Speichern im Tab "Funktionen" unbemerkt durchschleusen). Vorher blockierte z.B. eine alte,
    // ungültige IBAN das Speichern jeder Einstellung mit einer Meldung ohne Feld-/Tab-Bezug.
    const pruefungen: { tab: TabId; label: string; felder: (keyof Unternehmen)[]; pruefe: () => string | null }[] = [
      { tab: 'firma',  label: 'Firma',          felder: FIRMA_FELDER,  pruefe: pruefeFirma },
      { tab: 'steuer', label: 'Steuer & Recht', felder: STEUER_FELDER, pruefe: pruefeSteuer },
    ]
    for (const p of pruefungen) {
      if (activeTab !== p.tab && !geaendert(p.felder)) continue
      const f = p.pruefe()
      if (f) { setFehler(activeTab === p.tab ? f : `Tab „${p.label}“ – ${f}`); return }
    }

    setFehler(null)
    mut.mutate(form)
  }

  const inp = (key: keyof Unternehmen, placeholder = '') => (
    <input
      type="text"
      value={(form[key] as string) ?? ''}
      onChange={ev => set(key, ev.target.value)}
      placeholder={placeholder}
      className={inputCls}
    />
  )

  const isFirmTab       = activeTab === 'firma'
  const isSteuerTab     = activeTab === 'steuer'
  const isRechnungTab   = activeTab === 'rechnungen'
  const isArtikelTab    = activeTab === 'artikel'
  const isFormTab       = isFirmTab || isSteuerTab || isRechnungTab || isArtikelTab

  return (
    <form onSubmit={handleSpeichern} className="space-y-6">

      {/* ── Tab: Firma ────────────────────────────────────────────────── */}
      <div className={isFirmTab ? 'space-y-6' : 'hidden'}>

        <LogoSektion
          logoVorhanden={!!data.logo_pfad}
          onUploaded={() => {}}
          onDeleted={() => {}}
        />

        <hr className="border-slate-100 dark:border-slate-700" />

        <div className="space-y-4">
          <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Firmendaten</h3>
          <p className="text-xs text-slate-500 dark:text-slate-400">Firmenname <span className="font-medium">oder</span> Vor- und Nachname ist erforderlich.</p>
          <Field label="Firmen- oder Tätigkeitsname">{inp('firmenname', 'z.B. Maria Muster Webdesign')}</Field>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Vorname">{inp('vorname', 'Maria')}</Field>
            <Field label="Nachname">{inp('nachname', 'Muster')}</Field>
          </div>
          <div className="grid grid-cols-3 gap-4">
            <div className="col-span-2">
              <Field label="Straße *">{inp('strasse', 'Musterstraße')}</Field>
            </div>
            <Field label="Nr. *">{inp('hausnummer', '1a')}</Field>
          </div>
          <div className="grid grid-cols-3 gap-4">
            <Field label="PLZ *">{inp('plz', '12345')}</Field>
            <div className="col-span-2">
              <Field label="Ort *">{inp('ort', 'Berlin')}</Field>
            </div>
          </div>
          <Field label="Land">
            <LandCombobox value={(form.land as string) ?? 'DE'} onChange={(code) => set('land', code)} />
          </Field>
          <div className="grid grid-cols-2 gap-4">
            <Field label="E-Mail">
              <input
                type="email"
                value={(form.email as string) ?? ''}
                onChange={ev => set('email', ev.target.value)}
                placeholder="maria@beispiel.de"
                className={inputCls}
              />
            </Field>
            <Field label="Telefon">{inp('telefon', '+49 30 12345678')}</Field>
          </div>
          <Field label="Webseite">{inp('webseite', 'https://maria-muster.de')}</Field>
          {(form.taetigkeitsart === 'gewerbe' || form.taetigkeitsart === 'gemischt') && (
            <Field label="Bezeichnung des Gewerbes">{inp('bezeichnung_des_gewerbes', 'z.B. Tischlerei, Buchhandlung, IT-Dienstleistungen')}</Field>
          )}
        </div>

        <hr className="border-slate-100 dark:border-slate-700" />

        <div className="space-y-4">
          <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Beruf & Kammermitgliedschaft</h3>
          <p className="text-xs text-slate-400 dark:text-slate-500">
            Optional – erscheint auf Rechnungen. Relevant für Anwälte, Steuerberater, Architekten und andere Kammerberufe.
          </p>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Berufsbezeichnung">{inp('berufsbezeichnung', 'z.B. Rechtsanwältin')}</Field>
            <Field label="Kammermitgliedschaft">{inp('kammer_mitgliedschaft', 'z.B. Rechtsanwaltskammer Berlin')}</Field>
          </div>
        </div>

        <hr className="border-slate-100 dark:border-slate-700" />

        <div className="space-y-4">
          <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Handelsregister</h3>
          <p className="text-xs text-slate-400 dark:text-slate-500">Wenn dein Unternehmen im Handelsregister eingetragen ist, ergänze Register-Nr. und Registergericht. Nicht eingetragene Einzelunternehmer und Freiberufler lassen diese Felder leer.</p>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Register-Nr.">{inp('handelsregister_nr', 'z.B. HRA 12345 oder HRB 215517')}</Field>
            <Field label="Registergericht">{inp('handelsregister_gericht', 'Oldenburg')}</Field>
          </div>
        </div>

        <hr className="border-slate-100 dark:border-slate-700" />

        <div className="space-y-4">
          <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Bankverbindung</h3>
          <Field label="IBAN *">
            <input
              type="text"
              value={(form.iban as string) ?? ''}
              onChange={ev => {
                const el = ev.target
                const ns = el.value.slice(0, el.selectionStart ?? el.value.length).replace(/\s/g, '').length
                const raw = el.value.replace(/\s/g, '').toUpperCase()
                const formatted = raw.replace(/(.{4})/g, '$1 ').trimEnd()
                set('iban', formatted)
                setFehler(null)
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
              }}
              placeholder="DE89 3704 0044 0532 0130 00"
              className={inputCls}
            />
          </Field>
          <button
            type="button"
            onClick={handleBankLookup}
            className="w-full inline-flex items-center justify-center gap-2 rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm font-medium text-blue-700 hover:bg-blue-100 dark:border-blue-900 dark:bg-blue-950 dark:text-blue-300 dark:hover:bg-blue-900"
          >
            <span>↗</span>
            <span>Bankname und BIC aus IBAN per Web</span>
          </button>
          <p className="text-xs text-slate-400 dark:text-slate-500 text-center">Sendet deine IBAN an openiban.com (Fremdanbieter) zur Abfrage</p>
          <div className="grid grid-cols-2 gap-4">
            <Field label="BIC">
              {inp('bic', 'COBADEFFXXX')}
              {bicFehler && <p className="mt-1 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400 inline-flex items-center gap-1">{bicFehler}{bicFehler.startsWith('Für IBANs') && <InfoTooltip text={OPEN_IBAN_LAND_TOOLTIP} />}</p>}
            </Field>
            <Field label="Bank">
              {inp('bank_name', 'Deutsche Bank')}
              {bankFehler && <p className="mt-1 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400 inline-flex items-center gap-1">{bankFehler}{bankFehler.startsWith('Für IBANs') && <InfoTooltip text={OPEN_IBAN_LAND_TOOLTIP} />}</p>}
            </Field>
          </div>
        </div>
      </div>

      {/* ── Tab: Steuer & Recht ───────────────────────────────────────── */}
      <div className={isSteuerTab ? 'space-y-4' : 'hidden'}>
        <div className="grid grid-cols-2 gap-4">
          <Field label={<>Steuernummer * <InfoTooltip text="Deine Steuernummer vom Finanzamt (z.B. 12/345/67890). Mindestens Steuernummer oder USt-IdNr. ist Pflicht (§14 UStG / ZUGFeRD)." /></>}>{inp('steuernummer', '12/345/67890')}</Field>
          <Field label="Finanzamt">{inp('finanzamt', 'Finanzamt Berlin-Mitte')}</Field>
        </div>
        <Field label={<>USt-IdNr. <InfoTooltip text="Umsatzsteuer-Identifikationsnummer (z.B. DE123456789) – benötigt für EU-Geschäfte. Bei rein inländischen Geschäften genügt die Steuernummer." /></>}>{inp('ust_idnr', 'DE123456789')}</Field>
        <Field label={<>W-IdNr. <InfoTooltip text="Wirtschafts-Identifikationsnummer – seit November 2024 vom Bundeszentralamt für Steuern zugeteilt. Nicht zu verwechseln mit der USt-IdNr." /></>}>{inp('w_idnr', 'DE123456789')}</Field>

        <hr className="border-slate-100 dark:border-slate-700" />

        <label className="flex items-start gap-3 cursor-pointer">
          <input
            type="checkbox"
            checked={!!form.ist_kleinunternehmer}
            onChange={ev => {
              set('ist_kleinunternehmer', ev.target.checked)
              // Issue #430: Kleinunternehmer sind von der UStVA befreit - Voranmeldungsrhythmus
              // automatisch auf "keine" setzen; beim Entfernen des Hakens nur zurücksetzen,
              // wenn der Wert noch auf der Auto-Auswahl steht (keine manuelle Wahl überschreiben).
              if (ev.target.checked) set('voranmeldungsrhythmus', 'keine')
              else if (form.voranmeldungsrhythmus === 'keine') set('voranmeldungsrhythmus', 'quartal')
            }}
            className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
          />
          <div>
            <span className="text-sm font-medium text-slate-700 dark:text-slate-200 flex items-center gap-1">
              Kleinunternehmer (§19 UStG)
              <InfoTooltip text="Als Kleinunternehmer weist du keine Umsatzsteuer auf Rechnungen aus und kannst keine Vorsteuer abziehen. Voraussetzungen (ab 2025): Netto-Gesamtumsatz im Vorjahr ≤ 25.000 € und im laufenden Jahr unter 100.000 € netto." side="bottom" />
            </span>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">Keine USt auf Rechnungen, kein Vorsteuerabzug.</p>
          </div>
        </label>

        {/* Issue #491: Grundlage der Kleinunternehmer-Warnung im Dashboard */}
        <Field label={<>Beginn der Tätigkeit <InfoTooltip text="Im Jahr der Gründung gilt für Kleinunternehmer eine Grenze von 25.000 € statt 100.000 € – ohne Hochrechnung auf ein volles Jahr. RechnungsFee warnt im Dashboard rechtzeitig." /></>}>
          <DateInput
            value={form.taetigkeit_beginn ?? ''}
            onChange={(v) => set('taetigkeit_beginn', v || null)}
            className={inputCls}
          />
        </Field>

        {form.ist_kleinunternehmer && (
          <div className="rounded-xl border border-slate-200 dark:border-slate-700 p-4 space-y-3">
            <p className="text-sm font-medium text-slate-700 dark:text-slate-200 flex items-center gap-1">
              Umsatz vor RechnungsFee
              <InfoTooltip text="Nur wenn du mitten im Jahr von einem anderen Programm umsteigst: Umsätze, die nicht in RechnungsFee gebucht sind. Sie fließen nur in die Kleinunternehmer-Warnung ein, nicht in die EÜR." side="bottom" />
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <Field label="Startjahr mit RechnungsFee">
                <input
                  type="number" min={2000} max={2100} step={1}
                  value={form.umsatz_extern_jahr ?? ''}
                  onChange={ev => set('umsatz_extern_jahr', ev.target.value === '' ? null : parseInt(ev.target.value))}
                  placeholder={String(new Date().getFullYear())}
                  className={inputCls}
                />
              </Field>
              <Field label="Umsatz im Vorjahr (€)">
                <input
                  type="number" min={0} step={0.01}
                  value={form.umsatz_extern_vorjahr ?? ''}
                  onChange={ev => set('umsatz_extern_vorjahr', ev.target.value === '' ? null : ev.target.value)}
                  placeholder="0,00"
                  className={inputCls}
                />
              </Field>
              <Field label="Umsatz im Startjahr vor RechnungsFee (€)">
                <input
                  type="number" min={0} step={0.01}
                  value={form.umsatz_extern_startjahr ?? ''}
                  onChange={ev => set('umsatz_extern_startjahr', ev.target.value === '' ? null : ev.target.value)}
                  placeholder="0,00"
                  className={inputCls}
                />
              </Field>
            </div>
          </div>
        )}

        {/* Issue #492: steuerfreie Umsätze nach § 4 UStG */}
        <Field label={<>Steuerfreie Umsätze nach § 4 UStG <InfoTooltip text="Für Heilberufe oder Unterricht: Neue Rechnungen werden als steuerfrei vorbelegt (Hinweis auf der Rechnung, 0 % USt). Einzelne steuerpflichtige Leistungen – z. B. ein Gutachten – stellst du auf einer eigenen Rechnung ohne den Haken aus." side="bottom" /></>}>
          <select
            value={form.steuerbefreiung_4 ?? ''}
            onChange={ev => set('steuerbefreiung_4', ev.target.value || null)}
            className={selectCls}
          >
            <option value="">keine</option>
            {STEUERBEFREIUNGEN_4.map(s => (
              <option key={s.wert} value={s.wert}>{s.paragraph} – {s.label}</option>
            ))}
          </select>
        </Field>

        <label className="flex items-start gap-3 cursor-pointer">
          <input
            type="checkbox"
            checked={!!form.bezieht_transferleistungen}
            onChange={ev => set('bezieht_transferleistungen', ev.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
          />
          <div>
            <span className="text-sm font-medium text-slate-700 dark:text-slate-200 flex items-center gap-1">
              Transferleistungen (ALG II / Grundsicherung, früher Bürgergeld)
              <InfoTooltip text="Aktiviere diese Option wenn du Grundsicherung (früher Bürgergeld) oder ALG II beziehst. RechnungsFee berücksichtigt dann den Grundfreibetrag nach §11b SGB II." side="bottom" />
            </span>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">Freibetrag nach §11b SGB II wird berücksichtigt.</p>
          </div>
        </label>

        {form.bezieht_transferleistungen && (
          <div className="rounded-xl border border-blue-200 dark:border-blue-800 bg-blue-50 dark:bg-blue-950 p-4 space-y-4">
            <p className="text-xs font-semibold text-blue-700 dark:text-blue-300 uppercase tracking-wide">
              Angaben für Anlage EKS (Jobcenter-Formular)
            </p>
            <div className="grid grid-cols-2 gap-4">
              <Field label="Geburtsdatum">
                <DateInput
                  value={form.geburtsdatum ?? ''}
                  onChange={(v) => set('geburtsdatum', v)}
                  className={inputCls}
                />
              </Field>
              <Field label={<>BG-Nummer <InfoTooltip text="Nummer der Bedarfsgemeinschaft aus deinem Bewilligungsbescheid des Jobcenters." /></>}>
                {inp('bg_nummer', 'z.B. 12345678')}
              </Field>
            </div>
            <Field label="Jobcenter">
              {inp('jobcenter_name', 'z.B. Jobcenter Berlin-Mitte')}
            </Field>
            <Field label={<>Abrechnungszeitraum Beginn <InfoTooltip text="Startmonat deines 6-Monats-Abrechnungszeitraums aus dem Leistungsbescheid. RechnungsFee berechnet den aktuellen Zeitraum daraus automatisch." /></>}>
              <select
                value={form.leistungsbescheid_monat?.match(/^\d{4}-(\d{2})$/) ? form.leistungsbescheid_monat.split('-')[1] : ''}
                onChange={e => {
                  const y = new Date().getFullYear()
                  set('leistungsbescheid_monat', e.target.value ? `${y}-${e.target.value}` : null)
                }}
                className={inputCls}
              >
                <option value="">– nicht gesetzt –</option>
                {['Januar','Februar','März','April','Mai','Juni','Juli','August','September','Oktober','November','Dezember'].map((m, i) => (
                  <option key={i} value={String(i + 1).padStart(2, '0')}>{m}</option>
                ))}
              </select>
            </Field>
          </div>
        )}

        <hr className="border-slate-100 dark:border-slate-700" />

        <Field label={<>Voranmeldungsrhythmus <InfoTooltip text="Monatlich: wenn deine Jahres-USt-Zahllast im Vorjahr über 9.000 € lag (§18 Abs. 2 UStG). Vierteljährlich: bei Zahllast ≤ 9.000 €. Keine USt-VA: vom Finanzamt befreit, Vorjahressteuer ≤ 2.000 € (§18 Abs. 2 Satz 3 UStG). Kleinunternehmer §19 sind von der UStVA befreit." /></>}>
          <select
            value={form.voranmeldungsrhythmus ?? 'quartal'}
            onChange={ev => set('voranmeldungsrhythmus', ev.target.value)}
            className={selectCls}
          >
            <option value="quartal">Vierteljährlich</option>
            <option value="monat">Monatlich</option>
            <option value="keine">Keine USt-VA (vom Finanzamt befreit)</option>
          </select>
        </Field>

        <hr className="border-slate-100 dark:border-slate-700" />

        <div className="flex items-center gap-2">
          <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Steuer-Fristenliste</p>
          {form.bundesland
            ? <span className="text-xs px-1.5 py-0.5 rounded bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-400">aktiv</span>
            : <span className="text-xs px-1.5 py-0.5 rounded bg-slate-100 text-slate-400 dark:bg-slate-800 dark:text-slate-500">inaktiv – Bundesland wählen</span>
          }
        </div>

        <Field label={<>Bundesland <InfoTooltip text="Aktiviert die Steuer-Fristenliste. Solange kein Bundesland gesetzt ist, werden keine Fristen berechnet und der Dashboard-Banner bleibt ausgeblendet. Bundesländer haben unterschiedliche Feiertage, die Abgabefristen verschieben können." /></>}>
          <select
            value={form.bundesland ?? ''}
            onChange={ev => set('bundesland', ev.target.value || null)}
            className={selectCls}
          >
            <option value="">– bitte wählen –</option>
            <option value="BB">Brandenburg</option>
            <option value="BE">Berlin</option>
            <option value="BW">Baden-Württemberg</option>
            <option value="BY">Bayern</option>
            <option value="HB">Bremen</option>
            <option value="HE">Hessen</option>
            <option value="HH">Hamburg</option>
            <option value="MV">Mecklenburg-Vorpommern</option>
            <option value="NI">Niedersachsen</option>
            <option value="NW">Nordrhein-Westfalen</option>
            <option value="RP">Rheinland-Pfalz</option>
            <option value="SH">Schleswig-Holstein</option>
            <option value="SL">Saarland</option>
            <option value="SN">Sachsen</option>
            <option value="ST">Sachsen-Anhalt</option>
            <option value="TH">Thüringen</option>
          </select>
        </Field>

        <div className={`flex items-center gap-3 ${!form.bundesland ? 'opacity-40 pointer-events-none' : ''}`}>
          <input
            id="dauerfrist"
            type="checkbox"
            checked={form.dauerfristverlaengerung_ust ?? false}
            onChange={ev => set('dauerfristverlaengerung_ust', ev.target.checked)}
            disabled={!form.bundesland}
            className="w-4 h-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
          />
          <label htmlFor="dauerfrist" className="text-sm text-slate-700 dark:text-slate-200">
            Dauerfristverlängerung (UStVA) <span className="text-slate-400 text-xs">– Frist verschiebt sich um +1 Monat</span>
          </label>
        </div>

        <div className={`flex items-center gap-3 ${!form.bundesland ? 'opacity-40 pointer-events-none' : ''}`}>
          <input
            id="est_vz"
            type="checkbox"
            checked={form.est_vorauszahlungen_aktiv ?? false}
            onChange={ev => set('est_vorauszahlungen_aktiv', ev.target.checked)}
            disabled={!form.bundesland}
            className="w-4 h-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
          />
          <label htmlFor="est_vz" className="text-sm text-slate-700 dark:text-slate-200">
            Einkommensteuer-Vorauszahlungen <span className="text-slate-400 text-xs">– Termine 10.03 / 10.06 / 10.09 / 10.12</span>
          </label>
        </div>

        <div className={`flex items-center gap-3 ${!form.bundesland ? 'opacity-40 pointer-events-none' : ''}`}>
          <input
            id="gewst_vz"
            type="checkbox"
            checked={form.gewst_vorauszahlungen_aktiv ?? false}
            onChange={ev => set('gewst_vorauszahlungen_aktiv', ev.target.checked)}
            disabled={!form.bundesland}
            className="w-4 h-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
          />
          <label htmlFor="gewst_vz" className="text-sm text-slate-700 dark:text-slate-200">
            Gewerbesteuer-Vorauszahlungen <span className="text-slate-400 text-xs">– Termine 15.02 / 15.05 / 15.08 / 15.11</span>
          </label>
        </div>

        <label className="flex items-start gap-3 cursor-pointer">
          <input
            type="checkbox"
            checked={!!form.wirtschaftsjahr_abweichend_aktiv}
            onChange={ev => {
              const checked = ev.target.checked
              if (!checked && !window.confirm(
                'Abweichendes Wirtschaftsjahr wirklich deaktivieren?\n\n' +
                'Danach rechnen EÜR, Anlage S, Anlage G und GuV für JEDE Jahreszahl wieder mit dem ' +
                'Kalenderjahr (01.01.–31.12.) statt mit dem bisherigen Zeitraum – auch rückwirkend für ' +
                'bereits angesehene oder exportierte Jahre. Bereits erstellte PDF-Auswertungen bleiben ' +
                'unverändert, aber ein erneuter Aufruf derselben Jahreszahl zeigt danach andere Werte.'
              )) return
              set('wirtschaftsjahr_abweichend_aktiv', checked)
              if (!checked) set('geschaeftsjahr_beginn', 1)
            }}
            className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
          />
          <div>
            <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
              Abweichendes Wirtschaftsjahr
            </span>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              Für die meisten Betriebe unnötig – nur relevant wenn das Wirtschaftsjahr nicht dem Kalenderjahr entspricht (z. B. Landwirtschaft: 01.07.–30.06.).
            </p>
          </div>
        </label>
        {form.wirtschaftsjahr_abweichend_aktiv && (
          <Field label="Beginn Wirtschaftsjahr">
            <select
              value={form.geschaeftsjahr_beginn ?? 1}
              onChange={ev => set('geschaeftsjahr_beginn', Number(ev.target.value))}
              className={inputCls}
            >
              {['Januar','Februar','März','April','Mai','Juni','Juli','August','September','Oktober','November','Dezember'].map((m, i) => (
                <option key={i} value={i + 1}>{m}</option>
              ))}
            </select>
          </Field>
        )}

        <div className="grid grid-cols-2 gap-4">
          <Field label={<>Kontenrahmen <InfoTooltip text="Empfehlungen – du kannst jeden Kontenrahmen unabhängig von deiner Tätigkeit verwenden. SKR03: Freiberufler, Dienstleister & Gewerbetreibende (Handwerk, Handel, kleine Betriebe). SKR04: Handels- & Industrieunternehmen (prozessorientiert). SKR49: Vereine & Non-Profits." /></>}>
            <select
              value={form.kontenrahmen ?? 'SKR03'}
              onChange={ev => set('kontenrahmen', ev.target.value)}
              className={selectCls}
            >
              <option value="SKR03">SKR03 – Freiberufler & Gewerbe</option>
              <option value="SKR04">SKR04 – Handel/Industrie</option>
              <option value="SKR49">SKR49 – Vereine</option>
            </select>
          </Field>
          <Field label="Rechtsform">
            <select
              value={form.rechtsform ?? 'Einzelunternehmer'}
              onChange={ev => set('rechtsform', ev.target.value)}
              className={selectCls}
            >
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
          </Field>
        </div>

        <Field label="Tätigkeitsart">
          <select
            value={form.taetigkeitsart ?? 'freiberuflich'}
            onChange={ev => set('taetigkeitsart', ev.target.value)}
            className={selectCls}
          >
            <option value="freiberuflich">Freiberuflich</option>
            <option value="gewerbe">Gewerblich</option>
            <option value="gemischt">Gemischt</option>
          </select>
        </Field>

        <hr className="border-slate-100 dark:border-slate-700" />

        <label className="flex items-start gap-3 cursor-pointer">
          <input
            type="checkbox"
            checked={!!form.guv_aktiv}
            onChange={ev => set('guv_aktiv', ev.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
          />
          <div>
            <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
              GuV-Auswertung aktivieren
            </span>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              Gewinn- und Verlustrechnung (Näherung auf EÜR-Basis). Wird automatisch aktiviert wenn die §&nbsp;141 AO Schwellenwerte überschritten werden (800.000&nbsp;€ Umsatz oder 80.000&nbsp;€ Gewinn).
            </p>
          </div>
        </label>

        <label className="flex items-start gap-3 cursor-pointer">
          <input
            type="checkbox"
            checked={!!form.kontenuebersicht_aktiv}
            onChange={ev => set('kontenuebersicht_aktiv', ev.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
          />
          <div>
            <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
              Kontenübersicht aktivieren
            </span>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              Zeigt unter Auswertungen eine Summenliste aller bebuchten Kategorien mit SKR03/04-Kontonummer – hilfreich für die Abstimmung mit Steuerberater oder eigene Kontrolle.
            </p>
          </div>
        </label>

      </div>

      {/* ── Tab: Funktionen ───────────────────────────────────────────── */}
      <div className={isRechnungTab ? 'space-y-6' : 'hidden'}>

        <div className="space-y-4">
          <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Rechnungs-PDF</h3>

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={form.zahlungshinweis_aktiv !== false}
              onChange={ev => set('zahlungshinweis_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">Zahlungshinweis anzeigen</span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Fügt unter dem Rechnungsbetrag einen Satz mit Betrag, Fälligkeit und Bankverbindung ein.
                Deaktivieren, wenn gar kein Zahlungshinweis auf der Rechnung erscheinen soll.
              </p>
            </div>
          </label>

          <div className="flex items-center gap-3">
            <label className="text-sm font-medium text-slate-700 dark:text-slate-200 whitespace-nowrap">Standard-Zahlungsziel</label>
            <input
              type="number"
              min={0}
              max={365}
              value={form.standard_zahlungsziel ?? 14}
              onChange={ev => set('standard_zahlungsziel', parseInt(ev.target.value) || 0)}
              className="w-20 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
            />
            <span className="text-sm text-slate-500 dark:text-slate-400">Tage nach Rechnungsdatum</span>
          </div>

          <div className="flex items-center gap-3 flex-wrap">
            <label className="text-sm font-medium text-slate-700 dark:text-slate-200 whitespace-nowrap">Standard-Skonto</label>
            <input
              type="number"
              min={0}
              max={100}
              step={0.5}
              value={form.standard_skonto_prozent ?? ''}
              onChange={ev => set('standard_skonto_prozent', ev.target.value === '' ? null : parseFloat(ev.target.value))}
              placeholder="z. B. 2"
              className="w-20 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
            />
            <span className="text-sm text-slate-500 dark:text-slate-400">%</span>
            <span className="text-sm text-slate-400 dark:text-slate-500">bei Zahlung innerhalb von</span>
            <input
              type="number"
              min={1}
              max={365}
              value={form.standard_skonto_tage ?? ''}
              onChange={ev => set('standard_skonto_tage', ev.target.value === '' ? null : parseInt(ev.target.value))}
              placeholder="z. B. 10"
              className="w-20 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
            />
            <span className="text-sm text-slate-500 dark:text-slate-400">Tagen (leer = kein Skonto)</span>
          </div>

          {/* Immer sichtbar (nur ausgegraut), damit das Layout beim Umschalten nicht springt */}
          <div className={`space-y-1.5 ${form.zahlungshinweis_aktiv !== false ? '' : 'opacity-50'}`}>
            <label className="text-sm font-medium text-slate-700 dark:text-slate-200">Eigener Zahlungshinweis (optional)</label>
            <textarea
              value={form.zahlungshinweis_text ?? ''}
              onChange={ev => set('zahlungshinweis_text', ev.target.value || null)}
              disabled={form.zahlungshinweis_aktiv === false}
              rows={3}
              placeholder={ZAHLUNGSHINWEIS_STANDARD}
              className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 resize-y disabled:cursor-not-allowed"
            />
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Platzhalter: <code>{'{rechnungsnummer}'}</code>, <code>{'{betrag}'}</code>, <code>{'{faellig_am}'}</code>,{' '}
              <code>{'{iban}'}</code>, <code>{'{bic}'}</code>, <code>{'{kunde}'}</code>, <code>{'{firmenname}'}</code>.
              Leer lassen für den Standardsatz (grau im Feld angezeigt).
              {!form.zahlungshinweis_text && form.zahlungshinweis_aktiv !== false && (
                <>
                  {' '}
                  <button
                    type="button"
                    onClick={() => set('zahlungshinweis_text', ZAHLUNGSHINWEIS_STANDARD)}
                    className="text-blue-600 dark:text-blue-400 hover:underline"
                  >
                    Standardsatz als Vorlage übernehmen
                  </button>
                </>
              )}
              {' '}Wird nur verwendet, wenn „Zahlungshinweis anzeigen" eingeschaltet ist.
              Gilt nur für die Rechnungsvorlage mit Fließtext – die tabellarische Vorlage zeigt Bankdaten
              und Zahlungsziel als feste Zeilen.
            </p>
          </div>

          <div className="space-y-1.5">
            <label className="text-sm font-medium text-slate-700 dark:text-slate-200">Anrede (optional)</label>
            <input
              type="text"
              value={form.anrede_text ?? ''}
              onChange={ev => set('anrede_text', ev.target.value || null)}
              placeholder={ANREDE_STANDARD}
              className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
            />
            <div className="flex items-center gap-3">
              <label className="text-xs text-slate-600 dark:text-slate-300 whitespace-nowrap">Ersatzanrede</label>
              <input
                type="text"
                value={form.anrede_fallback ?? ''}
                onChange={ev => set('anrede_fallback', ev.target.value || null)}
                placeholder={ANREDE_FALLBACK_STANDARD}
                className="flex-1 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
              />
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Platzhalter: <code>{'{vorname}'}</code>, <code>{'{nachname}'}</code>, <code>{'{firma}'}</code>,{' '}
              <code>{'{anrede}'}</code> (Herr/Frau), <code>{'{sehr_geehrte}'}</code> („Sehr geehrte Frau" / „Sehr geehrter Herr",
              bei divers oder ohne Angabe „Guten Tag" + Vorname). Herr/Frau/divers stellst du beim Kunden ein.
              Beispiel: <code>{'{sehr_geehrte} {nachname},'}</code>.
              Fehlt ein benötigter Wert (z. B. kein Name beim Kunden), wird die Ersatzanrede gedruckt –
              sie darf ebenfalls Platzhalter enthalten, etwa <code>{'Moin {firma},'}</code> für Firmenkunden.
              Leer lassen für den Standard (grau im Feld). Die grüne Vorlage zeigt die Anrede immer, die
              Standardvorlage nur, wenn du hier einen Satz einträgst. Pro Kunde kannst du die Anrede in den
              Kundenstammdaten zusätzlich überschreiben.
            </p>
          </div>

          {textfeldPaar('Rechnung', 'einleitungstext', 'schlusstext')}

          <label className={`flex items-start gap-3 ${form.iban?.trim() ? 'cursor-pointer' : 'cursor-not-allowed'}`}>
            <input
              type="checkbox"
              checked={!!form.qr_zahlung_aktiv}
              onChange={ev => set('qr_zahlung_aktiv', ev.target.checked)}
              disabled={!form.iban?.trim()}
              className={`mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600 disabled:cursor-not-allowed${form.iban?.trim() ? '' : ' opacity-50'}`}
            />
            <div className={form.iban?.trim() ? '' : 'opacity-50'}>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                GiroCode (QR) auf Rechnung
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Fügt einen EPC-QR-Code (GiroCode) neben den Zahlungshinweis ein.
                Kunden können damit per Banking-App direkt überweisen – mit vorausgefüllten Daten.
                Als Empfänger steht dein Firmenname darin. Läuft das Konto auf einen anderen Namen, trage ihn unter Einstellungen → Konten beim Konto als „Kontoinhaber“ ein.
              </p>
            </div>
            {!form.iban?.trim() && (
              <InfoTooltip text="Bitte zuerst eine IBAN im Tab Firma unter Bankverbindung hinterlegen." align="right" />
            )}
          </label>

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.lieferschein_aktiv}
              onChange={ev => set('lieferschein_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Lieferscheine aktivieren
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Lieferscheine können direkt in Rechnungen oder Sammelrechnungen umgewandelt werden.
              </p>
            </div>
          </label>
          {form.lieferschein_aktiv && textfeldPaar('Lieferschein', 'einleitungstext_lieferschein', 'schlusstext_lieferschein')}

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.angebote_aktiv}
              onChange={ev => set('angebote_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Angebote aktivieren
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Angebote mit Gültigkeitsdatum erstellen und direkt in Rechnungen umwandeln.
              </p>
            </div>
          </label>
          {form.angebote_aktiv && textfeldPaar('Angebot', 'einleitungstext_angebot', 'schlusstext_angebot')}

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.proforma_aktiv}
              onChange={ev => set('proforma_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Proforma-Rechnungen aktivieren
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Proforma-Rechnungen erstellen (z. B. als Zahlungsaufforderung vor Lieferung) und in echte Rechnungen umwandeln.
              </p>
            </div>
          </label>
          {form.proforma_aktiv && textfeldPaar('Proforma', 'einleitungstext_proforma', 'schlusstext_proforma')}

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.auftraege_aktiv}
              onChange={ev => set('auftraege_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Aufträge aktivieren
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Aufträge erstellen (aus Angeboten oder eigenständig) und daraus Rechnungen, Lieferscheine oder Proforma-Rechnungen generieren.
              </p>
            </div>
          </label>
          {form.auftraege_aktiv && textfeldPaar('Auftrag', 'einleitungstext_auftrag', 'schlusstext_auftrag')}

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.wiederkehrend_aktiv}
              onChange={ev => set('wiederkehrend_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Wiederkehrende Rechnungen aktivieren
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Vorlagen mit Intervall (monatlich, quartalsweise, jährlich) – Entwürfe werden automatisch beim App-Start erstellt.
              </p>
            </div>
          </label>

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.abschlagsrechnungen_aktiv}
              onChange={ev => set('abschlagsrechnungen_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Abschlagsrechnungen aktivieren
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Abschlags-/Teilrechnungen als eigener Dokumenttyp – eigener Nummernkreis, eigene Übersichtsseite.
              </p>
            </div>
          </label>
          {/* Issue #609: leer = Text der Rechnung */}
          {form.abschlagsrechnungen_aktiv && textfeldPaar('Abschlagsrechnung', 'einleitungstext_abschlag', 'schlusstext_abschlag',
            'Leer lassen, dann gilt der Text der Rechnung. Pro Dokument überschreibbar.')}

          {/* Migration 221: § 13b im Inland - gilt nie für Kleinunternehmer (§ 13b Abs. 5 UStG) */}
          {(!form.ist_kleinunternehmer || form.rc_inland_aktiv) && (
            <label className="flex items-start gap-3 cursor-pointer">
              <input
                type="checkbox"
                checked={!!form.rc_inland_aktiv}
                onChange={ev => set('rc_inland_aktiv', ev.target.checked)}
                className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
              />
              <div>
                <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                  Reverse Charge im Inland (Bauleistungen, Gebäudereinigung)
                </span>
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                  Für Rechnungen ohne Umsatzsteuer an Kunden, die die Steuer nach § 13b UStG selbst schulden. Am Kunden markierst du, ob er dir die Bescheinigung USt 1 TG vorgelegt hat.
                </p>
              </div>
            </label>
          )}

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.bt22_bemerkung_aktiv}
              onChange={ev => set('bt22_bemerkung_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Eigene Bemerkung für die E-Rechnung (BT-22)
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Zusätzliches Feld im Rechnungsformular, falls ein Kunde für BT-22 eine feste Schreibweise verlangt. Die Notizen bleiben dann reiner Fußtext im PDF.
              </p>
            </div>
          </label>

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.adressvorschlaege_aktiv}
              onChange={ev => ev.target.checked ? setAdressDatenschutz(true) : set('adressvorschlaege_aktiv', false)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Adressvorschläge beim Tippen (OpenPLZ)
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Straße, PLZ und Ort werden im Kunden- und Lieferantenformular beim Tippen vorgeschlagen. Dafür gehen PLZ, Ort und Straße (keine Namen) an openplzapi.org (Fremdanbieter). Passt der Ort nicht zur PLZ, erscheint ein Hinweis – speichern kannst du trotzdem. Adressdaten: OpenPLZ API, Lizenz ODbL.
              </p>
            </div>
          </label>
          {adressDatenschutz && (
            <AdressvorschlaegeDatenschutzDialog onAntwort={(ja) => {
              setAdressDatenschutz(false)
              if (ja) set('adressvorschlaege_aktiv', true)
            }} />
          )}

          {/* Migration 226 (Issue #670): Kontostände der Zahlungskonten */}
          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.kontostaende_aktiv}
              onChange={ev => ev.target.checked ? setKontostaendeEinrichten(true) : set('kontostaende_aktiv', false)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Kontostände der Bank- und Zahlungskonten
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Kontoblatt mit laufendem Stand je Konto unter Einstellungen → Konten. Beim Einschalten trägst du die Anfangsbestände laut Kontoauszug ein.
              </p>
            </div>
          </label>
          {kontostaendeEinrichten && (
            <KontostaendeEinrichtenDialog
              wjBeginnMonat={form.wirtschaftsjahr_abweichend_aktiv ? (form.geschaeftsjahr_beginn ?? 1) : 1}
              onAbbrechen={() => setKontostaendeEinrichten(false)}
              onFertig={() => { setKontostaendeEinrichten(false); set('kontostaende_aktiv', true) }}
            />
          )}

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.buchungsvorlagen_aktiv}
              onChange={ev => set('buchungsvorlagen_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Wiederkehrende Buchungen aktivieren
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Vorlagen für Fixkosten (Miete, Leasing, Abonnements) – Modus „Direkt" bucht sofort ins Journal, Modus „Warte auf Beleg" füllt das Eingangsrechnungs-Formular vor.
              </p>
            </div>
          </label>

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.bank_import_aktiv}
              onChange={ev => set('bank_import_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Bank CSV-Import aktivieren
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Kontoauszüge als CSV importieren (Sparkasse, DKB, ING, Volksbank, Commerzbank, PayPal). Aktiviert den Menüpunkt „Bank-Import" unter Buchhaltung.
              </p>
            </div>
          </label>

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.zugferd_anhaenge_aktiv}
              onChange={ev => set('zugferd_anhaenge_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                ZUGFeRD-Anhänge aktivieren
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Rechnungsbegleitende Dokumente (z. B. Stundennachweis, Vertrag) direkt in die ZUGFeRD-PDF/A-3 einbetten. Anhänge lassen sich nur bei Entwürfen hinzufügen – nach dem Finalisieren bleibt die Rechnung unverändert.
              </p>
            </div>
          </label>

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.oeffentliche_auftraggeber_aktiv}
              onChange={ev => set('oeffentliche_auftraggeber_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Öffentliche Auftraggeber (XRechnung mit Leitweg-ID)
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Für Rechnungen an Behörden, Kommunen und andere öffentliche Stellen. Beim Kunden erscheint dann „Öffentlicher Auftraggeber“ mit Leitweg-ID. Rechnungen an diese Kunden gibt es als XRechnung-Datei (XML) zum Hochladen ins Rechnungsportal, die PDF dazu ist eine Sichtkopie. Pflicht in den Unternehmensdaten: Telefon, E-Mail und IBAN.
              </p>
              {form.oeffentliche_auftraggeber_aktiv && (!form.telefon || !form.email || !form.iban) && (
                <p className="text-xs text-amber-600 dark:text-amber-400 mt-1">
                  Noch nicht ausgefüllt: {[!form.telefon && 'Telefon', !form.email && 'E-Mail', !form.iban && 'IBAN'].filter(Boolean).join(', ')} – ohne diese Angaben lässt sich keine XRechnung finalisieren.
                </p>
              )}
            </div>
          </label>

          <label className={`flex items-start gap-3 ${mehrereProfile ? 'cursor-not-allowed' : 'cursor-pointer'}`}>
            <input
              type="checkbox"
              checked={mehrereProfile || !!form.profilmanager_aktiv}
              disabled={mehrereProfile}
              onChange={ev => set('profilmanager_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600 disabled:opacity-60"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Profile aktivieren
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                {mehrereProfile
                  ? 'Mehrere Firmen oder Tätigkeiten getrennt in derselben Installation führen (eigene Datenbank, Belege und Backups je Profil). Es existiert bereits mehr als ein Profil – der Menüpunkt „Profile" bleibt deshalb dauerhaft sichtbar und lässt sich hier nicht mehr ausblenden.'
                  : 'Mehrere Firmen oder Tätigkeiten getrennt in derselben Installation führen (eigene Datenbank, Belege und Backups je Profil). Aktiviert den Menüpunkt „Profile". Sobald mehr als ein Profil existiert, bleibt der Menüpunkt unabhängig von diesem Schalter sichtbar.'}
              </p>
            </div>
          </label>
        </div>

        <hr className="border-slate-100 dark:border-slate-700" />

        <div className="space-y-3">
          <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Buchungsanzeige</h3>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Kontonummer hinter der Kategorie-Bezeichnung anzeigen – beim Buchen im Journal und beim Rechnungsschreiben.
          </p>
          <div className="flex flex-wrap gap-3">
            {([
              { value: '' as KontorahmenModus, label: 'Nur Bezeichnung' },
              { value: 'skr03' as KontorahmenModus, label: 'Bezeichnung + SKR03' },
              { value: 'skr04' as KontorahmenModus, label: 'Bezeichnung + SKR04' },
            ] as const).map(opt => (
              <label key={opt.value} className="flex items-center gap-2 cursor-pointer">
                <input
                  type="radio"
                  name="kontorahmen_anzeige"
                  value={opt.value}
                  checked={kontorahmenModus === opt.value}
                  onChange={() => handleKontorahmenChange(opt.value)}
                  className="h-4 w-4 text-blue-600 border-slate-300"
                />
                <span className="text-sm text-slate-700 dark:text-slate-200">{opt.label}</span>
              </label>
            ))}
          </div>
          <p className="text-xs text-slate-400 dark:text-slate-500">
            Beispiel SKR03: Betriebseinnahmen [8400] · Büromaterial [4930]
          </p>
        </div>

        <div className="space-y-4">
          <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Datenübernahme</h3>

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.datenmigration_aktiv}
              onChange={ev => set('datenmigration_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Datenübernahme aktivieren
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Kunden, Lieferanten und Artikel per CSV aus anderen Programmen importieren.
                Nach der Übernahme hier wieder deaktivieren.
              </p>
            </div>
          </label>
        </div>

      </div>

      {/* ── Tab: Artikel ──────────────────────────────────────────────── */}
      <div className={isArtikelTab ? 'space-y-6' : 'hidden'}>
        <div className="space-y-4">
          <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Lagerführung</h3>

          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!form.lagerführung_aktiv}
              onChange={ev => set('lagerführung_aktiv', ev.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
            />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
                Lagerführung aktivieren
              </span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Bestand pro Artikel verwalten. Bei Finalisierung einer Rechnung sinkt der Bestand automatisch, bei Storno wird er zurückgebucht. Pro Artikel konfigurierbar: Anfangsbestand, Mindestbestand (Warngrenze) und ob Minusbestand erlaubt ist. Schaltet zusätzlich die Inventurliste (Auswertungen) frei.
              </p>
            </div>
          </label>
        </div>

      </div>

      {/* Fehler + Speichern-Button (nur für Firma/Steuer/Rechnungen/Artikel-Tabs) */}
      {isFormTab && (
        <>
          {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}
          <div className="flex items-center gap-3 pt-1">
            <button
              type="submit"
              disabled={mut.isPending}
              className="px-5 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg disabled:opacity-50 transition-colors"
            >
              {mut.isPending ? 'Speichern…' : 'Speichern'}
            </button>
            {gespeichert && <span className="text-sm text-green-600 dark:text-green-400">✓ Gespeichert</span>}
          </div>
        </>
      )}
    </form>
  )
}

// ---------------------------------------------------------------------------
// Mail-Vorlage-Sektion (alle Dokumenttypen)
// ---------------------------------------------------------------------------

const PLATZHALTER = [
  { key: '{rechnungsnummer}', desc: 'Dokumentnummer' },
  { key: '{datum}',           desc: 'Datum (TT.MM.JJJJ)' },
  { key: '{betrag}',          desc: 'Bruttobetrag' },
  { key: '{faellig_am}',      desc: 'Fälligkeitsdatum' },
  { key: '{gueltig_bis}',     desc: 'Gültig bis (Angebot)' },
  { key: '{kunde}',           desc: 'Name des Empfängers' },
  { key: '{firmenname}',      desc: 'Dein Firmenname' },
]

type VorlagenTyp = 'Rechnung' | 'Abschlagsrechnung' | 'Angebot' | 'Angebotserinnerung' | 'Proforma' | 'Auftrag' | 'Mahnung'

// Issue #561: Platzhalter der Mahnungs-Mail (eigene Liste - kein Betrag/Datum der Rechnung)
const PLATZHALTER_MAHNUNG = [
  { key: '{bezeichnung}', desc: 'Mahnstufe (z. B. Zahlungserinnerung)' },
  { key: '{mahnnummer}', desc: 'Nummer der Mahnung' },
  { key: '{rechnungsnummer}', desc: 'Gemahnte Rechnung(en)' },
  { key: '{kunde}', desc: 'Kundenname' },
  { key: '{firmenname}', desc: 'Dein Firmenname' },
]

const VORLAGEN_DEFAULT: Record<VorlagenTyp, { betreff: string; text: string }> = {
  // Issue #561: Vorgabe = bisher fest eingebauter Text im Mahnungs-Mailversand
  Mahnung: {
    betreff: '{bezeichnung} – Rechnung {rechnungsnummer}',
    text: 'Guten Tag {kunde},\n\nanbei erhalten Sie unser Schreiben „{bezeichnung}" zu Rechnung {rechnungsnummer}.\n\nBitte entnehmen Sie die Details dem beigefügten PDF.\n\nMit freundlichen Grüßen\n{firmenname}',
  },
  Rechnung: {
    betreff: 'Rechnung {rechnungsnummer}',
    text: 'Hallo {kunde},\n\nanbei findest du die Rechnung {rechnungsnummer} vom {datum}.\n\nBetrag: {betrag}\nFällig bis: {faellig_am}\n\nBitte überweise den Betrag auf das angegebene Konto.\n\nViele Grüße\n{firmenname}',
  },
  // Issue #609: Vorgabe beim Zurücksetzen; ohne gespeicherte Vorlage gilt die der Rechnung
  Abschlagsrechnung: {
    betreff: 'Abschlagsrechnung {rechnungsnummer}',
    text: 'Hallo {kunde},\n\nanbei findest du die Abschlagsrechnung {rechnungsnummer} vom {datum}.\n\nAbschlag: {betrag}\nFällig bis: {faellig_am}\n\nBitte überweise den Betrag auf das angegebene Konto. Der Abschlag wird in der Schlussrechnung verrechnet.\n\nViele Grüße\n{firmenname}',
  },
  Angebot: {
    betreff: 'Angebot {rechnungsnummer}',
    text: 'Hallo {kunde},\n\nanbei findest du unser Angebot {rechnungsnummer} vom {datum}.\n\nAngebotsbetrag: {betrag}\nGültig bis: {gueltig_bis}\n\nBei Fragen stehe ich gerne zur Verfügung.\n\nViele Grüße\n{firmenname}',
  },
  Angebotserinnerung: ANGEBOT_ERINNERUNG_DEFAULT,  // Issue #701
  Proforma: {
    betreff: 'Proforma-Rechnung {rechnungsnummer}',
    text: 'Hallo {kunde},\n\nanbei findest du unsere Proforma-Rechnung {rechnungsnummer} vom {datum}.\n\nBetrag: {betrag}\nZahlungsziel: {faellig_am}\n\nNach Zahlungseingang erstellst du die Rechnung automatisch.\n\nViele Grüße\n{firmenname}',
  },
  Auftrag: {
    betreff: 'Auftragsbestätigung {rechnungsnummer}',
    text: 'Hallo {kunde},\n\nvielen Dank für deinen Auftrag! Anbei findest du die Auftragsbestätigung {rechnungsnummer} vom {datum}.\n\nAuftragswert: {betrag}\n\nViele Grüße\n{firmenname}',
  },
}

const VORLAGEN_FELDER: Record<VorlagenTyp, [keyof Unternehmen, keyof Unternehmen]> = {
  Rechnung: ['mail_betreff_vorlage', 'mail_text_vorlage'],
  Abschlagsrechnung: ['mail_betreff_abschlag', 'mail_text_abschlag'],
  Angebot: ['mail_betreff_angebot', 'mail_text_angebot'],
  Angebotserinnerung: ['mail_betreff_angebot_erinnerung', 'mail_text_angebot_erinnerung'],
  Proforma: ['mail_betreff_proforma', 'mail_text_proforma'],
  Auftrag: ['mail_betreff_auftrag', 'mail_text_auftrag'],
  Mahnung: ['mail_betreff_mahnung', 'mail_text_mahnung'],
}
const betreffFeld = (typ: VorlagenTyp) => VORLAGEN_FELDER[typ][0]
const textFeld = (typ: VorlagenTyp) => VORLAGEN_FELDER[typ][1]

/** Gespeicherte Vorlage, sonst Vorgabe. Abschlagsrechnung ohne eigene Vorlage zeigt die der Rechnung
 *  (die gilt dann auch beim Versand, Issue #609). */
function vorlageVon(data: Unternehmen, typ: VorlagenTyp): { betreff: string; text: string } {
  const eigen = (feld: keyof Unternehmen) => (data[feld] as string | null | undefined) || null
  if (typ === 'Abschlagsrechnung' && !eigen(betreffFeld(typ)) && !eigen(textFeld(typ))) {
    return vorlageVon(data, 'Rechnung')
  }
  return {
    betreff: (data[betreffFeld(typ)] as string | null | undefined) ?? VORLAGEN_DEFAULT[typ].betreff,
    text: (data[textFeld(typ)] as string | null | undefined) ?? VORLAGEN_DEFAULT[typ].text,
  }
}

function MailVorlageSektion({ data }: { data: Unternehmen }) {
  const qc = useQueryClient()
  const [aktTyp, setAktTyp] = useState<VorlagenTyp>('Rechnung')
  const def = VORLAGEN_DEFAULT[aktTyp]
  const [betreff, setBetreff] = useState(vorlageVon(data, 'Rechnung').betreff)
  const [text, setText] = useState(vorlageVon(data, 'Rechnung').text)
  const [gespeichert, setGespeichert] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const [erinnerungTage, setErinnerungTage] = useState(String(data.angebot_erinnerung_tage ?? 7))  // Issue #701
  // Issue #609: Reiter nur für eingeschaltete Funktionen (wie das Menü unter Fakturierung)
  const { data: mahnwesen } = useQuery({ queryKey: ['mahnwesen-einstellungen'], queryFn: getMahnwesenEinstellungen })

  function ladeTyp(typ: VorlagenTyp) {
    setAktTyp(typ)
    setBetreff(vorlageVon(data, typ).betreff)
    setText(vorlageVon(data, typ).text)
    setGespeichert(false)
  }

  const mut = useMutation({
    mutationFn: () => updateUnternehmen({
      [betreffFeld(aktTyp)]: betreff, [textFeld(aktTyp)]: text,
      ...(aktTyp === 'Angebotserinnerung' ? { angebot_erinnerung_tage: parseInt(erinnerungTage, 10) || 7 } : {}),
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
      setGespeichert(true)
      setFehler(null)
      setTimeout(() => setGespeichert(false), 2500)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const typen: VorlagenTyp[] = (['Rechnung', 'Abschlagsrechnung', 'Angebot', 'Angebotserinnerung', 'Proforma', 'Auftrag', 'Mahnung'] as VorlagenTyp[])
    .filter(t => t === 'Rechnung' || t === aktTyp
      || (t === 'Abschlagsrechnung' && !!data.abschlagsrechnungen_aktiv)
      || ((t === 'Angebot' || t === 'Angebotserinnerung') && !!data.angebote_aktiv)
      || (t === 'Proforma' && !!data.proforma_aktiv)
      || (t === 'Auftrag' && !!data.auftraege_aktiv)
      || (t === 'Mahnung' && !!mahnwesen?.aktiv))
  const platzhalter = aktTyp === 'Mahnung' ? PLATZHALTER_MAHNUNG : PLATZHALTER

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap gap-1">
        {typen.map(t => (
          <button key={t} onClick={() => ladeTyp(t)}
            className={`px-3 py-1.5 text-xs rounded-lg border transition-colors ${aktTyp === t ? 'bg-blue-600 text-white border-blue-600' : 'border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700'}`}>
            {t}
          </button>
        ))}
      </div>

      <div className="bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-xl p-4">
        <p className="text-sm font-medium text-blue-800 dark:text-blue-200 mb-2">Verfügbare Platzhalter</p>
        <div className="grid grid-cols-2 gap-x-6 gap-y-1">
          {platzhalter.map(p => (
            <div key={p.key} className="flex gap-2 text-xs">
              <code className="text-blue-700 dark:text-blue-300 font-mono whitespace-nowrap">{p.key}</code>
              <span className="text-blue-600 dark:text-blue-400">{p.desc}</span>
            </div>
          ))}
        </div>
      </div>

      {aktTyp === 'Abschlagsrechnung' && !data.mail_betreff_abschlag && !data.mail_text_abschlag && (
        <p className="text-xs text-slate-500 dark:text-slate-400">
          Noch keine eigene Vorlage gespeichert, deshalb gilt die Vorlage „Rechnung“. „Zurücksetzen“ setzt einen Vorschlag für Abschlagsrechnungen ein.
        </p>
      )}

      {aktTyp === 'Mahnung' && (
        <p className="text-xs text-slate-500 dark:text-slate-400">
          Gilt für den Mailversand aller Mahnstufen. Hat eine Mahnstufe unter Einstellungen → Mahnwesen eine
          eigene Betreff-Vorlage, wird diese verwendet. Der Text im Mahnungs-PDF wird dort je Stufe festgelegt.
        </p>
      )}

      {aktTyp === 'Angebotserinnerung' && (
        <div className="space-y-2">
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Für den Knopf „Erinnern“ beim Angebot. {'{gueltig_bis}'} zeigt die neue Frist, wenn du sie beim Erinnern verlängerst.
          </p>
          <Field label="Im Dashboard anzeigen ab … Tagen vor Ablauf">
            <input type="number" min={1} max={90} value={erinnerungTage}
              onChange={ev => setErinnerungTage(ev.target.value)} className={`${inputCls} w-24`} />
          </Field>
        </div>
      )}

      <Field label="Betreff">
        <input type="text" value={betreff} onChange={ev => setBetreff(ev.target.value)} className={inputCls} />
      </Field>

      <Field label="Text">
        <textarea value={text} onChange={ev => setText(ev.target.value)} rows={10} className={`${inputCls} resize-y font-mono text-xs`} />
      </Field>

      {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}

      <div className="flex items-center gap-3">
        <button type="button" onClick={() => mut.mutate()} disabled={mut.isPending}
          className="px-5 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg disabled:opacity-50 transition-colors">
          {mut.isPending ? 'Speichern…' : 'Vorlage speichern'}
        </button>
        <button type="button" onClick={() => { setBetreff(def.betreff); setText(def.text) }}
          className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300">
          Zurücksetzen
        </button>
        {gespeichert && <span className="text-sm text-green-600 dark:text-green-400">✓ Gespeichert</span>}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// SMTP-Sektion
// ---------------------------------------------------------------------------

function SmtpSektion({ data }: { data: Unternehmen }) {
  const qc = useQueryClient()
  const [aktiv, setAktiv] = useState(data.smtp_aktiv ?? false)
  const [host, setHost] = useState(data.smtp_host ?? '')
  const [port, setPort] = useState(String(data.smtp_port ?? 587))
  const [ssl, setSsl] = useState(data.smtp_ssl ?? false)
  const [user, setUser] = useState(data.smtp_user ?? '')
  const [passwort, setPasswort] = useState('')   // Security-Audit F6: nie vorbefüllt
  const [passwortEntfernen, setPasswortEntfernen] = useState(false)
  const [von, setVon] = useState(data.smtp_von_adresse ?? '')
  const [zertifikatIgnorieren, setZertifikatIgnorieren] = useState(data.smtp_zertifikat_ignorieren ?? false)
  // Issue #596: Kopie gesendeter Mails per IMAP im Ordner „Gesendet“
  const [gesendetAktiv, setGesendetAktiv] = useState(data.gesendet_imap_aktiv ?? false)
  const [gesendetHost, setGesendetHost] = useState(data.gesendet_imap_host ?? '')
  const [gesendetPort, setGesendetPort] = useState(String(data.gesendet_imap_port ?? 993))
  const [testHinweis, setTestHinweis] = useState<string | null>(null)
  const fingerprint = data.smtp_zertifikat_fingerprint
  const zertifikatZuruecksetzenMut = useMutation({
    mutationFn: () => updateUnternehmen({ smtp_zertifikat_fingerprint: null }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['unternehmen'] }),
  })
  const [testMail, setTestMail] = useState('')
  const [gespeichert, setGespeichert] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const [testStatus, setTestStatus] = useState<'idle' | 'sending' | 'ok' | 'error'>('idle')
  const [testFehler, setTestFehler] = useState<string | null>(null)

  const mut = useMutation({
    mutationFn: () => updateUnternehmen({
      smtp_aktiv: aktiv,
      smtp_host: host || null,
      smtp_port: parseInt(port) || 587,
      smtp_ssl: ssl,
      smtp_user: user || null,
      smtp_passwort: passwort || null,
      smtp_passwort_entfernen: passwortEntfernen && !passwort,
      smtp_von_adresse: von || null,
      smtp_zertifikat_ignorieren: zertifikatIgnorieren,
      gesendet_imap_aktiv: gesendetAktiv,
      gesendet_imap_host: gesendetHost.trim() || null,
      gesendet_imap_port: parseInt(gesendetPort) || 993,
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
      setPasswort('')
      setPasswortEntfernen(false)
      setGespeichert(true)
      setFehler(null)
      setTimeout(() => setGespeichert(false), 2500)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  async function handleTest() {
    if (!testMail.trim()) return
    setTestStatus('sending')
    setTestFehler(null)
    setTestHinweis(null)
    try {
      const r = await sendeTestMail(testMail.trim())
      setTestHinweis(r?.hinweis ?? null)
      setTestStatus('ok')
      if (!r?.hinweis) setTimeout(() => setTestStatus('idle'), 3000)
    } catch (e) {
      setTestStatus('error')
      setTestFehler(e instanceof Error ? e.message : 'Unbekannter Fehler')
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-3">
        <label className="relative inline-flex items-center cursor-pointer">
          <input type="checkbox" checked={aktiv} onChange={e => setAktiv(e.target.checked)} className="sr-only peer" />
          <div className="w-11 h-6 bg-slate-200 peer-focus:outline-none rounded-full peer dark:bg-slate-700 peer-checked:bg-blue-600 peer-checked:after:translate-x-full after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-5 after:w-5 after:transition-all" />
        </label>
        <span className="text-sm font-medium text-slate-700 dark:text-slate-200">SMTP-Versand aktivieren</span>
      </div>

      {aktiv && (
        <div className="space-y-4">
          <div className="grid grid-cols-3 gap-3">
            <div className="col-span-2">
              <Field label="SMTP-Server (Host)">
                <input type="text" value={host} onChange={e => setHost(e.target.value)} placeholder="smtp.gmail.com" className={inputCls} />
              </Field>
            </div>
            <Field label="Port">
              <input type="number" value={port} onChange={e => setPort(e.target.value)} placeholder="587" className={inputCls} />
            </Field>
          </div>

          <div className="flex items-center gap-3">
            <input type="checkbox" id="smtp-ssl" checked={ssl} onChange={e => setSsl(e.target.checked)} className="rounded" />
            <label htmlFor="smtp-ssl" className="text-sm text-slate-600 dark:text-slate-300">SSL (Port 465) statt STARTTLS (Port 587)</label>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <Field label="Benutzername / E-Mail">
              <input type="email" value={user} onChange={e => setUser(e.target.value)} placeholder="deine@email.de" className={inputCls} />
            </Field>
            <Field label="Passwort / App-Passwort">
              <input type="password" autoComplete="new-password" value={passwort}
                onChange={e => { setPasswort(e.target.value); setPasswortEntfernen(false) }}
                placeholder={passwortPlatzhalter(data.smtp_passwort_gesetzt, passwortEntfernen, '••••••••')} className={inputCls} />
              <GespeichertesPasswort gesetzt={data.smtp_passwort_gesetzt} neuEingegeben={!!passwort}
                entfernen={passwortEntfernen} onEntfernenChange={setPasswortEntfernen} />
            </Field>
          </div>

          <Field label={<>Absender-Adresse <span className="text-xs text-slate-400 font-normal">(optional, Standard: Benutzername)</span></>}>
            <input type="email" value={von} onChange={e => setVon(e.target.value)} placeholder="rechnungen@firma.de" className={inputCls} />
          </Field>

          <div className="bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-xl p-3 text-xs text-amber-700 dark:text-amber-300">
            <strong>Gmail:</strong> Nutze ein App-Passwort (Google-Konto → Sicherheit → 2-FA → App-Passwörter). Host: smtp.gmail.com, Port: 587 (STARTTLS).
          </div>

          <div className="flex items-start gap-3">
            <input type="checkbox" id="smtp-zertifikat-ignorieren" checked={zertifikatIgnorieren}
              onChange={e => setZertifikatIgnorieren(e.target.checked)} className="rounded mt-0.5" />
            <label htmlFor="smtp-zertifikat-ignorieren" className="text-sm text-slate-600 dark:text-slate-300">
              Selbstsigniertes Zertifikat akzeptieren
              <span className="block text-xs text-slate-400 dark:text-slate-500 font-normal mt-0.5">
                Nur aktivieren, wenn der Testversand mit „Zertifikatsprüfung fehlgeschlagen" abbricht, obwohl der
                Server vertrauenswürdig ist (z. B. durch Sicherheitssoftware, die den Datenverkehr lokal prüft).
                Beim nächsten Versand wird das Zertifikat einmalig gemerkt („Trust on First Use") – zeigt der
                Server danach jemals ein anderes Zertifikat, bricht RechnungsFee sicherheitshalber ab, bevor
                Zugangsdaten gesendet werden.
              </span>
            </label>
          </div>

          {zertifikatIgnorieren && (
            <div className="ml-7 text-xs">
              {fingerprint ? (
                <div className="flex items-center gap-2 text-slate-500 dark:text-slate-400">
                  <span>Akzeptiertes Zertifikat: <span className="font-mono">{fingerprint.slice(0, 16)}…</span></span>
                  <button type="button" onClick={() => zertifikatZuruecksetzenMut.mutate()}
                    disabled={zertifikatZuruecksetzenMut.isPending}
                    className="text-blue-600 dark:text-blue-400 hover:underline disabled:opacity-50">
                    Zurücksetzen
                  </button>
                </div>
              ) : (
                <span className="text-slate-400 dark:text-slate-500">Noch kein Zertifikat gemerkt – wird beim nächsten Testversand/Senden akzeptiert.</span>
              )}
            </div>
          )}

          <div className="border-t border-slate-100 dark:border-slate-700 pt-4 space-y-3">
            <div className="flex items-start gap-3">
              <input type="checkbox" id="gesendet-imap" checked={gesendetAktiv}
                onChange={e => {
                  setGesendetAktiv(e.target.checked)
                  if (e.target.checked && !gesendetHost && host.startsWith('smtp.')) setGesendetHost('imap.' + host.slice(5))
                }} className="rounded mt-0.5" />
              <label htmlFor="gesendet-imap" className="text-sm text-slate-600 dark:text-slate-300">
                Kopie im Ordner „Gesendet“ ablegen (IMAP)
                <span className="block text-xs text-slate-400 dark:text-slate-500 font-normal mt-0.5">
                  Wie ein Mailprogramm legt RechnungsFee nach dem Versand eine Kopie in den Ordner „Gesendet“ deines
                  Mailkontos. Benutzername und Passwort von oben werden übernommen. Bei Gmail und Outlook nicht
                  einschalten – die legen gesendete Mails selbst ab, sonst steht jede Mail doppelt da.
                </span>
              </label>
            </div>
            {gesendetAktiv && (
              <div className="ml-7 grid grid-cols-3 gap-3">
                <div className="col-span-2">
                  <Field label="IMAP-Server (Host)">
                    <input type="text" value={gesendetHost} onChange={e => setGesendetHost(e.target.value)}
                      placeholder="imap.example.de" className={inputCls} />
                  </Field>
                </div>
                <Field label="IMAP-Port">
                  <input type="number" value={gesendetPort} onChange={e => setGesendetPort(e.target.value)}
                    placeholder="993" className={inputCls} />
                </Field>
                <p className="col-span-3 text-xs text-slate-400 dark:text-slate-500 -mt-1">
                  Port 993 = SSL/TLS, Port 143 = STARTTLS. Prüfen kannst du es mit der Testmail unten.
                </p>
              </div>
            )}
          </div>

        </div>
      )}

      {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}

      <div className="flex items-center gap-3">
        <button type="button" onClick={() => mut.mutate()} disabled={mut.isPending}
          className="px-5 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg disabled:opacity-50 transition-colors">
          {mut.isPending ? 'Speichern…' : 'SMTP speichern'}
        </button>
        {gespeichert && <span className="text-sm text-green-600 dark:text-green-400">✓ Gespeichert</span>}
      </div>

      {aktiv && (
        <>
          <hr className="border-slate-100 dark:border-slate-700" />
          <p className="text-xs text-slate-500 dark:text-slate-400">Testmail erst nach dem Speichern senden.</p>
          <div className="flex gap-2 items-center">
            <input type="email" value={testMail} onChange={e => setTestMail(e.target.value)}
              placeholder="Test-Empfänger eingeben…" className={`${inputCls} flex-1`} />
            <button type="button" onClick={handleTest} disabled={!testMail.trim() || testStatus === 'sending'}
              className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 disabled:opacity-50 whitespace-nowrap">
              {testStatus === 'sending' ? 'Sende…' : '✉️ Testmail'}
            </button>
          </div>
          {testStatus === 'ok' && <p className="text-sm text-green-600 dark:text-green-400">✓ Testmail gesendet{gesendetAktiv && !testHinweis ? ' und im Ordner „Gesendet“ abgelegt' : ''}</p>}
          {testStatus === 'ok' && testHinweis && <p className="text-sm text-amber-700 dark:text-amber-300">{testHinweis}</p>}
          {testStatus === 'error' && <p className="text-sm text-red-600 dark:text-red-400">{testFehler}</p>}
        </>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Rechnungspostfach (IMAP, Issue #451)
// ---------------------------------------------------------------------------

function PostfachSektion({ data }: { data: Unternehmen }) {
  const qc = useQueryClient()
  const [aktiv, setAktiv] = useState(data.postfach_aktiv ?? false)
  const [host, setHost] = useState(data.imap_host ?? '')
  const [port, setPort] = useState(String(data.imap_port ?? 993))
  const [ssl, setSsl] = useState(data.imap_ssl ?? true)
  const [user, setUser] = useState(data.imap_user ?? '')
  const [passwort, setPasswort] = useState('')   // Security-Audit F6: nie vorbefüllt
  const [passwortEntfernen, setPasswortEntfernen] = useState(false)
  const [ordner, setOrdner] = useState(data.imap_ordner ?? 'INBOX')
  const [beimStart, setBeimStart] = useState(data.imap_beim_start ?? false)
  const [intervall, setIntervall] = useState(String(data.imap_intervall_minuten ?? 0))  // Issue #592
  const [zertifikatIgnorieren, setZertifikatIgnorieren] = useState(data.imap_zertifikat_ignorieren ?? false)
  const fingerprint = data.imap_zertifikat_fingerprint
  const [gespeichert, setGespeichert] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const [testStatus, setTestStatus] = useState<'idle' | 'laeuft' | 'ok' | 'error'>('idle')
  const [testText, setTestText] = useState<string | null>(null)

  const zertifikatZuruecksetzenMut = useMutation({
    mutationFn: () => updateUnternehmen({ imap_zertifikat_fingerprint: null }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['unternehmen'] }),
  })

  const mut = useMutation({
    mutationFn: () => updateUnternehmen({
      postfach_aktiv: aktiv,
      imap_host: host.trim() || null,
      imap_port: parseInt(port) || (ssl ? 993 : 143),
      imap_ssl: ssl,
      imap_user: user.trim() || null,
      imap_passwort: passwort || null,
      imap_passwort_entfernen: passwortEntfernen && !passwort,
      imap_ordner: ordner.trim() || 'INBOX',
      imap_beim_start: beimStart,
      imap_intervall_minuten: parseInt(intervall) || 0,
      imap_zertifikat_ignorieren: zertifikatIgnorieren,
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
      setPasswort('')
      setPasswortEntfernen(false)
      setGespeichert(true)
      setFehler(null)
      setTimeout(() => setGespeichert(false), 2500)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  async function handleTest() {
    setTestStatus('laeuft')
    setTestText(null)
    try {
      const r = await postfachTesten()
      setTestStatus('ok')
      setTestText(`Verbindung OK – Ordner „${r.ordner}" enthält ${r.anzahl_mails} Mail${r.anzahl_mails === 1 ? '' : 's'}.`)
      qc.invalidateQueries({ queryKey: ['unternehmen'] })  // ggf. neu gemerktes Zertifikat anzeigen
    } catch (e) {
      setTestStatus('error')
      setTestText(e instanceof Error ? e.message : 'Unbekannter Fehler')
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-3">
        <label className="relative inline-flex items-center cursor-pointer">
          <input type="checkbox" checked={aktiv} onChange={e => setAktiv(e.target.checked)} className="sr-only peer" />
          <div className="w-11 h-6 bg-slate-200 peer-focus:outline-none rounded-full peer dark:bg-slate-700 peer-checked:bg-blue-600 peer-checked:after:translate-x-full after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-5 after:w-5 after:transition-all" />
        </label>
        <span className="text-sm font-medium text-slate-700 dark:text-slate-200">Rechnungspostfach aktivieren</span>
      </div>

      {aktiv && (
        <div className="space-y-4">
          <p className="text-xs text-slate-500 dark:text-slate-400">
            PDF- und XML-Anhänge aus diesem Postfach landen unter <strong>Eingangsrechnungen → Postfach</strong> in einer
            Importliste. Jede Rechnung übernimmst du von dort einzeln – genau wie beim Import einer einzelnen Datei.
            Erst nach der Übernahme verschiebt RechnungsFee die Mail in den Unterordner „RechnungsFee/verarbeitet“
            (wird bei Bedarf angelegt). Verworfene Mails und Mails ohne Rechnungsanhang bleiben im Posteingang.
            Am besten ein eigenes Postfach oder einen eigenen Ordner nur für Eingangsrechnungen verwenden.
          </p>

          <div className="grid grid-cols-3 gap-3">
            <div className="col-span-2">
              <Field label="IMAP-Server (Host)">
                <input type="text" value={host} onChange={e => setHost(e.target.value)} placeholder="imap.example.de" className={inputCls} />
              </Field>
            </div>
            <Field label="Port">
              <input type="number" value={port} onChange={e => setPort(e.target.value)} placeholder="993" className={inputCls} />
            </Field>
          </div>

          <div className="flex items-center gap-3">
            <input type="checkbox" id="imap-ssl" checked={ssl}
              onChange={e => { setSsl(e.target.checked); setPort(e.target.checked ? '993' : '143') }} className="rounded" />
            <label htmlFor="imap-ssl" className="text-sm text-slate-600 dark:text-slate-300">SSL/TLS (Port 993) statt STARTTLS (Port 143)</label>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <Field label="Benutzername / E-Mail">
              <input type="text" value={user} onChange={e => setUser(e.target.value)} placeholder="rechnungen@firma.de" className={inputCls} />
            </Field>
            <Field label="Passwort / App-Passwort">
              <input type="password" autoComplete="new-password" value={passwort}
                onChange={e => { setPasswort(e.target.value); setPasswortEntfernen(false) }}
                placeholder={passwortPlatzhalter(data.imap_passwort_gesetzt, passwortEntfernen, '••••••••')} className={inputCls} />
              <GespeichertesPasswort gesetzt={data.imap_passwort_gesetzt} neuEingegeben={!!passwort}
                entfernen={passwortEntfernen} onEntfernenChange={setPasswortEntfernen} />
            </Field>
          </div>

          <Field label={<>Ordner <span className="text-xs text-slate-400 font-normal">(Standard: INBOX = Posteingang)</span></>}>
            <input type="text" value={ordner} onChange={e => setOrdner(e.target.value)} placeholder="INBOX" className={inputCls} />
          </Field>

          <div className="flex items-center gap-3">
            <input type="checkbox" id="imap-start" checked={beimStart} onChange={e => setBeimStart(e.target.checked)} className="rounded" />
            <label htmlFor="imap-start" className="text-sm text-slate-600 dark:text-slate-300">Beim Start von RechnungsFee automatisch abrufen</label>
          </div>

          <div className="flex items-center gap-3">
            <label htmlFor="imap-intervall" className="text-sm text-slate-600 dark:text-slate-300">Während RechnungsFee läuft abrufen</label>
            <select id="imap-intervall" value={intervall} onChange={e => setIntervall(e.target.value)} className={inputCls + " w-auto"}>
              <option value="0">nicht automatisch</option>
              <option value="15">alle 15 Minuten</option>
              <option value="30">alle 30 Minuten</option>
              <option value="60">alle 60 Minuten</option>
            </select>
          </div>
          <p className="text-xs text-slate-500 dark:text-slate-400 -mt-2">
            Neue Rechnungen zeigt das Dashboard an. Übernommen wird weiterhin nur, was du selbst bestätigst.
          </p>

          <div className="bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-xl p-3 text-xs text-amber-700 dark:text-amber-300">
            <strong>Microsoft-Konten (Outlook.com/Microsoft 365)</strong> werden noch nicht unterstützt – dort ist eine
            OAuth-Anmeldung vorgeschrieben. <strong>Gmail:</strong> App-Passwort verwenden, Host imap.gmail.com, Port 993.
          </div>

          <div className="flex items-start gap-3">
            <input type="checkbox" id="imap-zertifikat-ignorieren" checked={zertifikatIgnorieren}
              onChange={e => setZertifikatIgnorieren(e.target.checked)} className="rounded mt-0.5" />
            <label htmlFor="imap-zertifikat-ignorieren" className="text-sm text-slate-600 dark:text-slate-300">
              Selbstsigniertes Zertifikat akzeptieren
              <span className="block text-xs text-slate-400 dark:text-slate-500 font-normal mt-0.5">
                Nur für einen vertrauenswürdigen eigenen Mailserver, wenn der Verbindungstest mit „Zertifikatsprüfung
                fehlgeschlagen" abbricht. Das Zertifikat wird beim nächsten Abruf einmalig gemerkt – zeigt der Server
                danach ein anderes, bricht RechnungsFee ab, bevor Zugangsdaten gesendet werden.
              </span>
            </label>
          </div>

          {zertifikatIgnorieren && (
            <div className="ml-7 text-xs">
              {fingerprint ? (
                <div className="flex items-center gap-2 text-slate-500 dark:text-slate-400">
                  <span>Akzeptiertes Zertifikat: <span className="font-mono">{fingerprint.slice(0, 16)}…</span></span>
                  <button type="button" onClick={() => zertifikatZuruecksetzenMut.mutate()}
                    disabled={zertifikatZuruecksetzenMut.isPending}
                    className="text-blue-600 dark:text-blue-400 hover:underline disabled:opacity-50">
                    Zurücksetzen
                  </button>
                </div>
              ) : (
                <span className="text-slate-400 dark:text-slate-500">Noch kein Zertifikat gemerkt – wird beim nächsten Test/Abruf akzeptiert.</span>
              )}
            </div>
          )}
        </div>
      )}

      {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}

      <div className="flex items-center gap-3 flex-wrap">
        <button type="button" onClick={() => mut.mutate()} disabled={mut.isPending}
          className="px-5 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg disabled:opacity-50 transition-colors">
          {mut.isPending ? 'Speichern…' : 'Postfach speichern'}
        </button>
        {aktiv && (
          <button type="button" onClick={handleTest} disabled={testStatus === 'laeuft'}
            className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 disabled:opacity-50">
            {testStatus === 'laeuft' ? 'Prüfe…' : 'Verbindung testen'}
          </button>
        )}
        {gespeichert && <span className="text-sm text-green-600 dark:text-green-400">✓ Gespeichert</span>}
      </div>
      {aktiv && <p className="text-xs text-slate-500 dark:text-slate-400">Verbindung erst nach dem Speichern testen. Der Test ändert nichts im Postfach.</p>}
      {testStatus === 'ok' && <p className="text-sm text-green-600 dark:text-green-400">✓ {testText}</p>}
      {testStatus === 'error' && <p className="text-sm text-red-600 dark:text-red-400">{testText}</p>}
    </div>
  )
}

// ---------------------------------------------------------------------------
// helloCash-Kasse (Issue #647)
// ---------------------------------------------------------------------------

function zuordnungLesen(json: string | null | undefined): Record<string, number> {
  try {
    const d = JSON.parse(json || '{}')
    return d && typeof d === 'object' ? d : {}
  } catch {
    return {}
  }
}

function HelloCashSektion({ data }: { data: Unternehmen }) {
  const qc = useQueryClient()
  const [aktiv, setAktiv] = useState(data.hellocash_aktiv ?? false)
  const [token, setToken] = useState('')   // wie Passwörter: nie vorbefüllt
  const [tokenEntfernen, setTokenEntfernen] = useState(false)
  const [zuordnung, setZuordnung] = useState<Record<string, number>>(() => zuordnungLesen(data.hellocash_zuordnung))
  const [test, setTest] = useState<HelloCashTestErgebnis | null>(null)
  const [testLaeuft, setTestLaeuft] = useState(false)
  const [testFehler, setTestFehler] = useState<string | null>(null)
  const [gespeichert, setGespeichert] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const [zeigeUebernahme, setZeigeUebernahme] = useState(false)
  const [kundenIntervall, setKundenIntervall] = useState(String(data.hellocash_kunden_intervall ?? 0))  // Migration 236
  const [artikelAbgleich, setArtikelAbgleich] = useState(data.hellocash_artikel_abgleich ?? false)  // Migration 238
  const [zbonAb, setZbonAb] = useState(data.hellocash_zbon_ab ?? '')  // Migration 241
  const [zbonAbruf, setZbonAbruf] = useState(data.hellocash_zbon_abruf ?? 'start')
  const [zbonUhrzeit, setZbonUhrzeit] = useState(data.hellocash_zbon_uhrzeit ?? '23:30')
  const [gutscheinSatz, setGutscheinSatz] = useState(data.hellocash_gutschein_satz ? String(data.hellocash_gutschein_satz) : '')  // Migration 244
  const [zbonLaeuft, setZbonLaeuft] = useState(false)
  const [zbonFehler, setZbonFehler] = useState<string | null>(null)
  const { data: zbonErgebnis } = useQuery<HelloCashZbonAbgleich | null>({
    queryKey: HELLOCASH_ZBON_KEY, queryFn: () => null, enabled: false, staleTime: Infinity,
  })

  const { data: konten = [] } = useQuery({ queryKey: ['konten-alle'], queryFn: getKontenAlle, enabled: aktiv })
  const zielkonten = konten.filter(k => k.aktiv !== false && k.kontotyp !== 'privat')
  const hatKasse = zielkonten.some(k => k.kontoart === 'kasse')
  // Zahlungsarten aus dem letzten Test, dazu bereits zugeordnete (falls helloCash sie nicht mehr liefert)
  const zahlungsarten = Array.from(new Set([...(test?.zahlungsarten.map(z => z.name) ?? []), ...Object.keys(zuordnung)]))

  const mut = useMutation({
    mutationFn: () => updateUnternehmen({
      hellocash_aktiv: aktiv,
      hellocash_token: token.trim() || null,
      hellocash_token_entfernen: tokenEntfernen && !token.trim(),
      hellocash_zuordnung: Object.keys(zuordnung).length ? JSON.stringify(zuordnung) : null,
      hellocash_kunden_intervall: parseInt(kundenIntervall) || 0,
      hellocash_artikel_abgleich: artikelAbgleich,
      hellocash_zbon_ab: zbonAb || null,
      hellocash_zbon_abruf: zbonAbruf,
      hellocash_zbon_uhrzeit: zbonUhrzeit,
      hellocash_gutschein_satz: gutscheinSatz ? parseInt(gutscheinSatz) : null,
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
      setToken('')
      setTokenEntfernen(false)
      setGespeichert(true)
      setFehler(null)
      setTimeout(() => setGespeichert(false), 2500)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  async function handleTest() {
    setTestLaeuft(true)
    setTestFehler(null)
    try {
      setTest(await helloCashTesten())
    } catch (e) {
      setTest(null)
      setTestFehler(e instanceof Error ? e.message : 'Unbekannter Fehler')
    } finally {
      setTestLaeuft(false)
    }
  }

  async function handleZbons() {
    setZbonLaeuft(true)
    setZbonFehler(null)
    try {
      const erg = await helloCashZbonAbgleich()
      qc.setQueryData(HELLOCASH_ZBON_KEY, erg)
      if (erg.gebucht.length) qc.invalidateQueries({ queryKey: ['journal'] })
    } catch (e) {
      setZbonFehler(e instanceof Error ? e.message : 'Unbekannter Fehler')
    } finally {
      setZbonLaeuft(false)
    }
  }

  function zuordnen(name: string, kontoId: string) {
    setZuordnung(z => {
      const neu = { ...z }
      if (kontoId) neu[name] = parseInt(kontoId)
      else delete neu[name]
      return neu
    })
  }

  return (
    <div className="space-y-5">
      <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Kassensystem</h3>
      <label className="flex items-start gap-3 cursor-pointer">
        <input type="checkbox" checked={aktiv} onChange={e => setAktiv(e.target.checked)}
          className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600" />
        <div>
          <span className="text-sm font-medium text-slate-700 dark:text-slate-200">helloCash-Kasse anbinden</span>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
            Bons, Tagesabschlüsse und das Kassenbuch der Ladenkasse bleiben in helloCash. RechnungsFee übernimmt
            daraus die Tagesumsätze und die Transfers in deine Handkasse.
          </p>
        </div>
      </label>

      {aktiv && (
        <div className="space-y-4">
          <Field label={<>Token <span className="text-xs text-slate-400 font-normal">(helloCash: Kassensystem → Einstellungen → Allgemein → helloCash API, Leserechte: Zahlungsarten, Kassenbuch, Artikel, Dienstleistungen, Kunden, Rechnungen, Berichte, Mitarbeiter; schreiben: Geparkte Rechnungen, Kunden, für den Artikelabgleich auch Artikel und Dienstleistungen)</span></>}>
            <input type="password" autoComplete="new-password" value={token}
              onChange={e => { setToken(e.target.value); setTokenEntfernen(false) }}
              placeholder={passwortPlatzhalter(data.hellocash_token_gesetzt, tokenEntfernen, '••••••••')} className={inputCls} />
            <GespeichertesPasswort gesetzt={data.hellocash_token_gesetzt} neuEingegeben={!!token}
              entfernen={tokenEntfernen} onEntfernenChange={setTokenEntfernen} />
          </Field>

          {!hatKasse && (
            <p className="text-xs text-amber-700 dark:text-amber-300">
              Lege die Ladenkasse unter <Link to="/konten" className="underline">Konten</Link> mit der Kontoart „Kasse“ an.
              Sie bekommt eine eigene DATEV-Nummer und bleibt getrennt vom Kassenbuch deiner Handkasse.
            </p>
          )}

          {zahlungsarten.length > 0 && (
            <div className="space-y-2">
              <p className="text-sm font-medium text-slate-700 dark:text-slate-200">Zahlungsarten zuordnen</p>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Bar gehört auf die Ladenkasse, Kartenzahlungen auf das Konto des Zahlungsdienstleisters (z. B. SumUp).
              </p>
              {zahlungsarten.map(name => (
                <div key={name} className="grid grid-cols-2 gap-3 items-center">
                  <span className="text-sm text-slate-700 dark:text-slate-200">
                    {name}
                    {test && !test.zahlungsarten.some(z => z.name === name) && (
                      <span className="text-xs text-slate-400 dark:text-slate-500"> (in helloCash inaktiv)</span>
                    )}
                  </span>
                  <select value={zuordnung[name] ?? ''} onChange={e => zuordnen(name, e.target.value)}
                    aria-label={`Konto für ${name}`} className={inputCls}>
                    <option value="">– nicht zugeordnet –</option>
                    <option value="0">nicht buchen (z. B. Rechnung, Gutschein)</option>
                    {zielkonten.map(k => <option key={k.id} value={k.id}>{k.name}</option>)}
                  </select>
                </div>
              ))}
            </div>
          )}

          <div className="space-y-2">
            <div className="flex items-center gap-3 flex-wrap">
              <label className="text-sm text-slate-600 dark:text-slate-300">Z-Bons als Tagesumsatz buchen ab</label>
              <DateInput value={zbonAb} onChange={setZbonAb} className={inputCls + " w-36"} />
              {zbonAb && (
                <>
                  <select value={zbonAbruf} onChange={e => setZbonAbruf(e.target.value)}
                    aria-label="Wann Z-Bons abgeholt werden" className={inputCls + " w-auto"}>
                    <option value="start">beim Start</option>
                    <option value="15">beim Start und alle 15 Minuten</option>
                    <option value="30">beim Start und alle 30 Minuten</option>
                    <option value="60">beim Start und alle 60 Minuten</option>
                    <option value="uhrzeit">beim Start und täglich um</option>
                  </select>
                  {zbonAbruf === 'uhrzeit' && (
                    <input type="time" value={zbonUhrzeit} onChange={e => setZbonUhrzeit(e.target.value)}
                      aria-label="Uhrzeit für den Z-Bon-Abruf" className={inputCls + " w-28"} />
                  )}
                </>
              )}
            </div>
            {zbonAb && (
              <div className="flex items-center gap-3 flex-wrap">
                <label htmlFor="hellocash-gutschein" className="text-sm text-slate-600 dark:text-slate-300">
                  Gutscheinverkauf (im Z-Bon zu 0 %)
                </label>
                <select id="hellocash-gutschein" value={gutscheinSatz} onChange={e => setGutscheinSatz(e.target.value)}
                  className={inputCls + " w-auto"}>
                  <option value="">nicht buchen, nur Hinweis</option>
                  <option value="19">als Einzweckgutschein mit 19 % buchen</option>
                  <option value="7">als Einzweckgutschein mit 7 % buchen</option>
                </select>
              </div>
            )}
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Je Z-Bon eine Einnahme je Zahlungsart und Steuersatz, auf das zugeordnete Konto. Entnahmen und Einlagen aus dem helloCash-Kassenbuch werden als Umbuchung zur Handkasse bzw. als Privatentnahme/-einlage gebucht, der Kassenstand wird mit helloCash verglichen. Leer = aus. Ältere Z-Bons
              werden nie gebucht. Passt etwas nicht (z. B. Zahlungsart ohne Konto), bleibt der Z-Bon offen und wird beim
              nächsten Abruf erneut versucht. Einzweckgutschein (z. B. nur für Dienstleistungen zu 19 %): Einnahme beim
              Verkauf, die Zahlungsart „Gutschein“ bei der Einlösung dann auf „nicht buchen“ stellen.
            </p>
            {data.hellocash_aktiv && data.hellocash_token_gesetzt && data.hellocash_zbon_ab && (
              <button type="button" onClick={handleZbons} disabled={zbonLaeuft}
                className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 disabled:opacity-50">
                {zbonLaeuft ? 'Buche…' : 'Z-Bons jetzt buchen'}
              </button>
            )}
            {zbonFehler && <p className="text-sm text-red-600 dark:text-red-400">{zbonFehler}</p>}
            {zbonErgebnis && <ZbonErgebnis erg={zbonErgebnis} />}
          </div>

          <div className="space-y-1">
            <div className="flex items-center gap-3 flex-wrap">
              <label htmlFor="hellocash-kunden-intervall" className="text-sm text-slate-600 dark:text-slate-300">
                Mit helloCash abgleichen
              </label>
              <select id="hellocash-kunden-intervall" value={kundenIntervall} onChange={e => setKundenIntervall(e.target.value)}
                className={inputCls + " w-auto"}>
                <option value="0">nicht automatisch</option>
                <option value="15">beim Start und alle 15 Minuten</option>
                <option value="30">beim Start und alle 30 Minuten</option>
                <option value="60">beim Start und alle 60 Minuten</option>
              </select>
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Eindeutig neue Kunden werden angelegt. Ähnelt ein Eintrag einem vorhandenen Kunden, entscheidest du unter
              Kunden → „Aus helloCash“, dort auch jederzeit von Hand.
            </p>
          </div>

          <label className="flex items-start gap-3 cursor-pointer">
            <input type="checkbox" checked={artikelAbgleich} onChange={e => setArtikelAbgleich(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600" />
            <div>
              <span className="text-sm font-medium text-slate-700 dark:text-slate-200">Artikel, Dienstleistungen und Bestand abgleichen</span>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Du pflegst Artikel, Dienstleistungen und Warengruppen in RechnungsFee, sie werden in helloCash angelegt und
                geändert. Verkäufe an der Kasse mindern den Bestand in RechnungsFee, Wareneingang und Rechnungen den Bestand
                in helloCash. Änderungen direkt in helloCash zeigt RechnungsFee unter Artikel → „helloCash“ zur Entscheidung.
              </p>
            </div>
          </label>
          {artikelAbgleich && !data.hellocash_artikel_abgleich && (
            <p className="text-xs text-amber-700 dark:text-amber-300">
              Beim ersten Abgleich legt RechnungsFee alle aktiven Artikel und Dienstleistungen, die noch nicht mit helloCash
              verknüpft sind, dort an. Übernimm vorhandene helloCash-Artikel deshalb vorher mit „Stammdaten übernehmen“.
            </p>
          )}
        </div>
      )}

      {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}

      <div className="flex items-center gap-3 flex-wrap">
        <button type="button" onClick={() => mut.mutate()} disabled={mut.isPending}
          className="px-5 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg disabled:opacity-50 transition-colors">
          {mut.isPending ? 'Speichern…' : 'Kasse speichern'}
        </button>
        {aktiv && data.hellocash_aktiv && data.hellocash_token_gesetzt && (
          <button type="button" onClick={handleTest} disabled={testLaeuft}
            className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 disabled:opacity-50">
            {testLaeuft ? 'Prüfe…' : 'Verbindung testen'}
          </button>
        )}
        {aktiv && data.hellocash_aktiv && data.hellocash_token_gesetzt && (
          <button type="button" onClick={() => setZeigeUebernahme(true)}
            className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300">
            Stammdaten übernehmen
          </button>
        )}
        {gespeichert && <span className="text-sm text-green-600 dark:text-green-400">✓ Gespeichert</span>}
      </div>
      {aktiv && !data.hellocash_token_gesetzt && (
        <p className="text-xs text-slate-500 dark:text-slate-400">Nach dem Speichern des Tokens kannst du die Verbindung testen.</p>
      )}
      {test && (
        <p className="text-sm text-green-600 dark:text-green-400">
          ✓ Verbindung OK – {test.zahlungsarten.length} Zahlungsart{test.zahlungsarten.length === 1 ? '' : 'en'} gefunden
          {test.kassensaldo != null && <>, Kassenstand in helloCash {parseFloat(test.kassensaldo).toLocaleString('de-DE', { style: 'currency', currency: 'EUR' })}</>}.
        </p>
      )}
      {testFehler && <p className="text-sm text-red-600 dark:text-red-400">{testFehler}</p>}
      {zeigeUebernahme && (
        <HelloCashUebernahmeDialog lagerfuehrung={!!data.lagerführung_aktiv} onSchliessen={() => setZeigeUebernahme(false)} />
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Mollie-Abrechnungen (Migration 242)
// ---------------------------------------------------------------------------

function MollieSektion({ data }: { data: Unternehmen }) {
  const qc = useQueryClient()
  const [aktiv, setAktiv] = useState(data.mollie_aktiv ?? false)
  const [token, setToken] = useState('')
  const [tokenEntfernen, setTokenEntfernen] = useState(false)
  const [kontoId, setKontoId] = useState(data.mollie_konto_id ? String(data.mollie_konto_id) : '')
  const [ab, setAb] = useState(data.mollie_ab ?? '')
  const [gespeichert, setGespeichert] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const [laeuft, setLaeuft] = useState(false)
  const [meldung, setMeldung] = useState<string | null>(null)
  const { data: konten = [] } = useQuery({ queryKey: ['konten-alle'], queryFn: getKontenAlle, enabled: aktiv })
  const dienstleister = konten.filter(k => k.aktiv !== false && k.kontoart === 'zahlungsdienstleister')
  const { data: erg } = useQuery<MollieAbgleich | null>({
    queryKey: MOLLIE_KEY, queryFn: () => null, enabled: false, staleTime: Infinity,
  })
  const bereit = aktiv && data.mollie_aktiv && data.mollie_token_gesetzt

  const mut = useMutation({
    mutationFn: () => updateUnternehmen({
      mollie_aktiv: aktiv,
      mollie_token: token.trim() || null,
      mollie_token_entfernen: tokenEntfernen && !token.trim(),
      mollie_konto_id: kontoId ? parseInt(kontoId) : null,
      mollie_ab: ab || null,
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
      setToken('')
      setTokenEntfernen(false)
      setGespeichert(true)
      setFehler(null)
      setTimeout(() => setGespeichert(false), 2500)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  async function ausfuehren(was: 'test' | 'buchen') {
    setLaeuft(true)
    setMeldung(null)
    setFehler(null)
    try {
      if (was === 'test') {
        const t = await mollieTesten()
        setMeldung(`✓ Verbindung OK – ${t.abrechnungen} Abrechnung${t.abrechnungen === 1 ? '' : 'en'} gefunden` +
          (t.letzte ? `, letzte Auszahlung am ${new Date(t.letzte + 'T00:00:00').toLocaleDateString('de-DE')}.` : '.'))
      } else {
        const e = await mollieAbgleich()
        qc.setQueryData(MOLLIE_KEY, e)
        if (e.gebucht.length) qc.invalidateQueries({ queryKey: ['journal'] })
      }
    } catch (e) {
      setFehler(e instanceof Error ? e.message : 'Unbekannter Fehler')
    } finally {
      setLaeuft(false)
    }
  }

  return (
    <div className="space-y-4">
      <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Mollie</h3>
      <label className="flex items-start gap-3 cursor-pointer">
        <input type="checkbox" checked={aktiv} onChange={e => setAktiv(e.target.checked)}
          className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600" />
        <div>
          <span className="text-sm font-medium text-slate-700 dark:text-slate-200">Mollie-Abrechnungen buchen</span>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
            Je Auszahlung bucht RechnungsFee die Gebühren als Ausgabe und die Auszahlung als Geldtransit vom Mollie-Konto.
            Den Zahlungseingang auf der Bank buchst du im Bank-Abgleich als Umbuchung.
          </p>
        </div>
      </label>
      {aktiv && (
        <div className="space-y-3">
          <Field label={<>Zugriffstoken <span className="text-xs text-slate-400 font-normal">(Mollie: Entwickler → API-Schlüssel → erweitertes Zugriffstoken, ohne Profil, Modus Live, Berechtigung Settlements API lesen; beginnt mit „access_“)</span></>}>
            <input type="password" autoComplete="new-password" value={token}
              onChange={e => { setToken(e.target.value); setTokenEntfernen(false) }}
              placeholder={passwortPlatzhalter(data.mollie_token_gesetzt, tokenEntfernen, '••••••••')} className={inputCls} />
            <GespeichertesPasswort gesetzt={data.mollie_token_gesetzt} neuEingegeben={!!token}
              entfernen={tokenEntfernen} onEntfernenChange={setTokenEntfernen} />
          </Field>
          <div className="grid grid-cols-2 gap-3 items-center">
            <span className="text-sm text-slate-600 dark:text-slate-300">Mollie-Konto</span>
            <select value={kontoId} onChange={e => setKontoId(e.target.value)} aria-label="Mollie-Konto" className={inputCls}>
              <option value="">– bitte wählen –</option>
              {dienstleister.map(k => <option key={k.id} value={k.id}>{k.name}</option>)}
            </select>
            <span className="text-sm text-slate-600 dark:text-slate-300">Abrechnungen buchen ab</span>
            <DateInput value={ab} onChange={setAb} className={inputCls} />
          </div>
          {!dienstleister.length && (
            <p className="text-xs text-amber-700 dark:text-amber-300">
              Lege unter <Link to="/konten" className="underline">Konten</Link> ein Konto mit der Kontoart „Zahlungsdienstleister“ für Mollie an.
            </p>
          )}
        </div>
      )}
      {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}
      <div className="flex items-center gap-3 flex-wrap">
        <button type="button" onClick={() => mut.mutate()} disabled={mut.isPending}
          className="px-5 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg disabled:opacity-50 transition-colors">
          {mut.isPending ? 'Speichern…' : 'Mollie speichern'}
        </button>
        {bereit && (
          <button type="button" onClick={() => ausfuehren('test')} disabled={laeuft}
            className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 disabled:opacity-50">
            Verbindung testen
          </button>
        )}
        {bereit && data.mollie_ab && data.mollie_konto_id && (
          <button type="button" onClick={() => ausfuehren('buchen')} disabled={laeuft}
            className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 disabled:opacity-50">
            {laeuft ? 'Läuft…' : 'Abrechnungen jetzt buchen'}
          </button>
        )}
        {gespeichert && <span className="text-sm text-green-600 dark:text-green-400">✓ Gespeichert</span>}
      </div>
      {meldung && <p className="text-sm text-green-600 dark:text-green-400">{meldung}</p>}
      {erg && <MollieErgebnis erg={erg} />}
    </div>
  )
}

// ---------------------------------------------------------------------------
// SumUp-Auszahlungen (Migration 243) – Stufe 1: Zugang und Verbindungstest
// ---------------------------------------------------------------------------

function SumupSektion({ data }: { data: Unternehmen }) {
  const qc = useQueryClient()
  const [aktiv, setAktiv] = useState(data.sumup_aktiv ?? false)
  const [token, setToken] = useState('')
  const [tokenEntfernen, setTokenEntfernen] = useState(false)
  const [kontoId, setKontoId] = useState(data.sumup_konto_id ? String(data.sumup_konto_id) : '')
  const [ab, setAb] = useState(data.sumup_ab ?? '')
  const [gespeichert, setGespeichert] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const [laeuft, setLaeuft] = useState(false)
  const [meldung, setMeldung] = useState<string | null>(null)
  const { data: konten = [] } = useQuery({ queryKey: ['konten-alle'], queryFn: getKontenAlle, enabled: aktiv })
  const dienstleister = konten.filter(k => k.aktiv !== false && k.kontoart === 'zahlungsdienstleister')
  const { data: erg } = useQuery<MollieAbgleich | null>({
    queryKey: SUMUP_KEY, queryFn: () => null, enabled: false, staleTime: Infinity,
  })

  async function buchen() {
    setLaeuft(true)
    setMeldung(null)
    setFehler(null)
    try {
      const e = await sumupAbgleich()
      qc.setQueryData(SUMUP_KEY, e)
      if (e.gebucht.length) qc.invalidateQueries({ queryKey: ['journal'] })
    } catch (e) {
      setFehler(e instanceof Error ? e.message : 'Unbekannter Fehler')
    } finally {
      setLaeuft(false)
    }
  }

  const mut = useMutation({
    mutationFn: () => updateUnternehmen({
      sumup_aktiv: aktiv,
      sumup_token: token.trim() || null,
      sumup_token_entfernen: tokenEntfernen && !token.trim(),
      sumup_konto_id: kontoId ? parseInt(kontoId) : null,
      sumup_ab: ab || null,
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
      setToken('')
      setTokenEntfernen(false)
      setGespeichert(true)
      setFehler(null)
      setTimeout(() => setGespeichert(false), 2500)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  async function testen() {
    setLaeuft(true)
    setMeldung(null)
    setFehler(null)
    try {
      const t = await sumupTesten()
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
      setMeldung(`✓ Verbindung OK – Händlernummer ${t.haendler}, ${t.auszahlungen} Auszahlung${t.auszahlungen === 1 ? '' : 'en'} in den letzten 31 Tagen` +
        (t.letzte ? `, letzte am ${new Date(t.letzte + 'T00:00:00').toLocaleDateString('de-DE')}.` : '.'))
    } catch (e) {
      setFehler(e instanceof Error ? e.message : 'Unbekannter Fehler')
    } finally {
      setLaeuft(false)
    }
  }

  return (
    <div className="space-y-4">
      <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">SumUp</h3>
      <label className="flex items-start gap-3 cursor-pointer">
        <input type="checkbox" checked={aktiv} onChange={e => setAktiv(e.target.checked)}
          className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600" />
        <div>
          <span className="text-sm font-medium text-slate-700 dark:text-slate-200">SumUp-Auszahlungen buchen</span>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
            Je Auszahlung bucht RechnungsFee die Gebühren als Ausgabe und die Auszahlung als Geldtransit vom SumUp-Konto.
            Den Zahlungseingang auf der Bank erkennt der Bank-Import und bucht ihn als Umbuchung.
          </p>
        </div>
      </label>
      {aktiv && (
        <div className="space-y-3">
          <Field label={<>API-Schlüssel <span className="text-xs text-slate-400 font-normal">(me.sumup.com → Einstellungen → Für Entwickler → Toolkit → API-Schlüssel. Er hat bei SumUp immer vollen Zugriff, behandle ihn wie ein Passwort. RechnungsFee liest damit nur.)</span></>}>
            <input type="password" autoComplete="new-password" value={token}
              onChange={e => { setToken(e.target.value); setTokenEntfernen(false) }}
              placeholder={passwortPlatzhalter(data.sumup_token_gesetzt, tokenEntfernen, '••••••••')} className={inputCls} />
            <GespeichertesPasswort gesetzt={data.sumup_token_gesetzt} neuEingegeben={!!token}
              entfernen={tokenEntfernen} onEntfernenChange={setTokenEntfernen} />
          </Field>
          <div className="grid grid-cols-2 gap-3 items-center">
            <span className="text-sm text-slate-600 dark:text-slate-300">SumUp-Konto</span>
            <select value={kontoId} onChange={e => setKontoId(e.target.value)} aria-label="SumUp-Konto" className={inputCls}>
              <option value="">– bitte wählen –</option>
              {dienstleister.map(k => <option key={k.id} value={k.id}>{k.name}</option>)}
            </select>
            <span className="text-sm text-slate-600 dark:text-slate-300">Auszahlungen buchen ab</span>
            <DateInput value={ab} onChange={setAb} className={inputCls} />
          </div>
          {data.sumup_haendler && (
            <p className="text-xs text-slate-500 dark:text-slate-400">Händlernummer: {data.sumup_haendler}</p>
          )}
        </div>
      )}
      {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}
      <div className="flex items-center gap-3 flex-wrap">
        <button type="button" onClick={() => mut.mutate()} disabled={mut.isPending}
          className="px-5 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg disabled:opacity-50 transition-colors">
          {mut.isPending ? 'Speichern…' : 'SumUp speichern'}
        </button>
        {aktiv && data.sumup_aktiv && data.sumup_token_gesetzt && (
          <button type="button" onClick={testen} disabled={laeuft}
            className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 disabled:opacity-50">
            {laeuft ? 'Prüfe…' : 'Verbindung testen'}
          </button>
        )}
        {aktiv && data.sumup_aktiv && data.sumup_token_gesetzt && data.sumup_ab && data.sumup_konto_id && (
          <button type="button" onClick={buchen} disabled={laeuft}
            className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 disabled:opacity-50">
            {laeuft ? 'Läuft…' : 'Auszahlungen jetzt buchen'}
          </button>
        )}
        {gespeichert && <span className="text-sm text-green-600 dark:text-green-400">✓ Gespeichert</span>}
      </div>
      {meldung && <p className="text-sm text-green-600 dark:text-green-400">{meldung}</p>}
      {erg && <MollieErgebnis erg={erg} wort="Auszahlung" />}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Mail-Signatur-Sektion
// ---------------------------------------------------------------------------

const DEFAULT_SIGNATUR = (firmenname: string) =>
  `--\n${firmenname}`

function mdToHtml(text: string, bildUrls: Record<string, string> = {}): string {
  return text
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*(.+?)\*/g, '<em>$1</em>')
    .replace(/`(.+?)`/g, '<code style="background:#f1f5f9;padding:1px 4px;border-radius:3px;font-size:0.9em">$1</code>')
    // Issue #653: Firmenlogo und hochgeladene Bilder – in der Mail eingebettet, hier über die Backend-Adresse
    .replace(/!\[([^\]]*)\]\((logo|bild:[A-Za-z0-9_.-]+)\)/g, (_m, alt: string, ref: string) => bildUrls[ref]
      ? `<img src="${bildUrls[ref]}" alt="${alt}" style="${ref === 'logo' ? 'height:60px;width:auto' : 'max-width:200px'};vertical-align:middle">`
      : '')
    .replace(/!\[([^\]]*)\]\(([^)]+)\)/g, '<img src="$2" alt="$1" style="max-width:200px;vertical-align:middle">')
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" style="color:#2563eb">$1</a>')
    .replace(/\n/g, '<br>')
}

const MD_CHEATSHEET = [
  { syntax: '**fett**',         ergebnis: 'fett' },
  { syntax: '*kursiv*',         ergebnis: 'kursiv' },
  { syntax: '`code`',           ergebnis: 'code' },
  { syntax: '[Text](URL)',       ergebnis: 'Link' },
  { syntax: '![alt](bild-url)', ergebnis: 'Bild aus dem Netz' },
  { syntax: '![Firmenlogo](logo)', ergebnis: 'Firmenlogo, eingebettet (Gebäude-Symbol)' },
  { syntax: '![name](bild:datei.png)', ergebnis: 'eigenes Bild, eingebettet (Bild-Symbol)' },
]

function SignaturSektion({ data }: { data: Unternehmen }) {
  const qc = useQueryClient()
  const [signatur, setSignatur] = useState(
    data.mail_signatur ?? DEFAULT_SIGNATUR(data.firmenname)
  )
  const [gespeichert, setGespeichert] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const [zeigHilfe, setZeigHilfe] = useState(false)
  // Issue #653: Adressen für Logo und Signaturbilder in der Vorschau (signiert, wie beim Logo)
  const [bildUrls, setBildUrls] = useState<Record<string, string>>({})
  useEffect(() => {
    const refs = [...new Set([...signatur.matchAll(/!\[[^\]]*\]\((logo|bild:[A-Za-z0-9_.-]+)\)/g)].map(m => m[1]))]
      .filter(r => !(r in bildUrls) && (r !== 'logo' || data.logo_pfad))
    if (!refs.length) return
    let aktiv = true
    Promise.all(refs.map(async r => [r, r === 'logo' ? await getLogoUrl(Date.now()) : await getSignaturBildUrl(r.slice(5))] as const))
      .then(paare => { if (aktiv) setBildUrls(alt => ({ ...alt, ...Object.fromEntries(paare) })) })
      .catch(() => { /* Vorschau ohne Bild */ })
    return () => { aktiv = false }
  }, [signatur, data.logo_pfad, bildUrls])

  const mut = useMutation({
    mutationFn: () => updateUnternehmen({ mail_signatur: signatur }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
      setGespeichert(true)
      setFehler(null)
      setTimeout(() => setGespeichert(false), 2500)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">Signatur-Text</label>
            <button
              type="button"
              onClick={() => setZeigHilfe(v => !v)}
              className="text-xs text-blue-600 dark:text-blue-400 hover:underline"
            >
              {zeigHilfe ? 'Hilfe ausblenden' : 'Markdown-Hilfe'}
            </button>
          </div>
          {zeigHilfe && (
            <div className="rounded-lg bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-3">
              <p className="text-xs font-medium text-slate-500 dark:text-slate-400 mb-2">Markdown-Syntax</p>
              <table className="w-full text-xs">
                <tbody>
                  {MD_CHEATSHEET.map(r => (
                    <tr key={r.syntax} className="border-t border-slate-100 dark:border-slate-800 first:border-0">
                      <td className="py-1 pr-3 font-mono text-slate-600 dark:text-slate-300">{r.syntax}</td>
                      <td className="py-1 text-slate-400 dark:text-slate-500">→ {r.ergebnis}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="text-xs text-slate-400 dark:text-slate-500 mt-2">HTML-Tags wie <code className="font-mono">&lt;pre&gt;</code> werden ebenfalls unterstützt.</p>
            </div>
          )}
          <MarkdownTextfeld
            value={signatur}
            onChange={setSignatur}
            links
            logo={!!data.logo_pfad}
            bildHochladen={async datei => (await uploadSignaturBild(datei)).markdown}
            aria-label="Signatur-Text"
            rows={8}
            className={`${inputCls} resize-y font-mono text-xs`}
            placeholder={DEFAULT_SIGNATUR(data.firmenname)}
          />
        </div>

        <div className="space-y-2">
          <p className="text-sm font-medium text-slate-700 dark:text-slate-200">Vorschau (HTML-Mail)</p>
          <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-4 min-h-32 text-xs text-slate-700 dark:text-slate-300">
            {signatur
              ? <div dangerouslySetInnerHTML={{ __html: mdToHtml(signatur, bildUrls) }} />
              : <span className="text-slate-300 dark:text-slate-600 italic">Noch kein Text eingegeben</span>
            }
          </div>
        </div>
      </div>

      {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}

      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={() => mut.mutate()}
          disabled={mut.isPending}
          className="px-5 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg disabled:opacity-50 transition-colors"
        >
          {mut.isPending ? 'Speichern…' : 'Signatur speichern'}
        </button>
        <button
          type="button"
          onClick={() => setSignatur(DEFAULT_SIGNATUR(data.firmenname))}
          className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300"
        >
          Zurücksetzen
        </button>
        {gespeichert && <span className="text-sm text-green-600 dark:text-green-400">✓ Gespeichert</span>}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Thunderbird-Versand (Issue #147; seit #477 auch Angebote, Aufträge und Proforma samt Dokumentenpaket)
// ---------------------------------------------------------------------------

function ThunderbirdSektion({ data }: { data: Unternehmen }) {
  const qc = useQueryClient()
  const [aktiv, setAktiv] = useState(data.thunderbird_aktiv ?? false)
  const [gespeichert, setGespeichert] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)

  const mut = useMutation({
    mutationFn: () => updateUnternehmen({ thunderbird_aktiv: aktiv }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
      setGespeichert(true)
      setFehler(null)
      setTimeout(() => setGespeichert(false), 2500)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  if (!isTauri()) return null

  return (
    <div className="space-y-3">
      <label className="flex items-start gap-3 cursor-pointer">
        <input
          type="checkbox"
          checked={aktiv}
          onChange={ev => setAktiv(ev.target.checked)}
          className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
        />
        <div>
          <span className="text-sm font-medium text-slate-700 dark:text-slate-200">
            Thunderbird für den Mailversand nutzen (Rechnungen, Angebote, Aufträge, Proforma, Mahnungen, Kontoauszüge, Buchungsbelege)
          </span>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
            Hat Vorrang vor SMTP. RechnungsFee öffnet ein vorausgefülltes Thunderbird-Compose-Fenster (Empfänger, Betreff, Text, PDF-Anhang und ggf. das Dokumentenpaket) – den eigentlichen Versand inklusive eigener Signatur, Regeln und ggf. eingerichteter Verschlüsselung übernimmt Thunderbird unverändert wie bei jeder anderen Mail. Mahnungen laufen weiterhin über SMTP bzw. das Standard-Mailprogramm.
          </p>
        </div>
      </label>
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={() => mut.mutate()}
          disabled={mut.isPending}
          className="px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50"
        >
          {mut.isPending ? 'Wird gespeichert…' : 'Speichern'}
        </button>
        {gespeichert && <span className="text-sm text-green-600 dark:text-green-400">✓ Gespeichert</span>}
        {fehler && <span className="text-sm text-red-600 dark:text-red-400">{fehler}</span>}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// E-Mail-Tab (Vorlage + Signatur kombiniert)
// ---------------------------------------------------------------------------

function EmailSektion({ data }: { data: Unternehmen }) {
  return (
    <div className="space-y-8">
      <div className="space-y-1">
        <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Rechnungspostfach (IMAP)</h3>
        <p className="text-xs text-slate-400 dark:text-slate-500">Eingangsrechnungen direkt aus einem Mailpostfach übernehmen.</p>
      </div>
      <PostfachSektion data={data} />

      <hr className="border-slate-100 dark:border-slate-700" />

      <div className="space-y-1">
        <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">SMTP-Versand</h3>
        <p className="text-xs text-slate-400 dark:text-slate-500">Direkt aus RechnungsFee versenden – mit PDF-Anhang und Dokumentenpaketen.</p>
      </div>
      <SmtpSektion data={data} />

      {isTauri() && (
        <>
          <hr className="border-slate-100 dark:border-slate-700" />
          <div className="space-y-1">
            <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Thunderbird-Versand</h3>
          </div>
          <ThunderbirdSektion data={data} />
        </>
      )}

      <hr className="border-slate-100 dark:border-slate-700" />

      <div className="space-y-1">
        <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Mail-Vorlagen</h3>
        <p className="text-xs text-slate-400 dark:text-slate-500">Betreff und Text für jeden Dokumenttyp separat konfigurierbar.</p>
      </div>
      <MailVorlageSektion data={data} />

      <hr className="border-slate-100 dark:border-slate-700" />

      <div className="space-y-1">
        <h3 className="text-sm font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">Mail-Signatur</h3>
        <p className="text-xs text-slate-400 dark:text-slate-500">Wird automatisch unter jede ausgehende E-Mail gesetzt (Markdown wird als HTML gerendert).</p>
      </div>
      <SignaturSektion data={data} />
    </div>
  )
}

// ---------------------------------------------------------------------------
// Digitale Unterschrift
// ---------------------------------------------------------------------------

function UnterschriftModal({ onSpeichern, onAbbrechen }: {
  onSpeichern: (bild: string) => void
  onAbbrechen: () => void
}) {
  const [modus, setModus] = useState<'zeichnen' | 'hochladen'>('zeichnen')

  const canvasRef = useRef<HTMLCanvasElement>(null)
  const letzterPunkt = useRef<{ x: number; y: number } | null>(null)
  const [zeichnen, setZeichnen] = useState(false)
  const [hatInhalt, setHatInhalt] = useState(false)

  useEffect(() => {
    if (modus !== 'zeichnen') return
    const canvas = canvasRef.current
    if (!canvas) return
    const dpr = window.devicePixelRatio || 1
    const size = canvas.offsetWidth
    canvas.width = size * dpr
    canvas.height = Math.round(size * 0.55 * dpr)
    const ctx = canvas.getContext('2d')!
    ctx.scale(dpr, dpr)
    ctx.lineWidth = 3
    ctx.lineCap = 'round'
    ctx.lineJoin = 'round'
    ctx.strokeStyle = '#1e293b'
  }, [modus])

  function getPos(e: React.MouseEvent<HTMLCanvasElement> | React.TouchEvent<HTMLCanvasElement>) {
    const canvas = canvasRef.current!
    const rect = canvas.getBoundingClientRect()
    if ('touches' in e) {
      return { x: e.touches[0].clientX - rect.left, y: e.touches[0].clientY - rect.top }
    }
    return { x: e.clientX - rect.left, y: e.clientY - rect.top }
  }

  function startZeichnen(e: React.MouseEvent<HTMLCanvasElement> | React.TouchEvent<HTMLCanvasElement>) {
    e.preventDefault()
    const pos = getPos(e)
    letzterPunkt.current = pos
    const ctx = canvasRef.current!.getContext('2d')!
    ctx.beginPath()
    ctx.moveTo(pos.x, pos.y)
    setZeichnen(true)
  }

  function weiterZeichnen(e: React.MouseEvent<HTMLCanvasElement> | React.TouchEvent<HTMLCanvasElement>) {
    e.preventDefault()
    if (!zeichnen || !letzterPunkt.current) return
    const ctx = canvasRef.current!.getContext('2d')!
    const curr = getPos(e)
    const prev = letzterPunkt.current
    const mid = { x: (prev.x + curr.x) / 2, y: (prev.y + curr.y) / 2 }
    ctx.quadraticCurveTo(prev.x, prev.y, mid.x, mid.y)
    ctx.stroke()
    ctx.beginPath()
    ctx.moveTo(mid.x, mid.y)
    letzterPunkt.current = curr
    setHatInhalt(true)
  }

  function stopZeichnen() { setZeichnen(false); letzterPunkt.current = null }

  function leeren() {
    const canvas = canvasRef.current!
    const dpr = window.devicePixelRatio || 1
    canvas.getContext('2d')!.clearRect(0, 0, canvas.width / dpr, canvas.height / dpr)
    setHatInhalt(false)
  }

  function uebernehmenZeichnen() {
    const canvas = canvasRef.current!
    const out = document.createElement('canvas')
    out.width = canvas.width; out.height = canvas.height
    const ctx = out.getContext('2d')!
    ctx.fillStyle = '#ffffff'
    ctx.fillRect(0, 0, out.width, out.height)
    ctx.drawImage(canvas, 0, 0)
    onSpeichern(out.toDataURL('image/png'))
  }

  const fileRef = useRef<HTMLInputElement>(null)
  const [uploadVorschau, setUploadVorschau] = useState<string | null>(null)
  const [uploadFehler, setUploadFehler] = useState<string | null>(null)

  function handleDatei(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    if (!file) return
    if (!file.type.match(/^image\/(jpeg|png|webp)$/)) {
      setUploadFehler('Nur JPG, PNG oder WebP erlaubt.')
      return
    }
    const reader = new FileReader()
    reader.onload = (ev) => { setUploadVorschau(ev.target?.result as string); setUploadFehler(null) }
    reader.readAsDataURL(file)
    e.target.value = ''
  }

  const tabCls = (aktiv: boolean) =>
    `px-4 py-2 text-sm font-medium rounded-lg transition-colors ${aktiv
      ? 'bg-blue-600 text-white'
      : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700'}`

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div className="bg-white dark:bg-slate-800 rounded-2xl shadow-xl w-full max-w-lg space-y-4 p-6">
        <h2 className="text-base font-semibold text-slate-800 dark:text-slate-100">Digitale Unterschrift</h2>

        <div className="flex gap-2 p-1 bg-slate-100 dark:bg-slate-700 rounded-lg w-fit">
          <button type="button" className={tabCls(modus === 'zeichnen')} onClick={() => setModus('zeichnen')}>Zeichnen</button>
          <button type="button" className={tabCls(modus === 'hochladen')} onClick={() => setModus('hochladen')}>Datei hochladen</button>
        </div>

        {modus === 'zeichnen' ? (
          <>
            <p className="text-sm text-slate-500 dark:text-slate-400">Unterschrift im Feld unten einzeichnen (Maus oder Touchscreen).</p>
            <canvas
              ref={canvasRef}
              style={{ height: '220px' }}
              className="w-full border-2 border-slate-300 dark:border-slate-600 rounded-xl bg-white cursor-crosshair touch-none"
              onMouseDown={startZeichnen}
              onMouseMove={weiterZeichnen}
              onMouseUp={stopZeichnen}
              onMouseLeave={stopZeichnen}
              onTouchStart={startZeichnen}
              onTouchMove={weiterZeichnen}
              onTouchEnd={stopZeichnen}
            />
            <div className="flex gap-2 justify-between">
              <button type="button" onClick={leeren}
                className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300">
                Leeren
              </button>
              <div className="flex gap-2">
                <button type="button" onClick={onAbbrechen}
                  className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300">
                  Abbrechen
                </button>
                <button type="button" disabled={!hatInhalt} onClick={uebernehmenZeichnen}
                  className="px-5 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg disabled:opacity-50">
                  Übernehmen
                </button>
              </div>
            </div>
          </>
        ) : (
          <>
            <p className="text-sm text-slate-500 dark:text-slate-400">JPG oder PNG hochladen (z.B. eingescannte Unterschrift).</p>
            <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" className="hidden" onChange={handleDatei} />
            <div
              onClick={() => fileRef.current?.click()}
              className="flex flex-col items-center justify-center gap-2 border-2 border-dashed border-slate-300 dark:border-slate-600 rounded-xl h-40 cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-700 transition-colors"
            >
              {uploadVorschau
                ? <img src={uploadVorschau} alt="Vorschau" className="max-h-36 max-w-full object-contain rounded" />
                : <><span className="text-3xl">📁</span><span className="text-sm text-slate-500 dark:text-slate-400">Klicken zum Auswählen</span></>
              }
            </div>
            {uploadFehler && <p className="text-sm text-red-600 dark:text-red-400">{uploadFehler}</p>}
            <div className="flex gap-2 justify-end">
              <button type="button" onClick={onAbbrechen}
                className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300">
                Abbrechen
              </button>
              <button type="button" disabled={!uploadVorschau} onClick={() => uploadVorschau && onSpeichern(uploadVorschau)}
                className="px-5 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg disabled:opacity-50">
                Übernehmen
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}

function UnterschriftSektion({ data }: { data: Unternehmen }) {
  const qc = useQueryClient()
  const [zeigModal, setZeigModal] = useState(false)
  const [vorschau, setVorschau] = useState<string>(data.unterschrift_bild ?? '')
  const [aufRechnung, setAufRechnung] = useState(!!data.unterschrift_auf_rechnung)
  const [gespeichert, setGespeichert] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)

  const toggleMut = useMutation({
    mutationFn: (val: boolean) => updateUnternehmen({ unterschrift_auf_rechnung: val }),
    onSuccess: (_, val) => {
      setAufRechnung(val)
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
    },
  })

  const mut = useMutation({
    mutationFn: (bild: string | null) => updateUnternehmen({ unterschrift_bild: bild }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
      setGespeichert(true)
      setFehler(null)
      setTimeout(() => setGespeichert(false), 2500)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  function handleSpeichern(bild: string) {
    setVorschau(bild)
    setZeigModal(false)
    mut.mutate(bild)
  }

  function handleEntfernen() {
    setVorschau('')
    mut.mutate(null)
  }

  return (
    <div className="space-y-4">
      {zeigModal && (
        <UnterschriftModal
          onSpeichern={handleSpeichern}
          onAbbrechen={() => setZeigModal(false)}
        />
      )}
      <p className="text-sm text-slate-500 dark:text-slate-400">
        Einmal hinterlegen – wird automatisch in Tagesabschluss-PDFs eingebettet.
      </p>
      <label className="flex items-center gap-2 cursor-pointer w-fit">
        <input
          type="checkbox"
          checked={aufRechnung}
          onChange={e => toggleMut.mutate(e.target.checked)}
          className="w-4 h-4 rounded accent-blue-600"
        />
        <span className="text-sm text-slate-700 dark:text-slate-200">Unterschrift auf Rechnungen anzeigen</span>
      </label>
      <div className="rounded-lg border border-slate-200 dark:border-slate-700 bg-white p-4 min-h-[100px] flex items-center justify-center">
        {vorschau
          ? <img src={vorschau} alt="Unterschrift" className="max-h-24 max-w-full" />
          : <span className="text-sm text-slate-300 dark:text-slate-600 italic">Noch keine Unterschrift hinterlegt</span>
        }
      </div>
      <div className="flex gap-2 items-center">
        <button type="button" onClick={() => setZeigModal(true)}
          className="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium rounded-lg">
          {vorschau ? 'Unterschrift ändern' : 'Unterschrift zeichnen'}
        </button>
        {vorschau && (
          <>
            <a
              href={vorschau}
              download="unterschrift.png"
              className="px-3 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300"
            >
              Speichern
            </a>
            <button type="button" onClick={handleEntfernen}
              className="px-3 py-2 text-sm border border-red-200 rounded-lg hover:bg-red-50 text-red-600">
              Entfernen
            </button>
          </>
        )}
        {gespeichert && <span className="text-sm text-green-600 dark:text-green-400">✓ Gespeichert</span>}
        {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Haupt-Seite
// ---------------------------------------------------------------------------

export function UnternehmenPage() {
  const mxAuto = useMxAuto()
  const [searchParams] = useSearchParams()
  const tabParam = searchParams.get('tab') as TabId | null
  const [activeTab, setActiveTab] = useState<TabId>(
    tabParam && TABS.some(t => t.id === tabParam) ? tabParam : 'firma'
  )

  const { data, isLoading, isError } = useQuery({
    queryKey: ['unternehmen'],
    queryFn: getUnternehmen,
  })

  if (isLoading) {
    return (
      <div className="p-6">
        <div className="animate-pulse space-y-4">
          <div className="h-8 bg-slate-200 rounded w-48" />
          <div className="h-10 bg-slate-100 rounded-xl" />
          <div className="h-64 bg-slate-100 rounded-2xl" />
        </div>
      </div>
    )
  }

  if (isError || !data) {
    return (
      <div className="p-6">
        <p className="text-red-600 dark:text-red-400 text-sm">Unternehmensdaten konnten nicht geladen werden.</p>
      </div>
    )
  }

  const isFormTab = activeTab === 'firma' || activeTab === 'steuer' || activeTab === 'rechnungen' || activeTab === 'artikel'

  return (
    <div className={`p-6 max-w-4xl ${mxAuto} space-y-0`}>
      <div className="mb-6">
        <h1 className="text-2xl font-bold text-slate-800 dark:text-slate-100 mb-1">Unternehmen</h1>
        <p className="text-slate-500 dark:text-slate-400 text-sm">Stammdaten, Steuer, Rechnungseinstellungen und Kommunikation</p>
      </div>

      {/* Issue #699: kein overflow-hidden – das Beschneiden an den runden Ecken ließ die lange
          Seite unter WebKitGTK (Linux) bei jedem Scrollschritt neu zeichnen und ruckeln */}
      <div className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 shadow-sm">
        <TabNav active={activeTab} onChange={setActiveTab} />

        <div className="p-6">
          {/* Firma / Steuer / Rechnungen teilen sich FirmendatenSektion – immer gemountet damit State erhalten bleibt */}
          <div className={isFormTab ? '' : 'hidden'}>
            <FirmendatenSektion data={data} activeTab={activeTab} />
          </div>

          {/* Kassensystem und Zahlungsdienstleister – eigener Reiter „POS“ */}
          {activeTab === 'pos' && (
            <div className="space-y-8">
              <HelloCashSektion data={data} />
              <div className="pt-6 border-t border-slate-200 dark:border-slate-700">
                <MollieSektion data={data} />
              </div>
              <div className="pt-6 border-t border-slate-200 dark:border-slate-700">
                <SumupSektion data={data} />
              </div>
            </div>
          )}

          {activeTab === 'felder' && <BrancheFelderSektion data={data} />}
          {activeTab === 'email' && <EmailSektion data={data} />}
          {activeTab === 'unterschrift' && <UnterschriftSektion data={data} />}
        </div>
      </div>
    </div>
  )
}
