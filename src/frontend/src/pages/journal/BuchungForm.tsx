import { useState, useEffect, useRef } from 'react'
import { letzteZahlungsart, merkeZahlungsart } from '../../utils/zahlungsartWahl'
import { ZahlungskontoAuswahl } from '../../components/ZahlungskontoAuswahl'
import { DateInput } from '../../components/DateInput'
import { InfoTooltip } from '../../components/InfoTooltip'
import { AufteilungFeld, kategorieMitVorgabe, useAufteilungVorgabe } from '../../components/AufteilungFeld'
import { KategorieErstellenModal } from '../../components/KategorieErstellenModal'
import { getKontorahmenModus, katLabel, KONTORAHMEN_LS_KEY, type KontorahmenModus } from '../../utils/kontorahmen'
import { useForm, useFieldArray, Controller } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createJournaleintrag,
  updateJournaleintrag,
  createSplitBuchung,
  getKategorien,
  getKunden,
  getLieferanten,
  getUnternehmen,
  getKassenstand,
  getUstSaetze,
  uploadJournalAnhang,
  uploadJournalAnhangVorab,
  deleteJournalEinzelAnhang,
  journalBelege,
  type JournalAnhang,
  getJournalAnhangUrl,
  openUrl,
  type JournalEintrag,
} from '../../api/client'

// ---------------------------------------------------------------------------
// Schemas
// ---------------------------------------------------------------------------

const singleSchema = z.object({
  datum: z.string().min(1, 'Datum erforderlich'),
  beschreibung: z.string().min(1, 'Beschreibung erforderlich'),
  art: z.enum(['Einnahme', 'Ausgabe']),
  brutto_betrag: z
    .string()
    .refine((v) => !isNaN(parseFloat(v)) && parseFloat(v) > 0, 'Betrag muss positiv sein'),
  ust_satz: z.string(),
  zahlungsart: z.enum(['Bar', 'Karte', 'Bank', 'PayPal', 'Keine', 'Privat']),
  kategorie_id: z.string().optional(),
  kunde_id: z.string().optional(),
  lieferant_id: z.string().optional(),
  vorsteuerabzug: z.boolean().optional(),
  ust_sonderfall: z.string().optional(),
  externe_belegnr: z.string().optional(),
})

const positionSchema = z.object({
  beschreibung: z.string().min(1, 'Beschreibung erforderlich'),
  kategorie_id: z.string().optional(),
  brutto_betrag: z
    .string()
    .refine((v) => !isNaN(parseFloat(v)) && parseFloat(v) > 0, 'Betrag muss positiv sein'),
  ust_satz: z.string(),
  vorsteuerabzug: z.boolean(),
})

const splitSchema = z.object({
  datum: z.string().min(1, 'Datum erforderlich'),
  art: z.enum(['Einnahme', 'Ausgabe']),
  zahlungsart: z.enum(['Bar', 'Karte', 'Bank', 'PayPal', 'Keine', 'Privat']),
  externe_belegnr: z.string().optional(),
  kunde_id: z.string().optional(),
  lieferant_id: z.string().optional(),
  positionen: z.array(positionSchema).min(2, 'Mindestens 2 Positionen erforderlich'),
})

type SingleValues = z.infer<typeof singleSchema>
type SplitValues = z.infer<typeof splitSchema>

interface InitialWerte {
  datum?: string
  art?: 'Einnahme' | 'Ausgabe'
  brutto_betrag?: string
  zahlungsart?: 'Bar' | 'Karte' | 'Bank' | 'PayPal' | 'Keine' | 'Privat'
  beschreibung?: string
  kategorie_id?: string
}

interface Props {
  onClose: () => void
  // hinweis (Issue #497): vom Server, der Aufrufer zeigt ihn nach dem Schliessen an
  onSuccess: (journalId?: number, hinweis?: string | null) => void
  bearbeiten?: JournalEintrag
  initialDatum?: string
  initialWerte?: InitialWerte
}

function heute(): string {
  return new Date().toISOString().slice(0, 10)
}

function formatEuro(n: number): string {
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
}

// ---------------------------------------------------------------------------
// Komponente
// ---------------------------------------------------------------------------

