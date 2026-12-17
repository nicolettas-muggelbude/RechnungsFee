import { useState, useEffect, useRef } from 'react'
import { useAnsicht } from '../../hooks/useAnsicht'
import { useSplitterBreite } from '../../hooks/useSplitterBreite'
import { useDetailBreite } from '../../hooks/useDetailBreite'
import { DetailTrennlinie } from '../../components/DetailTrennlinie'
import { DateInput } from '../../components/DateInput'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  getAngebote, getKunden, getUstSaetze, getDokumentenPakete, getUnternehmen,
  createRechnung, updateRechnung, deleteRechnung,
  rechnungAusAngebot, lieferscheinAusAngebot, proformaAusAngebot, auftragAusAngebot, angebotStatusSetzen,
  openUrl, getApiBase, isTauri, openInPdfWindow, downloadPdfForMail, oeffnePaketVorschau, meldeVerlauf,
  type Rechnung, type ArtikelSuche,
  dokumentPdfUrl,
  signaturAlsText,
} from '../../api/client'
import { ArtikelAutocomplete } from '../../components/ArtikelAutocomplete'
import { MailDialog } from '../../components/MailDialog'
import { AngebotErinnerungDialog } from '../../components/AngebotErinnerungDialog'
import { VerlaufListe } from '../../components/DokumentVerlauf'
import { StammdatenCombobox } from '../../components/StammdatenCombobox'
import { EmpfaengerAuswahl } from '../../components/EmpfaengerAuswahl'
import { KundeErstellenModal } from '../../components/KundeErstellenModal'
import { einmalkundeVorbelegung } from '../../utils/einmalkunde'
import { useRechnungVorschau } from '../../hooks/useRechnungVorschau'
import type { RechnungVorschauRequest } from '../../api/client'
import { sendeUeberThunderbird, ThunderbirdNichtGefundenError, paketAnhaenge } from '../../utils/thunderbirdVersand'
import { ThunderbirdInstallHinweis } from '../../components/ThunderbirdInstallHinweis'
import { PaketMailtoWarnung } from '../../components/PaketMailtoWarnung'
import { AbschlagErstellenKnopf, AbschlagListe } from '../../components/AbschlagAusDokument'
import MarkdownTextfeld from '../../components/MarkdownTextfeld'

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

function inXTagen(n: number) {
  const d = new Date()
  d.setDate(d.getDate() + n)
  return d.toISOString().slice(0, 10)
}

const inputCls = "w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100 dark:placeholder-slate-400"
const selectCls = `${inputCls} bg-white dark:bg-slate-700`

