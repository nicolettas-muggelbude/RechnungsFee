import { useState, useEffect, useRef } from 'react'
import { useAnsicht } from '../../hooks/useAnsicht'
import { useSplitterBreite } from '../../hooks/useSplitterBreite'
import { useDetailBreite } from '../../hooks/useDetailBreite'
import { DetailTrennlinie } from '../../components/DetailTrennlinie'
import { DateInput } from '../../components/DateInput'
import { letzteZahlungsdatumWahl, merkeZahlungsdatumWahl } from '../../utils/zahlungsdatumWahl'
import { letzteZahlungsart, merkeZahlungsart } from '../../utils/zahlungsartWahl'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  getProformas, getKunden, getUstSaetze, getUnternehmen,
  createRechnung, updateRechnung, deleteRechnung,
  rechnungAusProforma,
  openUrl, getApiBase, isTauri, openInPdfWindow, downloadPdfForMail, meldeVerlauf,
  getDokumentenPakete, oeffnePaketVorschau,
  type Rechnung, type ArtikelSuche,
  dokumentPdfUrl,
} from '../../api/client'
import { ArtikelAutocomplete } from '../../components/ArtikelAutocomplete'
import { MailDialog, dokumentMailVorlage, mailTextErgaenzen } from '../../components/MailDialog'
import { sendeUeberThunderbird, ThunderbirdNichtGefundenError, paketAnhaenge } from '../../utils/thunderbirdVersand'
import { empfaengerText, mailtoCc } from '../../utils/mailAdressen'
import { ThunderbirdInstallHinweis } from '../../components/ThunderbirdInstallHinweis'
import { PaketMailtoWarnung } from '../../components/PaketMailtoWarnung'
import { StammdatenCombobox } from '../../components/StammdatenCombobox'
import { LieferadresseAuswahl, RechnungsadresseAuswahl } from '../../components/EmpfaengerAuswahl'
import { KundeErstellenModal } from '../../components/KundeErstellenModal'
import { einmalkundeVorbelegung } from '../../utils/einmalkunde'
import { useRechnungVorschau } from '../../hooks/useRechnungVorschau'
import type { RechnungVorschauRequest } from '../../api/client'
import MarkdownTextfeld from '../../components/MarkdownTextfeld'
import DuplizierenKnopf from '../../components/DuplizierenKnopf'
import { RabattZelle } from '../../components/PositionsRabatt'
import { rabattAusPosition, rabattPayload, rabattHinweis } from '../../utils/positionsRabatt'

// ---------------------------------------------------------------------------
// Hilfsfunktionen
// ---------------------------------------------------------------------------

