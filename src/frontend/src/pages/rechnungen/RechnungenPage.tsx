import { useState, useEffect, useRef, Fragment } from 'react'
import { useAnsicht } from '../../hooks/useAnsicht'
import { useSplitterBreite } from '../../hooks/useSplitterBreite'
import { useDetailBreite } from '../../hooks/useDetailBreite'
import { DetailTrennlinie } from '../../components/DetailTrennlinie'
import { useSearchParams, useNavigate } from 'react-router-dom'
import { listen } from '@tauri-apps/api/event'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  getRechnungen, getRechnung, createRechnung, updateRechnung, deleteRechnung, barZahlungErstellen, getZahlungAufteilung,
  stornoRechnung, finalisiereRechnung, createGutschrift, ersatzrechnungErstellen, rechnungDuplizieren, forderungsausbuchenRechnung,
  getKundenguthaben, getLieferantenguthaben, forderungVerrechnen, gutschriftVerrechnen, type Forderung,
  getLieferscheine, rechnungAusLieferschein, sammelrechnungErstellen, lieferscheinAusRechnung,
  getLieferadressen, getOffeneAbschlaege, type OffenerAbschlag,
  getKunden, getLieferanten, getKategorien, getUnternehmen, getApiBase, isTauri, openUrl, openInPdfWindow, downloadPdfForMail,
  getXRechnungUrl, speichereXRechnung, speichereBeleg, getEInvoiceAnsichtUrl, istXmlDatei,
  getRechnungenExportUrl, korrigiereZahlung,
  getUstSaetze, getKassenstand,
  uploadBeleg, setzeRechnungExternErstellt, getLetzterSteuerfall, getBelegUrl, getBelegPdfaUrl, deleteBeleg, analysiereRechnung, gutschriftImportieren, leseGedroppteDatei, dateiInSpeicher,
  getBuchungsvorlage, erledigtVorlage,
  getMahnwesenEinstellungen, getRechnungMahnungen, setzeAltsystemMahnstufe,
  getZugferdAnhaenge, uploadZugferdAnhang, deleteZugferdAnhang, getZugferdStatus,
  STEUERBEFREIUNGEN_4, type Rechnung, type RechnungCreate, type RechnungUpdate, type RechnungspositionCreate, type BarZahlungCreate, type BarZahlungResult,
  getPostfachEingang, postfachAbrufen, postfachVerwerfen, postfachUebernommen, postfachDateiPfad, ladePostfachDatei,
  type PostfachEintrag, type PostfachAbrufErgebnis,
  type ArtikelSuche, type ArtikelTyp, type AnalyseErgebnis, type LieferantVorschlag, type ZahlungSplitPosition, type ZahlungKompakt,
  type RechnungVorschauRequest,
  dokumentPdfUrl, oeffnePaketVorschau, getDokumentenPakete, meldeVerlauf,
  signaturAlsText,
} from '../../api/client'
import { useRechnungVorschau } from '../../hooks/useRechnungVorschau'
import { AufteilungFeld, kategorieMitVorgabe, useAufteilungVorgabe } from '../../components/AufteilungFeld'
import { RabattZelle } from '../../components/PositionsRabatt'
import { rabattAusPosition, rabattPayload, rabattHinweis } from '../../utils/positionsRabatt'
import { InfoTooltip } from '../../components/InfoTooltip'
import { KategorieErstellenModal } from '../../components/KategorieErstellenModal'
import { LieferantErstellenModal } from '../../components/LieferantErstellenModal'
import { KundeErstellenModal } from '../../components/KundeErstellenModal'
import { einmalkundeVorbelegung } from '../../utils/einmalkunde'
import { ArtikelFormModal } from '../artikel/ArtikelPage'
import { ArtikelAutocomplete } from '../../components/ArtikelAutocomplete'
import { MailDialog } from '../../components/MailDialog'
import { HelloCashGeparktDialog } from '../../components/HelloCashGeparktDialog'
import { VersandSymbol, VerlaufListe } from '../../components/DokumentVerlauf'
import { ThunderbirdInstallHinweis } from '../../components/ThunderbirdInstallHinweis'
import { sendeUeberThunderbird, ThunderbirdNichtGefundenError, paketAnhaenge } from '../../utils/thunderbirdVersand'
import { empfaengerText, mailtoCc } from '../../utils/mailAdressen'
import { PaketMailtoWarnung } from '../../components/PaketMailtoWarnung'
import { StammdatenCombobox } from '../../components/StammdatenCombobox'
import { LieferadresseAuswahl, RechnungsadresseAuswahl } from '../../components/EmpfaengerAuswahl'
import { DateInput } from '../../components/DateInput'
import { useRechnungsdatumFrage } from '../../hooks/useRechnungsdatumFrage'
import { useNullbetragWarnung, istAbrechnungsdokument } from '../../hooks/useNullbetragWarnung'
import { getKontorahmenModus, katLabel, KONTORAHMEN_LS_KEY, type KontorahmenModus } from '../../utils/kontorahmen'
import { istEuLand } from '../../utils/laender'
import { kategorieGebiet, landGebiet, landKategorieHinweis } from '../../utils/landKategorie'
import { letzteZahlungsdatumWahl, merkeZahlungsdatumWahl } from '../../utils/zahlungsdatumWahl'
import { letzteZahlungsart, merkeZahlungsart } from '../../utils/zahlungsartWahl'
import { ZahlungskontoAuswahl } from '../../components/ZahlungskontoAuswahl'
import { abschlagMailVorlage } from '../../utils/abschlagMailVorlage'
import { waehlbareErloesKategorien } from '../../utils/erloesKategorien'
import { LandCombobox } from '../../components/LandCombobox'
import { rechnungenFilter, lieferscheinFilter, abschlagFilter } from '../../store/filterStore'
import MarkdownTextfeld from '../../components/MarkdownTextfeld'

// ---------------------------------------------------------------------------
// Hilfsfunktionen
// ---------------------------------------------------------------------------

function formatMenge(v: string | number): string {
  const n = parseFloat(String(v).replace(',', '.'))
  if (isNaN(n)) return String(v)
  return new Intl.NumberFormat('de-DE', { maximumFractionDigits: 3 }).format(n)
}

function formatEuro(val: string | number): string {
  const n = typeof val === 'string' ? parseFloat(val) : val
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
}

function formatDatum(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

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
// aus Issue #332/#344) - der gespeicherte Wert selbst bleibt exakt, siehe editingPreisIdx oben.
function formatPreis(preis: string): string {
  const n = parseFloat(preis.replace(',', '.'))
  return Number.isNaN(n) ? preis : n.toFixed(2).replace('.', ',')
}

function heuteIso(): string {
  return new Date().toISOString().slice(0, 10)
}

// Issue #485/#531: Nachfrage „Rechnungsdatum auf heute?“ beim Finalisieren - siehe
// hooks/useRechnungsdatumFrage.tsx (eigener Dialog statt window.confirm)
function verschiebeIso(iso: string, vonIso: string, bisIso: string): string {
  const tage = (Date.parse(bisIso) - Date.parse(vonIso)) / 86_400_000
  const d = new Date(Date.parse(iso) + tage * 86_400_000)
  return d.toISOString().slice(0, 10)
}


// §14a Abs. 1 UStG: Rechnung über eine Leistung im Sinne des §3a Abs. 2 (Reverse Charge) oder
// §6a (ig. Lieferung) muss bis zum 15. Tag des Monats ausgestellt werden, der auf den Monat der
// Leistungserbringung folgt. Reine string-Arithmetik auf ISO-Daten (yyyy-mm-dd) statt Date-Objekten,
// um Zeitzonen-Verschiebungen bei new Date(isoString) an Monatsgrenzen zu vermeiden (Issue #365).
function nach15TagesFrist(leistungIso: string, rechnungsdatumIso: string): boolean {
  const [ljahr, lmonat] = leistungIso.split('-').map(Number)
  let fjahr = ljahr, fmonat = lmonat + 1
  if (fmonat > 12) { fmonat = 1; fjahr += 1 }
  const fristIso = `${fjahr}-${String(fmonat).padStart(2, '0')}-15`
  return rechnungsdatumIso > fristIso
}

// ---------------------------------------------------------------------------
// Tesseract-Assistent (OCR einrichten)
// ---------------------------------------------------------------------------

type AssistentSchritt =
  | 'pruefe'          // initiale Prüfung
  | 'bereit'          // Voraussetzungen laden, zeige "Einrichten"-Button
  | 'installiere'     // läuft
  | 'erfolg'          // fertig, Neustart nötig
  | 'fehler_brew'     // macOS, Homebrew fehlt
  | 'fehler_winget'   // Windows, winget fehlt
  | 'fehler_pkexec'   // Linux, pkexec fehlt
  | 'fehler_manager'  // Linux, kein Paketmanager
  | 'fehler_sonstig'  // sonstiger Fehler

function TesseractAssistentModal({ onClose }: { onClose: () => void }) {
  const [schritt, setSchritt] = useState<AssistentSchritt>('pruefe')
  const [vorausset, setVorausset] = useState<import('../../api/client').TesseractVoraussetzungen | null>(null)

  useEffect(() => {
    Promise.all([
      import('../../api/client').then(m => m.pruefeTesseract()),
      import('../../api/client').then(m => m.tesseractVoraussetzungen()),
    ]).then(([status, v]) => {
      if (status.installiert) { onClose(); return }
      setVorausset(v)
      setSchritt('bereit')
    }).catch(() => setSchritt('bereit'))
  }, [])

  async function starten() {
    setSchritt('installiere')
    try {
      const { installiereTesseract } = await import('../../api/client')
      const res = await installiereTesseract()
      if (res.erfolg) {
        setSchritt('erfolg')
      } else {
        const f = res.fehler ?? ''
        if (f === 'BREW_FEHLT')        setSchritt('fehler_brew')
        else if (f === 'WINGET_FEHLT') setSchritt('fehler_winget')
        else if (f === 'PKEXEC_FEHLT') setSchritt('fehler_pkexec')
        else if (f === 'KEIN_PAKETMANAGER') setSchritt('fehler_manager')
        else setSchritt('fehler_sonstig')
      }
    } catch {
      setSchritt('fehler_sonstig')
    }
  }

  const os = vorausset?.os ?? (navigator.userAgent.includes('Win') ? 'Windows' : navigator.userAgent.includes('Mac') ? 'Darwin' : 'Linux')
  const osLabel = os === 'Windows' ? 'Windows' : os === 'Darwin' ? 'macOS' : 'Linux'
  const kannAutoInstall =
    (os === 'Windows' && vorausset?.winget) ||
    (os === 'Darwin'  && vorausset?.brew) ||
    (os === 'Linux'   && vorausset?.pkexec && (vorausset.apt || vorausset.dnf || vorausset.pacman))

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="bg-white dark:bg-slate-800 rounded-2xl shadow-2xl w-full max-w-md">

        {/* Header */}
        <div className="px-6 py-4 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between">
          <h3 className="font-semibold text-slate-800 dark:text-slate-100">🔍 Texterkennung einrichten</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-300 text-xl leading-none">×</button>
        </div>

        <div className="px-6 py-5 space-y-4">

          {/* Prüfen */}
          {schritt === 'pruefe' && (
            <div className="flex items-center gap-3 text-slate-500 dark:text-slate-400">
              <div className="w-5 h-5 border-2 border-slate-300 border-t-blue-500 rounded-full animate-spin" />
              <span className="text-sm">Prüfe Installation…</span>
            </div>
          )}

          {/* Bereit – kann automatisch installieren */}
          {schritt === 'bereit' && kannAutoInstall && (
            <>
              <p className="text-sm text-slate-600 dark:text-slate-300">
                Für gescannte Eingangsrechnungen und Kassenbons wird <strong>Tesseract OCR</strong> benötigt.
                RechnungsFee richtet es automatisch ein.
              </p>
              <div className="bg-slate-50 dark:bg-slate-900 rounded-xl p-4 space-y-1 text-sm text-slate-500 dark:text-slate-400">
                <p>✓ {osLabel}-System erkannt</p>
                {os === 'Windows' && <p>✓ Windows-Paketmanager (winget) verfügbar</p>}
                {os === 'Darwin'  && <p>✓ Homebrew verfügbar</p>}
                {os === 'Linux'   && <p>✓ Paketmanager und Rechteverwaltung verfügbar</p>}
                <p className="text-xs pt-1">Dauer: ca. 1–3 Minuten · benötigt Internetverbindung</p>
              </div>
              {os === 'Linux' && (
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  ℹ️ Dein System fragt gleich nach dem Administratorpasswort – das ist normal.
                </p>
              )}
              <button
                onClick={starten}
                className="w-full py-2.5 bg-blue-600 hover:bg-blue-700 text-white font-medium rounded-xl transition-colors"
              >
                Texterkennung einrichten
              </button>
            </>
          )}

          {/* Bereit – KEIN Auto-Install möglich → Anleitung */}
          {schritt === 'bereit' && !kannAutoInstall && (
            <TesseractAnleitung os={os as 'Windows' | 'Darwin' | 'Linux'} vorausset={vorausset} />
          )}

          {/* Läuft */}
          {schritt === 'installiere' && (
            <div className="space-y-3">
              <div className="flex items-center gap-3">
                <div className="w-5 h-5 border-2 border-blue-200 border-t-blue-600 rounded-full animate-spin shrink-0" />
                <p className="text-sm text-slate-600 dark:text-slate-300">Texterkennung wird eingerichtet…</p>
              </div>
              <p className="text-xs text-slate-400 dark:text-slate-500">
                Das kann 1–3 Minuten dauern. Bitte warten.
              </p>
            </div>
          )}

          {/* Erfolg */}
          {schritt === 'erfolg' && (
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-green-600 dark:text-green-400">
                <span className="text-xl">✓</span>
                <p className="font-medium text-sm">Texterkennung erfolgreich eingerichtet!</p>
              </div>
              <p className="text-sm text-slate-600 dark:text-slate-300">
                Bitte starte RechnungsFee neu, damit die Texterkennung aktiv wird.
                Danach einfach den Import erneut starten.
              </p>
              <button
                onClick={onClose}
                className="w-full py-2.5 bg-green-600 hover:bg-green-700 text-white font-medium rounded-xl transition-colors"
              >
                Verstanden
              </button>
            </div>
          )}

          {/* Fehler: Homebrew fehlt (macOS) */}
          {schritt === 'fehler_brew' && (
            <div className="space-y-3">
              <p className="text-sm font-medium text-slate-700 dark:text-slate-200">Homebrew ist nicht installiert</p>
              <p className="text-sm text-slate-600 dark:text-slate-300">
                Homebrew ist ein kostenloser Paketmanager für macOS, der für die Installation benötigt wird.
              </p>
              <button
                type="button"
                onClick={() => import('../../api/client').then(m => m.openUrl('https://brew.sh'))}
                className="block w-full py-2.5 text-center bg-slate-700 hover:bg-slate-800 text-white font-medium rounded-xl transition-colors"
              >
                brew.sh öffnen →
              </button>
              <p className="text-xs text-slate-400 dark:text-slate-500">
                Nach der Homebrew-Installation diesen Assistenten erneut öffnen.
              </p>
            </div>
          )}

          {/* Fehler: winget fehlt (Windows) */}
          {schritt === 'fehler_winget' && (
            <div className="space-y-3">
              <p className="text-sm font-medium text-slate-700 dark:text-slate-200">Automatische Installation nicht möglich</p>
              <p className="text-sm text-slate-600 dark:text-slate-300">
                Der Windows-Paketmanager (winget) ist nicht verfügbar. Bitte Tesseract OCR manuell installieren:
              </p>
              <button
                type="button"
                onClick={() => import('../../api/client').then(m => m.openUrl('https://github.com/UB-Mannheim/tesseract/wiki'))}
                className="block w-full py-2.5 text-center bg-slate-700 hover:bg-slate-800 text-white font-medium rounded-xl transition-colors"
              >
                Tesseract Installer herunterladen →
              </button>
              <p className="text-xs text-slate-400 dark:text-slate-500">
                Nach der Installation RechnungsFee neu starten.
              </p>
            </div>
          )}

          {/* Fehler: pkexec oder Paketmanager fehlt (Linux) */}
          {(schritt === 'fehler_pkexec' || schritt === 'fehler_manager') && (
            <TesseractAnleitung os="Linux" vorausset={vorausset} />
          )}

          {/* Fehler: sonstiger Fehler */}
          {schritt === 'fehler_sonstig' && (
            <div className="space-y-3">
              <p className="text-sm font-medium text-red-600 dark:text-red-400">Installation fehlgeschlagen</p>
              <p className="text-sm text-slate-600 dark:text-slate-300">
                Die automatische Installation konnte nicht abgeschlossen werden. Bitte versuche es erneut oder installiere Tesseract OCR manuell.
              </p>
              <div className="flex gap-2">
                <button
                  onClick={() => { setSchritt('bereit') }}
                  className="flex-1 py-2 border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 rounded-xl hover:bg-slate-50 dark:hover:bg-slate-700 text-sm transition-colors"
                >
                  Erneut versuchen
                </button>
                <button
                  onClick={onClose}
                  className="flex-1 py-2 border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-200 rounded-xl hover:bg-slate-50 dark:hover:bg-slate-700 text-sm transition-colors"
                >
                  Schließen
                </button>
              </div>
            </div>
          )}

        </div>
      </div>
    </div>
  )
}

/** Manuelle Anleitung wenn kein Auto-Install möglich (Linux ohne pkexec, etc.) */
function TesseractAnleitung({
  os,
  vorausset,
}: {
  os: 'Windows' | 'Darwin' | 'Linux'
  vorausset: import('../../api/client').TesseractVoraussetzungen | null
}) {
  const pkg = vorausset?.dnf ? 'dnf' : vorausset?.pacman ? 'pacman' : 'apt'
  const schritte: { label: string; url?: string; hinweis?: string }[] = os === 'Windows'
    ? [{ label: 'Tesseract Installer herunterladen und ausführen', url: 'https://github.com/UB-Mannheim/tesseract/wiki', hinweis: 'Deutsch-Sprachpaket im Installer auswählen' }]
    : os === 'Darwin'
      ? [
          { label: 'Homebrew installieren (kostenloser macOS-Paketmanager)', url: 'https://brew.sh' },
          { label: 'Diesen Assistenten erneut öffnen – er richtet Tesseract dann automatisch ein' },
        ]
      : pkg === 'apt'
        ? [{ label: 'Terminal öffnen und folgendes eingeben:', hinweis: 'sudo apt install tesseract-ocr tesseract-ocr-deu' }]
        : pkg === 'dnf'
          ? [{ label: 'Terminal öffnen und folgendes eingeben:', hinweis: 'sudo dnf install tesseract tesseract-langpack-deu' }]
          : [{ label: 'Terminal öffnen und folgendes eingeben:', hinweis: 'sudo pacman -S tesseract tesseract-data-deu' }]

  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600 dark:text-slate-300">
        Für gescannte Eingangsrechnungen und Kassenbons wird <strong>Tesseract OCR</strong> benötigt.
        Bitte einmalig installieren:
      </p>
      <ol className="space-y-2">
        {schritte.map((s, i) => (
          <li key={i} className="text-sm text-slate-600 dark:text-slate-300 flex gap-2">
            <span className="shrink-0 w-5 h-5 rounded-full bg-blue-100 dark:bg-blue-900 text-blue-700 dark:text-blue-300 text-xs flex items-center justify-center font-medium">{i + 1}</span>
            <span>
              {s.label}
              {s.url && (
                <button
                  type="button"
                  onClick={() => import('../../api/client').then(m => m.openUrl(s.url!))}
                  className="ml-1 text-blue-600 dark:text-blue-400 underline"
                >
                  {s.url.replace('https://', '')}
                </button>
              )}
              {s.hinweis && <span className="block mt-0.5 text-xs text-slate-400 font-mono">{s.hinweis}</span>}
            </span>
          </li>
        ))}
      </ol>
      <p className="text-xs text-slate-400 dark:text-slate-500">
        Nach der Installation RechnungsFee neu starten.
      </p>
    </div>
  )
}

/** Kleiner Hinweis-Banner der den Assistenten öffnet */
function OcrInstallHinweis() {
  const [zeigAssistent, setZeigAssistent] = useState(false)
  return (
    <>
      <div className="bg-orange-50 dark:bg-orange-950 border border-orange-200 dark:border-orange-800 rounded-lg px-4 py-3 flex items-center justify-between gap-3">
        <div className="space-y-0.5">
          <p className="text-xs font-semibold text-orange-700 dark:text-orange-300">
            🔍 Texterkennung (OCR) nicht verfügbar
          </p>
          <p className="text-xs text-orange-600 dark:text-orange-400">
            Für gescannte Belege und Kassenbons wird Tesseract OCR benötigt.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setZeigAssistent(true)}
          className="shrink-0 px-3 py-1.5 bg-orange-600 hover:bg-orange-700 text-white text-xs font-medium rounded-lg transition-colors"
        >
          Einrichten →
        </button>
      </div>
      {zeigAssistent && <TesseractAssistentModal onClose={() => setZeigAssistent(false)} />}
    </>
  )
}

// ---------------------------------------------------------------------------
// Status-Badge
// ---------------------------------------------------------------------------

function LieferscheinStatusBadge({ r }: { r: { lieferschein_zu_rechnung_id: number | null; lieferschein_rechnung_ist_entwurf: boolean | null } }) {
  if (!r.lieferschein_zu_rechnung_id)
    return <span className="text-xs font-medium px-2 py-0.5 rounded-full border bg-slate-100 text-slate-600 border-slate-300 dark:bg-slate-700 dark:text-slate-300 dark:border-slate-600">Nicht abgerechnet</span>
  if (r.lieferschein_rechnung_ist_entwurf)
    return <span className="text-xs font-medium px-2 py-0.5 rounded-full border bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950 dark:text-amber-300 dark:border-amber-800">Rechnungsentwurf</span>
  return <span className="text-xs font-medium px-2 py-0.5 rounded-full border bg-green-50 text-green-700 border-green-200 dark:bg-green-950 dark:text-green-300 dark:border-green-800">Abgerechnet</span>
}

function StatusBadge({ status }: { status: 'offen' | 'teilweise' | 'bezahlt' | 'uneinbringlich' }) {
  const cfg = {
    offen:           { cls: 'bg-red-50 text-red-700 border-red-200 dark:bg-red-950 dark:text-red-300 dark:border-red-800',             label: 'Offen' },
    teilweise:       { cls: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950 dark:text-amber-300 dark:border-amber-800', label: 'Teilweise' },
    bezahlt:         { cls: 'bg-green-50 text-green-700 border-green-200 dark:bg-green-950 dark:text-green-300 dark:border-green-800', label: 'Bezahlt' },
    uneinbringlich:  { cls: 'bg-slate-100 text-slate-500 border-slate-300 dark:bg-slate-700 dark:text-slate-400 dark:border-slate-600', label: 'Uneinbringlich' },
  }[status] ?? { cls: 'bg-slate-100 text-slate-500 border-slate-300', label: status }
  return (
    <span className={`text-xs font-medium px-2 py-0.5 rounded-full border ${cfg.cls}`}>
      {cfg.label}
    </span>
  )
}

const ZAHLUNGSSTATUS_OPTIONEN: { value: string; label: string }[] = [
  { value: 'offen', label: 'Offen' },
  { value: 'teilweise', label: 'Teilweise bezahlt' },
  { value: 'bezahlt', label: 'Bezahlt' },
  { value: 'uneinbringlich', label: 'Uneinbringlich' },
  { value: 'entwurf', label: 'Entwurf' },
  { value: 'storniert', label: 'Storniert' },
]

/** Mehrfachauswahl für den Status-Filter (Issue #351: z.B. "Offen" + "Teilweise bezahlt"
 * gleichzeitig anzeigen können, statt nur einen Status pro Auswahl). */
function StatusMultiSelect({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const [offen, setOffen] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    function handleClick(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) setOffen(false)
    }
    document.addEventListener('mousedown', handleClick)
    return () => document.removeEventListener('mousedown', handleClick)
  }, [])

  function toggle(v: string) {
    onChange(value.includes(v) ? value.filter((s) => s !== v) : [...value, v])
  }

  const label = value.length === 0
    ? 'Alle Status'
    : value.length === 1
      ? (ZAHLUNGSSTATUS_OPTIONEN.find((o) => o.value === value[0])?.label ?? 'Alle Status')
      : `${value.length} Status ausgewählt`

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setOffen((o) => !o)}
        className="border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 flex items-center gap-2 min-w-[11rem] justify-between"
      >
        <span>{label}</span>
        <span className="text-slate-400 text-xs">{offen ? '▲' : '▼'}</span>
      </button>
      {offen && (
        <div className="absolute z-50 mt-1 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl shadow-lg py-1 min-w-[12rem]">
          {value.length > 0 && (
            <button
              type="button"
              onClick={() => onChange([])}
              className="w-full text-left px-3 py-1.5 text-xs text-blue-600 dark:text-blue-400 hover:bg-slate-50 dark:hover:bg-slate-700 border-b border-slate-100 dark:border-slate-700"
            >
              Alle zurücksetzen
            </button>
          )}
          {ZAHLUNGSSTATUS_OPTIONEN.map((o) => (
            <label
              key={o.value}
              className="flex items-center gap-2 px-3 py-1.5 text-sm text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 cursor-pointer"
            >
              <input
                type="checkbox"
                checked={value.includes(o.value)}
                onChange={() => toggle(o.value)}
                className="rounded border-slate-300 dark:border-slate-600"
              />
              {o.label}
            </label>
          ))}
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Zahlungs-Dialog
// ---------------------------------------------------------------------------

type SplitZeile = { beschreibung: string; betrag: string; kategorie_id: string; position_id?: number }

function ZahlungsDialog({
  rechnung,
  offeneMahngebuehr = 0,
  onClose,
  onSuccess,
}: {
  rechnung: Rechnung
  offeneMahngebuehr?: number
  onClose: () => void
  onSuccess: (result: BarZahlungResult) => void
}) {
  const qc = useQueryClient()
  const istGutschrift = rechnung.dokument_typ === 'Gutschrift'
  const restbetrag = parseFloat(rechnung.brutto_gesamt) - parseFloat(rechnung.bezahlt_betrag)
  // Rechnung selbst ist beglichen, aber aus einer Mahnung ist noch Gebühr/Zinsen offen - der
  // Dialog bucht dann ausschließlich dagegen (kein Rechnungsanteil mehr).
  const nurMahngebuehr = !istGutschrift && Math.abs(restbetrag) <= 0.004 && offeneMahngebuehr > 0.004
  const [katModus, setKatModus] = useState<KontorahmenModus>(getKontorahmenModus)
  useEffect(() => {
    const h = (e: StorageEvent) => { if (e.key === KONTORAHMEN_LS_KEY) setKatModus((e.newValue ?? '') as KontorahmenModus) }
    window.addEventListener('storage', h)
    return () => window.removeEventListener('storage', h)
  }, [])
  const [betrag, setBetrag] = useState(
    (nurMahngebuehr ? offeneMahngebuehr : Math.abs(restbetrag)).toFixed(2).replace('.', ',')
  )
  const leistungsdatum = rechnung.leistung_bis ?? rechnung.leistung_von ?? null
  const [datum, setDatum] = useState(() => {
    const wahl = letzteZahlungsdatumWahl()
    if (wahl === 'rechnungsdatum') return rechnung.datum
    if (wahl === 'leistungsdatum' && leistungsdatum) return leistungsdatum
    return heuteIso()
  })
  const [zahlungsart, setZahlungsart] = useState<'Bar' | 'Karte' | 'PayPal' | 'Bank' | 'Privat'>(() => letzteZahlungsart())
  const [zahlungKontoId, setZahlungKontoId] = useState<number | null>(null)  // Issue #670
  const [beschreibung, setBeschreibung] = useState('')
  const [fehler, setFehler] = useState<string | null>(null)

  // Skonto
  const skontoFrist: string | null = (rechnung.skonto_prozent != null && rechnung.skonto_tage != null)
    ? (() => {
        const d = new Date(rechnung.datum)
        d.setDate(d.getDate() + rechnung.skonto_tage!)
        return d.toISOString().slice(0, 10)
      })()
    : null
  const skontoVerfuegbar = !istGutschrift && skontoFrist !== null && datum <= skontoFrist
  const berechneterSkontoBetrag = skontoVerfuegbar
    ? Math.round(parseFloat(rechnung.brutto_gesamt) * rechnung.skonto_prozent! / 100 * 100) / 100
    : 0
  const [skontoAktiv, setSkontoAktiv] = useState(false)

  // Eingangsrechnung: Kategorie bei Zahlung (Schritt 6+7)
  // rechnung.kategorie_id ist nach erster Teilzahlung gesetzt → Vorausfüllung (Schritt 7)
  const alleKategorienGesetzt = rechnung.positionen.every(p => p.kategorie_id != null)
  const irgendwelcheKategorienGesetzt = rechnung.positionen.some(p => p.kategorie_id != null)
  const [kategorieId, setKategorieId] = useState<string>(() => {
    // Issue #724: Kategorie der Position vor der (im Formular nicht sichtbaren) Hauptkategorie
    if (rechnung.positionen.length === 1 && rechnung.positionen[0].kategorie_id != null)
      return String(rechnung.positionen[0].kategorie_id)
    if (rechnung.kategorie_id) return String(rechnung.kategorie_id)
    return ''
  })
  const [showNeuKategorie, setShowNeuKategorie] = useState(false)
  const [splitModus, setSplitModus] = useState(
    rechnung.positionen.length > 1 && irgendwelcheKategorienGesetzt
  )
  const [splitZeilen, setSplitZeilen] = useState<SplitZeile[]>(() =>
    rechnung.positionen.map((pos) => ({
      beschreibung: pos.beschreibung,
      // pos.brutto ist seit Issue #332 bereits die Positionssumme - nicht nochmal × Menge
      betrag: parseFloat(pos.brutto).toFixed(2).replace('.', ','),
      kategorie_id: String(pos.kategorie_id ?? ''),
      position_id: pos.id,
    }))
  )

  const { data: kategorien } = useQuery({ queryKey: ['kategorien', 'aktiv'], queryFn: () => getKategorien(true) })
  const { data: kassenstandData } = useQuery({ queryKey: ['kassenstand'], queryFn: getKassenstand })
  const kassenstand = parseFloat(kassenstandData?.kassenstand ?? '0')
  // Eingangs-Gutschrift per Bar ist ein Kassenzufluss (keine Ausgabe) - keine Kassenstand-Prüfung
  const istBarAusgabe = rechnung.typ === 'eingang' && !istGutschrift && zahlungsart === 'Bar'
  const aufwandKat = (kategorien ?? []).filter((k) => k.kontenart === 'Aufwand')
  const anlageKat  = (kategorien ?? []).filter((k) => k.kontenart === 'Anlage')

  const mutation = useMutation({
    mutationFn: (data: BarZahlungCreate) => barZahlungErstellen(rechnung.id, data),
    onSuccess: (result) => {
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      qc.invalidateQueries({ queryKey: ['journal'] })
      qc.invalidateQueries({ queryKey: ['auftraege'] })
      qc.invalidateQueries({ queryKey: ['vorlage-rechnungen'] })
      qc.invalidateQueries({ queryKey: ['zm-pruefen'] })
      onSuccess(result)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const betragDecimal = parseFloat(betrag.replace(',', '.'))
  const kassenstandUeberschritten = istBarAusgabe && !isNaN(betragDecimal) && betragDecimal > kassenstand
  // Überzahlung: bei Ausgangsrechnungen kappt das Backend die Journalbuchung auf den
  // Restbetrag und erfasst den Überschuss zuerst gegen offene Mahngebühr/Verzugszinsen,
  // den Rest als Kundenguthaben - ohne Hinweis war dieser Unterschied für Nutzerinnen
  // unsichtbar (Differenzbetrag fehlte scheinbar im Journal).
  const ueberzahlung = rechnung.typ === 'ausgang' && !istGutschrift && !skontoAktiv && !isNaN(betragDecimal)
    ? betragDecimal - restbetrag
    : 0
  const ueberzahlungMg = Math.min(Math.max(ueberzahlung, 0), offeneMahngebuehr)
  const ueberzahlungGuthaben = Math.max(ueberzahlung - ueberzahlungMg, 0)
  const artLabel = rechnung.typ === 'ausgang'
    ? (istGutschrift ? 'Einnahme (Minderung)' : 'Einnahme')
    : (istGutschrift ? 'Ausgabe (Minderung)' : 'Ausgabe')
  const splitSumme = splitZeilen.reduce((s, z) => s + (parseFloat(z.betrag.replace(',', '.')) || 0), 0)
  const splitSummeOK = !isNaN(betragDecimal) && Math.abs(splitSumme - betragDecimal) < 0.005

  // Issue #622: Teilzahlung einer Ausgangsrechnung mit mehreren Gruppen (USt-Sätze bzw. Kategorie
  // je Position) selbst aufteilen - Vorschlag und Grenzen kommen vom Backend (dieselbe Rechnung
  // wie beim Buchen). Bei Überzahlung zählt nur der Restbetrag, der Rest wird Guthaben.
  const aufteilbar = rechnung.typ === 'ausgang' && !istGutschrift && !nurMahngebuehr && restbetrag > 0
  const aufteilungBetrag = !isNaN(betragDecimal) && betragDecimal > 0 ? Math.min(betragDecimal, restbetrag) : 0
  const { data: zahlungsGruppen } = useQuery({
    queryKey: ['zahlung-aufteilung', rechnung.id, aufteilungBetrag.toFixed(2)],
    queryFn: () => getZahlungAufteilung(rechnung.id, aufteilungBetrag.toFixed(2)),
    enabled: aufteilbar && aufteilungBetrag > 0,
    placeholderData: (vorher) => vorher,
  })
  const [aufteilungAktiv, setAufteilungAktiv] = useState(false)
  const [aufteilungWerte, setAufteilungWerte] = useState<Record<string, string>>({})
  const zeigeAufteilung = aufteilbar && (zahlungsGruppen?.length ?? 0) > 1
  const aufteilungSumme = Object.values(aufteilungWerte).reduce((s, v) => s + (parseFloat(v.replace(',', '.')) || 0), 0)
  const aufteilungSummeOK = Math.abs(aufteilungSumme - aufteilungBetrag) < 0.005

  function vorschlagUebernehmen() {
    setAufteilungWerte(Object.fromEntries(
      (zahlungsGruppen ?? []).map((g) => [g.schluessel, parseFloat(g.vorschlag).toFixed(2).replace('.', ',')]),
    ))
  }

  function updateSplitZeile(i: number, field: keyof SplitZeile, val: string) {
    setSplitZeilen((prev) => prev.map((z, idx) => idx === i ? { ...z, [field]: val } : z))
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (isNaN(betragDecimal) || betragDecimal <= 0) {
      setFehler('Bitte einen gültigen Betrag eingeben.')
      return
    }
    // Gutschrift: Frontend schickt positiven Betrag, Backend negiert intern

    if (datum > new Date().toISOString().slice(0, 10)) {
      setFehler('Das Zahlungsdatum darf nicht in der Zukunft liegen.')
      return
    }

    const payload: BarZahlungCreate = {
      betrag: betragDecimal.toFixed(2),
      datum,
      zahlungsart,
      ...(zahlungKontoId ? { konto_id: zahlungKontoId } : {}),
      beschreibung: beschreibung || undefined,
      ...(skontoAktiv && berechneterSkontoBetrag > 0 ? { skonto_betrag: berechneterSkontoBetrag.toFixed(2) } : {}),
    }

    if (zeigeAufteilung && aufteilungAktiv) {
      if (!aufteilungSummeOK) {
        setFehler(`Die Aufteilung (${formatEuro(aufteilungSumme)}) ergibt nicht den Zahlungsbetrag (${formatEuro(aufteilungBetrag)}).`)
        return
      }
      const zuViel = (zahlungsGruppen ?? []).find(
        (g) => (parseFloat((aufteilungWerte[g.schluessel] ?? '0').replace(',', '.')) || 0) > parseFloat(g.offen) + 0.005,
      )
      if (zuViel) {
        setFehler(`${zuViel.bezeichnung}: Es sind nur noch ${formatEuro(zuViel.offen)} offen.`)
        return
      }
      payload.aufteilung = (zahlungsGruppen ?? []).map((g) => ({
        schluessel: g.schluessel,
        betrag: (parseFloat((aufteilungWerte[g.schluessel] ?? '0').replace(',', '.')) || 0).toFixed(2),
      }))
    }

    if (rechnung.typ === 'eingang') {
      if (splitModus) {
        if (!splitSummeOK) {
          setFehler(`Split-Summe (${splitSumme.toFixed(2)} €) stimmt nicht mit Zahlungsbetrag (${betragDecimal.toFixed(2)} €) überein.`)
          return
        }
        const ohneKategorie = splitZeilen.map((z, i) => (!z.kategorie_id ? rechnung.positionen[i]?.beschreibung || `Position ${i + 1}` : null)).filter(Boolean)
        if (ohneKategorie.length > 0) {
          setFehler(`Fehlende Kategorie bei: ${ohneKategorie.join(', ')}`)
          return
        }
        payload.split = splitZeilen.map((z): ZahlungSplitPosition => ({
          kategorie_id: parseInt(z.kategorie_id),
          betrag: parseFloat(z.betrag.replace(',', '.')).toFixed(2),
          beschreibung: z.beschreibung,
          position_id: z.position_id,
        }))
      } else {
        if (!kategorieId) {
          setFehler('Bitte eine Kategorie wählen.')
          return
        }
        payload.kategorie_id = parseInt(kategorieId)
      }
    }

    merkeZahlungsart(zahlungsart)
    mutation.mutate(payload)
  }

  return (
    <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4">
      <div className="bg-white dark:bg-slate-800 rounded-2xl shadow-2xl w-full max-w-md">
        <div className="px-6 py-4 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between">
          <h3 className="font-semibold text-slate-800 dark:text-slate-100">
            {istGutschrift ? 'Rückerstattung buchen'
              : nurMahngebuehr ? 'Mahngebühr/Verzugszinsen nachbuchen'
              : rechnung.typ === 'ausgang' ? 'Zahlung kassieren' : 'Zahlung buchen'}
          </h3>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:text-slate-500 dark:hover:text-slate-300 text-xl">×</button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          {/* Rechnungsinfo */}
          <div className="bg-slate-50 dark:bg-slate-900 rounded-xl p-3 text-sm space-y-1">
            <div className="flex justify-between">
              <span className="text-slate-500 dark:text-slate-400">Rechnung</span>
              <span className="font-medium dark:text-slate-200">{rechnung.rechnungsnummer}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-500 dark:text-slate-400">Gesamt</span>
              <span className="font-medium dark:text-slate-200">{formatEuro(rechnung.brutto_gesamt)}</span>
            </div>
            {parseFloat(rechnung.bezahlt_betrag) > 0 && (
              <div className="flex justify-between text-green-700 dark:text-green-400">
                <span>Bereits bezahlt</span>
                <span>{formatEuro(rechnung.bezahlt_betrag)}</span>
              </div>
            )}
            <div className="flex justify-between font-semibold border-t border-slate-200 dark:border-slate-700 pt-1 mt-1">
              <span className="text-slate-600 dark:text-slate-300">Restbetrag</span>
              <span className="dark:text-slate-100">{formatEuro(restbetrag)}</span>
            </div>
            {nurMahngebuehr && (
              <div className="flex justify-between text-amber-700 dark:text-amber-400 pt-1">
                <span>Offene Mahngebühr/Zinsen</span>
                <span>{formatEuro(offeneMahngebuehr)}</span>
              </div>
            )}
          </div>

          {nurMahngebuehr && (
            <p className="text-xs text-amber-700 dark:text-amber-400 -mt-2">
              Die Rechnung selbst ist beglichen – dieser Betrag wird ausschließlich gegen die
              offene Mahngebühr/Verzugszinsen verrechnet.
            </p>
          )}

          {/* Betrag */}
          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Betrag (€)</label>
            <input
              type="text"
              value={betrag}
              onChange={(e) => setBetrag(e.target.value)}
              className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
              placeholder="0,00"
            />
          </div>

          {/* Überzahlungs-Hinweis: Überschuss wird NICHT ignoriert, sondern als
              Mahngebühren-Verrechnung + Kundenguthaben erfasst (Journal bleibt auf den
              Restbetrag gekappt) - ohne diesen Hinweis wirkt der Differenzbetrag verloren. */}
          {ueberzahlung > 0.004 && (
            <div className="bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-xl p-3 text-sm -mt-1">
              <p className="text-amber-800 dark:text-amber-200 font-medium">
                {formatEuro(ueberzahlung)} über dem offenen Restbetrag
              </p>
              <p className="text-amber-700 dark:text-amber-300 mt-0.5">
                {ueberzahlungMg > 0.004 && (
                  <>{formatEuro(ueberzahlungMg)} werden gegen offene Mahngebühr/Verzugszinsen verrechnet. </>
                )}
                {ueberzahlungGuthaben > 0.004 && (
                  <>Der Rest ({formatEuro(ueberzahlungGuthaben)}) wird als <strong>Kundenguthaben</strong> für {rechnung.kunde_name ?? 'den Kunden'} erfasst – sichtbar im Dashboard und auf der Kundenseite, journalwirksam erst bei Verrechnung oder Rücküberweisung.</>
                )}
              </p>
            </div>
          )}

          {/* Issue #622: eigene Aufteilung auf USt-Sätze bzw. Kategorien */}
          {zeigeAufteilung && (
            <div className="space-y-2">
              <button
                type="button"
                onClick={() => {
                  if (!aufteilungAktiv) vorschlagUebernehmen()
                  setAufteilungAktiv((v) => !v)
                }}
                className="text-xs text-blue-600 dark:text-blue-400 hover:underline"
              >
                {aufteilungAktiv ? '← Automatisch aufteilen' : 'Aufteilung anpassen →'}
              </button>
              {aufteilungAktiv && (
                <div className="bg-slate-50 dark:bg-slate-900 rounded-xl p-3 text-sm space-y-2">
                  {(zahlungsGruppen ?? []).map((g) => (
                    <div key={g.schluessel} className="flex items-center gap-2">
                      <label htmlFor={`aufteilung-${g.schluessel}`} className="flex-1 min-w-0">
                        <span className="block truncate dark:text-slate-200">{g.bezeichnung}</span>
                        <span className="block text-xs text-slate-500 dark:text-slate-400">offen {formatEuro(g.offen)}</span>
                      </label>
                      <input
                        id={`aufteilung-${g.schluessel}`}
                        type="text"
                        inputMode="decimal"
                        value={aufteilungWerte[g.schluessel] ?? ''}
                        onChange={(e) => setAufteilungWerte((w) => ({ ...w, [g.schluessel]: e.target.value }))}
                        className="w-28 border border-slate-300 dark:border-slate-600 rounded-lg px-2 py-1 text-sm text-right focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                      />
                    </div>
                  ))}
                  <div className={`flex justify-between text-xs pt-1 border-t border-slate-200 dark:border-slate-700 ${aufteilungSummeOK ? 'text-slate-500 dark:text-slate-400' : 'text-red-600 dark:text-red-400'}`}>
                    <span>Summe {formatEuro(aufteilungSumme)} von {formatEuro(aufteilungBetrag)}</span>
                    <button type="button" onClick={vorschlagUebernehmen} className="text-blue-600 dark:text-blue-400 hover:underline">
                      Vorschlag übernehmen
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Skonto-Hinweis */}
          {skontoVerfuegbar && (
            <div className="bg-green-50 dark:bg-green-950 border border-green-200 dark:border-green-800 rounded-xl p-3 text-sm">
              <p className="text-green-800 dark:text-green-200 font-medium">
                {rechnung.skonto_prozent}% Skonto verfügbar (bis {skontoFrist!.split('-').reverse().join('.')})
              </p>
              <p className="text-green-700 dark:text-green-300 mt-0.5">
                Netto: <strong>{formatEuro(parseFloat(rechnung.brutto_gesamt) - berechneterSkontoBetrag)}</strong>{' '}
                statt {formatEuro(parseFloat(rechnung.brutto_gesamt))} — Nachlass: {formatEuro(berechneterSkontoBetrag)}
              </p>
              <div className="flex gap-2 mt-2">
                <button
                  type="button"
                  onClick={() => {
                    setSkontoAktiv(true)
                    setBetrag((restbetrag - berechneterSkontoBetrag).toFixed(2).replace('.', ','))
                  }}
                  className={`flex-1 py-1.5 text-xs rounded-lg border transition-colors ${
                    skontoAktiv
                      ? 'bg-green-600 text-white border-green-600'
                      : 'bg-white dark:bg-slate-800 text-green-700 dark:text-green-300 border-green-300 dark:border-green-700 hover:bg-green-50 dark:hover:bg-green-900'
                  }`}
                >
                  Skonto anwenden
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setSkontoAktiv(false)
                    setBetrag(restbetrag.toFixed(2).replace('.', ','))
                  }}
                  className={`flex-1 py-1.5 text-xs rounded-lg border transition-colors ${
                    !skontoAktiv
                      ? 'bg-slate-600 text-white border-slate-600'
                      : 'bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-300 dark:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-700'
                  }`}
                >
                  Ohne Skonto
                </button>
              </div>
            </div>
          )}

          {/* Datum */}
          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Zahlungsdatum</label>
            <div className="flex gap-1.5 mb-1.5">
              <button type="button"
                onClick={() => { setDatum(heuteIso()); merkeZahlungsdatumWahl('heute') }}
                className="px-2.5 py-1 text-xs rounded-lg border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700 transition-colors">
                Heute
              </button>
              <button type="button"
                onClick={() => { setDatum(rechnung.datum); merkeZahlungsdatumWahl('rechnungsdatum') }}
                className="px-2.5 py-1 text-xs rounded-lg border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700 transition-colors">
                Rechnungsdatum
              </button>
              {leistungsdatum && (
                <button type="button"
                  onClick={() => { setDatum(leistungsdatum); merkeZahlungsdatumWahl('leistungsdatum') }}
                  className="px-2.5 py-1 text-xs rounded-lg border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700 transition-colors">
                  Leistungsdatum
                </button>
              )}
            </div>
            <DateInput
              value={datum}
              max={new Date().toISOString().slice(0, 10)}
              onChange={setDatum}
              className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
            />
          </div>

          {/* Zahlungsart */}
          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Zahlungsart</label>
            <div className="flex rounded-lg border border-slate-300 dark:border-slate-600 overflow-hidden text-sm">
              {((rechnung.typ === 'eingang' && !istGutschrift
                ? [['Bar', 'Bar'], ['Karte', 'Karte'], ['PayPal', 'PayPal'], ['Bank', 'Bank'], ['Privat', 'Privat bezahlt']]
                : [['Bar', 'Bar'], ['Karte', 'Karte'], ['PayPal', 'PayPal'], ['Bank', 'Bank']]
              ) as ['Bar' | 'Karte' | 'PayPal' | 'Bank' | 'Privat', string][]).map(([val, label]) => (
                <button
                  key={val}
                  type="button"
                  onClick={() => { setZahlungsart(val); setZahlungKontoId(null) }}
                  className={`flex-1 py-2 transition-colors ${
                    zahlungsart === val
                      ? 'bg-blue-600 text-white'
                      : 'bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          {/* Issue #670: Konto nur bei mehreren Konten derselben Art */}
          <ZahlungskontoAuswahl zahlungsart={zahlungsart} value={zahlungKontoId} onChange={setZahlungKontoId} id="zahlung-konto" />

          {/* Beschreibung (optional) */}
          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
              Beschreibung <span className="text-slate-400 dark:text-slate-500 font-normal">(optional)</span>
            </label>
            <input
              type="text"
              value={beschreibung}
              onChange={(e) => setBeschreibung(e.target.value)}
              placeholder={`Zahlung ${rechnung.rechnungsnummer ?? ''}`}
              className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 dark:placeholder-slate-400"
            />
          </div>

          {/* Kategorie / Split – nur Eingangsrechnungen */}
          {rechnung.typ === 'eingang' && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">
                  Kategorie *
                </label>
                {rechnung.positionen.length > 1 && (
                  <button
                    type="button"
                    onClick={() => setSplitModus((v) => !v)}
                    className="text-xs text-blue-600 dark:text-blue-400 hover:underline"
                  >
                    {splitModus ? '← Einfach buchen' : 'Splitbuchung →'}
                  </button>
                )}
              </div>
              {/* Alle Kategorien aus Positionen gesetzt: Warnung bei fehlendem Split */}
              {!splitModus && !alleKategorienGesetzt && irgendwelcheKategorienGesetzt && rechnung.positionen.length > 1 && (
                <div className="flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
                  <span className="shrink-0">⚠</span>
                  <span>Einzelne Positionen haben bereits eine Kategorie. Wechsle zu Splitbuchung um alle zu übernehmen.</span>
                </div>
              )}

              {splitModus ? (
                <div className="border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden">
                  <table className="w-full text-xs">
                    <thead className="bg-slate-50 dark:bg-slate-900">
                      <tr>
                        <th className="px-3 py-2 text-left font-medium text-slate-500 dark:text-slate-400">Position</th>
                        <th className="px-3 py-2 text-right font-medium text-slate-500 dark:text-slate-400 w-24">Betrag (€)</th>
                        <th className="px-3 py-2 text-left font-medium text-slate-500 dark:text-slate-400 w-36">Kategorie</th>
                      </tr>
                    </thead>
                    <tbody>
                      {splitZeilen.map((z, i) => (
                        <tr key={i} className={`border-t border-slate-100 dark:border-slate-700 ${!z.kategorie_id ? 'bg-amber-50 dark:bg-amber-950/50' : ''}`}>
                          <td className="px-3 py-1.5 text-slate-700 dark:text-slate-200">{z.beschreibung}</td>
                          <td className="px-2 py-1.5">
                            <input
                              type="text"
                              value={z.betrag}
                              onChange={(e) => updateSplitZeile(i, 'betrag', e.target.value)}
                              className="w-full border-0 outline-none bg-transparent text-right text-slate-700 dark:text-slate-200"
                            />
                          </td>
                          <td className="px-2 py-1.5">
                            <select
                              value={z.kategorie_id}
                              onChange={(e) => updateSplitZeile(i, 'kategorie_id', e.target.value)}
                              className="w-full border-0 outline-none bg-transparent text-xs text-slate-700 dark:text-slate-200"
                            >
                              <option value="">— wählen —</option>
                              <optgroup label="Betriebsausgaben">
                                {aufwandKat.map((k) => <option key={k.id} value={String(k.id)}>{katLabel(k, katModus)}</option>)}
                              </optgroup>
                              {anlageKat.length > 0 && (
                                <optgroup label="Investitionen">
                                  {anlageKat.map((k) => <option key={k.id} value={String(k.id)}>{katLabel(k, katModus)}</option>)}
                                </optgroup>
                              )}
                            </select>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                    <tfoot className="border-t border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900">
                      <tr>
                        <td className="px-3 py-1.5 text-xs font-medium text-slate-600 dark:text-slate-300">Summe</td>
                        <td className={`px-3 py-1.5 text-right text-xs font-semibold ${splitSummeOK ? 'text-green-600 dark:text-green-400' : 'text-red-600 dark:text-red-400'}`}>
                          {formatEuro(splitSumme)}
                        </td>
                        <td className="px-3 py-1.5 text-xs text-slate-400 dark:text-slate-500">
                          {splitSummeOK ? '✓ passt' : `≠ ${formatEuro(betragDecimal)}`}
                        </td>
                      </tr>
                    </tfoot>
                  </table>
                </div>
              ) : rechnung.positionen.length === 1 && alleKategorienGesetzt ? (
                <div className="flex items-center gap-2 bg-emerald-50 dark:bg-emerald-950 border border-emerald-200 dark:border-emerald-800 rounded-lg px-3 py-2 text-sm text-emerald-800 dark:text-emerald-300">
                  <span className="shrink-0">✓</span>
                  <span>
                    Aus Rechnung: <strong>{(kategorien ?? []).find(k => String(k.id) === kategorieId)?.name ?? '–'}</strong>
                  </span>
                </div>
              ) : (
                <div className="flex gap-1">
                  <select
                    value={kategorieId}
                    onChange={(e) => setKategorieId(e.target.value)}
                    className="flex-1 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                  >
                    <option value="">— Kategorie wählen —</option>
                    <optgroup label="Betriebsausgaben">
                      {aufwandKat.map((k) => <option key={k.id} value={String(k.id)}>{k.name}</option>)}
                    </optgroup>
                    {anlageKat.length > 0 && (
                      <optgroup label="Investitionen">
                        {anlageKat.map((k) => <option key={k.id} value={String(k.id)}>{k.name}</option>)}
                      </optgroup>
                    )}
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
              )}
              {showNeuKategorie && (
                <KategorieErstellenModal
                  kontenPflicht
                  onClose={() => setShowNeuKategorie(false)}
                  onSave={(neu) => { setShowNeuKategorie(false); setKategorieId(String(neu.id)) }}
                />
              )}
            </div>
          )}

          {/* Vorschau */}
          {!isNaN(betragDecimal) && betragDecimal > 0 && (
            <div className="bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-xl p-3 text-sm">
              <p className="text-blue-700 dark:text-blue-300 font-medium">Journalbuchung wird erstellt:</p>
              <p className="text-blue-600 dark:text-blue-400 mt-0.5">
                {artLabel} {formatEuro(betragDecimal)} via {zahlungsart}
              </p>
            </div>
          )}

          {kassenstandUeberschritten && (
            <div className="flex items-start gap-2 bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg px-3 py-2 text-xs text-red-800 dark:text-red-300">
              <span className="mt-0.5 shrink-0">⛔</span>
              <span>
                <strong>Kassenstand nicht ausreichend.</strong> Aktueller Kassenstand:{' '}
                {formatEuro(kassenstand)} – Ausgabe: {formatEuro(betragDecimal)}
              </span>
            </div>
          )}

          {fehler && (
            <p className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg px-3 py-2">
              {fehler}
            </p>
          )}

          <div className="flex gap-3 pt-1">
            <button
              type="button"
              onClick={onClose}
              className="flex-1 px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 dark:text-slate-300"
            >
              Abbrechen
            </button>
            <button
              type="submit"
              disabled={mutation.isPending || kassenstandUeberschritten}
              className="flex-1 px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50"
            >
              {mutation.isPending ? 'Wird gebucht…' : 'Bestätigen'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Rechnungs-Detail
// ---------------------------------------------------------------------------

// Importierte/extern erstellte Ausgangsrechnung: im Altsystem bereits verschickte Mahnstufe
// festhalten, damit die Zählung dort weitergeht (Migration 196). Nur bis zur ersten Mahnung in
// RechnungsFee änderbar.
function AltsystemMahnstufe({ rechnung }: { rechnung: Rechnung }) {
  const qc = useQueryClient()
  const { data: einst } = useQuery({
    queryKey: ['mahnwesen-einstellungen'],
    queryFn: getMahnwesenEinstellungen,
    staleTime: 1000 * 60 * 5,
  })
  const { data: mahnungen = [] } = useQuery({
    queryKey: ['rechnung-mahnungen', rechnung.id],
    queryFn: () => getRechnungMahnungen(rechnung.id),
    enabled: !!einst?.aktiv,
  })
  const [stufe, setStufe] = useState(String(rechnung.altsystem_mahnstufe ?? 0))
  const [datum, setDatum] = useState(rechnung.altsystem_gemahnt_am ?? '')
  const [fehler, setFehler] = useState<string | null>(null)
  const mut = useMutation({
    mutationFn: () => setzeAltsystemMahnstufe(rechnung.id, Number(stufe), Number(stufe) > 0 ? (datum || null) : null),
    onSuccess: () => {
      setFehler(null)
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      qc.invalidateQueries({ queryKey: ['mahnwesen-kunden'] })
      qc.invalidateQueries({ queryKey: ['mahnwesen-faellig'] })
    },
    onError: (e: Error) => setFehler(e.message),
  })
  if (!einst?.aktiv) return null
  const stufen = [...(einst.mahnstufen ?? [])].sort((a, b) => a.stufe - b.stufe)
  const bezeichnung = (n: number) => stufen.find((s) => s.stufe === n)?.bezeichnung ?? `Stufe ${n}`
  if (mahnungen.length > 0) {
    return rechnung.altsystem_mahnstufe ? (
      <p className="mt-2 text-xs">
        Im Altsystem bereits gemahnt: {bezeichnung(rechnung.altsystem_mahnstufe)}
        {rechnung.altsystem_gemahnt_am && <> am {formatDatum(rechnung.altsystem_gemahnt_am)}</>}
      </p>
    ) : null
  }
  const geaendert = stufe !== String(rechnung.altsystem_mahnstufe ?? 0) || datum !== (rechnung.altsystem_gemahnt_am ?? '')
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
      <label htmlFor="altsystem-stufe">Im Altsystem bereits gemahnt:</label>
      <select
        id="altsystem-stufe"
        value={stufe}
        onChange={(e) => setStufe(e.target.value)}
        className="border border-amber-300 dark:border-amber-700 rounded px-1.5 py-0.5 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100"
      >
        <option value="0">nein</option>
        {stufen.map((s) => <option key={s.id} value={s.stufe}>{s.bezeichnung}</option>)}
      </select>
      {stufe !== '0' && (
        <>
          <span>am</span>
          <DateInput
            value={datum}
            onChange={setDatum}
            className="border border-amber-300 dark:border-amber-700 rounded px-1.5 py-0.5 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100"
          />
        </>
      )}
      {geaendert && (
        <button
          type="button"
          onClick={() => mut.mutate()}
          disabled={mut.isPending || (stufe !== '0' && !datum)}
          className="rounded bg-amber-600 px-2 py-0.5 font-medium text-white hover:bg-amber-700 disabled:opacity-50"
        >
          Speichern
        </button>
      )}
      {fehler && <p role="alert" className="w-full text-red-600 dark:text-red-400">{fehler}</p>}
    </div>
  )
}

function RechnungMahnungenSection({ rechnung, navigate }: { rechnung: Rechnung; navigate: ReturnType<typeof useNavigate> }) {
  const { data: einst } = useQuery({
    queryKey: ['mahnwesen-einstellungen'],
    queryFn: getMahnwesenEinstellungen,
    staleTime: 1000 * 60 * 5,
  })
  const { data: mahnungen = [] } = useQuery({
    queryKey: ['rechnung-mahnungen', rechnung.id],
    queryFn: () => getRechnungMahnungen(rechnung.id),
    enabled: !!einst?.aktiv,
  })

  if (!einst?.aktiv) return null
  // Issue #419: eine verrechnete Abschlagsrechnung hat keinen eigenen offenen Anspruch mehr
  // (ihr Zahlungsstand ist in der Schlussrechnung abgebildet) - zeigt sonst trotz fehlender
  // Mahnungen fälschlich einen aktiven "Zum Mahnwesen"-Link.
  const istOffen = (rechnung.zahlungsstatus === 'offen' || rechnung.zahlungsstatus === 'teilweise')
    && !rechnung.verrechnet_in_rechnung_id
  if (mahnungen.length === 0 && !istOffen) return null

  return (
    <div>
      <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-2">Mahnstatus</p>
      <div className="space-y-1.5">
        {mahnungen.map((m) => {
          const gebuehrOffen = m.status === 'versendet' && !m.uebertragen_in_mahnung_id
            ? parseFloat(m.mahngebuehr) + parseFloat(m.verzugszinsen) - parseFloat(m.mahngebuehr_bezahlt) - parseFloat(m.verzugszinsen_bezahlt)
            : 0
          return (
            <div key={m.id} className="flex items-center justify-between text-sm rounded-lg px-3 py-2 bg-slate-50 dark:bg-slate-900">
              <div>
                <span className="font-mono text-xs text-slate-400 dark:text-slate-500 mr-2">{m.mahnnummer ?? '–'}</span>
                <span className="text-slate-600 dark:text-slate-300">{m.bezeichnung ?? ''}</span>
                <span className="ml-1.5 text-xs text-slate-400 dark:text-slate-500">{formatDatum(m.erstellt_am)}</span>
                {gebuehrOffen > 0.004 && (
                  <span className="ml-1.5 text-xs text-amber-600 dark:text-amber-400">
                    · {formatEuro(gebuehrOffen)} Gebühr/Zinsen offen
                  </span>
                )}
              </div>
              <span className="text-xs px-1.5 py-0.5 rounded-full bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-300 shrink-0">
                {m.status === 'entwurf' ? 'Entwurf' : m.status === 'versendet' ? 'Versendet' : m.status}
              </span>
            </div>
          )
        })}
        <button
          type="button"
          onClick={() => navigate('/mahnwesen')}
          className="w-full text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline text-left px-3 py-1.5"
        >
          → Zum Mahnwesen{mahnungen.length === 0 ? ' (Mahnung erstellen)' : ''}
        </button>
      </div>
    </div>
  )
}

// Migration 221: Die E-Rechnung mit Kategorie AE braucht die USt-IdNr. des Kunden (BR-AE-02).
// Die Rechnung selbst ist ohne sie gültig (§ 14a Abs. 5 UStG), daher nur Warnung, keine Sperre.
function rcInlandErechnungOhneUstIdnr(
  istRcInland: boolean | undefined,
  kunde: { zugferd_aktiv?: boolean; ust_idnr?: string | null } | undefined,
): boolean {
  return !!istRcInland && !!kunde?.zugferd_aktiv && !kunde.ust_idnr?.trim()
}
const RC_INLAND_USTIDNR_WARNUNG =
  'Für die E-Rechnung fehlt die USt-IdNr. des Kunden. Die Rechnung ist gültig, die E-Rechnung kann bei der Prüfung abgelehnt werden.\n\nTrotzdem jetzt finalisieren?'

function RechnungDetail({
  rechnung,
  onClose,
  onEdit,
  onDelete,
  onGutschriftCreated,
  onErsatzrechnungCreated,
  onRechnungAusLs,
  onSelectId,
  onLieferscheinAusRechnung,
  onFinalisiert,
  onZahlungErfasst,
}: {
  rechnung: Rechnung
  onClose: () => void
  onEdit: () => void
  onDelete: () => void
  onGutschriftCreated?: (gs: Rechnung) => void
  onErsatzrechnungCreated?: (er: Rechnung) => void
  onRechnungAusLs?: (id: number) => void
  onSelectId?: (id: number, isLieferschein?: boolean, filterRechnungId?: number) => void
  onLieferscheinAusRechnung?: (id: number) => void
  onFinalisiert?: (r: Rechnung) => void
  onZahlungErfasst?: (r: Rechnung) => void
}) {
  const navigate = useNavigate()
  const { data: kundenListe } = useQuery({ queryKey: ['kunden'], queryFn: getKunden, enabled: !!rechnung.ist_rc_inland })
  const [zahlungsDialog, setZahlungsDialog] = useState(false)
  const [zeigStornoEingabe, setZeigStornoEingabe] = useState(false)
  const [stornoGrund, setStornoGrund] = useState<string | null>(null)
  const [stornoSonstiges, setStornoSonstiges] = useState('')
  const [zeigForderungsausfall, setZeigForderungsausfall] = useState(false)
  const [zeigMailEingabe, setZeigMailEingabe] = useState(false)
  // Issue #682: erneuter Versand als Kopie (Standard) oder als unverändertes Original
  const [zeigVersandWahl, setZeigVersandWahl] = useState(false)
  const [alsKopieWahl, setAlsKopie] = useState<boolean | null>(null)  // null = Einstellung
  const kopieWaehlbar = !!rechnung.ausgegeben && !rechnung.ist_entwurf && !rechnung.storniert
    && !['Angebot', 'Auftrag', 'Proforma'].includes(rechnung.dokument_typ ?? '')
  const [mailAdresse, setMailAdresse] = useState('')
  const [zeigMailDialog, setZeigMailDialog] = useState(false)
  const [zeigSmtpHinweis, setZeigSmtpHinweis] = useState(false)
  const [zeigThunderbirdHinweis, setZeigThunderbirdHinweis] = useState(false)
  const [thunderbirdFehlerDetails, setThunderbirdFehlerDetails] = useState<{ programm: string; fehler: string }[]>([])
  const [thunderbirdLaeuft, setThunderbirdLaeuft] = useState(false)
  const [pdfLaeuft, setPdfLaeuft] = useState(false)
  const [pdfHinweis, setPdfHinweis] = useState(false)
  const [belegFehler, setBelegFehler] = useState<string | null>(null)
  const [fehler, setFehler] = useState<string | null>(null)
  const [korrigiereZahlungId, setKorrigiereZahlungId] = useState<number | null>(null)
  const [korrigiereDatum, setKorrigiereDatum] = useState('')
  const [korrigiereBetrag, setKorrigiereBetrag] = useState('')
  const [korrigiereZahlungsart, setKorrigiereZahlungsart] = useState('')  // Issue #576
  const [aufgeklappteGruppen, setAufgeklappteGruppen] = useState<Set<number>>(new Set())
  const qc = useQueryClient()

  const belegUploadMutation = useMutation({
    mutationFn: (datei: File) => uploadBeleg(rechnung.id, datei),
    onSuccess: () => {
      setBelegFehler(null)
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
    },
    onError: (e: Error) => setBelegFehler(e.message),
  })

  // Issue #575: wie beleg_festgeschrieben() im Backend
  const belegFestgeschrieben = !!rechnung.beleg && !rechnung.ist_entwurf
    && !['Angebot', 'Auftrag', 'Proforma'].includes(rechnung.dokument_typ ?? '')

  const belegDeleteMutation = useMutation({
    mutationFn: () => deleteBeleg(rechnung.id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['rechnungen'] }),
    onError: (e: Error) => setBelegFehler(e.message),
  })

  const [zugferdAnhangFehler, setZugferdAnhangFehler] = useState<string | null>(null)

  const korrigiereZahlungMutation = useMutation({
    mutationFn: () => korrigiereZahlung(
      rechnung.id, korrigiereZahlungId!, korrigiereDatum, korrigiereBetrag || undefined,
      (korrigiereZahlungsart || undefined) as 'Bar' | 'Karte' | 'Bank' | 'PayPal' | 'Privat' | undefined,
    ),
    onSuccess: (r) => {
      setKorrigiereZahlungId(null)
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      onZahlungErfasst?.(r)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  async function _openBeleg() {
    const url = await getBelegUrl(rechnung.id)
    await openUrl(url)
  }
  async function _openBelegPdfa() {
    const url = await getBelegPdfaUrl(rechnung.id)
    await openUrl(url)
  }
  // Issue #598: E-Rechnung lesbar anzeigen (eigene Rechnung bzw. XML-Beleg)
  async function _openEInvoiceAnsicht(pfad: string) {
    await openUrl(await getEInvoiceAnsichtUrl(pfad))
  }
  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 10 })
  // Issue #682: Einstellung „Erneute Ausgabe als KOPIE kennzeichnen“ (Standard an)
  const kopienKennzeichnen = unternehmen?.kopien_kennzeichnen ?? true
  const alsKopie = alsKopieWahl ?? kopienKennzeichnen
  // Wird erneut als Kopie ausgegeben (Beschriftung der Knöpfe, Verlauf)
  const erneutAlsKopie = !!rechnung.ausgegeben && kopienKennzeichnen
  // Issue #669: „ZUGFeRD ✓“ nur, wenn die PDF die XML wirklich enthält (sonst Grund anzeigen)
  const zugferdErwartet = rechnung.typ === 'ausgang' && !!rechnung.kunde_zugferd_aktiv && !rechnung.ist_entwurf && !rechnung.kunde_oeffentlich
  const { data: zugferdStatus } = useQuery({
    queryKey: ['zugferd-status', rechnung.id, rechnung.ausgegeben_am, unternehmen],
    queryFn: () => getZugferdStatus(rechnung.id),
    enabled: zugferdErwartet,
  })
  // Kategorien für den Kategorie-Tooltip an den Positionen - bewusst alle (nicht nur aktive),
  // damit auch deaktivierte Kategorien alter Rechnungen noch ihren Namen zeigen
  const { data: kategorien } = useQuery({ queryKey: ['kategorien'], queryFn: () => getKategorien() })

  // Datenübernahme: „extern erstellt" nachträglich umschalten - nur solange RechnungsFee noch nichts
  // gedruckt/versendet hat (Backend prüft zusätzlich das gespeicherte Original-PDF)
  const externUmschaltbar = rechnung.typ === 'ausgang'
    && (rechnung.dokument_typ ?? 'Rechnung') === 'Rechnung'
    && !!unternehmen?.datenmigration_aktiv
    && (!rechnung.import_quelle || rechnung.import_quelle === 'extern')
    && !rechnung.storniert && !rechnung.ausgegeben && !rechnung.ausgegeben_am
  const [externFehler, setExternFehler] = useState<string | null>(null)
  const externMutation = useMutation({
    mutationFn: (wert: boolean) => setzeRechnungExternErstellt(rechnung.id, wert),
    onSuccess: () => {
      setExternFehler(null)
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
    },
    onError: (e: Error) => setExternFehler(e.message),
  })

  const zeigZugferdAnhaenge = rechnung.typ === 'ausgang' && rechnung.ist_entwurf && !!unternehmen?.zugferd_anhaenge_aktiv
  const { data: zugferdAnhaenge = [] } = useQuery({
    queryKey: ['zugferd-anhaenge', rechnung.id],
    queryFn: () => getZugferdAnhaenge(rechnung.id),
    enabled: zeigZugferdAnhaenge,
  })
  const zugferdAnhangUploadMutation = useMutation({
    mutationFn: (datei: File) => uploadZugferdAnhang(rechnung.id, datei, datei.name),
    onSuccess: () => {
      setZugferdAnhangFehler(null)
      qc.invalidateQueries({ queryKey: ['zugferd-anhaenge', rechnung.id] })
    },
    onError: (e: Error) => setZugferdAnhangFehler(e.message),
  })
  const zugferdAnhangDeleteMutation = useMutation({
    mutationFn: (anhangId: number) => deleteZugferdAnhang(rechnung.id, anhangId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['zugferd-anhaenge', rechnung.id] }),
    onError: (e: Error) => setZugferdAnhangFehler(e.message),
  })

  const restbetrag = parseFloat(rechnung.brutto_gesamt) - parseFloat(rechnung.bezahlt_betrag)
  const fortschritt = Math.abs(parseFloat(rechnung.brutto_gesamt)) > 0.004
    ? Math.min((Math.abs(parseFloat(rechnung.bezahlt_betrag)) / Math.abs(parseFloat(rechnung.brutto_gesamt))) * 100, 100)
    : 0

  // Rechnung kann bereits beglichen sein, aber aus einer Mahnung noch Gebühr/Zinsen offen haben -
  // dieselbe React-Query-Cache-Instanz wie RechnungMahnungenSection (gleicher Key), kein Extra-Request.
  const { data: rechnungMahnungenFuerZahlung = [] } = useQuery({
    queryKey: ['rechnung-mahnungen', rechnung.id],
    queryFn: () => getRechnungMahnungen(rechnung.id),
    enabled: rechnung.typ === 'ausgang',
  })
  const offeneMahngebuehr = rechnungMahnungenFuerZahlung
    .filter((m) => m.status === 'versendet' && !m.uebertragen_in_mahnung_id)
    .reduce((sum, m) =>
      sum + parseFloat(m.mahngebuehr) + parseFloat(m.verzugszinsen)
          - parseFloat(m.mahngebuehr_bezahlt) - parseFloat(m.verzugszinsen_bezahlt),
      0)

  const hatZahlungsoption = (Math.abs(restbetrag) > 0.004 || offeneMahngebuehr > 0.004)
    && !rechnung.storniert && !rechnung.ist_entwurf
    && rechnung.zahlungsstatus !== 'uneinbringlich'
    && rechnung.dokument_typ !== 'Lieferschein'
    // Issue #419: eine bereits in einer Schlussrechnung verrechnete Abschlagsrechnung nicht
    // mehr separat kassierbar - eine weitere Zahlung würde im Abzug der Schlussrechnung nicht
    // mehr berücksichtigt (vom Backend ebenfalls mit 409 abgelehnt).
    && !rechnung.verrechnet_in_rechnung_id

  const { data: kundenguthaben } = useQuery({
    queryKey: ['kundenguthaben', rechnung.kunde_id],
    queryFn: () => getKundenguthaben(rechnung.kunde_id!),
    enabled: rechnung.typ === 'ausgang' && !!rechnung.kunde_id && hatZahlungsoption,
    staleTime: 1000 * 60,
  })
  const { data: lieferantenguthaben } = useQuery({
    queryKey: ['lieferantenguthaben', rechnung.lieferant_id],
    queryFn: () => getLieferantenguthaben(rechnung.lieferant_id!),
    enabled: rechnung.typ === 'eingang' && !!rechnung.lieferant_id && hatZahlungsoption,
    staleTime: 1000 * 60,
  })
  const verrechneMut = useMutation({
    mutationFn: (forderungId: number) => forderungVerrechnen(forderungId, rechnung.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      qc.invalidateQueries({ queryKey: ['kundenguthaben', rechnung.kunde_id] })
      qc.invalidateQueries({ queryKey: ['lieferantenguthaben', rechnung.lieferant_id] })
      qc.invalidateQueries({ queryKey: ['forderungen'] })
    },
  })

  // Gutschrift mit offener Rechnung desselben Partners verrechnen (Issue #366)
  const istGutschriftMitZahlungsoption = rechnung.dokument_typ === 'Gutschrift' && hatZahlungsoption
  const { data: offeneZielRechnungen } = useQuery({
    queryKey: ['offene-zielrechnungen-fuer-gutschrift', rechnung.typ, rechnung.kunde_id, rechnung.lieferant_id],
    queryFn: () => getRechnungen({
      typ: rechnung.typ,
      dokument_typ: 'Rechnung',
      zahlungsstatus: ['offen', 'teilweise'],
      ...(rechnung.typ === 'ausgang' ? { kunde_id: rechnung.kunde_id! } : { lieferant_id: rechnung.lieferant_id! }),
    }),
    enabled: istGutschriftMitZahlungsoption
      && !!(rechnung.typ === 'ausgang' ? rechnung.kunde_id : rechnung.lieferant_id),
    staleTime: 1000 * 60,
  })
  const gutschriftVerrechnenMut = useMutation({
    mutationFn: (zielRechnungId: number) => gutschriftVerrechnen(rechnung.id, zielRechnungId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      qc.invalidateQueries({ queryKey: ['offene-zielrechnungen-fuer-gutschrift'] })
    },
  })

  const partnerEmail = rechnung.typ === 'ausgang'
    ? rechnung.kunde_email
    : rechnung.lieferant_email
  const partnerCc = rechnung.typ === 'ausgang' ? rechnung.kunde_email_cc : null  // Issue #720

  const STORNO_GRUENDE = ['Doppelt ausgestellt', 'Falsche Adresse', 'Kundenwiderspruch', 'Sonstiges…']

  const stornoMutation = useMutation({
    mutationFn: (grund: string) => stornoRechnung(rechnung.id, grund),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      qc.invalidateQueries({ queryKey: ['vorlage-rechnungen'] })
      setZeigStornoEingabe(false)
      setStornoGrund(null)
      setStornoSonstiges('')
    },
  })

  function handleStornoSubmit() {
    const grund = stornoGrund === 'Sonstiges…' ? stornoSonstiges.trim() : stornoGrund
    if (!grund) return
    stornoMutation.mutate(grund)
  }

  const [frageDatum, datumDialog] = useRechnungsdatumFrage()
  const [warnungNullbetrag, nullbetragDialog] = useNullbetragWarnung()
  const finalisiereMutation = useMutation({
    mutationFn: (datumHeute: boolean) => finalisiereRechnung(rechnung.id, datumHeute),
    onSuccess: (updated) => {
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      qc.invalidateQueries({ queryKey: ['auftraege'] })
      qc.invalidateQueries({ queryKey: ['vorlage-rechnungen'] })
      onFinalisiert?.(updated)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const gutschriftMutation = useMutation({
    mutationFn: () => createGutschrift(rechnung.id),
    onSuccess: (gs) => {
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      onGutschriftCreated?.(gs)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const ersatzrechnungMutation = useMutation({
    mutationFn: () => ersatzrechnungErstellen(rechnung.id),
    onSuccess: (er) => {
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      onErsatzrechnungCreated?.(er)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  // Issue #560: neue Rechnung nach dem Muster dieser – öffnet den Entwurf direkt zum Bearbeiten
  const [zeigDuplizieren, setZeigDuplizieren] = useState(false)
  const duplizierenMutation = useMutation({
    mutationFn: (mitPositionen: boolean) => rechnungDuplizieren(rechnung.id, mitPositionen),
    onSuccess: (neu) => {
      setZeigDuplizieren(false)
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      onErsatzrechnungCreated?.(neu)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const forderungsausfallMutation = useMutation({
    mutationFn: () => forderungsausbuchenRechnung(rechnung.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      qc.invalidateQueries({ queryKey: ['vorlage-rechnungen'] })
      setZeigForderungsausfall(false)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  /** Öffnet eine PDF-URL direkt (kein Blob-Umweg) - ein separates natives Tauri-Fenster
   *  lädt echte URLs eigenständig, kann aber eine im Hauptfenster erzeugte blob:-URL nicht
   *  auflösen (Issue #371, zeigte insb. unter WebKitGTK/Linux eine weiße Seite). */
  function _zeigePdf(url: string, titel: string) {
    if (isTauri()) {
      openInPdfWindow(url, titel)
    } else {
      window.open(url, '_blank')
    }
  }

  async function handleDrucken() {
    const base = await getApiBase()
    const url = dokumentPdfUrl(base, rechnung)
    if (!rechnung.ist_entwurf) void meldeVerlauf(rechnung.id, { art: 'gedruckt', kanal: 'druck', kopie: erneutAlsKopie })
    // Archivierung passiert serverseitig beim Laden der URL, unabhängig vom Aufrufer -
    // kurze Verzögerung damit die Liste den neuen "ausgegeben"-Status zuverlässig zeigt.
    setTimeout(() => qc.invalidateQueries({ queryKey: ['rechnungen'] }), 1500)
    if (isTauri()) {
      openInPdfWindow(url, 'Rechnung drucken')
    } else {
      const win = window.open(url, '_blank')
      if (win) win.addEventListener('load', () => win.print())
    }
  }

  async function handlePdfOeffnen() {
    const base = await getApiBase()
    if (!rechnung.ist_entwurf) void meldeVerlauf(rechnung.id, { art: 'pdf', kanal: 'druck', kopie: erneutAlsKopie })
    setTimeout(() => qc.invalidateQueries({ queryKey: ['rechnungen'] }), 1500)
    _zeigePdf(dokumentPdfUrl(base, rechnung), 'Rechnung')
  }

  /** stornorechnung=true: die Stornorechnung statt des Originals ansehen (Issue #595) */
  async function handleAnsehen(stornorechnung = false) {
    const base = await getApiBase()
    if (isTauri()) {
      openInPdfWindow(
        `${base}/rechnungen/${rechnung.id}/pdf-ansehen${stornorechnung ? '?stornorechnung=true' : ''}`,
        (stornorechnung ? rechnung.storno_rechnungsnummer : null) ?? rechnung.rechnungsnummer ?? 'Dokument',
      )
    } else {
      window.open(dokumentPdfUrl(base, rechnung, `?nur_ansehen=true${stornorechnung ? '&stornorechnung=true' : ''}`), '_blank')
    }
  }

  /** Betreff/Text aus der hinterlegten Vorlage bzw. Fallback berechnen - von mailto- und
   *  Thunderbird-Versand gleichermaßen genutzt. */
  function berechneBetreffUndText(): { subjectText: string; bodyText: string } {
    const datumDe = rechnung.datum.split('-').reverse().join('.')
    const faelligDe = rechnung.faellig_am ? rechnung.faellig_am.split('-').reverse().join('.') : '—'
    const kundeName = rechnung.kunde_name ?? rechnung.lieferant_name ?? rechnung.partner_freitext ?? ''
    const firmenname = unternehmen?.firmenname ?? 'RechnungsFee'

    function ersetze(vorlage: string): string {
      return vorlage
        .replace(/\{rechnungsnummer\}/g, rechnung.rechnungsnummer ?? '—')
        .replace(/\{datum\}/g, datumDe)
        .replace(/\{betrag\}/g, formatEuro(rechnung.brutto_gesamt))
        .replace(/\{faellig_am\}/g, faelligDe)
        .replace(/\{kunde\}/g, kundeName)
        .replace(/\{firmenname\}/g, firmenname)
    }

    // Issue #570: Lieferschein hat keinen Betrag und keine eigenen Mailvorlagen - nicht die
    // Rechnungsvorlage verwenden
    const istLieferschein = rechnung.dokument_typ === 'Lieferschein'
    let betreffVorlage = istLieferschein
      ? 'Lieferschein {rechnungsnummer}'
      : unternehmen?.mail_betreff_vorlage ?? 'Rechnung {rechnungsnummer}'

    const standardText = istLieferschein
      ? `Anbei der Lieferschein vom ${datumDe}.\n\nLieferschein-Nr.: ${rechnung.rechnungsnummer ?? '—'}\n\nBitte die beigefügte PDF-Datei als Anhang einfügen.`
      : `Anbei die Rechnung vom ${datumDe}.\n\nRechnungsnr.: ${rechnung.rechnungsnummer ?? '—'}\nBetrag: ${formatEuro(rechnung.brutto_gesamt)}\n\nBitte die beigefügte PDF-Datei als Anhang einfügen.`
    let textVorlage = istLieferschein ? standardText : unternehmen?.mail_text_vorlage ?? standardText
    if (rechnung.dokument_typ === 'Abschlagsrechnung') {
      // Issue #609: eigene Vorlage, sonst die der Rechnung
      ;({ betreff: betreffVorlage, text: textVorlage } =
        abschlagMailVorlage(unternehmen, { betreff: betreffVorlage, text: textVorlage }))
    }
    const subjectText = ersetze(betreffVorlage)
    let bodyText = ersetze(textVorlage)
    if (unternehmen?.mail_signatur) {
      bodyText += `\n\n${signaturAlsText(unternehmen.mail_signatur)}`
    }
    return { subjectText, bodyText }
  }

  async function handleMail(wahlGetroffen = false) {
    const istXRechnung = rechnung.typ === 'ausgang' && !!rechnung.kunde_oeffentlich && !rechnung.ist_entwurf
      && !rechnung.storniert && (rechnung.dokument_typ === 'Rechnung' || rechnung.dokument_typ === 'Abschlagsrechnung')
    // Issue #682: Kopie oder Original - beim SMTP-Weg fragt der Mail-Dialog selbst
    const ohneMailDialog = !!unternehmen?.thunderbird_aktiv || !unternehmen?.smtp_aktiv
    // Ohne Kopie-Kennzeichnung (Einstellung) keine Rückfrage - es geht immer das Original raus
    if (ohneMailDialog && kopieWaehlbar && kopienKennzeichnen && !wahlGetroffen) { setZeigVersandWahl(true); return }
    const original = kopieWaehlbar && !alsKopie
    const versandAlsKopie = kopieWaehlbar ? alsKopie : rechnung.ausgegeben
    if (unternehmen?.thunderbird_aktiv) {
      const email = partnerEmail || mailAdresse.trim()
      if (!email) { setZeigMailEingabe(true); return }

      setThunderbirdLaeuft(true)
      setZeigThunderbirdHinweis(false)
      try {
        const base = await getApiBase()
        const { subjectText, bodyText } = berechneBetreffUndText()
        // Issue #530: an öffentliche Auftraggeber zuerst die XRechnung-XML (das Original)
        const xmlAnhang = istXRechnung
          ? [{ url: await getXRechnungUrl(rechnung.id), dateiname: `XRechnung_${(rechnung.rechnungsnummer ?? String(rechnung.id)).replace(/[/ ]/g, '_')}.xml` }]
          : []
        await sendeUeberThunderbird({
          an: email,
          cc: partnerCc,
          betreff: subjectText,
          text: bodyText,
          anhaenge: [...xmlAnhang, {
            url: `${base}/rechnungen/${rechnung.id}/pdf?download=1${original ? '&original=1' : ''}`,
            dateiname: `${rechnung.dokument_typ === 'Lieferschein' ? 'Lieferschein' : 'Rechnung'}_${rechnung.rechnungsnummer ?? rechnung.id}.pdf`,
          }, ...(await paketAnhaenge(rechnung.dokumentenpaket_id))],
        })
        await meldeVerlauf(rechnung.id, {
          art: 'mail_uebergeben', kanal: 'thunderbird', kopie: versandAlsKopie,
          empfaenger: empfaengerText(email, partnerCc), betreff: subjectText,
        })
        qc.invalidateQueries({ queryKey: ['rechnungen'] })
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
    const email = partnerEmail || mailAdresse.trim()
    if (!email) { setZeigMailEingabe(true); return }

    setPdfLaeuft(true)
    setPdfHinweis(false)
    try {
      if (istXRechnung) await speichereXRechnung(rechnung.id, rechnung.rechnungsnummer)
      await downloadPdfForMail(rechnung.id, original)
      setPdfHinweis(true)
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
    } catch (e) {
      setFehler(e instanceof Error ? e.message : 'Dateien konnten nicht erzeugt werden')
      return
    } finally {
      setPdfLaeuft(false)
    }

    const { subjectText, bodyText } = berechneBetreffUndText()
    const subject = encodeURIComponent(subjectText)
    const body    = encodeURIComponent(bodyText)
    const mailtoUrl = `mailto:${email}?${mailtoCc(partnerCc)}subject=${subject}&body=${body}`
    if (isTauri()) {
      await openUrl(mailtoUrl)
    } else {
      window.location.href = mailtoUrl
    }
    await meldeVerlauf(rechnung.id, {
      art: 'mail_uebergeben', kanal: 'mailprogramm', kopie: versandAlsKopie,
      empfaenger: empfaengerText(email, partnerCc), betreff: subjectText,
    })
    qc.invalidateQueries({ queryKey: ['rechnungen'] })
    setZeigMailEingabe(false)
    setMailAdresse('')
    setZeigSmtpHinweis(true)
    if (!rechnung.dokumentenpaket_id) setTimeout(() => setZeigSmtpHinweis(false), 6000)
  }

  return (
    <div className="border-l border-slate-200 dark:border-slate-700 h-full overflow-auto flex flex-col">
      {datumDialog}
      {nullbetragDialog}
      <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between">
        <div>
          <p className="font-semibold text-slate-800 dark:text-slate-100">{rechnung.rechnungsnummer ?? (rechnung.ist_entwurf ? 'Entwurf – Nummer beim Finalisieren' : '(keine Nummer)')}</p>
          <p className="text-xs text-slate-400 dark:text-slate-500">{rechnung.typ === 'ausgang' ? 'Ausgangsrechnung' : 'Eingangsrechnung'}</p>
        </div>
        <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:text-slate-500 dark:hover:text-slate-300 text-xl">×</button>
      </div>

      <div className="p-5 space-y-5 flex-1">
        {rechnung.import_quelle && (
          <div role="note" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200">
            {rechnung.import_quelle === 'extern'
              ? 'Extern erstellt – das Original liegt außerhalb von RechnungsFee.'
              : 'Importiert – Original im Altsystem.'}{' '}
            Diese Rechnung bleibt als offener Posten sichtbar und kann gemahnt werden, aber nicht neu als PDF erzeugt oder versendet werden. Original und ggf. Berichtigung kannst du unten als Beleg anhängen – eine Mahnung schickt dann das Original als Rechnungsanhang mit.
            {rechnung.typ === 'ausgang' && <AltsystemMahnstufe rechnung={rechnung} />}
          </div>
        )}

        {externUmschaltbar && (
          <div className="text-xs">
            <button
              type="button"
              disabled={externMutation.isPending}
              onClick={() => {
                const setzen = !rechnung.import_quelle
                const frage = setzen
                  ? 'Diese Rechnung als extern erstellt kennzeichnen? RechnungsFee erzeugt dafür dann kein eigenes PDF mehr und versendet sie nicht – maßgeblich ist dein Original. Mahnen bleibt möglich.'
                  : 'Kennzeichnung „extern erstellt" entfernen? Danach kann RechnungsFee wieder ein eigenes PDF erzeugen und versenden.'
                if (window.confirm(frage)) externMutation.mutate(setzen)
              }}
              className="text-amber-700 dark:text-amber-300 hover:underline disabled:opacity-50"
            >
              {rechnung.import_quelle ? 'Kennzeichnung „extern erstellt" entfernen' : 'Als extern erstellte Rechnung kennzeichnen (Altbestand)'}
            </button>
            {externFehler && <p role="alert" className="mt-1 text-red-600 dark:text-red-400">{externFehler}</p>}
          </div>
        )}

        {/* Aktionsleiste */}
        <div className="flex flex-wrap gap-2">
          {rechnung.typ === 'eingang' && !rechnung.import_quelle ? (
            // Issue #591: Eingangsrechnung = Dokument des Lieferanten - kein eigenes Rechnungs-PDF,
            // kein Druck als „Original“, kein Versand. Issue #610: hier immer das Erfassungsblatt
            // (auch für die Ablage) - das Original öffnet die Beleg-Zeile („Ansehen / Drucken“),
            // ein zweiter Knopf dafür war doppelt.
            <button
              onClick={async () => {
                const url = dokumentPdfUrl(await getApiBase(), rechnung)
                if (isTauri()) openInPdfWindow(url, 'Erfassungsblatt')
                else window.open(url, '_blank')
              }}
              title={rechnung.beleg
                ? 'Internes Blatt mit den erfassten Daten, z. B. für die Ablage – das Original öffnest du beim Beleg'
                : 'Internes Blatt mit den erfassten Daten – das Original des Lieferanten ist noch nicht als Beleg angehängt'}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300"
            >
              📄 Erfassungsblatt
            </button>
          ) : rechnung.import_quelle ? (
            <span className="self-center text-xs text-amber-700 dark:text-amber-300">
              PDF- und Mailversand gesperrt – {rechnung.import_quelle === 'extern' ? 'Original extern erstellt' : 'Original im Altsystem'}
            </span>
          ) : rechnung.ist_entwurf || (rechnung.dokument_typ === 'Gutschrift' && rechnung.zahlungsstatus !== 'bezahlt') ? (
            <button
              onClick={handlePdfOeffnen}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-500 dark:text-slate-400"
            >
              📄 Vorschau
            </button>
          ) : (
            <>
              <button
                onClick={() => handleAnsehen()}
                className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-500 dark:text-slate-400"
              >
                👁 {rechnung.storniert && rechnung.dokument_typ === 'Rechnung' ? 'Original ansehen' : 'Ansehen'}
              </button>
              {rechnung.storniert && rechnung.dokument_typ === 'Rechnung' && (
                <button
                  onClick={() => handleAnsehen(true)}
                  className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-500 dark:text-slate-400"
                >
                  👁 Stornorechnung ansehen
                </button>
              )}
              <button
                onClick={handleDrucken}
                className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300"
              >
                🖨️ {rechnung.storniert ? 'Stornorechnung drucken' : erneutAlsKopie ? 'Kopie drucken' : 'Drucken'}
              </button>
              {!rechnung.storniert && erneutAlsKopie && (
                <InfoTooltip text="Das Original wurde gespeichert. Alle weiteren Ausdrucke sind Kopien des Originals – mit gleichem Inhalt und KOPIE-Wasserzeichen." side="bottom" align="right" />
              )}
              <button
                onClick={() => handleMail()}
                disabled={pdfLaeuft || thunderbirdLaeuft}
                className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 disabled:opacity-50"
              >
                {pdfLaeuft ? '⏳ PDF…' : thunderbirdLaeuft ? '⏳ Thunderbird…' : rechnung.storniert ? `✉️ Stornorechnung senden${!partnerEmail ? ' …' : ''}` : erneutAlsKopie ? `✉️ Kopie senden${!partnerEmail ? ' …' : ''}` : `✉️ Mail senden${!partnerEmail ? ' …' : ''}`}
              </button>
            </>
          )}
          {rechnung.dokument_typ === 'Lieferschein' && !rechnung.lieferschein_zu_rechnung_id && onRechnungAusLs && (
            <button
              onClick={() => onRechnungAusLs(rechnung.id)}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-green-300 dark:border-green-700 rounded-lg hover:bg-green-50 dark:hover:bg-green-950 text-green-700 dark:text-green-400 font-medium"
            >
              → Rechnung erstellen
            </button>
          )}
          {rechnung.dokument_typ === 'Lieferschein' && rechnung.lieferschein_zu_rechnung_id && (
            <button
              onClick={() => onSelectId?.(rechnung.lieferschein_zu_rechnung_id!)}
              className={`flex items-center gap-1.5 px-3 py-1.5 text-sm border rounded-lg font-mono ${
                rechnung.lieferschein_rechnung_ist_entwurf
                  ? 'border-amber-200 dark:border-amber-800 text-amber-700 dark:text-amber-400 hover:bg-amber-50 dark:hover:bg-amber-950'
                  : 'border-green-300 dark:border-green-700 text-green-700 dark:text-green-400 hover:bg-green-50 dark:hover:bg-green-950'
              }`}
            >
              → {rechnung.lieferschein_zu_rechnung_nr ?? `Rechnung #${rechnung.lieferschein_zu_rechnung_id}`}
              {rechnung.lieferschein_rechnung_ist_entwurf && <span className="font-sans text-xs opacity-70">(Entwurf)</span>}
            </button>
          )}
          {!rechnung.ist_entwurf && !rechnung.storniert && rechnung.typ === 'ausgang' && rechnung.dokument_typ !== 'Gutschrift' && rechnung.dokument_typ !== 'Lieferschein' && !zeigStornoEingabe && onLieferscheinAusRechnung && (
            rechnung.hat_lieferschein ? (
              <button
                onClick={() => onSelectId?.(rechnung.id, true, rechnung.id)}
                className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-teal-200 dark:border-teal-800 rounded-lg hover:bg-teal-50 dark:hover:bg-teal-950 text-teal-700 dark:text-teal-400"
              >
                → {rechnung.lieferschein_anzahl === 1 && rechnung.linked_lieferschein_nr
                  ? rechnung.linked_lieferschein_nr
                  : `${rechnung.lieferschein_anzahl} Lieferschein${rechnung.lieferschein_anzahl !== 1 ? 'e' : ''}`}
              </button>
            ) : (
              <button
                onClick={() => onLieferscheinAusRechnung(rechnung.id)}
                className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-teal-200 dark:border-teal-800 rounded-lg hover:bg-teal-50 dark:hover:bg-teal-950 text-teal-700 dark:text-teal-400"
              >
                → Lieferschein erstellen
              </button>
            )
          )}
          {!rechnung.ist_entwurf && !rechnung.storniert && rechnung.dokument_typ !== 'Gutschrift' && rechnung.dokument_typ !== 'Lieferschein' && !zeigStornoEingabe && (
            <button
              onClick={() => gutschriftMutation.mutate()}
              disabled={gutschriftMutation.isPending}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-amber-200 dark:border-amber-800 rounded-lg hover:bg-amber-50 dark:hover:bg-amber-950 text-amber-700 dark:text-amber-400 disabled:opacity-50"
            >
              {gutschriftMutation.isPending ? '…' : '↩ Gutschrift'}
            </button>
          )}
          {!rechnung.ist_entwurf && !rechnung.storniert && !zeigStornoEingabe && !zeigForderungsausfall
            && rechnung.dokument_typ !== 'Lieferschein' && (
            <button
              onClick={() => setZeigStornoEingabe(true)}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-red-200 dark:border-red-800 rounded-lg hover:bg-red-50 dark:hover:bg-red-950 text-red-600 dark:text-red-400"
            >
              ✕ Stornieren
            </button>
          )}
          {!rechnung.ist_entwurf && !rechnung.storniert && !zeigStornoEingabe && !zeigForderungsausfall
            && rechnung.dokument_typ !== 'Lieferschein' && rechnung.typ === 'ausgang'
            && (rechnung.zahlungsstatus === 'offen' || rechnung.zahlungsstatus === 'teilweise') && (
            <button
              onClick={() => setZeigForderungsausfall(true)}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-500 dark:text-slate-400"
            >
              ⚠ Uneinbringlich
            </button>
          )}
          {rechnung.zahlungsstatus === 'uneinbringlich' && rechnung.dokument_typ !== 'Lieferschein' && (
            <span className="self-center text-xs text-slate-400 dark:text-slate-500 italic">Uneinbringlich ausgebucht</span>
          )}
          {rechnung.storniert && rechnung.dokument_typ === 'Rechnung' && !rechnung.ersatzrechnung_id && (
            <button
              onClick={() => ersatzrechnungMutation.mutate()}
              disabled={ersatzrechnungMutation.isPending}
              title={rechnung.typ === 'eingang' ? 'Entwurf mit Lieferant, Positionen und Kategorie aus dieser Rechnung – Rechnungsnummer des Lieferanten, Datum und Beleg trägst du ein' : undefined}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-green-300 dark:border-green-700 rounded-lg hover:bg-green-50 dark:hover:bg-green-950 text-green-700 dark:text-green-400 font-medium disabled:opacity-50"
            >
              {ersatzrechnungMutation.isPending ? '…' : rechnung.typ === 'eingang' ? '→ Korrigierte Rechnung erfassen' : '→ Ersatzrechnung erstellen'}
            </button>
          )}
          {rechnung.typ === 'ausgang' && rechnung.dokument_typ === 'Rechnung' && !zeigStornoEingabe && !zeigForderungsausfall && (
            zeigDuplizieren ? (
              <span className="flex items-center gap-1.5 text-sm">
                <span className="text-slate-500 dark:text-slate-400">Positionen übernehmen?</span>
                <button
                  onClick={() => duplizierenMutation.mutate(true)}
                  disabled={duplizierenMutation.isPending}
                  className="px-2.5 py-1 border border-blue-300 dark:border-blue-700 rounded-lg hover:bg-blue-50 dark:hover:bg-blue-950 text-blue-700 dark:text-blue-400 disabled:opacity-50"
                >
                  Ja
                </button>
                <button
                  onClick={() => duplizierenMutation.mutate(false)}
                  disabled={duplizierenMutation.isPending}
                  className="px-2.5 py-1 border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 disabled:opacity-50"
                >
                  Nein
                </button>
                <button
                  onClick={() => setZeigDuplizieren(false)}
                  className="px-1.5 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                  title="Abbrechen" aria-label="Duplizieren abbrechen"
                >
                  ✕
                </button>
              </span>
            ) : (
              <button
                onClick={() => setZeigDuplizieren(true)}
                className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300"
                title="Neue Rechnung nach dem Muster dieser anlegen (Datum heute)"
              >
                ⧉ Duplizieren
              </button>
            )
          )}
          {rechnung.ersatzrechnung_id && (
            <button
              onClick={() => onSelectId?.(rechnung.ersatzrechnung_id!)}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-green-300 dark:border-green-700 rounded-lg hover:bg-green-50 dark:hover:bg-green-950 text-green-700 dark:text-green-400 font-mono"
            >
              → {rechnung.ersatzrechnung_nr ?? `RE #${rechnung.ersatzrechnung_id}`}
            </button>
          )}
          {rechnung.ersatz_fuer_rechnung_id && (
            <button
              onClick={() => onSelectId?.(rechnung.ersatz_fuer_rechnung_id!)}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-500 dark:text-slate-400 font-mono"
            >
              Ersatz für {rechnung.ersatz_fuer_rechnung_nr ?? `RE #${rechnung.ersatz_fuer_rechnung_id}`}
            </button>
          )}
          {rechnung.storniert && (
            <span className="self-center text-xs text-slate-400 italic">Storniert</span>
          )}
          {!!rechnung.dokumentenpaket_id && (
            <button
              onClick={() => oeffnePaketVorschau(rechnung.dokumentenpaket_id!)}
              title="Alle Dokumente des Pakets als ein PDF ansehen und drucken"
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300"
            >
              📎 Paket ansehen
            </button>
          )}
        </div>

        {fehler && (
          <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-xl px-4 py-2.5 text-sm text-red-700 dark:text-red-300 flex items-center justify-between">
            <span>{fehler}</span>
            <button onClick={() => setFehler(null)} className="text-red-400 hover:text-red-600 dark:text-red-500 dark:hover:text-red-300">×</button>
          </div>
        )}

        {/* Issue #477: per mailto kann kein Paket mitgehen - vorher sichtbar machen statt still weglassen */}
        {!!rechnung.dokumentenpaket_id && !unternehmen?.smtp_aktiv && !unternehmen?.thunderbird_aktiv && !rechnung.ist_entwurf && (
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
                {rechnung.dokumentenpaket_id ? 'Dokumentenpaket nicht angehängt' : 'Tipp: SMTP einrichten'}
              </p>
              <p className="text-xs text-blue-700 dark:text-blue-300 mt-0.5">
                {rechnung.dokumentenpaket_id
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
            dokument={rechnung}
            dokumentTyp={rechnung.dokument_typ === 'Lieferschein' ? 'Lieferschein' : 'Rechnung'}
            unternehmen={unternehmen}
            onClose={() => { setZeigMailDialog(false); qc.invalidateQueries({ queryKey: ['rechnungen'] }) }}
          />
        )}

        {/* Issue #682: Kopie oder Original (Thunderbird/Mailprogramm, beim SMTP-Weg im Mail-Dialog) */}
        {zeigVersandWahl && (
          <div className="flex flex-wrap gap-2 items-center">
            <label className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-200 cursor-pointer">
              <input type="checkbox" checked={alsKopie} onChange={e => setAlsKopie(e.target.checked)} className="rounded" />
              Als Kopie kennzeichnen
              <InfoTooltip text="Ohne Haken geht das gespeicherte Original unverändert raus, ohne KOPIE-Wasserzeichen – z. B. wenn der Kunde die Rechnung nach dem Postversand noch per Mail haben möchte." side="bottom" />
            </label>
            <button
              onClick={() => { setZeigVersandWahl(false); handleMail(true) }}
              className="ml-auto px-3 py-1.5 bg-blue-600 text-white rounded-lg text-sm hover:bg-blue-700"
            >
              Weiter
            </button>
            <button
              onClick={() => setZeigVersandWahl(false)}
              className="px-3 py-1.5 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg text-sm hover:bg-slate-50 dark:hover:bg-slate-700"
            >
              Abbrechen
            </button>
          </div>
        )}

        {/* Mail-Eingabe */}
        {zeigMailEingabe && (
          <div className="flex gap-2 items-center">
            <input
              type="email"
              value={mailAdresse}
              onChange={(e) => setMailAdresse(e.target.value)}
              placeholder="E-Mail-Adresse eingeben…"
              className="flex-1 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-400 dark:bg-slate-700 dark:text-slate-100 dark:placeholder-slate-400"
              autoFocus
              onKeyDown={(e) => e.key === 'Enter' && handleMail(true)}
            />
            <button
              onClick={() => handleMail(true)}
              disabled={!mailAdresse.trim()}
              className="px-3 py-1.5 bg-blue-600 text-white rounded-lg text-sm hover:bg-blue-700 disabled:opacity-50"
            >
              Öffnen
            </button>
            <button
              onClick={() => { setZeigMailEingabe(false); setMailAdresse('') }}
              className="px-3 py-1.5 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg text-sm hover:bg-slate-50 dark:hover:bg-slate-700"
            >
              Abbrechen
            </button>
          </div>
        )}

        {/* PDF-Hinweis nach Mail-Versand */}
        {pdfHinweis && (
          <div className="flex items-start gap-2 bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-xl px-3 py-2 text-sm text-blue-800 dark:text-blue-300">
            <span className="mt-0.5 shrink-0">📎</span>
            <span className="flex-1">
              PDF wurde gespeichert. Bitte die Datei als Anhang in dein E-Mail-Programm einfügen.
            </span>
            <button onClick={() => setPdfHinweis(false)} className="text-blue-400 hover:text-blue-600 dark:text-blue-500 dark:hover:text-blue-300 shrink-0">×</button>
          </div>
        )}

        {/* Storno-Dialog */}
        {zeigStornoEingabe && (
          <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-xl px-3 py-3 space-y-2">
            <p className="text-sm font-medium text-red-800 dark:text-red-200">
              Warum wird diese Rechnung storniert?
            </p>
            {rechnung.zahlungen.length > 0 && (
              <p className="text-xs text-red-600 dark:text-red-400">
                Es werden {rechnung.zahlungen.length} Gegenbuchung{rechnung.zahlungen.length !== 1 ? 'en' : ''} im Journal erstellt.
              </p>
            )}
            <div className="flex flex-wrap gap-1.5">
              {STORNO_GRUENDE.map(g => (
                <button
                  key={g}
                  type="button"
                  onClick={() => { setStornoGrund(g); setStornoSonstiges('') }}
                  className={`px-2.5 py-1 rounded-lg text-xs border transition-colors ${
                    stornoGrund === g
                      ? 'bg-red-600 text-white border-red-600'
                      : 'border-red-300 dark:border-red-700 text-red-700 dark:text-red-300 hover:bg-red-100 dark:hover:bg-red-900'
                  }`}
                >
                  {g}
                </button>
              ))}
            </div>
            {stornoGrund === 'Sonstiges…' && (
              <input
                type="text"
                autoFocus
                placeholder="Begründung eingeben…"
                value={stornoSonstiges}
                onChange={e => setStornoSonstiges(e.target.value)}
                className="w-full text-sm border border-red-300 dark:border-red-700 rounded-lg px-3 py-1.5 bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-1 focus:ring-red-400"
              />
            )}
            <div className="flex gap-2 pt-0.5">
              <button
                onClick={handleStornoSubmit}
                disabled={stornoMutation.isPending || !stornoGrund || (stornoGrund === 'Sonstiges…' && !stornoSonstiges.trim())}
                className="px-3 py-1.5 bg-red-600 text-white rounded-lg text-sm hover:bg-red-700 disabled:opacity-40 disabled:cursor-not-allowed"
              >
                {stornoMutation.isPending ? '…' : 'Stornieren'}
              </button>
              <button
                onClick={() => { setZeigStornoEingabe(false); setStornoGrund(null); setStornoSonstiges('') }}
                className="px-3 py-1.5 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg text-sm hover:bg-slate-50 dark:hover:bg-slate-700"
              >
                Abbrechen
              </button>
            </div>
          </div>
        )}
        {stornoMutation.isError && (
          <p className="text-red-600 text-xs">{(stornoMutation.error as Error).message}</p>
        )}

        {/* Forderungsausfall-Dialog */}
        {zeigForderungsausfall && (
          <div className="bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl px-3 py-3 space-y-2">
            <p className="text-sm font-medium text-slate-700 dark:text-slate-200">
              Forderung als uneinbringlich ausbuchen?
            </p>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Restbetrag: <strong>{formatEuro(Math.abs(parseFloat(rechnung.brutto_gesamt) - parseFloat(rechnung.bezahlt_betrag)))}</strong> – wird ohne Buchung als uneinbringlich markiert (Ist-Versteuerung: nie gezahltes Geld wurde nie versteuert)
            </p>
            {/* Stichtag = CUTOVER_DATUM in utils/zm_meldezeitraum.py (Issue #497) */}
            {(rechnung.ist_eu_lieferung || rechnung.ist_reverse_charge) && rechnung.dokument_typ !== 'Abschlagsrechnung' && rechnung.datum >= '2027-01-01' && (
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Zusammenfassende Meldung und UStVA (Kennzahl 41/21) werden im Monat des Ausfalls um den offenen Betrag berichtigt (§17 Abs. 2 Nr. 1 UStG); eine spätere Zahlung meldet wieder in ihrem Monat.
              </p>
            )}
            <div className="flex gap-2 pt-0.5">
              <button
                onClick={() => forderungsausfallMutation.mutate()}
                disabled={forderungsausfallMutation.isPending}
                className="px-3 py-1.5 bg-slate-600 dark:bg-slate-500 text-white rounded-lg text-sm hover:bg-slate-700 dark:hover:bg-slate-400 disabled:opacity-40"
              >
                {forderungsausfallMutation.isPending ? '…' : 'Ausbuchen bestätigen'}
              </button>
              <button
                onClick={() => setZeigForderungsausfall(false)}
                className="px-3 py-1.5 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg text-sm hover:bg-slate-50 dark:hover:bg-slate-700"
              >
                Abbrechen
              </button>
            </div>
          </div>
        )}
        {forderungsausfallMutation.isError && (
          <p className="text-slate-600 text-xs">{(forderungsausfallMutation.error as Error).message}</p>
        )}

        {/* Entwurf-Banner */}
        {rechnung.ist_entwurf && (
          <div className="flex items-center justify-between gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-xl px-3 py-2">
            <span className="text-sm text-amber-800 dark:text-amber-300 flex items-center gap-1">
              📝 <strong>Entwurf</strong>
              <InfoTooltip text="Entwürfe sind noch nicht rechtsverbindlich und können bearbeitet oder gelöscht werden. Erst nach dem Finalisieren erhält die Rechnung ihre offizielle Nummer – danach ist keine Bearbeitung mehr möglich. Entwürfe können nicht kassiert werden." />
            </span>
            <button
              onClick={async () => {
                const kategorieFehlt = rechnung.typ === 'eingang' && !rechnung.kategorie_id &&
                  !rechnung.positionen.every((p) => p.kategorie_id != null)
                if (kategorieFehlt && !window.confirm(
                  'Für mindestens eine Position ist keine Kategorie gesetzt. Die Vorsteuer wird bereits mit dem Rechnungsdatum geltend gemacht und braucht dafür eine Kategorie – ohne sie taucht diese Rechnung nicht in der UStVA auf, und eine finalisierte Rechnung lässt sich nachträglich nicht mehr ändern.\n\nTrotzdem jetzt finalisieren?'
                )) return
                // §14 Abs. 4 UStG: Steuernummer ODER USt-IdNr. ist Pflichtangabe auf einer
                // Ausgangsrechnung. Bewusst kein Pflichtfeld im Setup (Issue #376 – kann bei
                // Neugründung Wochen dauern), aber ein Hinweis genau hier, wo es konkret wird.
                const steuerIdFehlt = rechnung.typ === 'ausgang' &&
                  !unternehmen?.steuernummer?.trim() && !unternehmen?.ust_idnr?.trim()
                if (steuerIdFehlt && !window.confirm(
                  'Weder Steuernummer noch USt-IdNr. sind in den Unternehmensdaten hinterlegt. Beides zusammen ist eine Pflichtangabe auf Rechnungen (§14 Abs. 4 UStG) – ohne sie ist die Rechnung formal unvollständig und dem Kunden droht im Zweifel der Vorsteuerabzug verwehrt zu werden, bis eine berichtigte Fassung vorliegt.\n\nTrotzdem jetzt finalisieren?'
                )) return
                if (rcInlandErechnungOhneUstIdnr(rechnung.ist_rc_inland,
                    kundenListe?.find((k) => k.id === rechnung.kunde_id)) &&
                  !window.confirm(RC_INLAND_USTIDNR_WARNUNG)) return
                // 0-€-Rechnung: nach dem Finalisieren ist keine Korrektur mehr möglich
                if (istAbrechnungsdokument(rechnung.dokument_typ) &&
                    !(await warnungNullbetrag(rechnung.brutto_gesamt))) return
                const datumHeute = rechnung.typ === 'ausgang' && !rechnung.import_quelle &&
                  rechnung.dokument_typ !== 'Lieferschein'
                  ? await frageDatum(rechnung.datum, rechnung.leistung_bis)
                  : false
                if (datumHeute === null) return
                finalisiereMutation.mutate(datumHeute)
              }}
              disabled={finalisiereMutation.isPending}
              className="px-3 py-1 text-xs font-medium bg-amber-600 text-white rounded-lg hover:bg-amber-700 disabled:opacity-50 shrink-0"
            >
              {finalisiereMutation.isPending ? '…' : 'Finalisieren'}
            </button>
          </div>
        )}

        {/* Stammdaten */}
        <div className="space-y-2 text-sm">
          <div className="flex justify-between">
            <span className="text-slate-500 dark:text-slate-400">Partner</span>
            <span className="text-right font-medium text-slate-800 dark:text-slate-100">
              {rechnung.typ === 'ausgang'
                ? (rechnung.kunde_name ?? rechnung.partner_freitext ?? '—')
                : (rechnung.lieferant_name ?? rechnung.partner_freitext ?? '—')}
            </span>
          </div>
          {rechnung.dokument_typ !== 'Lieferschein' && (
            <div className="flex justify-between">
              <span className="text-slate-500 dark:text-slate-400">Rechnungsdatum</span>
              <span className="dark:text-slate-200">{formatDatum(rechnung.datum)}</span>
            </div>
          )}
          <div className="flex justify-between">
            <span className="text-slate-500 dark:text-slate-400">
              {rechnung.leistung_bis ? 'Leistungszeitraum' : 'Leistungsdatum'}
            </span>
            <span className="dark:text-slate-200">
              {rechnung.leistung_bis
                ? `${formatDatum(rechnung.leistung_von ?? rechnung.datum)} – ${formatDatum(rechnung.leistung_bis)}`
                : formatDatum(rechnung.leistung_von ?? rechnung.datum)}
            </span>
          </div>
          {rechnung.faellig_am && !rechnung.storniert && (
            <div className="flex justify-between">
              <span className="text-slate-500 dark:text-slate-400">Fällig bis</span>
              <span className={
                rechnung.zahlungsstatus !== 'bezahlt' && !rechnung.verrechnet_in_rechnung_id && rechnung.faellig_am < heuteIso()
                  ? 'text-red-600 font-medium'
                  : ''
              }>{formatDatum(rechnung.faellig_am)}</span>
            </div>
          )}
          <div className="flex justify-between">
            <span className="text-slate-500 dark:text-slate-400">Status</span>
            {rechnung.storniert
              ? <span className="text-xs px-2 py-0.5 rounded border bg-slate-100 text-slate-500 border-slate-200 dark:bg-slate-700 dark:text-slate-400 dark:border-slate-600">Storniert</span>
              : rechnung.ist_entwurf
                ? <span className="text-xs px-2 py-0.5 rounded border bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950 dark:text-amber-300 dark:border-amber-800">Entwurf</span>
                : rechnung.dokument_typ === 'Lieferschein'
                  ? <LieferscheinStatusBadge r={rechnung} />
                  : rechnung.dokument_typ === 'Abschlagsrechnung' && rechnung.verrechnet_in_rechnung_id
                    ? <span className="text-xs px-2 py-0.5 rounded border bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-950 dark:text-indigo-300 dark:border-indigo-800" title={`Verrechnet in ${rechnung.verrechnet_in_rechnung_nr ?? ''}`}>Verrechnet</span>
                    : <StatusBadge status={rechnung.zahlungsstatus as 'offen' | 'teilweise' | 'bezahlt' | 'uneinbringlich'} />}
          </div>
          {rechnung.ausgegeben_am && !rechnung.ist_entwurf && (
            <div className="flex justify-between">
              <span className="text-slate-500 dark:text-slate-400">Original versandt</span>
              <span className="text-xs text-blue-700 dark:text-blue-300">
                {new Date(rechnung.ausgegeben_am).toLocaleString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' })}
              </span>
            </div>
          )}
          {/* Issue #596: was wann mit dem Dokument passiert ist */}
          {rechnung.typ === 'ausgang' && !rechnung.ist_entwurf && (
            <details className="pt-1">
              <summary className="cursor-pointer text-slate-500 dark:text-slate-400 select-none">
                Verlauf ({rechnung.verlauf?.length ?? 0})
              </summary>
              <div className="mt-2">
                <VerlaufListe eintraege={[...(rechnung.verlauf ?? [])].reverse()} />
              </div>
            </details>
          )}
          {zugferdErwartet && zugferdStatus?.aktiv && zugferdStatus.ok && (
            <div className="flex justify-between">
              <span className="text-slate-500 dark:text-slate-400">E-Rechnung</span>
              <span className="flex items-center gap-2">
                <button type="button" onClick={() => _openEInvoiceAnsicht(`/rechnungen/${rechnung.id}/xrechnung/ansicht`)}
                  title="Zeigt lesbar an, was in den E-Rechnungsdaten (XML) dieser Rechnung steht"
                  className="text-xs text-violet-700 dark:text-violet-300 hover:underline">Daten ansehen</button>
                <span className="text-xs px-2 py-0.5 rounded border bg-violet-50 text-violet-700 border-violet-200 dark:bg-violet-950 dark:text-violet-300 dark:border-violet-800">ZUGFeRD ✓</span>
              </span>
            </div>
          )}
          {zugferdErwartet && zugferdStatus?.aktiv && !zugferdStatus.ok && (
            <div className="flex flex-col gap-0.5">
              <div className="flex justify-between gap-2">
                <span className="text-slate-500 dark:text-slate-400">E-Rechnung</span>
                <span className="text-xs text-amber-700 dark:text-amber-400">ohne XML</span>
              </div>
              <p className="text-xs text-amber-700 dark:text-amber-400">{zugferdStatus.grund}</p>
            </div>
          )}
          {/* Issue #530: öffentlicher Auftraggeber – Original ist die XRechnung-XML (Upload ins Portal) */}
          {rechnung.typ === 'ausgang' && rechnung.kunde_oeffentlich && !rechnung.ist_entwurf
            && (rechnung.dokument_typ === 'Rechnung' || rechnung.dokument_typ === 'Abschlagsrechnung') && (
            <div className="flex justify-between items-center gap-2">
              <span className="text-slate-500 dark:text-slate-400">E-Rechnung</span>
              <button type="button"
                onClick={async () => {
                  try { await speichereXRechnung(rechnung.id, rechnung.rechnungsnummer); qc.invalidateQueries({ queryKey: ['rechnungen'] }) }
                  catch (e) { setFehler(e instanceof Error ? e.message : 'XRechnung konnte nicht erzeugt werden') }
                }}
                title="XRechnung (XML) speichern – zum Hochladen ins Rechnungsportal des Auftraggebers. Die PDF ist nur eine Sichtkopie."
                className="text-xs px-2 py-0.5 rounded border bg-violet-50 text-violet-700 border-violet-200 hover:bg-violet-100 dark:bg-violet-950 dark:text-violet-300 dark:border-violet-800 dark:hover:bg-violet-900">
                ⬇ XRechnung (XML)
              </button>
              <button type="button" onClick={() => _openEInvoiceAnsicht(`/rechnungen/${rechnung.id}/xrechnung/ansicht`)}
                title="Zeigt lesbar an, was in der XRechnung steht"
                className="text-xs text-violet-700 dark:text-violet-300 hover:underline">Ansehen</button>
            </div>
          )}
          {rechnung.storniert && rechnung.storno_datum && (
            <div className="flex justify-between gap-2">
              <span className="text-slate-500 dark:text-slate-400 shrink-0">Storniert am</span>
              <span className="text-slate-600 dark:text-slate-300 text-right text-xs">{formatDatum(rechnung.storno_datum)}</span>
            </div>
          )}
          {rechnung.storniert && rechnung.storno_rechnungsnummer && (
            <div className="flex justify-between gap-2">
              <span className="text-slate-500 dark:text-slate-400 shrink-0">Stornorechnung-Nr.</span>
              <span className="text-slate-600 dark:text-slate-300 text-right text-xs font-medium">{rechnung.storno_rechnungsnummer}</span>
            </div>
          )}
          {rechnung.storniert && rechnung.storno_grund && (
            <div className="flex justify-between gap-2">
              <span className="text-slate-500 dark:text-slate-400 shrink-0">Storno-Grund</span>
              <span className="text-slate-600 dark:text-slate-300 text-right text-xs">{rechnung.storno_grund}</span>
            </div>
          )}
          {rechnung.gutschrift_zu_rechnung_nr && (
            <div className="flex justify-between gap-2">
              <span className="text-slate-500 dark:text-slate-400 shrink-0">Gutschrift zur Rechnung</span>
              <span className="text-amber-700 dark:text-amber-400 text-xs font-medium">{rechnung.gutschrift_zu_rechnung_nr}</span>
            </div>
          )}
        </div>

        {/* Positionen */}
        {rechnung.positionen.length > 0 && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-2">Positionen</p>
            <div className="border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden">
              <table className="w-full text-xs">
                <thead className="bg-slate-50 dark:bg-slate-900">
                  <tr>
                    <th className="px-3 py-2 text-left text-slate-500 dark:text-slate-400 font-medium">Beschreibung</th>
                    {rechnung.dokument_typ === 'Lieferschein' ? <>
                      <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium">Menge</th>
                      <th className="px-3 py-2 text-left text-slate-500 dark:text-slate-400 font-medium">Einheit</th>
                    </> : <>
                      <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium">Menge</th>
                      <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium">Einzelpreis</th>
                      <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium">USt</th>
                      <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium" title={rechnung.eingabemodus === 'netto' ? 'ohne MwSt' : 'mit MwSt'}>
                        {rechnung.eingabemodus === 'netto' ? 'Netto' : 'Brutto'}
                      </th>
                    </>}
                  </tr>
                </thead>
                <tbody>
                  {rechnung.positionen.map((pos) => {
                    // eingabemodus (Issue #332) entscheidet, wie der gespeicherte Einzelpreis
                    // (pos.netto) zu interpretieren ist - NICHT kunde_zugferd_aktiv (das ist ein
                    // unabhängiges Kundenmerkmal). Sonst wird ein bereits brutto erfasster Preis
                    // hier nochmal mit dem USt-Satz hochgerechnet (Nutzer-Feedback 2026-08-04).
                    const istNetto = rechnung.eingabemodus === 'netto'
                    const posRabattText = rabattHinweis(pos)  // Issue #713: % oder €
                    const posRabatt = posRabattText ? 1 : 0
                    const menge = parseFloat(pos.menge)
                    // pos.netto ist bereits der eingegebene Einzelpreis passend zum jeweiligen
                    // Modus (netto ODER brutto, je nach eingabemodus) - keine Umrechnung mit dem
                    // USt-Satz nötig, in beiden Fällen reine Datenübernahme.
                    const nettoEP = parseFloat(pos.netto)
                    const ep = nettoEP
                    const gesamtVorRabatt = ep * menge
                    // pos.brutto/pos.ust_betrag sind bereits fertige Positionssummen (inkl. Menge,
                    // nach Positionsrabatt - Issue #332), keine Stückpreise mehr - keine weitere
                    // Multiplikation mit menge nötig, gesamtVorRabatt hat die Menge schon oben.
                    const effBrutto = parseFloat(pos.brutto)
                    const rabattAbs = posRabatt > 0
                      ? istNetto
                        ? gesamtVorRabatt - (effBrutto - parseFloat(pos.ust_betrag))
                        : gesamtVorRabatt - effBrutto
                      : 0
                    // Kategorie-Tooltip: Kategorie der Position, Fallback auf Rechnungs-Kategorie
                    // (analog zur Buchungslogik: pos.kategorie_id or rechnung.kategorie_id)
                    const katFuerPos = pos.kategorie_id ?? rechnung.kategorie_id
                    const posKatName = katFuerPos != null
                      ? (kategorien ?? []).find((k) => k.id === katFuerPos)?.name
                      : undefined
                    return (
                    <Fragment key={pos.id}>
                    <tr className="border-t border-slate-100 dark:border-slate-700">
                      <td
                        className="px-3 py-2 text-slate-700 dark:text-slate-200 whitespace-pre-wrap"
                        title={posKatName ? `Kategorie: ${posKatName}` : undefined}
                      >
                        {pos.beschreibung}
                        {pos.artikelcode && (
                          <div className="text-xs text-slate-400 dark:text-slate-500 italic mt-0.5">Art.-Nr.: {pos.artikelcode}</div>
                        )}
                      </td>
                      {rechnung.dokument_typ === 'Lieferschein' ? <>
                        <td className="px-3 py-2 text-right dark:text-slate-200">{formatMenge(pos.menge)}</td>
                        <td className="px-3 py-2 text-slate-400 dark:text-slate-500">{pos.einheit}</td>
                      </> : <>
                        <td className="px-3 py-2 text-right text-slate-500 dark:text-slate-400">
                          {formatMenge(pos.menge)}{pos.einheit ? ` ${pos.einheit}` : ''}
                        </td>
                        <td className="px-3 py-2 text-right dark:text-slate-200">
                          {formatEuro(ep.toFixed(2))}
                        </td>
                        <td className="px-3 py-2 text-right text-slate-400 dark:text-slate-500">
                          {pos.differenzbesteuerung
                            ? <span className="text-xs font-medium text-amber-600 dark:text-amber-400">§25a</span>
                            : `${pos.ust_satz}%`
                          }
                        </td>
                        <td className="px-3 py-2 text-right font-medium dark:text-slate-200">
                          {formatEuro(gesamtVorRabatt.toFixed(2))}
                        </td>
                      </>}
                    </tr>
                    {posRabatt > 0 && rechnung.dokument_typ !== 'Lieferschein' && (
                      <tr key={`${pos.id}-rabatt`} className="bg-slate-50 dark:bg-slate-900/50">
                        <td colSpan={2} className="px-3 pb-1.5 pt-0 text-xs text-slate-400 dark:text-slate-500 italic pl-5">
                          Rabatt {posRabattText?.replace('− ', '')}
                        </td>
                        <td className="px-3 pb-1.5 pt-0 text-right text-xs text-slate-400 dark:text-slate-500 italic" colSpan={2}></td>
                        <td className="px-3 pb-1.5 pt-0 text-right text-xs text-slate-400 dark:text-slate-500 italic">
                          − {formatEuro(rabattAbs.toFixed(2))}
                        </td>
                      </tr>
                    )}
                    </Fragment>
                    )
                  })}
                </tbody>
                {rechnung.dokument_typ !== 'Lieferschein' && (() => {
                  const istNetto = rechnung.eingabemodus === 'netto'
                  const reRabattProz = parseFloat(String(rechnung.rabatt_prozent ?? '0')) || 0
                  const reRabattBetrag = rechnung.rabatt_betrag ? parseFloat(String(rechnung.rabatt_betrag)) : null
                  const hatRabatt = reRabattBetrag != null ? reRabattBetrag > 0 : reRabattProz > 0
                  // pos.brutto/pos.ust_betrag sind bereits fertige Positionssummen (inkl. Menge) - Issue #332
                  const posSumNetto = rechnung.positionen.reduce((s, p) => s + (parseFloat(p.brutto) - parseFloat(p.ust_betrag)), 0)
                  const posSumBrutto = rechnung.positionen.reduce((s, p) => s + parseFloat(p.brutto), 0)
                  const rabattLbl = reRabattBetrag != null ? 'Abzug' : `Rabatt ${reRabattProz} %`
                  const rabattNetto = reRabattBetrag != null
                    ? posSumNetto - parseFloat(rechnung.netto_gesamt)
                    : posSumNetto * reRabattProz / 100
                  // Euro-Rabatt ist immer positiv gespeichert; in einer Gutschrift mindert er den negativen Betrag
                  const rabattBrutto = reRabattBetrag != null
                    ? (posSumBrutto < 0 ? -reRabattBetrag : reRabattBetrag)
                    : posSumBrutto * reRabattProz / 100
                  // Gutschrift: negativer Rabatt → „+ 9,99 €“ statt „− -9,99 €“
                  const abzug = (v: number) => v < 0 ? `+ ${formatEuro((-v).toFixed(2))}` : `− ${formatEuro(v.toFixed(2))}`
                  const ustGesamt = parseFloat(rechnung.ust_gesamt)
                  // Netto/USt je Steuersatz gruppiert (Positionssummen, Issue #332) - für die
                  // Netto-nach-Satz-Zeile der Bruttorechnung (Nutzer-Feedback 2026-08-05).
                  const saetzeMitWerten = Object.values(
                    rechnung.positionen.reduce((acc, p) => {
                      const satz = Math.round(parseFloat(String(p.ust_satz)))
                      const brutto = parseFloat(p.brutto)
                      const ust = parseFloat(p.ust_betrag)
                      const eintrag = acc[satz] ?? { satz, netto: 0, ust: 0 }
                      eintrag.netto += brutto - ust
                      eintrag.ust += ust
                      acc[satz] = eintrag
                      return acc
                    }, {} as Record<number, { satz: number; netto: number; ust: number }>)
                  ).filter(e => e.satz > 0).sort((a, b) => a.satz - b.satz)
                  return (
                  <tfoot className="bg-slate-50 dark:bg-slate-900 border-t border-slate-200 dark:border-slate-700">
                    {istNetto ? <>
                      {hatRabatt && (
                        <tr>
                          <td colSpan={4} className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 text-xs">Zwischensumme</td>
                          <td className="px-3 py-2 text-right text-slate-600 dark:text-slate-300">{formatEuro(posSumNetto.toFixed(2))}</td>
                        </tr>
                      )}
                      {hatRabatt && (
                        <tr>
                          <td colSpan={4} className="px-3 py-2 text-right text-slate-400 dark:text-slate-500 text-xs">{rabattLbl}</td>
                          <td className="px-3 py-2 text-right text-slate-400 dark:text-slate-500 text-xs">{abzug(rabattNetto)}</td>
                        </tr>
                      )}
                      <tr>
                        <td colSpan={4} className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 text-xs">Nettobetrag</td>
                        <td className="px-3 py-2 text-right text-slate-600 dark:text-slate-300">{formatEuro(rechnung.netto_gesamt)}</td>
                      </tr>
                      {ustGesamt !== 0 && (
                        <tr>
                          <td colSpan={4} className="px-3 py-2 text-right text-slate-400 dark:text-slate-500 text-xs">Umsatzsteuer</td>
                          <td className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 text-xs">{formatEuro(rechnung.ust_gesamt)}</td>
                        </tr>
                      )}
                      <tr>
                        <td colSpan={4} className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium">Gesamtbetrag</td>
                        <td className="px-3 py-2 text-right font-bold text-slate-800 dark:text-slate-100">{formatEuro(rechnung.brutto_gesamt)}</td>
                      </tr>
                    </> : <>
                      {hatRabatt && (
                        <tr>
                          <td colSpan={4} className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 text-xs">Zwischensumme</td>
                          <td className="px-3 py-2 text-right text-slate-600 dark:text-slate-300">{formatEuro(posSumBrutto.toFixed(2))}</td>
                        </tr>
                      )}
                      {hatRabatt && (
                        <tr>
                          <td colSpan={4} className="px-3 py-2 text-right text-slate-400 dark:text-slate-500 text-xs">{rabattLbl}</td>
                          <td className="px-3 py-2 text-right text-slate-400 dark:text-slate-500 text-xs">{abzug(rabattBrutto)}</td>
                        </tr>
                      )}
                      {!unternehmen?.ist_kleinunternehmer && (
                        <>
                          {/* Netto nach Steuersatz + Nettobetrag + enthaltene USt - auch auf einer
                              Bruttorechnung Pflichtangabe (§14 Abs. 4 Nr. 7/8 UStG), vor dem
                              Gesamtbetrag (Nutzer-Feedback 2026-08-05). */}
                          <tr>
                            <td colSpan={4} className="px-3 py-2 text-right text-slate-400 dark:text-slate-500 text-xs">
                              {saetzeMitWerten.length > 1
                                ? `Netto ${saetzeMitWerten.map(e => `${e.satz} %: ${formatEuro(e.netto.toFixed(2))}`).join('  |  ')}`
                                : 'Nettobetrag'}
                            </td>
                            <td className="px-3 py-2 text-right text-slate-400 dark:text-slate-500 text-xs">{formatEuro(rechnung.netto_gesamt)}</td>
                          </tr>
                          {ustGesamt !== 0 && (
                            <tr>
                              <td colSpan={4} className="px-3 py-2 text-right text-slate-400 dark:text-slate-500 text-xs">enthaltene USt</td>
                              <td className="px-3 py-2 text-right text-slate-400 dark:text-slate-500 text-xs">{formatEuro(rechnung.ust_gesamt)}</td>
                            </tr>
                          )}
                        </>
                      )}
                      <tr>
                        <td colSpan={4} className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium">Gesamtbetrag</td>
                        <td className="px-3 py-2 text-right font-bold text-slate-800 dark:text-slate-100">{formatEuro(rechnung.brutto_gesamt)}</td>
                      </tr>
                    </>}
                  </tfoot>
                  )
                })()}
              </table>
            </div>
          </div>
        )}

        {/* Zahlungsstatus */}
        {rechnung.dokument_typ !== 'Lieferschein' && <div>
          <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-2 flex items-center gap-1">
            Zahlung
            <InfoTooltip text="Offen: noch keine Zahlung eingegangen. Teilweise: mindestens eine Teilzahlung verbucht. Bezahlt: Rechnungsbetrag vollständig beglichen. Zahlungen werden automatisch als Journaleinträge gespeichert." />
          </p>
          <div className="space-y-2">
            <div className="flex justify-between text-sm">
              <span className="text-slate-500 dark:text-slate-400">Bezahlt</span>
              <span className="font-medium dark:text-slate-200">{formatEuro(rechnung.bezahlt_betrag)}</span>
            </div>
            <div className="h-2 bg-slate-100 dark:bg-slate-700 rounded-full overflow-hidden">
              <div
                className={`h-full rounded-full transition-all ${
                  rechnung.zahlungsstatus === 'bezahlt'
                    ? 'bg-green-500'
                    : rechnung.zahlungsstatus === 'teilweise'
                    ? 'bg-amber-400'
                    : 'bg-slate-300'
                }`}
                style={{ width: `${fortschritt}%` }}
              />
            </div>
            <div className="flex justify-between text-xs text-slate-400 dark:text-slate-500">
              <span>0 €</span>
              <span>{formatEuro(rechnung.brutto_gesamt)}</span>
            </div>
          </div>
        </div>}

        {/* Mahnungen */}
        {rechnung.typ === 'ausgang' && rechnung.dokument_typ !== 'Lieferschein' && !rechnung.ist_entwurf && (
          <RechnungMahnungenSection rechnung={rechnung} navigate={navigate} />
        )}

        {/* Kunden-/Lieferantenguthaben verrechnen */}
        {hatZahlungsoption && (() => {
          const fmt = (v: string | number) => new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(parseFloat(String(v)))
          const guthaben = rechnung.typ === 'ausgang' ? (kundenguthaben ?? []) : (lieferantenguthaben ?? [])
          const label = rechnung.typ === 'ausgang' ? 'Kundenguthaben' : 'Lieferantenguthaben'
          if (guthaben.length === 0) return null
          return (
            <div className="space-y-1.5">
              {guthaben.map((f: Forderung) => (
                <div key={f.id} className="flex items-center justify-between gap-2 p-2.5 bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg">
                  <div className="min-w-0">
                    <p className="text-xs font-medium text-blue-800 dark:text-blue-200">
                      {label} verfügbar: {fmt(f.betrag)}
                    </p>
                    {f.notiz && <p className="text-[10px] text-blue-600 dark:text-blue-400 truncate">{f.notiz}</p>}
                  </div>
                  <button
                    onClick={() => verrechneMut.mutate(f.id)}
                    disabled={verrechneMut.isPending}
                    className="shrink-0 px-2.5 py-1 text-xs font-medium bg-blue-600 text-white rounded hover:bg-blue-700 disabled:opacity-40 transition-colors"
                  >
                    {verrechneMut.isPending ? '…' : 'Verrechnen'}
                  </button>
                </div>
              ))}
            </div>
          )
        })()}

        {/* Gutschrift mit offener Rechnung desselben Partners verrechnen (Issue #366) */}
        {istGutschriftMitZahlungsoption && (offeneZielRechnungen?.length ?? 0) > 0 && (
          <div className="space-y-1.5">
            {offeneZielRechnungen!.map((z) => {
              const zRest = Math.abs(parseFloat(z.brutto_gesamt) - parseFloat(z.bezahlt_betrag))
              return (
                <div key={z.id} className="flex items-center justify-between gap-2 p-2.5 bg-purple-50 dark:bg-purple-900/20 border border-purple-200 dark:border-purple-800 rounded-lg">
                  <div className="min-w-0">
                    <p className="text-xs font-medium text-purple-800 dark:text-purple-200">
                      {z.rechnungsnummer}: {formatEuro(zRest)} offen
                    </p>
                  </div>
                  <button
                    onClick={() => gutschriftVerrechnenMut.mutate(z.id)}
                    disabled={gutschriftVerrechnenMut.isPending}
                    className="shrink-0 px-2.5 py-1 text-xs font-medium bg-purple-600 text-white rounded hover:bg-purple-700 disabled:opacity-40 transition-colors"
                  >
                    {gutschriftVerrechnenMut.isPending ? '…' : 'Mit dieser Rechnung verrechnen'}
                  </button>
                </div>
              )
            })}
          </div>
        )}

        {/* Verknüpfte Zahlungen */}
        {rechnung.zahlungen_kette.length > 0 && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-2">
              Verknüpfte Journalbuchungen
            </p>
            <div className="space-y-1">
              {(() => {
                // Buchungen anderer Dokumente der Ersatzrechnungs-Kette (rechnung_id
                // weicht ab) werden nur angezeigt, nicht korrigiert - dafür das jeweils
                // andere Dokument öffnen.
                const istKorrigierbar = (z: ZahlungKompakt) =>
                  z.rechnung_id === rechnung.id && !z.ist_storno && !z.storniert

                const renderZeile = (z: ZahlungKompakt) => {
                  const istStorno = !!z.ist_storno
                  return (
                    <div key={z.id}>
                      <div className={`flex items-center justify-between text-sm rounded-lg px-3 py-2 ${istStorno ? 'bg-red-50 dark:bg-red-950/30' : 'bg-slate-50 dark:bg-slate-900'}`}>
                        <div>
                          <span className="font-mono text-xs text-slate-400 dark:text-slate-500 mr-2">{z.belegnr}</span>
                          <span className="text-slate-600 dark:text-slate-300">{formatDatum(z.datum)}</span>
                          <span className="ml-1.5 text-xs text-slate-400 dark:text-slate-500">{z.zahlungsart}</span>
                          {istStorno && <span className="ml-1.5 text-xs text-red-500">Storno</span>}
                        </div>
                        <div className="flex items-center gap-2">
                          <span className={`font-medium ${z.art === 'Einnahme' ? 'text-green-600' : 'text-red-600'}`}>
                            {parseFloat(z.brutto_betrag) < 0 ? '−' : (z.art === 'Ausgabe' ? '−' : '+')}{formatEuro(Math.abs(parseFloat(z.brutto_betrag)))}
                          </span>
                          {istKorrigierbar(z) && (
                            <button
                              onClick={() => { setKorrigiereZahlungId(z.id); setKorrigiereDatum(z.datum); setKorrigiereBetrag(String(Math.abs(parseFloat(z.brutto_betrag)))); setKorrigiereZahlungsart(z.zahlungsart) }}
                              title="Zahlung korrigieren (Datum/Betrag/Zahlungsart)"
                              className="text-slate-400 hover:text-blue-600"
                            >
                              <span className="material-symbols-outlined text-base">edit</span>
                            </button>
                          )}
                        </div>
                      </div>
                      {korrigiereZahlungId === z.id && (
                        <div className="flex flex-wrap items-center gap-2 mt-1.5 mb-1 px-3">
                          <DateInput
                            value={korrigiereDatum}
                            onChange={setKorrigiereDatum}
                            className="border border-slate-300 dark:border-slate-600 rounded-lg px-2 py-1 text-sm bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100"
                          />
                          <input
                            type="number"
                            step="0.01"
                            min="0"
                            value={korrigiereBetrag}
                            onChange={(e) => setKorrigiereBetrag(e.target.value)}
                            title="0 € nimmt die Zahlung zurück (Storno ohne Neubuchung)"
                            aria-label="Betrag (0 = Zahlung zurücknehmen)"
                            className="w-24 border border-slate-300 dark:border-slate-600 rounded-lg px-2 py-1 text-sm bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100"
                          />
                          {['Bar', 'Karte', 'Bank', 'PayPal', 'Privat'].includes(z.zahlungsart) && (
                            <select
                              value={korrigiereZahlungsart}
                              onChange={(e) => setKorrigiereZahlungsart(e.target.value)}
                              aria-label="Zahlungsart"
                              title="Das Storno läuft mit der alten Zahlungsart, die Neubuchung mit der neuen – die Kasse wird dabei automatisch berichtigt."
                              className="border border-slate-300 dark:border-slate-600 rounded-lg px-2 py-1 text-sm bg-white dark:bg-slate-800 text-slate-800 dark:text-slate-100"
                            >
                              <option value="Bar">Bar</option>
                              <option value="Karte">Karte</option>
                              <option value="Bank">Bank</option>
                              <option value="PayPal">PayPal</option>
                              {z.art === 'Ausgabe' && <option value="Privat">Privat bezahlt</option>}
                            </select>
                          )}
                          {/* Issue #690: Knöpfe rechtsbündig, bei schmalem Fenster in eigener Zeile */}
                          <div className="flex items-center gap-2 ml-auto">
                          <button
                            onClick={() => {
                              // Issue #567-Folgefund: 0 € = Zahlung zurücknehmen (nur Storno)
                              if (parseFloat(korrigiereBetrag.replace(',', '.')) === 0
                                && !window.confirm('Zahlung zurücknehmen? RechnungsFee bucht dafür ein Storno, eine neue Zahlung wird nicht angelegt. Die Rechnung ist danach um diesen Betrag wieder offen.')) return
                              korrigiereZahlungMutation.mutate()
                            }}
                            disabled={korrigiereZahlungMutation.isPending}
                            className="bg-blue-600 text-white rounded-lg px-3 py-1 text-xs font-medium hover:bg-blue-700 disabled:opacity-50"
                          >
                            Speichern
                          </button>
                          <button
                            onClick={() => setKorrigiereZahlungId(null)}
                            className="text-xs text-slate-500 dark:text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                          >
                            Abbrechen
                          </button>
                          </div>
                        </div>
                      )}
                    </div>
                  )
                }

                // Gruppierung: Original + Storno + ggf. Neu gehören zusammen (gruppe_id
                // zeigt auf die Wurzel-id; das Original selbst hat gruppe_id=null, daher
                // als Schlüssel z.gruppe_id ?? z.id verwenden - das Original landet dadurch
                // automatisch in derselben Gruppe wie seine Storno-/Neu-Buchungen).
                const gruppen = new Map<number, ZahlungKompakt[]>()
                for (const z of rechnung.zahlungen_kette) {
                  const rootId = z.gruppe_id ?? z.id
                  if (!gruppen.has(rootId)) gruppen.set(rootId, [])
                  gruppen.get(rootId)!.push(z)
                }

                return Array.from(gruppen.entries()).map(([rootId, mitglieder]) => {
                  if (mitglieder.length === 1) return renderZeile(mitglieder[0])

                  const sortiert = [...mitglieder].sort((a, b) => a.id - b.id)
                  const letztes = sortiert[sortiert.length - 1]
                  const istStorniert = !!letztes.ist_storno
                  const aktuell = istStorniert ? sortiert[0] : letztes
                  const aufgeklappt = aufgeklappteGruppen.has(rootId)

                  const toggle = () => setAufgeklappteGruppen(prev => {
                    const next = new Set(prev)
                    if (next.has(rootId)) next.delete(rootId); else next.add(rootId)
                    return next
                  })

                  return (
                    <div key={rootId}>
                      <button
                        onClick={toggle}
                        className="w-full flex items-center justify-between text-sm rounded-lg px-3 py-2 bg-slate-50 dark:bg-slate-900 hover:bg-slate-100 dark:hover:bg-slate-800 text-left"
                      >
                        <div className="flex items-center gap-1.5">
                          <span className="material-symbols-outlined text-base text-slate-400">
                            {aufgeklappt ? 'expand_more' : 'chevron_right'}
                          </span>
                          <span className="font-mono text-xs text-slate-400 dark:text-slate-500 mr-1">{aktuell.belegnr}</span>
                          <span className="text-slate-600 dark:text-slate-300">{formatDatum(aktuell.datum)}</span>
                          <span className="ml-1.5 text-xs text-slate-400 dark:text-slate-500">{aktuell.zahlungsart}</span>
                          <span className="ml-1.5 text-xs text-slate-400 dark:text-slate-500">
                            · {istStorniert ? 'storniert' : 'korrigiert'} ({mitglieder.length})
                          </span>
                        </div>
                        <span className={`font-medium ${istStorniert ? 'text-slate-400 line-through' : aktuell.art === 'Einnahme' ? 'text-green-600' : 'text-red-600'}`}>
                          {parseFloat(aktuell.brutto_betrag) < 0 ? '−' : (aktuell.art === 'Ausgabe' ? '−' : '+')}{formatEuro(Math.abs(parseFloat(aktuell.brutto_betrag)))}
                        </span>
                      </button>
                      {aufgeklappt && (
                        <div className="pl-5 mt-1 space-y-1">
                          {sortiert.map(renderZeile)}
                        </div>
                      )}
                    </div>
                  )
                })
              })()}
            </div>
          </div>
        )}

        {rechnung.typ === 'eingang' && rechnung.externe_belegnr && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1">Belegnr. Lieferant</p>
            <p className="text-sm text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2">{rechnung.externe_belegnr}</p>
          </div>
        )}

        {rechnung.typ === 'ausgang' && rechnung.kunden_bestellnummer && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1">Bestellnummer Kunde</p>
            <p className="text-sm text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2">{rechnung.kunden_bestellnummer}</p>
          </div>
        )}

        {rechnung.einleitungstext && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1">Einleitungstext</p>
            <p className="text-sm text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2 whitespace-pre-wrap">{rechnung.einleitungstext}</p>
          </div>
        )}

        {rechnung.bemerkung_erechnung && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1">Bemerkung E-Rechnung (BT-22)</p>
            <p className="text-sm text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2 whitespace-pre-wrap">{rechnung.bemerkung_erechnung}</p>
          </div>
        )}

        {rechnung.schlusstext && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1">Schlusstext</p>
            <p className="text-sm text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2 whitespace-pre-wrap">{rechnung.schlusstext}</p>
          </div>
        )}

        {rechnung.notizen && (
          <div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1">Notizen</p>
            <p className="text-sm text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2">{rechnung.notizen}</p>
          </div>
        )}

        {/* Beleg-Anhang – Eingangsrechnungen sowie importierte/extern erstellte Ausgangsrechnungen (Original) */}
        {(rechnung.typ === 'eingang' || !!rechnung.import_quelle) && <div>
          <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-2">Beleg</p>
          {rechnung.beleg ? (
            <div className="bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2.5 space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <button
                    onClick={_openBeleg}
                    className="text-sm text-blue-600 dark:text-blue-400 hover:underline truncate block text-left"
                    title={rechnung.beleg.original_name}
                  >
                    📄 {rechnung.beleg.original_name}
                  </button>
                  <span className="text-xs text-slate-400 dark:text-slate-500">
                    {rechnung.beleg.dateigroesse ? `${Math.round(rechnung.beleg.dateigroesse / 1024)} KB · ` : ''}
                    {rechnung.beleg.hochgeladen_am.slice(0, 10)}
                  </span>
                  {istXmlDatei(rechnung.beleg.mime_type, rechnung.beleg.original_name) && (
                    <button onClick={() => _openEInvoiceAnsicht(`/rechnungen/${rechnung.id}/beleg/ansicht`)}
                      className="ml-2 text-xs text-blue-600 dark:text-blue-400 hover:underline">
                      🧾 Lesbar anzeigen
                    </button>
                  )}
                  {/* Issue #610: Ansehen (dort drucken) und Speichern deutlich als Knöpfe */}
                  <div className="flex flex-wrap gap-2 mt-1.5">
                    <button
                      type="button"
                      onClick={() => istXmlDatei(rechnung.beleg!.mime_type, rechnung.beleg!.original_name)
                        ? _openEInvoiceAnsicht(`/rechnungen/${rechnung.id}/beleg/ansicht`)
                        : _openBeleg()}
                      className="px-2.5 py-1 text-xs border border-slate-300 dark:border-slate-600 rounded-lg text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-slate-800"
                      title="Im Anzeigefenster öffnen – dort kannst du auch drucken"
                    >
                      Ansehen / Drucken
                    </button>
                    <button
                      type="button"
                      onClick={() => { void speichereBeleg(rechnung.id, rechnung.beleg!.original_name).catch((e: Error) => alert(e.message)) }}
                      className="px-2.5 py-1 text-xs border border-slate-300 dark:border-slate-600 rounded-lg text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-slate-800"
                      title="Originaldatei speichern"
                    >
                      Speichern
                    </button>
                  </div>
                </div>
                {/* Issue #575: nach dem Finalisieren ist der Beleg festgeschrieben (GoBD) */}
                {belegFestgeschrieben ? (
                  <span className="shrink-0 text-xs text-slate-500 dark:text-slate-400" title="Festgeschrieben – Korrekturen über ein Storno">🔒</span>
                ) : (
                  <button
                    onClick={() => belegDeleteMutation.mutate()}
                    disabled={belegDeleteMutation.isPending}
                    className="shrink-0 text-xs text-red-500 dark:text-red-400 hover:text-red-700 dark:hover:text-red-300"
                    title="Beleg entfernen"
                  >
                    🗑
                  </button>
                )}
              </div>
              {belegFestgeschrieben && (
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Festgeschrieben – kann nicht mehr gelöscht oder ersetzt werden. Hochgeladen am{' '}
                  {new Date(rechnung.beleg.hochgeladen_am).toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' })}
                  {rechnung.beleg.sha256 && (
                    <>
                      {' · '}
                      <span className="font-mono" title={`SHA-256: ${rechnung.beleg.sha256}`}>
                        Prüfsumme {rechnung.beleg.sha256.slice(0, 12)}…
                      </span>
                    </>
                  )}
                </p>
              )}
              {rechnung.beleg.pdfa_verfuegbar && (
                <button
                  onClick={_openBelegPdfa}
                  className="text-xs text-emerald-600 dark:text-emerald-400 hover:underline"
                  title="GoBD-konforme PDF/A-3-Version öffnen"
                >
                  ✓ PDF/A-3 (GoBD-Archiv)
                </button>
              )}
            </div>
          ) : (
            <label className="flex items-center gap-2 cursor-pointer text-sm text-slate-500 dark:text-slate-400 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2.5 border border-dashed border-slate-300 dark:border-slate-600 hover:border-blue-400 dark:hover:border-blue-500 transition-colors">
              <span>📎</span>
              <span>{belegUploadMutation.isPending ? 'Wird hochgeladen…' : 'PDF oder Bild anhängen'}</span>
              <input
                type="file"
                accept={`application/pdf,image/jpeg,image/png,image/tiff${rechnung.typ === 'eingang' ? ',.xml' : ''}`}
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  if (f) belegUploadMutation.mutate(f)
                  e.target.value = ''
                }}
                disabled={belegUploadMutation.isPending}
              />
            </label>
          )}
          {belegFehler && (
            <p className="text-xs text-red-600 dark:text-red-400 mt-1">{belegFehler}</p>
          )}
        </div>}

        {/* ZUGFeRD-Anhänge – rechnungsbegleitende Dokumente, nur bei Entwürfen (Issue #383) */}
        {zeigZugferdAnhaenge && <div>
          <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-2">ZUGFeRD-Anhänge</p>
          <div className="space-y-1.5">
            {zugferdAnhaenge.map((a) => (
              <div key={a.id} className="flex items-center justify-between gap-2 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2">
                <span className="text-sm text-slate-600 dark:text-slate-300 truncate" title={a.beleg.original_name}>
                  📎 {a.beleg.original_name}
                </span>
                <button
                  onClick={() => zugferdAnhangDeleteMutation.mutate(a.id)}
                  disabled={zugferdAnhangDeleteMutation.isPending}
                  className="shrink-0 text-xs text-red-500 dark:text-red-400 hover:text-red-700 dark:hover:text-red-300"
                  title="Anhang entfernen"
                >
                  🗑
                </button>
              </div>
            ))}
            <label className="flex items-center gap-2 cursor-pointer text-sm text-slate-500 dark:text-slate-400 bg-slate-50 dark:bg-slate-900 rounded-lg px-3 py-2.5 border border-dashed border-slate-300 dark:border-slate-600 hover:border-blue-400 dark:hover:border-blue-500 transition-colors">
              <span>📎</span>
              <span>{zugferdAnhangUploadMutation.isPending ? 'Wird hochgeladen…' : 'Dokument anhängen (z. B. Stundennachweis, Vertrag)'}</span>
              <input
                type="file"
                accept="application/pdf,image/jpeg,image/png,image/tiff"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  if (f) zugferdAnhangUploadMutation.mutate(f)
                  e.target.value = ''
                }}
                disabled={zugferdAnhangUploadMutation.isPending}
              />
            </label>
          </div>
          {zugferdAnhangFehler && (
            <p className="text-xs text-red-600 dark:text-red-400 mt-1">{zugferdAnhangFehler}</p>
          )}
        </div>}
      </div>

      {/* Aktionen */}
      <div className="p-5 border-t border-slate-100 dark:border-slate-700 space-y-2">
        {hatZahlungsoption && (
          <button
            onClick={() => setZahlungsDialog(true)}
            className="w-full py-2.5 text-sm font-medium bg-blue-600 text-white rounded-xl hover:bg-blue-700 transition-colors"
          >
            {rechnung.dokument_typ === 'Gutschrift' ? 'Rückerstattung buchen'
              : Math.abs(restbetrag) <= 0.004 ? 'Mahngebühr/Zinsen nachbuchen'
              : rechnung.typ === 'ausgang' ? 'Zahlung kassieren' : 'Zahlung buchen'}
            {rechnung.zahlungsstatus === 'teilweise' && ` (Restbetrag ${formatEuro(Math.abs(restbetrag))})`}
            {Math.abs(restbetrag) <= 0.004 && offeneMahngebuehr > 0.004 && ` (${formatEuro(offeneMahngebuehr)} offen)`}
          </button>
        )}
        {rechnung.ist_entwurf && (
          <>
            <button
              onClick={onEdit}
              className="w-full py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-xl hover:bg-slate-50 dark:hover:bg-slate-700 dark:text-slate-300 transition-colors"
            >
              Bearbeiten
            </button>
            <button
              onClick={onDelete}
              className="w-full py-2 text-sm text-red-600 dark:text-red-400 border border-red-200 dark:border-red-800 rounded-xl hover:bg-red-50 dark:hover:bg-red-950 transition-colors"
            >
              Entwurf löschen
            </button>
          </>
        )}
      </div>

      {zahlungsDialog && (
        <ZahlungsDialog
          rechnung={rechnung}
          offeneMahngebuehr={offeneMahngebuehr}
          onClose={() => setZahlungsDialog(false)}
          onSuccess={(result) => { setZahlungsDialog(false); onZahlungErfasst?.(result.rechnung) }}
        />
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Einheit-Combo (Select + Freitext-Fallback)
// ---------------------------------------------------------------------------

const EINHEITEN = ['Stück', 'Pack', 'Set', 'Lizenz', 'Stunde', 'Tag', 'Monat', 'Pauschal', 'km', 'm²']

function EinheitZelle({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const istBekannt = EINHEITEN.includes(value)
  const [freitext, setFreitext] = useState(!istBekannt)

  // Wenn der Wert von außen auf einen bekannten zurückgesetzt wird (z.B. Formular-Reset) -
  // State beim Prop-Wechsel direkt im Rendern anpassen statt per Effekt (kein Zusatz-Render)
  const [vorherigerWert, setVorherigerWert] = useState(value)
  if (value !== vorherigerWert) {
    setVorherigerWert(value)
    if (EINHEITEN.includes(value)) setFreitext(false)
  }

  if (freitext) {
    return (
      <div className="flex items-center gap-0.5">
        <input
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="w-full border-0 outline-none bg-transparent text-slate-700 dark:text-slate-200 min-w-0"
          placeholder="Einheit"
        />
        <button
          type="button"
          title="Zur Liste zurück"
          onClick={() => { setFreitext(false); onChange('Stück') }}
          className="text-slate-300 hover:text-slate-500 shrink-0 leading-none"
        >
          ↩
        </button>
      </div>
    )
  }

  return (
    <select
      value={value}
      onChange={(e) => {
        if (e.target.value === '__freitext__') {
          setFreitext(true)
          onChange('')
        } else {
          onChange(e.target.value)
        }
      }}
      className="w-full border-0 outline-none bg-transparent text-slate-700 dark:text-slate-200 cursor-pointer"
    >
      {EINHEITEN.map((e) => <option key={e} value={e}>{e}</option>)}
      <option value="__freitext__">Freitext…</option>
    </select>
  )
}


// ---------------------------------------------------------------------------
// ---------------------------------------------------------------------------
// Rechnungs-Formular
// ---------------------------------------------------------------------------

type Positionszeile = {
  beschreibung: string
  menge: string
  einheit: string
  netto: string
  ust_satz: string
  rabatt_prozent?: string
  rabatt_betrag?: string  // Issue #713: € auf die ganze Position
  artikel_id?: number
  kategorie_id?: string  // nur Eingang, per-Position-Kategorie
  differenzbesteuerung?: boolean
  art_lager_aktiv?: boolean
  art_bestand?: string
  art_minusbestand_erlaubt?: boolean
  art_typ?: ArtikelTyp  // Artikel-Typ (artikel/dienstleistung/fremdleistung) - fuer ig.Lieferung/Reverse-Charge-Erkennung
  abschlag_rechnung_id?: number  // Issue #419: markiert eine automatisch generierte Abzugszeile
  leistungsdatum?: string  // Issue #594: Leistungsdatum der Position (JJJJ-MM-TT)
  leistung_von_abschlag_id?: number  // Issue #419: markiert eine aus der Abschlagsrechnung übernommene Leistungsposition (nur Frontend, verhindert doppeltes Übernehmen - wird nicht ans Backend gesendet)
}

const leerPosition = (defaultUst = '19'): Positionszeile => ({
  beschreibung: '',
  menge: '1',
  einheit: '',
  netto: '',
  ust_satz: defaultUst,
  rabatt_prozent: '',
  artikel_id: undefined,
  kategorie_id: undefined,
  differenzbesteuerung: false,
})

function RechnungForm({
  typ,
  initial,
  prefillFromAnalyse,
  initialDokumentTyp,
  vorKundeId,
  onSave,
  onCancel,
}: {
  typ: 'eingang' | 'ausgang'
  initial?: Rechnung
  prefillFromAnalyse?: AnalyseErgebnis
  initialDokumentTyp?: 'Lieferschein' | 'Abschlagsrechnung'
  vorKundeId?: string
  onSave: (data: RechnungCreate) => void
  onCancel: () => void
}) {
  const pf = prefillFromAnalyse?.felder
  const pfRing = (key: string) => pf?.konfidenz?.[key] === 'warnung' ? 'ring-2 ring-amber-400 rounded-lg' : ''
  const [zeigeValidierung, setZeigeValidierung] = useState(false)
  const fehlerRing = (fehlt: boolean) => (zeigeValidierung && fehlt) ? 'ring-2 ring-red-500 rounded-lg' : ''
  const formatLabel: Record<string, string> = {
    zugferd: 'ZUGFeRD', xrechnung: 'XRechnung', pdf: 'PDF', unbekannt: 'Unbekannt', xml: 'XML',
  }
  const { data: kunden } = useQuery({ queryKey: ['kunden'], queryFn: getKunden })
  const { data: lieferanten } = useQuery({ queryKey: ['lieferanten'], queryFn: getLieferanten })
  const { data: kategorien } = useQuery({ queryKey: ['kategorien', 'aktiv'], queryFn: () => getKategorien(true) })
  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 10 })
  const { data: ustSaetze = [] } = useQuery({ queryKey: ['ust-saetze'], queryFn: getUstSaetze, staleTime: 1000 * 60 * 10 })
  const [katModus, setKatModus] = useState<KontorahmenModus>(getKontorahmenModus)
  useEffect(() => {
    const h = (e: StorageEvent) => { if (e.key === KONTORAHMEN_LS_KEY) setKatModus((e.newValue ?? '') as KontorahmenModus) }
    window.addEventListener('storage', h)
    return () => window.removeEventListener('storage', h)
  }, [])

  const istKleinunternehmer = unternehmen?.ist_kleinunternehmer ?? false
  // §19 UStG betrifft nur die eigenen Ausgangsrechnungen - bei einer Eingangsrechnung ist der
  // USt-Satz des Lieferanten real, nur der Vorsteuerabzug entfällt (Issue #397).
  const sperreUstAufNull = istKleinunternehmer && typ === 'ausgang'
  const aktiveSaetze = ustSaetze.filter((s) => s.ist_aktiv)
  const defaultUstGlobal = sperreUstAufNull
    ? '0'
    : (ustSaetze.find((s) => s.ist_default)?.satz
        ? String(parseFloat(ustSaetze.find((s) => s.ist_default)!.satz))
        : '19')

  const [rechnungsnummer, setRechnungsnummer] = useState(initial?.rechnungsnummer ?? '')
  const [datum, setDatum] = useState(pf?.datum ?? initial?.datum ?? heuteIso())
  // Issue #663: Leistungsdatum/-zeitraum aus einer importierten E-Rechnung vorbelegen
  const [leistungVon, setLeistungVon] = useState(initial?.leistung_von ?? initial?.datum ?? pf?.leistung_von ?? pf?.datum ?? heuteIso())
  const [leistungBis, setLeistungBis] = useState(initial?.leistung_bis ?? (initial ? '' : pf?.leistung_bis ?? ''))
  const [leistungManuell, setLeistungManuell] = useState(
    !!(initial?.leistung_von && initial.leistung_von !== initial.datum)
    || (!initial && !!(pf?.leistung_bis || (pf?.leistung_von && pf.leistung_von !== pf.datum)))
  )
  const [leistungZeitraum, setLeistungZeitraum] = useState(!!(initial?.leistung_bis) || (!initial && !!pf?.leistung_bis))
  const zahlungsziel = unternehmen?.standard_zahlungsziel ?? 14
  const [skontoProzent, setSkontoProzent] = useState<string>(
    initial?.skonto_prozent != null ? String(initial.skonto_prozent) : ''
  )
  const [skontoTage, setSkontoTage] = useState<string>(
    initial?.skonto_tage != null ? String(initial.skonto_tage) : ''
  )
  const [rechnungRabattModus, setRechnungRabattModus] = useState<'prozent' | 'betrag'>(
    initial?.rabatt_betrag && parseFloat(String(initial.rabatt_betrag)) > 0 ? 'betrag' : 'prozent'
  )
  const [rechnungRabatt, setRechnungRabatt] = useState<string>(
    initial?.rabatt_betrag && parseFloat(String(initial.rabatt_betrag)) > 0
      ? String(parseFloat(String(initial.rabatt_betrag)))
      : initial?.rabatt_prozent && parseFloat(String(initial.rabatt_prozent)) > 0
        ? String(parseFloat(String(initial.rabatt_prozent)))
        : ''
  )
  const [faelligAm, setFaelligAm] = useState(() => {
    if (pf?.faellig_am) return pf.faellig_am
    if (initial?.faellig_am) return initial.faellig_am
    if (initial) return ''
    if (prefillFromAnalyse) return ''  // Import ohne Fälligkeit → leer lassen
    // Standard-Zahlungsziel explizit 0 = in den Einstellungen deaktiviert (kein eigenes
    // Ein/Aus-Feld dafür vorhanden) - dann keine Fälligkeit vorschlagen statt "fällig heute"
    // (0 Tage), siehe Issue #411. undefined/null (nie gespeichert) fällt weiterhin auf 14.
    if (unternehmen?.standard_zahlungsziel === 0) return ''
    const d = new Date(heuteIso())
    d.setDate(d.getDate() + (unternehmen?.standard_zahlungsziel ?? 14))
    return d.toISOString().slice(0, 10)
  })
  const [partnerId, setPartnerId] = useState<string>(
    typ === 'ausgang'
      ? String(initial?.kunde_id ?? vorKundeId ?? '')
      : String(initial?.lieferant_id ?? '')
  )
  const [partnerFreitext, setPartnerFreitext] = useState(
    pf?.lieferant_name ?? initial?.partner_freitext ?? ''
  )
  // Issue #438: erkannte Lieferantenadresse aus dem Import vorbelegen ("Musterweg 12a" → Straße + Nr.)
  const pfStrasse = (() => {
    const s = pf?.lieferant_strasse?.trim() ?? ''
    const m = s.match(/^(.*?\D)\s*(\d+\s*[a-zA-Z]?(?:\s*[-/]\s*\d+\s*[a-zA-Z]?)?)$/)
    return m && !/^postfach/i.test(s) ? [m[1].trim(), m[2].replace(/\s+/g, '')] : [s, '']
  })()
  const [partnerStrasse, setPartnerStrasse] = useState(initial?.partner_strasse ?? pfStrasse[0])
  const [partnerHausnummer, setPartnerHausnummer] = useState(initial?.partner_hausnummer ?? pfStrasse[1])
  const [partnerPlz, setPartnerPlz] = useState(initial?.partner_plz ?? pf?.lieferant_plz ?? '')
  const [partnerOrt, setPartnerOrt] = useState(initial?.partner_ort ?? pf?.lieferant_ort ?? '')
  const [partnerLand, setPartnerLand] = useState(initial?.partner_land ?? '')
  const [kategorieId, setKategorieId] = useState<string>(String(initial?.kategorie_id ?? ''))
  const [showNeuKategorieForm, setShowNeuKategorieForm] = useState(false)
  const [showNeuLieferant, setShowNeuLieferant] = useState(false)
  const [showNeuKunde, setShowNeuKunde] = useState(false)
  const [showNeuArtikel, setShowNeuArtikel] = useState(false)
  const [notizen, setNotizen] = useState(initial?.notizen ?? '')
  const [einleitungstext, setEinleitungstext] = useState(initial?.einleitungstext ?? '')
  const [schlusstext, setSchlusstext] = useState(initial?.schlusstext ?? '')
  const [externeBelegnr, setExterneBelegnr] = useState(pf?.externe_belegnr ?? initial?.externe_belegnr ?? '')
  // Issue #503/#617: Aufteilung auf eine zweite Kategorie (leer = Privatentnahme)
  const [privatanteil, setPrivatanteil] = useState<string>(
    initial?.aufteilung_prozent ? String(parseFloat(initial.aufteilung_prozent)) : '',
  )
  const [aufteilungZiel, setAufteilungZiel] = useState<string>(
    initial?.aufteilung_kategorie_id ? String(initial.aufteilung_kategorie_id) : '',
  )
  const [kundenBestellnummer, setKundenBestellnummer] = useState(initial?.kunden_bestellnummer ?? '')
  const [bemerkungErechnung, setBemerkungErechnung] = useState(initial?.bemerkung_erechnung ?? '')
  const [paketId, setPaketId] = useState(initial?.dokumentenpaket_id?.toString() ?? '')
  const { data: pakete } = useQuery({ queryKey: ['dokumentenpakete'], queryFn: getDokumentenPakete, enabled: typ === 'ausgang' })
  const [externErstellt, setExternErstellt] = useState(false)
  const [positionen, setPositionen] = useState<Positionszeile[]>(() => {
    if (prefillFromAnalyse?.positionen?.length) {
      return prefillFromAnalyse.positionen.map((p) => ({
        beschreibung: p.artikel_nr ? `${p.artikel_nr} ${p.beschreibung}` : p.beschreibung,
        menge: String(parseFloat(p.menge)),
        einheit: p.einheit || 'Stück',
        netto: p.netto,
        ust_satz: p.ust_satz,
      }))
    }
    if (initial?.positionen?.length) {
      return initial.positionen.map((p) => ({
        beschreibung: p.beschreibung,
        menge: String(parseFloat(p.menge)),
        einheit: p.einheit,
        // p.netto = Original-Einzelpreis vor Rabatt, so wie ursprünglich eingegeben - Bedeutung
        // (Netto oder Brutto) richtet sich nach initial.eingabemodus. Kein eigener Umrechnungs-
        // schritt mehr (Issue #332: Formular zeigt nur noch, was gespeichert ist).
        netto: Math.abs(parseFloat(p.netto)).toFixed(2).replace('.', ','),  // abs() für alte Gutschrift-Einträge
        ust_satz: String(parseFloat(p.ust_satz)),
        ...rabattAusPosition(p),
        artikel_id: p.artikel_id ?? undefined,
        kategorie_id: p.kategorie_id != null ? String(p.kategorie_id) : undefined,
        differenzbesteuerung: p.differenzbesteuerung ?? false,
        art_typ: (p.artikel_typ as ArtikelTyp | null) ?? undefined,
        leistungsdatum: p.leistungsdatum ?? '',
        // Issue #606: Abzugszeile einer verrechneten Abschlagsrechnung bleibt markiert - sonst
        // speichert das Formular sie als normale Minus-Position und gibt den Abschlag wieder frei
        abschlag_rechnung_id: p.abschlag_rechnung_id ?? undefined,
      }))
    }
    // Plain-PDF-Prefill: Brutto/Netto-Betrag und USt-Satz aus Texterkennung vorfüllen
    const pos = leerPosition(pf?.ust_satz ?? defaultUstGlobal)
    if (pf?.gesamt_brutto) pos.netto = pf.gesamt_brutto
    else if (pf?.gesamt_netto) pos.netto = pf.gesamt_netto
    return [pos]
  })
  // Während der Bearbeitung den vollen eingegebenen/exakten Wert zeigen, sonst gerundet auf
  // 2 Nachkommastellen (nur die Anzeige - der Wert selbst bleibt für die Berechnung exakt).
  const [editingPreisIdx, setEditingPreisIdx] = useState<number | null>(null)
  const [eingabeModus, setEingabeModus] = useState<'netto' | 'brutto'>(
    initial?.eingabemodus
      ? initial.eingabemodus
      : prefillFromAnalyse?.positionen_modus === 'brutto'
        ? 'brutto'
        : prefillFromAnalyse?.positionen?.length
          ? 'netto'
          : pf?.gesamt_netto && !pf?.gesamt_brutto ? 'netto' : 'brutto'
  )
  const dokumentTyp: 'Rechnung' | 'Lieferschein' | 'Abschlagsrechnung' =
    (initial?.dokument_typ === 'Lieferschein' ? 'Lieferschein'
      : initial?.dokument_typ === 'Abschlagsrechnung' ? 'Abschlagsrechnung'
      : initialDokumentTyp) ?? 'Rechnung'
  const [lieferadresseId, setLieferadresseId] = useState<string>(
    initial?.lieferadresse_id ? String(initial.lieferadresse_id) : ''
  )
  // Issue #495: Rechnungsadresse (Filiale statt Stammanschrift) bei Rechnung/Abschlag – der
  // Lieferschein trägt den Wert aus Angebot/Auftrag nur zur Rechnung weiter
  const [empfaengerId, setEmpfaengerId] = useState<string>(
    initial?.empfaenger_adresse_id ? String(initial.empfaenger_adresse_id) : ''
  )
const kundeIdNum = partnerId ? parseInt(partnerId) : null
  const { data: lieferadressen = [] } = useQuery({
    queryKey: ['lieferadressen', kundeIdNum],
    queryFn: () => getLieferadressen(kundeIdNum!),
    enabled: dokumentTyp === 'Lieferschein' && !!kundeIdNum,
  })

  // Standard-Lieferadresse vorauswählen, wenn nicht bereits explizit gesetzt
  useEffect(() => {
    if (initial?.lieferadresse_id || lieferadresseId) return
    const standard = lieferadressen.find(la => la.ist_standard)
    if (standard) setLieferadresseId(String(standard.id))
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lieferadressen])

  // Issue #419 Phase 2: offene Abschlagsrechnungen des gewählten Kunden, zur Verrechnung in
  // dieser Schlussrechnung - nur bei normalen Ausgangsrechnungen, nicht bei Lieferschein o.ä.
  // Leistungszeitraum nur übergeben, wenn er für DIESE Rechnung bewusst gesetzt wurde (nicht der
  // reine Default "= Rechnungsdatum") - ein Kunde kann mehrere parallele Projekte mit je eigenem
  // Abschlag/Schlussrechnung-Zyklus haben, sonst würde der Picker alle offenen Abschläge dieses
  // Kunden zeigen, auch aus einem völlig anderen Projekt.
  const hatEigenenLeistungszeitraum = leistungManuell || leistungZeitraum
  const { data: offeneAbschlaege = [] } = useQuery({
    queryKey: ['offene-abschlaege', kundeIdNum, hatEigenenLeistungszeitraum ? leistungVon : null, hatEigenenLeistungszeitraum ? leistungBis : null],
    queryFn: () => getOffeneAbschlaege(
      kundeIdNum!,
      hatEigenenLeistungszeitraum ? leistungVon : undefined,
      hatEigenenLeistungszeitraum ? leistungBis : undefined,
    ),
    enabled: dokumentTyp === 'Rechnung' && typ === 'ausgang' && !!kundeIdNum && !!unternehmen?.abschlagsrechnungen_aktiv,
  })
  const verrechneteAbschlagIds = new Set(
    positionen.filter(p => p.abschlag_rechnung_id).map(p => p.abschlag_rechnung_id!)
  )

  function abschlagVerrechnen(abschlag: OffenerAbschlag) {
    // Issue #419 Phase 2b: der Abzug richtet sich nach dem TATSÄCHLICH GEZAHLTEN Betrag
    // (abschlag.bezahlt_je_satz, vom Backend bereits korrekt je USt-Satz verteilt), nicht nach
    // dem Rechnungsbetrag der Abschlagsrechnung - deckt Unter- und Überzahlung einheitlich ab.
    const beschreibung = `Abzgl. Abschlagsrechnung ${abschlag.rechnungsnummer} vom ${formatDatum(abschlag.datum)}`
    // bezahlt_je_satz kennt nur Satz + Betrag, keine Einheit (ist über Satz-Gruppen hinweg
    // aggregiert) - die Einheit der Abschlagsrechnung selbst übernehmen (im Regelfall eine
    // einzige Position/Einheit pro Abschlagsrechnung).
    const einheit = abschlag.positionen[0]?.einheit || ''
    const jeSatz = abschlag.bezahlt_je_satz ?? []
    const neuePositionen: Positionszeile[] = jeSatz.length > 0
      ? jeSatz.map(({ ust_satz, brutto }) => {
          const satzNum = parseFloat(ust_satz)
          const nettoWert = satzNum > 0 ? parseFloat(brutto) * 100 / (100 + satzNum) : parseFloat(brutto)
          return {
            beschreibung,
            menge: '-1',
            einheit,
            netto: eingabeModus === 'brutto' ? brutto : String(nettoWert),
            ust_satz,
            abschlag_rechnung_id: abschlag.id,
          }
        })
      // Noch gar nicht bezahlte Abschlagsrechnung: kein Abzug (nichts gezahlt, nichts zu
      // verrechnen), aber trotzdem eine Markierungs-Position mit menge=0, damit die
      // Abschlagsrechnung über abschlag_rechnung_id als verrechnet erkannt wird und nicht
      // nochmal in einer anderen Schlussrechnung ausgewählt werden kann.
      : [{
          beschreibung: `${beschreibung} (noch nicht bezahlt)`,
          menge: '0',
          einheit,
          netto: '0',
          ust_satz: defaultUstGlobal,
          abschlag_rechnung_id: abschlag.id,
        }]

    // Issue #419: Original-Position(en) DIESER Abschlagsrechnung als Ausgangspunkt für die
    // tatsächliche Leistung übernehmen (Nutzer-Erwartung) - bei unverändertem Projektumfang
    // entspricht die Schlussrechnung genau dem, was ursprünglich per Abschlag abgerechnet
    // wurde; frei editierbar. leistung_von_abschlag_id markiert die Herkunft (nur Frontend) -
    // verhindert, dass dieselbe Abschlagsrechnung beim erneuten An-/Abwählen doppelt übernommen
    // wird, erlaubt aber JEDER weiteren, anderen Abschlagsrechnung ihre eigene Leistung
    // beizutragen (z.B. zweite Abschlagsrechnung zu einem bereits befüllten Entwurf).
    const bereitsUebernommen = positionen.some(p => p.leistung_von_abschlag_id === abschlag.id)
    const leistungsPositionen: Positionszeile[] = bereitsUebernommen ? [] : abschlag.positionen.map(pos => ({
      beschreibung: pos.beschreibung,
      menge: pos.menge,
      einheit: pos.einheit,
      netto: pos.netto,
      ust_satz: pos.ust_satz,
      // Issue #616: Leistungsdatum der Position (#594) mit übernehmen - sonst stand im PDF der
      // Leistungszeitraum der Schlussrechnung statt des Datums aus der Abschlagsrechnung
      leistungsdatum: pos.leistungsdatum ?? '',
      leistung_von_abschlag_id: abschlag.id,
    }))
    // Die leere Default-Zeile (noch unberührter Entwurf) entfernen statt danebenzustellen,
    // sonst bleibt eine leere Positionszeile neben der übernommenen Leistung übrig.
    setPositionen(prev => [
      ...prev.filter(p => p.beschreibung.trim() || p.netto.trim()),
      ...leistungsPositionen,
      ...neuePositionen,
    ])
  }

  function abschlagEntfernen(abschlagId: number) {
    setPositionen(prev => prev.filter(p => p.abschlag_rechnung_id !== abschlagId))
  }

  // Netto-Modus automatisch aktivieren wenn Firmenkunde gewählt wird (B2B)
  useEffect(() => {
    if (typ !== 'ausgang' || !!initial || !partnerId) return
    const kunde = kunden?.find(k => k.id === parseInt(partnerId))
    if (!kunde?.firmenname?.trim()) return
    const preiseNochLeer = positionen.every(p => !p.netto.trim())
    if (preiseNochLeer) setEingabeModus('netto')
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [partnerId, kunden])

  // Schnellmodus: einfache Betragseingabe für Eingangsrechnungen
  // Standard ist aufgeschlüsselter Modus – Schnellmodus nur bei Bearbeitung bestehender 1-Positions-Rechnungen
  const [schnellmodus, setSchnellmodus] = useState(
    typ === 'eingang' &&
    !!initial && initial.positionen.length <= 1 &&
    (prefillFromAnalyse?.positionen?.length ?? 0) <= 1
  )

  const partnerListe = typ === 'ausgang' ? (kunden ?? []) : (lieferanten ?? [])
  const ausgewaehlterKunde = typ === 'ausgang' && !!partnerId
    ? kunden?.find((k) => String(k.id) === partnerId)
    : undefined
  const ausgewaehlterKundeGesperrt = !!ausgewaehlterKunde?.mahnung_gesperrt
  const ausgewaehlterKundeWarnung = !ausgewaehlterKundeGesperrt && !!ausgewaehlterKunde?.mahnung_warnung

  // Lieferant aus Analyse-Prefill setzen:
  // 1. Backend-Vorschlag (lieferant_vorschlaege[0]) hat Vorrang – das Backend normalisiert
  //    OCR-Artefakte (z.B. "GimbH" → GmbH) bereits korrekt per Fuzzy-Matching.
  // 2. Fallback: einfacher includes()-Vergleich über den erkannten Namen.
  useEffect(() => {
    if (!prefillFromAnalyse || !lieferanten?.length) return

    // Backend-Vorschlag direkt übernehmen (beste Qualität)
    const vorschlagId = prefillFromAnalyse.lieferant_vorschlaege?.[0]?.id
    if (vorschlagId) {
      const found = lieferanten.find((l) => l.id === vorschlagId)
      if (found) {
        setPartnerId(String(found.id))
        setPartnerFreitext('')
        return
      }
    }

    // Fallback: einfacher Namensvergleich
    if (!pf?.lieferant_name) return
    const name = pf.lieferant_name.toLowerCase()
    const match = lieferanten.find(
      (l) => (l.firmenname || `${l.vorname ?? ''} ${l.nachname ?? ''}`).toLowerCase().includes(name)
        || name.includes((l.firmenname || '').toLowerCase())
    )
    if (match?.id) {
      setPartnerId(String(match.id))
      setPartnerFreitext('')
    }
  }, [lieferanten])

  // Default-Kategorie vorwählen (nur neue Rechnung, nicht beim Bearbeiten)
  useEffect(() => {
    if (!kategorien || initial) return
    if (typ === 'ausgang') {
      // Issue #367: "Kleinunternehmer-Einnahmen" existiert seit Commit c8ce4d5 nicht mehr
      // (Duplikat entfernt zugunsten von "Betriebseinnahmen (0%)") - Referenz hier nie
      // nachgezogen, dadurch bekam eine neue Ausgangsrechnung für Kleinunternehmer nie eine
      // Default-Kategorie vorausgewählt.
      const defaultName = istKleinunternehmer ? 'Betriebseinnahmen (0%)' : 'Betriebseinnahmen'
      const kat = kategorien.find((k) => k.name === defaultName)
      if (kat) setKategorieId(String(kat.id))
    }
    // Eingang: keine Default-Kategorie (zu vielfältig)
  }, [kategorien, istKleinunternehmer, typ, initial])

  // Skonto aus Kunde/Unternehmen vorbelegen (nur neue Ausgangsrechnungen)
  useEffect(() => {
    if (initial || typ !== 'ausgang') return
    if (partnerId && kunden) {
      const k = kunden.find((c) => String(c.id) === partnerId)
      if (k && k.skonto_prozent != null) {
        setSkontoProzent(String(k.skonto_prozent))
        setSkontoTage(String(k.skonto_tage ?? ''))
        return
      }
    }
    if (unternehmen?.standard_skonto_prozent != null) {
      setSkontoProzent(String(unternehmen.standard_skonto_prozent))
      setSkontoTage(String(unternehmen.standard_skonto_tage ?? ''))
    } else {
      setSkontoProzent('')
      setSkontoTage('')
    }
  }, [partnerId, kunden, unternehmen, initial, typ])

  // Reverse Charge (§13b UStG, Dienstleistung) und innergemeinschaftliche Lieferung (§4 Nr. 1b
  // UStG, Ware) an EU-Unternehmer - schließen sich gegenseitig aus, ein Rechnungs-weites Flag
  // kann keine gemischte Ware+Dienstleistungs-Rechnung abbilden (Issue #316: bei echtem Mischfall
  // zwei Rechnungen erstellen). Die Kundendaten-Bedingung ist für beide identisch; ob es sich um
  // Ware oder Dienstleistung handelt, wird aus dem Artikel-Typ der Positionen abgeleitet
  // (art_typ) - bei gemischten oder fehlenden Artikeldaten wird keines der beiden vorgeschlagen.
  // Auto-Vorschlag nur bei neuen Ausgangsrechnungen und solange die Nutzerin keines der beiden
  // Häkchen selbst angefasst hat - danach hat die manuelle Wahl Vorrang (kein stilles
  // Zurücksetzen beim Wechseln von Kunde/Positionen, analog zu Issue #309).
  const [istReverseCharge, setIstReverseCharge] = useState(initial?.ist_reverse_charge ?? false)
  const [istEuLieferung, setIstEuLieferung] = useState(initial?.ist_eu_lieferung ?? false)
  const [istDrittlandLeistung, setIstDrittlandLeistung] = useState(initial?.ist_drittland_leistung ?? false)
  const [istAusfuhrlieferung, setIstAusfuhrlieferung] = useState(initial?.ist_ausfuhrlieferung ?? false)
  // Migration 221: § 13b im Inland (Bauleistungen, Gebäudereinigung) - Kunde schuldet die Steuer
  const [istRcInland, setIstRcInland] = useState(initial?.ist_rc_inland ?? false)
  const [sonderfallManuell, setSonderfallManuell] = useState(false)
  // Issue #492: steuerfreie Leistung nach § 4 UStG - bei neuen Rechnungen vorbelegt, wenn in den
  // Stammdaten ein Befreiungsgrund steht (Unternehmensdaten laden asynchron → per Effekt)
  const [steuerfrei4, setSteuerfrei4] = useState<boolean>(initial?.steuerfrei_4 ?? false)
  const [steuerfrei4Manuell, setSteuerfrei4Manuell] = useState(false)
  const befreiung4 = STEUERBEFREIUNGEN_4.find((s) => s.wert === unternehmen?.steuerbefreiung_4)
  useEffect(() => {
    if (initial || steuerfrei4Manuell || typ !== 'ausgang' || dokumentTyp === 'Lieferschein') return
    setSteuerfrei4(!!befreiung4)
  }, [befreiung4, initial, steuerfrei4Manuell, typ, dokumentTyp])
  // Checkboxen nur einblenden wenn Kunde + Unternehmen überhaupt für ig. Lieferung/Reverse
  // Charge in Frage kommen (gültige USt-IdNr. beidseitig, Kunde in anderem EU-Land) - sonst
  // sehen Nutzer:innen ohne EU-Geschäft zwei Häkchen die sie nie brauchen (Issue #316-Feedback).
  // Ausnahme: ist eines der Flags bereits aktiv (z.B. Kunde nachträglich geändert), bleibt es
  // sichtbar, damit man es sieht/abwählen kann statt dass es "unsichtbar" aktiv bleibt.
  const kunde = kunden?.find((k) => String(k.id) === partnerId)
  // Folge Issue #464: Dienstleistungen an Unternehmer im Ausland (Reverse Charge EU, Drittland)
  // sind auch für Kleinunternehmer möglich - Leistungsort beim Empfänger, § 19 betrifft sie nicht.
  // Steuerfreie Lieferungen (ig. Lieferung, Ausfuhr) gibt es bei § 19 dagegen nicht.
  const kundeEuDienstleistungFaehig = !!(
    unternehmen?.ust_idnr?.trim() &&
    kunde?.ust_idnr?.trim() &&
    kunde.land && kunde.land !== 'DE' && istEuLand(kunde.land)
  )
  const kundeEuFaehig = kundeEuDienstleistungFaehig && !istKleinunternehmer
  // Drittland-Dienstleistung (§3a Abs. 2 UStG, Issue #315): anders als bei EU keine USt-IdNr./
  // VIES-Prüfung möglich - stattdessen genügt die im Kundenstamm hinterlegte ausländische
  // Steuer-/Unternehmens-ID (steuernummer_ausland) als Signal "Kunde ist Unternehmer".
  const kundeDrittlandFaehig = !!(
    kunde?.steuernummer_ausland?.trim() &&
    kunde.land && kunde.land !== 'DE' && !istEuLand(kunde.land)
  )
  // Ausfuhrlieferung (§4 Nr. 1a i.V.m. §6 UStG, Issue #323): anders als bei der Drittland-
  // Dienstleistung gilt hier KEINE Unternehmer-Voraussetzung - auch Privatkunden im Drittland
  // koennen steuerfrei beliefert werden, daher hier kein steuernummer_ausland-Erfordernis.
  const kundeAusfuhrFaehig = !!(
    !istKleinunternehmer &&
    kunde?.land && kunde.land !== 'DE' && !istEuLand(kunde.land)
  )
  // Hinweis bei Eingangsrechnungen, wenn Lieferantenland und Kategorie nicht zusammenpassen
  // (Issues #315/#325/#725, Regeln in utils/landKategorie.ts). Kein automatisches Umschalten: aus
  // dem Land allein lässt sich nicht ableiten, ob USt im Kaufpreis steckt (z. B. Amazon/Ebay-IOSS
  // gegen Direktimport) oder ob ein ig. Erwerb vorliegt (hängt an der USt-IdNr des Lieferanten).
  const lieferant = lieferanten?.find((l) => String(l.id) === partnerId)
  const lieferantLand = typ === 'eingang' ? (partnerId ? lieferant?.land : partnerLand) : undefined
  const lieferantUstIdnr = partnerId ? lieferant?.ust_idnr?.trim() : undefined
  const landHinweise = !lieferantLand ? [] : positionen
    .filter((p) => p.beschreibung.trim())
    .map((p) => {
      const kat = p.kategorie_id ? (kategorien ?? []).find((k) => String(k.id) === p.kategorie_id) : undefined
      if (p.kategorie_id && !kat) return null  // Kategorien noch nicht geladen
      return { kat, art: landKategorieHinweis(lieferantLand, kat, parseFloat(p.ust_satz) || 0, lieferantUstIdnr) }
    })
  const hatAllgemeineKat = landHinweise.some((h) => h?.art === 'allgemein')
  const zeigeDrittlandHinweis = hatAllgemeineKat && landGebiet(lieferantLand!) === 'drittland'
  const zeigeEuHinweis = hatAllgemeineKat && landGebiet(lieferantLand!) === 'eu'
  const widerspruchKat = landHinweise.find((h) => h?.art === 'widerspruch')?.kat
  // Issue #503/#617: Feld „Aufteilen“ nur bei einer §13b-Kategorie, bei einer Kategorie mit
  // Voreinstellung oder wenn schon ein Wert eingetragen ist (Haupt- oder Positionskategorie)
  const ist13bKat = (id?: string) => {
    const kat = id ? (kategorien ?? []).find((k) => String(k.id) === id) : undefined
    return kat?.ust_sonderfall === '13b_abs1' || kat?.ust_sonderfall === '13b_abs2'
  }
  const hat13b = ist13bKat(kategorieId) || positionen.some((p) => ist13bKat(p.kategorie_id))
  const aufteilungVorgabe = typ === 'eingang'
    ? kategorieMitVorgabe(kategorien, [kategorieId, ...positionen.map((p) => p.kategorie_id)])
    : undefined
  useAufteilungVorgabe(aufteilungVorgabe, setPrivatanteil, setAufteilungZiel, !initial)
  const zeigePrivatanteil = typ === 'eingang' && (hat13b || !!aufteilungVorgabe || !!initial?.aufteilung_prozent)
  const privatanteilNum = zeigePrivatanteil ? (parseFloat(privatanteil.replace(',', '.')) || 0) : 0
  // Warnung: Zoll/Einfuhrumsatzsteuer-Position gemeinsam mit einer andersartigen Position
  // auf derselben Rechnung. Die Zahlungsbuchung gruppiert Positionen nur nach USt-Satz, nicht
  // nach Kategorie (außer bei §25a-Mischrechnungen) - bei gleichem Satz (meist 0 %) würde die
  // Einfuhr-Position sonst stillschweigend unter der anderen Kategorie mitgebucht und ihr
  // Betrag ginge unter. Zoll/DHL gehört ohnehin auf eine eigene Rechnung (eigener Lieferant).
  const ZOLL_EINFUHR_KAT_NAMEN = new Set(['Zoll / Einfuhrabgaben', 'Einfuhrumsatzsteuer (Zoll/DHL)'])
  const zeigeZollMischWarnung = (() => {
    if (typ !== 'eingang') return false
    const befuellte = positionen.filter((p) => p.beschreibung.trim() && p.kategorie_id)
    const zollPositionen = befuellte.filter((p) => {
      const kat = (kategorien ?? []).find((k) => String(k.id) === p.kategorie_id)
      return !!kat && ZOLL_EINFUHR_KAT_NAMEN.has(kat.name)
    })
    if (zollPositionen.length === 0) return false
    return befuellte.some((p) =>
      !zollPositionen.includes(p) &&
      zollPositionen.some((zp) => zp.ust_satz === p.ust_satz && zp.kategorie_id !== p.kategorie_id)
    )
  })()
  // Issue #464: Steuerfall der letzten Rechnung dieses Kunden - bei Freitext-Positionen (kein
  // Artikel-Typ, aus dem Ware/Dienstleistung ableitbar wäre) wird er übernommen, damit man ihn
  // nicht bei jeder Rechnung neu anhaken muss. Bewusst kein eigenes Feld im Kundenstamm.
  const { data: letzterSteuerfall } = useQuery({
    queryKey: ['letzter-steuerfall', partnerId],
    queryFn: () => getLetzterSteuerfall(parseInt(partnerId)),
    enabled: typ === 'ausgang' && !initial && !!partnerId,
    staleTime: 1000 * 60,
  })
  useEffect(() => {
    if (initial || typ !== 'ausgang' || sonderfallManuell) return
    const artikelTypen = positionen.map((p) => p.art_typ).filter((t): t is ArtikelTyp => !!t)
    const hatWare = artikelTypen.includes('artikel')
    const hatDienstleistung = artikelTypen.some((t) => t === 'dienstleistung' || t === 'fremdleistung')
    if (artikelTypen.length === 0 && letzterSteuerfall) {
      // nur übernehmen, was beim aktuellen Kunden weiterhin zulässig ist
      setIstReverseCharge(kundeEuDienstleistungFaehig && letzterSteuerfall.ist_reverse_charge)
      setIstEuLieferung(kundeEuFaehig && letzterSteuerfall.ist_eu_lieferung)
      setIstDrittlandLeistung(kundeDrittlandFaehig && letzterSteuerfall.ist_drittland_leistung)
      setIstAusfuhrlieferung(kundeAusfuhrFaehig && letzterSteuerfall.ist_ausfuhrlieferung)
      return
    }
    if (kundeEuDienstleistungFaehig) {
      setIstEuLieferung(kundeEuFaehig && hatWare && !hatDienstleistung)
      setIstReverseCharge(hatDienstleistung && !hatWare)
      setIstDrittlandLeistung(false)
      setIstAusfuhrlieferung(false)
      return
    }
    if (kundeDrittlandFaehig || kundeAusfuhrFaehig) {
      setIstReverseCharge(false)
      setIstEuLieferung(false)
      setIstDrittlandLeistung(kundeDrittlandFaehig && hatDienstleistung && !hatWare)
      setIstAusfuhrlieferung(kundeAusfuhrFaehig && hatWare && !hatDienstleistung)
      return
    }
    setIstReverseCharge(false)
    setIstEuLieferung(false)
    setIstDrittlandLeistung(false)
    setIstAusfuhrlieferung(false)
  }, [kundeEuDienstleistungFaehig, kundeEuFaehig, kundeDrittlandFaehig, kundeAusfuhrFaehig, initial, typ, sonderfallManuell, positionen, letzterSteuerfall])

  // Warnung bei Reverse Charge/ig. Lieferung/Drittland-Dienstleistung/Ausfuhrlieferung, wenn die
  // Artikel-Typen der Positionen nicht dazu passen - nur relevant wenn eines der vier Flags aktiv
  // ist (bei normalen Rechnungen ist Ware+Dienstleistung mischen völlig normal, siehe Issue #316).
  const artikelTypenAlle = positionen.map((p) => p.art_typ).filter((t): t is ArtikelTyp => !!t)
  const hatWareTyp = artikelTypenAlle.includes('artikel')
  const hatDienstleistungTyp = artikelTypenAlle.some((t) => t === 'dienstleistung' || t === 'fremdleistung')
  const zeigeMischwarnung = (istReverseCharge || istEuLieferung || istDrittlandLeistung || istAusfuhrlieferung) && hatWareTyp && hatDienstleistungTyp
  const zeigeTypMismatch = !zeigeMischwarnung && (
    (istReverseCharge && hatWareTyp && !hatDienstleistungTyp) ||
    (istEuLieferung && hatDienstleistungTyp && !hatWareTyp) ||
    (istDrittlandLeistung && hatWareTyp && !hatDienstleistungTyp) ||
    (istAusfuhrlieferung && hatDienstleistungTyp && !hatWareTyp)
  )

  // §14a Abs. 1 UStG, Issue #365: bei Reverse Charge/ig. Lieferung gilt eine 15-Tage-Rechnungsfrist
  // ab dem Monat der Leistungserbringung - nur ein Hinweis, keine Blockade (Nutzer entscheidet selbst).
  const leistungReferenzdatum = leistungZeitraum && leistungBis ? leistungBis : leistungVon
  const zeig15TagesHinweis = (istReverseCharge || istEuLieferung) && !!leistungReferenzdatum
    && nach15TagesFrist(leistungReferenzdatum, datum)

  // Positionen tragen ihren USt-Satz als eigenen State-Wert (nicht live aus istReverseCharge/
  // istEuLieferung/istDrittlandLeistung/istAusfuhrlieferung berechnet) - wird eine Position VOR
  // der Auto-Erkennung ausgefüllt, steht dort noch der normale Satz. Sobald eines der Flags (auch
  // automatisch) aktiv wird, auf 0% nachziehen, damit die Live-Anzeige nicht von dem abweicht, was
  // beim Speichern ohnehin passiert (das Backend erzwingt 0% serverseitig unabhaengig davon).
  useEffect(() => {
    if (typ !== 'ausgang' || !(istReverseCharge || istEuLieferung || istDrittlandLeistung || istAusfuhrlieferung || steuerfrei4 || istRcInland)) return
    setPositionen((prev) => {
      const geaendert = prev.some((p) => p.ust_satz !== '0')
      if (!geaendert) return prev
      return prev.map((p) => (p.ust_satz === '0' ? p : { ...p, ust_satz: '0' }))
    })
  }, [istReverseCharge, istEuLieferung, istDrittlandLeistung, istAusfuhrlieferung, steuerfrei4, istRcInland, typ])

  // Issue #492: die Auslands-Sonderfälle schließen „steuerfrei nach § 4“ aus (auch wenn sie
  // automatisch für einen EU-/Drittlandkunden gesetzt werden)
  useEffect(() => {
    if (istReverseCharge || istEuLieferung || istDrittlandLeistung || istAusfuhrlieferung || istRcInland) setSteuerfrei4(false)
    // Migration 221: ein Auslands-Sonderfall schließt § 13b im Inland aus
    if (istReverseCharge || istEuLieferung || istDrittlandLeistung || istAusfuhrlieferung) setIstRcInland(false)
  }, [istReverseCharge, istEuLieferung, istDrittlandLeistung, istAusfuhrlieferung, istRcInland])

  // Migration 221: § 13b im Inland - bei neuen Rechnungen aus dem Kunden vorbelegen, wenn seine
  // Bescheinigung USt 1 TG am Rechnungsdatum gilt (ohne Datum: gilt). Nie bei Kleinunternehmern.
  const rcInlandAktiv = typ === 'ausgang' && !istKleinunternehmer && !!unternehmen?.rc_inland_aktiv
  const kundeRc = kunden?.find((c) => String(c.id) === partnerId)
  const rcBescheinigungAbgelaufen = !!kundeRc?.rc_inland && !!kundeRc.rc_inland_gueltig_bis && kundeRc.rc_inland_gueltig_bis < datum
  const kundeRcInland = rcInlandAktiv && !!kundeRc?.rc_inland && !rcBescheinigungAbgelaufen
  useEffect(() => {
    if (initial || sonderfallManuell || !rcInlandAktiv) return
    setIstRcInland(kundeRcInland)
    if (kundeRcInland) { setIstReverseCharge(false); setIstEuLieferung(false); setIstDrittlandLeistung(false); setIstAusfuhrlieferung(false) }
  }, [kundeRcInland, rcInlandAktiv, initial, sonderfallManuell])

  // Leistungsdatum synchron mit Rechnungsdatum halten (solange nicht manuell geändert)
  useEffect(() => {
    if (!leistungManuell) setLeistungVon(datum)
  }, [datum, leistungManuell])

  // Issue #633: eigenes Zahlungsziel des gewählten Kunden hat Vorrang vor dem Standard
  const kundenZahlungsziel = typ === 'ausgang' && partnerId
    ? kunden?.find((c) => String(c.id) === partnerId)?.zahlungsziel_tage ?? null
    : null
  const wirksamesZahlungsziel = kundenZahlungsziel ?? zahlungsziel

  // Fälligkeitsdatum = Rechnungsdatum + Zahlungsziel (nur neue Rechnungen, nicht bei Prefill aus Analyse)
  useEffect(() => {
    if (initial) return
    if (prefillFromAnalyse) return  // Import ohne Fälligkeit → nicht berechnen
    if (!datum) return
    const d = new Date(datum)
    if (isNaN(d.getTime())) return
    d.setDate(d.getDate() + wirksamesZahlungsziel)
    setFaelligAm(d.toISOString().slice(0, 10))
  }, [datum, wirksamesZahlungsziel, initial, prefillFromAnalyse])


  // Kategorie-Gruppen analog BuchungForm
  const alle = kategorien ?? []
  const aufwandKat = alle.filter((k) => k.kontenart === 'Aufwand')
  const anlageKat  = alle.filter((k) => k.kontenart === 'Anlage')
  // Issue #567: Ausgangsrechnungen bekommen eine Erlös-Kategorie je Position (leer = automatisch).
  // Bei Sonderfällen legt das Backend die Kategorie fest (ausgangs_positionskategorie_gesperrt) -
  // dann keine Auswahl anzeigen und keine Kategorie mitschicken.
  const erloesKat = waehlbareErloesKategorien(alle)
  const ausgangKatGesperrt = typ === 'ausgang' && (
    istReverseCharge || istEuLieferung || istDrittlandLeistung || istAusfuhrlieferung || steuerfrei4 || istRcInland
    || positionen.some((p) => p.differenzbesteuerung || p.abschlag_rechnung_id)
  )
  const zeigeKatSpalte = typ === 'eingang' || !ausgangKatGesperrt
  // Issue #594: Leistungsdatum je Position (Schalter unter Einstellungen → Rechnungsvorlagen)
  const zeigeDatum = typ === 'ausgang' && !!unternehmen?.pdf_positionsdatum

  // Summenberechnung (Issue #332): das Formular rechnet nicht mehr selbst, sondern fragt beim
  // Backend dieselbe Berechnung ab die auch beim Speichern läuft (debounced) - siehe
  // useRechnungVorschau(). Positions-/USt-/Kleinunternehmer-Sonderfälle laufen dadurch exakt
  // gleich wie in rechnungen.py::_berechne_rechnung(), nicht in einer zweiten, eigenen JS-Kopie.
  const rechnungRabattNum = parseFloat(rechnungRabatt.replace(',', '.')) || 0
  const vorschauPositionenGueltig = positionen.some((p) => p.beschreibung.trim())
  const vorschauRequest: RechnungVorschauRequest | null = vorschauPositionenGueltig ? {
    typ,
    positionen: positionen.map((p) => ({
      beschreibung: p.beschreibung || '-',
      // Issue #411: Menge wurde mit Komma (z.B. "1,5") roh an das Decimal-Feld im Backend
      // durchgereicht ("Input should be a valid decimal") statt wie netto/rabatt_prozent auf
      // Punkt umgewandelt zu werden.
      menge: (p.menge || '1').replace(',', '.'),
      einheit: p.einheit || 'Stück',
      netto: (parseFloat(p.netto.replace(',', '.')) || 0).toFixed(4),
      ust_satz: p.ust_satz || '0',
      differenzbesteuerung: p.differenzbesteuerung ?? false,
      ...rabattPayload(p),
      // Issue #459: Kategorie mitschicken - bei §13b/ig. Erwerb zählt die USt nicht zum Rechnungsbetrag
      kategorie_id: p.kategorie_id ? parseInt(p.kategorie_id) : undefined,
      // Issue #597: Abzugszeilen bleiben vom Rechnungsrabatt ausgenommen - wie beim Speichern
      abschlag_rechnung_id: p.abschlag_rechnung_id,
    })),
    kategorie_id: kategorieId ? parseInt(kategorieId) : undefined,
    eingabemodus: eingabeModus,
    rabatt_prozent: rechnungRabattNum > 0 && rechnungRabattModus === 'prozent' ? rechnungRabattNum : undefined,
    rabatt_betrag: rechnungRabattNum > 0 && rechnungRabattModus === 'betrag' ? rechnungRabattNum : undefined,
    ist_reverse_charge: typ === 'ausgang' ? istReverseCharge : undefined,
    ist_eu_lieferung: typ === 'ausgang' ? istEuLieferung : undefined,
    ist_drittland_leistung: typ === 'ausgang' ? istDrittlandLeistung : undefined,
    ist_ausfuhrlieferung: typ === 'ausgang' ? istAusfuhrlieferung : undefined,
    steuerfrei_4: typ === 'ausgang' ? steuerfrei4 : undefined,
    ist_rc_inland: typ === 'ausgang' ? istRcInland : undefined,
  } : null
  const { vorschau } = useRechnungVorschau(vorschauRequest)

  const summenAusBackend = vorschau
    ? { netto: parseFloat(vorschau.netto_gesamt), ust: parseFloat(vorschau.ust_gesamt), brutto: parseFloat(vorschau.brutto_gesamt) }
    : { netto: 0, ust: 0, brutto: 0 }
  // "Zwischensumme" vor Rechnungsrabatt für die Anzeige - Summe der vom Backend bereits fertig
  // berechneten Positionswerte (nicht neu berechnet, nur aufaddiert, analog zur PDF-Anzeige).
  // vp.netto_eff/.ust_betrag/.brutto sind bereits fertige Positionssummen (inkl. Menge, Issue #332).
  const summen = vorschau
    ? vorschau.positionen.reduce(
        (acc, vp) => ({
          netto: acc.netto + parseFloat(vp.netto_eff),
          ust: acc.ust + parseFloat(vp.ust_betrag),
          brutto: acc.brutto + parseFloat(vp.brutto),
        }),
        { netto: 0, ust: 0, brutto: 0 }
      )
    : { netto: 0, ust: 0, brutto: 0 }

  // Im Import-Modus: Gesamtbeträge aus dem XML nur anzeigen solange Positionen unverändert.
  // Hat der Nutzer Positionen korrigiert (Abweichung > 1 Cent), zeigt die Backend-Vorschau greift.
  const pfN = prefillFromAnalyse?.felder?.gesamt_netto
  const pfU = prefillFromAnalyse?.felder?.gesamt_ust
  const pfB = prefillFromAnalyse?.felder?.gesamt_brutto
  // Issue #450: nicht nur Brutto vergleichen - nach dem Löschen einer Position konnte Brutto
  // weiter passen, während Netto/USt aus dem PDF (z.B. Zwischensumme vor Rabatt → USt −40 €)
  // nicht mehr zu den Positionen passten und trotzdem als Kopfsummen gespeichert wurden.
  // Netto/USt mit 1 Cent Toleranz je Position (Rundung des Lieferanten auf Rechnungsebene),
  // dazu muss der PDF-Kopf in sich stimmig sein (Netto + USt = Brutto, USt nicht gegenläufig).
  // Gleiche Regel serverseitig in rechnungen.py::_overrides_plausibel().
  const overridePasst = (() => {
    if (pfN == null || pfU == null || pfB == null) return false
    const n = Number(pfN), u = Number(pfU), b = Number(pfB)
    if ([n, u, b].some(isNaN)) return false
    if (Math.abs(n + u - b) > 0.01) return false
    if (u !== 0 && Math.sign(u) !== Math.sign(b)) return false
    const toleranz = Math.max(0.02, 0.01 * positionen.length)
    return Math.abs(summenAusBackend.brutto - b) <= 0.01
      && Math.abs(summenAusBackend.netto - n) <= toleranz
      && Math.abs(summenAusBackend.ust - u) <= toleranz
  })()
  const anzeigeSummen = (pfN && pfU && pfB && overridePasst)
    ? { netto: parseFloat(String(pfN)), ust: parseFloat(String(pfU)), brutto: parseFloat(String(pfB)) }
    : summenAusBackend

  function toggleEingabeModus() {
    setEingabeModus((prev) => {
      const naechster = prev === 'netto' ? 'brutto' : 'netto'
      setPositionen((ps) =>
        ps.map((p) => {
          const val = parseFloat(p.netto.replace(',', '.'))
          if (isNaN(val) || val === 0) return { ...p }
          const ust = parseFloat(p.ust_satz) || 0
          if (prev === 'netto') {
            // netto → brutto
            const neuerWert = ust > 0 ? val * (1 + ust / 100) : val
            return { ...p, netto: neuerWert.toFixed(2) }
          } else {
            // brutto → netto
            const neuerWert = ust > 0 ? (val * 100) / (100 + ust) : val
            return { ...p, netto: neuerWert.toFixed(2) }
          }
        })
      )
      return naechster
    })
  }

  function updatePosition(i: number, field: keyof Positionszeile, value: string) {
    setPositionen((prev) => prev.map((p, idx) => {
      if (idx !== i) return p
      const next = { ...p, [field]: value }
      // Kategoriewechsel schlägt den hinterlegten USt-Satz der Kategorie vor (z. B. 0 % bei
      // "Wareneinkauf Drittland (ohne USt)") - sonst bleibt der zuvor gewählte Satz stehen,
      // auch wenn er zur neuen Kategorie nicht mehr passt.
      // Nur Eingang: bei Ausgangsrechnungen bestimmt die Leistung den Satz, nicht die
      // Erlös-Kategorie (Issue #567).
      if (field === 'kategorie_id' && typ === 'eingang' && !sperreUstAufNull) {
        const kat = (kategorien ?? []).find((k) => String(k.id) === value)
        if (kat) next.ust_satz = String(kat.ust_satz_standard)
      }
      return next
    }))
  }

  function zusammenfassenNachSteuersatz() {
    const gruppen: Record<string, number> = {}
    for (const p of positionen) {
      const satz = String(parseFloat(p.ust_satz) || 0)
      const betrag = (parseFloat(p.netto.replace(',', '.')) || 0) * parseMenge(p.menge)
      gruppen[satz] = (gruppen[satz] ?? 0) + betrag
    }
    const labels: Record<string, string> = { '0': 'Waren (0%)', '7': 'Waren (7%)', '19': 'Waren (19%)' }
    setPositionen(
      Object.entries(gruppen)
        .sort(([a], [b]) => parseFloat(a) - parseFloat(b))
        .map(([satz, summe]) => ({
          ...leerPosition(satz),
          beschreibung: labels[satz] ?? `Waren (${satz}%)`,
          netto: summe.toFixed(2).replace('.', ','),
          menge: '1',
        }))
    )
    // eingabeModus bleibt erhalten – war Brutto, bleibt Brutto
  }

  function addPosition() {
    const letztePos = positionen[positionen.length - 1]
    // Steuerfälle ohne USt-Ausweis: neue Zeile gleich mit 0 % anzeigen – gespeichert wurde
    // ohnehin 0 % (Payload), nur das Formular zeigte bisher den Standardsatz.
    const steuerfallOhneUst = istReverseCharge || istEuLieferung || istDrittlandLeistung || istAusfuhrlieferung || steuerfrei4 || istRcInland
    const defaultUst = steuerfallOhneUst
      ? '0'
      : typ === 'ausgang'
      ? defaultUstGlobal
      : String((kategorien ?? []).find((k) => String(k.id) === (letztePos?.kategorie_id ?? ''))?.ust_satz_standard ?? defaultUstGlobal)
    // Ausgang (Issue #567): neue Zeile startet mit „automatisch“ statt die Kategorie der
    // Vorzeile still zu übernehmen.
    setPositionen((prev) => [...prev, { ...leerPosition(defaultUst), kategorie_id: typ === 'ausgang' ? undefined : letztePos?.kategorie_id }])
  }

  function removePosition(i: number) {
    if (positionen.length <= 1) return
    setPositionen((prev) => prev.filter((_, idx) => idx !== i))
  }

  function fillPositionFromArtikel(i: number, a: ArtikelSuche) {
    // §25a: kein USt-Ausweis, VK brutto = VK netto
    const istDiff = a.differenzbesteuerung
    const ust_satz = (sperreUstAufNull || istDiff || istReverseCharge || istEuLieferung || istDrittlandLeistung || istAusfuhrlieferung || steuerfrei4 || istRcInland) ? '0' : String(parseInt(a.steuersatz))
    const preis = istDiff ? a.vk_brutto : (eingabeModus === 'netto' ? a.vk_netto : a.vk_brutto)
    // Issue #678: Erlös-Kategorie des Artikels vorbelegen (Ausgang, wenn hier wählbar)
    const artikelKat = typ === 'ausgang' && a.erloes_kategorie_id && erloesKat.some((k) => k.id === a.erloes_kategorie_id)
      ? String(a.erloes_kategorie_id) : undefined
    setPositionen((prev) => prev.map((p, idx) =>
      idx === i
        ? {
            ...p,
            ...(artikelKat ? { kategorie_id: artikelKat } : {}),
            beschreibung: a.beschreibung ? `${a.bezeichnung}\n${a.beschreibung}` : a.bezeichnung,
            einheit: a.einheit,
            ust_satz,
            netto: preis.replace('.', ','),
            artikel_id: a.id,
            differenzbesteuerung: istDiff,
            art_lager_aktiv: a.lager_aktiv,
            art_bestand: a.bestand_aktuell,
            art_minusbestand_erlaubt: a.minusbestand_erlaubt,
            art_typ: a.typ,
          }
        : p
    ))
  }

  function buildData(istEntwurf: boolean): RechnungCreate {
    return {
      typ,
      rechnungsnummer: rechnungsnummer || undefined,
      datum,
      leistung_von: leistungVon !== datum ? leistungVon : undefined,
      leistung_bis: leistungBis || undefined,
      // Issue #697: null statt undefined, damit eine geleerte Fälligkeit beim Bearbeiten ankommt
      faellig_am: dokumentTyp === 'Lieferschein' ? undefined : (faelligAm || null),
      kunde_id: typ === 'ausgang' ? (partnerId ? parseInt(partnerId) : undefined) : undefined,
      lieferant_id: typ === 'eingang' ? (partnerId ? parseInt(partnerId) : undefined) : undefined,
      partner_freitext: partnerFreitext || undefined,
      partner_strasse: !partnerId && partnerStrasse ? partnerStrasse : undefined,
      partner_hausnummer: !partnerId && partnerHausnummer ? partnerHausnummer : undefined,
      partner_plz: !partnerId && partnerPlz ? partnerPlz : undefined,
      partner_ort: !partnerId && partnerOrt ? partnerOrt : undefined,
      partner_land: !partnerId && partnerLand && partnerLand !== 'DE' ? partnerLand : undefined,
      kategorie_id: kategorieId ? parseInt(kategorieId) : undefined,
      notizen: notizen || null,  // Issue #522: null, damit eine entfernte Notiz beim Backend ankommt
      // Issue #368: null statt undefined - nur so kann ein bewusst geleertes Feld beim
      // Bearbeiten eines Entwurfs tatsächlich als "explizit geleert" beim Backend ankommen
      // (model_fields_set), ein weggelassenes Feld (undefined) bleibt sonst unangetastet.
      einleitungstext: einleitungstext || null,
      schlusstext: schlusstext || null,
      externe_belegnr: typ === 'eingang' ? (externeBelegnr || undefined) : undefined,
      // Issue #503/#617: 0 = keine/entfernt, Ziel leer = Privatentnahme
      aufteilung_prozent: typ === 'eingang' ? privatanteilNum : undefined,
      aufteilung_kategorie_id: typ === 'eingang' && privatanteilNum && aufteilungZiel ? Number(aufteilungZiel) : null,
      kunden_bestellnummer: typ === 'ausgang' ? (kundenBestellnummer || undefined) : undefined,
      bemerkung_erechnung: typ === 'ausgang' ? (bemerkungErechnung.trim() || null) : undefined,
      extern_erstellt: !initial && typ === 'ausgang' && externErstellt ? true : undefined,
      ist_entwurf: istEntwurf,
      skonto_prozent: dokumentTyp === 'Lieferschein' ? undefined : (skontoProzent ? parseFloat(skontoProzent) : undefined),
      skonto_tage: dokumentTyp === 'Lieferschein' ? undefined : (skontoTage ? parseInt(skontoTage) : undefined),
      dokument_typ: dokumentTyp !== 'Rechnung' ? dokumentTyp : undefined,
      // null statt undefined: „keine Lieferadresse“ muss beim Bearbeiten eines Entwurfs ankommen (Issue #495)
      lieferadresse_id: typ === 'ausgang' ? (kundeIdNum && lieferadresseId ? parseInt(lieferadresseId) : null) : undefined,
      empfaenger_adresse_id: typ === 'ausgang' && dokumentTyp !== 'Lieferschein'
        ? (kundeIdNum && empfaengerId ? parseInt(empfaengerId) : null)
        : undefined,
      dokumentenpaket_id: typ === 'ausgang' && dokumentTyp !== 'Lieferschein' ? (paketId ? parseInt(paketId) : null) : undefined,
      ist_reverse_charge: typ === 'ausgang' ? istReverseCharge : undefined,
      ist_eu_lieferung: typ === 'ausgang' ? istEuLieferung : undefined,
      ist_drittland_leistung: typ === 'ausgang' ? istDrittlandLeistung : undefined,
      ist_rc_inland: typ === 'ausgang' ? istRcInland : undefined,
      ist_ausfuhrlieferung: typ === 'ausgang' ? istAusfuhrlieferung : undefined,
      steuerfrei_4: typ === 'ausgang' ? steuerfrei4 : undefined,
      eingabemodus: eingabeModus,
      // XML-Import: Gesamtbeträge direkt aus der Rechnung übernehmen – aber nur wenn die
      // Positionen noch mit dem OCR/XML-Wert übereinstimmen (overridePasst, oben aus der
      // Backend-Vorschau abgeleitet). Hat der Nutzer Positionen manuell korrigiert, weicht die
      // Vorschau ab → Override verwerfen, Positionen sind maßgeblich.
      ...(prefillFromAnalyse?.felder?.gesamt_netto && prefillFromAnalyse?.felder?.gesamt_ust
          && prefillFromAnalyse?.felder?.gesamt_brutto && overridePasst
        ? {
            netto_gesamt_override: prefillFromAnalyse.felder.gesamt_netto,
            ust_gesamt_override: prefillFromAnalyse.felder.gesamt_ust,
            brutto_gesamt_override: prefillFromAnalyse.felder.gesamt_brutto,
          }
        : {}),
      // Eingabewert wird unverändert gesendet (Bedeutung durch eingabemodus festgelegt) - das
      // Backend rechnet Netto/Brutto/USt einmal, zentral, in derselben Funktion wie die Vorschau
      // oben (Issue #332: keine zweite, abweichende Umrechnung mehr im Frontend).
      positionen: positionen.map((p) => {
        const istDiff = p.differenzbesteuerung ?? false
        const ust_satz = (sperreUstAufNull || istDiff || istReverseCharge || istEuLieferung || istDrittlandLeistung || istAusfuhrlieferung || steuerfrei4 || istRcInland) ? '0' : (p.ust_satz || '0')
        return {
          beschreibung: p.beschreibung,
          menge: (p.menge || '1').replace(',', '.'),
          einheit: p.einheit || 'Stück',
          netto: (parseFloat(p.netto.replace(',', '.')) || 0).toFixed(4),
          ust_satz,
          artikel_id: p.artikel_id,
          kategorie_id: p.kategorie_id && !ausgangKatGesperrt ? parseInt(p.kategorie_id) : undefined,
          differenzbesteuerung: istDiff,
          ...rabattPayload(p),
          abschlag_rechnung_id: p.abschlag_rechnung_id,
          leistungsdatum: p.leistungsdatum || undefined,
        } as RechnungspositionCreate
      }),
      rabatt_prozent: rechnungRabattNum > 0 && rechnungRabattModus === 'prozent' ? rechnungRabattNum : undefined,
      rabatt_betrag: rechnungRabattNum > 0 && rechnungRabattModus === 'betrag' ? rechnungRabattNum : undefined,
    }
  }

  const [frageDatum, datumDialog] = useRechnungsdatumFrage()
  const [warnungNullbetrag, nullbetragDialog] = useNullbetragWarnung()
  const partnerFehlt = !partnerId && !partnerFreitext.trim()
  const positionenFehlen = positionen.every((p) => !p.beschreibung.trim())

  async function handleSubmit(e: React.FormEvent, istEntwurf: boolean) {
    e.preventDefault()
    if (partnerFehlt || positionenFehlen) {
      setZeigeValidierung(true)
      return
    }
    if (!istEntwurf && typ === 'eingang' && !kategorieId &&
        positionen.some((p) => p.beschreibung.trim() && !p.kategorie_id)) {
      if (!window.confirm(
        'Für mindestens eine Position ist keine Kategorie gesetzt. Die Vorsteuer wird bereits mit dem Rechnungsdatum geltend gemacht und braucht dafür eine Kategorie – ohne sie taucht diese Rechnung nicht in der UStVA auf, und eine finalisierte Rechnung lässt sich nachträglich nicht mehr ändern.\n\nTrotzdem jetzt finalisieren?'
      )) return
    }
    // §14 Abs. 4 UStG: Steuernummer ODER USt-IdNr. ist Pflichtangabe auf einer Ausgangsrechnung
    // (Issue #376 – bewusst kein Pflichtfeld im Setup, da das bei Neugründung Wochen dauern kann).
    if (!istEntwurf && typ === 'ausgang' &&
        !unternehmen?.steuernummer?.trim() && !unternehmen?.ust_idnr?.trim()) {
      if (!window.confirm(
        'Weder Steuernummer noch USt-IdNr. sind in den Unternehmensdaten hinterlegt. Beides zusammen ist eine Pflichtangabe auf Rechnungen (§14 Abs. 4 UStG) – ohne sie ist die Rechnung formal unvollständig und dem Kunden droht im Zweifel der Vorsteuerabzug verwehrt zu werden, bis eine berichtigte Fassung vorliegt.\n\nTrotzdem jetzt finalisieren?'
      )) return
    }
    if (!istEntwurf && typ === 'ausgang' && rcInlandErechnungOhneUstIdnr(istRcInland, kundeRc) &&
        !window.confirm(RC_INLAND_USTIDNR_WARNUNG)) return
    // 0-€-Rechnung: nach dem Finalisieren ist keine Korrektur mehr möglich. Nur prüfen, wenn die
    // Backend-Vorschau schon geladen ist – sonst wäre die 0 während des Ladens ein Fehlalarm.
    if (!istEntwurf && vorschau && istAbrechnungsdokument(dokumentTyp) &&
        !(await warnungNullbetrag(summenAusBackend.brutto))) return
    const daten = buildData(istEntwurf)
    // Issue #485: älteres Rechnungsdatum beim Finalisieren auf heute setzen (nur auf Nachfrage)
    const datumHeute = !istEntwurf && typ === 'ausgang' && !externErstellt && !initial?.import_quelle &&
      dokumentTyp !== 'Lieferschein'
      ? await frageDatum(datum, leistungZeitraum ? leistungBis : null)
      : false
    if (datumHeute === null) return
    if (datumHeute) {
      const heute = heuteIso()
      if (daten.faellig_am) daten.faellig_am = verschiebeIso(daten.faellig_am, datum, heute)
      daten.datum = heute
    }
    onSave(daten)
  }

  return (
    <form onSubmit={(e) => e.preventDefault()} className="space-y-5">
      {datumDialog}
      {nullbetragDialog}
      {/* Import-Warnungen */}
      {prefillFromAnalyse && prefillFromAnalyse.warnungen.some(w => w === 'TESSERACT_FEHLT') && (
        <OcrInstallHinweis />
      )}
      {prefillFromAnalyse && prefillFromAnalyse.warnungen.filter(w => w !== 'TESSERACT_FEHLT').length > 0 && (
        <div className="bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-4 py-3 space-y-1">
          <p className="text-xs font-semibold text-amber-700 dark:text-amber-300 mb-1">
            Hinweise aus dem Import ({formatLabel[prefillFromAnalyse.format] ?? prefillFromAnalyse.format}):
          </p>
          {prefillFromAnalyse.warnungen.filter(w => w !== 'TESSERACT_FEHLT').map((w, i) => (
            <p key={i} className="text-xs text-amber-700 dark:text-amber-300">⚠️ {w}</p>
          ))}
        </div>
      )}

      <div className="grid grid-cols-2 gap-4">
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
            {dokumentTyp === 'Lieferschein' ? 'Lieferscheinnummer' : 'Rechnungsnummer'} <span className="text-slate-400 dark:text-slate-500 font-normal">(leer = auto)</span>
          </label>
          <input
            type="text"
            value={rechnungsnummer}
            onChange={(e) => setRechnungsnummer(e.target.value)}
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 dark:placeholder-slate-400"
            placeholder="wird beim Finalisieren automatisch vergeben"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Rechnungsdatum *</label>
          <div className={pfRing('datum')}>
            <DateInput
              required
              value={datum}
              onChange={setDatum}
              className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
            />
          </div>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-4">
        <div className={leistungZeitraum ? 'col-span-2' : ''}>
          <div className="flex items-center justify-between mb-1">
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">
              {leistungZeitraum ? 'Leistungszeitraum' : 'Leistungsdatum'}
              {!leistungManuell && !leistungZeitraum && <span className="text-slate-400 dark:text-slate-500 font-normal ml-1">(= Rechnungsdatum)</span>}
            </label>
            <button
              type="button"
              onClick={() => {
                setLeistungZeitraum((v) => !v)
                if (leistungZeitraum) setLeistungBis('')
              }}
              className="text-xs text-blue-500 hover:text-blue-700 dark:text-blue-400"
            >
              {leistungZeitraum ? '← Einzeldatum' : 'Zeitraum →'}
            </button>
          </div>
          {leistungZeitraum ? (
            <div className="flex items-center gap-2">
              <DateInput
                value={leistungVon}
                onChange={(v) => { if (v) { setLeistungVon(v); setLeistungManuell(true) } }}
                className="flex-1 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
              />
              <span className="text-slate-400 dark:text-slate-500 text-sm">–</span>
              <DateInput
                value={leistungBis}
                min={leistungVon}
                onChange={setLeistungBis}
                className="flex-1 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
              />
            </div>
          ) : (
            <DateInput
              value={leistungVon}
              onChange={(v) => {
                if (v) {
                  setLeistungVon(v)
                  setLeistungManuell(v !== datum)
                }
              }}
              className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
            />
          )}
        </div>
        {!leistungZeitraum && <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Fällig bis</label>
          <div className={pfRing('faellig_am')}>
            <DateInput
              value={faelligAm}
              min={datum}
              onChange={setFaelligAm}
              className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
            />
          </div>
        </div>}
      </div>
      {leistungZeitraum && (
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Fällig bis</label>
          <div className={pfRing('faellig_am')}>
            <DateInput
              value={faelligAm}
              min={datum}
              onChange={setFaelligAm}
              className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
            />
          </div>
        </div>
      )}

      {/* Rechnungsrabatt */}
      {dokumentTyp !== 'Lieferschein' && (
        <div>
          <div className="flex items-center justify-between mb-1">
            <label className="text-sm font-medium text-slate-700 dark:text-slate-200">
              Rechnungsrabatt{' '}<span className="text-slate-400 dark:text-slate-500 font-normal">(optional, auf Gesamtbetrag)</span>
            </label>
            <div className="flex rounded-md overflow-hidden border border-slate-300 dark:border-slate-600 text-xs">
              <button
                type="button"
                onClick={() => { setRechnungRabattModus('prozent'); setRechnungRabatt('') }}
                className={`px-2 py-1 ${rechnungRabattModus === 'prozent' ? 'bg-blue-600 text-white' : 'bg-white dark:bg-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-600'}`}
              >%</button>
              <button
                type="button"
                onClick={() => { setRechnungRabattModus('betrag'); setRechnungRabatt('') }}
                className={`px-2 py-1 border-l border-slate-300 dark:border-slate-600 ${rechnungRabattModus === 'betrag' ? 'bg-blue-600 text-white' : 'bg-white dark:bg-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-600'}`}
              >€</button>
            </div>
          </div>
          <input
            type="number"
            min="0"
            max={rechnungRabattModus === 'prozent' ? 100 : undefined}
            step={rechnungRabattModus === 'prozent' ? 0.5 : 0.01}
            value={rechnungRabatt}
            onChange={(e) => setRechnungRabatt(e.target.value)}
            placeholder={rechnungRabattModus === 'prozent' ? 'z. B. 5' : 'z. B. 50,00'}
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
          />
        </div>
      )}

      {/* Skonto – Ausgangs- und Eingangsrechnungen (Issue #343-Folgefund: Skonto war im
          Zahlungsdialog nur für Ausgangsrechnungen verfügbar, obwohl das Backend eigene
          "Erhaltene Skonti"-Konten für Eingangsrechnungen längst unterstützt) */}
      {dokumentTyp !== 'Lieferschein' && (
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
              Skonto %{' '}<span className="text-slate-400 dark:text-slate-500 font-normal">(optional)</span>
            </label>
            <input
              type="number"
              min="0"
              max="100"
              step="0.5"
              value={skontoProzent}
              onChange={(e) => setSkontoProzent(e.target.value)}
              placeholder="z. B. 2"
              className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
              Skonto-Frist{' '}<span className="text-slate-400 dark:text-slate-500 font-normal">(Tage)</span>
            </label>
            <input
              type="number"
              min="1"
              max="365"
              step="1"
              value={skontoTage}
              onChange={(e) => setSkontoTage(e.target.value)}
              placeholder="z. B. 7"
              className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
            />
          </div>
        </div>
      )}

      <div>
        <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
          {typ === 'ausgang' ? 'Kunde' : 'Lieferant'}
        </label>
        <div className="flex gap-1">
          <div className={`flex-1 ${pfRing('lieferant_name')} ${fehlerRing(partnerFehlt)}`}>
            <StammdatenCombobox
              items={partnerListe.map((p) => ({
                id: p.id as number,
                label: p.firmenname ?? [p.vorname, p.nachname].filter(Boolean).join(' '),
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
              placeholder={
                typ === 'ausgang'
                  ? 'Kunde suchen oder frei eingeben…'
                  : 'Lieferant suchen oder frei eingeben…'
              }
            />
          </div>
          {typ === 'eingang' && (
            <button
              type="button"
              onClick={() => setShowNeuLieferant(true)}
              title="Neuen Lieferanten anlegen"
              className="shrink-0 px-2.5 rounded-lg border border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700 text-base leading-none"
            >
              +
            </button>
          )}
          {typ === 'ausgang' && (
            <button
              type="button"
              onClick={() => setShowNeuKunde(true)}
              title="Neuen Kunden anlegen"
              className="shrink-0 px-2.5 rounded-lg border border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700 text-base leading-none"
            >
              +
            </button>
          )}
        </div>
        {zeigeValidierung && partnerFehlt && (
          <p className="text-xs text-red-600 dark:text-red-400 mt-1">
            {typ === 'ausgang' ? 'Bitte einen Kunden auswählen oder einen Namen eingeben.' : 'Bitte einen Lieferanten auswählen oder einen Namen eingeben.'}
          </p>
        )}
        {typ === 'ausgang' && ausgewaehlterKundeGesperrt && (
          <div className="mt-2 flex items-start gap-2 bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg px-3 py-2 text-xs text-red-700 dark:text-red-300">
            <span className="shrink-0">🔒</span>
            <span>
              Dieser Kunde ist wegen ausstehender Mahnungen gesperrt. Neue Dokumente können erst nach Entsperren (Kundenstamm) angelegt werden.
            </span>
          </div>
        )}
        {typ === 'ausgang' && ausgewaehlterKundeWarnung && (
          <div className="mt-2 flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-700 dark:text-amber-300">
            <span className="shrink-0">⚠️</span>
            <span>
              Dieser Kunde hat ausstehende Mahnungen. Neue Dokumente sind weiterhin möglich, bitte offene Mahnungen prüfen.
            </span>
          </div>
        )}
        {showNeuLieferant && (
          <LieferantErstellenModal
            // Issue #438: Daten aus dem Formular übernehmen (dort ggf. aus dem PDF-Import vorbelegt
            // und vom Nutzer bereits korrigiert) – nur wenn noch kein Stammdatensatz gewählt ist
            initial={partnerId ? undefined : {
              firmenname: partnerFreitext.trim(),
              strasse: partnerStrasse,
              hausnummer: partnerHausnummer,
              plz: partnerPlz,
              ort: partnerOrt,
              land: partnerLand,
              ust_idnr: pf?.lieferant_ust_id,
              email: pf?.lieferant_email,
            }}
            onClose={() => setShowNeuLieferant(false)}
            onSave={(neu) => {
              setShowNeuLieferant(false)
              setPartnerId(String(neu.id ?? ''))
              setPartnerFreitext(neu.firmenname)
            }}
          />
        )}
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
      </div>

      {typ === 'ausgang' && (kundeEuDienstleistungFaehig || istReverseCharge || istEuLieferung) && (
        <div className="space-y-2">
          <label className="flex items-start gap-2 text-sm cursor-pointer">
            <input
              type="checkbox"
              checked={istReverseCharge}
              onChange={(e) => {
                setIstReverseCharge(e.target.checked)
                if (e.target.checked) { setIstEuLieferung(false); setIstDrittlandLeistung(false); setIstAusfuhrlieferung(false) }
                setSonderfallManuell(true)
              }}
              className="mt-0.5 rounded border-slate-300 dark:border-slate-600"
            />
            <span className="text-slate-600 dark:text-slate-300">
              Innergemeinschaftliche Dienstleistung – Reverse Charge (§13b UStG)
              <InfoTooltip text="Für Dienstleistungen an Unternehmer mit gültiger USt-IdNr. in einem anderen EU-Land. Die Rechnung wird ohne USt gestellt (Rechnungsbetrag = Nettobetrag), mit Hinweis auf die Steuerschuldnerschaft des Leistungsempfängers. Wird automatisch vorgeschlagen, wenn sowohl du als auch der Kunde eine USt-IdNr. hinterlegt haben, der Kunde in einem EU-Land außer Deutschland sitzt und die Positionen als Dienstleistung erkannt werden. Auch als Kleinunternehmer möglich – dann steht der Reverse-Charge-Hinweis statt des § 19-Satzes auf der Rechnung, eine Zusammenfassende Meldung gibst du nicht ab." side="bottom" />
            </span>
          </label>
          {(!istKleinunternehmer || istEuLieferung) && (
          <label className="flex items-start gap-2 text-sm cursor-pointer">
            <input
              type="checkbox"
              checked={istEuLieferung}
              onChange={(e) => {
                setIstEuLieferung(e.target.checked)
                if (e.target.checked) { setIstReverseCharge(false); setIstDrittlandLeistung(false); setIstAusfuhrlieferung(false) }
                setSonderfallManuell(true)
              }}
              className="mt-0.5 rounded border-slate-300 dark:border-slate-600"
            />
            <span className="text-slate-600 dark:text-slate-300">
              Innergemeinschaftliche Lieferung (§4 Nr. 1b UStG)
              <InfoTooltip text="Für Warenlieferungen an Unternehmer mit gültiger USt-IdNr. in einem anderen EU-Land. Die Rechnung wird ohne USt gestellt (Rechnungsbetrag = Nettobetrag). Voraussetzung ist eine Gelangensbestätigung als Nachweis, dass die Ware tatsächlich ins EU-Ausland transportiert wurde. Wird automatisch vorgeschlagen, wenn sowohl du als auch der Kunde eine USt-IdNr. hinterlegt haben, der Kunde in einem EU-Land außer Deutschland sitzt und die Positionen als Ware erkannt werden. Schließt sich mit Reverse Charge gegenseitig aus – bei gemischten Rechnungen (Ware + Dienstleistung) bitte zwei Rechnungen erstellen." side="bottom" />
            </span>
          </label>
          )}
          {zeigeMischwarnung && (istReverseCharge || istEuLieferung) && (
            <div className="flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
              <span className="shrink-0">⚠</span>
              <span>Diese Rechnung enthält sowohl Waren als auch Dienstleistungen. Für die korrekte steuerliche Behandlung (unterschiedliche Konten und Meldungen) bitte auf zwei Rechnungen aufteilen.</span>
            </div>
          )}
          {zeigeTypMismatch && (istReverseCharge || istEuLieferung) && (
            <div className="flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
              <span className="shrink-0">⚠</span>
              <span>
                {istReverseCharge
                  ? 'Reverse Charge ist aktiv, die Positionen scheinen aber Waren zu sein.'
                  : 'Innergemeinschaftliche Lieferung ist aktiv, die Positionen scheinen aber Dienstleistungen zu sein.'}
                {' '}Bitte prüfen, ob das richtige Häkchen gesetzt ist.
              </span>
            </div>
          )}
          {zeig15TagesHinweis && (
            <div className="flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
              <span className="shrink-0">⚠</span>
              <span>
                Für Reverse Charge/ig. Lieferung gilt eine 15-Tage-Rechnungsfrist ab dem Monat der Leistungserbringung (§14a Abs. 1 UStG) – das Rechnungsdatum liegt danach. Du entscheidest selbst, ob das in diesem Fall relevant ist.
              </span>
            </div>
          )}
        </div>
      )}

      {typ === 'ausgang' && (kundeDrittlandFaehig || istDrittlandLeistung) && (
        <div className="space-y-2">
          <label className="flex items-start gap-2 text-sm cursor-pointer">
            <input
              type="checkbox"
              checked={istDrittlandLeistung}
              onChange={(e) => {
                setIstDrittlandLeistung(e.target.checked)
                if (e.target.checked) { setIstReverseCharge(false); setIstEuLieferung(false); setIstAusfuhrlieferung(false) }
                setSonderfallManuell(true)
              }}
              className="mt-0.5 rounded border-slate-300 dark:border-slate-600"
            />
            <span className="text-slate-600 dark:text-slate-300">
              Drittland-Dienstleistung – nicht steuerbar (§3a Abs. 2 UStG)
              <InfoTooltip text="Für Dienstleistungen an Unternehmer außerhalb der EU (z.B. Schweiz, Großbritannien, USA). Der Leistungsort liegt beim Empfänger - die Rechnung wird ohne USt gestellt (Rechnungsbetrag = Nettobetrag), mit Hinweis, dass der Umsatz in Deutschland nicht steuerbar ist. Anders als beim EU-Reverse-Charge-Fall gibt es keine Zusammenfassende Meldung. Gilt nur für Dienstleistungen - bei Warenlieferungen ins Drittland gilt stattdessen die Ausfuhrlieferung (siehe unten)." side="bottom" />
            </span>
          </label>
          {zeigeMischwarnung && istDrittlandLeistung && (
            <div className="flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
              <span className="shrink-0">⚠</span>
              <span>Diese Rechnung enthält sowohl Waren als auch Dienstleistungen. Für die korrekte steuerliche Behandlung bitte auf zwei Rechnungen aufteilen.</span>
            </div>
          )}
          {zeigeTypMismatch && istDrittlandLeistung && (
            <div className="flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
              <span className="shrink-0">⚠</span>
              <span>Drittland-Dienstleistung ist aktiv, die Positionen scheinen aber Waren zu sein. Bitte prüfen, ob das richtige Häkchen gesetzt ist.</span>
            </div>
          )}
        </div>
      )}

      {typ === 'ausgang' && !istKleinunternehmer && (kundeAusfuhrFaehig || istAusfuhrlieferung) && (
        <div className="space-y-2">
          <label className="flex items-start gap-2 text-sm cursor-pointer">
            <input
              type="checkbox"
              checked={istAusfuhrlieferung}
              onChange={(e) => {
                setIstAusfuhrlieferung(e.target.checked)
                if (e.target.checked) { setIstReverseCharge(false); setIstEuLieferung(false); setIstDrittlandLeistung(false) }
                setSonderfallManuell(true)
              }}
              className="mt-0.5 rounded border-slate-300 dark:border-slate-600"
            />
            <span className="text-slate-600 dark:text-slate-300">
              Ausfuhrlieferung – steuerfrei (§4 Nr. 1a i.V.m. §6 UStG)
              <InfoTooltip text="Für Warenlieferungen an Kunden außerhalb der EU (z.B. Schweiz, Großbritannien, USA). Anders als bei der innergemeinschaftlichen Lieferung (EU) ist der Kunde nicht zwingend Unternehmer - auch Privatkunden im Drittland können steuerfrei beliefert werden. Voraussetzung ist ein Ausfuhrnachweis (Zollanmeldung/Ausgangsvermerk). Die Rechnung wird ohne USt gestellt (Rechnungsbetrag = Nettobetrag). Gilt nur für Waren - bei Dienstleistungen ins Drittland gilt stattdessen die Drittland-Dienstleistung (siehe oben)." side="bottom" />
            </span>
          </label>
          {zeigeMischwarnung && istAusfuhrlieferung && (
            <div className="flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
              <span className="shrink-0">⚠</span>
              <span>Diese Rechnung enthält sowohl Waren als auch Dienstleistungen. Für die korrekte steuerliche Behandlung bitte auf zwei Rechnungen aufteilen.</span>
            </div>
          )}
          {zeigeTypMismatch && istAusfuhrlieferung && (
            <div className="flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
              <span className="shrink-0">⚠</span>
              <span>Ausfuhrlieferung ist aktiv, die Positionen scheinen aber Dienstleistungen zu sein. Bitte prüfen, ob das richtige Häkchen gesetzt ist.</span>
            </div>
          )}
        </div>
      )}

      {/* Issue #492: steuerfreie Leistung nach § 4 UStG - nur mit Befreiungsgrund in den Stammdaten
          (oder wenn das Kennzeichen an dieser Rechnung schon gesetzt ist) */}
      {typ === 'ausgang' && dokumentTyp !== 'Lieferschein' && (!!befreiung4 || steuerfrei4) && (
        <label className="flex items-start gap-2 text-sm cursor-pointer">
          <input
            type="checkbox"
            checked={steuerfrei4}
            onChange={(e) => {
              setSteuerfrei4(e.target.checked)
              setSteuerfrei4Manuell(true)
              if (e.target.checked) {
                setIstReverseCharge(false); setIstEuLieferung(false); setIstDrittlandLeistung(false); setIstAusfuhrlieferung(false)
                setIstRcInland(false)
              }
            }}
            className="mt-0.5 rounded border-slate-300 dark:border-slate-600"
          />
          <span className="text-slate-600 dark:text-slate-300">
            Steuerfreie Leistung nach {befreiung4?.paragraph ?? '§ 4 UStG'}
            <InfoTooltip text="Die Rechnung wird ohne Umsatzsteuer gestellt und trägt den Pflichthinweis auf die Steuerbefreiung. Steuerpflichtige Leistungen – z. B. ein Gutachten – bitte auf einer eigenen Rechnung ohne diesen Haken abrechnen." side="bottom" />
          </span>
        </label>
      )}

      {/* Migration 221: § 13b im Inland - nur mit Schalter unter Funktionen und bei Kunden mit
          Bescheinigung USt 1 TG (oder wenn das Kennzeichen an dieser Rechnung schon gesetzt ist) */}
      {typ === 'ausgang' && dokumentTyp !== 'Lieferschein' && ((rcInlandAktiv && !!kundeRc?.rc_inland) || istRcInland) && (
        <div className="space-y-2">
          <label className="flex items-start gap-2 text-sm cursor-pointer">
            <input
              type="checkbox"
              checked={istRcInland}
              onChange={(e) => {
                setIstRcInland(e.target.checked)
                if (e.target.checked) {
                  setIstReverseCharge(false); setIstEuLieferung(false); setIstDrittlandLeistung(false); setIstAusfuhrlieferung(false)
                  setSteuerfrei4(false)
                }
                setSonderfallManuell(true)
              }}
              className="mt-0.5 rounded border-slate-300 dark:border-slate-600"
            />
            <span className="text-slate-600 dark:text-slate-300">
              Kunde schuldet die Steuer (§ 13b UStG im Inland)
              <InfoTooltip text="Für Bauleistungen, Gebäudereinigung, Schrott- und Edelmetalllieferungen oder Handys ab 5.000 € an Unternehmer, die die Steuer selbst schulden. Bei Bau und Reinigung weist der Kunde das mit der Bescheinigung USt 1 TG nach. Die Rechnung wird ohne Umsatzsteuer gestellt, mit Hinweis auf die Steuerschuldnerschaft des Leistungsempfängers; in der UStVA steht der Betrag in Kennzahl 60." side="bottom" />
            </span>
          </label>
          {rcBescheinigungAbgelaufen && (
            <div className="flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
              <span className="shrink-0">⚠</span>
              <span>Die Bescheinigung USt 1 TG dieses Kunden ist am {formatDatum(kundeRc?.rc_inland_gueltig_bis ?? '')} abgelaufen. Lass dir eine neue geben, bevor du ohne Umsatzsteuer abrechnest.</span>
            </div>
          )}
        </div>
      )}

      {/* Einmalkunde/Freitext-Lieferant-Adresse – nur wenn kein Stammdatensatz gewählt (Freitext-Modus) */}
      {!partnerId && partnerFreitext.trim() && (
        <div className="rounded-lg border border-dashed border-slate-300 dark:border-slate-600 bg-slate-50 dark:bg-slate-800/50 p-3 space-y-2">
          <p className="text-xs text-slate-500 dark:text-slate-400">
            {typ === 'ausgang'
              ? 'Adresse des Einmalkunden (optional – erscheint im PDF)'
              : 'Adresse des Lieferanten (optional – Land wichtig für die richtige Buchungskategorie bei Auslandslieferanten)'}
          </p>
          <div className="flex gap-2">
            <div className="flex-1">
              <input
                type="text"
                value={partnerStrasse}
                onChange={e => setPartnerStrasse(e.target.value)}
                placeholder="Straße"
                className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
              />
            </div>
            <div className="w-24">
              <input
                type="text"
                value={partnerHausnummer}
                onChange={e => setPartnerHausnummer(e.target.value)}
                placeholder="Nr."
                className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
              />
            </div>
          </div>
          <div className="flex gap-2">
            <div className="w-28">
              <input
                type="text"
                value={partnerPlz}
                onChange={e => setPartnerPlz(e.target.value)}
                placeholder="PLZ"
                className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
              />
            </div>
            <div className="flex-1">
              <input
                type="text"
                value={partnerOrt}
                onChange={e => setPartnerOrt(e.target.value)}
                placeholder="Ort"
                className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
              />
            </div>
            <div className="w-40">
              <LandCombobox value={partnerLand || 'DE'} onChange={(code) => setPartnerLand(code)} />
            </div>
          </div>
        </div>
      )}

      {/* Issue #495: Adressrollen – Lieferschein: Lieferadresse im Adressfeld;
          Rechnung/Abschlag: Rechnungsadresse im Adressfeld + Lieferadresse als eigene Zeile */}
      {typ === 'ausgang' && dokumentTyp === 'Lieferschein' && (
        <LieferadresseAuswahl
          kundeId={kundeIdNum}
          value={lieferadresseId}
          onChange={setLieferadresseId}
          leerText="Kunde (Stammanschrift)"
          className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
        />
      )}
      {typ === 'ausgang' && dokumentTyp !== 'Lieferschein' && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <RechnungsadresseAuswahl
            kundeId={kundeIdNum}
            value={empfaengerId}
            onChange={setEmpfaengerId}
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
          />
          <LieferadresseAuswahl
            kundeId={kundeIdNum}
            value={lieferadresseId}
            onChange={setLieferadresseId}
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
          />
        </div>
      )}

      {/* Issue #419: Verrechnung offener Abschlagsrechnungen des gewählten Kunden */}
      {dokumentTyp === 'Rechnung' && typ === 'ausgang' && kundeIdNum && !!unternehmen?.abschlagsrechnungen_aktiv && offeneAbschlaege.length > 0 && (
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
            Offene Abschlagsrechnungen verrechnen
          </label>
          <div className="space-y-1 border border-slate-200 dark:border-slate-700 rounded-lg px-3 py-2">
            {offeneAbschlaege.map(abschlag => (
              <label key={abschlag.id} className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-200">
                <input
                  type="checkbox"
                  checked={verrechneteAbschlagIds.has(abschlag.id)}
                  onChange={(e) => e.target.checked ? abschlagVerrechnen(abschlag) : abschlagEntfernen(abschlag.id)}
                />
                {abschlag.rechnungsnummer} vom {formatDatum(abschlag.datum)} – {formatEuro(abschlag.brutto_gesamt)}
              </label>
            ))}
          </div>
        </div>
      )}

      {/* §19-Hinweis - nur noch für Eingang: beim Ausgang ist das Steuersatz-Feld jetzt
          komplett ausgeblendet statt nur gesperrt, es gibt also nichts mehr zu erklären. */}
      {istKleinunternehmer && typ === 'eingang' && (
        <div className="flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
          <span className="mt-0.5">ℹ️</span>
          <span>
            <strong>Kleinunternehmer §19 UStG</strong> – Trag den tatsächlich vom Lieferanten ausgewiesenen USt-Satz ein - die Vorsteuer ist als Kleinunternehmer trotzdem nicht abziehbar.
          </span>
        </div>
      )}

      {/* Positionen */}
      <div>
        <div className="flex items-center justify-between mb-2">
          <label className="text-sm font-medium text-slate-700 dark:text-slate-200">
            {typ === 'eingang' && schnellmodus ? 'Rechnungsbetrag *' : 'Positionen *'}
          </label>
          <div className="flex items-center gap-3">
            {!schnellmodus && typ === 'eingang' && positionen.length > 1 && (
              <button
                type="button"
                onClick={zusammenfassenNachSteuersatz}
                className="text-xs text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200 underline"
                title="Alle Positionen nach Steuersatz summieren (z.B. alle 7%-Positionen → eine Zeile)"
              >
                ∑ Nach Steuersatz zusammenfassen
              </button>
            )}
            {typ === 'eingang' && (
              <button
                type="button"
                onClick={() => setSchnellmodus((v) => !v)}
                className="text-xs text-blue-600 hover:text-blue-700 underline"
              >
                {schnellmodus ? 'Positionen aufschlüsseln →' : '← Einfache Eingabe'}
              </button>
            )}
            {(!schnellmodus || typ === 'ausgang') && !sperreUstAufNull && dokumentTyp !== 'Lieferschein' && (
              <button
                type="button"
                onClick={toggleEingabeModus}
                className="text-xs text-blue-600 hover:text-blue-700 underline"
                title={eingabeModus === 'netto' ? 'mit MwSt' : 'ohne MwSt'}
              >
                {eingabeModus === 'netto' ? 'Brutto eingeben' : 'Netto eingeben'}
              </button>
            )}
            {!schnellmodus && typ === 'ausgang' && (
              <button
                type="button"
                onClick={() => setShowNeuArtikel(true)}
                className="text-xs text-slate-500 dark:text-slate-400 hover:text-blue-600 dark:hover:text-blue-400"
              >
                + Neuer Artikel
              </button>
            )}
            {!schnellmodus && (
              <button
                type="button"
                onClick={addPosition}
                className="text-xs text-blue-600 hover:text-blue-700 font-medium"
              >
                + Position hinzufügen
              </button>
            )}
          </div>
        </div>

        {zeigeDrittlandHinweis && (
          <div className="flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
            <span className="shrink-0">⚠</span>
            <span>
              Der Lieferant sitzt außerhalb der EU. Prüfe die Kategorie: für Dienstleistungen (z. B. Software) „Drittland-Dienstleistungen (§13b Abs. 2)“, für Waren „Wareneinkauf Drittland (USt bereits in Rechnung)“ oder „Wareneinkauf Drittland (ohne USt)“, für die Zahlung an Zoll oder Paketdienst „Einfuhrumsatzsteuer (Zoll/DHL)“.
            </span>
          </div>
        )}

        {zeigeEuHinweis && (
          <div className="flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
            <span className="shrink-0">⚠</span>
            <span>
              Der Lieferant sitzt in der EU. Prüfe die Kategorie: für Dienstleistungen „EU-Dienstleistungen (§13b Abs. 1)“, für Waren{' '}
              {partnerId && !lieferantUstIdnr ? (
                <>„Wareneinkauf EU (ohne USt-IdNr)“, weil beim Lieferanten keine USt-IdNr hinterlegt ist. Hat er eine, trage sie ein und nimm „Wareneinkauf EU“.</>
              ) : (
                <>„Wareneinkauf EU“ oder, wenn der Lieferant keine USt-IdNr hat, „Wareneinkauf EU (ohne USt-IdNr)“.</>
              )}
            </span>
          </div>
        )}

        {widerspruchKat && lieferantLand && (
          <div className="flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
            <span className="shrink-0">⚠</span>
            <span>
              Land und Kategorie passen nicht zusammen: Der Lieferant sitzt {
                { inland: 'in Deutschland', eu: 'in der EU', drittland: 'außerhalb der EU' }[landGebiet(lieferantLand)]
              }, „{widerspruchKat.name}“ ist für Lieferanten {
                kategorieGebiet(widerspruchKat) === 'eu' ? 'aus anderen EU-Ländern' : 'außerhalb der EU'
              } gedacht. Prüfe das Land des Lieferanten und die Kategorie.
            </span>
          </div>
        )}

        {zeigeZollMischWarnung && (
          <div className="flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
            <span className="shrink-0">⚠</span>
            <span>
              „Zoll / Einfuhrabgaben" bzw. „Einfuhrumsatzsteuer (Zoll/DHL)" zusammen mit einer anderen Kategorie beim gleichen USt-Satz auf dieser Rechnung – beim Bezahlen würden beide Beträge in einer Buchung zusammengefasst. DHL/Zoll-Rechnungen gehören als eigene Eingangsrechnung erfasst (eigener Lieferant, eigenes Datum), nicht als Position auf der Warenrechnung.
            </span>
          </div>
        )}

        {/* Schnellmodus (nur Eingang) */}
        {typ === 'eingang' && schnellmodus ? (
          <div className="border border-slate-200 dark:border-slate-700 rounded-xl p-4 space-y-3">
            <div>
              <label className="block text-xs text-slate-500 dark:text-slate-400 mb-1">Beschreibung / Verwendungszweck</label>
              <input
                type="text"
                value={positionen[0]?.beschreibung ?? ''}
                onChange={(e) => updatePosition(0, 'beschreibung', e.target.value)}
                className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 dark:placeholder-slate-400"
                placeholder="z. B. Lieferantenrechnung Bürobedarf"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs text-slate-500 dark:text-slate-400 mb-1" title={eingabeModus === 'netto' ? 'ohne MwSt' : 'mit MwSt'}>
                  {eingabeModus === 'netto' ? 'Nettobetrag (€)' : 'Bruttobetrag (€)'}
                </label>
                <div className="flex gap-2">
                  <input
                    required
                    type="text"
                    value={positionen[0]?.netto ?? ''}
                    onChange={(e) => updatePosition(0, 'netto', e.target.value)}
                    className="flex-1 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                    placeholder="0,00"
                  />
                  {!sperreUstAufNull && (
                    <button
                      type="button"
                      onClick={toggleEingabeModus}
                      className="px-2 py-1 text-xs border border-slate-300 dark:border-slate-600 rounded-lg text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-700 whitespace-nowrap"
                      title={eingabeModus === 'netto' ? 'mit MwSt' : 'ohne MwSt'}
                    >
                      {eingabeModus === 'netto' ? '→ Brutto' : '→ Netto'}
                    </button>
                  )}
                </div>
              </div>
              <div>
                <label className="block text-xs text-slate-500 dark:text-slate-400 mb-1">USt-Satz</label>
                {sperreUstAufNull ? (
                  <div className="w-full border border-slate-200 dark:border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-400 dark:text-slate-500 bg-slate-50 dark:bg-slate-800">
                    §19 – keine USt
                  </div>
                ) : (
                  <select
                    value={positionen[0]?.ust_satz ?? defaultUstGlobal}
                    onChange={(e) => updatePosition(0, 'ust_satz', e.target.value)}
                    className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                  >
                    {aktiveSaetze.map((s) => {
                      const val = String(parseFloat(s.satz))
                      return <option key={s.id} value={val}>{val} %</option>
                    })}
                  </select>
                )}
              </div>
            </div>
            {/* Kategorie */}
            <div>
              <label className="block text-xs text-slate-500 dark:text-slate-400 mb-1">Kategorie</label>
              <div className="flex gap-1">
                <select
                  value={positionen[0]?.kategorie_id ?? ''}
                  onChange={(e) => updatePosition(0, 'kategorie_id', e.target.value)}
                  className="flex-1 border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                >
                  <option value="">— keine Kategorie —</option>
                  <optgroup label="Betriebsausgaben">
                    {aufwandKat.map((k) => <option key={k.id} value={String(k.id)}>{k.name}</option>)}
                  </optgroup>
                  {anlageKat.length > 0 && (
                    <optgroup label="Investitionen">
                      {anlageKat.map((k) => <option key={k.id} value={String(k.id)}>{k.name}</option>)}
                    </optgroup>
                  )}
                </select>
                <button
                  type="button"
                  onClick={() => setShowNeuKategorieForm(true)}
                  title="Neue Kategorie anlegen"
                  className="shrink-0 px-2.5 rounded-lg border border-slate-300 dark:border-slate-600 text-slate-500 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-700 text-base leading-none"
                >
                  +
                </button>
              </div>
              {showNeuKategorieForm && (
                <KategorieErstellenModal
                  kontenPflicht
                  onClose={() => setShowNeuKategorieForm(false)}
                  onSave={(neu) => { setShowNeuKategorieForm(false); updatePosition(0, 'kategorie_id', String(neu.id)) }}
                />
              )}
            </div>

            {/* Summenanzeige */}
            {parseFloat((positionen[0]?.netto ?? '').replace(',', '.')) !== 0 && (
              <div className="text-xs text-right text-slate-500 dark:text-slate-400 space-y-0.5 pt-1 border-t border-slate-100 dark:border-slate-700">
                <div title="ohne MwSt">Netto{eingabeModus === 'brutto' && ' (berechnet)'}: <span className="font-medium text-slate-700 dark:text-slate-200">{formatEuro(anzeigeSummen.netto)}</span></div>
                {anzeigeSummen.ust !== 0 && <div>USt: <span className="text-slate-600 dark:text-slate-300">{formatEuro(anzeigeSummen.ust)}</span></div>}
                <div className="font-semibold text-slate-800 dark:text-slate-100" title="mit MwSt">Brutto{eingabeModus === 'netto' && ' (berechnet)'}: {formatEuro(anzeigeSummen.brutto)}</div>
              </div>
            )}
          </div>
        ) : (
        /* Positionstabelle */
        <div className="border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden">
          <table className="w-full text-xs">
            <thead className="bg-slate-50 dark:bg-slate-900">
              <tr>
                {zeigeDatum && <th className="px-3 py-2 text-left text-slate-500 dark:text-slate-400 font-medium w-32">Datum</th>}
                <th className="px-3 py-2 text-left text-slate-500 dark:text-slate-400 font-medium">Beschreibung</th>
                <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium w-16">Menge</th>
                <th className="px-3 py-2 text-left text-slate-500 dark:text-slate-400 font-medium w-20">Einheit</th>
                {dokumentTyp !== 'Lieferschein' && <>
                  <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium w-24" title={eingabeModus === 'netto' ? 'ohne MwSt' : 'mit MwSt'}>
                    {eingabeModus === 'netto' ? 'Netto (€)' : 'Brutto (€)'}
                  </th>
                  <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium w-24">Rabatt</th>
                  <th className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 font-medium w-16">USt %</th>
                  {zeigeKatSpalte && (
                    <th className="px-3 py-2 text-left text-slate-500 dark:text-slate-400 font-medium w-28">
                      {typ === 'eingang' ? 'Konto' : 'Kategorie'}
                    </th>
                  )}
                </>}
                <th className="px-3 py-2 w-8"></th>
              </tr>
            </thead>
            <tbody>
              {positionen.map((pos, i) => (
                pos.abschlag_rechnung_id ? (
                  // Issue #419: eine verrechnete Abschlagsrechnung ist kein "Menge × Einzelpreis"
                  // - Menge/Einheit sind hier bedeutungslos und würden nur verwirren (Nutzer-
                  // Feedback: "Nenne es nicht Position, sondern Betrag"). Menge/Einheit bleiben
                  // als "–" ausgeblendet, der tatsächliche Abzugsbetrag (bereits das fertige
                  // Vorzeichen-Ergebnis aus Netto × Menge) steht stattdessen klar in einer Zahl.
                  <tr key={i} className="border-t border-slate-100 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/60 text-slate-500 dark:text-slate-400">
                    {zeigeDatum && <td className="px-3 py-1.5"></td>}
                    <td className="px-3 py-1.5 italic whitespace-pre-wrap">{pos.beschreibung}</td>
                    <td className="px-3 py-1.5 text-right">–</td>
                    <td className="px-3 py-1.5">–</td>
                    {dokumentTyp !== 'Lieferschein' && <>
                      <td className="px-3 py-1.5 text-right font-medium">
                        {formatEuro(parseFloat(pos.netto || '0') * parseFloat(pos.menge || '0'))}
                      </td>
                      <td className="px-3 py-1.5"></td>
                      <td className="px-3 py-1.5 text-right">{pos.ust_satz} %</td>
                      {zeigeKatSpalte && <td className="px-3 py-1.5"></td>}
                    </>}
                    <td className="px-2 py-1.5 text-center">
                      <button
                        type="button"
                        onClick={() => abschlagEntfernen(pos.abschlag_rechnung_id!)}
                        className="text-slate-300 hover:text-red-500 text-base leading-none"
                        title="Verrechnung entfernen"
                      >
                        ×
                      </button>
                    </td>
                  </tr>
                ) : (
                <tr key={i} className="border-t border-slate-100 dark:border-slate-700">
                  {zeigeDatum && (
                    <td className="px-2 py-1.5">
                      <input type="date" value={pos.leistungsdatum ?? ''} aria-label="Leistungsdatum"
                        onChange={(e) => updatePosition(i, 'leistungsdatum', e.target.value)}
                        className="w-full border-0 outline-none bg-transparent text-slate-700 dark:text-slate-200 text-xs" />
                    </td>
                  )}
                  <td className={`px-2 py-1.5 ${fehlerRing(positionenFehlen && !pos.beschreibung.trim())}`}>
                    <ArtikelAutocomplete
                      value={pos.beschreibung}
                      onChange={(v) => updatePosition(i, 'beschreibung', v)}
                      onArtikelWahl={(a) => fillPositionFromArtikel(i, a)}
                      placeholder="Beschreibung"
                      inputClassName="w-full border-0 outline-none bg-transparent text-slate-700 dark:text-slate-200 placeholder-slate-300 dark:placeholder-slate-500 text-xs"
                    />
                  </td>
                  <td className="px-2 py-1.5">
                    <div className="flex items-center gap-0.5 justify-end">
                      <button type="button" tabIndex={-1}
                        onClick={() => updatePosition(i, 'menge', adjustMenge(pos.menge, -stepFuerEinheit(pos.einheit)))}
                        className="text-slate-300 hover:text-blue-500 dark:text-slate-600 dark:hover:text-blue-400 leading-none shrink-0 text-base">−</button>
                      <input
                        type="text"
                        value={pos.menge}
                        onChange={(e) => updatePosition(i, 'menge', e.target.value)}
                        className="w-8 border-0 outline-none bg-transparent text-center text-slate-700 dark:text-slate-200"
                      />
                      <button type="button" tabIndex={-1}
                        onClick={() => updatePosition(i, 'menge', adjustMenge(pos.menge, +stepFuerEinheit(pos.einheit)))}
                        className="text-slate-300 hover:text-blue-500 dark:text-slate-600 dark:hover:text-blue-400 leading-none shrink-0 text-base">+</button>
                    </div>
                  </td>
                  <td className="px-2 py-1.5">
                    <EinheitZelle
                      value={pos.einheit}
                      onChange={(v) => updatePosition(i, 'einheit', v)}
                    />
                  </td>
                  {dokumentTyp !== 'Lieferschein' && <>
                    <td className="px-2 py-1.5">
                      <input
                        required
                        type="text"
                        value={editingPreisIdx === i ? pos.netto : formatPreis(pos.netto)}
                        onChange={(e) => updatePosition(i, 'netto', e.target.value)}
                        onFocus={() => setEditingPreisIdx(i)}
                        onBlur={() => setEditingPreisIdx(null)}
                        className="w-full border-0 outline-none bg-transparent text-right text-slate-700 dark:text-slate-200"
                        placeholder="0,00"
                      />
                    </td>
                    <td className="px-2 py-1.5">
                      <RabattZelle
                        pos={{ einzelpreis: pos.netto, menge: pos.menge, rabatt_prozent: pos.rabatt_prozent, rabatt_betrag: pos.rabatt_betrag }}
                        onChange={(f) => setPositionen((prev) => prev.map((p, idx) => idx === i ? { ...p, ...f } : p))}
                        inputClassName="w-full border-0 outline-none bg-transparent text-slate-700 dark:text-slate-200 placeholder-slate-300 dark:placeholder-slate-600"
                      />
                    </td>
                    <td className="px-2 py-1.5">
                      {pos.differenzbesteuerung ? (
                        <div className="text-right text-xs font-medium text-amber-600 dark:text-amber-400 px-1">§25a</div>
                      ) : sperreUstAufNull ? (
                        <div className="text-right text-xs text-slate-400 dark:text-slate-500 px-1">§19</div>
                      ) : (
                        <select
                          value={pos.ust_satz}
                          onChange={(e) => updatePosition(i, 'ust_satz', e.target.value)}
                          className="w-full border-0 outline-none bg-transparent text-right text-slate-700 dark:text-slate-200"
                        >
                          {aktiveSaetze.map((s) => {
                            const val = String(parseFloat(s.satz))
                            return (
                              <option key={s.id} value={val}>{val} %</option>
                            )
                          })}
                        </select>
                      )}
                    </td>
                    {typ === 'eingang' && (
                      <td className="px-2 py-1.5">
                        <select
                          value={pos.kategorie_id ?? ''}
                          onChange={(e) => updatePosition(i, 'kategorie_id', e.target.value)}
                          className="w-full border-0 outline-none bg-transparent text-slate-700 dark:text-slate-200 text-xs"
                        >
                          <option value="">— Hauptkategorie —</option>
                          {(kategorien ?? []).filter((k) => k.kontenart === 'Aufwand' || k.kontenart === 'Anlage').map((k) => (
                            <option key={k.id} value={String(k.id)}>{katLabel(k, katModus)}</option>
                          ))}
                        </select>
                      </td>
                    )}
                    {typ === 'ausgang' && zeigeKatSpalte && (
                      <td className="px-2 py-1.5">
                        <select
                          value={pos.kategorie_id ?? ''}
                          onChange={(e) => updatePosition(i, 'kategorie_id', e.target.value)}
                          aria-label={`Kategorie Position ${i + 1}`}
                          title="Erlös-Kategorie für die Buchung der Zahlung – leer = automatisch (Betriebseinnahmen)"
                          className="w-full border-0 outline-none bg-transparent text-slate-700 dark:text-slate-200 text-xs"
                        >
                          <option value="">— automatisch —</option>
                          {erloesKat.map((k) => (
                            <option key={k.id} value={String(k.id)}>{katLabel(k, katModus)}</option>
                          ))}
                        </select>
                      </td>
                    )}
                  </>}
                  <td className="px-2 py-1.5 text-center">
                    {positionen.length > 1 && (
                      <button
                        type="button"
                        onClick={() => removePosition(i)}
                        className="text-slate-300 hover:text-red-500 text-base leading-none"
                      >
                        ×
                      </button>
                    )}
                  </td>
                </tr>
                )
              ))}
            </tbody>
            {dokumentTyp !== 'Lieferschein' && (
            <tfoot className="bg-slate-50 dark:bg-slate-900 border-t border-slate-200 dark:border-slate-700">
              {!sperreUstAufNull && (
                <>
                  <tr>
                    <td colSpan={(zeigeKatSpalte ? 6 : 5) + (zeigeDatum ? 1 : 0)} className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 text-xs" title="ohne MwSt">
                      Netto{eingabeModus === 'brutto' && <span className="text-slate-400 dark:text-slate-500"> (berechnet)</span>}
                    </td>
                    <td colSpan={2} className="px-3 py-2 text-right font-medium text-slate-700 dark:text-slate-200">{formatEuro(anzeigeSummen.netto)}</td>
                  </tr>
                  <tr>
                    <td colSpan={(zeigeKatSpalte ? 6 : 5) + (zeigeDatum ? 1 : 0)} className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 text-xs">USt</td>
                    <td colSpan={2} className="px-3 py-2 text-right text-slate-600 dark:text-slate-300">{formatEuro(anzeigeSummen.ust)}</td>
                  </tr>
                </>
              )}
              {rechnungRabattNum > 0 && (
                <tr>
                  <td colSpan={(zeigeKatSpalte ? 6 : 5) + (zeigeDatum ? 1 : 0)} className="px-3 py-2 text-right text-slate-500 dark:text-slate-400 text-xs">
                    Zwischensumme Brutto
                  </td>
                  <td colSpan={2} className="px-3 py-2 text-right text-slate-600 dark:text-slate-300">{formatEuro(summen.brutto)}</td>
                </tr>
              )}
              {rechnungRabattNum > 0 && (
                <tr>
                  <td colSpan={(zeigeKatSpalte ? 6 : 5) + (zeigeDatum ? 1 : 0)} className="px-3 py-2 text-right text-slate-400 dark:text-slate-500 text-xs">
                    {rechnungRabattModus === 'betrag' ? 'Abzug' : `Rabatt ${rechnungRabattNum} %`}
                  </td>
                  <td colSpan={2} className="px-3 py-2 text-right text-slate-400 dark:text-slate-500 text-xs">
                    {(() => {
                      // Gutschrift (negative Summe): Rabatt mindert Richtung null → „+ 9,99 €“
                      const v = rechnungRabattModus === 'betrag'
                        ? (summen.brutto < 0 ? -rechnungRabattNum : rechnungRabattNum)
                        : summen.brutto * rechnungRabattNum / 100
                      return v < 0 ? `+ ${formatEuro((-v).toFixed(2))}` : `− ${formatEuro(v.toFixed(2))}`
                    })()}
                  </td>
                </tr>
              )}
              <tr>
                <td colSpan={(zeigeKatSpalte ? 6 : 5) + (zeigeDatum ? 1 : 0)} className="px-3 py-2 text-right font-semibold text-slate-700 dark:text-slate-200" title="mit MwSt">
                  Brutto{eingabeModus === 'netto' && <span className="text-slate-400 dark:text-slate-500 font-normal"> (berechnet)</span>}
                </td>
                <td colSpan={2} className="px-3 py-2 text-right font-bold text-slate-800 dark:text-slate-100">{formatEuro(anzeigeSummen.brutto)}</td>
              </tr>
            </tfoot>
            )}
          </table>
        </div>
        )}
        {ausgangKatGesperrt && dokumentTyp !== 'Lieferschein' && (
          <p className="text-xs text-slate-400 dark:text-slate-500 mt-1">
            Die Erlös-Kategorie legt RechnungsFee bei diesem Steuerfall automatisch fest.
          </p>
        )}
        {zeigeValidierung && positionenFehlen && (
          <p className="text-xs text-red-600 dark:text-red-400 mt-1">
            Bitte mindestens eine Position mit Beschreibung eingeben.
          </p>
        )}
      </div>

      {/* Lager-Warnungen – nur bei Ausgangsrechnungen */}
      {(() => {
        const warnungen = typ === 'eingang' ? [] : positionen.filter(p =>
          p.art_lager_aktiv && p.art_minusbestand_erlaubt === false &&
          parseFloat(p.menge || '1') > parseFloat(p.art_bestand || '0')
        )
        if (warnungen.length === 0) return null
        return (
          <div className="p-3 bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-800 rounded-xl text-xs text-red-700 dark:text-red-300 space-y-1">
            <p className="font-semibold">Bestand nicht ausreichend – Finalisierung wird blockiert:</p>
            {warnungen.map((p, i) => (
              <p key={i}>• {p.beschreibung}: benötigt {p.menge} {p.einheit}, verfügbar {parseFloat(p.art_bestand || '0').toLocaleString('de-DE', { maximumFractionDigits: 3 })} {p.einheit}</p>
            ))}
            <p className="text-red-500 dark:text-red-400 pt-0.5">Bestand anpassen oder Minusbestand im Artikelstamm erlauben.</p>
          </div>
        )
      })()}

      {showNeuArtikel && (
        <ArtikelFormModal
          onClose={() => setShowNeuArtikel(false)}
          onSuccess={() => setShowNeuArtikel(false)}
          onSaveArtikel={(neu) => {
            setShowNeuArtikel(false)
            const istDiff = neu.differenzbesteuerung
            const ust_satz = (sperreUstAufNull || istDiff || istReverseCharge || istEuLieferung || istDrittlandLeistung || istAusfuhrlieferung || steuerfrei4 || istRcInland) ? '0' : String(parseInt(neu.steuersatz))
            const preis = istDiff ? neu.vk_brutto : (eingabeModus === 'netto' ? neu.vk_netto : neu.vk_brutto)
            setPositionen(prev => {
              const letzteIdx = prev.length - 1
              const lagerFelder = {
                art_lager_aktiv: neu.lager_aktiv, art_bestand: neu.bestand_aktuell, art_minusbestand_erlaubt: neu.minusbestand_erlaubt, art_typ: neu.typ,
                // Issue #678: Erlös-Kategorie des neuen Artikels vorbelegen
                ...(typ === 'ausgang' && neu.erloes_kategorie_id && erloesKat.some((k) => k.id === neu.erloes_kategorie_id)
                  ? { kategorie_id: String(neu.erloes_kategorie_id) } : {}),
              }
              if (letzteIdx >= 0 && !prev[letzteIdx].beschreibung) {
                return prev.map((p, idx) => idx === letzteIdx
                  ? { ...p, beschreibung: neu.beschreibung ? `${neu.bezeichnung}\n${neu.beschreibung}` : neu.bezeichnung, einheit: neu.einheit, ust_satz, netto: preis.replace('.', ','), artikel_id: neu.id, differenzbesteuerung: istDiff, ...lagerFelder }
                  : p)
              }
              return [...prev, { beschreibung: neu.beschreibung ? `${neu.bezeichnung}\n${neu.beschreibung}` : neu.bezeichnung, menge: '1', einheit: neu.einheit, ust_satz, netto: preis.replace('.', ','), artikel_id: neu.id, differenzbesteuerung: istDiff, ...lagerFelder }]
            })
          }}
        />
      )}

      {typ === 'ausgang' && (
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Einleitungstext</label>
          <MarkdownTextfeld
            value={einleitungstext}
            onChange={setEinleitungstext}
            vorschau
            aria-label="Einleitungstext"
            rows={3}
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 resize-y dark:bg-slate-700 dark:text-slate-100 dark:placeholder-slate-400"
            placeholder="Erscheint vor der Positionstabelle. Leer = Standard aus den Einstellungen für diesen Dokumenttyp."
          />
        </div>
      )}

      {/* Issue #474: nur mit Schalter sichtbar - oder wenn schon ein Wert drinsteht, damit er nicht unsichtbar mitläuft */}
      {typ === 'ausgang' && (!!unternehmen?.bt22_bemerkung_aktiv || !!bemerkungErechnung) && (
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
            Bemerkung für die E-Rechnung <span className="text-slate-400 font-normal">(optional, BT-22)</span>
          </label>
          <textarea
            value={bemerkungErechnung}
            onChange={(e) => setBemerkungErechnung(e.target.value)}
            rows={2}
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 resize-y dark:bg-slate-700 dark:text-slate-100 dark:placeholder-slate-400"
            placeholder="Genau so, wie dein Kunde es vorgibt. Leer = die Notizen gehen wie bisher in die E-Rechnung."
          />
          <p className="text-xs text-slate-400 dark:text-slate-500 mt-1">
            Steht auch im PDF unter dem Einleitungstext. Ist das Feld gefüllt, erscheinen die Notizen nur noch im PDF.
          </p>
        </div>
      )}

      {typ === 'ausgang' && (
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Schlusstext</label>
          <MarkdownTextfeld
            value={schlusstext}
            onChange={setSchlusstext}
            vorschau
            aria-label="Schlusstext"
            rows={3}
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 resize-y dark:bg-slate-700 dark:text-slate-100 dark:placeholder-slate-400"
            placeholder="Erscheint nach den Positionen/Summen. Leer = Standard aus den Einstellungen für diesen Dokumenttyp."
          />
        </div>
      )}

      {/* Issue #617: direkt unter den Positionen, vor den Notizen */}
      {zeigePrivatanteil && (
        <AufteilungFeld
          id="privatanteil"
          prozent={privatanteil}
          setProzent={setPrivatanteil}
          ziel={aufteilungZiel}
          setZiel={setAufteilungZiel}
          kategorien={kategorien}
          quelleId={kategorieId}
          ist13b={hat13b}
        />
      )}

      <div>
        <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">Notizen</label>
        <textarea
          value={notizen}
          onChange={(e) => setNotizen(e.target.value)}
          rows={2}
          className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 resize-none dark:bg-slate-700 dark:text-slate-100 dark:placeholder-slate-400"
          placeholder={typ === 'ausgang' && !bemerkungErechnung.trim() ? 'Erscheint als Fußtext auf dem PDF und als Bemerkung (BT-22) in der E-Rechnung' : 'Erscheint als Fußtext auf dem PDF'}
        />
      </div>

      {typ === 'eingang' && (
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
            Belegnr. des Lieferanten
            <span className="text-slate-400 dark:text-slate-500 font-normal ml-1">(optional)</span>
          </label>
          <div className={pfRing('externe_belegnr')}>
            <input
              type="text"
              value={externeBelegnr}
              onChange={(e) => setExterneBelegnr(e.target.value)}
              className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 dark:placeholder-slate-400"
              placeholder="z. B. RE-2025-0042"
            />
          </div>
        </div>
      )}

      {typ === 'ausgang' && (
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
            Bestellnummer des Kunden
            <span className="text-slate-400 dark:text-slate-500 font-normal ml-1">(optional, in der E-Rechnung BT-13)</span>
          </label>
          <input
            type="text"
            value={kundenBestellnummer}
            onChange={(e) => setKundenBestellnummer(e.target.value)}
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 dark:placeholder-slate-400"
            placeholder="Bestell-/Referenznummer des Kunden"
          />
        </div>
      )}

      {/* Issue #477: nur wenn überhaupt ein aktives Paket existiert (oder schon eins gewählt ist) */}
      {typ === 'ausgang' && dokumentTyp !== 'Lieferschein' && (!!paketId || !!pakete?.some(p => p.aktiv)) && (
        <div>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-200 mb-1">
            Dokumentenpaket
            <span className="text-slate-400 dark:text-slate-500 font-normal ml-1">(optional, geht beim Mailversand mit)</span>
          </label>
          <select
            value={paketId}
            onChange={(e) => setPaketId(e.target.value)}
            className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
          >
            <option value="">— Kein Paket —</option>
            {pakete?.filter(p => p.aktiv || p.id.toString() === paketId).map(p => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
        </div>
      )}

      {/* Datenübernahme: Altrechnung, die außerhalb von RechnungsFee geschrieben und verschickt wurde.
          Nur beim Neuanlegen - danach gilt die gleiche Sperre wie beim CSV-Import. */}
      {typ === 'ausgang' && !initial && dokumentTyp === 'Rechnung' && unternehmen?.datenmigration_aktiv && (
        <label className="flex items-start gap-3 rounded-lg border border-amber-200 dark:border-amber-800 bg-amber-50/60 dark:bg-amber-950/20 p-3 cursor-pointer">
          <input
            type="checkbox"
            checked={externErstellt}
            onChange={(e) => setExternErstellt(e.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
          />
          <span className="text-sm text-slate-700 dark:text-slate-200">
            Extern erstellte Rechnung (Altbestand)
            <span className="block text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              Für Rechnungen, die außerhalb von RechnungsFee geschrieben und verschickt wurden – z. B. beim Umstieg
              mit Originalnummer und -datum. Maßgeblich bleibt das Original: RechnungsFee erzeugt dafür kein eigenes
              PDF und versendet sie nicht. Zahlungen, Umsatzsteuer, offene Posten und Mahnungen laufen normal.
              Original und ggf. Berichtigung kannst du danach als Beleg anhängen.
            </span>
          </span>
        </label>
      )}

      <div className="flex gap-2">
        <button
          type="button"
          onClick={onCancel}
          className="px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 dark:text-slate-300"
        >
          Abbrechen
        </button>
        <button
          type="button"
          onClick={(e) => handleSubmit(e, true)}
          className="flex-1 px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700"
        >
          📝 Entwurf speichern
        </button>
        <button
          type="button"
          onClick={(e) => handleSubmit(e, false)}
          disabled={typ !== 'eingang' && positionen.some(p =>
            p.art_lager_aktiv && p.art_minusbestand_erlaubt === false &&
            parseFloat(p.menge || '1') > parseFloat(p.art_bestand || '0')
          )}
          className="flex-1 px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          ✓ {initial ? 'Speichern & Finalisieren' : 'Finalisieren'}
        </button>
      </div>
    </form>
  )
}

// ---------------------------------------------------------------------------
// Konfidenz-Indikator
// ---------------------------------------------------------------------------

function KonfidenzDot({ level }: { level?: string }) {
  if (!level || level === 'ok') return null
  if (level === 'fehlt') return (
    <span title="Feld nicht erkannt" className="inline-block w-2 h-2 rounded-full bg-red-500 flex-shrink-0" />
  )
  return (
    <span title="Plausibilität prüfen" className="inline-block w-2 h-2 rounded-full bg-amber-400 flex-shrink-0" />
  )
}

function LieferantVorschlagBox({ vorschlaege }: { vorschlaege: LieferantVorschlag[] }) {
  if (vorschlaege.length === 0) return null
  return (
    <div className="ml-0 mt-0.5 bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-lg px-3 py-2 text-xs space-y-1">
      <p className="text-blue-600 dark:text-blue-400 font-medium">Möglicher Treffer im Lieferantenstamm:</p>
      {vorschlaege.map(v => (
        <div key={v.id} className="flex justify-between text-slate-700 dark:text-slate-300">
          <span>{v.name}</span>
          <span className="text-slate-400 dark:text-slate-500">{Math.round(v.score * 100)} %</span>
        </div>
      ))}
    </div>
  )
}


// ---------------------------------------------------------------------------
// Postfach-Eingang (Issue #451) – Importliste aus dem Rechnungspostfach
// ---------------------------------------------------------------------------

function PostfachDialog({
  onClose,
  onUebernehmen,
  meldung,
}: {
  onClose: () => void
  onUebernehmen: (eintrag: PostfachEintrag) => void
  // Rückmeldung zur gerade gespeicherten Rechnung (z. B. Mail konnte nicht verschoben werden)
  meldung?: string | null
}) {
  const qc = useQueryClient()
  const { data: eintraege, isLoading } = useQuery({ queryKey: ['postfach-eingang'], queryFn: getPostfachEingang })
  const [abrufErgebnis, setAbrufErgebnis] = useState<PostfachAbrufErgebnis | null>(null)
  const [fehlerText, setFehlerText] = useState<string | null>(meldung ?? null)
  const [verwerfenId, setVerwerfenId] = useState<number | null>(null)
  const [ladeId, setLadeId] = useState<number | null>(null)

  const abrufMut = useMutation({
    mutationFn: postfachAbrufen,
    onSuccess: (r) => { setAbrufErgebnis(r); setFehlerText(null); qc.invalidateQueries({ queryKey: ['postfach-eingang'] }) },
    onError: (e: Error) => { setFehlerText(e.message); setAbrufErgebnis(null) },
  })
  const verwerfenMut = useMutation({
    mutationFn: (id: number) => postfachVerwerfen(id),
    onSuccess: (r) => {
      setVerwerfenId(null)
      if (r.hinweis) setFehlerText(r.hinweis)
      qc.invalidateQueries({ queryKey: ['postfach-eingang'] })
    },
    onError: (e: Error) => setFehlerText(e.message),
  })

  async function ansehen(e: PostfachEintrag) {
    const base = import.meta.env.DEV
      ? `${window.location.protocol}//${window.location.host}/api`
      : await getApiBase()
    await openUrl(`${base}${postfachDateiPfad(e.id)}`)
  }

  // Issue #598: XRechnung-Anhang lesbar statt als Rohtext
  async function lesbarAnsehen(e: PostfachEintrag) {
    const base = import.meta.env.DEV
      ? `${window.location.protocol}//${window.location.host}/api`
      : await getApiBase()
    await openUrl(`${base}/postfach/eingang/${e.id}/ansicht`)
  }

  async function uebernehmen(e: PostfachEintrag) {
    setLadeId(e.id)
    try { onUebernehmen(e) } finally { setLadeId(null) }
  }

  return (
    <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4">
      <div className="bg-white dark:bg-slate-800 rounded-2xl shadow-2xl w-full max-w-3xl max-h-[85vh] flex flex-col">
        <div className="px-6 py-4 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between gap-3">
          <h3 className="font-semibold text-slate-800 dark:text-slate-100">📬 Rechnungspostfach</h3>
          <div className="flex items-center gap-2">
            <button type="button" onClick={() => abrufMut.mutate()} disabled={abrufMut.isPending}
              className="px-4 py-1.5 text-sm font-medium bg-blue-600 hover:bg-blue-700 text-white rounded-lg disabled:opacity-50">
              {abrufMut.isPending ? 'Rufe ab…' : 'Postfach abrufen'}
            </button>
            <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 text-xl leading-none px-1">×</button>
          </div>
        </div>

        <div className="px-6 py-4 space-y-3 overflow-y-auto">
          {fehlerText && (
            <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg px-3 py-2 text-sm text-red-700 dark:text-red-300">{fehlerText}</div>
          )}
          {abrufErgebnis && (
            <div className="bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-lg px-3 py-2 text-sm text-slate-600 dark:text-slate-300 space-y-1">
              <p>
                {abrufErgebnis.mails_geprueft === 0
                  ? 'Keine neuen Mails seit dem letzten Abruf.'
                  : <>{abrufErgebnis.mails_geprueft} neue Mail{abrufErgebnis.mails_geprueft === 1 ? '' : 's'} geprüft ·{' '}
                      <strong>{abrufErgebnis.neu} neue Rechnung{abrufErgebnis.neu === 1 ? '' : 'en'}</strong>
                      {abrufErgebnis.dubletten > 0 && <> · {abrufErgebnis.dubletten} bereits bekannt</>}</>}
              </p>
              {abrufErgebnis.weitere_mails && <p className="text-amber-700 dark:text-amber-300">Es liegen noch weitere Mails im Ordner – bitte erneut abrufen.</p>}
              {abrufErgebnis.uebersprungen.map((h, i) => <p key={i} className="text-amber-700 dark:text-amber-300">⚠ {h}</p>)}
            </div>
          )}

          {isLoading ? (
            <p className="text-sm text-slate-400">Lade…</p>
          ) : !eintraege?.length ? (
            <p className="text-sm text-slate-500 dark:text-slate-400 py-6 text-center">
              Keine offenen Rechnungen aus dem Postfach.{!abrufErgebnis && ' Mit „Postfach abrufen" neue Mails holen.'}
            </p>
          ) : (
            <ul className="divide-y divide-slate-100 dark:divide-slate-700">
              {eintraege.map((e) => (
                <li key={e.id} className="py-3 flex items-start justify-between gap-4">
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-slate-800 dark:text-slate-100 truncate">{e.betreff || '(ohne Betreff)'}</p>
                    <p className="text-xs text-slate-500 dark:text-slate-400 truncate">
                      {e.absender}{e.mail_datum && <> · {new Date(e.mail_datum).toLocaleDateString('de-DE')}</>}
                    </p>
                    <p className="text-xs text-slate-400 dark:text-slate-500 truncate">
                      {e.mime_type === 'application/xml' ? '🧾' : '📄'} {e.original_name} · {(e.dateigroesse / 1024).toFixed(0)} KB
                    </p>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    {verwerfenId === e.id ? (
                      <>
                        <span className="text-xs text-slate-500 dark:text-slate-400">Wirklich verwerfen?</span>
                        <button onClick={() => verwerfenMut.mutate(e.id)} disabled={verwerfenMut.isPending}
                          className="px-2.5 py-1 text-xs bg-red-600 hover:bg-red-700 text-white rounded-lg disabled:opacity-50">Ja</button>
                        <button onClick={() => setVerwerfenId(null)}
                          className="px-2.5 py-1 text-xs border border-slate-300 dark:border-slate-600 rounded-lg text-slate-600 dark:text-slate-300">Nein</button>
                      </>
                    ) : (
                      <>
                        {istXmlDatei(e.mime_type, e.original_name) && (
                          <button onClick={() => lesbarAnsehen(e)} title="E-Rechnung lesbar anzeigen"
                            className="px-2.5 py-1 text-xs border border-slate-300 dark:border-slate-600 rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700">Lesbar</button>
                        )}
                        <button onClick={() => ansehen(e)}
                          className="px-2.5 py-1 text-xs border border-slate-300 dark:border-slate-600 rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700">{istXmlDatei(e.mime_type, e.original_name) ? 'XML' : 'Ansehen'}</button>
                        <button onClick={() => setVerwerfenId(e.id)}
                          className="px-2.5 py-1 text-xs border border-slate-300 dark:border-slate-600 rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700">Verwerfen</button>
                        <button onClick={() => uebernehmen(e)} disabled={ladeId === e.id}
                          className="px-3 py-1 text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white rounded-lg disabled:opacity-50">Übernehmen</button>
                      </>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
          <p className="text-xs text-slate-400 dark:text-slate-500">
            „Übernehmen" öffnet den gewohnten Import mit dieser Datei – du prüfst die erkannten Daten und speicherst wie
            beim Einzelimport, die Datei wird als Beleg angehängt. Danach wandert die Mail im Postfach in den Ordner
            „RechnungsFee/verarbeitet“ und dieses Fenster öffnet sich für die nächste Rechnung wieder.
            „Verwerfen" ist für Anhänge, die keine Rechnung sind (z. B. AGB) – die Mail bleibt im Posteingang, wird aber
            nicht erneut angeboten. Ist der Ordner „RechnungsFee/verarbeitet“ in deinem Mailprogramm nicht zu sehen,
            hilft meist ein Neustart des Mailprogramms.
          </p>
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Import-Dialog (Stufe 2 – ZUGFeRD/XRechnung)
// ---------------------------------------------------------------------------

function ImportDialog({
  onClose,
  onWeiter,
  onGutschrift,
  startDatei,
}: {
  onClose: () => void
  onWeiter: (ergebnis: AnalyseErgebnis, datei: File) => void
  // Issue #658: Gutschrift-Entwurf ist angelegt, Datei noch nicht angehängt
  onGutschrift: (gutschrift: Rechnung, datei: File) => void
  // Issue #451: Datei aus dem Postfach-Eingang - startet sofort die Analyse wie nach einem Upload
  startDatei?: File | null
}) {
  const [schritt, setSchritt] = useState<'upload' | 'ergebnis'>('upload')
  const [ergebnis, setErgebnis] = useState<AnalyseErgebnis | null>(null)
  const [ladeFehler, setLadeFehler] = useState<string | null>(null)
  const [laedt, setLaedt] = useState(false)
  const [datei, setDatei] = useState<File | null>(null)
  const [zielId, setZielId] = useState<number | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const ziele = ergebnis?.gutschrift_ziele ?? []
  const ziel = ziele.find((z) => z.id === zielId)

  async function handleGutschrift() {
    if (!datei || !ziel) return
    setLaedt(true)
    setLadeFehler(null)
    try {
      onGutschrift(await gutschriftImportieren(ziel.id, datei), datei)
    } catch (e) {
      setLadeFehler((e as Error).message)
      setLaedt(false)
    }
  }

  useEffect(() => {
    if (startDatei) handleDatei(startDatei)
  }, [startDatei])

  async function handleDatei(original: File) {
    setLaedt(true)
    setLadeFehler(null)
    try {
      const f = await dateiInSpeicher(original)
      setDatei(f)
      const res = await analysiereRechnung(f)
      setErgebnis(res)
      const erstes = res.gutschrift_ziele?.[0]
      setZielId(erstes?.treffer ? erstes.id : null)
      setSchritt('ergebnis')
    } catch (e) {
      setLadeFehler(e instanceof Error ? e.message : String(e))
    } finally {
      setLaedt(false)
    }
  }

  function handleDrop(e: React.DragEvent) {
    e.preventDefault()
    const f = e.dataTransfer.files[0]
    if (f) handleDatei(f)
  }

  // Desktop-App: Tauri fängt Drops nativ ab (unter Windows kommt kein HTML5-Drop an) und liefert
  // nur Pfade. Tauri liest die Datei, danach derselbe Weg wie bei einer ausgewählten Datei
  // (Security-Audit F5: das Backend nimmt keine Pfade an).
  useEffect(() => {
    if (!isTauri() || schritt !== 'upload') return
    let unlisten: (() => void) | undefined
    listen<{ paths: string[] } | string[]>('tauri://drag-drop', async (event) => {
      const payload = event.payload
      const paths = Array.isArray(payload) ? payload : (payload?.paths ?? [])
      const erlaubte = paths.filter((p: string) => /\.(pdf|xml)$/i.test(p))
      if (erlaubte.length === 0) return
      setLadeFehler(null)
      try {
        await handleDatei(await leseGedroppteDatei(erlaubte[0]))
      } catch (e: unknown) {
        setLadeFehler((e as Error).message)
      }
    }).then((fn) => { unlisten = fn })
    return () => { unlisten?.() }
  }, [schritt])

  // Issue #598: strukturierte E-Rechnung lesbar anzeigen
  async function handleLesbarOeffnen() {
    if (!ergebnis?.temp_url) return
    const base = import.meta.env.DEV
      ? `${window.location.protocol}//${window.location.host}/api`
      : await getApiBase()
    await openUrl(`${base}${ergebnis.temp_url}/ansicht`)
  }

  // Issue #608: Kontrollfenster neben dem Rechnungsformular - XML lesbar, bleibt vor dem Hauptfenster
  async function handleKontrollfensterOeffnen() {
    if (!ergebnis?.temp_url) return
    // HTTP-Endpunkt statt file://-Pfad – funktioniert plattformübergreifend (auch WSL).
    const base = import.meta.env.DEV
      ? `${window.location.protocol}//${window.location.host}/api`
      : await getApiBase()
    const lesbar = !!datei && istXmlDatei(datei.type, datei.name)
    const url = `${base}${ergebnis.temp_url}${lesbar ? '/ansicht' : ''}`
    if (isTauri()) await openInPdfWindow(url, lesbar ? 'E-Rechnung (lesbar)' : 'Original', true)
    else await openUrl(url)
  }

  const formatLabel: Record<string, string> = {
    zugferd: 'ZUGFeRD',
    xrechnung: 'XRechnung',
    pdf: 'PDF (kein XML)',
    unbekannt: 'Unbekannt',
    xml: 'XML',
  }

  const felder = ergebnis?.felder

  return (
    <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4">
      <div className="bg-white dark:bg-slate-800 rounded-2xl shadow-2xl w-full max-w-lg">
        <div className="px-6 py-4 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between">
          <h3 className="font-semibold text-slate-800 dark:text-slate-100">Rechnung importieren</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-600 dark:text-slate-500 dark:hover:text-slate-300 text-xl">×</button>
        </div>

        <div className="p-6">
          {schritt === 'upload' && (
            <>
              <div
                onDrop={handleDrop}
                onDragOver={(e) => e.preventDefault()}
                onClick={() => inputRef.current?.click()}
                className="border-2 border-dashed border-slate-300 dark:border-slate-600 rounded-xl p-10 flex flex-col items-center justify-center gap-3 cursor-pointer hover:border-blue-400 hover:bg-blue-50 dark:hover:bg-blue-950/30 transition-colors"
              >
                <span className="text-4xl">{laedt ? '⏳' : '📄'}</span>
                <p className="text-sm font-medium text-slate-700 dark:text-slate-200">
                  {laedt ? 'Analysiere…' : 'PDF oder XML hier ablegen'}
                </p>
                <p className="text-xs text-slate-400 dark:text-slate-500">oder klicken zum Auswählen</p>
                <p className="text-xs text-slate-400 dark:text-slate-500">ZUGFeRD · XRechnung · normales PDF</p>
                <input
                  ref={inputRef}
                  type="file"
                  accept=".pdf,.xml"
                  className="hidden"
                  onChange={(e) => { const f = e.target.files?.[0]; if (f) handleDatei(f) }}
                />
              </div>
              {ladeFehler && (
                <p className="mt-3 text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg px-3 py-2">
                  {ladeFehler}
                </p>
              )}
            </>
          )}

          {schritt === 'ergebnis' && ergebnis && (
            <div className="space-y-4">

              {/* Format-Badge */}
              <div className="flex items-center gap-2">
                <span className={`text-xs font-semibold px-2.5 py-1 rounded-full border ${
                  ergebnis.format === 'zugferd' || ergebnis.format === 'xrechnung'
                    ? 'bg-green-50 text-green-700 border-green-200 dark:bg-green-950 dark:text-green-300 dark:border-green-800'
                    : 'bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-700 dark:text-slate-300 dark:border-slate-600'
                }`}>
                  {formatLabel[ergebnis.format] ?? ergebnis.format}
                </span>
                <span className="text-sm text-slate-500 dark:text-slate-400">
                  {ergebnis.format === 'zugferd' || ergebnis.format === 'xrechnung'
                    ? 'Strukturierte Daten erkannt'
                    : felder && Object.keys(felder).some(k => k !== 'konfidenz' && felder[k as keyof typeof felder])
                      ? 'Felder aus PDF-Text extrahiert – bitte prüfen'
                      : 'Keine Daten erkannt – bitte manuell ausfüllen'}
                </span>
                {(ergebnis.format === 'zugferd' || ergebnis.format === 'xrechnung') && ergebnis.temp_url && (
                  <button type="button" onClick={handleLesbarOeffnen}
                    className="ml-auto text-xs text-blue-600 dark:text-blue-400 hover:underline">
                    🧾 Lesbar anzeigen
                  </button>
                )}
              </div>

              {/* Warnungen */}
              {ergebnis.warnungen.some(w => w === 'TESSERACT_FEHLT') && (
                <OcrInstallHinweis />
              )}
              {ergebnis.warnungen.filter(w => w !== 'TESSERACT_FEHLT').length > 0 && (
                <div className="bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-4 py-3 space-y-1">
                  {ergebnis.warnungen.filter(w => w !== 'TESSERACT_FEHLT').map((w, i) => (
                    <p key={i} className="text-xs text-amber-700 dark:text-amber-300">⚠️ {w}</p>
                  ))}
                </div>
              )}

              {/* Erkannte Felder */}
              {felder && Object.keys(felder).some(k => k !== 'konfidenz' && felder[k as keyof typeof felder]) && (
                <div className="bg-slate-50 dark:bg-slate-900 rounded-xl p-4 space-y-2 text-sm">
                  {felder.lieferant_name && (
                    <div className="space-y-1">
                      <div className="flex justify-between items-center">
                        <span className="text-slate-500 dark:text-slate-400">Lieferant</span>
                        <div className="flex items-center gap-1.5">
                          <KonfidenzDot level={felder.konfidenz?.lieferant_name} />
                          <span className="font-medium dark:text-slate-200">{felder.lieferant_name}</span>
                        </div>
                      </div>
                      {ergebnis?.lieferant_vorschlaege && ergebnis.lieferant_vorschlaege.length > 0 && (
                        <LieferantVorschlagBox vorschlaege={ergebnis.lieferant_vorschlaege} />
                      )}
                    </div>
                  )}
                  {felder.externe_belegnr && (
                    <div className="flex justify-between items-center">
                      <span className="text-slate-500 dark:text-slate-400">Rechnungsnr.</span>
                      <div className="flex items-center gap-1.5">
                        <KonfidenzDot level={felder.konfidenz?.externe_belegnr} />
                        <span className="font-medium dark:text-slate-200">{felder.externe_belegnr}</span>
                      </div>
                    </div>
                  )}
                  {felder.datum && (
                    <div className="flex justify-between items-center">
                      <span className="text-slate-500 dark:text-slate-400">Datum</span>
                      <div className="flex items-center gap-1.5">
                        <KonfidenzDot level={felder.konfidenz?.datum} />
                        <span className="font-medium dark:text-slate-200">{formatDatum(felder.datum)}</span>
                      </div>
                    </div>
                  )}
                  {felder.faellig_am && (
                    <div className="flex justify-between items-center">
                      <span className="text-slate-500 dark:text-slate-400">Fällig bis</span>
                      <div className="flex items-center gap-1.5">
                        <KonfidenzDot level={felder.konfidenz?.faellig_am} />
                        <span className="font-medium dark:text-slate-200">{formatDatum(felder.faellig_am)}</span>
                      </div>
                    </div>
                  )}
                  {felder.gesamt_brutto && (
                    <div className="flex justify-between items-center border-t border-slate-200 dark:border-slate-700 pt-2 mt-2 font-semibold">
                      <span className="text-slate-600 dark:text-slate-300" title="mit MwSt">Brutto</span>
                      <div className="flex items-center gap-1.5">
                        <KonfidenzDot level={felder.konfidenz?.gesamt_brutto} />
                        <span className="dark:text-slate-100">{formatEuro(felder.gesamt_brutto)}</span>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {ergebnis.positionen.length > 0 && (
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {ergebnis.positionen.length} Position{ergebnis.positionen.length !== 1 ? 'en' : ''} erkannt
                </p>
              )}

              {/* Issue #658: Gutschrift einer Eingangsrechnung zuordnen */}
              {ziele.length > 0 && (
                <div className="space-y-1">
                  <label htmlFor="gutschrift-ziel" className="block text-xs font-medium text-slate-600 dark:text-slate-300">
                    Gutschrift zu Eingangsrechnung
                  </label>
                  <select
                    id="gutschrift-ziel"
                    value={zielId ?? ''}
                    onChange={(e) => setZielId(e.target.value ? Number(e.target.value) : null)}
                    className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-slate-800 dark:text-slate-100"
                  >
                    <option value="">Bitte wählen</option>
                    {ziele.map((z) => (
                      <option key={z.id} value={z.id}>
                        {z.nummer} vom {formatDatum(z.datum)}, {formatEuro(z.brutto)}
                      </option>
                    ))}
                  </select>
                  {ziel && Math.abs(parseFloat(felder?.gesamt_brutto ?? '0')) > parseFloat(ziel.restbetrag) + 0.01 && (
                    <p className="text-xs text-amber-700 dark:text-amber-300">
                      ⚠️ Die Gutschrift ist höher als der Betrag, der zu dieser Rechnung noch gutgeschrieben werden kann ({formatEuro(ziel.restbetrag)}).
                    </p>
                  )}
                </div>
              )}
              {ladeFehler && (
                <p role="alert" className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg px-3 py-2">
                  {ladeFehler}
                </p>
              )}

              <div className="flex gap-3 pt-2">
                <button
                  onClick={() => { setSchritt('upload'); setErgebnis(null); setDatei(null); setLadeFehler(null) }}
                  className="flex-1 px-4 py-2 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700 dark:text-slate-300"
                >
                  Andere Datei
                </button>
                {/* Gutschrift (Art 381): nicht als zu zahlende Rechnung übernehmen, der Hinweis
                    steht in den Warnungen */}
                {!ergebnis.ist_gutschrift && <button
                  onClick={() => {
                    // öffnet das Original zur Kontrolle neben dem Formular – kein-op ohne temp_url.
                    // Issue #608: eine XML-E-Rechnung lesbar statt als XML-Code, und das Fenster
                    // bleibt vor RechnungsFee, während im Formular getippt wird
                    void handleKontrollfensterOeffnen()
                    if (datei) onWeiter(ergebnis, datei)
                  }}
                  className="flex-1 px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700"
                >
                  Rechnung erstellen →
                </button>}
                {ziele.length > 0 && <button
                  onClick={() => void handleGutschrift()}
                  disabled={!ziel || laedt}
                  className="flex-1 px-4 py-2 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50"
                >
                  {laedt ? '…' : 'Gutschrift erstellen →'}
                </button>}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}


// ---------------------------------------------------------------------------
// Haupt-Seite
// ---------------------------------------------------------------------------

type FilterModus = 'monat' | 'datum' | 'zeitraum' | 'jahr' | 'alle'

export function RechnungenPage({ modus = 'rechnungen' }: { modus?: 'rechnungen' | 'lieferscheine' | 'abschlag' } = {}) {
  const qc = useQueryClient()
  const { einstellungen } = useAnsicht()
  const manuell = einstellungen.splitter === 'manuell'
  const [splitterBreite, startSplitterDrag] = useSplitterBreite('rechnungen', 33)
  const detailBreite = useDetailBreite('rechnungen')
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const [typ, setTyp] = useState<'eingang' | 'ausgang'>('ausgang')
  const istLieferscheinSeite = modus === 'lieferscheine'
  const lieferscheinModus = istLieferscheinSeite
  const istAbschlagSeite = modus === 'abschlag'
  const [zahlungsstatus, setZahlungsstatus] = useState<string[]>([])
  const [ketteFilterId, setKetteFilterId] = useState<number | null>(null)
  const [lsAbrechnungFilter, setLsAbrechnungFilter] = useState<'' | 'offen' | 'entwurf' | 'abgerechnet'>('')
  const [suche, setSuche] = useState('')
  const store = istLieferscheinSeite ? lieferscheinFilter : istAbschlagSeite ? abschlagFilter : rechnungenFilter
  const [filterModus, _setFilterModus] = useState<FilterModus>(() => store.modus as FilterModus)
  const setFilterModus = (m: FilterModus) => { store.modus = m; _setFilterModus(m) }
  const [monat, _setMonat] = useState<string>(() => store.monat)
  const setMonat = (m: string) => { store.monat = m; _setMonat(m) }
  const [datum, _setDatum] = useState<string>(() => store.datum)
  const setDatum = (d: string) => { store.datum = d; _setDatum(d) }
  const [datumVon, _setDatumVon] = useState<string>(() => store.datumVon)
  const setDatumVon = (d: string) => { store.datumVon = d; _setDatumVon(d) }
  const [datumBis, _setDatumBis] = useState<string>(() => store.datumBis)
  const setDatumBis = (d: string) => { store.datumBis = d; _setDatumBis(d) }
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [pendingEditRechnung, setPendingEditRechnung] = useState<Rechnung | null>(null)
  const [detailVersion, setDetailVersion] = useState(0)

  // ?open=ID oder ?id=ID: direkt zu einem Dokument springen
  useEffect(() => {
    const neuAusKunde = searchParams.get('neue_aus_kunde')
    if (neuAusKunde) {
      setVorKundeId(neuAusKunde)
      setTyp('ausgang')
      setFormModus('neu')
      setSearchParams({}, { replace: true })
      return
    }
    const openId = searchParams.get('open') ?? searchParams.get('id')
    if (openId) {
      const id = parseInt(openId, 10)
      if (!isNaN(id)) {
        getRechnung(id)
          .then((r) => {
            setTyp(r.typ)
            setFilterModus('alle')
            setSelectedId(r.id)
            setPendingEditRechnung(r)
            setSuche(r.rechnungsnummer ?? '')
            setSearchParams({}, { replace: true })
          })
          .catch(() => setSearchParams({}, { replace: true }))
        return
      }
    }
    // ?typ=eingang|ausgang: direkt zum Typ springen (z.B. per Tastaturkürzel)
    const typParam = searchParams.get('typ')
    if (typParam === 'eingang' || typParam === 'ausgang') {
      setTyp(typParam)
      // ?postfach=1: Rechnungspostfach direkt öffnen (Dashboard, Issue #592)
      if (typParam === 'eingang' && searchParams.get('postfach') === '1') setZeigPostfach(true)
      // ?vorlage=ID: Eingangsrechnung aus Buchungsvorlage vorausfüllen (Warte-auf-Beleg)
      const vorlageParam = searchParams.get('vorlage')
      if (typParam === 'eingang' && vorlageParam) {
        const vorlageId = parseInt(vorlageParam, 10)
        if (!isNaN(vorlageId)) {
          setActiveVorlageId(vorlageId)
          // OCR-Daten aus BuchungsvorlagenPage (Upload-Schritt) nutzen wenn vorhanden
          const ocrKey = `vorlage_ocr_${vorlageId}`
          const stored = sessionStorage.getItem(ocrKey)
          if (stored) {
            sessionStorage.removeItem(ocrKey)
            try {
              const ocrData: AnalyseErgebnis = JSON.parse(stored)
              setImportPrefill(ocrData)
              setImportKey(k => k + 1)
              setFormModus('neu')
            } catch {
              setFormModus('neu')
            }
          } else {
            // Fallback: Vorlage-Daten manuell vorausfüllen (kein PDF hochgeladen)
            getBuchungsvorlage(vorlageId).then(v => {
              const ustSatz = parseFloat(v.ust_satz)
              const betrag = parseFloat(v.betrag)
              const netto = v.ist_brutto && ustSatz > 0
                ? (betrag / (1 + ustSatz / 100)).toFixed(2).replace('.', ',')
                : betrag.toFixed(2).replace('.', ',')
              const prefill: AnalyseErgebnis = {
                format: 'vorlage',
                felder: {},
                positionen: [{
                  beschreibung: v.bezeichnung,
                  menge: '1',
                  einheit: 'Monat',
                  netto,
                  ust_satz: String(ustSatz),
                }],
                warnungen: [],
                positionen_modus: 'netto',
                lieferant_vorschlaege: v.lieferant_id
                  ? [{ id: v.lieferant_id, name: v.lieferant_name ?? '', score: 1 }]
                  : [],
              }
              setImportPrefill(prefill)
              setImportKey(k => k + 1)
              setFormModus('neu')
            }).catch(() => setFormModus('neu'))
          }
        }
      }
      setSearchParams({}, { replace: true })
      return
    }
    // ?filterRechnungId=ID: Lieferscheine einer bestimmten Rechnung anzeigen
    const filterRId = searchParams.get('filterRechnungId')
    if (filterRId) {
      const id = parseInt(filterRId, 10)
      if (!isNaN(id)) {
        setLsFilterRechnungId(id)
        setLsFilterLabel(`Rechnung #${id}`)
        setSearchParams({}, { replace: true })
      }
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  const [formModus, setFormModus] = useState<'neu' | 'bearbeiten' | null>(null)
  const [vorKundeId, setVorKundeId] = useState<string | undefined>()
  const [fehler, setFehler] = useState<string | null>(null)
  const [sortFaellig, setSortFaellig] = useState<'asc' | 'desc' | null>(null)
  // Issue #596: nur Dokumente, die noch nicht gedruckt oder versendet wurden
  const [nurUnversendet, setNurUnversendet] = useState(false)
  const listContainerRef = useRef<HTMLDivElement>(null)
  const [zeigImport, setZeigImport] = useState(false)
  const [importPrefill, setImportPrefill] = useState<AnalyseErgebnis | null>(null)
  const [importDatei, setImportDatei] = useState<File | null>(null)
  const [importKey, setImportKey] = useState(0)
  // Issue #451: Import aus dem Postfach-Eingang - Startdatei für den Import-Dialog und Eintrag,
  // der nach dem Speichern als übernommen markiert wird
  const [zeigPostfach, setZeigPostfach] = useState(false)
  const [zeigHelloCash, setZeigHelloCash] = useState(false)  // Issue #647: geparkte Belege
  const [postfachMeldung, setPostfachMeldung] = useState<string | null>(null)
  const [importStartDatei, setImportStartDatei] = useState<File | null>(null)
  const [importPostfachId, setImportPostfachId] = useState<number | null>(null)
  const [activeVorlageId, setActiveVorlageId] = useState<number | null>(null)
  const [selectedLsIds, setSelectedLsIds] = useState<Set<number>>(new Set())
  const [zeigSammelrechnung, setZeigSammelrechnung] = useState(false)
  const [srDatum, setSrDatum] = useState(heuteIso())
  const [srLeistungVon, setSrLeistungVon] = useState('')
  const [srLeistungBis, setSrLeistungBis] = useState('')
  const [lsFilterRechnungId, setLsFilterRechnungId] = useState<number | null>(null)
  const [lsFilterLabel, setLsFilterLabel] = useState<string>('')
  const [exportLaedt, setExportLaedt] = useState(false)

  const aktivesJahr = new Date().getFullYear()
  const filterParams =
    filterModus === 'monat'
      ? { monat }
      : filterModus === 'datum'
        ? { datum_von: datum, datum_bis: datum }
        : filterModus === 'zeitraum'
          ? { datum_von: datumVon, datum_bis: datumBis }
          : filterModus === 'alle'
            ? {}  // kein Datumsfilter – alle Rechnungen
            : { datum_von: `${aktivesJahr}-01-01`, datum_bis: `${aktivesJahr}-12-31` }

  async function handleRechnungenExport(format: 'pdf' | 'csv') {
    setExportLaedt(true)
    try {
      const url = await getRechnungenExportUrl({
        typ, zahlungsstatus: zahlungsstatus.length ? zahlungsstatus : undefined, ...filterParams, format,
      })
      await openUrl(url)
    } finally {
      setExportLaedt(false)
    }
  }

  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen })
  const lieferscheinAktiv = !!unternehmen?.lieferschein_aktiv
  const postfachAktiv = !!unternehmen?.postfach_aktiv
  const { data: postfachEintraege } = useQuery({
    queryKey: ['postfach-eingang'],
    queryFn: getPostfachEingang,
    enabled: postfachAktiv,
  })
  const postfachOffen = postfachEintraege?.length ?? 0

  const { data: mahnwesenEinst } = useQuery({
    queryKey: ['mahnwesen-einstellungen'],
    queryFn: getMahnwesenEinstellungen,
    staleTime: 1000 * 60 * 5,
  })
  const mahnstufeBezeichnung = (stufe: number): string =>
    mahnwesenEinst?.mahnstufen.find((s) => s.stufe === stufe)?.bezeichnung ?? `Mahnstufe ${stufe}`

  const { data: rechnungen, isLoading } = useQuery({
    queryKey: ['rechnungen', typ, zahlungsstatus, filterModus, monat, datum, datumVon, datumBis, lieferscheinModus, istAbschlagSeite, ketteFilterId],
    queryFn: () => ketteFilterId !== null
      // Ersatzrechnungs-Kette anzeigen: ignoriert alle anderen Filter bewusst, damit die
      // Kette auch bei abweichendem Zeitraum/Status vollstaendig sichtbar ist.
      ? getRechnungen({ kette_von_id: ketteFilterId })
      : lieferscheinModus
        ? getLieferscheine()
        : istAbschlagSeite
          ? getRechnungen({ typ: 'ausgang', dokument_typ: 'Abschlagsrechnung', zahlungsstatus: zahlungsstatus.length ? zahlungsstatus : undefined, ...filterParams })
          : getRechnungen({ typ, zahlungsstatus: zahlungsstatus.length ? zahlungsstatus : undefined, ...filterParams }),
  })

  const _fromQuery = rechnungen?.find((r) => r.id === selectedId) ?? null
  const _fromPending = (pendingEditRechnung?.id === selectedId ? pendingEditRechnung : null)
  // Query-Version bevorzugen wenn bezahlt_betrag höher (Zahlung wurde gebucht)
  const selectedRechnung = (() => {
    if (!_fromQuery && !_fromPending) return null
    if (!_fromQuery) return _fromPending
    if (!_fromPending) return _fromQuery
    const qBez = parseFloat(_fromQuery.bezahlt_betrag ?? '0')
    const pBez = parseFloat(_fromPending.bezahlt_betrag ?? '0')
    return qBez >= pBez ? _fromQuery : _fromPending
  })()

  const createMutation = useMutation({
    mutationFn: createRechnung,
    onSuccess: async (r) => {
      if (importDatei) {
        // Issue #610: Fehler nicht verschlucken - sonst fehlt das Original unbemerkt
        try { await uploadBeleg(r.id, importDatei) } catch (e) {
          window.alert(`Die Rechnung ist gespeichert, die importierte Datei konnte aber nicht als Beleg angehängt werden: ${(e as Error).message}\n\nDu kannst sie in der Detailansicht unter „Beleg“ nachträglich anhängen, solange die Rechnung ein Entwurf ist.`)
        }
        setImportDatei(null)
      }
      if (importPostfachId) {
        // Eintrag erledigt + Mail verschieben, danach direkt mit der nächsten Rechnung weiter
        let hinweis: string | null = null
        try {
          hinweis = (await postfachUebernommen(importPostfachId, r.id)).hinweis ?? null
        } catch (e) {
          hinweis = `Die Rechnung ist gespeichert, der Postfach-Eintrag konnte aber nicht abgeschlossen werden: ${(e as Error).message}`
        }
        setImportPostfachId(null)
        await qc.invalidateQueries({ queryKey: ['postfach-eingang'] })
        const nochOffen = (await getPostfachEingang().catch(() => [])).length
        if (nochOffen > 0 || hinweis) {
          setPostfachMeldung(hinweis)
          setZeigPostfach(true)
        }
      }
      if (activeVorlageId) {
        try { await erledigtVorlage(activeVorlageId) } catch { /* Vorlage bleibt fällig, die Rechnung ist trotzdem gespeichert */ }
        setActiveVorlageId(null)
        qc.invalidateQueries({ queryKey: ['buchungsvorlagen'] })
      }
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      setFormModus(null)
      setSelectedId(r.id)
      setFehler(null)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, data }: { id: number; data: RechnungUpdate }) => updateRechnung(id, data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      setFormModus(null)
      setFehler(null)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const deleteMutation = useMutation({
    mutationFn: deleteRechnung,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      qc.invalidateQueries({ queryKey: ['auftraege'] })
      setSelectedId(null)
      setFehler(null)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const lieferscheinAusRechnungMutation = useMutation({
    mutationFn: lieferscheinAusRechnung,
    onSuccess: (ls) => {
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      // Auf Lieferscheine-Seite navigieren statt Modus intern wechseln
      navigate(`/lieferscheine?id=${ls.id}`)
    },
    onError: (e: Error) => alert((e as Error).message),
  })

  const rechnungAusLsMutation = useMutation({
    mutationFn: rechnungAusLieferschein,
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      setSelectedLsIds(new Set())
      setZeigSammelrechnung(false)
      setFehler(null)
      // Auf Rechnungen-Seite navigieren statt Modus intern wechseln
      navigate(`/rechnungen?id=${r.id}`)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const sammelrechnungMutation = useMutation({
    mutationFn: sammelrechnungErstellen,
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ['rechnungen'] })
      setZeigSammelrechnung(false)
      setSelectedLsIds(new Set())
      // Auf Rechnungen-Seite navigieren
      navigate(`/rechnungen?id=${r.id}`)
      setFehler(null)
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const alleRechnungen = rechnungen ?? []
  const liste = suche.trim()
    ? alleRechnungen.filter(r => {
        const q = suche.trim().toLowerCase()
        return (
          (r.rechnungsnummer ?? '').toLowerCase().includes(q) ||
          (r.kunde_name ?? '').toLowerCase().includes(q) ||
          (r.lieferant_name ?? '').toLowerCase().includes(q) ||
          (r.externe_belegnr ?? '').toLowerCase().includes(q) ||
          (r.lieferschein_zu_rechnung_nr ?? '').toLowerCase().includes(q)
        )
      })
    : alleRechnungen

  const listeGefiltert = (() => {
    let result = lsFilterRechnungId != null && lieferscheinModus
      ? liste.filter(r => r.lieferschein_zu_rechnung_id === lsFilterRechnungId)
      : liste
    if (nurUnversendet) {
      result = result.filter(r => r.typ === 'ausgang' && !r.ist_entwurf && !r.storniert && !r.letzter_versand)
    }
    if (lieferscheinModus && lsAbrechnungFilter) {
      result = result.filter(r => {
        if (lsAbrechnungFilter === 'offen') return !r.lieferschein_zu_rechnung_id
        if (lsAbrechnungFilter === 'entwurf') return r.lieferschein_zu_rechnung_id != null && !!r.lieferschein_rechnung_ist_entwurf
        if (lsAbrechnungFilter === 'abgerechnet') return r.lieferschein_zu_rechnung_id != null && !r.lieferschein_rechnung_ist_entwurf
        return true
      })
    }
    return result
  })()

  const listeSortiert = sortFaellig
    ? [...listeGefiltert].sort((a, b) => {
        const fa = a.faellig_am ?? ''
        const fb = b.faellig_am ?? ''
        return sortFaellig === 'asc' ? fa.localeCompare(fb) : fb.localeCompare(fa)
      })
    : listeGefiltert

  // Keyboard-Navigation: globaler Listener damit der Focus-Zustand
  // des Detail-Panels oder anderer Elemente nicht stört.
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
      // Nicht aktiv wenn der Nutzer in ein Feld tippt oder ein Formular offen ist
      const tag = (e.target as HTMLElement)?.tagName?.toLowerCase()
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return
      if (formModus) return
      if (!listeSortiert.length) return
      e.preventDefault()
      const idx = selectedId != null ? listeSortiert.findIndex(r => r.id === selectedId) : -1
      const nextIdx = e.key === 'ArrowDown'
        ? Math.min(idx + 1, listeSortiert.length - 1)
        : Math.max(idx - 1, 0)
      const next = listeSortiert[nextIdx]
      if (!next) return
      setSelectedId(next.id)
      // Fokus auf den Listen-Container (outline-none) damit kein Browser-Fokus-Ring
      // auf dem Detail-Panel oder zuletzt geklickten Element sichtbar bleibt
      listContainerRef.current?.focus({ preventScroll: true })
      requestAnimationFrame(() => {
        const row = listContainerRef.current?.querySelector(`[data-rechnung-id="${next.id}"]`)
        row?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
      })
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [listeSortiert, selectedId, formModus])

  // Summen (Entwürfe + Stornierte werden aus dem offenen Saldo ausgeschlossen)
  const gesamt = liste.reduce(
    (acc, r) => ({
      brutto: acc.brutto + (r.ist_entwurf || r.storniert ? 0 : parseFloat(r.brutto_gesamt)),
      // Issue #657: Rest einer verrechneten Abschlagsrechnung steckt in der Schlussrechnung
      offen: acc.offen + (r.ist_entwurf || r.storniert || r.zahlungsstatus === 'uneinbringlich' || r.verrechnet_abgeschlossen
        ? 0
        : Math.max(0, parseFloat(r.brutto_gesamt) - parseFloat(r.bezahlt_betrag))),
    }),
    { brutto: 0, offen: 0 }
  )

  return (
    <div className="flex h-full">
      {zeigHelloCash && (
        <HelloCashGeparktDialog
          onSchliessen={() => setZeigHelloCash(false)}
          onUebernommen={async (erg) => {
            setZeigHelloCash(false)
            const r = await getRechnung(erg.rechnung_id)
            setPendingEditRechnung(r)
            setSelectedId(r.id)
            setFormModus('bearbeiten')
            if (erg.hinweis) window.alert(erg.hinweis)
          }}
        />
      )}
      {zeigPostfach && (
        <PostfachDialog
          meldung={postfachMeldung}
          onClose={() => { setZeigPostfach(false); setPostfachMeldung(null) }}
          onUebernehmen={async (eintrag) => {
            try {
              const datei = await ladePostfachDatei(eintrag)
              setZeigPostfach(false)
              setPostfachMeldung(null)
              setImportPostfachId(eintrag.id)
              setImportStartDatei(datei)
              setZeigImport(true)
            } catch (e) {
              setFehler((e as Error).message)
            }
          }}
        />
      )}
      {zeigImport && (
        <ImportDialog
          startDatei={importStartDatei}
          onClose={() => { setZeigImport(false); setImportStartDatei(null); setImportPostfachId(null) }}
          onWeiter={(ergebnis, datei) => {
            setZeigImport(false)
            setImportStartDatei(null)
            setImportPrefill(ergebnis)
            setImportDatei(datei)
            setTyp('eingang')
            setFormModus('neu')
            setSelectedId(null)
            setImportKey(k => k + 1)
          }}
          onGutschrift={async (gs, datei) => {
            const postfachId = importPostfachId
            setZeigImport(false)
            setImportStartDatei(null)
            setImportPostfachId(null)
            const hinweise: string[] = []
            try { await uploadBeleg(gs.id, datei) } catch (e) {
              hinweise.push(`Die Gutschrift ist angelegt, die Datei konnte aber nicht als Beleg angehängt werden: ${(e as Error).message}`)
            }
            if (postfachId && hinweise.length === 0) {
              try {
                const { hinweis } = await postfachUebernommen(postfachId, gs.id)
                if (hinweis) hinweise.push(hinweis)
              } catch (e) {
                hinweise.push(`Die Gutschrift ist angelegt, der Postfach-Eintrag konnte aber nicht abgeschlossen werden: ${(e as Error).message}`)
              }
              qc.invalidateQueries({ queryKey: ['postfach-eingang'] })
            }
            const aktuell = await getRechnung(gs.id).catch(() => gs)
            qc.invalidateQueries({ queryKey: ['rechnungen'] })
            setTyp('eingang')
            setPendingEditRechnung(aktuell)
            setSelectedId(aktuell.id)
            setFormModus('bearbeiten')
            if (hinweise.length) window.alert(hinweise.join('\n\n'))
          }}
        />
      )}
      {/* Linke Spalte */}
      <div
        className={`${formModus ? (manuell ? 'shrink-0' : 'w-1/3 min-w-[260px] shrink-0') : 'flex-1'} flex flex-col border-e border-slate-200 dark:border-slate-700 min-w-0 min-h-0 transition-all`}
        style={formModus && manuell ? { width: splitterBreite, minWidth: '220px' } : undefined}
      >
        <div className="p-6 pb-4">
          <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
            <h2 className="text-2xl font-bold text-slate-800 dark:text-slate-100">{lieferscheinModus ? 'Lieferscheine' : istAbschlagSeite ? 'Abschlagsrechnungen' : 'Rechnungen'}</h2>
            <div className="flex gap-2">
              {!lieferscheinModus && (
                <div className="flex rounded-lg overflow-hidden border border-slate-300 dark:border-slate-600">
                  <button
                    onClick={() => handleRechnungenExport('pdf')}
                    disabled={exportLaedt}
                    title="Rechnungsliste als PDF exportieren"
                    className="px-3 py-2 text-sm text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50"
                  >
                    {exportLaedt ? '⏳' : '📄'} PDF
                  </button>
                  <div className="w-px bg-slate-300 dark:bg-slate-600" />
                  <button
                    onClick={() => handleRechnungenExport('csv')}
                    disabled={exportLaedt}
                    title="Rechnungsliste als CSV exportieren"
                    className="px-3 py-2 text-sm text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50"
                  >
                    CSV
                  </button>
                </div>
              )}
              {typ === 'eingang' && postfachAktiv && (
                <button
                  onClick={() => setZeigPostfach(true)}
                  title="Rechnungen aus dem Mailpostfach übernehmen"
                  className="px-4 py-2 text-sm font-medium border border-blue-300 dark:border-blue-700 text-blue-700 dark:text-blue-300 rounded-xl hover:bg-blue-50 dark:hover:bg-blue-950 transition-colors"
                >
                  📬 Postfach{postfachOffen > 0 && <span className="ml-1.5 inline-flex items-center justify-center min-w-[1.25rem] h-5 px-1 text-xs font-semibold bg-blue-600 text-white rounded-full">{postfachOffen}</span>}
                </button>
              )}
              {typ === 'ausgang' && !lieferscheinModus && !istAbschlagSeite && unternehmen?.hellocash_aktiv && (
                <button
                  onClick={() => setZeigHelloCash(true)}
                  title="Geparkte Belege aus helloCash als Rechnungs-Entwurf übernehmen"
                  className="px-4 py-2 text-sm font-medium border border-blue-300 dark:border-blue-700 text-blue-700 dark:text-blue-300 rounded-xl hover:bg-blue-50 dark:hover:bg-blue-950 transition-colors"
                >
                  Aus helloCash
                </button>
              )}
              {typ === 'eingang' && (
                <button
                  onClick={() => { setImportPostfachId(null); setImportStartDatei(null); setZeigImport(true) }}
                  className="px-4 py-2 text-sm font-medium border border-blue-300 dark:border-blue-700 text-blue-700 dark:text-blue-300 rounded-xl hover:bg-blue-50 dark:hover:bg-blue-950 transition-colors"
                >
                  ↑ Importieren
                </button>
              )}
              <button
                onClick={() => { setFormModus('neu'); setSelectedId(null); setImportPrefill(null); setImportPostfachId(null) }}
                className="px-4 py-2 text-sm font-medium bg-blue-600 text-white rounded-xl hover:bg-blue-700 transition-colors"
              >
                {lieferscheinModus ? '+ Neuer Lieferschein' : istAbschlagSeite ? '+ Neue Abschlagsrechnung' : '+ Neue Rechnung'}
              </button>
            </div>
          </div>

          {/* Tabs + Filter */}
          <div className="flex flex-wrap items-center gap-3">
            {/* Eingang/Ausgang – nur auf Rechnungen-Seite */}
            {!istLieferscheinSeite && !istAbschlagSeite && (
              <div className="flex rounded-lg border border-slate-300 dark:border-slate-600 overflow-hidden text-sm">
                {(['ausgang', 'eingang'] as const).map((t) => (
                  <button
                    key={t}
                    onClick={() => { setTyp(t); setSelectedId(null); setSelectedLsIds(new Set()); setLsFilterRechnungId(null) }}
                    className={`px-4 py-1.5 transition-colors ${
                      typ === t ? 'bg-blue-600 text-white' : 'bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700'
                    }`}
                  >
                    {t === 'ausgang' ? 'Ausgang' : 'Eingang'}
                  </button>
                ))}
              </div>
            )}

            {/* Zeitraum-Modus */}
            <div className="flex rounded-lg border border-slate-300 dark:border-slate-600 overflow-hidden text-sm">
              {(['monat', 'datum', 'zeitraum', 'alle'] as FilterModus[]).map((m) => (
                <button
                  key={m}
                  onClick={() => setFilterModus(m)}
                  className={`px-3 py-1.5 transition-colors ${
                    filterModus === m
                      ? 'bg-blue-600 text-white'
                      : 'bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700'
                  }`}
                >
                  {m === 'monat' ? 'Monat' : m === 'datum' ? 'Tag' : m === 'zeitraum' ? 'Zeitraum' : 'Jahr'}
                </button>
              ))}
            </div>

            {/* Datums-Eingabe je nach Modus */}
            {filterModus === 'monat' && (
              <input
                type="month"
                value={monat}
                onChange={(e) => setMonat(e.target.value)}
                className="border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
              />
            )}
            {filterModus === 'datum' && (
              <DateInput
                value={datum}
                onChange={setDatum}
                className="border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
              />
            )}
            {filterModus === 'zeitraum' && (
              <div className="flex items-center gap-2">
                <DateInput
                  value={datumVon}
                  onChange={setDatumVon}
                  className="border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                />
                <span className="text-slate-400 dark:text-slate-500 text-sm">bis</span>
                <DateInput
                  value={datumBis}
                  min={datumVon}
                  onChange={setDatumBis}
                  className="border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
                />
              </div>
            )}

            {/* Suche */}
            <input
              type="search"
              data-search-input
              placeholder={lieferscheinModus ? 'Nummer, Partner oder Rechnung suchen…' : 'Nummer oder Partner suchen…'}
              value={suche}
              onChange={(e) => setSuche(e.target.value)}
              className="border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100 w-56"
            />

            {/* Status-Filter */}
            {lieferscheinModus ? (
              <select
                value={lsAbrechnungFilter}
                onChange={(e) => setLsAbrechnungFilter(e.target.value as typeof lsAbrechnungFilter)}
                className="border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100"
              >
                <option value="">Alle Status</option>
                <option value="offen">Nicht abgerechnet</option>
                <option value="entwurf">Rechnungsentwurf</option>
                <option value="abgerechnet">Abgerechnet</option>
              </select>
            ) : (
              <StatusMultiSelect value={zahlungsstatus} onChange={setZahlungsstatus} />
            )}

            {typ !== 'eingang' && (
              <label className="flex items-center gap-1.5 text-sm text-slate-600 dark:text-slate-300 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={nurUnversendet}
                  onChange={(e) => setNurUnversendet(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-slate-300 text-blue-600"
                />
                Noch nicht versendet
              </label>
            )}
          </div>

          {/* Fehlermeldung */}
          {fehler && (
            <div className="mt-3 bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-xl px-4 py-2.5 text-sm text-red-700 dark:text-red-300 flex items-center justify-between">
              <span>{fehler}</span>
              <button onClick={() => setFehler(null)} className="text-red-400 hover:text-red-600 dark:text-red-500 dark:hover:text-red-300">×</button>
            </div>
          )}
        </div>

        {/* Kennzahlen */}
        {liste.length > 0 && (
          <div className="px-6 pb-3 grid grid-cols-3 gap-3">
            {lieferscheinModus ? (
              <>
                <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-3">
                  <p className="text-xs text-slate-500 dark:text-slate-400 mb-0.5">Lieferscheine</p>
                  <p className="text-lg font-bold text-slate-800 dark:text-slate-100">{liste.length}</p>
                </div>
                <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-3">
                  <p className="text-xs text-slate-500 dark:text-slate-400 mb-0.5">Nicht abgerechnet</p>
                  <p className="text-lg font-bold text-amber-600 dark:text-amber-400">
                    {liste.filter(r => !r.lieferschein_zu_rechnung_id).length}
                  </p>
                </div>
                <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-3">
                  <p className="text-xs text-slate-500 dark:text-slate-400 mb-0.5">Abgerechnet</p>
                  <p className="text-lg font-bold text-green-600 dark:text-green-400">
                    {liste.filter(r => r.lieferschein_zu_rechnung_id != null && !r.lieferschein_rechnung_ist_entwurf).length}
                  </p>
                </div>
              </>
            ) : (
              <>
                <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-3">
                  <p className="text-xs text-slate-500 dark:text-slate-400 mb-0.5">Rechnungen</p>
                  <p className="text-lg font-bold text-slate-800 dark:text-slate-100">{liste.length}</p>
                </div>
                <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-3">
                  <p className="text-xs text-slate-500 dark:text-slate-400 mb-0.5">Gesamt</p>
                  <p className="text-lg font-bold text-slate-800 dark:text-slate-100">{formatEuro(gesamt.brutto)}</p>
                </div>
                <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 p-3">
                  <p className="text-xs text-slate-500 dark:text-slate-400 mb-0.5">Offen</p>
                  <p className="text-lg font-bold text-amber-600 dark:text-amber-400">{formatEuro(gesamt.offen)}</p>
                </div>
              </>
            )}
          </div>
        )}

        {ketteFilterId !== null && (
          <div className="shrink-0 px-6 pb-3">
            <div className="flex items-center gap-3 bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-lg px-4 py-2.5 text-sm text-blue-800 dark:text-blue-300">
              <span className="shrink-0">🔗</span>
              <span>Zeigt nur die Ersatzrechnungs-Kette dieser Rechnung – andere Filter sind währenddessen deaktiviert.</span>
              <button onClick={() => setKetteFilterId(null)} className="ml-auto text-blue-600 dark:text-blue-400 hover:text-blue-800 dark:hover:text-blue-200 font-medium">
                Zurücksetzen ✕
              </button>
            </div>
          </div>
        )}

        {/* Tabelle */}
        <div ref={listContainerRef} tabIndex={0} className="flex-1 overflow-y-auto min-h-0 px-6 pb-6 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 dark:focus-visible:ring-blue-500 focus-visible:ring-offset-2 rounded-sm">
          {lieferscheinModus && lsFilterRechnungId != null && (
            <div className="mb-3 flex items-center gap-3 bg-teal-50 dark:bg-teal-950 border border-teal-200 dark:border-teal-800 rounded-xl px-4 py-2.5">
              <span className="text-sm text-teal-700 dark:text-teal-300 flex-1">
                Filter: Lieferscheine zu <span className="font-mono font-semibold">{lsFilterLabel}</span>
              </span>
              <button type="button" onClick={() => setLsFilterRechnungId(null)}
                className="text-xs text-teal-600 dark:text-teal-400 hover:text-teal-800">
                Filter aufheben ×
              </button>
            </div>
          )}
          {lieferscheinModus && selectedLsIds.size > 0 && (
            <div className="mb-3 flex items-center gap-3 bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-xl px-4 py-2.5">
              <span className="text-sm text-blue-700 dark:text-blue-300 font-medium flex-1">
                {selectedLsIds.size} Lieferschein{selectedLsIds.size !== 1 ? 'e' : ''} ausgewählt
              </span>
              <button type="button" onClick={() => setSelectedLsIds(new Set())}
                className="text-xs text-blue-500 dark:text-blue-400 hover:text-blue-700">
                Auswahl aufheben
              </button>
              <button type="button"
                onClick={() => {
                  const selectedLs = (rechnungen ?? []).filter(r => selectedLsIds.has(r.id))
                  const dates = selectedLs.map(r => r.datum).sort()
                  setSrDatum(heuteIso())
                  setSrLeistungVon(dates[0] ?? '')
                  setSrLeistungBis(dates[dates.length - 1] ?? '')
                  setZeigSammelrechnung(true)
                }}
                className="px-3 py-1.5 bg-blue-600 text-white text-sm rounded-lg hover:bg-blue-700 font-medium">
                Sammelrechnung erstellen →
              </button>
            </div>
          )}
          <div className="bg-white dark:bg-slate-800 rounded-xl border border-slate-200 dark:border-slate-700 overflow-hidden">
            {isLoading ? (
              <p className="p-5 text-slate-400 dark:text-slate-500 text-sm">Lade Rechnungen…</p>
            ) : listeSortiert.length === 0 ? (
              <p className="p-5 text-slate-400 dark:text-slate-500 text-sm">Keine Rechnungen im gewählten Zeitraum.</p>
            ) : (
              <table className="w-full text-sm">
                <thead>
                  <tr className="bg-slate-50 dark:bg-slate-900 border-b border-slate-100 dark:border-slate-700">
                    {lieferscheinModus && (
                      <th className="pl-4 py-3 w-8">
                        <input type="checkbox" className="h-3.5 w-3.5 rounded border-slate-300 text-blue-600"
                          checked={listeSortiert.filter(r => !r.lieferschein_zu_rechnung_id).length > 0
                            && listeSortiert.filter(r => !r.lieferschein_zu_rechnung_id).every(r => selectedLsIds.has(r.id))}
                          onChange={(e) => {
                            const ids = listeSortiert.filter(r => !r.lieferschein_zu_rechnung_id).map(r => r.id)
                            setSelectedLsIds(e.target.checked ? new Set(ids) : new Set())
                          }}
                        />
                      </th>
                    )}
                    <th className="px-5 py-3 text-left text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Datum</th>
                    <th className="px-5 py-3 text-left text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Nummer</th>
                    <th className="px-5 py-3 text-left text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Partner</th>
                    {lieferscheinModus ? (
                      <th className="px-5 py-3 text-left text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Rechnung</th>
                    ) : (
                      <>
                        <th
                          className="px-5 py-3 text-left text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide cursor-pointer select-none hover:text-slate-700 dark:hover:text-slate-200"
                          onClick={() => setSortFaellig(s => s === 'asc' ? 'desc' : s === 'desc' ? null : 'asc')}
                        >
                          Fällig bis {sortFaellig === 'asc' ? '↑' : sortFaellig === 'desc' ? '↓' : ''}
                        </th>
                        <th className="px-5 py-3 text-right text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide" title="mit MwSt">Brutto</th>
                      </>
                    )}
                    <th className="px-5 py-3 text-center text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide">Status</th>
                    {typ !== 'eingang' && (
                      <th className="px-3 py-3 text-center text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide w-16" title="Zuletzt gedruckt oder versendet">Versand</th>
                    )}
                    {typ !== 'ausgang' && (
                      <th className="px-3 py-3 text-center text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide w-8" title="Beleg angehängt">
                        <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="w-3.5 h-3.5 mx-auto">
                          <path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66l-9.2 9.19a2 2 0 01-2.83-2.83l8.49-8.48"/>
                        </svg>
                      </th>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {listeSortiert.map((r) => (
                    <tr
                      key={r.id}
                      data-rechnung-id={r.id}
                      tabIndex={0}
                      onClick={() => { setSelectedId(r.id); setFormModus(null) }}
                      className={`border-b border-slate-50 dark:border-slate-700 last:border-0 hover:bg-slate-50 dark:hover:bg-slate-700 focus:outline-none cursor-pointer transition-colors ${
                        selectedId === r.id ? 'bg-blue-100 dark:bg-slate-600 border-l-2 border-l-blue-500' : ''
                      } ${selectedLsIds.has(r.id) ? 'bg-blue-50 dark:bg-blue-950' : ''} ${r.storniert ? 'opacity-50' : ''}`}
                    >
                      {lieferscheinModus && (
                        <td className="pl-4 py-3 w-8" onClick={e => e.stopPropagation()}>
                          {!r.lieferschein_zu_rechnung_id && (
                            <input type="checkbox" className="h-3.5 w-3.5 rounded border-slate-300 text-blue-600"
                              checked={selectedLsIds.has(r.id)}
                              onChange={e => setSelectedLsIds(prev => {
                                const next = new Set(prev)
                                if (e.target.checked) next.add(r.id)
                                else next.delete(r.id)
                                return next
                              })}
                            />
                          )}
                        </td>
                      )}
                      <td className="px-5 py-3 text-slate-500 dark:text-slate-400">{formatDatum(r.datum)}</td>
                      <td className="px-5 py-3 font-mono text-xs text-slate-400 dark:text-slate-500">
                        {r.rechnungsnummer ?? (r.ist_entwurf ? 'Entwurf' : '—')}
                        {r.dokument_typ === 'Gutschrift' && <span className="ml-1.5 text-[10px] text-purple-700 dark:text-purple-300 bg-purple-50 dark:bg-purple-950 border border-purple-200 dark:border-purple-800 rounded px-1">Gutschrift</span>}
                        {r.dokument_typ === 'Lieferschein' && (
                          lieferscheinModus
                            ? (r.herkunft_angebot_nr ?? r.herkunft_auftrag_nr)
                              ? <span className="ml-1.5 text-[10px] text-slate-500 dark:text-slate-400 bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded px-1">
                                  aus {r.herkunft_angebot_nr ?? r.herkunft_auftrag_nr}
                                </span>
                              : null
                            : <span className="ml-1.5 text-[10px] text-teal-700 dark:text-teal-300 bg-teal-50 dark:bg-teal-950 border border-teal-200 dark:border-teal-800 rounded px-1">
                                {!r.lieferschein_zu_rechnung_id ? 'Lieferschein' : r.lieferschein_rechnung_ist_entwurf ? 'Entwurf' : '✓ abgerechnet'}
                              </span>
                        )}
                        {!lieferscheinModus && r.dokument_typ !== 'Lieferschein' && r.dokument_typ !== 'Gutschrift' && (r.herkunft_auftrag_nr ?? r.herkunft_proforma_nr) && (
                          <span className="ml-1.5 text-[10px] text-slate-500 dark:text-slate-400 bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded px-1">
                            aus {r.herkunft_auftrag_nr ?? r.herkunft_proforma_nr}
                          </span>
                        )}
                        {r.dokument_typ === 'Abschlagsrechnung' && r.abschlag_zu_dokument_nr && (
                          <span className="ml-1.5 text-[10px] text-slate-500 dark:text-slate-400 bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded px-1">
                            aus {r.abschlag_zu_dokument_nr}
                          </span>
                        )}
                        {r.ist_entwurf && <span className="ml-1.5 text-[10px] text-amber-700 dark:text-amber-300 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded px-1">Entwurf</span>}
                        {r.storniert && <span className="ml-1.5 text-[10px] text-slate-400 dark:text-slate-500 bg-slate-100 dark:bg-slate-700 border border-slate-200 dark:border-slate-600 rounded px-1">Storniert</span>}
                        {r.rechnungs_kette.length > 1 && (
                          <button
                            type="button"
                            title="Nur die Ersatzrechnungs-Kette dieser Rechnung anzeigen"
                            onClick={(ev) => { ev.stopPropagation(); setKetteFilterId(r.id) }}
                            className="ml-1.5 text-[10px] bg-blue-50 dark:bg-blue-950 text-blue-600 dark:text-blue-400 rounded px-1.5 py-0.5 hover:bg-blue-100 dark:hover:bg-blue-900 transition-colors"
                          >
                            🔗 Kette anzeigen
                          </button>
                        )}
                        {r.typ === 'eingang' && r.externe_belegnr && (
                          // Issue #581: Rechnungsnummer des Lieferanten sichtbar (war nur durchsuchbar)
                          <div className="mt-0.5 font-sans text-[11px] text-slate-500 dark:text-slate-400" title="Rechnungsnummer des Lieferanten">
                            Lief.-Nr. {r.externe_belegnr}
                          </div>
                        )}
                      </td>
                      <td className="px-5 py-3 text-slate-700 dark:text-slate-200">
                        {r.typ === 'ausgang'
                          ? (r.kunde_name ?? r.partner_freitext ?? '—')
                          : (r.lieferant_name ?? r.partner_freitext ?? '—')}
                      </td>
                      {lieferscheinModus ? (
                        <td className="px-5 py-3 font-mono text-xs text-slate-500 dark:text-slate-400">
                          {r.lieferschein_zu_rechnung_nr
                            ? <span className={r.lieferschein_rechnung_ist_entwurf ? 'text-amber-600 dark:text-amber-400' : 'text-teal-700 dark:text-teal-400'}>{r.lieferschein_zu_rechnung_nr}</span>
                            : <span className="text-slate-300 dark:text-slate-600">—</span>}
                        </td>
                      ) : (
                        <>
                          <td className="px-5 py-3 whitespace-nowrap">
                            {r.faellig_am ? (
                              <span className={`text-sm font-medium ${
                                r.zahlungsstatus !== 'bezahlt' && !r.storniert && !r.verrechnet_in_rechnung_id && r.faellig_am < heuteIso()
                                  ? 'text-red-600 dark:text-red-400'
                                  : 'text-slate-500 dark:text-slate-400'
                              }`}>
                                {formatDatum(r.faellig_am)}
                                {r.zahlungsstatus !== 'bezahlt' && !r.storniert && !r.verrechnet_in_rechnung_id && r.faellig_am < heuteIso() && (
                                  mahnwesenEinst?.aktiv && r.mahnstufe_aktuell > 0 ? (
                                    <span className="ml-1.5 text-[10px] bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 text-amber-700 dark:text-amber-300 rounded px-1">
                                      {mahnstufeBezeichnung(r.mahnstufe_aktuell)}
                                    </span>
                                  ) : (
                                    <span className="ml-1.5 text-[10px] bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded px-1">Überfällig</span>
                                  )
                                )}
                              </span>
                            ) : <span className="text-slate-300 dark:text-slate-600">—</span>}
                          </td>
                          <td className="px-5 py-3 text-right font-medium text-slate-800 dark:text-slate-100">
                            {formatEuro(r.brutto_gesamt)}
                          </td>
                        </>
                      )}
                      <td className="px-5 py-3 text-center">
                        {r.storniert
                          ? <span className="text-xs px-2 py-0.5 rounded border bg-slate-100 text-slate-500 border-slate-200 dark:bg-slate-700 dark:text-slate-400 dark:border-slate-600">Storniert</span>
                          : r.ist_entwurf
                            ? <span className="text-xs px-2 py-0.5 rounded border bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950 dark:text-amber-300 dark:border-amber-800">Entwurf</span>
                            : r.dokument_typ === 'Lieferschein'
                              ? <LieferscheinStatusBadge r={r} />
                              : r.dokument_typ === 'Abschlagsrechnung' && r.verrechnet_in_rechnung_id
                                ? <span className="text-xs px-2 py-0.5 rounded border bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-950 dark:text-indigo-300 dark:border-indigo-800" title={`Verrechnet in ${r.verrechnet_in_rechnung_nr ?? ''}`}>Verrechnet</span>
                                : <StatusBadge status={r.zahlungsstatus as 'offen' | 'teilweise' | 'bezahlt' | 'uneinbringlich'} />}
                      </td>
                      {typ !== 'eingang' && (
                        <td className="px-3 py-3 text-center">
                          {r.typ === 'ausgang' && !r.ist_entwurf && <VersandSymbol eintrag={r.letzter_versand} />}
                        </td>
                      )}
                      {typ !== 'ausgang' && (
                        <td className="px-3 py-3 text-center">
                          {r.typ === 'eingang' && r.beleg && (
                            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="w-3.5 h-3.5 mx-auto text-slate-400 dark:text-slate-500">
                              <title>{r.beleg.original_name}</title>
                              <path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66l-9.2 9.19a2 2 0 01-2.83-2.83l8.49-8.48"/>
                            </svg>
                          )}
                        </td>
                      )}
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

      {/* Rechte Spalte: Detail oder Formular */}
      {formModus && (
        <div className="flex-1 border-l border-slate-200 dark:border-slate-700 overflow-auto">
          <div className="px-6 py-4 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between">
            <h3 className="font-semibold text-slate-800 dark:text-slate-100">
              {formModus === 'neu'
                ? lieferscheinModus
                  ? 'Neuer Lieferschein'
                  : `Neue ${typ === 'ausgang' ? 'Ausgangsrechnung' : 'Eingangsrechnung'}`
                : selectedRechnung?.dokument_typ === 'Gutschrift'
                  ? 'Gutschrift bearbeiten'
                  : selectedRechnung?.dokument_typ === 'Lieferschein'
                    ? 'Lieferschein bearbeiten'
                    : 'Rechnung bearbeiten'}
            </h3>
            <button onClick={() => setFormModus(null)} className="text-slate-400 hover:text-slate-600 dark:text-slate-500 dark:hover:text-slate-300 text-xl">×</button>
          </div>
          <div className="p-6">
            <RechnungForm
              key={importPrefill ? `import-${importKey}` : `manual-${formModus}-${selectedId ?? 'neu'}`}
              typ={formModus === 'bearbeiten' && selectedRechnung ? selectedRechnung.typ : typ}
              initial={formModus === 'bearbeiten' ? selectedRechnung ?? undefined : undefined}
              prefillFromAnalyse={formModus === 'neu' ? importPrefill ?? undefined : undefined}
              initialDokumentTyp={
                lieferscheinModus && formModus === 'neu' ? 'Lieferschein'
                  : istAbschlagSeite && formModus === 'neu' ? 'Abschlagsrechnung'
                  : undefined
              }
              vorKundeId={formModus === 'neu' ? vorKundeId : undefined}
              onSave={(data) => {
                setPendingEditRechnung(null)
                if (formModus === 'bearbeiten' && selectedId) {
                  updateMutation.mutate({ id: selectedId, data })
                } else {
                  createMutation.mutate(data)
                }
              }}
              onCancel={() => { setPendingEditRechnung(null); setFormModus(null) }}
            />
          </div>
        </div>
      )}

      {/* Detail-Panel nur bei Auswahl, sonst Liste durchgehend (wie die übrigen Listen) */}
      {!formModus && selectedRechnung && <DetailTrennlinie detail={detailBreite} />}
      {!formModus && selectedRechnung && (
        <div className={`${detailBreite.breiteKlasse} shrink-0 h-full overflow-hidden`} style={detailBreite.style}>
            <RechnungDetail
              key={`${selectedId ?? 0}-${detailVersion}`}
              rechnung={selectedRechnung}
              onClose={() => setSelectedId(null)}
              onEdit={() => setFormModus('bearbeiten')}
              onDelete={() => {
                if (confirm('Rechnung wirklich löschen?')) {
                  deleteMutation.mutate(selectedRechnung.id)
                }
              }}
              onFinalisiert={(r) => setPendingEditRechnung(r)}
              onZahlungErfasst={(r) => { setPendingEditRechnung(r); setDetailVersion(v => v + 1) }}
              onGutschriftCreated={(gs) => { setPendingEditRechnung(gs); setSelectedId(gs.id); setFormModus('bearbeiten') }}
              onErsatzrechnungCreated={(er) => { setPendingEditRechnung(er); setSelectedId(er.id); setFormModus('bearbeiten') }}
              onRechnungAusLs={(id) => rechnungAusLsMutation.mutate(id)}
              onSelectId={(id, isLieferschein, filterRechnungId) => {
                // Seitenwechsel wenn Ziel auf anderer Seite liegt
                if (isLieferschein && !istLieferscheinSeite) {
                  navigate(filterRechnungId !== undefined
                    ? `/lieferscheine?filterRechnungId=${filterRechnungId}`
                    : `/lieferscheine?id=${id}`)
                  return
                }
                if (!isLieferschein && istLieferscheinSeite) {
                  navigate(`/rechnungen?id=${id}`)
                  return
                }
                if (filterRechnungId !== undefined) {
                  setTyp('ausgang')
                  setLsFilterRechnungId(filterRechnungId)
                  const r = (rechnungen ?? []).find(r => r.id === filterRechnungId)
                  setLsFilterLabel(r?.rechnungsnummer ?? `Rechnung #${filterRechnungId}`)
                  setSelectedId(null)
                } else {
                  setLsFilterRechnungId(null)
                  // Issue #724: Eingang/Ausgang vom Ziel übernehmen und es auch dann öffnen, wenn es
                  // außerhalb des gewählten Zeitraums liegt
                  getRechnung(id).then((r) => {
                    setTyp(r.typ)
                    setPendingEditRechnung(r)
                    setSelectedId(r.id)
                    setSuche((s) => s.trim() ? (r.rechnungsnummer ?? '') : s)
                  }).catch((e: Error) => window.alert(e.message))
                }
              }}
              onLieferscheinAusRechnung={lieferscheinAktiv ? (id) => lieferscheinAusRechnungMutation.mutate(id) : undefined}
            />
        </div>
      )}

      {/* Sammelrechnung-Dialog – fixed, daher position innerhalb des flex-Containers kein Problem */}
      {zeigSammelrechnung && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50">
          <div className="bg-white dark:bg-slate-800 rounded-2xl shadow-xl w-full max-w-sm mx-4 p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-semibold text-slate-800 dark:text-slate-100">Sammelrechnung erstellen</h3>
              <button onClick={() => setZeigSammelrechnung(false)} className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-300 text-xl">×</button>
            </div>
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Aus {selectedLsIds.size} Lieferschein{selectedLsIds.size !== 1 ? 'en' : ''} wird eine Sammelrechnung (Entwurf) erstellt.
            </p>
            <div className="space-y-3">
              <div>
                <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Rechnungsdatum *</label>
                <DateInput value={srDatum} onChange={setSrDatum} required
                  className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Leistung von</label>
                  <DateInput value={srLeistungVon} onChange={setSrLeistungVon}
                    className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Leistung bis</label>
                  <DateInput value={srLeistungBis} onChange={setSrLeistungBis}
                    className="w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-slate-700 dark:text-slate-100" />
                </div>
              </div>
            </div>
            {sammelrechnungMutation.isError && (
              <p className="text-sm text-red-600 dark:text-red-400">{(sammelrechnungMutation.error as Error).message}</p>
            )}
            <div className="flex gap-2 pt-1">
              <button
                onClick={() => sammelrechnungMutation.mutate({
                  lieferschein_ids: Array.from(selectedLsIds),
                  datum: srDatum,
                  leistung_von: srLeistungVon || undefined,
                  leistung_bis: srLeistungBis || undefined,
                })}
                disabled={!srDatum || sammelrechnungMutation.isPending}
                className="flex-1 py-2 bg-blue-600 text-white text-sm font-medium rounded-xl hover:bg-blue-700 disabled:opacity-50"
              >
                {sammelrechnungMutation.isPending ? '…' : 'Sammelrechnung erstellen'}
              </button>
              <button onClick={() => setZeigSammelrechnung(false)}
                className="px-4 py-2 border border-slate-300 dark:border-slate-600 text-sm rounded-xl text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700">
                Abbrechen
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