export function BuchungForm({ onClose, onSuccess, bearbeiten, initialDatum, initialWerte }: Props) {
  const qc = useQueryClient()
  const [isSplit, setIsSplit] = useState(false)
  const [eingabeModus, setEingabeModus] = useState<'brutto' | 'netto'>('brutto')
  const [keineGeldbewegung, setKeineGeldbewegung] = useState(false)
  const [kmAnzahl, setKmAnzahl] = useState<string>(bearbeiten?.km_anzahl ? String(bearbeiten.km_anzahl) : '')
  // Issue #503/#617: Aufteilung - nur beim Anlegen (aufgeteilte Buchungen werden storniert, nicht bearbeitet)
  const [privatanteil, setPrivatanteil] = useState<string>('')
  const [aufteilungZiel, setAufteilungZiel] = useState<string>('')
  const [showNeuKategorie, setShowNeuKategorie] = useState(false)
  // Issue #568 Stufe 2: mehrere Belege je Buchung
  const [belegDateien, setBelegDateien] = useState<File[]>([])
  const [belegeVorhanden, setBelegeVorhanden] = useState<JournalAnhang[]>(bearbeiten ? journalBelege(bearbeiten) : [])
  // Refs: verhindern dass useEffects beim ersten Kategorien-Laden die bearbeiten-Werte überschreiben
  // Issue #273: Schnellbuchungen bringen ihre eigene Kategorie mit – die darf vom
  // Standardkategorie-Effekt nicht überschrieben/gelöscht werden, genau wie beim Bearbeiten.
  const skipKatRef = useRef(!!bearbeiten || !!initialWerte?.kategorie_id)
  const skipKmRef = useRef(!!bearbeiten)
  // USt-Satz/Vorsteuerabzug/Sonderfall aus der Kategorie ableiten: nur bei einem ECHTEN
  // Kategoriewechsel durch die Nutzerin, nicht wenn die Kategorien-Liste beim Bearbeiten
  // nachgeladen wird. Ein einmalig konsumierter skip-Ref reicht dafür nicht (Issue #309,
  // Regression aus #211) - wenn z.B. `unternehmen` (istKleinunternehmer) erst nach
  // `kategorien` laedt, feuert der Effekt ein zweites Mal und ueberschreibt den bereits
  // korrekt geladenen Wert, ohne dass sich die Kategorie tatsaechlich geaendert hat.
  // Beim Bearbeiten startet die Referenz auf der bereits gespeicherten Kategorie (das
  // "Ankommen" bei diesem Wert gilt dann nie als Wechsel); bei einer neuen Buchung startet
  // sie undefined, damit die erste Ableitung (auch bei per initialWerte vorbelegter
  // Kategorie, z.B. Schnellbuchungen) weiterhin sofort greift.
  const prevKategorieIdRef = useRef<string | undefined>(
    bearbeiten ? (bearbeiten.kategorie_id ? String(bearbeiten.kategorie_id) : '') : undefined
  )
  const [katModus, setKatModus] = useState<KontorahmenModus>(getKontorahmenModus)

  useEffect(() => {
    const handler = (e: StorageEvent) => {
      if (e.key === KONTORAHMEN_LS_KEY) setKatModus((e.newValue ?? '') as KontorahmenModus)
    }
    window.addEventListener('storage', handler)
    return () => window.removeEventListener('storage', handler)
  }, [])

  const { data: kategorien } = useQuery({ queryKey: ['kategorien', 'aktiv'], queryFn: () => getKategorien(true) })
  const { data: kunden } = useQuery({ queryKey: ['kunden'], queryFn: getKunden })
  // Issue #566: Lieferant bei Ausgaben
  const { data: lieferanten } = useQuery({ queryKey: ['lieferanten'], queryFn: getLieferanten })
  const lieferantenOptionen = (lieferanten ?? [])
    .filter((l) => l.aktiv !== false)
    .map((l) => (
      <option key={l.id} value={l.id}>
        {l.firmenname || [l.vorname, l.nachname].filter(Boolean).join(' ')}
        {l.lieferantennummer ? ` (${l.lieferantennummer})` : ''}
      </option>
    ))
  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen })
  const { data: kassenstandData } = useQuery({ queryKey: ['kassenstand'], queryFn: getKassenstand })
  const { data: ustSaetze = [] } = useQuery({ queryKey: ['ust-saetze'], queryFn: getUstSaetze, staleTime: 1000 * 60 * 10 })

  const istKleinunternehmer = unternehmen?.ist_kleinunternehmer ?? false
  const aktiveSaetze = ustSaetze.filter((s) => s.ist_aktiv)
  const kassenstand = parseFloat(kassenstandData?.kassenstand ?? '0')

  // --- Einfache Buchung ---
  const {
    register,
    handleSubmit,
    watch,
    setValue,
    control,
    formState: { errors },
  } = useForm<SingleValues>({
    resolver: zodResolver(singleSchema),
    defaultValues: bearbeiten ? {
      datum: bearbeiten.datum,
      beschreibung: bearbeiten.beschreibung,
      art: bearbeiten.art,
      brutto_betrag: bearbeiten.brutto_betrag,
      ust_satz: String(parseFloat(bearbeiten.ust_satz)),
      zahlungsart: bearbeiten.zahlungsart,
      kategorie_id: bearbeiten.kategorie_id ? String(bearbeiten.kategorie_id) : '',
      kunde_id: bearbeiten.kunde_id ? String(bearbeiten.kunde_id) : '',
      lieferant_id: bearbeiten.lieferant_id ? String(bearbeiten.lieferant_id) : '',
      vorsteuerabzug: bearbeiten.vorsteuerabzug,
      ust_sonderfall: bearbeiten.ust_sonderfall ?? '',
      externe_belegnr: bearbeiten.externe_belegnr ?? '',
    } : {
      datum: initialWerte?.datum ?? initialDatum ?? heute(),
      art: initialWerte?.art ?? 'Einnahme',
      zahlungsart: initialWerte?.zahlungsart ?? letzteZahlungsart(),
      ust_satz: '0',
      vorsteuerabzug: true,
      beschreibung: initialWerte?.beschreibung ?? '',
      brutto_betrag: initialWerte?.brutto_betrag ?? '',
      kategorie_id: initialWerte?.kategorie_id ?? '',
    },
  })

  // --- Split-Buchung ---
  const {
    register: registerS,
    handleSubmit: handleSubmitS,
    watch: watchS,
    setValue: setValueS,
    control: controlS,
    formState: { errors: errorsS },
  } = useForm<SplitValues>({
    resolver: zodResolver(splitSchema),
    defaultValues: {
      datum: initialDatum ?? heute(),
      art: 'Ausgabe',
      zahlungsart: letzteZahlungsart(),
      positionen: [
        { beschreibung: '', kategorie_id: '', brutto_betrag: '', ust_satz: '19', vorsteuerabzug: true },
        { beschreibung: '', kategorie_id: '', brutto_betrag: '', ust_satz: '19', vorsteuerabzug: true },
      ],
    },
  })

  const { fields, append, remove } = useFieldArray({ control: controlS, name: 'positionen' })

  // Gemeinsame Beobachter
  const art = watch('art')
  const bruttoStr = watch('brutto_betrag')
  const ustSatzStr = watch('ust_satz')
  const kategorie_id = watch('kategorie_id')
  // Issue #503/#617: Feld „Aufteilen“ bei §13b oder wenn die Kategorie eine Voreinstellung hat
  const ist13bBuchung = watch('ust_sonderfall') === '13b_abs1' || watch('ust_sonderfall') === '13b_abs2'
  const aufteilungVorgabe = !bearbeiten && art === 'Ausgabe' ? kategorieMitVorgabe(kategorien, [kategorie_id]) : undefined
  useAufteilungVorgabe(aufteilungVorgabe, setPrivatanteil, setAufteilungZiel, true)
  const zeigeAufteilung = !bearbeiten && art === 'Ausgabe' && (ist13bBuchung || !!aufteilungVorgabe)
  const artSplit = watchS('art')
  const positionenSplit = watchS('positionen')
  // §19 UStG betrifft nur die eigenen Einnahmen (keine USt auf eigene Umsätze) - bei einer
  // Ausgabe ist der USt-Satz des Lieferanten real, nur der Vorsteuerabzug entfällt (Issue #397).
  const sperreUstAufNull = istKleinunternehmer && art === 'Einnahme'
  const sperreUstAufNullSplit = istKleinunternehmer && artSplit === 'Einnahme'

  // Issue #670: Zahlungskonto; beim Bearbeiten nur mitschicken, wenn es geändert wurde
  // (sonst bliebe z. B. das Konto aus dem Bank-Import nicht erhalten)
  const [kontoId, setKontoId] = useState<number | null>(bearbeiten?.konto_id ?? null)
  const [kontoGeaendert, setKontoGeaendert] = useState(false)
  const waehleKonto = (id: number | null) => { setKontoId(id); setKontoGeaendert(true) }
  const kontoFeld = (): { konto_id?: number | null } =>
    bearbeiten ? (kontoGeaendert ? { konto_id: kontoId } : {}) : (kontoId ? { konto_id: kontoId } : {})

  // Kassenstand-Prüfung (nur Barkasse)
  const zahlungsart = watch('zahlungsart')
  const zahlungsartSplit = watchS('zahlungsart')
  const bruttoSingle = parseFloat(bruttoStr ?? '0') || 0
  const bruttoSplit = positionenSplit?.reduce((s, p) => s + (parseFloat(p.brutto_betrag) || 0), 0) ?? 0
  const kassenstandUeberschrittenSingle = art === 'Ausgabe' && zahlungsart === 'Bar' && bruttoSingle > kassenstand
  const kassenstandUeberschrittenSplit = artSplit === 'Ausgabe' && zahlungsartSplit === 'Bar' && bruttoSplit > kassenstand

  // "E"/"A" wechselt zwischen Einnahme/Ausgabe ohne Maus (Issue #356, Vorschlag von Peter1061) -
  // nur wenn kein Eingabefeld fokussiert ist (sonst würde z.B. ein "a" im Beschreibungsfeld
  // ungewollt die Art umschalten) und keine Modifier-Taste gedrückt ist (sonst Kollision mit
  // Browser-Shortcuts wie Strg+A).
  useEffect(() => {
    function handler(e: KeyboardEvent) {
      if (e.ctrlKey || e.metaKey || e.altKey) return
      const key = e.key.toLowerCase()
      if (key !== 'e' && key !== 'a') return
      const el = document.activeElement as HTMLElement | null
      if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || el.isContentEditable)) return
      e.preventDefault()
      const neueArt: 'Einnahme' | 'Ausgabe' = key === 'e' ? 'Einnahme' : 'Ausgabe'
      if (isSplit) setValueS('art', neueArt)
      else setValue('art', neueArt)
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [isSplit, setValue, setValueS])

  // Beim Umschalten: gemeinsame Felder synchronisieren
  function toggleSplit(ein: boolean) {
    if (ein) {
      setValueS('datum', watch('datum'))
      setValueS('art', watch('art') as 'Einnahme' | 'Ausgabe')
      setValueS('zahlungsart', watch('zahlungsart'))
      setValueS('externe_belegnr', watch('externe_belegnr') ?? '')
    } else {
      setValue('datum', watchS('datum'))
      setValue('art', watchS('art'))
      setValue('zahlungsart', watchS('zahlungsart'))
      setValue('externe_belegnr', watchS('externe_belegnr') ?? '')
    }
    setIsSplit(ein)
  }

  // Standardkategorie vorwählen (einfache Buchung)
  useEffect(() => {
    if (!kategorien || isSplit) return
    if (skipKatRef.current) { skipKatRef.current = false; return }
    if (art === 'Einnahme') {
      const defaultName = istKleinunternehmer ? 'Betriebseinnahmen (0%)' : 'Betriebseinnahmen'
      const kat = kategorien.find((k) => k.name === defaultName)
      if (kat) setValue('kategorie_id', String(kat.id))
    } else {
      setValue('kategorie_id', '')
    }
  }, [kategorien, art, istKleinunternehmer, isSplit, setValue])

  // USt-Satz, Vorsteuerabzug und Sonderfall aus der Kategorie ableiten (einfache Buchung) -
  // nur bei einem echten Kategoriewechsel, siehe Kommentar bei prevKategorieIdRef (Issue #309)
  useEffect(() => {
    if (!kategorien || isSplit) return
    const vorherigeId = prevKategorieIdRef.current
    const istEchterWechsel = vorherigeId === undefined || vorherigeId !== kategorie_id
    prevKategorieIdRef.current = kategorie_id
    if (!istEchterWechsel || !kategorie_id) return

    const kat = kategorien.find((k) => String(k.id) === kategorie_id)
    if (!kat) return

    // Privat-Buchung: immer USt=0, kein Vorsteuerabzug, kein Sonderfall
    // Issue #564: Durchlaufende Posten (Neutral) ebenso ohne USt
    if (kat.kontenart === 'Privat' || kat.kontenart === 'Neutral') {
      setValue('ust_satz', '0')
      setValue('vorsteuerabzug', false)
      setValue('ust_sonderfall', '')
      return
    }
    setValue('ust_satz', sperreUstAufNull ? '0' : String(kat.ust_satz_standard))
    if (!istKleinunternehmer) {
      setValue('vorsteuerabzug', parseFloat(kat.vorsteuer_prozent) > 0)
    }
    const sonderfall =
      kat.konto_skr03 === '3425' || kat.konto_skr04 === '5425' ? 'ig_erwerb' :
      kat.konto_skr03 === '3123' || kat.konto_skr04 === '5923' ? '13b_abs1' :
      kat.konto_skr03 === '3120' || kat.konto_skr04 === '5920' || kat.konto_skr03 === '3125' || kat.konto_skr04 === '5925' ? '13b_abs2' :
      kat.konto_skr03 === '1588' || kat.konto_skr04 === '1433' ? 'einfuhr_ust' : null
    setValue('ust_sonderfall', sonderfall ?? '')
  }, [kategorie_id, kategorien, isSplit, setValue, istKleinunternehmer, sperreUstAufNull])

  const gewaehlteKat = (kategorien ?? []).find((k) => String(k.id) === kategorie_id)
  const istPrivatKategorie = gewaehlteKat?.kontenart === 'Privat'
  const istNeutralKategorie = gewaehlteKat?.kontenart === 'Neutral'
  const ist25aAnkauf = gewaehlteKat?.name?.includes('§25a')
  const istFahrtkostenKat = gewaehlteKat?.eks_kategorie === 'B6_5'
  // SKR04 4125 seit Migration 179 (vorher fälschlich 3125, kann bei eigenen Anpassungen noch stehen)
  const istIgLieferung = gewaehlteKat?.konto_skr03 === '8125' || gewaehlteKat?.konto_skr04 === '4125' || gewaehlteKat?.konto_skr04 === '3125'
  const kunde_id = watch('kunde_id')
  const gewaehlterKunde = (kunden ?? []).find((k) => String(k.id) === kunde_id)
  const igLieferungOhneUstIdNr = istIgLieferung && gewaehlterKunde && !gewaehlterKunde.ust_idnr
  const ust_sonderfall = watch('ust_sonderfall')
  const istEinfuhrUst = ust_sonderfall === 'einfuhr_ust'

  // km-Eingabe: brutto_betrag auto-berechnen (EÜR: 0,30 €/km)
  useEffect(() => {
    if (!istFahrtkostenKat) {
      if (!skipKmRef.current) setKmAnzahl('')
      skipKmRef.current = false
      return
    }
    if (skipKmRef.current) { skipKmRef.current = false; return }
    const km = parseFloat(kmAnzahl)
    if (!isNaN(km) && km > 0) {
      setValue('brutto_betrag', (km * 0.30).toFixed(2))
    }
  }, [kmAnzahl, istFahrtkostenKat, setValue])

  // USt-Vorschau (einfache Buchung) – je nach Eingabemodus
  const eingabeWert = parseFloat(bruttoStr) || 0
  const ustSatz = parseFloat(ustSatzStr) || 0
  let brutto: number, netto: number, ustBetrag: number
  if (istEinfuhrUst) {
    // Einfuhrumsatzsteuer: der eingegebene Betrag IST bereits die Steuer, kein Netto-Anteil.
    brutto = eingabeWert
    netto = 0
    ustBetrag = eingabeWert
  } else if (eingabeModus === 'netto') {
    netto = eingabeWert
    ustBetrag = ustSatz > 0 ? netto * ustSatz / 100 : 0
    brutto = netto + ustBetrag
  } else {
    brutto = eingabeWert
    netto = ustSatz > 0 ? (brutto * 100) / (100 + ustSatz) : brutto
    ustBetrag = brutto - netto
  }

  // Umschalten Brutto/Netto mit automatischer Wertkonvertierung
  function toggleEingabeModus() {
    const ust = parseFloat(watch('ust_satz')) || 0
    const val = parseFloat(watch('brutto_betrag')) || 0
    if (eingabeModus === 'brutto') {
      if (val > 0 && ust > 0) setValue('brutto_betrag', ((val * 100) / (100 + ust)).toFixed(2))
      setEingabeModus('netto')
    } else {
      if (val > 0 && ust > 0) setValue('brutto_betrag', (val * (1 + ust / 100)).toFixed(2))
      setEingabeModus('brutto')
    }
  }

  // Gesamtsumme Split (immer als Brutto)
  const gesamtBrutto = positionenSplit.reduce((sum, p) => {
    const val = parseFloat(p.brutto_betrag) || 0
    if (val === 0) return sum
    if (eingabeModus === 'netto') {
      const u = parseFloat(p.ust_satz) || 0
      return sum + val * (1 + u / 100)
    }
    return sum + val
  }, 0)

  // Kategorie-Gruppen
  const alle = kategorien ?? []
  // Issue #367: "Kleinunternehmer-Einnahmen" wurde als Duplikat-Kategorie entfernt
  // (Commit c8ce4d5, "Betriebseinnahmen (0%) bleibt - passt ins Muster"), die Filterung
  // hier wurde dabei nie nachgezogen - dadurch war erloeseKat für JEDEN Kleinunternehmer
  // seit diesem Commit immer leer (auch eigene, aktivierte Erlös-Kategorien fehlten
  // komplett). Kleinunternehmer sehen jetzt wie alle anderen sämtliche Erlös-Kategorien -
  // nur die Vorauswahl (siehe oben) bevorzugt weiterhin "Betriebseinnahmen (0%)".
  const erloeseKat = alle.filter((k) => k.kontenart === 'Erlös')
  // Einlage/Entnahme über euer_zeile unterscheiden statt über den exakten Namen - sonst
  // fallen eigene Privat-Kategorien (z.B. "Privateinlage Gesellschafter A" bei Personen-
  // gesellschaften mit getrennten Konten je Gesellschafter) komplett aus der Auswahl heraus,
  // da Kategorienamen eindeutig sein müssen (Issue #341). Kategorien ohne euer_zeile 106/107
  // (z.B. weil beim Anlegen nicht gesetzt) erscheinen bewusst in beiden Gruppen statt gar
  // nicht - reine Namensprüfung würde sie sonst unsichtbar und damit unbuchbar machen.
  const privatKat = alle.filter((k) => k.kontenart === 'Privat')
  const einlageKat = privatKat.filter((k) => k.euer_zeile !== 106)
  const aufwandKat = alle.filter((k) => k.kontenart === 'Aufwand')
  const anlageKat = alle.filter((k) => k.kontenart === 'Anlage')
  const entnahmeKat = privatKat.filter((k) => k.euer_zeile !== 107)
  // Issue #564: erfolgsneutrale Kategorien (Durchlaufende Posten) auf beiden Seiten
  const neutralKat = alle.filter((k) => k.kontenart === 'Neutral')

  function renderKategorieOptgroups(artWert: string) {
    return artWert === 'Einnahme' ? (
      <>
        <optgroup label="Erlöse">
          {erloeseKat.map((k) => <option key={k.id} value={k.id}>{katLabel(k, katModus)}</option>)}
        </optgroup>
        {einlageKat.length + neutralKat.length > 0 && (
          <optgroup label="Sonstiges">
            {[...einlageKat, ...neutralKat].map((k) => <option key={k.id} value={k.id}>{katLabel(k, katModus)}</option>)}
          </optgroup>
        )}
      </>
    ) : (
      <>
        <optgroup label="Betriebsausgaben">
          {aufwandKat.map((k) => <option key={k.id} value={k.id}>{katLabel(k, katModus)}</option>)}
        </optgroup>
        {anlageKat.length > 0 && (
          <optgroup label="Investitionen">
            {anlageKat.map((k) => <option key={k.id} value={k.id}>{katLabel(k, katModus)}</option>)}
          </optgroup>
        )}
        {entnahmeKat.length + neutralKat.length > 0 && (
          <optgroup label="Sonstiges">
            {[...entnahmeKat, ...neutralKat].map((k) => <option key={k.id} value={k.id}>{katLabel(k, katModus)}</option>)}
          </optgroup>
        )}
      </>
    )
  }

  function handleSplitKategorieChange(index: number, katId: string) {
    setValueS(`positionen.${index}.kategorie_id`, katId)
    if (!katId || sperreUstAufNullSplit) return
    const kat = alle.find((k) => String(k.id) === katId)
    if (!kat) return
    setValueS(`positionen.${index}.ust_satz`, String(kat.ust_satz_standard))
    setValueS(`positionen.${index}.vorsteuerabzug`, parseFloat(kat.vorsteuer_prozent) > 0)
  }

  // Mutations
  const singleMutation = useMutation({
    mutationFn: bearbeiten
      ? (data: Parameters<typeof createJournaleintrag>[0]) => updateJournaleintrag(bearbeiten.id, data)
      : createJournaleintrag,
    onSuccess: async (data) => {
      // Beleg-Upload (Issue #310): erst nachdem die Buchung ihre id hat - die Buchung ist
      // dabei noch nicht immutable (Erstellung bzw. innerhalb des 5-Minuten-Fensters),
      // der GoBD-Trigger blockiert das UPDATE des beleg_id-Feldes daher nicht.
      for (const datei of belegDateien) {
        try {
          await uploadJournalAnhang(data.id, datei)
        } catch (e) {
          console.error('Beleg-Upload fehlgeschlagen', e)
        }
      }
      qc.invalidateQueries({ queryKey: ['journal'] })
      qc.invalidateQueries({ queryKey: ['monats-uebersicht'] })
      qc.invalidateQueries({ queryKey: ['kassenstand'] })
      onSuccess(data.id, data.hinweis)
    },
  })

  const belegLoeschenMutation = useMutation({
    mutationFn: (a: JournalAnhang) => deleteJournalEinzelAnhang(bearbeiten!.id, a.anhang_id),
    onSuccess: (_r, a) => {
      setBelegeVorhanden((liste) => liste.filter((x) => x.anhang_id !== a.anhang_id))
      qc.invalidateQueries({ queryKey: ['journal'] })
    },
  })

  async function belegAnsehen(a: JournalAnhang) {
    const url = await getJournalAnhangUrl(bearbeiten!.id, a.anhang_id || undefined)
    await openUrl(url)
  }

  const splitMutation = useMutation({
    mutationFn: createSplitBuchung,
    onSuccess: (eintraege) => {
      qc.invalidateQueries({ queryKey: ['journal'] })
      qc.invalidateQueries({ queryKey: ['monats-uebersicht'] })
      qc.invalidateQueries({ queryKey: ['kassenstand'] })
      // Issue #506: ID des ersten Split-Eintrags zurückgeben - der Bank-Import verknüpft die
      // Transaktion damit (sonst blieb sie trotz Buchung auf „Zuordnung nötig“)
      onSuccess(eintraege[0]?.id, eintraege.find((e) => e.hinweis)?.hinweis)  // Issue #497
    },
  })

  function nettoToBrutto(nettoStr: string, ustSatzStr: string): string {
    const n = parseFloat(nettoStr)
    const u = parseFloat(ustSatzStr) || 0
    if (isNaN(n)) return nettoStr
    return (n * (1 + u / 100)).toFixed(2)
  }

  function onSubmitSingle(values: SingleValues) {
    const bruttoFinal =
      eingabeModus === 'netto'
        ? nettoToBrutto(values.brutto_betrag, values.ust_satz)
        : values.brutto_betrag
    if (!bearbeiten) merkeZahlungsart(values.zahlungsart)
    singleMutation.mutate({
      datum: values.datum,
      beschreibung: values.beschreibung,
      art: values.art,
      brutto_betrag: bruttoFinal,
      ust_satz: values.ust_satz,
      zahlungsart: values.zahlungsart,
      ...kontoFeld(),
      kategorie_id: values.kategorie_id ? Number(values.kategorie_id) : undefined,
      kunde_id: values.kunde_id ? Number(values.kunde_id) : undefined,
      lieferant_id: values.art === 'Ausgabe' && values.lieferant_id ? Number(values.lieferant_id) : undefined,
      vorsteuerabzug: values.vorsteuerabzug,
      ust_sonderfall: values.ust_sonderfall || null,
      externe_belegnr: values.externe_belegnr || undefined,
      km_anzahl: istFahrtkostenKat && kmAnzahl ? parseFloat(kmAnzahl) || null : null,
      // Issue #503/#617: nur wenn das Feld sichtbar ist; Ziel leer = Privatentnahme
      aufteilung_prozent: zeigeAufteilung ? (parseFloat(privatanteil.replace(',', '.')) || null) : null,
      aufteilung_kategorie_id: zeigeAufteilung && aufteilungZiel ? Number(aufteilungZiel) : null,
    })
  }

  async function onSubmitSplit(values: SplitValues) {
    // Beleg muss vor dem Anlegen hochgeladen werden - Split-Buchungen sind ab Erstellung
    // immutable, ein nachtraeglicher Upload wie bei der Einzelbuchung ist nicht moeglich.
    const belegIds: number[] = []
    for (const datei of belegDateien) {
      try {
        const beleg = await uploadJournalAnhangVorab(datei)
        belegIds.push(beleg.id)
      } catch (e) {
        console.error('Beleg-Upload fehlgeschlagen', e)
      }
    }
    merkeZahlungsart(values.zahlungsart)
    splitMutation.mutate({
      datum: values.datum,
      art: values.art,
      zahlungsart: values.zahlungsart,
      ...kontoFeld(),
      externe_belegnr: values.externe_belegnr || undefined,
      kunde_id: values.kunde_id ? Number(values.kunde_id) : undefined,
      lieferant_id: values.art === 'Ausgabe' && values.lieferant_id ? Number(values.lieferant_id) : undefined,
      positionen: values.positionen.map((p) => {
        const ustFinal = (istKleinunternehmer && values.art === 'Einnahme') ? '0' : p.ust_satz
        const bruttoFinal =
          eingabeModus === 'netto' ? nettoToBrutto(p.brutto_betrag, ustFinal) : p.brutto_betrag
        return {
          beschreibung: p.beschreibung,
          kategorie_id: p.kategorie_id ? Number(p.kategorie_id) : undefined,
          brutto_betrag: bruttoFinal,
          ust_satz: ustFinal,
          vorsteuerabzug: p.vorsteuerabzug,
        }
      }),
      beleg_ids: belegIds,
    })
  }

  const isPending = singleMutation.isPending || splitMutation.isPending

  // ---------------------------------------------------------------------------
  // Render: geteilter Inhalt je nach Modus
  // ---------------------------------------------------------------------------

  // Beim Bearbeiten muessen kategorien/ustSaetze VOR dem ersten Render vorliegen, sonst
  // fehlen den Selects fuer kategorie_id/ust_satz die passenden <option>-Elemente im DOM -
  // React Hook Form schreibt defaultValues nur beim Mount, der Browser verwirft dann einen
  // Wert ohne passende Option und RHF setzt ihn spaeter nicht nach (Issue #309, Nachtrag
  // von flole: ust_sonderfall hat als einziges Feld statische Optionen und wurde daher
  // schon durch den vorherigen Fix gerettet - kategorie_id/ust_satz nicht).
  if (bearbeiten && (!kategorien || aktiveSaetze.length === 0)) {
    return (
      <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50">
        <div className="bg-white dark:bg-slate-800 rounded-xl shadow-xl w-full max-w-lg p-6">
          <div className="flex items-center justify-center gap-3 py-8 text-slate-500 dark:text-slate-400 text-sm">
            <svg className="animate-spin h-5 w-5" viewBox="0 0 24 24" fill="none">
              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z" />
            </svg>
            Buchung wird geladen…
          </div>
        </div>
      </div>
    )
  }

  return (
    <>
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50">
      <div className="bg-white dark:bg-slate-800 rounded-xl shadow-xl w-full max-w-lg max-h-[90vh] overflow-y-auto p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-bold text-slate-800 dark:text-slate-100">Neue Buchung</h2>
          {isSplit && (
            <span className="text-xs bg-blue-100 dark:bg-blue-950 text-blue-700 dark:text-blue-300 px-2 py-0.5 rounded-full font-medium">
              Split-Modus
            </span>
          )}
        </div>

        {istKleinunternehmer && (
          <div className="mb-4 flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
            <span className="mt-0.5">ℹ️</span>
            <span>
              <strong>Kleinunternehmer §19 UStG</strong> –{' '}
              {(isSplit ? artSplit : art) === 'Einnahme'
                ? 'Keine Umsatzsteuer ausgewiesen. USt-Satz ist gesperrt.'
                : 'Bei Ausgaben trägst du den tatsächlichen USt-Satz laut Beleg ein - die Vorsteuer ist als Kleinunternehmer trotzdem nicht abziehbar.'}
            </span>
          </div>
        )}

        {/* ================================================================
            EINFACHE BUCHUNG
        ================================================================ */}
        {!isSplit && (
          <form onSubmit={handleSubmit(onSubmitSingle)} className="space-y-4">
            {/* Art */}
            <div className="flex gap-3">
              {(['Einnahme', 'Ausgabe'] as const).map((a) => (
                <label key={a} className="flex-1 cursor-pointer">
                  <input type="radio" value={a} {...register('art')} className="sr-only" />
                  <div
                    className={`text-center py-2 rounded-lg border-2 font-medium text-sm transition-colors ${
                      art === a
                        ? a === 'Einnahme'
                          ? 'border-green-500 bg-green-50 dark:bg-green-950 text-green-700 dark:text-green-300'
                          : 'border-red-500 bg-red-50 dark:bg-red-950 text-red-700 dark:text-red-300'
                        : 'border-slate-200 dark:border-slate-700 text-slate-500 dark:text-slate-400 hover:border-slate-300 dark:hover:border-slate-600'
                    }`}
                  >
                    {a}
                  </div>
                </label>
              ))}
            </div>

            {/* Split-Option (Einnahmen und Ausgaben, Issue #567) */}
            <button
              type="button"
              onClick={() => toggleSplit(true)}
              className="w-full flex items-center justify-between border border-dashed border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm text-slate-500 dark:text-slate-400 hover:border-blue-400 hover:text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-950 transition-colors"
            >
              <span>Mehrere Positionen auf unterschiedliche Kategorien?</span>
              <span className="flex items-center gap-1 font-medium">
                Split-Buchung →
                <InfoTooltip text="Eine Split-Buchung verteilt einen Gesamtbetrag auf mehrere Kategorien. Beispiel: Restaurantrechnung 80 € aufteilen in 60 € Bewirtungskosten + 20 € Reisekosten, oder eine Überweisung auf zwei Einnahme-Kategorien. Alle Positionen werden als eine atomare Buchung gespeichert." side="bottom" />
              </span>
            </button>

            {/* Datum + Zahlungsart */}
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Datum</label>
                <Controller
                  name="datum"
                  control={control}
                  render={({ field }) => (
                    <DateInput
                      value={field.value ?? ''}
                      onChange={field.onChange}
                      className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                    />
                  )}
                />
                {errors.datum && (
                  <p className="text-red-500 text-xs mt-0.5">{errors.datum.message}</p>
                )}
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Zahlungsart</label>
                <label className="flex items-center gap-1.5 mb-1.5 text-xs text-slate-600 dark:text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={keineGeldbewegung}
                    onChange={(ev) => {
                      const checked = ev.target.checked
                      setKeineGeldbewegung(checked)
                      setValue('zahlungsart', checked ? 'Keine' : 'Bar')
                      setValueS('zahlungsart', checked ? 'Keine' : 'Bar')
                    }}
                    className="rounded"
                  />
                  <span className="flex items-center gap-1">
                    Kein Geldfluss
                    <InfoTooltip text="Für buchhalterische Vorgänge ohne tatsächlichen Geldfluss: AfA, Sachentnahmen, Eigenverbrauch. Es wird kein Kasseneintrag und kein Kontoauszug erzeugt." />
                  </span>
                </label>
                {!keineGeldbewegung && (
                  <select
                    {...register('zahlungsart', { onChange: () => waehleKonto(null) })}
                    className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                  >
                    {['Bar', 'Karte', 'Bank', 'PayPal'].map((z) => <option key={z}>{z}</option>)}
                    {/* Issue #470: aus privaten Mitteln bezahlte Betriebsausgabe = Einlage */}
                    {art === 'Ausgabe' && <option value="Privat">Privat bezahlt</option>}
                  </select>
                )}
                {!keineGeldbewegung && (
                  <div className="mt-2">
                    <ZahlungskontoAuswahl zahlungsart={zahlungsart} value={kontoId} onChange={waehleKonto} id="buchung-konto" />
                  </div>
                )}
              </div>
            </div>

            {/* Beschreibung */}
            <div>
              <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Beschreibung</label>
              <input
                type="text"
                {...register('beschreibung')}
                placeholder="z.B. Büromaterial"
                className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
              />
              {errors.beschreibung && (
                <p className="text-red-500 text-xs mt-0.5">{errors.beschreibung.message}</p>
              )}
            </div>

            {/* Externe Belegnr. */}
            <div>
              <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
                Externe Belegnr. <span className="text-slate-400 dark:text-slate-500 font-normal">(optional)</span>
              </label>
              <input
                type="text"
                {...register('externe_belegnr')}
                placeholder="z.B. RE-2024-00123"
                className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
              />
            </div>

            {/* Beleg (Issue #310) */}
            <div>
              <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
                Belege <span className="text-slate-400 dark:text-slate-500 font-normal">(optional, auch mehrere)</span>
              </label>
              <BelegeAuswahl
                vorhanden={belegeVorhanden}
                onAnsehen={belegAnsehen}
                onEntfernen={(a) => belegLoeschenMutation.mutate(a)}
                entfernenLaeuft={belegLoeschenMutation.isPending}
                dateien={belegDateien}
                setDateien={setBelegDateien}
              />
            </div>

            {/* Kategorie */}
            <div>
              <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Kategorie</label>
              <div className="flex gap-1">
                <select
                  {...register('kategorie_id')}
                  className="flex-1 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                >
                  <option value="">— keine —</option>
                  {renderKategorieOptgroups(art)}
                </select>
                <button
                  type="button"
                  onClick={() => setShowNeuKategorie(true)}
                  title="Neue Kategorie anlegen"
                  className="shrink-0 px-2.5 rounded-lg border border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700 text-base leading-none"
                >
                  +
                </button>
              </div>
              {gewaehlteKat?.beschreibung && (
                <p className="mt-1 text-xs text-slate-400 dark:text-slate-500 pl-1">
                  💬 {gewaehlteKat.beschreibung}
                </p>
              )}
              {igLieferungOhneUstIdNr && (
                <p className="mt-1.5 text-xs text-amber-700 dark:text-amber-400 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded px-2 py-1.5">
                  ⚠️ <strong>{gewaehlterKunde ? [gewaehlterKunde.firmenname, gewaehlterKunde.vorname, gewaehlterKunde.nachname].filter(Boolean).join(' ') : ''}</strong> hat keine USt-IdNr. hinterlegt – für ig. Lieferungen (§4 Nr. 1b UStG) ist eine gültige USt-IdNr. des Käufers Pflicht.
                </p>
              )}
            </div>

            {/* Privat-Hinweis */}
            {istPrivatKategorie && (
              <div className="flex items-start gap-2 bg-purple-50 dark:bg-purple-950 border border-purple-200 dark:border-purple-800 rounded-lg px-3 py-2 text-xs text-purple-800 dark:text-purple-300">
                <span className="mt-0.5 shrink-0">🏠</span>
                <span>
                  <strong>Privatbuchung</strong> – kein Betriebsvorgang. Wird nicht in der
                  Betriebseinnahmen/-ausgaben-Auswertung berücksichtigt. USt ist
                  automatisch 0 %.
                </span>
              </div>
            )}

            {/* Durchlaufende Posten (Issue #564) */}
            {istNeutralKategorie && (
              <div className="flex items-start gap-2 bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg px-3 py-2 text-xs text-slate-700 dark:text-slate-300">
                <span>
                  <strong>Durchlaufender Posten</strong> – zählt weder in der EÜR noch in der
                  Umsatzsteuer-Voranmeldung. Eingang und Rückzahlung beide auf diese Kategorie
                  buchen, dann gleicht sich der Betrag aus. USt ist automatisch 0 %.
                </span>
              </div>
            )}

            {/* §25a-Hinweis */}
            {ist25aAnkauf && (
              <div className="flex items-start gap-2 bg-orange-50 dark:bg-orange-950 border border-orange-200 dark:border-orange-800 rounded-lg px-3 py-2 text-xs text-orange-800 dark:text-orange-300">
                <span className="mt-0.5 shrink-0">§</span>
                <span>
                  <strong>Differenzbesteuerung §25a</strong> – Ankauf von Privatperson.
                  Kein Vorsteuerabzug, USt 0 %. Den Ankaufspreis beim Verkauf als EK-Preis
                  in der Ausgangsrechnung eintragen – die App berechnet die Marge
                  automatisch.
                </span>
              </div>
            )}

            {/* Kunde (nur Einnahmen) */}
            {art === 'Einnahme' && (
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
                  Kunde <span className="text-slate-400 dark:text-slate-500 font-normal">(optional)</span>
                </label>
                <select
                  {...register('kunde_id')}
                  className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                >
                  <option value="">— kein Kunde —</option>
                  {(kunden ?? [])
                    .filter((k) => k.aktiv !== false)
                    .map((k) => {
                      const name = [k.firmenname, k.vorname, k.nachname].filter(Boolean).join(' ')
                      return (
                        <option key={k.id} value={k.id}>
                          {name}
                          {k.kundennummer ? ` (${k.kundennummer})` : ''}
                        </option>
                      )
                    })}
                </select>
              </div>
            )}

            {/* Lieferant (nur Ausgaben, Issue #566) */}
            {art === 'Ausgabe' && (
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1" htmlFor="buchung-lieferant">
                  Lieferant <span className="text-slate-400 dark:text-slate-500 font-normal">(optional)</span>
                </label>
                <select
                  id="buchung-lieferant"
                  {...register('lieferant_id')}
                  className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                >
                  <option value="">— kein Lieferant —</option>
                  {lieferantenOptionen}
                </select>
              </div>
            )}

            {/* km-Pauschale (nur bei Fahrtkosten Privat-PKW / B6_5) */}
            {istFahrtkostenKat && (
              <div className="bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-lg px-3 py-2.5 space-y-1.5">
                <label className="block text-xs font-semibold text-blue-700 dark:text-blue-300">
                  🚗 km-Pauschale
                </label>
                <div className="flex items-center gap-2">
                  <input
                    type="number"
                    step="0.1"
                    min="0"
                    value={kmAnzahl}
                    onChange={(e) => setKmAnzahl(e.target.value)}
                    placeholder="0"
                    className="w-28 border border-blue-300 dark:border-blue-700 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                  />
                  <span className="text-xs text-blue-600 dark:text-blue-400">
                    km × 0,30 € = <strong>{((parseFloat(kmAnzahl) || 0) * 0.30).toFixed(2).replace('.', ',')} €</strong> (EÜR)
                    <span className="ml-2 text-slate-500 dark:text-slate-400">| EKS: {((parseFloat(kmAnzahl) || 0) * 0.10).toFixed(2).replace('.', ',')} €</span>
                  </span>
                </div>
                <p className="text-xs text-blue-500 dark:text-blue-500">
                  Betrag wird automatisch berechnet. km-Anzahl wird gespeichert – EKS verwendet 0,10 €/km.
                </p>
              </div>
            )}

            {/* Betrag + USt */}
            <div className="grid grid-cols-2 gap-3">
              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="text-xs font-medium text-slate-600 dark:text-slate-300" title={istEinfuhrUst ? 'Einfuhrumsatzsteuer' : eingabeModus === 'brutto' ? 'mit MwSt' : 'ohne MwSt'}>
                    {istEinfuhrUst ? 'Einfuhrumsatzsteuer-Betrag (€)' : eingabeModus === 'brutto' ? 'Brutto-Betrag (€)' : 'Netto-Betrag (€)'}
                  </label>
                  {!sperreUstAufNull && !istEinfuhrUst && (
                    <button
                      type="button"
                      onClick={toggleEingabeModus}
                      className="text-xs text-blue-600 hover:text-blue-700 underline"
                      title={eingabeModus === 'brutto' ? 'ohne MwSt' : 'mit MwSt'}
                    >
                      {eingabeModus === 'brutto' ? 'Netto eingeben' : 'Brutto eingeben'}
                    </button>
                  )}
                </div>
                <input
                  type="number"
                  step="0.01"
                  min="0.01"
                  {...register('brutto_betrag')}
                  placeholder="0,00"
                  className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                />
                {errors.brutto_betrag && (
                  <p className="text-red-500 text-xs mt-0.5">{errors.brutto_betrag.message}</p>
                )}
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
                  USt-Satz (%)
                  {!sperreUstAufNull && unternehmen?.taetigkeitsart === 'freiberuflich' && (
                    <span className="ml-1 text-slate-400 font-normal">
                      (7 % für Autoren/Heilberufe etc.)
                    </span>
                  )}
                </label>
                <select
                  {...register('ust_satz')}
                  disabled={sperreUstAufNull || istPrivatKategorie || istNeutralKategorie || ist25aAnkauf || istEinfuhrUst}
                  className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 disabled:bg-slate-100 dark:disabled:bg-slate-800 disabled:text-slate-400 dark:disabled:text-slate-500 disabled:cursor-not-allowed"
                >
                  {sperreUstAufNull || istPrivatKategorie || istNeutralKategorie || ist25aAnkauf || istEinfuhrUst ? (
                    <option value="0">
                      {sperreUstAufNull ? '0 % (§19 UStG)' : istPrivatKategorie ? '0 % (Privat)' : istNeutralKategorie ? '0 % (durchlaufend)' : istEinfuhrUst ? 'entfällt (voller Betrag = Steuer)' : '0 % (§25a – kein VSt-Abzug)'}
                    </option>
                  ) : (
                    aktiveSaetze.map((s) => {
                      const val = String(parseFloat(s.satz))
                      return <option key={s.id} value={val}>{val} %</option>
                    })
                  )}
                </select>
              </div>
            </div>

            {/* USt-Vorschau */}
            {istEinfuhrUst && eingabeWert > 0 && (
              <div className="bg-slate-50 dark:bg-slate-900 rounded-lg p-3 text-xs text-slate-600 dark:text-slate-300">
                <span className="block text-slate-400 dark:text-slate-500">Einfuhrumsatzsteuer (100 % abziehbar, KZ 62)</span>
                {ustBetrag.toFixed(2)} €
              </div>
            )}
            {!istEinfuhrUst && ustSatz > 0 && eingabeWert > 0 && (
              <div className="bg-slate-50 dark:bg-slate-900 rounded-lg p-3 text-xs text-slate-600 dark:text-slate-300 grid grid-cols-3 gap-2">
                <div>
                  <span className="block text-slate-400 dark:text-slate-500" title="ohne MwSt">Netto</span>
                  {netto.toFixed(2)} €
                </div>
                <div>
                  <span className="block text-slate-400 dark:text-slate-500">USt {ustSatz} %</span>
                  {ustBetrag.toFixed(2)} €
                </div>
                <div>
                  <span className={`block ${eingabeModus === 'netto' ? 'text-blue-500 font-medium' : 'text-slate-400 dark:text-slate-500'}`} title="mit MwSt">
                    Brutto {eingabeModus === 'netto' ? '(berechnet)' : ''}
                  </span>
                  {brutto.toFixed(2)} €
                </div>
              </div>
            )}

            {/* Vorsteuerabzug */}
            {art === 'Ausgabe' && !istKleinunternehmer && !istPrivatKategorie && !istNeutralKategorie && !ist25aAnkauf && (
              <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300 cursor-pointer">
                <input type="checkbox" {...register('vorsteuerabzug')} className="rounded" />
                <span className="flex items-center gap-1">
                  Vorsteuerabzug geltend machen
                  <InfoTooltip text="Du kannst die gezahlte Umsatzsteuer vom Finanzamt zurückholen (Vorsteuer). Gilt nur bei umsatzsteuerpflichtigen Betrieben – nicht bei Kleinunternehmern §19. Typisch: Büromaterial, Software, Telefon, Berufsausstattung. Nicht möglich: Versicherungen, private Ausgaben, steuerfreie Leistungen." />
                </span>
              </label>
            )}

            {/* Reverse Charge / Sonderfall */}
            {art === 'Ausgabe' && !istKleinunternehmer && !istPrivatKategorie && !istNeutralKategorie && !ist25aAnkauf && (
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1 flex items-center gap-1">
                  Steuerlicher Sonderfall (Reverse Charge)
                  <InfoTooltip text="Bei ig. Erwerb und §13b schuldest du die USt selbst (Reverse Charge). Der Rechnungsbetrag ist der Nettobetrag – die USt wird additiv berechnet und in der UStVA deklariert. Vorsteuer wird automatisch geltend gemacht." />
                </label>
                <select
                  {...register('ust_sonderfall')}
                  className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                >
                  <option value="">— keiner —</option>
                  <option value="ig_erwerb">Innergemeinschaftlicher Erwerb §1a UStG → KZ 89/93/61</option>
                  <option value="13b_abs1">§13b Abs. 1 – EU-Dienstleistungen → KZ 46/47/67</option>
                  <option value="13b_abs2">§13b Abs. 2 – Bauleistungen/Reinigung etc. → KZ 84/85/67</option>
                  <option value="einfuhr_ust">Einfuhrumsatzsteuer (Zoll/DHL-Nachforderung) → KZ 62</option>
                </select>
                {istEinfuhrUst ? (
                  <p className="mt-1 text-xs text-blue-600 dark:text-blue-400">
                    ℹ️ Trage den vollen von DHL/Zoll verlangten Einfuhrumsatzsteuer-Betrag ein – er wird komplett als Vorsteuer abgezogen (KZ 62), keine Aufteilung nötig. Einen Zollanteil (falls vorhanden) getrennt über die Kategorie „Zoll / Einfuhrabgaben" buchen.
                  </p>
                ) : ust_sonderfall && (
                  <p className="mt-1 text-xs text-blue-600 dark:text-blue-400">
                    ℹ️ Rechnungsbetrag = Nettobetrag. USt ({ustSatzStr} %) wird additiv berechnet und separat in der UStVA deklariert. Vorsteuer wird automatisch geltend gemacht.
                  </p>
                )}
              </div>
            )}

            {/* Issue #503/#617: Aufteilen - nur beim Anlegen (aufgeteilte Buchungen werden storniert,
                nicht bearbeitet), bei §13b oder einer Kategorie mit Voreinstellung */}
            {zeigeAufteilung && (
              <AufteilungFeld
                id="buchung-privatanteil"
                prozent={privatanteil}
                setProzent={setPrivatanteil}
                ziel={aufteilungZiel}
                setZiel={setAufteilungZiel}
                kategorien={kategorien}
                quelleId={kategorie_id}
                ist13b={ist13bBuchung}
                klein
              />
            )}

            {kassenstandUeberschrittenSingle && (
              <div className="flex items-start gap-2 bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg px-3 py-2 text-xs text-red-800 dark:text-red-300">
                <span className="mt-0.5 shrink-0">⛔</span>
                <span>
                  <strong>Kassenstand nicht ausreichend.</strong> Aktueller Kassenstand:{' '}
                  {formatEuro(kassenstand)} – Ausgabe: {formatEuro(bruttoSingle)}
                </span>
              </div>
            )}

            {singleMutation.isError && (
              <p className="text-red-600 text-sm">{(singleMutation.error as Error).message}</p>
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
                type="submit"
                disabled={isPending || kassenstandUeberschrittenSingle}
                className="flex-1 bg-blue-600 text-white rounded-lg py-2 text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
              >
                {isPending ? 'Speichert…' : 'Buchung speichern'}
              </button>
            </div>
          </form>
        )}

        {/* ================================================================
            SPLIT-BUCHUNG
        ================================================================ */}
        {isSplit && (
          <form onSubmit={handleSubmitS(onSubmitSplit)} className="space-y-4">
            {/* Art */}
            <div className="flex gap-3">
              {(['Einnahme', 'Ausgabe'] as const).map((a) => (
                <label key={a} className="flex-1 cursor-pointer">
                  <input type="radio" value={a} {...registerS('art')} className="sr-only" />
                  <div
                    className={`text-center py-2 rounded-lg border-2 font-medium text-sm transition-colors ${
                      artSplit === a
                        ? a === 'Einnahme'
                          ? 'border-green-500 bg-green-50 dark:bg-green-950 text-green-700 dark:text-green-300'
                          : 'border-red-500 bg-red-50 dark:bg-red-950 text-red-700 dark:text-red-300'
                        : 'border-slate-200 dark:border-slate-700 text-slate-500 dark:text-slate-400 hover:border-slate-300 dark:hover:border-slate-600'
                    }`}
                  >
                    {a}
                  </div>
                </label>
              ))}
            </div>

            {/* Zurück zu einfacher Buchung */}
            <button
              type="button"
              onClick={() => toggleSplit(false)}
              className="w-full flex items-center justify-between border border-dashed border-blue-200 dark:border-blue-800 rounded-lg px-3 py-2 text-sm text-blue-500 dark:text-blue-400 hover:border-blue-400 hover:bg-blue-50 dark:hover:bg-blue-950 transition-colors"
            >
              <span>← Zurück zur einfachen Buchung</span>
              <span className="text-xs text-slate-400 dark:text-slate-500">eine Position, eine Kategorie</span>
            </button>

            {/* Datum + Zahlungsart */}
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Datum</label>
                <Controller
                  name="datum"
                  control={controlS}
                  render={({ field }) => (
                    <DateInput
                      value={field.value ?? ''}
                      onChange={field.onChange}
                      className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                    />
                  )}
                />
                {errorsS.datum && (
                  <p className="text-red-500 text-xs mt-0.5">{errorsS.datum.message}</p>
                )}
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Zahlungsart</label>
                <label className="flex items-center gap-1.5 mb-1.5 text-xs text-slate-600 dark:text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={keineGeldbewegung}
                    onChange={(ev) => {
                      const checked = ev.target.checked
                      setKeineGeldbewegung(checked)
                      setValue('zahlungsart', checked ? 'Keine' : 'Bar')
                      setValueS('zahlungsart', checked ? 'Keine' : 'Bar')
                    }}
                    className="rounded"
                  />
                  <span className="flex items-center gap-1">
                    Kein Geldfluss
                    <InfoTooltip text="Für buchhalterische Vorgänge ohne tatsächlichen Geldfluss: AfA, Sachentnahmen, Eigenverbrauch. Es wird kein Kasseneintrag und kein Kontoauszug erzeugt." />
                  </span>
                </label>
                {!keineGeldbewegung && (
                  <select
                    {...registerS('zahlungsart', { onChange: () => waehleKonto(null) })}
                    className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                  >
                    {['Bar', 'Karte', 'Bank', 'PayPal'].map((z) => <option key={z}>{z}</option>)}
                    {artSplit === 'Ausgabe' && <option value="Privat">Privat bezahlt</option>}
                  </select>
                )}
                {!keineGeldbewegung && (
                  <div className="mt-2">
                    <ZahlungskontoAuswahl zahlungsart={zahlungsartSplit} value={kontoId} onChange={waehleKonto} id="split-konto" />
                  </div>
                )}
              </div>
            </div>

            {/* Externe Belegnr. */}
            <div>
              <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
                Externe Belegnr. <span className="text-slate-400 dark:text-slate-500 font-normal">(optional)</span>
              </label>
              <input
                type="text"
                {...registerS('externe_belegnr')}
                placeholder="z.B. Kassenbon-Nr."
                className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
              />
            </div>

            {/* Beleg (Issue #310) - ein Beleg gilt fuer die gesamte Split-Buchung */}
            <div>
              <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
                Belege <span className="text-slate-400 dark:text-slate-500 font-normal">(optional, auch mehrere, für alle Positionen gemeinsam)</span>
              </label>
              <BelegeAuswahl dateien={belegDateien} setDateien={setBelegDateien} />
            </div>

            {/* Kunde (nur Einnahmen) */}
            {artSplit === 'Einnahme' && (
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
                  Kunde <span className="text-slate-400 dark:text-slate-500 font-normal">(optional)</span>
                </label>
                <select
                  {...registerS('kunde_id')}
                  className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                >
                  <option value="">— kein Kunde —</option>
                  {(kunden ?? [])
                    .filter((k) => k.aktiv !== false)
                    .map((k) => {
                      const name = [k.firmenname, k.vorname, k.nachname].filter(Boolean).join(' ')
                      return (
                        <option key={k.id} value={k.id}>
                          {name}
                          {k.kundennummer ? ` (${k.kundennummer})` : ''}
                        </option>
                      )
                    })}
                </select>
              </div>
            )}

            {/* Lieferant (nur Ausgaben, Issue #566) */}
            {artSplit === 'Ausgabe' && (
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1" htmlFor="split-lieferant">
                  Lieferant <span className="text-slate-400 dark:text-slate-500 font-normal">(optional)</span>
                </label>
                <select
                  id="split-lieferant"
                  {...registerS('lieferant_id')}
                  className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                >
                  <option value="">— kein Lieferant —</option>
                  {lieferantenOptionen}
                </select>
              </div>
            )}

            {/* Eingabemodus-Umschalter für Split */}
            {!sperreUstAufNullSplit && (
              <div className="flex items-center justify-between bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2 text-sm">
                <span className="text-slate-600 dark:text-slate-300">
                  Beträge eingeben als:{' '}
                  <strong title={eingabeModus === 'brutto' ? 'mit MwSt' : 'ohne MwSt'}>{eingabeModus === 'brutto' ? 'Brutto' : 'Netto'}</strong>
                </span>
                <button
                  type="button"
                  onClick={toggleEingabeModus}
                  className="text-xs text-blue-600 hover:text-blue-700 underline"
                  title={eingabeModus === 'brutto' ? 'ohne MwSt' : 'mit MwSt'}
                >
                  {eingabeModus === 'brutto' ? 'Netto eingeben' : 'Brutto eingeben'}
                </button>
              </div>
            )}

            {/* Positionen */}
            <div>
              <div className="flex items-center justify-between mb-2">
                <label className="text-xs font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-wide">
                  Positionen
                </label>
                <button
                  type="button"
                  onClick={() =>
                    append({
                      beschreibung: '',
                      kategorie_id: '',
                      brutto_betrag: '',
                      ust_satz: sperreUstAufNullSplit ? '0' : '19',
                      vorsteuerabzug: true,
                    })
                  }
                  className="text-xs text-blue-600 hover:text-blue-700 font-medium"
                >
                  + Position hinzufügen
                </button>
              </div>

              <div className="space-y-3">
                {fields.map((field, i) => {
                  const inputVal = parseFloat(positionenSplit[i]?.brutto_betrag) || 0
                  const u = parseFloat(positionenSplit[i]?.ust_satz) || 0
                  let b: number, posNetto: number, posUst: number
                  if (eingabeModus === 'netto') {
                    posNetto = inputVal
                    posUst = u > 0 ? posNetto * u / 100 : 0
                    b = posNetto + posUst
                  } else {
                    b = inputVal
                    posNetto = u > 0 ? (b * 100) / (100 + u) : b
                    posUst = b - posNetto
                  }

                  return (
                    <div
                      key={field.id}
                      className="border border-slate-200 dark:border-slate-700 rounded-lg p-3 space-y-2 bg-slate-50 dark:bg-slate-900"
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                          Position {i + 1}
                        </span>
                        {fields.length > 2 && (
                          <button
                            type="button"
                            onClick={() => remove(i)}
                            className="text-xs text-red-400 hover:text-red-600"
                          >
                            Entfernen
                          </button>
                        )}
                      </div>

                      <input
                        type="text"
                        {...registerS(`positionen.${i}.beschreibung`)}
                        placeholder="Beschreibung *"
                        className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-slate-700 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500"
                      />
                      {errorsS.positionen?.[i]?.beschreibung && (
                        <p className="text-red-500 text-xs">
                          {errorsS.positionen[i]?.beschreibung?.message}
                        </p>
                      )}

                      <div className="grid grid-cols-2 gap-2">
                        {/* Kategorie */}
                        <Controller
                          control={controlS}
                          name={`positionen.${i}.kategorie_id`}
                          render={({ field: f }) => (
                            <select
                              value={f.value}
                              onChange={(e) => handleSplitKategorieChange(i, e.target.value)}
                              className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-slate-700 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500"
                            >
                              <option value="">— Kategorie —</option>
                              {renderKategorieOptgroups(artSplit)}
                            </select>
                          )}
                        />

                        {/* Brutto */}
                        <div>
                          <input
                            type="number"
                            step="0.01"
                            min="0.01"
                            {...registerS(`positionen.${i}.brutto_betrag`)}
                            placeholder={eingabeModus === 'brutto' ? 'Brutto (€)' : 'Netto (€)'}
                            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-slate-700 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500"
                          />
                          {errorsS.positionen?.[i]?.brutto_betrag && (
                            <p className="text-red-500 text-xs mt-0.5">
                              {errorsS.positionen[i]?.brutto_betrag?.message}
                            </p>
                          )}
                        </div>
                      </div>

                      <div className="grid grid-cols-2 gap-2 items-center">
                        <select
                          {...registerS(`positionen.${i}.ust_satz`)}
                          disabled={sperreUstAufNullSplit}
                          className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-slate-700 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:bg-slate-100 dark:disabled:bg-slate-800 disabled:text-slate-400 dark:disabled:text-slate-500 disabled:cursor-not-allowed"
                        >
                          {sperreUstAufNullSplit ? (
                            <option value="0">0 % (§19 UStG)</option>
                          ) : (
                            aktiveSaetze.map((s) => {
                              const val = String(parseFloat(s.satz))
                              return <option key={s.id} value={val}>{val} %</option>
                            })
                          )}
                        </select>

                        {artSplit === 'Ausgabe' && !istKleinunternehmer ? (
                          <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300 cursor-pointer">
                            <input
                              type="checkbox"
                              {...registerS(`positionen.${i}.vorsteuerabzug`)}
                              className="rounded"
                            />
                            <span className="flex items-center gap-1">
                              Vorsteuerabzug
                              <InfoTooltip text="Du kannst die gezahlte Umsatzsteuer vom Finanzamt zurückholen (Vorsteuer). Gilt nur bei umsatzsteuerpflichtigen Betrieben – nicht bei Kleinunternehmern §19. Typisch: Büromaterial, Software, Telefon, Berufsausstattung. Nicht möglich: Versicherungen, private Ausgaben, steuerfreie Leistungen." />
                            </span>
                          </label>
                        ) : (
                          <div />
                        )}
                      </div>

                      {u > 0 && inputVal > 0 && (
                        <div className="bg-white dark:bg-slate-800 rounded p-2 text-xs text-slate-500 dark:text-slate-300 grid grid-cols-3 gap-1">
                          <div>
                            <span className="block text-slate-400 dark:text-slate-500" title="ohne MwSt">Netto</span>
                            {posNetto.toFixed(2)} €
                          </div>
                          <div>
                            <span className="block text-slate-400 dark:text-slate-500">USt {u} %</span>
                            {posUst.toFixed(2)} €
                          </div>
                          <div>
                            <span className={`block ${eingabeModus === 'netto' ? 'text-blue-500 font-medium' : 'text-slate-400 dark:text-slate-500'}`} title="mit MwSt">
                              Brutto {eingabeModus === 'netto' ? '→' : ''}
                            </span>
                            {b.toFixed(2)} €
                          </div>
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>

              {gesamtBrutto > 0 && (
                <div className="mt-3 flex justify-between items-center bg-slate-100 dark:bg-slate-700 rounded-lg px-4 py-2 text-sm font-semibold text-slate-700 dark:text-slate-200">
                  <span>Gesamt-Brutto</span>
                  <span>{formatEuro(gesamtBrutto)}</span>
                </div>
              )}
            </div>

            {kassenstandUeberschrittenSplit && (
              <div className="flex items-start gap-2 bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg px-3 py-2 text-xs text-red-800 dark:text-red-300">
                <span className="mt-0.5 shrink-0">⛔</span>
                <span>
                  <strong>Kassenstand nicht ausreichend.</strong> Aktueller Kassenstand:{' '}
                  {formatEuro(kassenstand)} – Ausgabe gesamt: {formatEuro(bruttoSplit)}
                </span>
              </div>
            )}

            {splitMutation.isError && (
              <p className="text-red-600 text-sm">{(splitMutation.error as Error).message}</p>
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
                type="submit"
                disabled={isPending || kassenstandUeberschrittenSplit}
                className="flex-1 bg-blue-600 text-white rounded-lg py-2 text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
              >
                {isPending ? 'Speichert…' : `${fields.length} Positionen speichern`}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>

    {showNeuKategorie && (
      <KategorieErstellenModal
        onClose={() => setShowNeuKategorie(false)}
        onSave={(neu) => {
          setShowNeuKategorie(false)
          setValue('kategorie_id', String(neu.id))
        }}
      />
    )}
    </>
  )
}


// Issue #568 Stufe 2: vorhandene Belege (ansehen/entfernen) + neu ausgewählte Dateien (mehrere)
function BelegeAuswahl({ vorhanden = [], onAnsehen, onEntfernen, entfernenLaeuft, dateien, setDateien }: {
  vorhanden?: JournalAnhang[]
  onAnsehen?: (a: JournalAnhang) => void
  onEntfernen?: (a: JournalAnhang) => void
  entfernenLaeuft?: boolean
  dateien: File[]
  setDateien: (f: File[]) => void
}) {
  const zeile = 'flex items-center gap-2 text-sm bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2'
  return (
    <div className="space-y-1.5">
      {vorhanden.map((a) => (
        <div key={a.anhang_id || a.id} className={zeile}>
          <button
            type="button"
            onClick={() => onAnsehen?.(a)}
            className="flex-1 text-left text-blue-600 dark:text-blue-400 hover:underline truncate"
          >
            📎 {a.original_name}
          </button>
          {onEntfernen && (
            <button
              type="button"
              onClick={() => onEntfernen(a)}
              disabled={entfernenLaeuft}
              title="Beleg entfernen"
              aria-label={`Beleg ${a.original_name} entfernen`}
              className="text-slate-400 hover:text-red-600 dark:hover:text-red-400 disabled:opacity-50"
            >
              ✕
            </button>
          )}
        </div>
      ))}
      {dateien.map((d, i) => (
        <div key={`${d.name}-${i}`} className={zeile}>
          <span className="flex-1 truncate">📎 {d.name} <span className="text-slate-400 dark:text-slate-500">(wird beim Speichern hochgeladen)</span></span>
          <button
            type="button"
            onClick={() => setDateien(dateien.filter((_, j) => j !== i))}
            title="Auswahl verwerfen"
            aria-label={`Auswahl ${d.name} verwerfen`}
            className="text-slate-400 hover:text-red-600 dark:hover:text-red-400"
          >
            ✕
          </button>
        </div>
      ))}
      <label className="flex items-center gap-2 cursor-pointer text-sm text-slate-500 dark:text-slate-400 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2.5 border border-dashed border-slate-300 dark:border-slate-600 hover:border-blue-400 dark:hover:border-blue-500 transition-colors">
        <span>📎</span>
        <span>{vorhanden.length + dateien.length > 0 ? 'Weiteren Beleg anhängen' : 'PDF oder Bild anhängen'}</span>
        <input
          type="file"
          multiple
          accept="application/pdf,image/jpeg,image/png,image/tiff"
          className="hidden"
          onChange={(e) => {
            const neu = Array.from(e.target.files ?? [])
            if (neu.length) setDateien([...dateien, ...neu])
            e.target.value = ''
          }}
        />
      </label>
    </div>
  )
}