function formatDatum(iso: string | null | undefined) {
  if (!iso) return '—'
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

function heuteIso() {
  return new Date().toISOString().slice(0, 10)
}

const inputCls = "w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100 dark:placeholder-slate-400"

// ---------------------------------------------------------------------------
// Positions-Tabelle (identisch zu Angebote)
// ---------------------------------------------------------------------------

interface Pos {
  beschreibung: string
  menge: string
  einheit: string
  einzelpreis: string
  ust_satz: string
  rabatt_prozent?: string
  rabatt_betrag?: string  // Issue #713
  artikel_id?: number
  leistungsdatum?: string  // Issue #594
}

function leerePos(): Pos {
  return { beschreibung: '', menge: '1', einheit: 'Stk.', einzelpreis: '', ust_satz: '19' }
}

type EingabeModus = 'brutto' | 'netto'

function stepFuerEinheit(einheit: string | undefined | null): number {
  const e = (einheit ?? '').trim().toLowerCase()
  return /^(kg|g|mg|t|l|ml|dl|cl|m[²³]|m|cm|mm)$/.test(e) ? 0.001 : 1
}

function adjustMenge(current: string, step: number): string {
  const n = parseFloat(current.replace(',', '.')) || 0
  const r = Math.max(0, Math.round((n + step) * 1000) / 1000)
  return r % 1 === 0 ? String(r) : String(r).replace('.', ',')
}

// "0" ist eine gültige Menge (z. B. optionale Position) - anders als bei einem leeren/ungültigen
// Feld darf das "|| 1" hier nicht greifen, sonst verschwindet die 0 wieder (Issue #414).
function parseMenge(menge: string): number {
  const n = parseFloat(menge.replace(',', '.'))
  return Number.isNaN(n) ? 1 : n
}

// Rein optische Rundung auf 2 Nachkommastellen (z. B. bei Artikel-Übernahme mit 4 Nachkommastellen
// aus Issue #332/#344) - der gespeicherte Wert selbst bleibt exakt, siehe editingPreisIdx unten.
function formatPreis(preis: string): string {
  const n = parseFloat(preis.replace(',', '.'))
  return Number.isNaN(n) ? preis : n.toFixed(2).replace('.', ',')
}

function formatMenge(v: string | number): string {
  const n = parseFloat(String(v).replace(',', '.'))
  if (isNaN(n)) return String(v)
  return new Intl.NumberFormat('de-DE', { maximumFractionDigits: 3 }).format(n)
}

function PositionenTabelle({
  positionen, onChange, ustSaetze, onArtikelWahl, eingabeModus, summen, istKleinunternehmer, mitDatum,
}: {
  positionen: Pos[]
  onChange: (p: Pos[]) => void
  ustSaetze: { satz: string }[]
  onArtikelWahl: (i: number, a: ArtikelSuche) => void
  eingabeModus: EingabeModus
  summen: { netto: number; ust: number; brutto: number }
  istKleinunternehmer: boolean
  mitDatum: boolean  // Issue #594: Leistungsdatum je Position
}) {
  function update(i: number, field: keyof Pos, val: string) {
    onChange(positionen.map((p, idx) => idx === i ? { ...p, [field]: val } : p))
  }

  // Während der Bearbeitung den vollen eingegebenen/exakten Wert zeigen, sonst gerundet auf
  // 2 Nachkommastellen (nur die Anzeige - der Wert selbst bleibt für die Berechnung exakt).
  const [editingPreisIdx, setEditingPreisIdx] = useState<number | null>(null)

  const cellInput = "w-full border-0 outline-none bg-transparent text-slate-700 dark:text-slate-200 text-xs"

  return (
    <div className="border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden">
      <table className="w-full text-xs">
        <thead className="bg-slate-50 dark:bg-slate-900">
          <tr>
            {mitDatum && <th className="px-3 py-2 text-left text-slate-500 dark:text-slate-400 font-medium w-32">Datum</th>}
            <th className="px-3 py-2 text-left text-slate-500 dark:text-slate-400 font-medium">Beschreibung</th>
            <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium w-16">Menge</th>
            <th className="px-3 py-2 text-left text-slate-500 dark:text-slate-400 font-medium w-20">Einheit</th>
            <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium w-24" title={eingabeModus === 'netto' ? 'ohne MwSt' : 'mit MwSt'}>
              {eingabeModus === 'netto' ? 'Netto (€)' : 'Brutto (€)'}
            </th>
            <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium w-24">Rabatt</th>
            <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium w-16">USt %</th>
            <th className="px-3 py-2 w-8" />
          </tr>
        </thead>
        <tbody>
          {positionen.map((pos, i) => (
            <tr key={i} className="border-t border-slate-100 dark:border-slate-700">
              {mitDatum && (
                <td className="px-2 py-1.5">
                  <input type="date" value={pos.leistungsdatum ?? ''} aria-label="Leistungsdatum"
                    onChange={e => update(i, 'leistungsdatum', e.target.value)} className={cellInput} />
                </td>
              )}
              <td className="px-2 py-1.5">
                <ArtikelAutocomplete
                  value={pos.beschreibung}
                  onChange={v => update(i, 'beschreibung', v)}
                  onArtikelWahl={a => onArtikelWahl(i, a)}
                  placeholder="Beschreibung oder Artikel suchen"
                  inputClassName="w-full border-0 outline-none bg-transparent text-slate-700 dark:text-slate-200 text-xs placeholder-slate-400 dark:placeholder-slate-500"
                />
              </td>
              <td className="px-2 py-1.5">
                <div className="flex items-center gap-0.5 justify-end">
                  <button type="button" tabIndex={-1}
                    onClick={() => update(i, 'menge', adjustMenge(pos.menge, -stepFuerEinheit(pos.einheit)))}
                    className="text-slate-300 hover:text-blue-500 dark:text-slate-600 dark:hover:text-blue-400 leading-none shrink-0 text-base">−</button>
                  <input value={pos.menge} onChange={e => update(i, 'menge', e.target.value)}
                    type="text" className="w-8 border-0 outline-none bg-transparent text-center text-slate-700 dark:text-slate-200 text-xs" />
                  <button type="button" tabIndex={-1}
                    onClick={() => update(i, 'menge', adjustMenge(pos.menge, +stepFuerEinheit(pos.einheit)))}
                    className="text-slate-300 hover:text-blue-500 dark:text-slate-600 dark:hover:text-blue-400 leading-none shrink-0 text-base">+</button>
                </div>
              </td>
              <td className="px-2 py-1.5">
                <input value={pos.einheit} onChange={e => update(i, 'einheit', e.target.value)}
                  placeholder="Stk." className={cellInput} />
              </td>
              <td className="px-2 py-1.5">
                <input
                  value={editingPreisIdx === i ? pos.einzelpreis : formatPreis(pos.einzelpreis)}
                  onChange={e => update(i, 'einzelpreis', e.target.value)}
                  onFocus={() => setEditingPreisIdx(i)}
                  onBlur={() => setEditingPreisIdx(null)}
                  type="text" placeholder="0,00" className={`${cellInput} text-right`} />
              </td>
              <td className="px-2 py-1.5">
                <RabattZelle pos={pos} inputClassName={cellInput}
                  onChange={f => onChange(positionen.map((p, idx) => idx === i ? { ...p, ...f } : p))} />
              </td>
              <td className="px-2 py-1.5">
                {istKleinunternehmer ? (
                  <div className="text-right text-xs text-slate-400 dark:text-slate-500 px-1">§19</div>
                ) : (
                  <select value={pos.ust_satz} onChange={e => update(i, 'ust_satz', e.target.value)}
                    className={`${cellInput} text-right`}>
                    {ustSaetze.map(u => (
                      <option key={u.satz} value={u.satz}>{u.satz} %</option>
                    ))}
                  </select>
                )}
              </td>
              <td className="px-2 py-1.5 text-center">
                {positionen.length > 1 && (
                  <button type="button" onClick={() => onChange(positionen.filter((_, idx) => idx !== i))}
                    className="text-slate-300 hover:text-red-500 text-base leading-none">×</button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot className="bg-slate-50 dark:bg-slate-900 border-t border-slate-200 dark:border-slate-700">
          {!istKleinunternehmer && (
            <>
              <tr>
                <td colSpan={mitDatum ? 5 : 4} className="px-3 py-2 text-right text-slate-500 dark:text-slate-400" title="ohne MwSt">
                  Netto{eingabeModus === 'brutto' && <span className="text-slate-400 dark:text-slate-500"> (berechnet)</span>}
                </td>
                <td colSpan={3} className="px-3 py-2 text-right font-medium text-slate-700 dark:text-slate-200">
                  {summen.netto.toFixed(2).replace('.', ',')} €
                </td>
              </tr>
              <tr className="border-t border-slate-100 dark:border-slate-700">
                <td colSpan={mitDatum ? 5 : 4} className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 text-xs">USt</td>
                <td colSpan={3} className="px-3 py-2 text-right text-slate-600 dark:text-slate-300">
                  {summen.ust.toFixed(2).replace('.', ',')} €
                </td>
              </tr>
            </>
          )}
          <tr className="border-t border-slate-100 dark:border-slate-700">
            <td colSpan={mitDatum ? 5 : 4} className="px-3 py-2 text-right font-semibold text-slate-700 dark:text-slate-200" title="mit MwSt">Brutto</td>
            <td colSpan={3} className="px-3 py-2 text-right font-semibold text-slate-800 dark:text-slate-100">
              {summen.brutto.toFixed(2).replace('.', ',')} €
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Formular
// ---------------------------------------------------------------------------

function ProformaFormular({
  initial,
  vorKundeId,
  onSpeichern,
  onAbbrechen,
}: {
  initial?: Rechnung
  vorKundeId?: string
  onSpeichern: (id: number) => void
  onAbbrechen: () => void
}) {
  const qc = useQueryClient()
  const [fehler, setFehler] = useState<string | null>(null)
  const [laedt, setLaedt] = useState(false)

  const { data: kunden } = useQuery({ queryKey: ['kunden'], queryFn: getKunden })
  const { data: ustSaetze } = useQuery({ queryKey: ['ust-saetze'], queryFn: getUstSaetze })

  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 5 })

  const [partnerId, setPartnerId] = useState(initial?.kunde_id?.toString() ?? vorKundeId ?? '')
  // Issue #495: Rechnungsadresse (Filiale statt Stammanschrift) und Lieferadresse ('' = keine)
  const [empfaengerId, setEmpfaengerId] = useState(initial?.empfaenger_adresse_id?.toString() ?? '')
  const [lieferadresseId, setLieferadresseId] = useState(initial?.lieferadresse_id?.toString() ?? '')
  const [partnerFreitext, setPartnerFreitext] = useState(initial?.partner_freitext ?? '')
  const [partnerStrasse, setPartnerStrasse] = useState(initial?.partner_strasse ?? '')
  const [partnerHausnummer, setPartnerHausnummer] = useState(initial?.partner_hausnummer ?? '')
  const [partnerPlz, setPartnerPlz] = useState(initial?.partner_plz ?? '')
  const [partnerOrt, setPartnerOrt] = useState(initial?.partner_ort ?? '')
  const [partnerLand, setPartnerLand] = useState(initial?.partner_land ?? '')
  const [showNeuKunde, setShowNeuKunde] = useState(false)
  const [datum, setDatum] = useState(initial?.datum ?? heuteIso())
  const [faelligAm, setFaelligAm] = useState(initial?.faellig_am ?? '')
  const [notizen, setNotizen] = useState(initial?.notizen ?? '')
  const [paketId, setPaketId] = useState(initial?.dokumentenpaket_id?.toString() ?? '')
  const { data: pakete } = useQuery({ queryKey: ['dokumentenpakete'], queryFn: getDokumentenPakete })
  const [einleitungstext, setEinleitungstext] = useState(initial?.einleitungstext ?? '')
  const [schlusstext, setSchlusstext] = useState(initial?.schlusstext ?? '')
  const [eingabeModus, setEingabeModus] = useState<EingabeModus>(initial?.eingabemodus ?? 'brutto')
  const [rabattModus, setRabattModus] = useState<'prozent' | 'betrag'>(
    initial?.rabatt_betrag && parseFloat(String(initial.rabatt_betrag)) > 0 ? 'betrag' : 'prozent'
  )
  const [rabatt, setRabatt] = useState<string>(
    initial?.rabatt_betrag && parseFloat(String(initial.rabatt_betrag)) > 0
      ? String(parseFloat(String(initial.rabatt_betrag)))
      : initial?.rabatt_prozent && parseFloat(String(initial.rabatt_prozent)) > 0
        ? String(parseFloat(String(initial.rabatt_prozent)))
        : ''
  )
  const rabattNum = parseFloat(rabatt.replace(',', '.')) || 0

  // Automatisch auf Netto wechseln wenn eine Firma (B2B) gewählt wird - nur bei neuen
  // Proformarechnungen, nicht beim Bearbeiten (sonst würde das Öffnen zum Editieren still
  // die Berechnungsgrundlage wechseln, siehe Issue #332)
  useEffect(() => {
    if (initial || !partnerId || !kunden) return
    const k = kunden.find(k => String(k.id) === partnerId)
    if (k) setEingabeModus(k.firmenname?.trim() ? 'netto' : 'brutto')
  }, [partnerId, kunden])

  // faellig_am aus Unternehmens-Standard berechnen wenn noch leer. Standard-Zahlungsziel
  // explizit 0 = in den Einstellungen deaktiviert (kein eigenes Ein/Aus-Feld dafür
  // vorhanden) - dann keine Fälligkeit vorschlagen statt "fällig heute" (Issue #411).
  useEffect(() => {
    if (initial || faelligAm) return
    if (unternehmen?.standard_zahlungsziel === 0) return
    const tage = unternehmen?.standard_zahlungsziel ?? 14
    const d = new Date(datum)
    d.setDate(d.getDate() + tage)
    setFaelligAm(d.toISOString().slice(0, 10))
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [unternehmen, datum])

  const ausgewaehlterKunde = partnerId ? kunden?.find((k) => String(k.id) === partnerId) : undefined
  const ausgewaehlterKundeGesperrt = !!ausgewaehlterKunde?.mahnung_gesperrt
  const ausgewaehlterKundeWarnung = !ausgewaehlterKundeGesperrt && !!ausgewaehlterKunde?.mahnung_warnung

  const ustSaetzeListe = ustSaetze?.filter(u => u.ist_aktiv) ?? []
  const defaultSatz = unternehmen?.ist_kleinunternehmer
    ? '0'
    : (ustSaetze?.find(u => u.ist_default)?.satz
        ?? ustSaetze?.find(u => parseFloat(u.satz) === 19)?.satz
        ?? '19')

  const [positionen, setPositionen] = useState<Pos[]>(() => {
    if (initial?.positionen?.length) {
      return initial.positionen.map(p => ({
        beschreibung: p.beschreibung,
        menge: String(p.menge),
        einheit: p.einheit,
        einzelpreis: String(p.netto),
        ust_satz: String(p.ust_satz),
        ...rabattAusPosition(p),
        leistungsdatum: p.leistungsdatum ?? '',
      }))
    }
    return [leerePos()]
  })

  // Sobald UstSätze/Unternehmen geladen sind, default-Satz der leeren Positionen korrigieren
  useEffect(() => {
    if (!ustSaetze?.length || initial) return
    setPositionen(prev => prev.map(p =>
      p.einzelpreis === '' ? { ...p, ust_satz: defaultSatz } : p
    ))
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ustSaetze, unternehmen?.ist_kleinunternehmer])

  // Summen kommen ausschließlich vom Backend (Issue #332) - das Formular rechnet nicht selbst
  const vorschauRequest: RechnungVorschauRequest | null = positionen.some(p => p.beschreibung.trim() && p.einzelpreis.trim())
    ? {
        eingabemodus: eingabeModus,
        positionen: positionen
          .filter(p => p.einzelpreis.trim())
          .map(p => ({
            beschreibung: p.beschreibung || '-',
            menge: String(parseMenge(p.menge)),
            einheit: p.einheit || 'Stk.',
            netto: p.einzelpreis.replace(',', '.'),
            ust_satz: unternehmen?.ist_kleinunternehmer ? '0' : String(parseFloat(p.ust_satz) || 0),
            artikel_id: p.artikel_id,
            ...rabattPayload(p),
          })),
        rabatt_prozent: rabattNum > 0 && rabattModus === 'prozent' ? rabattNum : undefined,
        rabatt_betrag: rabattNum > 0 && rabattModus === 'betrag' ? rabattNum : undefined,
      }
    : null
  const { vorschau } = useRechnungVorschau(vorschauRequest)
  const summen = vorschau
    ? { netto: parseFloat(vorschau.netto_gesamt), ust: parseFloat(vorschau.ust_gesamt), brutto: parseFloat(vorschau.brutto_gesamt) }
    : { netto: 0, ust: 0, brutto: 0 }

  function fillPositionFromArtikel(i: number, a: ArtikelSuche) {
    const ust_satz = a.differenzbesteuerung ? '0'
      : (ustSaetze?.find(u => parseFloat(u.satz) === parseFloat(a.steuersatz))?.satz ?? a.steuersatz)
    // Weder vk_netto noch vk_brutto auf 2 Nachkommastellen runden (Issue #332/#344) - je nachdem
    // welcher der beiden Preise beim Artikel die eingegebene Wahrheit war, ist der jeweils andere
    // nur mit 4 Nachkommastellen exakt reproduzierbar (sonst weicht eine Netto-Rechnung von einer
    // Brutto-Rechnung mit demselben Artikel ab).
    const preis = eingabeModus === 'netto' ? a.vk_netto : a.vk_brutto
    setPositionen(prev => prev.map((p, idx) =>
      // Issue #468: Artikelbeschreibung mitnehmen, wie in Rechnung/Auftrag
      idx !== i ? p : { ...p, beschreibung: a.beschreibung ? `${a.bezeichnung}\n${a.beschreibung}` : a.bezeichnung, einheit: a.einheit, einzelpreis: preis, ust_satz, artikel_id: a.id }
    ))
  }

  async function submit(e: React.FormEvent, istEntwurf: boolean) {
    e.preventDefault()
    if (!partnerId && !partnerFreitext.trim()) { setFehler('Bitte einen Kunden wählen oder einen Namen eingeben.'); return }
    if (positionen.some(p => !p.beschreibung.trim())) { setFehler('Alle Positionen benötigen eine Beschreibung.'); return }

    setLaedt(true)
    setFehler(null)
    try {
      const posPayload = positionen.map((p) => {
        return {
          beschreibung: p.beschreibung.trim(),
          menge: String(parseMenge(p.menge)),
          einheit: p.einheit || 'Stk.',
          netto: p.einzelpreis.replace(',', '.') || '0',
          ust_satz: unternehmen?.ist_kleinunternehmer ? '0' : String(parseFloat(p.ust_satz) || 0),
          artikel_id: p.artikel_id,
          ...rabattPayload(p),
          leistungsdatum: p.leistungsdatum || undefined,
        }
      })

      const payload = {
        typ: 'ausgang' as const,
        datum,
        faellig_am: faelligAm || null,  // Issue #697: geleerte Fälligkeit beim Bearbeiten übernehmen
        kunde_id: partnerId ? parseInt(partnerId) : undefined,
        partner_freitext: partnerFreitext || undefined,
        // null statt undefined: „wieder an den Kunden“ muss beim Bearbeiten ankommen
        empfaenger_adresse_id: partnerId && empfaengerId ? parseInt(empfaengerId) : null,
        lieferadresse_id: partnerId && lieferadresseId ? parseInt(lieferadresseId) : null,
        partner_strasse: !partnerId && partnerStrasse ? partnerStrasse : undefined,
        partner_hausnummer: !partnerId && partnerHausnummer ? partnerHausnummer : undefined,
        partner_plz: !partnerId && partnerPlz ? partnerPlz : undefined,
        partner_ort: !partnerId && partnerOrt ? partnerOrt : undefined,
        partner_land: !partnerId && partnerLand && partnerLand !== 'DE' ? partnerLand : undefined,
        notizen: notizen || null,  // Issue #522: null, damit eine entfernte Notiz beim Backend ankommt
        dokumentenpaket_id: paketId ? parseInt(paketId) : null,
        // Issue #368: null statt undefined - nur so kommt ein bewusst geleertes Feld beim
        // Bearbeiten als "explizit geleert" im Backend an (model_fields_set).
        einleitungstext: einleitungstext || null,
        schlusstext: schlusstext || null,
        dokument_typ: 'Proforma' as const,
        ist_entwurf: istEntwurf,
        eingabemodus: eingabeModus,
        rabatt_prozent: rabattNum > 0 && rabattModus === 'prozent' ? rabattNum : undefined,
        rabatt_betrag: rabattNum > 0 && rabattModus === 'betrag' ? rabattNum : undefined,
        positionen: posPayload,
      }

      let result: Rechnung
      if (initial) {
        result = await updateRechnung(initial.id, payload)
      } else {
        result = await createRechnung(payload)
      }
      qc.invalidateQueries({ queryKey: ['proformas'] })
      onSpeichern(result.id)
    } catch (e: any) {
      setFehler(e?.message ?? 'Fehler beim Speichern.')
    } finally {
      setLaedt(false)
    }
  }

  return (
    <form onSubmit={(e) => e.preventDefault()} className="space-y-5">
      <div className="grid grid-cols-2 gap-4">
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Datum</label>
          <DateInput value={datum} onChange={setDatum} className={inputCls} />
        </div>
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Zahlungsziel</label>
          <DateInput value={faelligAm} onChange={setFaelligAm} className={inputCls} />
        </div>
      </div>

      <div>
        <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Kunde *</label>
        <div className="flex gap-1">
          <div className="flex-1">
            <StammdatenCombobox
              items={(kunden ?? []).filter(k => k.id != null).map(k => ({
                id: k.id as number,
                label: k.firmenname || [k.vorname, k.nachname].filter(Boolean).join(' '),
              }))}
              selectedId={partnerId ? parseInt(partnerId) : null}
              freitext={partnerFreitext}
              onChange={(id, text) => {
                setPartnerId(id != null ? String(id) : '')
                setPartnerFreitext(text)
                if (id != null) {
                  setPartnerStrasse(''); setPartnerHausnummer('')
                  setPartnerPlz(''); setPartnerOrt(''); setPartnerLand('')
                }
              }}
              placeholder="Kunde suchen oder frei eingeben…"
            />
          </div>
          <button
            type="button"
            onClick={() => setShowNeuKunde(true)}
            title="Neuen Kunden anlegen"
            className="shrink-0 px-2.5 rounded-lg border border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700 text-base leading-none"
          >+</button>
        </div>
        {showNeuKunde && (
          <KundeErstellenModal
            initial={einmalkundeVorbelegung(partnerId, {
              name: partnerFreitext, strasse: partnerStrasse, hausnummer: partnerHausnummer,
              plz: partnerPlz, ort: partnerOrt, land: partnerLand,
            })}
            onClose={() => setShowNeuKunde(false)}
            onSave={(neu) => {
              setShowNeuKunde(false)
              setPartnerId(String(neu.id ?? ''))
              setPartnerFreitext(neu.firmenname ?? [neu.vorname, neu.nachname].filter(Boolean).join(' '))
            }}
          />
        )}
        {ausgewaehlterKundeGesperrt && (
          <div className="mt-2 flex items-start gap-2 bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg px-3 py-2 text-xs text-red-700 dark:text-red-300">
            <span className="shrink-0">🔒</span>
            <span>
              Dieser Kunde ist wegen ausstehender Mahnungen gesperrt. Neue Dokumente können erst nach Entsperren (Kundenstamm) angelegt werden.
            </span>
          </div>
        )}
        {ausgewaehlterKundeWarnung && (
          <div className="mt-2 flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-700 dark:text-amber-300">
            <span className="shrink-0">⚠️</span>
            <span>
              Dieser Kunde hat ausstehende Mahnungen. Neue Dokumente sind weiterhin möglich, bitte offene Mahnungen prüfen.
            </span>
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <RechnungsadresseAuswahl
          kundeId={partnerId ? parseInt(partnerId) : null}
          value={empfaengerId}
          onChange={setEmpfaengerId}
          className={inputCls}
        />
        <LieferadresseAuswahl
          kundeId={partnerId ? parseInt(partnerId) : null}
          value={lieferadresseId}
          onChange={setLieferadresseId}
          className={inputCls}
        />
      </div>

      {/* Einmalkunde-Adresse */}
      {!partnerId && partnerFreitext.trim() && (
        <div className="rounded-lg border border-dashed border-slate-300 dark:border-slate-600 bg-slate-50 dark:bg-slate-800/50 p-3 space-y-2">
          <p className="text-xs text-slate-500 dark:text-slate-400">Adresse des Einmalkunden (optional – erscheint im PDF)</p>
          <div className="flex gap-2">
            <input type="text" value={partnerStrasse} onChange={e => setPartnerStrasse(e.target.value)} placeholder="Straße"
              className="flex-1 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
            <input type="text" value={partnerHausnummer} onChange={e => setPartnerHausnummer(e.target.value)} placeholder="Nr."
              className="w-24 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
          </div>
          <div className="flex gap-2">
            <input type="text" value={partnerPlz} onChange={e => setPartnerPlz(e.target.value)} placeholder="PLZ"
              className="w-28 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
            <input type="text" value={partnerOrt} onChange={e => setPartnerOrt(e.target.value)} placeholder="Ort"
              className="flex-1 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
            <input type="text" value={partnerLand} onChange={e => setPartnerLand(e.target.value.toUpperCase().slice(0, 2))} placeholder="DE" maxLength={2}
              className="w-20 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 uppercase" />
          </div>
        </div>
      )}

      <div>
        <div className="flex items-center justify-between mb-2">
          <label className="text-sm font-medium text-slate-700 dark:text-slate-200">Positionen *</label>
          <div className="flex items-center gap-3">
            <button type="button" onClick={() => setEingabeModus(eingabeModus === 'netto' ? 'brutto' : 'netto')}
              className="text-xs text-blue-600 hover:text-blue-700 underline"
              title={eingabeModus === 'netto' ? 'mit MwSt' : 'ohne MwSt'}>
              {eingabeModus === 'netto' ? 'Brutto eingeben' : 'Netto eingeben'}
            </button>
            <button type="button"
              onClick={() => setPositionen(prev => [...prev, { ...leerePos(), ust_satz: defaultSatz }])}
              className="text-xs text-blue-600 hover:text-blue-700 font-medium">
              + Position hinzufügen
            </button>
          </div>
        </div>
        <PositionenTabelle
          positionen={positionen}
          onChange={setPositionen}
          ustSaetze={ustSaetzeListe}
          onArtikelWahl={fillPositionFromArtikel}
          eingabeModus={eingabeModus}
          summen={summen}
          istKleinunternehmer={unternehmen?.ist_kleinunternehmer ?? false}
          mitDatum={!!unternehmen?.pdf_positionsdatum}
        />
      </div>

      <div>
        <div className="flex items-center justify-between mb-1">
          <label className="text-sm font-medium text-slate-700 dark:text-slate-200">
            Rabatt{' '}<span className="text-slate-400 dark:text-slate-500 font-normal">(optional, auf Gesamtbetrag)</span>
          </label>
          <div className="flex rounded-md overflow-hidden border border-slate-300 dark:border-slate-600 text-xs">
            <button type="button"
              onClick={() => { setRabattModus('prozent'); setRabatt('') }}
              className={`px-2 py-1 ${rabattModus === 'prozent' ? 'bg-blue-600 text-white' : 'bg-white dark:bg-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-600'}`}
            >%</button>
            <button type="button"
              onClick={() => { setRabattModus('betrag'); setRabatt('') }}
              className={`px-2 py-1 border-l border-slate-300 dark:border-slate-600 ${rabattModus === 'betrag' ? 'bg-blue-600 text-white' : 'bg-white dark:bg-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-600'}`}
            >€</button>
          </div>
        </div>
        <input
          type="text"
          inputMode="decimal"
          max={rabattModus === 'prozent' ? 100 : undefined}
          step={rabattModus === 'prozent' ? 0.5 : 0.01}
          value={rabatt}
          onChange={(e) => setRabatt(e.target.value)}
          placeholder={rabattModus === 'prozent' ? 'z. B. 5' : 'z. B. 50,00'}
          className={inputCls}
        />
      </div>

      <div>
        <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Einleitungstext</label>
        <MarkdownTextfeld value={einleitungstext} onChange={setEinleitungstext} vorschau aria-label="Einleitungstext"
          rows={3} className={`${inputCls} resize-y`}
          placeholder="Erscheint vor der Positionstabelle. Leer = Standard aus den Einstellungen für Proforma-Rechnungen." />
      </div>

      <div>
        <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Schlusstext</label>
        <MarkdownTextfeld value={schlusstext} onChange={setSchlusstext} vorschau aria-label="Schlusstext"
          rows={3} className={`${inputCls} resize-y`}
          placeholder="Erscheint nach den Positionen/Summen. Leer = Standard aus den Einstellungen für Proforma-Rechnungen." />
      </div>

      <div>
        <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Notizen</label>
        <textarea value={notizen} onChange={e => setNotizen(e.target.value)}
          rows={3} className={`${inputCls} resize-none`}
          placeholder="Erscheint als Fußtext auf dem PDF" />
      </div>

      {/* Issue #477: nur wenn überhaupt ein aktives Paket existiert (oder schon eins gewählt ist) */}
      {(!!paketId || !!pakete?.some(p => p.aktiv)) && (
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Dokumentenpaket</label>
          <select value={paketId} onChange={e => setPaketId(e.target.value)} className={inputCls}>
            <option value="">— Kein Paket —</option>
            {pakete?.filter(p => p.aktiv || p.id.toString() === paketId).map(p => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
        </div>
      )}

      {fehler && <p className="text-sm text-red-600">{fehler}</p>}

      <div className="flex gap-2">
        <button type="button" onClick={onAbbrechen}
          className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 dark:text-slate-300 transition-colors">
          Abbrechen
        </button>
        <button type="button" disabled={laedt} onClick={(e) => submit(e, true)}
          className="flex-1 px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50 transition-colors">
          📝 Entwurf speichern
        </button>
        <button type="button" disabled={laedt} onClick={(e) => submit(e, false)}
          className="flex-1 px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 transition-colors">
          {laedt ? 'Speichern…' : initial ? '✓ Speichern' : '✓ Proforma erstellen'}
        </button>
      </div>
    </form>
  )
}

// ---------------------------------------------------------------------------
// Detail-Panel
// ---------------------------------------------------------------------------

function ProformaDetail({
  proforma,
  onEdit,
  onClose,
  onDelete,
  onDupliziert,
}: {
  proforma: Rechnung
  onEdit: () => void
  onClose: () => void
  onDelete: () => void
  onDupliziert: (neu: Rechnung) => void
}) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [konvLaedt, setKonvLaedt] = useState(false)
  const [finLaedt, setFinLaedt] = useState(false)
  const [pdfLaedt, setPdfLaedt] = useState(false)
  const hatBezug = !!proforma.rechnung_zu_proforma_id
  const [zeigMailEingabe, setZeigMailEingabe] = useState(false)
  const [mailAdresse, setMailAdresse] = useState('')
  const [zeigMailDialog, setZeigMailDialog] = useState(false)
  const [zeigSmtpHinweis, setZeigSmtpHinweis] = useState(false)
  const [zeigThunderbirdHinweis, setZeigThunderbirdHinweis] = useState(false)
  const [thunderbirdFehlerDetails, setThunderbirdFehlerDetails] = useState<{ programm: string; fehler: string }[]>([])
  const [thunderbirdLaeuft, setThunderbirdLaeuft] = useState(false)
  const [zeigZahlungsForm, setZeigZahlungsForm] = useState(false)
  const [zahlungsart, setZahlungsart] = useState<string>(() => letzteZahlungsart('Bank'))
  const leistungsdatum = proforma.leistung_bis ?? proforma.leistung_von ?? null
  const [bezahltAm, setBezahltAm] = useState(() => {
    const wahl = letzteZahlungsdatumWahl()
    if (wahl === 'rechnungsdatum') return proforma.datum
    if (wahl === 'leistungsdatum' && leistungsdatum) return leistungsdatum
    return heuteIso()
  })
  const [fehler, setFehler] = useState<string | null>(null)

  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 5 })

  async function handleFinalisieren() {
    setFinLaedt(true)
    try {
      await updateRechnung(proforma.id, { ist_entwurf: false })
      qc.invalidateQueries({ queryKey: ['proformas'] })
    } catch (e: any) { setFehler(e?.message) }
    finally { setFinLaedt(false) }
  }

  // Direkte PDF-URL statt Blob-Umweg: ein separates natives Tauri-Fenster lädt echte URLs
  // eigenständig, kann aber eine im Hauptfenster erzeugte blob:-URL nicht auflösen - zeigte
  // unter WebKitGTK/Linux ein leeres Fenster (analog zu Issue #371, dort für Rechnungen bereits
  // gefixt). Issue #415.
  async function handlePdf() {
    setPdfLaedt(true)
    try {
      const base = await getApiBase()
      const url = dokumentPdfUrl(base, proforma)
      // Issue #596: Ausgabe im Dokumentverlauf festhalten
      if (!proforma.ist_entwurf) void meldeVerlauf(proforma.id, { art: 'pdf', kanal: 'druck', kopie: proforma.ausgegeben })
      if (isTauri()) {
        openInPdfWindow(url, `Proforma ${proforma.rechnungsnummer ?? ''}`)
      } else {
        window.open(url, '_blank')
      }
    } finally { setPdfLaedt(false) }
  }

  async function handleDrucken() {
    setPdfLaedt(true)
    try {
      const base = await getApiBase()
      const url = dokumentPdfUrl(base, proforma)
      if (!proforma.ist_entwurf) void meldeVerlauf(proforma.id, { art: 'gedruckt', kanal: 'druck', kopie: proforma.ausgegeben })
      if (isTauri()) {
        openInPdfWindow(url, 'Proforma drucken')
      } else {
        const win = window.open(url, '_blank')
        if (win) win.addEventListener('load', () => win.print())
      }
    } finally { setPdfLaedt(false) }
  }

  // Issue #706: Mailvorlage aus den Einstellungen statt fest eingebautem Text
  function mailBetreffUndText(mitAnhangHinweis: boolean): { betreff: string; text: string } {
    const { betreff, text } = dokumentMailVorlage('Proforma', proforma, unternehmen)
    return { betreff, text: mailTextErgaenzen(text, mitAnhangHinweis, unternehmen?.mail_signatur) }
  }

  async function handleMail() {
    // Issue #477: Thunderbird wie bei Rechnung/Angebot/Auftrag, damit auch das Paket mitgeht
    if (unternehmen?.thunderbird_aktiv) {
      const email = proforma.kunde_email || mailAdresse.trim()
      if (!email) { setZeigMailEingabe(true); return }
      setThunderbirdLaeuft(true)
      setZeigThunderbirdHinweis(false)
      try {
        const base = await getApiBase()
        const { betreff, text } = mailBetreffUndText(false)
        await sendeUeberThunderbird({
          an: email, cc: proforma.kunde_email_cc, betreff, text,
          anhaenge: [
            { url: `${base}/rechnungen/${proforma.id}/pdf?download=1`, dateiname: `Proforma_${proforma.rechnungsnummer ?? proforma.id}.pdf` },
            ...(await paketAnhaenge(proforma.dokumentenpaket_id)),
          ],
        })
        await meldeVerlauf(proforma.id, {
          art: 'mail_uebergeben', kanal: 'thunderbird', kopie: proforma.ausgegeben, empfaenger: empfaengerText(email, proforma.kunde_email_cc), betreff,
        })
        qc.invalidateQueries({ queryKey: ['proformas'] })
        setZeigMailEingabe(false)
        setMailAdresse('')
      } catch (e) {
        if (e instanceof ThunderbirdNichtGefundenError) {
          setThunderbirdFehlerDetails(e.details)
          setZeigThunderbirdHinweis(true)
        } else {
          setFehler(e instanceof Error ? e.message : 'Unbekannter Fehler beim Thunderbird-Versand')
        }
      } finally {
        setThunderbirdLaeuft(false)
      }
      return
    }
    if (unternehmen?.smtp_aktiv) { setZeigMailDialog(true); return }
    const email = proforma.kunde_email || mailAdresse.trim()
    if (!email) { setZeigMailEingabe(true); return }

    setPdfLaedt(true)
    try {
      await downloadPdfForMail(proforma.id)
    } finally { setPdfLaedt(false) }

    const { betreff, text } = mailBetreffUndText(true)
    const mailtoUrl = `mailto:${email}?${mailtoCc(proforma.kunde_email_cc)}subject=${encodeURIComponent(betreff)}&body=${encodeURIComponent(text)}`
    if (isTauri()) {
      await openUrl(mailtoUrl)
    } else {
      window.location.href = mailtoUrl
    }
    await meldeVerlauf(proforma.id, {
      art: 'mail_uebergeben', kanal: 'mailprogramm', kopie: proforma.ausgegeben, empfaenger: empfaengerText(email, proforma.kunde_email_cc), betreff,
    })
    setZeigMailEingabe(false)
    setMailAdresse('')
    setZeigSmtpHinweis(true)
    if (!proforma.dokumentenpaket_id) setTimeout(() => setZeigSmtpHinweis(false), 6000)
  }

  async function handleRechnungErstellen() {
    if (!zeigZahlungsForm) { setZeigZahlungsForm(true); return }
    setKonvLaedt(true)
    try {
      merkeZahlungsart(zahlungsart)
      const re = await rechnungAusProforma(proforma.id, { zahlungsart, bezahlt_am: bezahltAm })
      qc.invalidateQueries({ queryKey: ['proformas'] })
      navigate(`/rechnungen?id=${re.id}`)
    } catch (e: any) { setFehler(e?.message) }
    finally { setKonvLaedt(false) }
  }

  const brutto = parseFloat(proforma.brutto_gesamt as any) || 0

  const btnBase = 'flex items-center gap-1.5 px-3 py-1.5 text-sm border rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed'
  const btnNeutral = `${btnBase} border-slate-300 dark:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300`
  const btnGreen   = `${btnBase} border-green-300 dark:border-green-700 hover:bg-green-50 dark:hover:bg-green-950 text-green-700 dark:text-green-400 font-medium`
  const btnRed     = `${btnBase} border-red-200 dark:border-red-800 hover:bg-red-50 dark:hover:bg-red-950 text-red-600 dark:text-red-400`

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between shrink-0">
        <div>
          <p className="font-semibold text-slate-800 dark:text-slate-100">{proforma.rechnungsnummer ?? '(keine Nummer)'}</p>
          <p className="text-xs text-slate-400 dark:text-slate-500">Proforma-Rechnung</p>
        </div>
        <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:text-slate-500 dark:hover:text-slate-300 text-xl">×</button>
      </div>

      {/* Inhalt */}
      <div className="p-5 space-y-5 flex-1 overflow-y-auto">

        {/* Entwurf-Banner */}
        {proforma.ist_entwurf && (
          <div className="flex items-center justify-between gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-xl px-3 py-2">
            <span className="text-sm text-amber-800 dark:text-amber-300">
              📝 <strong>Entwurf</strong> – noch nicht versendbar
            </span>
            <button onClick={handleFinalisieren} disabled={finLaedt}
              className="px-3 py-1 text-xs font-medium bg-amber-600 text-white rounded-lg hover:bg-amber-700 disabled:opacity-50 shrink-0">
              {finLaedt ? '…' : 'Finalisieren'}
            </button>
          </div>
        )}

        {/* Aktionsleiste */}
        <div className="flex flex-wrap gap-2">
          <button onClick={handleDrucken} disabled={pdfLaedt || !!proforma.ist_entwurf} className={btnNeutral}>
            🖨️ Drucken
          </button>
          <button onClick={handlePdf} disabled={pdfLaedt || !!proforma.ist_entwurf} className={btnNeutral}>
            📄 {pdfLaedt ? 'Lädt…' : 'PDF öffnen'}
          </button>
          <button onClick={() => handleMail()} disabled={pdfLaedt || thunderbirdLaeuft || !!proforma.ist_entwurf} className={btnNeutral}>
            ✉️ {thunderbirdLaeuft ? 'Thunderbird…' : 'Mail senden'}{!proforma.kunde_email ? ' …' : ''}
          </button>
          <button onClick={onEdit} disabled={hatBezug}
            title={hatBezug ? 'Bereits eine Rechnung vorhanden' : undefined}
            className={btnNeutral}>
            ✏️ Bearbeiten
          </button>
          <DuplizierenKnopf dokument={proforma} className={btnNeutral} onDupliziert={onDupliziert} onFehler={setFehler} />
          {!proforma.rechnung_zu_proforma_id ? (
            <button
              onClick={handleRechnungErstellen}
              disabled={konvLaedt || !!proforma.ist_entwurf}
              title={proforma.ist_entwurf ? 'Erst Entwurf finalisieren' : 'Zahlung eingegangen – Rechnung als bezahlt anlegen'}
              className={btnGreen}
            >
              {konvLaedt ? '⏳ Erstelle…' : '✓ Zahlung eingegangen'}
            </button>
          ) : (
            <button onClick={() => navigate(`/rechnungen?id=${proforma.rechnung_zu_proforma_id}`)} className={btnGreen}>
              → {proforma.rechnung_zu_proforma_nr ?? `RE #${proforma.rechnung_zu_proforma_id}`}
            </button>
          )}
          {!!proforma.dokumentenpaket_id && (
            <button onClick={() => oeffnePaketVorschau(proforma.dokumentenpaket_id!)} className={btnNeutral}
              title="Alle Dokumente des Pakets als ein PDF ansehen und drucken">
              📎 Paket ansehen
            </button>
          )}
          <button onClick={onDelete} disabled={hatBezug}
            title={hatBezug ? 'Kann nicht gelöscht werden – bereits eine Rechnung vorhanden' : undefined}
            className={btnRed}>
            🗑 Löschen
          </button>
        </div>

        {/* Issue #477: per mailto kann kein Paket mitgehen - vorher sichtbar machen statt still weglassen */}
        {!!proforma.dokumentenpaket_id && !unternehmen?.smtp_aktiv && !unternehmen?.thunderbird_aktiv && !proforma.ist_entwurf && (
          <PaketMailtoWarnung onEinrichten={() => navigate('/unternehmen?tab=email')} />
        )}

        {zeigThunderbirdHinweis && (
          <ThunderbirdInstallHinweis onClose={() => setZeigThunderbirdHinweis(false)} details={thunderbirdFehlerDetails} />
        )}

        {zeigSmtpHinweis && (
          <div className="fixed bottom-6 right-6 z-50 max-w-sm bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-xl p-4 shadow-lg flex gap-3 items-start">
            <span className="text-lg">💡</span>
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium text-blue-900 dark:text-blue-100">
                {proforma.dokumentenpaket_id ? 'Dokumentenpaket nicht angehängt' : 'Tipp: SMTP einrichten'}
              </p>
              <p className="text-xs text-blue-700 dark:text-blue-300 mt-0.5">
                {proforma.dokumentenpaket_id
                  ? 'Über dein Standard-Mailprogramm lassen sich keine Anhänge übergeben. Mit SMTP oder Thunderbird gehen PDF und Dokumentenpaket automatisch mit.'
                  : 'Mit SMTP-Versand werden PDF und Dokumentenpakete automatisch als Anhang beigefügt.'}
              </p>
              <button onClick={() => { setZeigSmtpHinweis(false); navigate('/unternehmen?tab=email') }}
                className="mt-2 text-xs text-blue-600 dark:text-blue-400 underline hover:no-underline">
                Jetzt einrichten →
              </button>
            </div>
            <button onClick={() => setZeigSmtpHinweis(false)} className="text-blue-400 hover:text-blue-600 dark:text-blue-500 dark:hover:text-blue-300 text-sm leading-none">✕</button>
          </div>
        )}

        {zeigMailDialog && (
          <MailDialog
            dokument={proforma}
            dokumentTyp="Proforma"
            unternehmen={unternehmen}
            onClose={() => setZeigMailDialog(false)}
          />
        )}

        {/* Mail-Eingabe */}
        {zeigMailEingabe && (
          <div className="flex gap-2 items-center">
            <input
              type="email"
              value={mailAdresse}
              onChange={e => setMailAdresse(e.target.value)}
              placeholder="E-Mail-Adresse eingeben…"
              className="flex-1 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-400 dark:bg-slate-700 dark:text-slate-100"
              autoFocus
              onKeyDown={e => e.key === 'Enter' && handleMail()}
            />
            <button onClick={handleMail} disabled={!mailAdresse.trim()}
              className="px-3 py-1.5 bg-blue-600 text-white rounded-lg text-sm hover:bg-blue-700 disabled:opacity-50">
              Öffnen
            </button>
            <button onClick={() => { setZeigMailEingabe(false); setMailAdresse('') }}
              className="px-3 py-1.5 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg text-sm hover:bg-slate-50 dark:hover:bg-slate-700">
              Abbrechen
            </button>
          </div>
        )}

        {/* Zahlungs-Formular */}
        {zeigZahlungsForm && !proforma.rechnung_zu_proforma_id && (
          <div className="border border-green-200 dark:border-green-800 rounded-xl p-4 bg-green-50 dark:bg-green-950/30 space-y-3">
            <p className="text-sm font-medium text-green-800 dark:text-green-300">Zahlungseingang buchen</p>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs text-slate-600 dark:text-slate-400 mb-1">Zahlungsart</label>
                <select value={zahlungsart} onChange={e => setZahlungsart(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 dark:border-slate-600 px-3 py-1.5 text-sm bg-white dark:bg-slate-700 dark:text-slate-100">
                  <option value="Bank">Bank</option>
                  <option value="PayPal">PayPal</option>
                  <option value="Karte">Karte</option>
                  <option value="Bar">Bar</option>
                </select>
              </div>
              <div>
                <label className="block text-xs text-slate-600 dark:text-slate-400 mb-1">Zahlungsdatum</label>
                <div className="flex gap-1.5 mb-1.5">
                  <button type="button"
                    onClick={() => { setBezahltAm(heuteIso()); merkeZahlungsdatumWahl('heute') }}
                    className="px-2 py-0.5 text-xs rounded-lg border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-slate-700 transition-colors">
                    Heute
                  </button>
                  <button type="button"
                    onClick={() => { setBezahltAm(proforma.datum); merkeZahlungsdatumWahl('rechnungsdatum') }}
                    className="px-2 py-0.5 text-xs rounded-lg border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-slate-700 transition-colors">
                    Proforma-Datum
                  </button>
                  {leistungsdatum && (
                    <button type="button"
                      onClick={() => { setBezahltAm(leistungsdatum); merkeZahlungsdatumWahl('leistungsdatum') }}
                      className="px-2 py-0.5 text-xs rounded-lg border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-slate-700 transition-colors">
                      Leistungsdatum
                    </button>
                  )}
                </div>
                <DateInput value={bezahltAm} onChange={setBezahltAm}
                  className="w-full rounded-lg border border-slate-300 dark:border-slate-600 px-3 py-1.5 text-sm dark:bg-slate-700 dark:text-slate-100" />
              </div>
            </div>
            <div className="flex gap-2">
              <button onClick={() => setZeigZahlungsForm(false)}
                className="px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700">
                Abbrechen
              </button>
              <button onClick={handleRechnungErstellen} disabled={konvLaedt}
                className="flex-1 px-3 py-1.5 text-sm bg-green-600 text-white rounded-lg hover:bg-green-700 disabled:opacity-50 font-medium">
                {konvLaedt ? '⏳ Erstelle…' : '✓ Zahlung buchen & Rechnung erstellen'}
              </button>
            </div>
          </div>
        )}

        {/* Verlinkungen */}
        {(proforma.angebot_zu_proforma_id || proforma.rechnung_zu_proforma_id) && (
          <div className="space-y-1">
            {proforma.angebot_zu_proforma_id && (
              <div className="flex items-center gap-2 text-sm">
                <span className="text-slate-500 dark:text-slate-400">Aus Angebot:</span>
                <button
                  onClick={() => navigate(`/angebote?id=${proforma.angebot_zu_proforma_id}`)}
                  className="text-blue-600 dark:text-blue-400 hover:underline font-medium"
                >
                  {proforma.angebot_zu_proforma_nr ?? `ANG #${proforma.angebot_zu_proforma_id}`}
                </button>
              </div>
            )}
            {proforma.rechnung_zu_proforma_id && (
              <div className="flex items-center gap-2 text-sm">
                <span className="text-slate-500 dark:text-slate-400">Rechnung erstellt:</span>
                <button
                  onClick={() => navigate(`/rechnungen?id=${proforma.rechnung_zu_proforma_id}`)}
                  className="text-green-600 dark:text-green-400 hover:underline font-medium"
                >
                  {proforma.rechnung_zu_proforma_nr ?? `RE #${proforma.rechnung_zu_proforma_id}`}
                </button>
              </div>
            )}
          </div>
        )}

        {/* Metadaten */}
        <div className="space-y-2 text-sm">
          <div className="flex justify-between">
            <span className="text-slate-500 dark:text-slate-400">Kunde</span>
            <span className="font-medium text-slate-800 dark:text-slate-100 text-right">{proforma.kunde_name ?? proforma.partner_freitext ?? '—'}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-slate-500 dark:text-slate-400">Datum</span>
            <span className="text-slate-700 dark:text-slate-200">{formatDatum(proforma.datum)}</span>
          </div>
          {proforma.faellig_am && (
            <div className="flex justify-between">
              <span className="text-slate-500 dark:text-slate-400">Zahlungsziel</span>
              <span className="font-medium text-slate-700 dark:text-slate-200">{formatDatum(proforma.faellig_am)}</span>
            </div>
          )}
          <div className="flex justify-between">
            <span className="text-slate-500 dark:text-slate-400">Betrag</span>
            <span className="font-bold text-slate-800 dark:text-slate-100">
              {brutto.toFixed(2).replace('.', ',')} €
            </span>
          </div>
        </div>

        {/* Positionen */}
        {proforma.positionen && proforma.positionen.length > 0 && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-2">Positionen</p>
            <div className="border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden">
              <table className="w-full text-xs">
                <thead className="bg-slate-50 dark:bg-slate-900">
                  <tr>
                    <th className="px-3 py-2 text-left text-slate-500 dark:text-slate-400 font-medium">Beschreibung</th>
                    <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium">Menge</th>
                    <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium">Einzelpreis</th>
                    <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium">USt</th>
                    <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium" title="ohne MwSt">Netto</th>
                    <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium" title="mit MwSt">Brutto</th>
                  </tr>
                </thead>
                <tbody>
                  {proforma.positionen.map((pos, i) => {
                    const posRabatt = rabattHinweis(pos)
                    // pos.netto ist der eingegebene Einzelpreis, pos.brutto/pos.ust_betrag sind
                    // bereits fertige Positionssummen (inkl. Menge, nach Positionsrabatt) - die
                    // Netto-Spalte hier muss daraus abgeleitet werden, sonst steht bei Menge 0
                    // ein Einzelpreis > 0 neben einer Gesamtsumme von 0 ohne erklärende Menge-
                    // Spalte (Issue #414, Folgefund).
                    const bruttoPos = parseFloat(pos.brutto as any) || 0
                    const ustPos = parseFloat(pos.ust_betrag as any) || 0
                    const nettoPos = bruttoPos - ustPos
                    return (
                    <tr key={i} className="border-t border-slate-100 dark:border-slate-700">
                      <td className="px-3 py-2 text-slate-700 dark:text-slate-200 whitespace-pre-wrap">
                        {pos.beschreibung}
                        {posRabatt && (
                          <span className="text-slate-400 dark:text-slate-500 text-xs ml-1">({posRabatt})</span>
                        )}
                      </td>
                      <td className="px-3 py-2 text-right text-slate-500 dark:text-slate-400">
                        {formatMenge(pos.menge)}{pos.einheit ? ` ${pos.einheit}` : ''}
                      </td>
                      <td className="px-3 py-2 text-right text-slate-600 dark:text-slate-300">
                        {(parseFloat(pos.netto as any) || 0).toFixed(2).replace('.', ',')} €
                      </td>
                      <td className="px-3 py-2 text-right text-slate-400 dark:text-slate-500">
                        {pos.differenzbesteuerung ? '§25a' : `${pos.ust_satz}%`}
                      </td>
                      <td className="px-3 py-2 text-right text-slate-600 dark:text-slate-300">
                        {nettoPos.toFixed(2).replace('.', ',')} €
                      </td>
                      <td className="px-3 py-2 text-right font-medium text-slate-700 dark:text-slate-200">
                        {bruttoPos.toFixed(2).replace('.', ',')} €
                      </td>
                    </tr>
                    )
                  })}
                </tbody>
                <tfoot className="bg-slate-50 dark:bg-slate-900 border-t border-slate-200 dark:border-slate-700">
                  {(() => {
                    const reRabattProz = parseFloat(String(proforma.rabatt_prozent ?? '0')) || 0
                    const reRabattBetrag = proforma.rabatt_betrag ? parseFloat(String(proforma.rabatt_betrag)) : null
                    const hatRabatt = reRabattBetrag != null ? reRabattBetrag > 0 : reRabattProz > 0
                    if (!hatRabatt) return null
                    const zwischensumme = proforma.positionen.reduce((s, p) => s + (parseFloat(p.brutto as any) || 0), 0)
                    const rabattLbl = reRabattBetrag != null ? 'Abzug' : `Rabatt ${reRabattProz} %`
                    const rabattBetrag = reRabattBetrag != null ? reRabattBetrag : zwischensumme * reRabattProz / 100
                    return (
                      <>
                        <tr>
                          <td colSpan={5} className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 text-xs">Zwischensumme</td>
                          <td className="px-3 py-2 text-right text-slate-600 dark:text-slate-300">{zwischensumme.toFixed(2).replace('.', ',')} €</td>
                        </tr>
                        <tr>
                          <td colSpan={5} className="px-3 py-2 text-right text-slate-400 dark:text-slate-500 text-xs">{rabattLbl}</td>
                          <td className="px-3 py-2 text-right text-slate-400 dark:text-slate-500 text-xs">− {rabattBetrag.toFixed(2).replace('.', ',')} €</td>
                        </tr>
                      </>
                    )
                  })()}
                  <tr>
                    <td colSpan={5} className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium">Gesamt</td>
                    <td className="px-3 py-2 text-right font-bold text-slate-800 dark:text-slate-100">
                      {brutto.toFixed(2).replace('.', ',')} €
                    </td>
                  </tr>
                </tfoot>
              </table>
            </div>
          </div>
        )}

        {proforma.einleitungstext && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1">Einleitungstext</p>
            <p className="text-sm text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2 whitespace-pre-wrap">{proforma.einleitungstext}</p>
          </div>
        )}

        {proforma.schlusstext && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1">Schlusstext</p>
            <p className="text-sm text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2 whitespace-pre-wrap">{proforma.schlusstext}</p>
          </div>
        )}

        {proforma.notizen && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1">Notizen</p>
            <p className="text-sm text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2 whitespace-pre-wrap">{proforma.notizen}</p>
          </div>
        )}

        {fehler && <p className="text-sm text-red-600">{fehler}</p>}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Haupt-Seite
// ---------------------------------------------------------------------------

export function ProformaPage() {
  const qc = useQueryClient()
  const { einstellungen } = useAnsicht()
  const manuell = einstellungen.splitter === 'manuell'
  const [splitterBreite, startSplitterDrag] = useSplitterBreite('proforma', 33)
  const detailBreite = useDetailBreite('proforma')
  const [searchParams, setSearchParams] = useSearchParams()
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [filterId, setFilterId] = useState<number | null>(null)
  const [formModus, setFormModus] = useState<'neu' | 'bearbeiten' | null>(null)
  const [vorKundeId, setVorKundeId] = useState<string | undefined>()
  const [suche, setSuche] = useState('')
  const [statusFilter, setStatusFilter] = useState('')

  const { data: proformas, isLoading } = useQuery({
    queryKey: ['proformas'],
    queryFn: getProformas,
  })

  // ?id=X / ?neue_aus_kunde=X aus Navigation
  useEffect(() => {
    const neuAusKunde = searchParams.get('neue_aus_kunde')
    if (neuAusKunde) {
      setVorKundeId(neuAusKunde)
      setFormModus('neu')
      setSelectedId(null)
      setSearchParams({}, { replace: true })
      return
    }
    const id = searchParams.get('id')
    if (id) {
      const n = parseInt(id)
      setSelectedId(n)
      setFilterId(n)
      setSearchParams({}, { replace: true })
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const deleteMut = useMutation({
    mutationFn: deleteRechnung,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['proformas'] }); setSelectedId(null) },
  })

  const anzeigeProformas = (proformas ?? []).filter(p => {
    if (filterId && p.id !== filterId) return false
    if (statusFilter) {
      if (statusFilter === 'entwurf' && !p.ist_entwurf) return false
      if (statusFilter === 'abgerechnet' && (p.ist_entwurf || !p.rechnung_zu_proforma_id)) return false
      if (statusFilter === 'offen' && (p.ist_entwurf || !!p.rechnung_zu_proforma_id)) return false
    }
    if (suche) {
      const q = suche.toLowerCase()
      return (
        (p.rechnungsnummer ?? '').toLowerCase().includes(q) ||
        (p.kunde_name ?? p.partner_freitext ?? '').toLowerCase().includes(q)
      )
    }
    return true
  })

  const selected = proformas?.find(p => p.id === selectedId) ?? null

  const listContainerRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
      const tag = (e.target as HTMLElement)?.tagName?.toLowerCase()
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return
      if (formModus) return
      if (!anzeigeProformas.length) return
      e.preventDefault()
      const idx = selectedId != null ? anzeigeProformas.findIndex(p => p.id === selectedId) : -1
      const nextIdx = e.key === 'ArrowDown' ? Math.min(idx + 1, anzeigeProformas.length - 1) : Math.max(idx - 1, 0)
      const next = anzeigeProformas[nextIdx]
      if (!next) return
      setSelectedId(next.id)
      listContainerRef.current?.focus({ preventScroll: true })
      requestAnimationFrame(() => {
        listContainerRef.current?.querySelector(`[data-proforma-id="${next.id}"]`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
      })
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [anzeigeProformas, selectedId, formModus])

  function handleDelete() {
    if (!selected) return
    if (!confirm(`Proforma ${selected.rechnungsnummer} wirklich löschen?`)) return
    deleteMut.mutate(selected.id)
  }

  return (
    <div className="flex h-full">
      {/* Liste */}
      <div
        className={`${formModus ? (manuell ? 'shrink-0' : 'w-1/3 min-w-[260px] shrink-0') : 'flex-1'} flex flex-col border-e border-slate-200 dark:border-slate-700 min-w-0 min-h-0 transition-all`}
        style={formModus && manuell ? { width: splitterBreite, minWidth: '220px' } : undefined}
      >
        {/* Header – bleibt beim Scrollen stehen */}
        <div className="px-6 py-4 border-b border-slate-200 dark:border-slate-700 shrink-0">
          <div className="flex items-center justify-between gap-3 mb-3">
            <div className="flex items-center gap-3">
              <h1 className="text-xl font-bold text-slate-800 dark:text-slate-100">Proforma</h1>
              {filterId && (
                <button
                  onClick={() => setFilterId(null)}
                  className="flex items-center gap-1 text-xs px-2 py-0.5 rounded-full bg-blue-100 dark:bg-blue-900 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-700 hover:bg-blue-200 dark:hover:bg-blue-800"
                >
                  Gefiltert × alle anzeigen
                </button>
              )}
            </div>
            <button
              onClick={() => { setFormModus('neu'); setSelectedId(null) }}
              className="px-4 py-2 text-sm font-medium bg-blue-600 hover:bg-blue-700 text-white rounded-xl"
            >
              + Neue Proforma
            </button>
          </div>
          <div className="flex flex-wrap gap-2">
            <input
              type="search"
              data-search-input
              placeholder="Nummer oder Kunde suchen…"
              value={suche}
              onChange={e => setSuche(e.target.value)}
              className="border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 flex-1 min-w-[160px]"
            />
            <select
              value={statusFilter}
              onChange={e => setStatusFilter(e.target.value)}
              className="border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
            >
              <option value="">Alle Status</option>
              <option value="offen">Offen</option>
              <option value="abgerechnet">Abgerechnet</option>
              <option value="entwurf">Entwurf</option>
            </select>
          </div>
        </div>

        {/* Kennzahlen – bleibt beim Scrollen stehen */}
        {(proformas?.length ?? 0) > 0 && (
          <div className="px-6 py-3 grid grid-cols-3 gap-3 border-b border-slate-100 dark:border-slate-800 shrink-0">
            <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-3">
              <p className="text-xs text-slate-500 dark:text-slate-400 mb-0.5">Proformas</p>
              <p className="text-lg font-bold text-slate-800 dark:text-slate-100">{proformas!.length}</p>
            </div>
            <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-3">
              <p className="text-xs text-slate-500 dark:text-slate-400 mb-0.5">Offen</p>
              <p className="text-lg font-bold text-blue-600 dark:text-blue-400">
                {proformas!.filter(p => !p.ist_entwurf && !p.rechnung_zu_proforma_id).length}
              </p>
            </div>
            <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-3">
              <p className="text-xs text-slate-500 dark:text-slate-400 mb-0.5">Abgerechnet</p>
              <p className="text-lg font-bold text-green-600 dark:text-green-400">
                {proformas!.filter(p => !!p.rechnung_zu_proforma_id).length}
              </p>
            </div>
          </div>
        )}

        <div ref={listContainerRef} tabIndex={0} className="flex-1 overflow-y-auto min-h-0 px-6 pb-6 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 dark:focus-visible:ring-blue-500 focus-visible:ring-offset-2 rounded-sm">
          <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 overflow-hidden">
          {isLoading ? (
            <div className="p-6 animate-pulse space-y-2">
              {[1, 2, 3].map(i => <div key={i} className="h-12 bg-slate-100 dark:bg-slate-800 rounded" />)}
            </div>
          ) : !proformas?.length ? (
            <div className="p-10 text-center">
              <p className="text-slate-500 dark:text-slate-400">Noch keine Proforma-Rechnungen vorhanden.</p>
              <p className="text-slate-400 dark:text-slate-500 text-sm mt-1">Klicke auf „+ Neue Proforma" oder erstelle eine aus einem Angebot.</p>
            </div>
          ) : !anzeigeProformas.length ? (
            <div className="p-10 text-center">
              <p className="text-slate-500 dark:text-slate-400">Keine Proformas für diese Filter.</p>
              <button onClick={() => { setSuche(''); setStatusFilter('') }} className="mt-2 text-sm text-blue-600 hover:underline">Filter zurücksetzen</button>
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="bg-slate-50 dark:bg-slate-900 border-b border-slate-100 dark:border-slate-700">
                  <th className="px-5 py-3 text-left text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Datum</th>
                  <th className="px-5 py-3 text-left text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Nummer</th>
                  <th className="px-5 py-3 text-left text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Kunde</th>
                  <th className="px-5 py-3 text-right text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide" title="mit MwSt">Brutto</th>
                  <th className="px-5 py-3 text-center text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Status</th>
                </tr>
              </thead>
              <tbody>
                {anzeigeProformas.map(p => {
                  const tageOffen = p.datum && !p.rechnung_zu_proforma_id
                    ? Math.floor((Date.now() - new Date(p.datum).getTime()) / 86_400_000)
                    : 0
                  const ueberfaellig = tageOffen > 14
                  return (
                  <tr
                    key={p.id}
                    data-proforma-id={p.id}
                    tabIndex={0}
                    onClick={() => { setSelectedId(p.id); setFormModus(null) }}
                    className={`border-b border-slate-50 dark:border-slate-700 last:border-0 cursor-pointer transition-colors focus:outline-none ${
                      selectedId === p.id
                        ? 'bg-blue-100 dark:bg-slate-600 border-l-2 border-l-blue-500'
                        : ueberfaellig
                          ? 'bg-amber-50 dark:bg-amber-950/30 hover:bg-amber-100 dark:hover:bg-amber-950/50'
                          : 'hover:bg-slate-50 dark:hover:bg-slate-700'
                    }`}
                  >
                    <td className="px-5 py-3 text-slate-500 dark:text-slate-400">{formatDatum(p.datum)}</td>
                    <td className="px-5 py-3 font-mono text-xs text-slate-400 dark:text-slate-500">
                      {p.rechnungsnummer}
                      {(p.herkunft_angebot_nr ?? p.herkunft_auftrag_nr) && (
                        <span className="ml-1.5 text-[10px] text-slate-500 dark:text-slate-400 bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded px-1">
                          aus {p.herkunft_angebot_nr ?? p.herkunft_auftrag_nr}
                        </span>
                      )}
                    </td>
                    <td className="px-5 py-3 text-slate-700 dark:text-slate-200">{p.kunde_name ?? p.partner_freitext ?? '—'}</td>
                    <td className="px-5 py-3 text-right text-slate-700 dark:text-slate-200">
                      {(parseFloat(p.brutto_gesamt as any) || 0).toFixed(2).replace('.', ',')} €
                    </td>
                    <td className="px-5 py-3 text-center">
                      {p.rechnung_zu_proforma_id
                        ? <span title="Aus dieser Proforma-Rechnung wurde bereits eine echte Rechnung erstellt." className="inline-block text-xs font-medium px-2 py-0.5 rounded border bg-green-50 text-green-700 border-green-200 dark:bg-green-950 dark:text-green-300 dark:border-green-800">Abgerechnet</span>
                        : ueberfaellig
                          ? <span title={`Seit ${tageOffen} Tagen offen, noch nicht in eine Rechnung umgewandelt (ab 14 Tagen hervorgehoben). Kein Zusammenhang mit dem Mahnwesen.`} className="inline-block text-xs font-medium px-2 py-0.5 rounded border bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950 dark:text-amber-300 dark:border-amber-800">{tageOffen}d offen</span>
                          : <span title="Noch nicht in eine Rechnung umgewandelt (weniger als 14 Tage seit dem Proforma-Datum)." className="inline-block text-xs font-medium px-2 py-0.5 rounded border bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950 dark:text-blue-300 dark:border-blue-800">Offen</span>
                      }
                    </td>
                  </tr>
                  )
                })}
              </tbody>
            </table>
          )}
          </div>
        </div>
      </div>

      {formModus && manuell && (
        <div
          className="w-1 shrink-0 bg-slate-200 dark:bg-slate-700 hover:bg-indigo-400 dark:hover:bg-indigo-500 cursor-col-resize transition-colors select-none"
          onMouseDown={startSplitterDrag}
        />
      )}

      {/* Rechter Panel: Formular oder Detail */}
      {formModus && (
        <div className="flex-1 border-l border-slate-200 dark:border-slate-700 overflow-auto">
          <div className="px-6 py-4 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between">
            <h3 className="font-semibold text-slate-800 dark:text-slate-100">
              {formModus === 'bearbeiten' ? 'Proforma bearbeiten' : 'Neue Proforma-Rechnung'}
            </h3>
            <button type="button" onClick={() => setFormModus(null)}
              className="text-slate-400 hover:text-slate-600 dark:text-slate-500 dark:hover:text-slate-300 text-xl">×</button>
          </div>
          <div className="p-6">
            <ProformaFormular
              initial={formModus === 'bearbeiten' && selected ? selected : undefined}
              vorKundeId={formModus === 'neu' ? vorKundeId : undefined}
              onSpeichern={(id) => { setSelectedId(id); setFormModus(null) }}
              onAbbrechen={() => setFormModus(null)}
            />
          </div>
        </div>
      )}

      {/* Detail-Panel */}
      {!formModus && selected && <DetailTrennlinie detail={detailBreite} />}
      {!formModus && selected && (
        <div style={detailBreite.style} className={`${detailBreite.breiteKlasse} shrink-0 border-l border-slate-200 dark:border-slate-700 overflow-y-auto`}>
          <ProformaDetail
            proforma={selected}
            onEdit={() => setFormModus('bearbeiten')}
            onClose={() => setSelectedId(null)}
            onDelete={handleDelete}
            onDupliziert={async (neu) => {
              // Issue #712: Liste erst neu laden, dann den Entwurf zum Bearbeiten öffnen
              await qc.invalidateQueries({ queryKey: ['proformas'] })
              setSelectedId(neu.id)
              setFormModus('bearbeiten')
            }}
          />
        </div>
      )}
    </div>
  )
}