const STATUS_LABEL: Record<string, { label: string; cls: string }> = {
  offen:      { label: 'Offen',      cls: 'bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300 border-blue-200 dark:border-blue-700' },
  akzeptiert: { label: 'Akzeptiert', cls: 'bg-green-50 text-green-700 dark:bg-green-950 dark:text-green-300 border-green-200 dark:border-green-700' },
  abgelehnt:  { label: 'Abgelehnt', cls: 'bg-red-50 text-red-700 dark:bg-red-950 dark:text-red-300 border-red-200 dark:border-red-700' },
  abgelaufen: { label: 'Abgelaufen', cls: 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400 border-slate-200 dark:border-slate-700' },
}

function StatusBadge({ status }: { status: string | null }) {
  const s = status ?? 'offen'
  const info = STATUS_LABEL[s] ?? STATUS_LABEL.offen
  return (
    <span className={`inline-block text-xs font-medium px-2 py-0.5 rounded border ${info.cls}`}>
      {info.label}
    </span>
  )
}

// ---------------------------------------------------------------------------
// Positions-Tabelle
// ---------------------------------------------------------------------------

interface Pos {
  beschreibung: string
  menge: string
  einheit: string
  einzelpreis: string
  ust_satz: string
  rabatt_prozent?: string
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
            <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium w-16">Rabatt %</th>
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
                <input value={pos.rabatt_prozent ?? ''} onChange={e => update(i, 'rabatt_prozent', e.target.value)}
                  type="text" placeholder="0" className={`${cellInput} text-right`} />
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

function AngebotFormular({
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
  const { data: pakete } = useQuery({ queryKey: ['dokumentenpakete'], queryFn: getDokumentenPakete })
  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 5 })

  const [partnerId, setPartnerId] = useState(initial?.kunde_id?.toString() ?? vorKundeId ?? '')
  // Issue #495: Standort des Kunden statt Kunde im Adressfeld ('' = Kunde selbst)
  const [empfaengerId, setEmpfaengerId] = useState(initial?.empfaenger_adresse_id?.toString() ?? '')
  const [partnerFreitext, setPartnerFreitext] = useState(initial?.partner_freitext ?? '')
  const [partnerStrasse, setPartnerStrasse] = useState(initial?.partner_strasse ?? '')
  const [partnerHausnummer, setPartnerHausnummer] = useState(initial?.partner_hausnummer ?? '')
  const [partnerPlz, setPartnerPlz] = useState(initial?.partner_plz ?? '')
  const [partnerOrt, setPartnerOrt] = useState(initial?.partner_ort ?? '')
  const [partnerLand, setPartnerLand] = useState(initial?.partner_land ?? '')
  const [showNeuKunde, setShowNeuKunde] = useState(false)
  const [datum, setDatum] = useState(initial?.datum ?? heuteIso())
  const [gueltigBis, setGueltigBis] = useState(initial?.gueltig_bis ?? inXTagen(30))
  const [notizen, setNotizen] = useState(initial?.notizen ?? '')
  const [einleitungstext, setEinleitungstext] = useState(initial?.einleitungstext ?? '')
  const [schlusstext, setSchlusstext] = useState(initial?.schlusstext ?? '')
  const [paketId, setPaketId] = useState(initial?.dokumentenpaket_id?.toString() ?? '')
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
  // Angeboten, nicht beim Bearbeiten (sonst würde das Öffnen zum Editieren still die
  // Berechnungsgrundlage wechseln, siehe Issue #332)
  useEffect(() => {
    if (initial || !partnerId || !kunden) return
    const k = kunden.find(k => String(k.id) === partnerId)
    if (k) setEingabeModus(k.firmenname?.trim() ? 'netto' : 'brutto')
  }, [partnerId, kunden])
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
        rabatt_prozent: p.rabatt_prozent && parseFloat(p.rabatt_prozent) > 0 ? String(parseFloat(p.rabatt_prozent)) : '',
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
            rabatt_prozent: parseFloat((p.rabatt_prozent ?? '').replace(',', '.')) || undefined,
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
      idx !== i ? p : {
        ...p,
        // Issue #468: Artikelbeschreibung mitnehmen, wie in Rechnung/Auftrag
        beschreibung: a.beschreibung ? `${a.bezeichnung}\n${a.beschreibung}` : a.bezeichnung,
        einheit: a.einheit,
        einzelpreis: preis,
        ust_satz,
        artikel_id: a.id,
      }
    ))
  }

  async function submit(e: React.FormEvent, istEntwurf: boolean) {
    e.preventDefault()
    if (!partnerId && !partnerFreitext.trim()) { setFehler('Bitte einen Kunden wählen oder einen Namen eingeben.'); return }
    if (!gueltigBis) { setFehler('Gültig-bis-Datum ist erforderlich.'); return }
    if (positionen.some(p => !p.beschreibung.trim())) { setFehler('Alle Positionen benötigen eine Beschreibung.'); return }

    setLaedt(true)
    setFehler(null)
    try {
      const posPayload = positionen.map((p) => {
        const rabatt = parseFloat((p.rabatt_prozent ?? '').replace(',', '.')) || 0
        return {
          beschreibung: p.beschreibung.trim(),
          menge: String(parseMenge(p.menge)),
          einheit: p.einheit || 'Stk.',
          netto: p.einzelpreis.replace(',', '.') || '0',
          ust_satz: unternehmen?.ist_kleinunternehmer ? '0' : String(parseFloat(p.ust_satz) || 0),
          artikel_id: p.artikel_id,
          rabatt_prozent: rabatt > 0 ? rabatt : undefined,
          leistungsdatum: p.leistungsdatum || undefined,
        }
      })

      const payload = {
        typ: 'ausgang' as const,
        datum,
        gueltig_bis: gueltigBis,
        kunde_id: partnerId ? parseInt(partnerId) : undefined,
        partner_freitext: partnerFreitext || undefined,
        // null statt undefined: „wieder an den Kunden“ muss beim Bearbeiten ankommen
        empfaenger_adresse_id: partnerId && empfaengerId ? parseInt(empfaengerId) : null,
        partner_strasse: !partnerId && partnerStrasse ? partnerStrasse : undefined,
        partner_hausnummer: !partnerId && partnerHausnummer ? partnerHausnummer : undefined,
        partner_plz: !partnerId && partnerPlz ? partnerPlz : undefined,
        partner_ort: !partnerId && partnerOrt ? partnerOrt : undefined,
        partner_land: !partnerId && partnerLand && partnerLand !== 'DE' ? partnerLand : undefined,
        notizen: notizen || null,  // Issue #522: null, damit eine entfernte Notiz beim Backend ankommt
        // Issue #368: null statt undefined - nur so kommt ein bewusst geleertes Feld beim
        // Bearbeiten als "explizit geleert" im Backend an (model_fields_set).
        einleitungstext: einleitungstext || null,
        schlusstext: schlusstext || null,
        dokument_typ: 'Angebot' as const,
        dokumentenpaket_id: paketId ? parseInt(paketId) : null,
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
      qc.invalidateQueries({ queryKey: ['angebote'] })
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
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Angebotsdatum</label>
          <DateInput value={datum} onChange={setDatum} className={inputCls} />
        </div>
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Gültig bis *</label>
          <DateInput value={gueltigBis} onChange={setGueltigBis} className={inputCls} required />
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

      <EmpfaengerAuswahl
        kundeId={partnerId ? parseInt(partnerId) : null}
        value={empfaengerId}
        onChange={setEmpfaengerId}
        className={selectCls}
      />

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
        <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Dokumentenpaket</label>
        <select value={paketId} onChange={e => setPaketId(e.target.value)} className={selectCls}>
          <option value="">— Kein Paket —</option>
          {pakete?.filter(p => p.aktiv).map(p => (
            <option key={p.id} value={p.id}>{p.name}</option>
          ))}
        </select>
      </div>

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
          placeholder="Erscheint vor der Positionstabelle. Leer = Standard aus den Einstellungen für Angebote." />
      </div>

      <div>
        <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Schlusstext</label>
        <MarkdownTextfeld value={schlusstext} onChange={setSchlusstext} vorschau aria-label="Schlusstext"
          rows={3} className={`${inputCls} resize-y`}
          placeholder="Erscheint nach den Positionen/Summen. Leer = Standard aus den Einstellungen für Angebote." />
      </div>

      <div>
        <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Notizen</label>
        <textarea value={notizen} onChange={e => setNotizen(e.target.value)}
          rows={3} className={`${inputCls} resize-none`}
          placeholder="Erscheint als Fußtext auf dem PDF" />
      </div>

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
          {laedt ? 'Speichern…' : initial ? '✓ Speichern' : '✓ Angebot erstellen'}
        </button>
      </div>
    </form>
  )
}

// ---------------------------------------------------------------------------
// Detail-Panel
// ---------------------------------------------------------------------------

function AngebotDetail({
  angebot,
  onEdit,
  onClose,
  onDelete,
}: {
  angebot: Rechnung
  onEdit: () => void
  onClose: () => void
  onDelete: () => void
}) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [statusLaedt, setStatusLaedt] = useState(false)
  const [konvLaedt, setKonvLaedt] = useState(false)
  const [auftragLaedt, setAuftragLaedt] = useState(false)
  const [lsLaedt, setLsLaedt] = useState(false)
  const [pfLaedt, setPfLaedt] = useState(false)
  const hatBezug = !!(angebot.auftrag_zu_angebot_id || angebot.rechnung_zu_angebot_id || angebot.lieferschein_zu_angebot_id || angebot.proforma_zu_angebot_id)
  const [pdfLaedt, setPdfLaedt] = useState(false)
  const [zeigMailEingabe, setZeigMailEingabe] = useState(false)
  const [mailAdresse, setMailAdresse] = useState('')
  const [zeigMailDialog, setZeigMailDialog] = useState(false)
  const [zeigErinnerung, setZeigErinnerung] = useState(false)  // Issue #701
  const [zeigSmtpHinweis, setZeigSmtpHinweis] = useState(false)
  const [zeigThunderbirdHinweis, setZeigThunderbirdHinweis] = useState(false)
  const [thunderbirdFehlerDetails, setThunderbirdFehlerDetails] = useState<{ programm: string; fehler: string }[]>([])
  const [thunderbirdLaeuft, setThunderbirdLaeuft] = useState(false)
  const [fehler, setFehler] = useState<string | null>(null)
  const [finLaedt, setFinLaedt] = useState(false)

  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 5 })

  async function handleFinalisieren() {
    setFinLaedt(true)
    try {
      await updateRechnung(angebot.id, { ist_entwurf: false })
      qc.invalidateQueries({ queryKey: ['angebote'] })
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
      const url = dokumentPdfUrl(base, angebot)
      // Issue #596: Ausgabe im Dokumentverlauf festhalten
      if (!angebot.ist_entwurf) void meldeVerlauf(angebot.id, { art: 'pdf', kanal: 'druck', kopie: angebot.ausgegeben })
      if (isTauri()) {
        openInPdfWindow(url, `Angebot ${angebot.rechnungsnummer ?? ''}`)
      } else {
        window.open(url, '_blank')
      }
    } finally { setPdfLaedt(false) }
  }

  async function handleDrucken() {
    setPdfLaedt(true)
    try {
      const base = await getApiBase()
      const url = dokumentPdfUrl(base, angebot)
      if (!angebot.ist_entwurf) void meldeVerlauf(angebot.id, { art: 'gedruckt', kanal: 'druck', kopie: angebot.ausgegeben })
      if (isTauri()) {
        openInPdfWindow(url, 'Angebot drucken')
      } else {
        const win = window.open(url, '_blank')
        if (win) win.addEventListener('load', () => win.print())
      }
    } finally { setPdfLaedt(false) }
  }

  function mailBetreffUndText(mitAnhangHinweis: boolean): { betreff: string; text: string } {
    const datumDe = angebot.datum.split('-').reverse().join('.')
    const gueltigDe = angebot.gueltig_bis ? angebot.gueltig_bis.split('-').reverse().join('.') : '—'
    const kundeName = angebot.kunde_name ?? angebot.partner_freitext ?? ''
    const firmenname = unternehmen?.firmenname ?? [unternehmen?.vorname, unternehmen?.nachname].filter(Boolean).join(' ') ?? 'RechnungsFee'
    const brutto = (parseFloat(angebot.brutto_gesamt as any) || 0).toFixed(2).replace('.', ',')
    return {
      betreff: `Angebot ${angebot.rechnungsnummer ?? ''} – ${firmenname}`,
      text: `Guten Tag ${kundeName},\n\nanbei finden Sie unser Angebot ${angebot.rechnungsnummer ?? ''} vom ${datumDe}.\n\nAngebotsbetrag: ${brutto} €\nGültig bis: ${gueltigDe}\n\n${mitAnhangHinweis ? 'Bitte fügen Sie die heruntergeladene PDF-Datei als Anhang hinzu.\n\n' : ''}Mit freundlichen Grüßen\n${firmenname}${unternehmen?.mail_signatur ? '\n\n' + signaturAlsText(unternehmen.mail_signatur) : ''}`,
    }
  }

  async function handleMail() {
    if (unternehmen?.thunderbird_aktiv) {
      const email = angebot.kunde_email || mailAdresse.trim()
      if (!email) { setZeigMailEingabe(true); return }
      setThunderbirdLaeuft(true)
      setZeigThunderbirdHinweis(false)
      try {
        const base = await getApiBase()
        const { betreff, text } = mailBetreffUndText(false)
        await sendeUeberThunderbird({
          an: email, betreff, text,
          anhaenge: [
            { url: `${base}/rechnungen/${angebot.id}/pdf?download=1`, dateiname: `Angebot_${angebot.rechnungsnummer ?? angebot.id}.pdf` },
            ...(await paketAnhaenge(angebot.dokumentenpaket_id)),
          ],
        })
        await meldeVerlauf(angebot.id, {
          art: 'mail_uebergeben', kanal: 'thunderbird', kopie: angebot.ausgegeben, empfaenger: email, betreff,
        })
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
    if (unternehmen?.smtp_aktiv) {
      setZeigMailDialog(true)
      return
    }
    const email = angebot.kunde_email || mailAdresse.trim()
    if (!email) { setZeigMailEingabe(true); return }

    setPdfLaedt(true)
    try {
      await downloadPdfForMail(angebot.id)
    } finally { setPdfLaedt(false) }

    const { betreff, text } = mailBetreffUndText(true)
    const subject = encodeURIComponent(betreff)
    const body = encodeURIComponent(text)
    const mailtoUrl = `mailto:${email}?subject=${subject}&body=${body}`
    if (isTauri()) {
      await openUrl(mailtoUrl)
    } else {
      window.location.href = mailtoUrl
    }
    await meldeVerlauf(angebot.id, {
      art: 'mail_uebergeben', kanal: 'mailprogramm', kopie: angebot.ausgegeben, empfaenger: email, betreff,
    })
    setZeigMailEingabe(false)
    setMailAdresse('')
    setZeigSmtpHinweis(true)
    // Issue #477: fehlt ein Paket, bleibt der Hinweis stehen bis er weggeklickt wird
    if (!angebot.dokumentenpaket_id) setTimeout(() => setZeigSmtpHinweis(false), 6000)
  }

  async function handleStatusChange(s: string) {
    setStatusLaedt(true)
    try {
      await angebotStatusSetzen(angebot.id, s)
      qc.invalidateQueries({ queryKey: ['angebote'] })
    } catch (e: any) { setFehler(e?.message) }
    finally { setStatusLaedt(false) }
  }

  async function handleAuftragErstellen() {
    setAuftragLaedt(true)
    try {
      const au = await auftragAusAngebot(angebot.id)
      qc.invalidateQueries({ queryKey: ['angebote'] })
      navigate(`/auftraege?id=${au.id}`)
    } catch (e: any) { setFehler(e?.message) }
    finally { setAuftragLaedt(false) }
  }

  async function handleRechnungErstellen() {
    setKonvLaedt(true)
    try {
      const re = await rechnungAusAngebot(angebot.id)
      qc.invalidateQueries({ queryKey: ['angebote'] })
      navigate(`/rechnungen?id=${re.id}`)
    } catch (e: any) { setFehler(e?.message) }
    finally { setKonvLaedt(false) }
  }

  async function handleLieferscheinErstellen() {
    setLsLaedt(true)
    try {
      const ls = await lieferscheinAusAngebot(angebot.id)
      qc.invalidateQueries({ queryKey: ['angebote'] })
      navigate(`/lieferscheine?id=${ls.id}`)
    } catch (e: any) { setFehler(e?.message) }
    finally { setLsLaedt(false) }
  }

  async function handleProformaErstellen() {
    setPfLaedt(true)
    try {
      const pf = await proformaAusAngebot(angebot.id)
      qc.invalidateQueries({ queryKey: ['angebote'] })
      navigate(`/proformas?id=${pf.id}`)
    } catch (e: any) { setFehler(e?.message) }
    finally { setPfLaedt(false) }
  }

  const brutto = parseFloat(angebot.brutto_gesamt as any) || 0

  const btnBase = 'flex items-center gap-1.5 px-3 py-1.5 text-sm border rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed'
  const btnNeutral = `${btnBase} border-slate-300 dark:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300`
  const btnGreen   = `${btnBase} border-green-300 dark:border-green-700 hover:bg-green-50 dark:hover:bg-green-950 text-green-700 dark:text-green-400 font-medium`
  const btnRed     = `${btnBase} border-red-200 dark:border-red-800 hover:bg-red-50 dark:hover:bg-red-950 text-red-600 dark:text-red-400`

  return (
    <div className="flex flex-col h-full">
      {/* Header – wie RechnungenPage */}
      <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between shrink-0">
        <div>
          <p className="font-semibold text-slate-800 dark:text-slate-100">{angebot.rechnungsnummer ?? '(keine Nummer)'}</p>
          <p className="text-xs text-slate-400 dark:text-slate-500">Angebot</p>
        </div>
        <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:text-slate-500 dark:hover:text-slate-300 text-xl">×</button>
      </div>

      {/* Inhalt */}
      <div className="p-5 space-y-5 flex-1 overflow-y-auto">

        {/* Entwurf-Banner */}
        {angebot.ist_entwurf && (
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

        {/* Aktionsleiste – direkt oben wie bei Rechnungen */}
        <div className="flex flex-wrap gap-2">
          <button onClick={handleDrucken} disabled={pdfLaedt || !!angebot.ist_entwurf} className={btnNeutral}>
            🖨️ Drucken
          </button>
          <button onClick={handlePdf} disabled={pdfLaedt || !!angebot.ist_entwurf} className={btnNeutral}>
            📄 {pdfLaedt ? 'Lädt…' : 'PDF öffnen'}
          </button>
          <button onClick={() => handleMail()} disabled={pdfLaedt || thunderbirdLaeuft || !!angebot.ist_entwurf} className={btnNeutral}>
            ✉️ {thunderbirdLaeuft ? 'Thunderbird…' : 'Mail senden'}{!angebot.kunde_email ? ' …' : ''}
          </button>
          {/* Issue #701: Erinnerung vor Ablauf, nur bei offenen/abgelaufenen Angeboten ohne Rechnung */}
          {!angebot.ist_entwurf && !!angebot.gueltig_bis && !angebot.rechnung_zu_angebot_id
            && (angebot.angebot_status === 'offen' || angebot.angebot_status === 'abgelaufen') && (
            <button onClick={() => setZeigErinnerung(true)} className={btnNeutral}
              title="Kunden an das Angebot erinnern, auf Wunsch mit verlängerter Frist">
              🔔 Erinnern
            </button>
          )}
          <button onClick={onEdit} disabled={hatBezug}
            title={hatBezug ? 'Bereits ein Folgedokument vorhanden' : undefined}
            className={btnNeutral}>
            ✏️ Bearbeiten
          </button>
          {unternehmen?.auftraege_aktiv && (
            !angebot.auftrag_zu_angebot_id ? (
              <button
                onClick={handleAuftragErstellen}
                disabled={auftragLaedt || !!angebot.ist_entwurf || angebot.angebot_status !== 'akzeptiert' || hatBezug}
                title={
                  angebot.ist_entwurf ? 'Erst Entwurf finalisieren'
                  : angebot.angebot_status !== 'akzeptiert' ? 'Nur bei Status „Akzeptiert" möglich'
                  : hatBezug ? 'Bereits ein Folgedokument vorhanden'
                  : undefined
                }
                className={btnGreen}
              >
                {auftragLaedt ? '⏳ Erstelle…' : '→ Auftrag'}
              </button>
            ) : (
              <button onClick={() => navigate(`/auftraege?id=${angebot.auftrag_zu_angebot_id}`)} className={btnGreen}>
                → {angebot.auftrag_zu_angebot_nr ?? `AU #${angebot.auftrag_zu_angebot_id}`}
              </button>
            )
          )}
          {!angebot.rechnung_zu_angebot_id ? (
            <button
              onClick={handleRechnungErstellen}
              disabled={konvLaedt || !!angebot.ist_entwurf || hatBezug || angebot.angebot_status !== 'akzeptiert'}
              title={
                angebot.ist_entwurf ? 'Erst Entwurf finalisieren'
                : angebot.angebot_status !== 'akzeptiert' ? 'Nur bei Status „Akzeptiert" möglich'
                : hatBezug ? 'Bereits ein Folgedokument vorhanden'
                : undefined
              }
              className={btnGreen}
            >
              {konvLaedt ? '⏳ Erstelle…' : '→ Rechnung'}
            </button>
          ) : (
            <button onClick={() => navigate(`/rechnungen?id=${angebot.rechnung_zu_angebot_id}`)} className={btnGreen}>
              → {angebot.rechnung_zu_angebot_nr ?? `RE #${angebot.rechnung_zu_angebot_id}`}
            </button>
          )}
          {/* → Abschlagsrechnung (Issue #597); nach einem Auftrag laufen Abschläge über den Auftrag */}
          {unternehmen?.abschlagsrechnungen_aktiv && !angebot.rechnung_zu_angebot_id && !angebot.auftrag_zu_angebot_id && (
            <AbschlagErstellenKnopf
              dokument={angebot}
              className={btnGreen}
              gesperrt={!!angebot.ist_entwurf || angebot.angebot_status === 'abgelehnt'}
              gesperrtTitel={angebot.ist_entwurf ? 'Erst Entwurf finalisieren' : 'Angebot wurde abgelehnt'}
            />
          )}
          {unternehmen?.lieferschein_aktiv && (
            !angebot.lieferschein_zu_angebot_id ? (
              <button
                onClick={handleLieferscheinErstellen}
                disabled={lsLaedt || !!angebot.ist_entwurf || hatBezug || angebot.angebot_status !== 'akzeptiert'}
                title={
                  angebot.ist_entwurf ? 'Erst Entwurf finalisieren'
                  : angebot.angebot_status !== 'akzeptiert' ? 'Nur bei Status „Akzeptiert" möglich'
                  : hatBezug ? 'Bereits ein Folgedokument vorhanden'
                  : undefined
                }
                className={btnGreen}
              >
                {lsLaedt ? '⏳ Erstelle…' : '→ Lieferschein'}
              </button>
            ) : (
              <button onClick={() => navigate(`/lieferscheine?id=${angebot.lieferschein_zu_angebot_id}`)} className={btnGreen}>
                → {angebot.lieferschein_zu_angebot_nr ?? `LS #${angebot.lieferschein_zu_angebot_id}`}
              </button>
            )
          )}
          {unternehmen?.proforma_aktiv && (
            !angebot.proforma_zu_angebot_id ? (
              <button
                onClick={handleProformaErstellen}
                disabled={pfLaedt || !!angebot.ist_entwurf || hatBezug || angebot.angebot_status !== 'akzeptiert'}
                title={
                  angebot.ist_entwurf ? 'Erst Entwurf finalisieren'
                  : angebot.angebot_status !== 'akzeptiert' ? 'Nur bei Status „Akzeptiert" möglich'
                  : hatBezug ? 'Bereits ein Folgedokument vorhanden'
                  : undefined
                }
                className={btnNeutral}
              >
                {pfLaedt ? '⏳ Erstelle…' : '→ Proforma'}
              </button>
            ) : (
              <button onClick={() => navigate(`/proformas?id=${angebot.proforma_zu_angebot_id}`)} className={btnNeutral}>
                → {angebot.proforma_zu_angebot_nr ?? `PRF #${angebot.proforma_zu_angebot_id}`}
              </button>
            )
          )}
          {!!angebot.dokumentenpaket_id && (
            <button onClick={() => oeffnePaketVorschau(angebot.dokumentenpaket_id!)} className={btnNeutral}
              title="Alle Dokumente des Pakets als ein PDF ansehen und drucken">
              📎 Paket ansehen
            </button>
          )}
          <button
            onClick={onDelete}
            disabled={!!(angebot.rechnung_zu_angebot_id || angebot.lieferschein_zu_angebot_id || angebot.proforma_zu_angebot_id || angebot.auftrag_zu_angebot_id || angebot.abschlaege?.length)}
            title={angebot.rechnung_zu_angebot_id || angebot.lieferschein_zu_angebot_id || angebot.proforma_zu_angebot_id || angebot.auftrag_zu_angebot_id || angebot.abschlaege?.length ? 'Nicht löschbar – Dokumente wurden aus diesem Angebot erstellt' : undefined}
            className={btnRed}
          >
            🗑 Löschen
          </button>
        </div>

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

        {/* Issue #477: per mailto kann kein Paket mitgehen - vorher sichtbar machen statt still weglassen */}
        {!!angebot.dokumentenpaket_id && !unternehmen?.smtp_aktiv && !unternehmen?.thunderbird_aktiv && !angebot.ist_entwurf && (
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
                {angebot.dokumentenpaket_id ? 'Dokumentenpaket nicht angehängt' : 'Tipp: SMTP einrichten'}
              </p>
              <p className="text-xs text-blue-700 dark:text-blue-300 mt-0.5">
                {angebot.dokumentenpaket_id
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
            dokument={angebot}
            dokumentTyp="Angebot"
            unternehmen={unternehmen}
            onClose={() => setZeigMailDialog(false)}
          />
        )}

        {zeigErinnerung && (
          <AngebotErinnerungDialog angebot={angebot} unternehmen={unternehmen} onClose={() => setZeigErinnerung(false)} />
        )}

        <AbschlagListe dokument={angebot} />

        {/* Status-Umschalter */}
        {!angebot.rechnung_zu_angebot_id && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1.5">Status</p>
            <div className="flex gap-1 flex-wrap">
              {(['offen', 'akzeptiert', 'abgelehnt', 'abgelaufen'] as const).map(s => (
                <button key={s} disabled={angebot.angebot_status === s || statusLaedt}
                  onClick={() => handleStatusChange(s)}
                  className={`px-2.5 py-1 text-xs rounded-lg border transition-colors disabled:opacity-50 ${
                    angebot.angebot_status === s
                      ? `${STATUS_LABEL[s].cls} font-medium`
                      : 'border-slate-200 dark:border-slate-700 text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-800'
                  }`}>
                  {STATUS_LABEL[s].label}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Metadaten */}
        <div className="space-y-2 text-sm">
          <div className="flex justify-between">
            <span className="text-slate-500 dark:text-slate-400">Kunde</span>
            <span className="font-medium text-slate-800 dark:text-slate-100 text-right">{angebot.kunde_name ?? angebot.partner_freitext ?? '—'}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-slate-500 dark:text-slate-400">Datum</span>
            <span className="text-slate-700 dark:text-slate-200">{formatDatum(angebot.datum)}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-slate-500 dark:text-slate-400">Gültig bis</span>
            <span className={`font-medium ${angebot.gueltig_bis && angebot.gueltig_bis < heuteIso() && angebot.angebot_status === 'offen' ? 'text-red-600 dark:text-red-400' : 'text-slate-700 dark:text-slate-200'}`}>
              {formatDatum(angebot.gueltig_bis)}
            </span>
          </div>
          {/* Issue #596/#701: Versand und Erinnerungen */}
          {!angebot.ist_entwurf && (
            <details className="pt-1">
              <summary className="cursor-pointer text-slate-500 dark:text-slate-400 select-none">
                Verlauf ({angebot.verlauf?.length ?? 0})
              </summary>
              <div className="mt-2">
                <VerlaufListe eintraege={[...(angebot.verlauf ?? [])].reverse()} />
              </div>
            </details>
          )}
        </div>

        {/* Positionen */}
        {angebot.positionen && angebot.positionen.length > 0 && (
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
                  {angebot.positionen.map((pos, i) => {
                    const posRabatt = parseFloat(pos.rabatt_prozent ?? '0') || 0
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
                        {posRabatt > 0 && (
                          <span className="text-slate-400 dark:text-slate-500 text-xs ml-1">(− {posRabatt} %)</span>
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
                    const reRabattProz = parseFloat(String(angebot.rabatt_prozent ?? '0')) || 0
                    const reRabattBetrag = angebot.rabatt_betrag ? parseFloat(String(angebot.rabatt_betrag)) : null
                    const hatRabatt = reRabattBetrag != null ? reRabattBetrag > 0 : reRabattProz > 0
                    if (!hatRabatt) return null
                    const zwischensumme = angebot.positionen.reduce((s, p) => s + (parseFloat(p.brutto as any) || 0), 0)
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

        {angebot.einleitungstext && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1">Einleitungstext</p>
            <p className="text-sm text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2 whitespace-pre-wrap">{angebot.einleitungstext}</p>
          </div>
        )}

        {angebot.schlusstext && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1">Schlusstext</p>
            <p className="text-sm text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2 whitespace-pre-wrap">{angebot.schlusstext}</p>
          </div>
        )}

        {angebot.notizen && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1">Notizen</p>
            <p className="text-sm text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2 whitespace-pre-wrap">{angebot.notizen}</p>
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

export function AngebotePage() {
  const qc = useQueryClient()
  const { einstellungen } = useAnsicht()
  const manuell = einstellungen.splitter === 'manuell'
  const [splitterBreite, startSplitterDrag] = useSplitterBreite('angebote', 33)
  const detailBreite = useDetailBreite('angebote')
  const [searchParams, setSearchParams] = useSearchParams()
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [formModus, setFormModus] = useState<'neu' | 'bearbeiten' | null>(null)
  const [vorKundeId, setVorKundeId] = useState<string | null>(null)
  const [suche, setSuche] = useState('')
  const [statusFilter, setStatusFilter] = useState('')

  // ?kunde_id=X aus KundenPage → Formular direkt öffnen
  useEffect(() => {
    const kid = searchParams.get('kunde_id')
    const id = Number(searchParams.get('id'))  // Issue #701: aus dem Dashboard-Widget
    if (kid) {
      setVorKundeId(kid)
      setFormModus('neu')
      setSearchParams({}, { replace: true })
    } else if (id) {
      setSelectedId(id)
      setSearchParams({}, { replace: true })
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const { data: angebote, isLoading } = useQuery({
    queryKey: ['angebote'],
    queryFn: getAngebote,
  })

  const deleteMut = useMutation({
    mutationFn: deleteRechnung,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['angebote'] }); setSelectedId(null) },
  })

  const selected = angebote?.find(a => a.id === selectedId) ?? null

  const angeboteGefiltert = (angebote ?? []).filter(a => {
    if (statusFilter) {
      if (statusFilter === 'entwurf' && !a.ist_entwurf) return false
      if (statusFilter !== 'entwurf' && (a.ist_entwurf || a.angebot_status !== statusFilter)) return false
    }
    if (suche) {
      const q = suche.toLowerCase()
      return (
        (a.rechnungsnummer ?? '').toLowerCase().includes(q) ||
        (a.kunde_name ?? a.partner_freitext ?? '').toLowerCase().includes(q)
      )
    }
    return true
  })

  const listContainerRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
      const tag = (e.target as HTMLElement)?.tagName?.toLowerCase()
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return
      if (formModus) return
      if (!angeboteGefiltert.length) return
      e.preventDefault()
      const idx = selectedId != null ? angeboteGefiltert.findIndex(a => a.id === selectedId) : -1
      const nextIdx = e.key === 'ArrowDown' ? Math.min(idx + 1, angeboteGefiltert.length - 1) : Math.max(idx - 1, 0)
      const next = angeboteGefiltert[nextIdx]
      if (!next) return
      setSelectedId(next.id)
      listContainerRef.current?.focus({ preventScroll: true })
      requestAnimationFrame(() => {
        listContainerRef.current?.querySelector(`[data-angebot-id="${next.id}"]`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
      })
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [angeboteGefiltert, selectedId, formModus])

  function handleDelete() {
    if (!selected) return
    if (!confirm(`Angebot ${selected.rechnungsnummer} wirklich löschen?`)) return
    deleteMut.mutate(selected.id)
  }

  return (
    <div className="flex h-full">
      {/* Liste – schrumpft auf 1/3 wenn Formular aktiv */}
      <div
        className={`${formModus ? (manuell ? 'shrink-0' : 'w-1/3 min-w-[260px] shrink-0') : 'flex-1'} flex flex-col border-e border-slate-200 dark:border-slate-700 min-w-0 min-h-0 transition-all`}
        style={formModus && manuell ? { width: splitterBreite, minWidth: '220px' } : undefined}
      >
        {/* Header – bleibt beim Scrollen stehen */}
        <div className="px-6 py-4 border-b border-slate-200 dark:border-slate-700 shrink-0">
          <div className="flex items-center justify-between gap-3 mb-3">
            <h1 className="text-xl font-bold text-slate-800 dark:text-slate-100">Angebote</h1>
            <button
              onClick={() => { setFormModus('neu'); setSelectedId(null) }}
              className="px-4 py-2 text-sm font-medium bg-blue-600 hover:bg-blue-700 text-white rounded-xl"
            >
              + Neues Angebot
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
              <option value="akzeptiert">Akzeptiert</option>
              <option value="abgelehnt">Abgelehnt</option>
              <option value="abgelaufen">Abgelaufen</option>
              <option value="entwurf">Entwurf</option>
            </select>
          </div>
        </div>

        {/* Kennzahlen – bleibt beim Scrollen stehen */}
        {(angebote?.length ?? 0) > 0 && (
          <div className="px-6 py-3 grid grid-cols-3 gap-3 border-b border-slate-100 dark:border-slate-800 shrink-0">
            <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-3">
              <p className="text-xs text-slate-500 dark:text-slate-400 mb-0.5">Angebote</p>
              <p className="text-lg font-bold text-slate-800 dark:text-slate-100">{angebote!.length}</p>
            </div>
            <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-3">
              <p className="text-xs text-slate-500 dark:text-slate-400 mb-0.5">Offen</p>
              <p className="text-lg font-bold text-blue-600 dark:text-blue-400">
                {angebote!.filter(a => !a.ist_entwurf && a.angebot_status === 'offen').length}
              </p>
            </div>
            <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-3">
              <p className="text-xs text-slate-500 dark:text-slate-400 mb-0.5">Akzeptiert</p>
              <p className="text-lg font-bold text-green-600 dark:text-green-400">
                {angebote!.filter(a => !a.ist_entwurf && a.angebot_status === 'akzeptiert').length}
              </p>
            </div>
          </div>
        )}

        {/* Tabelle */}
        <div ref={listContainerRef} tabIndex={0} className="flex-1 overflow-y-auto min-h-0 px-6 pb-6 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 dark:focus-visible:ring-blue-500 focus-visible:ring-offset-2 rounded-sm">
          <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 overflow-hidden">
          {isLoading ? (
            <div className="p-6 animate-pulse space-y-2">
              {[1, 2, 3].map(i => <div key={i} className="h-12 bg-slate-100 dark:bg-slate-800 rounded" />)}
            </div>
          ) : !angebote?.length ? (
            <div className="p-10 text-center">
              <p className="text-slate-500 dark:text-slate-400">Noch keine Angebote vorhanden.</p>
              <p className="text-slate-400 dark:text-slate-500 text-sm mt-1">Klicke auf „+ Neues Angebot" um zu starten.</p>
            </div>
          ) : angeboteGefiltert.length === 0 ? (
            <div className="p-10 text-center">
              <p className="text-slate-500 dark:text-slate-400">Keine Angebote für diese Filter.</p>
              <button onClick={() => { setSuche(''); setStatusFilter('') }} className="mt-2 text-sm text-blue-600 hover:underline">Filter zurücksetzen</button>
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="bg-slate-50 dark:bg-slate-900 border-b border-slate-100 dark:border-slate-700">
                  <th className="px-5 py-3 text-left text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Datum</th>
                  <th className="px-5 py-3 text-left text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Nummer</th>
                  <th className="px-5 py-3 text-left text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Gültig bis</th>
                  <th className="px-5 py-3 text-left text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Kunde</th>
                  <th className="px-5 py-3 text-right text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide" title="mit MwSt">Brutto</th>
                  <th className="px-5 py-3 text-center text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Status</th>
                </tr>
              </thead>
              <tbody>
                {angeboteGefiltert.map(a => (
                  <tr
                    key={a.id}
                    data-angebot-id={a.id}
                    tabIndex={0}
                    onClick={() => { setSelectedId(a.id); setFormModus(null) }}
                    className={`border-b border-slate-50 dark:border-slate-700 last:border-0 hover:bg-slate-50 dark:hover:bg-slate-700 cursor-pointer transition-colors focus:outline-none ${
                      selectedId === a.id ? 'bg-blue-100 dark:bg-slate-600 border-l-2 border-l-blue-500' : ''
                    }`}
                  >
                    <td className="px-5 py-3 text-slate-500 dark:text-slate-400">{formatDatum(a.datum)}</td>
                    <td className="px-5 py-3 font-mono text-xs text-slate-400 dark:text-slate-500">{a.rechnungsnummer}</td>
                    <td className={`px-5 py-3 font-medium ${a.gueltig_bis && a.gueltig_bis < heuteIso() && a.angebot_status === 'offen' ? 'text-red-600 dark:text-red-400' : 'text-slate-500 dark:text-slate-400'}`}>
                      {formatDatum(a.gueltig_bis)}
                    </td>
                    <td className="px-5 py-3 text-slate-700 dark:text-slate-200">{a.kunde_name ?? a.partner_freitext ?? '—'}</td>
                    <td className="px-5 py-3 text-right text-slate-700 dark:text-slate-200">
                      {(parseFloat(a.brutto_gesamt as any) || 0).toFixed(2).replace('.', ',')} €
                    </td>
                    <td className="px-5 py-3 text-center">
                      {a.ist_entwurf
                        ? <span className="inline-block text-xs font-medium px-2 py-0.5 rounded border bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950 dark:text-amber-300 dark:border-amber-800">Entwurf</span>
                        : <StatusBadge status={a.angebot_status} />}
                    </td>
                  </tr>
                ))}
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
              {formModus === 'bearbeiten' ? 'Angebot bearbeiten' : 'Neues Angebot'}
            </h3>
            <button type="button" onClick={() => { setFormModus(null); setVorKundeId(null) }}
              className="text-slate-400 hover:text-slate-600 dark:text-slate-500 dark:hover:text-slate-300 text-xl">×</button>
          </div>
          <div className="p-6">
            <AngebotFormular
              initial={formModus === 'bearbeiten' && selected ? selected : undefined}
              vorKundeId={formModus === 'neu' ? (vorKundeId ?? undefined) : undefined}
              onSpeichern={(id) => { setFormModus(null); setSelectedId(id); setVorKundeId(null) }}
              onAbbrechen={() => { setFormModus(null); setVorKundeId(null) }}
            />
          </div>
        </div>
      )}
      {selected && !formModus && <DetailTrennlinie detail={detailBreite} />}
      {selected && !formModus && (
        <div style={detailBreite.style} className={`${detailBreite.breiteKlasse} shrink-0 border-l border-slate-200 dark:border-slate-700 overflow-hidden flex flex-col`}>
          <AngebotDetail
            angebot={selected}
            onEdit={() => setFormModus('bearbeiten')}
            onClose={() => setSelectedId(null)}
            onDelete={handleDelete}
          />
        </div>
      )}
    </div>
  )
}
