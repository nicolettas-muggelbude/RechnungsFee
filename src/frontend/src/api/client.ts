import { invoke } from '@tauri-apps/api/core'
import { pdfExternAktiv } from '../hooks/useAnsicht'
export { invoke }

// --- API-Basis-URL ---
// Im Tauri-Produktionsmodus: Backend-Port per IPC-Command holen.
// Im Vite-Dev-Modus: Vite-Proxy leitet /api → http://localhost:8002 weiter.

let _baseUrl: string | null = null

export function isTauri(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window
}

async function getBaseUrl(): Promise<string> {
  if (_baseUrl !== null) return _baseUrl

  if (!isTauri() || import.meta.env.DEV) {
    _baseUrl = '/api'
    return _baseUrl
  }

  // Tauri-Produktionsmodus: Port vom Rust-Backend holen
  const port = await invoke<number>('get_backend_port')
  _baseUrl = `http://127.0.0.1:${port}/api`
  return _baseUrl
}

// --- Sitzungstoken (Security-Audit F4 Teil 2) ---
// Tauri erzeugt pro App-Start ein Zufallstoken und gibt es nur dem Hauptfenster per IPC.
// Jeder API-Aufruf schickt es als „Authorization: Bearer …“ mit, sonst antwortet das Backend 401.
// Im Vite-Dev-Modus hängt der Vite-Proxy den Header an (RECHNUNGSFEE_TOKEN, vite.config.ts).
let _token: Promise<string | null> | null = null

function getBackendToken(): Promise<string | null> {
  if (_token === null) {
    _token = !isTauri() || import.meta.env.DEV
      ? Promise.resolve(null)
      : invoke<string>('get_backend_token')
  }
  return _token
}

/** fetch() gegen die lokale API – ergänzt das Sitzungstoken. Für alle Aufrufe ans Backend
 *  verwenden statt fetch() direkt (sonst 401). Fremde URLs (https://…) nicht hierüber laden. */
export async function apiFetch(url: string, init?: RequestInit): Promise<Response> {
  const token = await getBackendToken()
  if (!token) return fetch(url, init)
  const headers = new Headers(init?.headers)
  headers.set('Authorization', `Bearer ${token}`)
  return fetch(url, { ...init, headers })
}

/** Security-Audit F4 Teil 2: Datei-URLs für Fenster, iframe und <img> können keinen
 *  Authorization-Header senden. Das Backend stellt dafür einen Kurzzeit-Link (exp/sig) aus,
 *  gebunden an Pfad + Query – deshalb als LETZTER Schritt, nachdem die URL fertig ist.
 *  Ohne Sitzungstoken (Vite-Dev-Modus, der Proxy hängt den Header an) bleibt die URL unverändert. */
export async function signiereUrl(url: string): Promise<string> {
  if (url.startsWith('blob:') || /[?&]sig=/.test(url) || !(await getBackendToken())) return url
  const res = await apiFetch(`${await getBaseUrl()}/signierte-url`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url }),
  })
  if (!res.ok) throw new Error(`Link konnte nicht erstellt werden: ${res.status}`)
  return (await res.json()).url
}

/** Wartet bis das Backend antwortet (max. 300 × 200 ms = 60 s).
 *  Nach einem Update scannt Windows Defender die neue backend.exe und PyInstaller
 *  extrahiert sich neu – das dauert typisch 20–60 s. */
async function waitForBackend(baseUrl: string): Promise<void> {
  for (let i = 0; i < 300; i++) {
    try {
      // Issue #593: /profile/start antwortet auch bei gesperrtem Profil (setup/status dann 423)
      const res = await apiFetch(`${baseUrl}/profile/start`)
      if (res.ok) return
    } catch {
      // Backend noch nicht bereit
    }
    await new Promise((r) => setTimeout(r, 200))
  }
  console.warn('[RechnungsFee] Backend nach 60 s nicht erreichbar')
}

// Promise der resolved wenn das Backend bereit ist – alle request()-Calls warten darauf.
// fire-and-forget war falsch: useQuery startete sofort ohne auf waitForBackend zu warten.
let _backendReady: Promise<void> = Promise.resolve()

// Im Tauri-Modus einmalig warten, damit das UI erst lädt wenn das Backend ready ist
if (isTauri() && !import.meta.env.DEV) {
  _backendReady = getBaseUrl().then((url) => waitForBackend(url))
}

// --- HTTP-Hilfsfunktion ---

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  await _backendReady  // Wartet bis Backend bereit ist (nach Update kann das 30–60 s dauern)
  const base = await getBaseUrl()
  const isFormData = options?.body instanceof FormData
  const res = await apiFetch(`${base}${path}`, {
    headers: isFormData ? {} : { 'Content-Type': 'application/json' },
    ...options,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    // FastAPI gibt bei 422 ein Array zurück: [{ loc, msg, type }]
    const detail = err.detail
    const message = Array.isArray(detail)
      ? detail.map((e: { msg?: string }) => (e.msg ?? JSON.stringify(e)).replace(/^Value error,\s*/i, '')).join(' · ')
      : String(detail ?? 'Unbekannter Fehler')
    throw new Error(message)
  }
  // 204 No Content
  if (res.status === 204) return undefined as T
  return res.json()
}

/** Liefert die aktuelle Basis-URL für direkte fetch/window.open-Aufrufe. */
export async function getApiBase(): Promise<string> {
  return getBaseUrl()
}

/** Öffnet eine URL (PDF, Export) in einem neuen Tauri-Fenster bzw. Browser-Tab.
 *  CSV/ZIP-URLs werden immer als Datei-Download behandelt (kein WebviewWindow). */
export async function openUrl(url: string) {
  const isDownload = url.includes('format=csv') || /\.(csv|zip)(\?|$)/i.test(url)
  if (isDownload) {
    const res = await apiFetch(url)
    if (!res.ok) throw new Error(`Download fehlgeschlagen: ${res.status}`)
    const blob = await res.blob()
    const cd = res.headers.get('Content-Disposition') ?? ''
    const match = cd.match(/filename[*]?=(?:UTF-8''|"?)([^";\r\n]+)/i)
    const ext = url.includes('format=csv') ? '.csv' : '.zip'
    await _triggerBlobDownload(blob, match?.[1]?.trim() ?? `export${ext}`)
    return
  }
  if (isTauri()) {
    // Dev-Modus: Basis ist relativ (/api über den Vite-Proxy) – sonst landete die Adresse bei
    // open_url und scheiterte still (Berichts-PDFs öffneten unter tauri:dev gar nicht)
    if (url.startsWith('/')) url = new URL(url, window.location.href).toString()
    const isLocal = url.startsWith('http://127.0.0.1') || url.startsWith('http://localhost')
      || url.startsWith('blob:')
    if (isLocal) {
      await openInPdfWindow(url)
      return
    }
    try { await invoke('open_url', { url }) } catch { /* ignorieren */ }
  } else {
    window.open(url, '_blank')
  }
}

/** Issue #476: hängt den Speichernamen als letztes Pfadsegment an eine PDF-URL an
 *  (`…/pdf/_datei/<name>.pdf?…`). Der PDF-Viewer von WebKitGTK (Linux) nimmt beim Speichern
 *  den Namen aus der URL statt aus Content-Disposition – ohne das hieß jede Datei
 *  „document.pdf“. Das Backend entfernt das Segment vor dem Routing (PdfDateinameMiddleware).
 *  Namen möglichst wie im Content-Disposition-Header des jeweiligen Endpunkts. */
export function mitDateiname(url: string, name: string): string {
  const i = url.indexOf('?')
  const pfad = i < 0 ? url : url.slice(0, i)
  const query = i < 0 ? '' : url.slice(i)
  const sauber = name.replace(/[\\/:*?"<>|]/g, '-')
  return `${pfad}/_datei/${encodeURIComponent(sauber)}.pdf${query}`
}

/** Zeitraum-Teil des Dateinamens wie in api/journal.py bzw. api/rechnungen.py (Export). */
function _zeitraumSuffix(p: { monat?: string; datum_von?: string; datum_bis?: string }, tagEinzeln: boolean): string {
  if (p.monat) return p.monat
  if (tagEinzeln && p.datum_von && p.datum_von === p.datum_bis) return p.datum_von
  if (p.datum_von && p.datum_bis) return `${p.datum_von}_${p.datum_bis}`
  if (p.datum_von) return `ab_${p.datum_von}`
  if (p.datum_bis) return `bis_${p.datum_bis}`
  return 'gesamt'
}

/** PDF-URL eines Dokuments (Rechnung, Angebot, Auftrag, Proforma, Lieferschein, Gutschrift)
 *  mit Speichernamen. Präfixe wie in rechnung_als_pdf() (api/rechnungen.py). */
export function dokumentPdfUrl(
  base: string,
  dok: { id: number; rechnungsnummer?: string | null; dokument_typ?: string | null },
  query = '',
): string {
  const prefix: Record<string, string> = {
    Gutschrift: 'Gutschrift', Lieferschein: 'Lieferschein', Angebot: 'Angebot',
    Proforma: 'Proforma', Auftrag: 'Auftrag',
  }
  return mitDateiname(`${base}/rechnungen/${dok.id}/pdf${query}`,
    `${prefix[dok.dokument_typ ?? ''] ?? 'Rechnung'}_${dok.rechnungsnummer || dok.id}`)
}

/** Issue #618: PDF laden, in den Temp-Ordner legen (Rust prüft %PDF und Endung) und mit dem
 *  Standard-PDF-Programm öffnen. Dateiname aus Content-Disposition, sonst aus dem Titel. */
async function oeffnePdfExtern(url: string, title: string) {
  const istBlob = url.startsWith('blob:')
  const res = istBlob ? await fetch(url) : await apiFetch(new URL(url, window.location.href).toString())
  if (!res.ok) throw new Error(`PDF konnte nicht geladen werden: ${res.status}`)
  const daten = new Uint8Array(await res.arrayBuffer())
  const cd = res.headers.get('Content-Disposition') ?? ''
  const treffer = cd.match(/filename[*]?=(?:UTF-8''|"?)([^";\r\n]+)/i)
  let name = `${title}.pdf`
  if (treffer) {
    try { name = decodeURIComponent(treffer[1].trim()) } catch { name = treffer[1].trim() }
  }
  await invoke('oeffne_pdf_extern', { dateiname: name, data: Array.from(daten) })
}

/** Öffnet ein Dokument in einem neuen Tauri-WebView-Fenster (eigenes OS-Fenster).
 *  Adressen des Backends öffnet Rust (oeffne_pdf_fenster), damit unter Linux das
 *  Speichern-Symbol des PDF-Betrachters mit Download-Ordner, sprechendem Namen und Hinweis
 *  speichert (Issue #544). blob:-URLs kann nur das Frontend selbst öffnen. */
export async function openInPdfWindow(url: string, title = 'Dokument', vorne = false) {
  // Issue #618: auf Wunsch im Standard-PDF-Programm des Systems (z. B. Atril) statt im eigenen
  // Fenster - der eingebaute Betrachter von WebKitGTK zeigt auf manchen Rechnern nichts an
  if (pdfExternAktiv()) {
    await oeffnePdfExtern(url, title)
    return
  }
  if (!url.startsWith('blob:')) {
    // Dev-Modus: relative /api-Adresse (Vite-Proxy) – das neue Fenster braucht eine absolute
    const absolut = await signiereUrl(new URL(url, window.location.href).toString())
    // vorne (Issue #608): bleibt vor dem Hauptfenster, z. B. das Original neben dem Rechnungsformular
    await invoke('oeffne_pdf_fenster', { url: absolut, titel: title, vorne })
    return
  }
  const { WebviewWindow } = await import('@tauri-apps/api/webviewWindow')
  const label = `pdf-${Date.now()}`
  new WebviewWindow(label, {
    url,
    title,
    width: 960,
    height: 800,
    center: true,
    resizable: true,
  })
}

// --- Setup ---
export type SetupStatus = {
  ist_eingerichtet: boolean
  hat_unternehmen: boolean
  hat_konto: boolean
  hat_kategorien: boolean
}
export const getSetupStatus = () => request<SetupStatus>('/setup/status')
export const setKassenbestand = (betrag: string) =>
  request<{ belegnr: string; betrag: string }>('/setup/kassenbestand', {
    method: 'POST',
    body: JSON.stringify({ betrag }),
  })
export const getKleinunternehmerUmsatz = () =>
  request<{
    jahr: number; umsatz_netto: number; grenze_kritisch: number; grenze_warnung: number
    // Issue #491
    ist_gruendungsjahr: boolean; umsatz_extern: number
    vorjahr: number; umsatz_vorjahr: number; grenze_vorjahr: number; vorjahr_ueberschritten: boolean
  }>('/setup/kleinunternehmer-umsatz')

// --- Profilmanager ---
// Issue #593: passwort = Profil ist mit Passwort gesperrt
export type ProfilItem = { name: string; aktiv: boolean; passwort: boolean }
export type ProfilListe = { profile: ProfilItem[]; archiviert: string[]; auswahl_beim_start: boolean }
export const getProfile = () => request<ProfilListe>('/profile')
export const createProfil = (name: string, passwort?: string) =>
  request<{ neustart_erforderlich: boolean }>('/profile', {
    method: 'POST',
    body: JSON.stringify({ name, passwort: passwort || null }),
  })
export const aktiviereProfil = (name: string, passwort?: string) =>
  request<{ neustart_erforderlich: boolean }>(`/profile/${encodeURIComponent(name)}/aktivieren`, {
    method: 'POST',
    body: JSON.stringify({ passwort: passwort || null }),
  })
// Issue #593: Startbildschirm (auch bei gesperrtem Profil erreichbar)
export type ProfilStart = { profile: ProfilItem[]; gesperrt: boolean; auswahl_anzeigen: boolean }
export const getProfilStart = () => request<ProfilStart>('/profile/start')
export const meldeProfilAn = (name: string, passwort?: string) =>
  request<{ neustart_erforderlich: boolean }>(`/profile/${encodeURIComponent(name)}/anmelden`, {
    method: 'POST',
    body: JSON.stringify({ passwort: passwort || null }),
  })
export const setzeProfilPasswort = (name: string, altesPasswort: string, neuesPasswort: string) =>
  request<ProfilListe>(`/profile/${encodeURIComponent(name)}/passwort`, {
    method: 'POST',
    body: JSON.stringify({ altes_passwort: altesPasswort || null, neues_passwort: neuesPasswort || null }),
  })
export const setzeProfilStartEinstellungen = (auswahlBeimStart: boolean) =>
  request<ProfilListe>('/profile/start/einstellungen', {
    method: 'PUT',
    body: JSON.stringify({ auswahl_beim_start: auswahlBeimStart }),
  })
export const benenneProfilUm = (name: string, neuerName: string) =>
  request<{ neustart_erforderlich: boolean }>(`/profile/${encodeURIComponent(name)}`, {
    method: 'PUT',
    body: JSON.stringify({ neuer_name: neuerName }),
  })
export const archiviereProfil = (name: string) =>
  request<{ neustart_erforderlich: boolean }>(`/profile/${encodeURIComponent(name)}/archivieren`, {
    method: 'POST',
  })
export const stelleProfilWiederHer = (name: string) =>
  request<{ neustart_erforderlich: boolean }>(`/profile/${encodeURIComponent(name)}/wiederherstellen`, {
    method: 'POST',
  })
export const loescheProfil = (name: string, bestaetigung: string) =>
  request<void>(`/profile/${encodeURIComponent(name)}`, {
    method: 'DELETE',
    body: JSON.stringify({ bestaetigung }),
  })
export const loescheArchiviertesProfil = (name: string, bestaetigung: string) =>
  request<void>(`/profile/${encodeURIComponent(name)}/archiv`, {
    method: 'DELETE',
    body: JSON.stringify({ bestaetigung }),
  })

// --- Unternehmen ---
// Issue #492: Befreiungsgründe nach § 4 UStG (Schlüssel wie STEUERBEFREIUNGEN_4 im Backend)
export type SteuerbefreiungSchluessel = '4_nr_14' | '4_nr_21'
export const STEUERBEFREIUNGEN_4: { wert: SteuerbefreiungSchluessel; label: string; paragraph: string }[] = [
  { wert: '4_nr_14', label: 'Heilberufe (Ärzte, Heilpraktiker, Physiotherapie, Hebammen …)', paragraph: '§ 4 Nr. 14 UStG' },
  { wert: '4_nr_21', label: 'Unterricht (Schulen, Bildungseinrichtungen, freie Lehrkräfte)', paragraph: '§ 4 Nr. 21 UStG' },
]

export type Unternehmen = {
  id?: number
  firmenname: string
  vorname?: string
  nachname?: string
  strasse: string
  hausnummer: string
  plz: string
  ort: string
  land: string
  steuernummer?: string
  ust_idnr?: string
  w_idnr?: string
  finanzamt?: string
  voranmeldungsrhythmus: 'monat' | 'quartal' | 'keine'
  bundesland?: string | null
  dauerfristverlaengerung_ust: boolean
  est_vorauszahlungen_aktiv: boolean
  gewst_vorauszahlungen_aktiv: boolean
  ist_kleinunternehmer: boolean
  // Issue #491: Gründungsjahr + Umsatz vor RechnungsFee (nur für die Kleinunternehmer-Warnung)
  taetigkeit_beginn?: string | null
  umsatz_extern_jahr?: number | null
  umsatz_extern_vorjahr?: string | number | null
  umsatz_extern_startjahr?: string | number | null
  // Issue #492: steuerfreie Umsätze nach § 4 UStG
  steuerbefreiung_4?: SteuerbefreiungSchluessel | null
  bezieht_transferleistungen: boolean
  geburtsdatum?: string | null
  bg_nummer?: string | null
  jobcenter_name?: string | null
  leistungsbescheid_monat?: string | null
  versteuerungsart: 'ist' | 'soll'
  kontenrahmen: 'SKR03' | 'SKR04' | 'SKR49'
  taetigkeitsart: string
  rechtsform: string
  geschaeftsjahr_beginn?: number
  wirtschaftsjahr_abweichend_aktiv?: boolean
  email?: string
  telefon?: string
  webseite?: string
  handelsregister_nr?: string
  handelsregister_gericht?: string
  iban?: string
  bic?: string
  bank_name?: string
  berufsbezeichnung?: string | null
  bezeichnung_des_gewerbes?: string | null
  kammer_mitgliedschaft?: string | null
  zahlungshinweis_aktiv?: boolean
  zahlungshinweis_text?: string | null
  anrede_text?: string | null
  anrede_fallback?: string | null
  pdf_vorlage?: number
  pdf_positionsnummern?: boolean
  pdf_artikelnummer?: boolean  // Issue #562: Spalte „Art.-Nr.“ auf Dokumenten
  pdf_positionsdatum?: boolean  // Issue #594: Spalte „Datum“ und Datumsfeld je Position
  pdf_falzmarken?: boolean  // Issue #667: Falz- und Lochmarken nach DIN 5008
  kopien_kennzeichnen?: boolean  // Issue #682: erneute Ausgabe mit KOPIE-Wasserzeichen (Standard an)
  logo_pfad?: string | null
  mail_betreff_vorlage?: string | null
  mail_text_vorlage?: string | null
  mail_betreff_angebot?: string | null
  mail_text_angebot?: string | null
  mail_betreff_proforma?: string | null
  mail_text_proforma?: string | null
  mail_betreff_auftrag?: string | null
  mail_text_auftrag?: string | null
  mail_betreff_mahnung?: string | null  // Issue #561
  mail_text_mahnung?: string | null
  /** Issue #609: eigene Mailvorlage für Abschlagsrechnungen, leer = Vorlage der Rechnung */
  mail_betreff_abschlag?: string | null
  mail_text_abschlag?: string | null
  // Issue #701: Erinnerung an Angebote vor Ablauf
  mail_betreff_angebot_erinnerung?: string | null
  mail_text_angebot_erinnerung?: string | null
  angebot_erinnerung_tage?: number
  mail_signatur?: string | null
  smtp_aktiv?: boolean
  smtp_host?: string | null
  smtp_port?: number
  smtp_ssl?: boolean
  smtp_user?: string | null
  smtp_passwort_gesetzt?: boolean   // Security-Audit F6: Passwort selbst kommt nie zurück
  smtp_von_adresse?: string | null
  smtp_zertifikat_ignorieren?: boolean
  smtp_zertifikat_fingerprint?: string | null
  // Issue #596: Kopie gesendeter Mails per IMAP im Ordner „Gesendet“
  gesendet_imap_aktiv?: boolean
  gesendet_imap_host?: string | null
  gesendet_imap_port?: number
  thunderbird_aktiv?: boolean
  // Issue #647: helloCash-Kasse anbinden
  hellocash_aktiv?: boolean
  hellocash_kunden_intervall?: number  // Migration 236: 0 = aus, 15/30/60 Minuten
  hellocash_artikel_abgleich?: boolean  // Migration 238: Artikel/Bestand mit helloCash abgleichen
  hellocash_zbon_ab?: string | null      // Migration 241: Z-Bons buchen ab (ISO-Datum, leer = aus)
  hellocash_zbon_abruf?: string          // start | 15 | 30 | 60 | uhrzeit
  hellocash_zbon_uhrzeit?: string        // HH:MM
  hellocash_gutschein_satz?: number | null  // Migration 244: Gutscheinverkauf (0 % im Z-Bon) mit 7/19 % buchen
  hellocash_token_gesetzt?: boolean
  hellocash_zuordnung?: string | null  // JSON {helloCash-Zahlungsart: konto_id}
  // Migration 242: Mollie-Abrechnungen buchen
  mollie_aktiv?: boolean
  mollie_konto_id?: number | null
  mollie_ab?: string | null
  mollie_token_gesetzt?: boolean
  // Migration 243: SumUp-Auszahlungen
  sumup_aktiv?: boolean
  sumup_konto_id?: number | null
  sumup_ab?: string | null
  sumup_token_gesetzt?: boolean
  sumup_haendler?: string | null
  // Issue #451: Rechnungspostfach per IMAP
  postfach_aktiv?: boolean
  imap_host?: string | null
  imap_port?: number
  imap_ssl?: boolean
  imap_user?: string | null
  imap_passwort_gesetzt?: boolean
  imap_ordner?: string
  imap_beim_start?: boolean
  imap_intervall_minuten?: number  // Issue #592: 0 = aus
  imap_zertifikat_ignorieren?: boolean
  imap_zertifikat_fingerprint?: string | null
  zugferd_anhaenge_aktiv?: boolean
  oeffentliche_auftraggeber_aktiv?: boolean
  unterschrift_bild?: string | null
  unterschrift_auf_rechnung?: boolean
  standard_zahlungsziel?: number
  qr_zahlung_aktiv?: boolean
  standard_skonto_prozent?: number | null
  standard_skonto_tage?: number | null
  lieferschein_aktiv?: boolean
  angebote_aktiv?: boolean
  proforma_aktiv?: boolean
  auftraege_aktiv?: boolean
  wiederkehrend_aktiv?: boolean
  abschlagsrechnungen_aktiv?: boolean
  bt22_bemerkung_aktiv?: boolean
  adressvorschlaege_aktiv?: boolean
  rc_inland_aktiv?: boolean  // Migration 221: § 13b im Inland
  kontostaende_aktiv?: boolean  // Migration 226: Kontostände (Issue #670)
  branche?: string | null  // Migration 222: Schlüssel der Branchenvorlage
  buchungsvorlagen_aktiv?: boolean
  lagerführung_aktiv?: boolean
  profilmanager_aktiv?: boolean
  backup_extern_pfad_1?: string | null
  backup_extern_pfad_2?: string | null
  backup_extern_passwort_gesetzt?: boolean
  backup_extern_anzahl?: number
  backup_smb_benutzer?: string | null
  backup_smb_passwort_gesetzt?: boolean
  backup_extern_pfad_1_lokal_ok?: boolean
  backup_extern_pfad_2_lokal_ok?: boolean
  datev_beraternummer?: string | null
  datev_mandantennummer?: string | null
  datev_konto_bar?: string | null
  datev_konto_bank?: string | null
  datev_konto_karte?: string | null
  datev_konto_paypal?: string | null
  einleitungstext?: string | null
  schlusstext?: string | null
  einleitungstext_angebot?: string | null
  schlusstext_angebot?: string | null
  einleitungstext_auftrag?: string | null
  schlusstext_auftrag?: string | null
  einleitungstext_proforma?: string | null
  schlusstext_proforma?: string | null
  einleitungstext_lieferschein?: string | null
  schlusstext_lieferschein?: string | null
  /** Issue #609: leer = Text der Rechnung */
  einleitungstext_abschlag?: string | null
  schlusstext_abschlag?: string | null
  guv_aktiv?: boolean
  kontenuebersicht_aktiv?: boolean
  bank_import_aktiv?: boolean
  bank_import_manuell?: boolean
  dashboard_config?: string | null
  datenmigration_aktiv?: boolean
}
export const getUnternehmen = () => request<Unternehmen | null>('/unternehmen')
export const createUnternehmen = (data: Unternehmen) =>
  request<Unternehmen>('/unternehmen', { method: 'POST', body: JSON.stringify(data) })
/** Security-Audit F6: Passwörter werden nur geschrieben. Leer/nicht gesendet = unverändert,
 *  `<feld>_entfernen: true` löscht das hinterlegte Passwort. */
export interface UnternehmenGeheimnisEingabe {
  smtp_passwort?: string | null
  imap_passwort?: string | null
  backup_extern_passwort?: string | null
  backup_smb_passwort?: string | null
  hellocash_token?: string | null
  mollie_token?: string | null
  sumup_token?: string | null
  smtp_passwort_entfernen?: boolean
  imap_passwort_entfernen?: boolean
  backup_extern_passwort_entfernen?: boolean
  backup_smb_passwort_entfernen?: boolean
  hellocash_token_entfernen?: boolean
  mollie_token_entfernen?: boolean
  sumup_token_entfernen?: boolean
}
export type UnternehmenEingabe = Partial<Unternehmen> & UnternehmenGeheimnisEingabe

export const updateUnternehmen = (data: UnternehmenEingabe) =>
  request<Unternehmen>('/unternehmen', { method: 'PUT', body: JSON.stringify(data) })

export async function uploadLogo(file: File): Promise<Unternehmen> {
  const base = await getBaseUrl()
  const form = new FormData()
  form.append('file', file)
  const res = await apiFetch(`${base}/unternehmen/logo`, { method: 'POST', body: form })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'Logo-Upload fehlgeschlagen')
  }
  return res.json()
}

export async function deleteLogo(): Promise<void> {
  const base = await getBaseUrl()
  const res = await apiFetch(`${base}/unternehmen/logo`, { method: 'DELETE' })
  if (!res.ok && res.status !== 204) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'Logo löschen fehlgeschlagen')
  }
}

/** Issue #653: Bild für die Mail-Signatur hochladen – liefert den Markdown-Verweis zum Einfügen */
export async function uploadSignaturBild(file: File): Promise<{ name: string; markdown: string }> {
  const base = await getBaseUrl()
  const form = new FormData()
  form.append('file', file)
  const res = await apiFetch(`${base}/mail/signatur-bild`, { method: 'POST', body: form })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'Bild-Upload fehlgeschlagen')
  }
  return res.json()
}

export async function getSignaturBildUrl(name: string): Promise<string> {
  return signiereUrl(`${await getBaseUrl()}/mail/signatur-bild/${encodeURIComponent(name)}`)
}

/** Signatur für reine Textmails (Mailprogramm/Thunderbird): eingebettete Bilder gibt es dort nicht */
export function signaturAlsText(signatur: string | null | undefined): string {
  return (signatur ?? '').replace(/!\[[^\]]*\]\((logo|bild:[A-Za-z0-9_.-]+)\)/g, '').replace(/\n{3,}/g, '\n\n').trim()
}

export async function getLogoUrl(version?: number): Promise<string> {
  const base = await getBaseUrl()
  return signiereUrl(`${base}/unternehmen/logo${version ? `?v=${version}` : ''}`)
}

// --- Konten ---
export type Konto = {
  id?: number
  name: string
  anbieter: string
  kontoart: 'bank' | 'zahlungsdienstleister' | 'kasse'  // kasse: Kassensystem, Issue #647
  iban?: string
  bic?: string
  kennung?: string
  kontotyp: 'geschaeftlich' | 'mischkonto' | 'privat'
  ist_standard: boolean
  datev_kontonummer?: string | null
  kontoinhaber?: string | null  // Issue #604: Empfänger im QR-Code, leer = Firmenname
  anfangsbestand?: string | null        // Issue #670: Stand zu Beginn des Stichtags
  anfangsbestand_datum?: string | null  // Issue #670: Stichtag (YYYY-MM-DD)
  aktiv?: boolean
  erstellt_am?: string
}
/** Issue #670: Stand je Zahlungskonto; saldo null = Anfangsbestand fehlt */
export interface Kontostand {
  konto_id: number
  name: string
  kontoart: string
  anfangsbestand: string | null
  anfangsbestand_datum: string | null
  saldo: string | null
  /** Abgleich: letzter Kontostand aus dem Bank-Import (nur wenn die CSV ihn liefert) */
  bank_saldo: string | null
  bank_saldo_datum: string | null
  /** Stand laut RechnungsFee am Tag der letzten Bankzeile */
  saldo_am_bank_datum: string | null
}
export interface KontoblattZeile {
  journal_id: number
  datum: string
  belegnr: string
  beschreibung: string
  kategorie: string
  zahlungsart: string
  zugeordnet: 'buchung' | 'standard'
  einnahme: string | null
  ausgabe: string | null
  saldo: string | null
}
export interface Kontoblatt {
  konto_id: number
  name: string
  kontoart: string
  anfangsbestand_fehlt: boolean
  von: string | null
  bis: string | null
  anfangsstand: string | null
  endstand: string | null
  zeilen: KontoblattZeile[]
}
export const getKontostaende = () =>
  request<{ konten: Kontostand[]; nicht_zugeordnet: number }>('/konten/kontostaende')
export const getKontoblatt = (id: number, von?: string, bis?: string) => {
  const p = new URLSearchParams()
  if (von) p.set('von', von)
  if (bis) p.set('bis', bis)
  const q = p.toString()
  return request<Kontoblatt>(`/konten/${id}/kontoblatt${q ? `?${q}` : ''}`)
}
export const getKonten = () => request<Konto[]>('/konten')
export const getKontenAlle = () => request<Konto[]>('/konten?nur_aktive=false')
export const createKonto = (data: Omit<Konto, 'id' | 'aktiv' | 'erstellt_am'>) =>
  request<Konto>('/konten', { method: 'POST', body: JSON.stringify(data) })
export const updateKonto = (id: number, data: Partial<Omit<Konto, 'id' | 'erstellt_am'>>) =>
  request<Konto>(`/konten/${id}`, { method: 'PUT', body: JSON.stringify(data) })
export const deleteKonto = (id: number) =>
  request<void>(`/konten/${id}`, { method: 'DELETE' })
/** Nächste freie DATEV-Nummer für ein Konto (Bank 1–5 im Kontenrahmen) + Geldtransit-Nummer */
export const getKontoDatevVorschlag = (kontoart: Konto['kontoart'], kontoId?: number) =>
  request<{ kontonummer: string | null; geldtransit: string }>(
    `/konten/datev-vorschlag?kontoart=${kontoart}${kontoId ? `&konto_id=${kontoId}` : ''}`)

// --- Kategorien ---
export type Kategorie = {
  id: number
  name: string
  kontenart: string
  konto_skr03?: string
  konto_skr04?: string
  konto_skr49?: string
  konto_skr03_default?: string
  konto_skr04_default?: string
  user_modified_skr03: boolean
  user_modified_skr04: boolean
  eks_kategorie?: string
  euer_zeile?: number
  steuerfrei_paragraf?: SteuerfreiParagraf | null  // Issue #567
  pauschale?: 'homeoffice' | 'verpflegung' | 'km' | null  // Migration 225
  ust_sonderfall?: string | null  // ig_erwerb | 13b_abs1 | 13b_abs2 | einfuhr_ust
  vorsteuer_prozent: string
  aufteilung_prozent?: string | null  // Issue #617: Voreinstellung der Aufteilung
  aufteilung_kategorie_id?: number | null  // leer = Privatentnahme
  ust_satz_standard: number
  ist_system: boolean
  aktiv: boolean
  beschreibung: string | null
}
// Issue #567: steuerfreie Einnahmen nach § 3 EStG (Übungsleiter / Ehrenamt)
export type SteuerfreiParagraf = '3_26' | '3_26a'
export type KategorieCreate = {
  name: string
  kontenart: string
  konto_skr03?: string
  konto_skr04?: string
  euer_zeile?: number
  eks_kategorie?: string
  vorsteuer_prozent?: number
  ust_satz_standard?: number
  beschreibung?: string | null
  steuerfrei_paragraf?: SteuerfreiParagraf | null
}
export const getKategorien = (nurAktive = false, nurBebuchte = false) => {
  const params = new URLSearchParams()
  if (nurAktive) params.set('nur_aktive', 'true')
  if (nurBebuchte) params.set('nur_bebuchte', 'true')
  const qs = params.toString()
  return request<Kategorie[]>(`/kategorien${qs ? '?' + qs : ''}`)
}
export const toggleKategorieAktiv = (id: number) =>
  request<Kategorie>(`/kategorien/${id}/aktiv`, { method: 'PATCH' })
export const updateKategorieKonten = (id: number, data: { konto_skr03?: string; konto_skr04?: string; euer_zeile?: number | null; euer_zeile_loeschen?: boolean }) =>
  request<Kategorie>(`/kategorien/${id}/konten`, { method: 'PATCH', body: JSON.stringify(data) })
export const resetKategorieKonten = (id: number) =>
  request<Kategorie>(`/kategorien/${id}/konten/reset`, { method: 'POST' })
// Issue #617: Voreinstellung der Aufteilung (auch Systemkategorien), 0 = keine
export const updateKategorieAufteilung = (id: number, aufteilung_prozent: number, aufteilung_kategorie_id: number | null) =>
  request<Kategorie>(`/kategorien/${id}/aufteilung`, { method: 'PATCH', body: JSON.stringify({ aufteilung_prozent, aufteilung_kategorie_id }) })
export const updateKategorieBeschreibung = (id: number, beschreibung: string | null) =>
  request<Kategorie>(`/kategorien/${id}/beschreibung`, { method: 'PATCH', body: JSON.stringify({ beschreibung }) })
export const createKategorie = (data: KategorieCreate) =>
  request<Kategorie>(`/kategorien`, { method: 'POST', body: JSON.stringify(data) })
export const updateKategorie = (id: number, data: KategorieCreate) =>
  request<Kategorie>(`/kategorien/${id}`, { method: 'PUT', body: JSON.stringify(data) })
export const deleteKategorie = (id: number) =>
  request<void>(`/kategorien/${id}`, { method: 'DELETE' })
export async function downloadKategorienPdf(): Promise<void> {
  const base = await getBaseUrl()
  await openUrl(mitDateiname(`${base}/kategorien/export/pdf`, 'kategorien'))
}

// --- Journal ---
/** Zahlungsart zur Anzeige: Kassensystem und Zahlungsdienstleister heißen intern „Kasse“ bzw. „PayPal“,
 *  angezeigt wird der Name des Kontos (z. B. „SumUp“, „Ladenkasse“). Issue #647 */
export const zahlungsartAnzeige = (e: Pick<JournalEintrag, 'zahlungsart' | 'konto_name'>) =>
  ['PayPal', 'Kasse'].includes(e.zahlungsart as string) && e.konto_name ? e.konto_name : e.zahlungsart

export type JournalEintrag = {
  id: number
  datum: string
  belegnr: string
  beschreibung: string
  kategorie_id: number | null
  kategorie_kontenart: string | null
  kategorie_name?: string | null
  kunde_id: number | null
  kunde_name: string | null
  kunde_email: string | null
  kunde_zugferd_aktiv: boolean
  lieferant_id?: number | null    // Issue #566
  lieferant_name?: string | null
  zahlungsart: 'Bar' | 'Karte' | 'Bank' | 'PayPal' | 'Keine' | 'Privat'  // Privat: Issue #470 (dazu „Kasse“ aus helloCash, #647)
  konto_id?: number | null  // Issue #670
  konto_name?: string | null  // Issue #647: Anzeige statt „PayPal“/„Kasse“ (z. B. SumUp, Ladenkasse)
  art: 'Einnahme' | 'Ausgabe'
  netto_betrag: string
  ust_satz: string
  ust_betrag: string
  brutto_betrag: string
  vorsteuerabzug: boolean
  steuerbefreiung_grund: string | null
  externe_belegnr?: string
  rechnung_id?: number | null
  rechnung_nr?: string | null
  rechnung_datum?: string | null
  konto_skr03?: string | null
  konto_skr04?: string | null
  konto_ust_skr03?: string | null
  konto_ust_skr04?: string | null
  immutable: boolean
  erstellt_am: string
  km_anzahl?: number | null
  ist_ig_erwerb?: boolean
  ust_sonderfall?: string | null
  gruppe_id?: number | null
  privatanteil_zu_id?: number | null  // Issue #503: privater Teil → betrieblicher Teil
  beleg_id?: number | null
  beleg?: Beleg | null
  belege_anhaenge?: JournalAnhang[]   // Issue #568 Stufe 2: alle Belege der Buchung
  storniert?: boolean
  storno_belegnr?: string | null
  ist_storno?: boolean
  storno_von_belegnr?: string | null
  // Issue #497: Hinweis beim Buchen einer freien ig. Lieferung ab dem Stichtag (nur in der Antwort aufs Buchen)
  hinweis?: string | null
}

export type JournalEintragCreate = {
  datum: string
  beschreibung: string
  kategorie_id?: number
  kunde_id?: number
  lieferant_id?: number  // Issue #566: nur bei Ausgaben
  zahlungsart: 'Bar' | 'Karte' | 'Bank' | 'PayPal' | 'Keine' | 'Privat'  // Privat: Issue #470
  konto_id?: number | null  // Issue #670: Zahlungskonto, nur mitschicken wenn gewählt
  art: 'Einnahme' | 'Ausgabe'
  brutto_betrag: string
  ust_satz: string
  vorsteuerabzug?: boolean
  externe_belegnr?: string
  km_anzahl?: number | null
  ist_ig_erwerb?: boolean
  ust_sonderfall?: string | null
  aufteilung_prozent?: number | null  // Issue #503/#617: Anteil auf eine zweite Kategorie
  aufteilung_kategorie_id?: number | null  // leer = Privatentnahme
}

export type MonatsUebersicht = {
  monat: string
  einnahmen: string
  ausgaben: string
  saldo: string
  anzahl_buchungen: number
}

function toQuery(params: Record<string, string | number | string[] | undefined | null>): string {
  const teile: string[] = []
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '') continue
    if (Array.isArray(v)) {
      for (const eintrag of v) teile.push(`${encodeURIComponent(k)}=${encodeURIComponent(String(eintrag))}`)
    } else {
      teile.push(`${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`)
    }
  }
  return teile.length ? `?${teile.join('&')}` : ''
}

// Issue #565: Jahre mit Buchungen bzw. Transaktionen für die Jahresauswahl
export const getJournalJahre = () => request<number[]>('/journal/jahre')
export const getBankTransaktionsJahre = (kontoId: number) =>
  request<number[]>(`/bank-import/${kontoId}/jahre`)

export const getJournal = (filter?: {
  monat?: string
  datum_von?: string
  datum_bis?: string
  kategorie_id?: number
  art?: string
  zahlungsart_typ?: 'bar' | 'unbar'
  gruppe_id?: number
  lieferant_id?: number  // Issue #566: direkte Ausgaben eines Lieferanten
}) => request<JournalEintrag[]>(`/journal${toQuery(filter ?? {})}`)
export const createJournaleintrag = (data: JournalEintragCreate) =>
  request<JournalEintrag>('/journal', { method: 'POST', body: JSON.stringify(data) })
export const updateJournaleintrag = (id: number, data: JournalEintragCreate) =>
  request<JournalEintrag>(`/journal/${id}`, { method: 'PUT', body: JSON.stringify(data) })
export const getJournaleintrag = (id: number) =>
  request<JournalEintrag>(`/journal/${id}`)
export const stornoJournaleintrag = (id: number, grund: string) =>
  request<JournalEintrag>(`/journal/${id}/storno`, {
    method: 'POST',
    body: JSON.stringify({ grund }),
  })

export type SplitPosition = {
  beschreibung: string
  kategorie_id?: number
  brutto_betrag: string
  ust_satz: string
  vorsteuerabzug: boolean
}

export type SplitBuchungCreate = {
  datum: string
  art: 'Einnahme' | 'Ausgabe'
  zahlungsart: 'Bar' | 'Karte' | 'Bank' | 'PayPal' | 'Keine' | 'Privat'  // Privat: Issue #470
  konto_id?: number | null  // Issue #670
  externe_belegnr?: string
  kunde_id?: number
  lieferant_id?: number  // Issue #566: nur bei Ausgaben
  positionen: SplitPosition[]
  beleg_id?: number
  beleg_ids?: number[]  // Issue #568 Stufe 2
}

export const createSplitBuchung = (data: SplitBuchungCreate) =>
  request<JournalEintrag[]>('/journal/split', {
    method: 'POST',
    body: JSON.stringify(data),
  })
export const getMonatsUebersicht = (monat: string) =>
  request<MonatsUebersicht>(`/journal/statistik/monat?monat=${encodeURIComponent(monat)}`)
export const getNaechsteBelegnr = (datum?: string) =>
  request<{ belegnr: string }>(`/journal/naechste-belegnr${datum ? `?datum=${datum}` : ''}`)
export const getKassenstand = () =>
  request<{ kassenstand: string }>('/journal/kassenstand')
export const getJournalBelegUrl = async (id: number, drucken = false, download = false): Promise<string> => {
  const base = await getApiBase()
  const params = new URLSearchParams()
  if (drucken) params.set('drucken', '1')
  if (download) params.set('download', '1')
  const qs = params.toString()
  return `${base}/journal/${id}/beleg${qs ? `?${qs}` : ''}`
}

/** Issue #670: Kontoblatt eines Zahlungskontos als CSV oder PDF */
export const getKontoblattUrl = async (id: number, format: 'csv' | 'pdf', von?: string, bis?: string): Promise<string> => {
  const base = await getApiBase()
  const p = new URLSearchParams({ format })
  if (von) p.set('von', von)
  if (bis) p.set('bis', bis)
  return `${base}/konten/${id}/kontoblatt?${p.toString()}`
}

export const getKassenbuchExportUrl = async (
  datumVon: string, datumBis: string, format: 'pdf' | 'csv'
): Promise<string> => {
  const base = await getApiBase()
  const url = `${base}/journal/kassenbuch-export?datum_von=${datumVon}&datum_bis=${datumBis}&format=${format}`
  return format === 'pdf' ? mitDateiname(url, `Kassenbuch_${datumVon}_${datumBis}`) : url
}

export const getJournalExportUrl = async (
  params: {
    monat?: string
    datum_von?: string
    datum_bis?: string
    kategorie_id?: number
    art?: string
    zahlungsart_typ?: string
    suche?: string  // Issue #687: Text-/Betragssuche wie in der Liste
    format: 'pdf' | 'csv'
  }
): Promise<string> => {
  const base = await getApiBase()
  const p = new URLSearchParams()
  if (params.monat) p.set('monat', params.monat)
  if (params.suche) p.set('suche', params.suche)
  if (params.datum_von) p.set('datum_von', params.datum_von)
  if (params.datum_bis) p.set('datum_bis', params.datum_bis)
  if (params.kategorie_id) p.set('kategorie_id', String(params.kategorie_id))
  if (params.art) p.set('art', params.art)
  if (params.zahlungsart_typ) p.set('zahlungsart_typ', params.zahlungsart_typ)
  p.set('format', params.format)
  const url = `${base}/journal/export?${p.toString()}`
  return params.format === 'pdf' ? mitDateiname(url, `Journal_${_zeitraumSuffix(params, true)}`) : url
}

export const korrigiereZahlung = (
  rechnungId: number, journalId: number, neuesDatum: string, neuerBetrag?: string,
  neueZahlungsart?: 'Bar' | 'Karte' | 'Bank' | 'PayPal' | 'Privat',  // Issue #576, Privat #470
) =>
  request<Rechnung>(`/rechnungen/${rechnungId}/zahlung/${journalId}/korrigieren`, {
    method: 'PUT',
    body: JSON.stringify({ neues_datum: neuesDatum, neuer_betrag: neuerBetrag || undefined, neue_zahlungsart: neueZahlungsart }),
  })

export const getRechnungenExportUrl = async (
  params: {
    typ?: string
    zahlungsstatus?: string[]
    monat?: string
    datum_von?: string
    datum_bis?: string
    kunde_id?: number
    lieferant_id?: number
    dokument_typ?: string
    format: 'pdf' | 'csv'
  }
): Promise<string> => {
  const base = await getApiBase()
  const p = new URLSearchParams()
  if (params.typ) p.set('typ', params.typ)
  for (const s of params.zahlungsstatus ?? []) p.append('zahlungsstatus', s)
  if (params.monat) p.set('monat', params.monat)
  if (params.datum_von) p.set('datum_von', params.datum_von)
  if (params.datum_bis) p.set('datum_bis', params.datum_bis)
  if (params.kunde_id) p.set('kunde_id', String(params.kunde_id))
  if (params.lieferant_id) p.set('lieferant_id', String(params.lieferant_id))
  if (params.dokument_typ) p.set('dokument_typ', params.dokument_typ)
  p.set('format', params.format)
  const url = `${base}/rechnungen/export?${p.toString()}`
  return params.format === 'pdf' ? mitDateiname(url, `Rechnungen_${_zeitraumSuffix(params, false)}`) : url
}

// --- Tagesabschluss ---
export type Tagesabschluss = {
  id: number
  datum: string
  uhrzeit: string
  anfangsbestand: string
  einnahmen_bar: string
  ausgaben_bar: string
  soll_endbestand: string
  ist_endbestand: string
  differenz: string
  differenz_begruendung: string | null
  differenz_buchungsart: string | null
  zaehlung_json: string | null
  kassenbewegungen_anzahl: number
  immutable: boolean
  signatur: string | null
  erstellt_am: string
}

export type TagesabschlussVorschau = {
  datum: string
  anfangsbestand: string
  einnahmen_bar: string
  ausgaben_bar: string
  soll_endbestand: string
  kassenbewegungen_anzahl: number
}

export const getTagesabschlussVorschau = (datum: string) =>
  request<TagesabschlussVorschau>(`/tagesabschluss/vorschau/${datum}`)
export const getTagesabschlussFehltGestern = () =>
  request<{ datum: string; fehlt: boolean }>('/tagesabschluss/fehlt-gestern')
export const getTagesabschluesse = () => request<Tagesabschluss[]>('/tagesabschluss')
export const pruefeTagesabschlussSignatur = (id: number) =>
  request<{ id: number; gueltig: boolean; gespeichert: string | null; berechnet: string }>(
    `/tagesabschluss/${id}/pruefen`,
  )
export const createTagesabschluss = (data: {
  datum: string
  ist_endbestand: string
  zaehlung_json?: string
  differenz_begruendung?: string
  differenz_buchungsart?: string
}) => request<Tagesabschluss>('/tagesabschluss', { method: 'POST', body: JSON.stringify(data) })

export async function downloadTagesabschlussPdf(params: {
  zeitraum?: 'monat' | 'jahr' | 'alle' | 'tag'
  wert?: string
}) {
  const { zeitraum = 'alle', wert } = params
  const searchParams = new URLSearchParams({ zeitraum })
  if (wert) searchParams.set('wert', wert)
  const base = await getBaseUrl()
  await openUrl(mitDateiname(`${base}/tagesabschluss/export/pdf?${searchParams}`,
    `Tagesabschluesse_${zeitraum !== 'alle' && wert ? wert : 'gesamt'}`))
}

// --- Kunden ---
export type Kunde = {
  id?: number
  firmenname?: string
  adresszusatz?: string | null  // Issue #720: Zeile unter dem Namen im Adressfeld
  anrede?: 'herr' | 'frau' | 'divers' | '' | null
  anrede_individuell?: string | null
  vorname?: string
  nachname?: string
  strasse?: string
  hausnummer?: string
  plz?: string
  ort?: string
  land: string
  ust_idnr?: string
  steuernummer_ausland?: string
  email?: string
  email_cc?: string | null  // Issue #720: weitere Adressen, belegt CC beim Versand vor
  telefon?: string
  mobil?: string | null  // Migration 217
  webseite?: string | null  // Issue #630
  ist_verein: boolean
  ist_gemeinnuetzig: boolean
  kundennummer?: string
  debitor_nr?: string | null
  hellocash_nr?: string | null   // Issue #647: Kundennummer in helloCash (nur lesend, eigentliche Nummer ist kundennummer)
  z_hd?: string
  notizen?: string
  zugferd_aktiv?: boolean
  oeffentlicher_auftraggeber?: boolean
  leitweg_id?: string | null
  skonto_prozent?: number | null
  skonto_tage?: number | null
  /** Issue #633: eigenes Zahlungsziel in Tagen, leer = Unternehmens-Standard */
  zahlungsziel_tage?: number | null
  rc_inland?: boolean  // Migration 221: schuldet die Steuer nach § 13b (USt 1 TG)
  rc_inland_gueltig_bis?: string | null
  /** Migration 222: Werte der Formularfelder {schluessel: wert} */
  zusatzfelder?: Zusatzfelder | null
  ust_idnr_validiert?: boolean
  ust_idnr_validierung_datum?: string | null
  aktiv?: boolean
  mahnung_gesperrt?: boolean
  mahnung_warnung?: boolean
}
export const getKunden = () => request<Kunde[]>('/kunden')
export const createKunde = (data: Omit<Kunde, 'id' | 'aktiv' | 'ust_idnr_validiert' | 'ust_idnr_validierung_datum'>) =>
  request<Kunde>('/kunden', { method: 'POST', body: JSON.stringify(data) })
export const updateKunde = (id: number, data: Partial<Kunde>) =>
  request<Kunde>(`/kunden/${id}`, { method: 'PUT', body: JSON.stringify(data) })
export const deleteKunde = (id: number) =>
  request<void>(`/kunden/${id}`, { method: 'DELETE' })

export type AnonymisierungResult = {
  anonymisierte_buchungen: number
  anonymisierte_rechnungen: number
  unveraenderlich_verblieben: number
  hinweis: string
}
export const anonymisiereKunde = (id: number) =>
  request<AnonymisierungResult>(`/kunden/${id}/anonymisieren`, { method: 'POST' })

export type KundeLieferadresse = {
  id?: number
  kunde_id?: number
  bezeichnung?: string
  name?: string  // Issue #495: leer = Name/Firma aus den Stammdaten
  z_hd?: string
  email?: string
  strasse?: string
  hausnummer?: string
  plz?: string
  ort?: string
  land: string
  ist_standard: boolean
}
export const getLieferadressen = (kundeId: number) =>
  request<KundeLieferadresse[]>(`/kunden/${kundeId}/lieferadressen`)
export const createLieferadresse = (kundeId: number, data: Omit<KundeLieferadresse, 'id' | 'kunde_id'>) =>
  request<KundeLieferadresse>(`/kunden/${kundeId}/lieferadressen`, { method: 'POST', body: JSON.stringify(data) })
export const updateLieferadresse = (kundeId: number, laId: number, data: Omit<KundeLieferadresse, 'id' | 'kunde_id'>) =>
  request<KundeLieferadresse>(`/kunden/${kundeId}/lieferadressen/${laId}`, { method: 'PUT', body: JSON.stringify(data) })
export const deleteLieferadresse = (kundeId: number, laId: number) =>
  request<void>(`/kunden/${kundeId}/lieferadressen/${laId}`, { method: 'DELETE' })

export type KundeBelegBeleg = {
  id: number
  dateiname: string
  original_name: string
  mime_type?: string
  dateigroesse?: number
  hochgeladen_am: string
  pdfa_verfuegbar: boolean
}
export type KundeBeleg = {
  id: number
  bezeichnung?: string
  loeschdatum?: string
  erstellt_am: string
  beleg: KundeBelegBeleg
}
export const getKundeBelege = (kundeId: number) =>
  request<KundeBeleg[]>(`/kunden/${kundeId}/belege`)
export const uploadKundeBeleg = async (kundeId: number, datei: File, bezeichnung: string, loeschdatum?: string) => {
  const fd = new FormData()
  fd.append('datei', datei)
  fd.append('bezeichnung', bezeichnung)
  if (loeschdatum) fd.append('loeschdatum', loeschdatum)
  const base = await getBaseUrl()
  const res = await apiFetch(`${base}/kunden/${kundeId}/belege`, { method: 'POST', body: fd })
  if (!res.ok) throw new Error(await res.text())
  return res.json() as Promise<KundeBeleg>
}
export const updateKundeBeleg = (kundeId: number, kbId: number, data: { bezeichnung?: string; loeschdatum?: string | null; loeschdatum_loeschen?: boolean }) =>
  request<KundeBeleg>(`/kunden/${kundeId}/belege/${kbId}`, { method: 'PATCH', body: JSON.stringify(data) })
export const deleteKundeBeleg = (kundeId: number, kbId: number) =>
  request<void>(`/kunden/${kundeId}/belege/${kbId}`, { method: 'DELETE' })
export const getKundeBelegDownloadUrl = async (kundeId: number, kbId: number) => {
  const base = await getBaseUrl()
  return `${base}/kunden/${kundeId}/belege/${kbId}/download`
}

export type ZugferdAnhangBeleg = {
  id: number
  dateiname: string
  original_name: string
  mime_type?: string
  dateigroesse?: number
  hochgeladen_am: string
}
export type ZugferdAnhang = {
  id: number
  bezeichnung?: string
  erstellt_am: string
  beleg: ZugferdAnhangBeleg
}
export const getZugferdAnhaenge = (rechnungId: number) =>
  request<ZugferdAnhang[]>(`/rechnungen/${rechnungId}/zugferd-anhaenge`)
export const uploadZugferdAnhang = async (rechnungId: number, datei: File, bezeichnung: string) => {
  const fd = new FormData()
  fd.append('datei', datei)
  fd.append('bezeichnung', bezeichnung)
  const base = await getBaseUrl()
  const res = await apiFetch(`${base}/rechnungen/${rechnungId}/zugferd-anhaenge`, { method: 'POST', body: fd })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'Anhang-Upload fehlgeschlagen')
  }
  return res.json() as Promise<ZugferdAnhang>
}
export const deleteZugferdAnhang = (rechnungId: number, anhangId: number) =>
  request<void>(`/rechnungen/${rechnungId}/zugferd-anhaenge/${anhangId}`, { method: 'DELETE' })

export async function dsgvoExportKunde(id: number) {
  const base = await getBaseUrl()
  await openUrl(`${base}/kunden/${id}/dsgvo-export`)
}
/** Speichername wie in api/kunden.py / api/lieferanten.py (dsgvo-<Name>-<Datum>) */
function _dsgvoName(name: string | undefined, id: number): string {
  const heute = new Date().toLocaleDateString('sv-SE')
  return `dsgvo-${(name || String(id)).replace(/ /g, '-')}-${heute}`
}
export async function dsgvoExportKundePdf(id: number, name?: string) {
  const base = await getBaseUrl()
  await openUrl(mitDateiname(`${base}/kunden/${id}/dsgvo-export-pdf`, _dsgvoName(name, id)))
}

export type KontokorrentBewegung = {
  datum: string
  typ: 'rechnung' | 'abschlag' | 'zahlung' | 'skonto' | 'gutschrift' | 'storno' | 'verrechnung' | 'mahngebuehr' | 'verzugszinsen'
  belegnr: string            // bei Zahlung/Skonto: Nummer der bezahlten Rechnung
  beschreibung: string
  betrag: number
  saldo: number
  journal_nr?: string | null // Issue #666: Journalnummer einer Zahlung
}

/** Tooltip der Beleg-Nr.: Beschreibung, bei Zahlungen zusätzlich die Journalnummer */
export const kontokorrentTooltip = (b: KontokorrentBewegung) =>
  b.journal_nr ? `${b.beschreibung} · Journal-Nr. ${b.journal_nr}` : b.beschreibung
export const getKontokorrentKunde = (id: number) =>
  request<KontokorrentBewegung[]>(`/kunden/${id}/kontokorrent`)
export const getKontokorrentLieferant = (id: number) =>
  request<KontokorrentBewegung[]>(`/lieferanten/${id}/kontokorrent`)
export const getNaechsteDebitorNr = () =>
  request<{ naechste_nr: string | null }>('/kunden/naechste-debitor-nr')
export const getNaechsteKreditorNr = () =>
  request<{ naechste_nr: string | null }>('/lieferanten/naechste-kreditor-nr')

/** Offener Rechnungsbetrag nach Tagen seit Fälligkeit (Forderungsspiegel) */
export type Altersgliederung = {
  nicht_faellig: number
  tage_1_30: number
  tage_31_60: number
  tage_61_90: number
  ueber_90: number
}
export type PartnerSaldo = {
  partner_typ: 'kunde' | 'lieferant'
  partner_id: number
  name: string
  nummer: string | null  // Debitor- bzw. Kreditornummer
  saldo: number
  status: 'offen' | 'guthaben'
  alter: Altersgliederung
}
export const getKontokorrentUebersicht = () =>
  request<PartnerSaldo[]>('/kontokorrent/uebersicht')

/** Speichername wie in api/kunden.py / api/lieferanten.py (Kontokorrent_<Name>_<von>_<bis>) */
function _kontokorrentName(name: string | undefined, von: string, bis: string): string {
  return name ? `Kontokorrent_${name.replace(/ /g, '_')}_${von}_${bis}` : `Kontokorrent_${von}_${bis}`
}
export async function downloadKontokorrentPdf(id: number, von: string, bis: string, name?: string) {
  const base = await getBaseUrl()
  await openUrl(mitDateiname(`${base}/kunden/${id}/kontokorrent/pdf?von=${von}&bis=${bis}`, _kontokorrentName(name, von, bis)))
}

export type KontokorrentMailData = {
  an: string
  cc?: string
  bcc?: string  // Issue #720, nur SMTP
  betreff: string
  text: string
  von: string
  bis: string
}
export const sendeKontokorrentMail = (id: number, data: KontokorrentMailData) =>
  request<{ ok: boolean; hinweis?: string | null }>(`/kunden/${id}/kontokorrent/mail`, {
    method: 'POST',
    body: JSON.stringify(data),
  })

export async function downloadKontokorrentPdfLieferant(id: number, von: string, bis: string, name?: string) {
  const base = await getBaseUrl()
  await openUrl(mitDateiname(`${base}/lieferanten/${id}/kontokorrent/pdf?von=${von}&bis=${bis}`, _kontokorrentName(name, von, bis)))
}
export const sendeKontokorrentMailLieferant = (id: number, data: KontokorrentMailData) =>
  request<{ ok: boolean; hinweis?: string | null }>(`/lieferanten/${id}/kontokorrent/mail`, {
    method: 'POST',
    body: JSON.stringify(data),
  })

// --- Lieferanten ---
export type Lieferant = {
  id?: number
  firmenname: string
  vorname?: string
  nachname?: string
  strasse?: string
  hausnummer?: string
  plz?: string
  ort?: string
  land: string
  ust_idnr?: string
  ust_idnr_validiert?: boolean
  ust_idnr_validierung_datum?: string | null
  email?: string
  telefon?: string
  mobil?: string | null  // Migration 217
  webseite?: string | null  // Issue #630
  lieferantennummer?: string
  kreditor_nr?: string | null
  z_hd?: string
  notizen?: string
  aktiv?: boolean
}
export const getLieferanten = () => request<Lieferant[]>('/lieferanten')
export const createLieferant = (data: Omit<Lieferant, 'id' | 'aktiv' | 'ust_idnr_validiert' | 'ust_idnr_validierung_datum'>) =>
  request<Lieferant>('/lieferanten', { method: 'POST', body: JSON.stringify(data) })
export const updateLieferant = (id: number, data: Partial<Lieferant>) =>
  request<Lieferant>(`/lieferanten/${id}`, { method: 'PUT', body: JSON.stringify(data) })
export const deleteLieferant = (id: number) =>
  request<void>(`/lieferanten/${id}`, { method: 'DELETE' })
export const anonymisiereLieferant = (id: number) =>
  request<AnonymisierungResult>(`/lieferanten/${id}/anonymisieren`, { method: 'POST' })
export async function dsgvoExportLieferant(id: number) {
  const base = await getBaseUrl()
  await openUrl(`${base}/lieferanten/${id}/dsgvo-export`)
}
export async function dsgvoExportLieferantPdf(id: number, name?: string) {
  const base = await getBaseUrl()
  await openUrl(mitDateiname(`${base}/lieferanten/${id}/dsgvo-export-pdf`, _dsgvoName(name, id)))
}

// --- EKS ---
export type EksFeld = {
  tabelle: string
  code: string
  label: string
  negativ?: boolean
  auto: boolean
}

export type EksQuelle = {
  zeitraum_von: string
  zeitraum_bis: string
  anzahl_exporte: number
}

export type EksHalbjahr = {
  monate: string[]                                    // ['2025-01', '2025-02', ...]
  werte: Record<string, Record<string, string>>       // monat → code → betrag
  zeilensummen: Record<string, string>                // code → 6-Monats-Summe
  spaltensummen_a: Record<string, string>             // monat → Summe Tabelle A
  spaltensummen_b: Record<string, string>             // monat → Summe Tabelle B
  spaltensummen_c: Record<string, string>             // monat → Summe Tabelle C
  felder: EksFeld[]
  art: string
  quelle: EksQuelle | null
  bewilligungszeitraum_von: string
  bewilligungszeitraum_bis: string
}

export async function eksHalbjahr(start: string, art: string): Promise<EksHalbjahr> {
  return request<EksHalbjahr>(`/eks/halbjahr?start=${start}&art=${art}`)
}

export async function eksHalbjahresPdf(start: string, art: string, zeitraum?: { von: string; bis: string }): Promise<void> {
  const base = await getBaseUrl()
  await openUrl(mitDateiname(`${base}/eks/halbjahr/pdf?start=${start}&art=${art}`,
    zeitraum ? `EKS_${zeitraum.von}_${zeitraum.bis}` : `EKS_${start}`))
}

// --- Export ---
export async function downloadGobdExport(jahr: number): Promise<string> {
  const base = await getBaseUrl()
  const res = await apiFetch(`${base}/export/gobd?jahr=${jahr}`)
  if (!res.ok) {
    // Begründung des Backends anzeigen (z. B. 404 „Keine Daten für das Jahr …“, 401 Sitzungstoken)
    const detail = await res.json().then(j => j.detail).catch(() => null)
    throw new Error(typeof detail === 'string' ? detail : `Export fehlgeschlagen (${res.status})`)
  }
  const blob = await res.blob()
  const filename = `gobd_export_${jahr}.zip`
  await _triggerBlobDownload(blob, filename)
  return filename
}

export async function downloadBuchhalterCsv(
  von: string,
  bis: string,
): Promise<{ filename: string; eintraege: number }> {
  const base = await getBaseUrl()
  const res = await apiFetch(`${base}/export/buchhalter-csv?von=${von}&bis=${bis}`)
  if (!res.ok) throw new Error('CSV-Export fehlgeschlagen')
  const eintraege = Number(res.headers.get('X-Buchhalter-Eintraege') ?? '0')
  const blob = await res.blob()
  const cd = res.headers.get('Content-Disposition') ?? ''
  const match = cd.match(/filename="?([^"]+)"?/)
  const filename = match?.[1] ?? `Buchhalter_CSV_${von}_${bis}.csv`
  await _triggerBlobDownload(blob, filename)
  return { filename, eintraege }
}

export async function downloadDatevBuchungsstapel(
  von: string,
  bis: string,
  mitBelegen: boolean = true,
): Promise<{ filename: string; eintraege: number; uebersprungen: number; leer_konto: number; belege: number | null; verrechnung: number; verrechnung_belege: string[]; geldtransit_kollision: number; nachbuchen: string[]; privat_13b: string[] }> {
  const base = await getBaseUrl()
  const res = await apiFetch(`${base}/datev/buchungsstapel?von=${von}&bis=${bis}&mit_belegen=${mitBelegen}`)
  if (!res.ok) throw new Error('DATEV-Export fehlgeschlagen')
  const eintraege = Number(res.headers.get('X-Datev-Eintraege') ?? '0')
  const uebersprungen = Number(res.headers.get('X-Datev-Uebersprungen') ?? '0')
  const leer_konto = Number(res.headers.get('X-Datev-LeerKonto') ?? '0')
  const verrechnung = Number(res.headers.get('X-Datev-Verrechnung') ?? '0')
  const verrechnung_belege = decodeURIComponent(res.headers.get('X-Datev-Verrechnung-Belege') ?? '')
    .split(',').filter(Boolean)
  const geldtransit_kollision = Number(res.headers.get('X-Datev-Geldtransit-Kollision') ?? '0')
  // Verrechnung alter Guthaben gegen 1371: Überzahlung beim Steuerbüro nachbuchen (Nebenfund #502)
  const nachbuchen = decodeURIComponent(res.headers.get('X-Datev-Verrechnung-Nachbuchen-Belege') ?? '')
    .split('|').filter(Boolean)
  // Issue #503: Steuer auf den privaten Teil einer §13b-Buchung - noch nicht im Export
  const privat_13b = decodeURIComponent(res.headers.get('X-Datev-13b-Privat') ?? '')
    .split('|').filter(Boolean)
  const belegeHeader = res.headers.get('X-Datev-Belege')
  const belege = belegeHeader !== null ? Number(belegeHeader) : null
  const blob = await res.blob()
  const cd = res.headers.get('Content-Disposition') ?? ''
  const match = cd.match(/filename="?([^"]+)"?/)
  const filename = match?.[1] ?? `DATEV_Buchungsstapel_${von}_${bis}.${mitBelegen ? 'zip' : 'csv'}`
  await _triggerBlobDownload(blob, filename)
  return { filename, eintraege, uebersprungen, leer_konto, belege, verrechnung, verrechnung_belege, geldtransit_kollision, nachbuchen, privat_13b }
}

// --- Backup ---
export async function downloadBackup(): Promise<string> {
  const base = await getBaseUrl()
  const res = await apiFetch(`${base}/backup/download`)
  if (!res.ok) throw new Error('Backup-Download fehlgeschlagen')
  const blob = await res.blob()
  const cd = res.headers.get('Content-Disposition') ?? ''
  const match = cd.match(/filename="?([^"]+)"?/)
  const filename = match?.[1] ?? 'rechnungsfee_backup.db'

  if (isTauri()) {
    const savePath = await _speichernUnter(blob, filename, 'ZIP-Archiv', ['zip'])
    if (!savePath) return '' // Abgebrochen
    return savePath.split(/[\\/]/).pop() ?? filename
  }

  await _triggerBlobDownload(blob, filename)
  return filename
}

export async function uploadBackupWiederherstellen(datei: File, passwort?: string): Promise<void> {
  const base = await getBaseUrl()
  const form = new FormData()
  form.append('datei', datei)
  if (passwort) form.append('passwort', passwort)
  const res = await apiFetch(`${base}/backup/wiederherstellen`, { method: 'POST', body: form })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail ?? 'Wiederherstellung fehlgeschlagen')
  }
}

export type BackupEintrag = {
  dateiname: string
  timestamp: string | null
  groesse: number
}

export const getBackupListe = () => request<BackupEintrag[]>('/backup/liste')

export const wiederherstellenLokal = (dateiname: string) =>
  request<{ ok: boolean; neustart_erforderlich: boolean }>('/backup/wiederherstellen-lokal', {
    method: 'POST',
    body: JSON.stringify({ dateiname }),
  })

/** Tauri: nativer Speichern-Dialog und Schreiben in einem Schritt in Rust (speichern_unter,
 *  Security-Audit F12) – das Frontend kann selbst keinen Zielpfad mehr vorgeben.
 *  Rückgabe: gewählter Pfad, null = abgebrochen. */
async function _speichernUnter(blob: Blob, dateiname: string, filterName: string | null, endungen: string[]): Promise<string | null> {
  const data = Array.from(new Uint8Array(await blob.arrayBuffer()))
  return invoke<string | null>('speichern_unter', { dateiname, filterName, endungen, data })
}

/** Speichert einen Blob als Datei - unter Tauri über den nativen Speichern-Dialog
 *  (_speichernUnter), sonst über <a download>.
 *  Der <a download>-Weg ist unter Linux (WebKitGTK) nicht zuverlässig verdrahtet - der Klick
 *  löst dort keinen sichtbaren Download aus (unter Windows/WebView2 schon), deshalb der
 *  Tauri-Zweig für alle Plattformen einheitlich über den nativen Dialog. */
/** Lädt eine Backend-Adresse herunter und speichert sie als Datei (Issue #582: Mail ohne SMTP). */
export async function ladeDateiHerunter(url: string, dateiname: string): Promise<void> {
  const res = await apiFetch(url)
  if (!res.ok) throw new Error(`Download fehlgeschlagen: ${res.status}`)
  await _triggerBlobDownload(await res.blob(), dateiname)
}

async function _triggerBlobDownload(blob: Blob, filename: string) {
  if (isTauri()) {
    const ext = filename.includes('.') ? filename.split('.').pop()!.toLowerCase() : undefined
    await _speichernUnter(blob, filename, ext ? ext.toUpperCase() : null, ext ? [ext] : [])
    return
  }

  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

/** Öffentlicher Zugang zu _triggerBlobDownload für Seiten/Komponenten (Issue #532: Muster-CSV
 *  lief über ein eigenes <a download>, das in der Desktop-App nichts herunterlud). */
export const speichereBlob = (blob: Blob, filename: string) => _triggerBlobDownload(blob, filename)

/** Lädt eine ELSTER-Exportdatei; die Backend-Meldung (z. B. 422) wird als Fehlertext durchgereicht. */
async function _downloadElsterDatei(pfad: string, fallbackName: string): Promise<string> {
  const res = await apiFetch(`${await getBaseUrl()}${pfad}`)
  if (!res.ok) {
    const detail = await res.json().then(j => j.detail).catch(() => null)
    throw new Error(typeof detail === 'string' ? detail : `Export fehlgeschlagen (${res.status})`)
  }
  const filename = res.headers.get('Content-Disposition')?.match(/filename="?([^"]+)"?/)?.[1] ?? fallbackName
  await _triggerBlobDownload(await res.blob(), filename)
  return filename
}

/** Lädt eine Rechnungs-PDF als Datei herunter (kein Viewer).
 *  Für den Mail-Workflow: User speichert die PDF und hängt sie manuell an. */
export async function downloadPdfForMail(rechnungId: number, original = false): Promise<void> {
  const base = await getBaseUrl()
  // Issue #682: original = bereits archiviertes Original ohne KOPIE-Wasserzeichen
  const res = await apiFetch(`${base}/rechnungen/${rechnungId}/pdf?download=1${original ? '&original=1' : ''}`)
  if (!res.ok) throw new Error(`PDF-Download fehlgeschlagen: ${res.status}`)
  const blob = await res.blob()
  const cd = res.headers.get('Content-Disposition') ?? ''
  const match = cd.match(/filename[*]?=(?:UTF-8''|"?)([^";\r\n]+)/i)
  await _triggerBlobDownload(blob, match?.[1]?.trim() ?? 'rechnung.pdf')
}

// --- Dokumentverlauf (Issue #596) ---
export type VerlaufArt =
  | 'ausgegeben' | 'gedruckt' | 'pdf' | 'mail_gesendet' | 'mail_uebergeben'
  | 'mahnung_gesendet' | 'mahnung_uebergeben' | 'mahnung_gedruckt'
  | 'erinnerung_gesendet' | 'erinnerung_uebergeben'  // Issue #701, nur Angebote
export type VerlaufKanal = 'druck' | 'smtp' | 'thunderbird' | 'mailprogramm' | 'unbekannt'
export type VerlaufEintrag = {
  id: number
  zeitpunkt: string
  art: VerlaufArt
  kanal: VerlaufKanal
  kopie: boolean
  empfaenger: string | null
  betreff: string | null
  rechnung_id: number | null
  mahnung_id: number | null
  rechnungsnummer?: string | null
  dokument_typ?: string | null
  mahnnummer?: string | null
}
type VerlaufMeldung = { art: VerlaufArt; kanal: VerlaufKanal; kopie?: boolean; empfaenger?: string; betreff?: string }
/** Druck/PDF und Übergabe an Thunderbird/Mailprogramm melden (SMTP protokolliert das Backend
 *  selbst). Fehler werden verschluckt – der Verlauf darf Drucken/Mailen nie blockieren. */
export async function meldeVerlauf(rechnungId: number, m: VerlaufMeldung): Promise<void> {
  try {
    await request(`/verlauf/rechnung/${rechnungId}`, { method: 'POST', body: JSON.stringify(m) })
  } catch { /* nur Verlauf */ }
}
export async function meldeMahnungVerlauf(mahnungId: number, m: VerlaufMeldung): Promise<void> {
  try {
    await request(`/verlauf/mahnung/${mahnungId}`, { method: 'POST', body: JSON.stringify(m) })
  } catch { /* nur Verlauf */ }
}
export const getPartnerVerlauf = (art: 'kunde' | 'lieferant', id: number) =>
  request<VerlaufEintrag[]>(`/verlauf/${art}/${id}`)

// --- Nummernkreise ---
export type Nummernkreis = {
  id: number
  bezeichnung: string
  typ: string
  format: string
  naechste_nr: number
  reset_jaehrlich: boolean
  letztes_jahr: number | null
  aktiv: boolean
  vorschau: string | null
}
export const getNummernkreise = () => request<Nummernkreis[]>('/nummernkreise')
export const updateNummernkreis = (id: number, data: Partial<Nummernkreis>) =>
  request<Nummernkreis>(`/nummernkreise/${id}`, { method: 'PUT', body: JSON.stringify(data) })
export const getNummernkreisVorschau = (id: number, format: string) =>
  request<{ vorschau: string }>(`/nummernkreise/vorschau/${id}?format=${encodeURIComponent(format)}`)

// --- Belege ---
export type Beleg = {
  id: number
  dateiname: string
  original_name: string
  mime_type: string | null
  dateigroesse: number | null
  sha256: string | null
  hochgeladen_am: string
  pdfa_verfuegbar: boolean
}

export async function uploadBeleg(rechnungId: number, datei: File): Promise<Beleg> {
  const base = await getBaseUrl()
  const form = new FormData()
  form.append('datei', datei)
  const res = await apiFetch(`${base}/rechnungen/${rechnungId}/beleg`, { method: 'POST', body: form })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'Beleg-Upload fehlgeschlagen')
  }
  return res.json()
}

export async function getBelegUrl(rechnungId: number): Promise<string> {
  const base = await getBaseUrl()
  return `${base}/rechnungen/${rechnungId}/beleg`
}

/** Issue #598: lesbare Ansicht einer E-Rechnung (PDF) – pfad z. B. `/rechnungen/12/beleg/ansicht` */
export async function getEInvoiceAnsichtUrl(pfad: string): Promise<string> {
  return `${await getBaseUrl()}${pfad}`
}

/** Issue #598: ist die Datei eine XML-E-Rechnung? (MIME-Typ oder Dateiendung) */
export function istXmlDatei(mime?: string | null, name?: string | null): boolean {
  return !!(mime && /xml/i.test(mime)) || !!(name && /\.xml$/i.test(name))
}

export async function getBelegPdfaUrl(rechnungId: number): Promise<string> {
  const base = await getBaseUrl()
  return `${base}/rechnungen/${rechnungId}/beleg?version=pdfa`
}

export const deleteBeleg = (rechnungId: number) =>
  request<void>(`/rechnungen/${rechnungId}/beleg`, { method: 'DELETE' })

// --- Beleg-Anhänge am Journal (Issue #310) --- eigene Route "/anhang" statt "/beleg",
// da unter "/journal/{id}/beleg" bereits der druckbare HTML-Beleg (getJournalBelegUrl
// oben) liegt - das waere sonst eine Namens-/Routenkollision.
export async function uploadJournalAnhang(eintragId: number, datei: File): Promise<Beleg> {
  const base = await getBaseUrl()
  const form = new FormData()
  form.append('datei', datei)
  const res = await apiFetch(`${base}/journal/${eintragId}/anhang`, { method: 'POST', body: form })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'Beleg-Upload fehlgeschlagen')
  }
  return res.json()
}

export async function getJournalAnhangUrl(eintragId: number, anhangId?: number): Promise<string> {
  const base = await getBaseUrl()
  return `${base}/journal/${eintragId}/anhang${anhangId ? `?anhang_id=${anhangId}` : ''}`
}

// Issue #568 Stufe 2: mehrere Belege je Buchung
export type JournalAnhang = Beleg & { anhang_id: number }
export const deleteJournalEinzelAnhang = (eintragId: number, anhangId: number) =>
  request<void>(`/journal/${eintragId}/anhang/${anhangId}`, { method: 'DELETE' })
/** Alle Belege einer Buchung - fällt auf den einzelnen Beleg zurück (Altbestand). */
export function journalBelege(e: Pick<JournalEintrag, 'belege_anhaenge' | 'beleg'>): JournalAnhang[] {
  if (e.belege_anhaenge?.length) return e.belege_anhaenge
  return e.beleg ? [{ ...e.beleg, anhang_id: 0 }] : []
}

// Split-Buchungen sind ab Erstellung immutable (kein 5-Minuten-Fenster) - Beleg muss daher
// vorab hochgeladen und die zurückgegebene id beim Anlegen mitgeschickt werden.
export async function uploadJournalAnhangVorab(datei: File): Promise<Beleg> {
  const base = await getBaseUrl()
  const form = new FormData()
  form.append('datei', datei)
  const res = await apiFetch(`${base}/journal/anhang-vorab`, { method: 'POST', body: form })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'Beleg-Upload fehlgeschlagen')
  }
  return res.json()
}

export const deleteJournalAnhang = (eintragId: number) =>
  request<void>(`/journal/${eintragId}/anhang`, { method: 'DELETE' })

export type AnalysePosition = {
  beschreibung: string
  menge: string
  einheit: string
  netto: string
  ust_satz: string
  artikel_nr?: string
}

export type AnalyseFelder = {
  externe_belegnr?: string
  datum?: string
  faellig_am?: string
  leistung_von?: string   // Issue #663: Lieferdatum bzw. Beginn des Leistungszeitraums aus der E-Rechnung
  leistung_bis?: string
  gesamt_netto?: string
  gesamt_ust?: string
  gesamt_brutto?: string
  ust_satz?: string
  lieferant_name?: string
  lieferant_ust_id?: string
  lieferant_email?: string
  lieferant_strasse?: string
  lieferant_plz?: string
  lieferant_ort?: string
  konfidenz?: Record<string, 'ok' | 'warnung' | 'fehlt'>
}

export type LieferantVorschlag = {
  id: number
  name: string
  score: number
}

export type AnalyseErgebnis = {
  format: 'zugferd' | 'xrechnung' | 'pdf' | 'unbekannt' | string
  felder: AnalyseFelder
  positionen: AnalysePosition[]
  warnungen: string[]
  positionen_modus?: 'netto' | 'brutto'
  temp_url?: string
  lieferant_vorschlaege?: LieferantVorschlag[]
  /** E-Rechnung ist eine Gutschrift (Art 381 / UBL CreditNote) – nicht als Rechnung übernehmen */
  ist_gutschrift?: boolean
  /** Issue #658: Rechnungsnummer, auf die sich die Gutschrift laut E-Rechnung bezieht */
  gutschrift_bezug?: string | null
  /** Eingangsrechnungen des Lieferanten, zu denen die Gutschrift gehören kann (Treffer = nur eine) */
  gutschrift_ziele?: GutschriftZiel[]
}

export type GutschriftZiel = {
  id: number
  nummer: string
  datum: string
  brutto: string
  restbetrag: string
  treffer: boolean
}

/** Liest eine ausgewählte Datei vollständig in den Speicher. Chromium/WebView2 liest eine
 *  per Dateiauswahl gewählte Datei erst beim Hochladen von der Platte und bricht dabei bei
 *  Netzlaufwerken (SMB) oft mit „Failed to fetch“ ab (net::ERR_UPLOAD_FILE_CHANGED, weil der
 *  Server den Änderungszeitstempel anders meldet als bei der Auswahl). Eine Kopie im Speicher
 *  umgeht das – und wird auch für den späteren Beleganhang weiterverwendet. */
export async function dateiInSpeicher(datei: File): Promise<File> {
  try {
    const inhalt = await datei.arrayBuffer()
    return new File([inhalt], datei.name, { type: datei.type, lastModified: datei.lastModified })
  } catch {
    throw new Error(`„${datei.name}“ konnte nicht gelesen werden. Liegt die Datei auf einem Netzlaufwerk, prüfe ob es erreichbar ist – oder kopiere sie zuerst auf deinen Rechner.`)
  }
}

export async function analysiereRechnung(datei: File): Promise<AnalyseErgebnis> {
  const base = await getBaseUrl()
  const form = new FormData()
  form.append('datei', datei)
  const res = await apiFetch(`${base}/rechnungen/analysieren`, { method: 'POST', body: form })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'Analyse fehlgeschlagen')
  }
  return res.json()
}

/** Issue #658: Gutschrift-Entwurf zu einer Eingangsrechnung aus der E-Rechnung des Lieferanten */
export async function gutschriftImportieren(rechnungId: number, datei: File): Promise<Rechnung> {
  const base = await getBaseUrl()
  const form = new FormData()
  form.append('datei', datei)
  const res = await apiFetch(`${base}/rechnungen/${rechnungId}/gutschrift-import`, { method: 'POST', body: form })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'Gutschrift konnte nicht erstellt werden')
  }
  return res.json()
}

const _DROP_MIME: Record<string, string> = {
  pdf: 'application/pdf', xml: 'application/xml', csv: 'text/csv', txt: 'text/plain', zip: 'application/zip',
}

/** Security-Audit F5: Datei aus einem Drag & Drop in die Desktop-App (tauri://drag-drop liefert
 *  nur Pfade). Tauri liest sie – nur Pfade aus dem letzten echten Drop –, danach geht sie wie eine
 *  ausgewählte Datei per Upload ans Backend. Das Backend nimmt selbst keine Dateipfade an. */
export async function leseGedroppteDatei(pfad: string): Promise<File> {
  const name = pfad.replace(/\\/g, '/').split('/').pop() || 'datei'
  const endung = name.split('.').pop()?.toLowerCase() ?? ''
  try {
    const daten = await invoke<ArrayBuffer>('lese_gedroppte_datei', { pfad })
    return new File([daten], name, { type: _DROP_MIME[endung] ?? 'application/octet-stream' })
  } catch (e) {
    throw new Error(`„${name}“ konnte nicht gelesen werden: ${e instanceof Error ? e.message : String(e)}`, { cause: e })
  }
}

// --- Rechnungen ---
export type Rechnungsposition = {
  id: number
  artikel_id: number | null
  artikel_typ: string | null
  kategorie_id: number | null
  position_nr: number
  beschreibung: string
  menge: string
  einheit: string
  netto: string
  ust_satz: string
  ust_betrag: string
  brutto: string
  differenzbesteuerung: boolean
  rabatt_prozent?: string
  rabatt_betrag?: string | null  // Issue #713: € auf die ganze Position
  artikelcode: string | null
  abschlag_rechnung_id?: number | null
  leistungsdatum?: string | null  // Issue #594
}

export type RechnungspositionCreate = {
  beschreibung: string
  menge?: string
  einheit?: string
  netto: string
  ust_satz: string
  artikel_id?: number
  kategorie_id?: number
  differenzbesteuerung?: boolean
  rabatt_prozent?: number
  rabatt_betrag?: number  // Issue #713
  abschlag_rechnung_id?: number
  leistungsdatum?: string  // Issue #594: Leistungsdatum der Position (JJJJ-MM-TT)
}

export type RechnungsKettenGlied = {
  id: number
  rechnungsnummer: string | null
  ist_entwurf: boolean
  storniert: boolean
  zahlungsstatus: string
  ist_aktuell: boolean
}

export type ZahlungKompakt = {
  id: number
  belegnr: string
  beschreibung: string
  datum: string
  brutto_betrag: string
  art: 'Einnahme' | 'Ausgabe'
  zahlungsart: string
  gruppe_id?: number | null
  rechnung_id?: number | null
  storniert?: boolean
  ist_storno?: boolean
}

export type Rechnung = {
  id: number
  typ: 'eingang' | 'ausgang'
  rechnungsnummer: string | null
  datum: string
  leistung_von: string | null
  leistung_bis: string | null
  faellig_am: string | null
  kunde_id: number | null
  kunde_name: string | null
  kunde_email: string | null
  kunde_email_cc?: string | null  // Issue #720
  kunde_zugferd_aktiv: boolean
  /** Issue #530: öffentlicher Auftraggeber – Original ist die XRechnung-XML */
  kunde_oeffentlich?: boolean
  lieferant_id: number | null
  lieferant_name: string | null
  lieferant_email: string | null
  partner_freitext: string | null
  partner_strasse: string | null
  partner_hausnummer: string | null
  partner_plz: string | null
  partner_ort: string | null
  partner_land: string | null
  kategorie_id: number | null
  netto_gesamt: string
  ust_gesamt: string
  brutto_gesamt: string
  bezahlt: boolean
  bezahlt_betrag: string
  zahlungsstatus: 'offen' | 'teilweise' | 'bezahlt' | 'uneinbringlich'
  mahnstufe_aktuell: number
  zahlungsdatum: string | null
  notizen: string | null
  externe_belegnr: string | null
  import_quelle?: string | null
  altsystem_mahnstufe?: number            // Migration 196: im Altsystem bereits gemahnt bis Stufe
  altsystem_gemahnt_am?: string | null
  kunden_bestellnummer?: string | null
  bemerkung_erechnung?: string | null
  positionen: Rechnungsposition[]
  zahlungen: ZahlungKompakt[]
  zahlungen_kette: ZahlungKompakt[]
  beleg: Beleg | null
  skonto_prozent: number | null
  skonto_tage: number | null
  ist_entwurf: boolean
  ausgegeben: boolean
  ausgegeben_am: string | null
  // Issue #596: Druck-/Versandverlauf
  verlauf?: VerlaufEintrag[]
  letzter_versand?: VerlaufEintrag | null
  immutable: boolean
  storniert: boolean
  storno_grund: string | null
  storno_datum: string | null
  ausfall_datum: string | null  // Forderungsausfall (uneinbringlich), Issue #497
  storno_rechnungsnummer: string | null
  ersatzrechnung_id: number | null
  ersatzrechnung_nr: string | null
  ersatz_fuer_rechnung_id: number | null
  ersatz_fuer_rechnung_nr: string | null
  rechnungs_kette: RechnungsKettenGlied[]
  dokument_typ: string
  gutschrift_zu_rechnung_id: number | null
  gutschrift_zu_rechnung_nr: string | null
  verrechnet_in_rechnung_id?: number | null
  verrechnet_in_rechnung_nr?: string | null
  verrechnet_abgeschlossen?: boolean  // Issue #657: Schlussrechnung finalisiert
  lieferschein_zu_rechnung_id: number | null
  lieferschein_rechnung_ist_entwurf: boolean | null
  lieferschein_zu_rechnung_nr: string | null
  hat_lieferschein: boolean
  lieferschein_anzahl: number
  linked_lieferschein_id: number | null
  linked_lieferschein_nr: string | null
  lieferadresse_id: number | null
  lieferadresse_text: string | null
  empfaenger_adresse_id: number | null  // Issue #495: Standort im Adressfeld
  angebot_status: string | null
  gueltig_bis: string | null
  dokumentenpaket_id: number | null
  rechnung_zu_angebot_id: number | null
  rechnung_zu_angebot_nr: string | null
  lieferschein_zu_angebot_id: number | null
  lieferschein_zu_angebot_nr: string | null
  proforma_zu_angebot_id: number | null
  proforma_zu_angebot_nr: string | null
  rechnung_zu_proforma_id: number | null
  rechnung_zu_proforma_nr: string | null
  angebot_zu_proforma_id: number | null
  angebot_zu_proforma_nr: string | null
  // Aufträge
  auftrag_status: string | null
  auftrag_zu_angebot_id: number | null
  auftrag_zu_angebot_nr: string | null
  rechnung_zu_auftrag_id: number | null
  rechnung_zu_auftrag_nr: string | null
  lieferschein_zu_auftrag_id: number | null
  lieferschein_zu_auftrag_nr: string | null
  proforma_zu_auftrag_id: number | null
  proforma_zu_auftrag_nr: string | null
  angebot_zu_auftrag_id: number | null
  angebot_zu_auftrag_nr: string | null
  herkunft_angebot_id: number | null
  herkunft_angebot_nr: string | null
  herkunft_auftrag_id: number | null
  herkunft_auftrag_nr: string | null
  herkunft_proforma_id: number | null
  herkunft_proforma_nr: string | null
  // Issue #597: Abschlagsrechnung aus Angebot/Auftrag
  abschlag_zu_dokument_id?: number | null
  abschlag_zu_dokument_nr?: string | null
  abschlag_zu_dokument_typ?: string | null
  abschlaege?: AbschlagKompakt[]
  erstellt_am: string
  aktualisiert_am: string
  rabatt_prozent: string
  rabatt_betrag: string | null
  eingabemodus: 'netto' | 'brutto'
  einleitungstext: string | null
  schlusstext: string | null
  ist_reverse_charge: boolean
  ist_eu_lieferung: boolean
  ist_drittland_leistung: boolean
  ist_ausfuhrlieferung: boolean
  steuerfrei_4?: boolean  // Issue #492
  ist_rc_inland?: boolean  // Migration 221
  aufteilung_prozent?: string | null  // Issue #503/#617
  aufteilung_kategorie_id?: number | null
}

export type RechnungCreate = {
  typ: 'eingang' | 'ausgang'
  // Datenübernahme: außerhalb von RechnungsFee erstellte Ausgangsrechnung (Sperre wie CSV-Import)
  extern_erstellt?: boolean
  rechnungsnummer?: string
  datum: string
  leistung_von?: string
  leistung_bis?: string
  faellig_am?: string | null
  kunde_id?: number
  lieferant_id?: number
  partner_freitext?: string
  partner_strasse?: string
  partner_hausnummer?: string
  partner_plz?: string
  partner_ort?: string
  partner_land?: string
  kategorie_id?: number
  notizen?: string | null
  einleitungstext?: string | null
  schlusstext?: string | null
  externe_belegnr?: string
  kunden_bestellnummer?: string
  bemerkung_erechnung?: string | null
  ist_entwurf?: boolean
  skonto_prozent?: number | null
  skonto_tage?: number | null
  dokument_typ?: 'Rechnung' | 'Gutschrift' | 'Lieferschein' | 'Angebot' | 'Proforma' | 'Auftrag' | 'Abschlagsrechnung'
  gueltig_bis?: string
  dokumentenpaket_id?: number | null
  lieferadresse_id?: number | null
  empfaenger_adresse_id?: number | null
  ist_reverse_charge?: boolean
  ist_eu_lieferung?: boolean
  ist_drittland_leistung?: boolean
  ist_ausfuhrlieferung?: boolean
  steuerfrei_4?: boolean  // Issue #492
  ist_rc_inland?: boolean  // Migration 221
  aufteilung_prozent?: number  // Issue #503/#617: nur Eingang, 0 = keine
  aufteilung_kategorie_id?: number | null  // leer = Privatentnahme
  positionen: RechnungspositionCreate[]
  rabatt_prozent?: number
  rabatt_betrag?: number
  eingabemodus?: 'netto' | 'brutto'
  netto_gesamt_override?: string
  ust_gesamt_override?: string
  brutto_gesamt_override?: string
}

export type SammelrechnungCreate = {
  lieferschein_ids: number[]
  datum: string
  leistung_von?: string
  leistung_bis?: string
  faellig_am?: string
  notizen?: string
}

export type RechnungUpdate = Partial<RechnungCreate>

export type ZahlungSplitPosition = {
  kategorie_id: number
  betrag: string
  beschreibung: string
  position_id?: number   // USt-Satz der Position statt Kategorie-Standardsatz (Issue #486)
}

export type BarZahlungCreate = {
  betrag?: string
  datum: string
  zahlungsart: 'Bar' | 'Karte' | 'PayPal' | 'Bank' | 'Keine' | 'Privat'  // Privat: Issue #470
  konto_id?: number  // Issue #670: Zahlungskonto, nur wenn gewählt
  beschreibung?: string
  kategorie_id?: number
  split?: ZahlungSplitPosition[]
  skonto_betrag?: string
  aufteilung?: { schluessel: string; betrag: string }[]  // Issue #622: nur Ausgangsrechnungen
}

/** Issue #622: Buchungsgruppe einer Ausgangsrechnung (USt-Satz bzw. Satz + Kategorie) mit
 *  offenem Betrag und Vorschlag der automatischen Verteilung für den Zahlungsbetrag. */
export type ZahlungsGruppe = {
  schluessel: string
  bezeichnung: string
  ust_satz: number
  brutto: string
  offen: string
  vorschlag: string
}

export type BarZahlungResult = {
  journaleintrag_id: number
  journaleintrag_belegnr: string
  // Anteil des gezahlten Betrags, der gegen offene Mahngebühr/Verzugszinsen verrechnet wurde
  mahngebuehr_verrechnet: string
  // Anteil, der als Kundenguthaben erfasst wurde (Journal wird auf den Restbetrag gekappt)
  kundenguthaben_betrag: string
  rechnung: Rechnung
}

export const getRechnungen = (filter?: {
  typ?: 'eingang' | 'ausgang'
  zahlungsstatus?: string[]
  monat?: string
  datum_von?: string
  datum_bis?: string
  kunde_id?: number
  lieferant_id?: number
  dokument_typ?: string
  kette_von_id?: number
}) => request<Rechnung[]>(`/rechnungen${toQuery(filter ?? {})}`)

export const getLieferscheine = (filter?: { kunde_id?: number }) =>
  request<Rechnung[]>(`/rechnungen${toQuery({ dokument_typ: 'Lieferschein', ...filter })}`)

export const getAngebote = () =>
  request<Rechnung[]>('/rechnungen' + toQuery({ dokument_typ: 'Angebot' }))

export const rechnungAusAngebot = (angebotId: number) =>
  request<Rechnung>(`/rechnungen/${angebotId}/rechnung-aus-angebot`, { method: 'POST' })

export const lieferscheinAusAngebot = (angebotId: number) =>
  request<Rechnung>(`/rechnungen/${angebotId}/lieferschein-aus-angebot`, { method: 'POST' })

export const angebotStatusSetzen = (angebotId: number, status: string) =>
  request<Rechnung>(`/rechnungen/${angebotId}/angebot-status`, {
    method: 'PATCH',
    body: JSON.stringify({ status }),
  })

// Issue #701: Angebotsfrist verlängern (abgelaufenes Angebot wird wieder offen)
export const angebotVerlaengern = (angebotId: number, gueltigBis: string) =>
  request<Rechnung>(`/rechnungen/${angebotId}/gueltig-bis`, {
    method: 'PATCH',
    body: JSON.stringify({ gueltig_bis: gueltigBis }),
  })

// --- Aufträge ---
export const getAuftraege = () =>
  request<Rechnung[]>('/rechnungen/auftraege')

export const auftragErstellen = (data: RechnungCreate) =>
  request<Rechnung>('/rechnungen/auftraege', { method: 'POST', body: JSON.stringify(data) })

export const auftragAusAngebot = (angebotId: number) =>
  request<Rechnung>(`/rechnungen/${angebotId}/auftrag-aus-angebot`, { method: 'POST' })

export interface AbschlagKompakt {
  id: number
  rechnungsnummer: string | null
  datum: string
  brutto_gesamt: string
  bezahlt_betrag: string
  zahlungsstatus: string | null
  ist_entwurf: boolean
  storniert: boolean
  verrechnet_in_rechnung_id: number | null
}

/** Issue #597: Abschlagsrechnung (Entwurf) über Prozent oder Bruttobetrag eines Angebots/Auftrags */
export const abschlagAusDokument = (dokId: number, daten: { prozent?: number; betrag?: number }) =>
  request<Rechnung>(`/rechnungen/${dokId}/abschlag-aus-dokument`, { method: 'POST', body: JSON.stringify(daten) })

export const rechnungAusAuftrag = (auftragId: number) =>
  request<Rechnung>(`/rechnungen/${auftragId}/rechnung-aus-auftrag`, { method: 'POST' })

export const lieferscheinAusAuftrag = (auftragId: number) =>
  request<Rechnung>(`/rechnungen/${auftragId}/lieferschein-aus-auftrag`, { method: 'POST' })

export const proformaAusAuftrag = (auftragId: number) =>
  request<Rechnung>(`/rechnungen/${auftragId}/proforma-aus-auftrag`, { method: 'POST' })

export const auftragStatusSetzen = (auftragId: number, status: string) =>
  request<Rechnung>(`/rechnungen/${auftragId}/auftrag-status`, {
    method: 'POST',
    body: JSON.stringify({ status }),
  })

export const getProformas = () =>
  request<Rechnung[]>('/rechnungen' + toQuery({ dokument_typ: 'Proforma' }))

export const proformaAusAngebot = (angebotId: number) =>
  request<Rechnung>(`/rechnungen/${angebotId}/proforma-aus-angebot`, { method: 'POST' })

export const rechnungAusProforma = (proformaId: number, zahlung: { zahlungsart: string; bezahlt_am: string }) =>
  request<Rechnung>(`/rechnungen/${proformaId}/rechnung-aus-proforma`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(zahlung),
  })

export const rechnungAusLieferschein = (lsId: number) =>
  request<Rechnung>(`/rechnungen/${lsId}/rechnung-erstellen`, { method: 'POST' })

export const sammelrechnungErstellen = (data: SammelrechnungCreate) =>
  request<Rechnung>('/rechnungen/sammelrechnung', { method: 'POST', body: JSON.stringify(data) })

export const lieferscheinAusRechnung = (rechnungId: number) =>
  request<Rechnung>(`/rechnungen/${rechnungId}/lieferschein-erstellen`, { method: 'POST' })

export const getOffeneRechnungen = () => request<Rechnung[]>('/rechnungen/offene')
export const getFaelligeRechnungen = (tage = 7) => request<Rechnung[]>(`/rechnungen/faellig?tage=${tage}`)
// Issue #419 Phase 2b: bezahlt_je_satz ist die tatsächlich gezahlte (nicht die in Rechnung
// gestellte) Summe je USt-Satz dieser Abschlagsrechnung - Grundlage für den Abzug.
export type SatzBetrag = { ust_satz: string; brutto: string }
export type OffenerAbschlag = Rechnung & { bezahlt_je_satz: SatzBetrag[] }
export const getOffeneAbschlaege = (kundeId: number, leistungVon?: string, leistungBis?: string) =>
  request<OffenerAbschlag[]>(`/rechnungen/offene-abschlaege${toQuery({ kunde_id: kundeId, leistung_von: leistungVon, leistung_bis: leistungBis })}`)
export const getUeberzahlungen = () => request<Rechnung[]>('/rechnungen/ueberzahlungen')
export const ueberzahlungAnerkennen = (rechnungId: number) =>
  request<Rechnung>(`/rechnungen/${rechnungId}/ueberzahlung-anerkannt`, { method: 'PATCH' })

// ---------------------------------------------------------------------------
// Dokumentenpakete
// ---------------------------------------------------------------------------

export interface PaketDatei {
  id: number
  beleg_id: number
  bezeichnung: string | null
  sort_order: number
  original_name: string
  mime_type: string | null
  dateigroesse: number | null
}

export interface DokumentenPaket {
  id: number
  name: string
  beschreibung: string | null
  aktiv: boolean
  erstellt_am: string
  dateien: PaketDatei[]
}

export const getDokumentenPakete = () =>
  request<DokumentenPaket[]>('/dokumentenpakete')

export const getDokumentenPaket = (id: number) =>
  request<DokumentenPaket>(`/dokumentenpakete/${id}`)

export const createDokumentenPaket = (data: { name: string; beschreibung?: string }) =>
  request<DokumentenPaket>('/dokumentenpakete', { method: 'POST', body: JSON.stringify(data) })

export const updateDokumentenPaket = (id: number, data: { name?: string; beschreibung?: string; aktiv?: boolean }) =>
  request<DokumentenPaket>(`/dokumentenpakete/${id}`, { method: 'PUT', body: JSON.stringify(data) })

export const deleteDokumentenPaket = (id: number) =>
  request<void>(`/dokumentenpakete/${id}`, { method: 'DELETE' })

export const uploadPaketDatei = (paketId: number, datei: File, bezeichnung?: string) => {
  const fd = new FormData()
  fd.append('datei', datei)
  if (bezeichnung) fd.append('bezeichnung', bezeichnung)
  return request<DokumentenPaket>(`/dokumentenpakete/${paketId}/dateien`, { method: 'POST', body: fd })
}

export const updatePaketDatei = (paketId: number, eintragId: number, data: { bezeichnung?: string; sort_order?: number }) =>
  request<DokumentenPaket>(`/dokumentenpakete/${paketId}/dateien/${eintragId}`, { method: 'PUT', body: JSON.stringify(data) })

/** Reihenfolge der Dokumente im Paket speichern (vollständige ID-Liste, Issue #524). */
export const updatePaketReihenfolge = (paketId: number, eintragIds: number[]) =>
  request<DokumentenPaket>(`/dokumentenpakete/${paketId}/reihenfolge`, { method: 'PUT', body: JSON.stringify({ eintrag_ids: eintragIds }) })

export const deletePaketDatei = (paketId: number, eintragId: number) =>
  request<DokumentenPaket>(`/dokumentenpakete/${paketId}/dateien/${eintragId}`, { method: 'DELETE' })

export const getPaketDateiUrl = async (paketId: number, eintragId: number): Promise<string> => {
  const base = await getApiBase()
  return `${base}/dokumentenpakete/${paketId}/dateien/${eintragId}/download`
}

/** Alle Dateien des Pakets als ein zusammengefügtes PDF (Vorschau/Druck, Issue #477). */
export const getPaketVorschauUrl = async (paketId: number, paketName: string): Promise<string> => {
  const base = await getApiBase()
  return mitDateiname(`${base}/dokumentenpakete/${paketId}/vorschau`, `Dokumentenpaket_${paketName}`)
}

/** Paket-Vorschau direkt am Angebot/Auftrag öffnen – dort ist nur die Paket-ID bekannt. */
export const oeffnePaketVorschau = async (paketId: number): Promise<void> => {
  const paket = await getDokumentenPaket(paketId)
  await openUrl(await getPaketVorschauUrl(paket.id, paket.name))
}

export const getRechnung = (id: number) => request<Rechnung>(`/rechnungen/${id}`)

/** Issue #669: enthält die PDF tatsächlich die E-Rechnung (XML)? Sonst steht in grund, warum nicht. */
export interface ZugferdStatus { aktiv: boolean; ok: boolean; grund: string | null }
export const getZugferdStatus = (id: number) => request<ZugferdStatus>(`/rechnungen/${id}/zugferd-status`)

/** Issue #464: Steuerfall der letzten Ausgangsrechnung eines Kunden (wird bei neuen Rechnungen übernommen). */
export type LetzterSteuerfall = {
  ist_reverse_charge: boolean
  ist_eu_lieferung: boolean
  ist_drittland_leistung: boolean
  ist_ausfuhrlieferung: boolean
}
export const getLetzterSteuerfall = (kundeId: number) =>
  request<LetzterSteuerfall>(`/rechnungen/letzter-steuerfall?kunde_id=${kundeId}`)

// Vorschau (Issue #332): berechnet Positions-/Kopfsummen ohne zu speichern - nutzt im Backend
// exakt dieselbe Funktion wie createRechnung/updateRechnung. Das Formular soll selbst nicht mehr
// rechnen, nur noch anzeigen was der Server zurückgibt.
export type RechnungVorschauRequest = {
  typ?: 'eingang' | 'ausgang'
  positionen: RechnungspositionCreate[]
  kategorie_id?: number  // Issue #459: Fallback-Kategorie für die Reverse-Charge-Erkennung
  eingabemodus: 'netto' | 'brutto'
  rabatt_prozent?: number
  rabatt_betrag?: number
  ist_reverse_charge?: boolean
  ist_eu_lieferung?: boolean
  ist_drittland_leistung?: boolean
  ist_ausfuhrlieferung?: boolean
  steuerfrei_4?: boolean  // Issue #492
  ist_rc_inland?: boolean  // Migration 221
}
export type RechnungVorschauPosition = {
  ust_satz: string
  ust_betrag: string
  brutto: string
  netto_eff: string
}
export type RechnungVorschau = {
  positionen: RechnungVorschauPosition[]
  netto_gesamt: string
  ust_gesamt: string
  brutto_gesamt: string
}
export const rechnungVorschau = (data: RechnungVorschauRequest) =>
  request<RechnungVorschau>('/rechnungen/vorschau', { method: 'POST', body: JSON.stringify(data) })

export const createRechnung = (data: RechnungCreate) =>
  request<Rechnung>('/rechnungen', { method: 'POST', body: JSON.stringify(data) })

export const updateRechnung = (id: number, data: RechnungUpdate) =>
  request<Rechnung>(`/rechnungen/${id}`, { method: 'PUT', body: JSON.stringify(data) })

export const deleteRechnung = (id: number) =>
  request<void>(`/rechnungen/${id}`, { method: 'DELETE' })

export const getZahlungAufteilung = (id: number, betrag: string) =>
  request<ZahlungsGruppe[]>(`/rechnungen/${id}/zahlung-aufteilung?betrag=${encodeURIComponent(betrag)}`)
export const barZahlungErstellen = (id: number, data: BarZahlungCreate) =>
  request<BarZahlungResult>(`/rechnungen/${id}/zahlung-bar`, {
    method: 'POST',
    body: JSON.stringify(data),
  })

export const getRechnungZahlungen = (id: number) =>
  request<ZahlungKompakt[]>(`/rechnungen/${id}/zahlungen`)

export const stornoRechnung = (id: number, grund: string) =>
  request<Rechnung>(`/rechnungen/${id}/storno`, { method: 'POST', body: JSON.stringify({ grund }) })

export const forderungsausbuchenRechnung = (id: number) =>
  request<Rechnung>(`/rechnungen/${id}/forderungsausfall`, { method: 'POST' })

export const createGutschrift = (id: number) =>
  request<Rechnung>(`/rechnungen/${id}/gutschrift`, { method: 'POST' })

export type GutschriftVerrechnenResult = {
  gutschrift: Rechnung
  rechnung: Rechnung
  betrag: string
}

export const gutschriftVerrechnen = (gutschriftId: number, rechnungId: number) =>
  request<GutschriftVerrechnenResult>(`/rechnungen/${gutschriftId}/verrechnen`, {
    method: 'POST',
    body: JSON.stringify({ rechnung_id: rechnungId }),
  })

export const ersatzrechnungErstellen = (id: number) =>
  request<Rechnung>(`/rechnungen/${id}/ersatzrechnung`, { method: 'POST' })
// Issue #560: neue Rechnung (Entwurf) nach dem Muster einer bestehenden
export const rechnungDuplizieren = (id: number, mitPositionen: boolean) =>
  request<Rechnung>(`/rechnungen/${id}/duplizieren?mit_positionen=${mitPositionen}`, { method: 'POST' })

export const finalisiereRechnung = (id: number, datumHeute = false) =>
  request<Rechnung>(`/rechnungen/${id}/finalisieren${datumHeute ? '?datum_heute=true' : ''}`, { method: 'POST' })

export const markiereRechnungAusgegeben = (id: number) =>
  request<Rechnung>(`/rechnungen/${id}/ausgegeben`, { method: 'POST' })

// Datenübernahme: „extern erstellt" nachträglich setzen/entfernen (nur vor erster Ausgabe)
export const setzeRechnungExternErstellt = (id: number, extern_erstellt: boolean) =>
  request<Rechnung>(`/rechnungen/${id}/extern-erstellt`, { method: 'POST', body: JSON.stringify({ extern_erstellt }) })

export async function getRechnungPdf(id: number): Promise<Blob> {
  const base = await getBaseUrl()
  const res = await apiFetch(`${base}/rechnungen/${id}/pdf`)
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'PDF-Export fehlgeschlagen')
  }
  return res.blob()
}

export async function getRechnungZugferd(id: number): Promise<Blob> {
  const base = await getBaseUrl()
  const res = await apiFetch(`${base}/rechnungen/${id}/zugferd`)
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'ZUGFeRD-Export fehlgeschlagen')
  }
  return res.blob()
}

/** Issue #530: URL der XRechnung-XML (öffentliche Auftraggeber) – auch für Thunderbird-Anhänge. */
export async function getXRechnungUrl(id: number): Promise<string> {
  return `${await getBaseUrl()}/rechnungen/${id}/xrechnung`
}

/** XRechnung-XML speichern (Speichern-Dialog); Backend-Meldung (z. B. fehlende Pflichtangabe) als Fehlertext. */
/** Issue #610: angehängten Beleg (Original) als Datei speichern */
export async function speichereBeleg(rechnungId: number, dateiname: string): Promise<void> {
  const res = await apiFetch(await getBelegUrl(rechnungId))
  if (!res.ok) throw new Error('Beleg konnte nicht geladen werden')
  await speichereBlob(await res.blob(), dateiname)
}

export async function speichereXRechnung(id: number, rechnungsnummer: string | null): Promise<void> {
  const res = await apiFetch(await getXRechnungUrl(id))
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'XRechnung konnte nicht erzeugt werden')
  }
  const nr = (rechnungsnummer ?? String(id)).replace(/[/ ]/g, '_')
  await speichereBlob(await res.blob(), `XRechnung_${nr}.xml`)
}

// --- Artikelstamm ---
export type ArtikelTyp = 'artikel' | 'dienstleistung' | 'fremdleistung'

export type ArtikelGruppe = {
  id: number
  typ: ArtikelTyp
  name: string
  aktiv: boolean
  artikel_anzahl: number
}

export type Artikel = {
  id: number
  artikelnummer: string
  typ: ArtikelTyp
  bezeichnung: string
  einheit: string
  steuersatz: string
  vk_brutto: string
  vk_netto: string
  vk_eingabe: string
  ek_netto: string | null
  ek_brutto: string | null
  lieferant_id: number | null
  lieferant: { id: number; firmenname: string; lieferantennummer: string | null } | null
  lieferanten_artikelnr: string | null
  hersteller: string | null
  artikelcode: string | null
  ean?: string | null  // Migration 239
  beschreibung: string | null
  gruppe_id: number | null
  gruppe_obj: { id: number; name: string } | null
  erloes_kategorie_id?: number | null  // Issue #678
  differenzbesteuerung: boolean
  lager_aktiv: boolean
  bestand_aktuell: string
  mindestbestand: string
  minusbestand_erlaubt: boolean
  zusatzfelder?: Zusatzfelder | null  // Migration 222
  aktiv: boolean
  erstellt_am: string
  aktualisiert_am: string
}

export type ArtikelSuche = {
  id: number
  artikelnummer: string
  artikelcode?: string | null  // Issue #562: eigene Artikelnummer
  typ: ArtikelTyp
  bezeichnung: string
  einheit: string
  steuersatz: string
  vk_brutto: string
  vk_netto: string
  ek_brutto: string | null
  differenzbesteuerung: boolean
  erloes_kategorie_id?: number | null  // Issue #678: belegt die Positionskategorie vor
  lieferant_name: string | null
  beschreibung: string | null
  lager_aktiv: boolean
  bestand_aktuell: string
  minusbestand_erlaubt: boolean
}

export type ArtikelRechnungKurz = {
  rechnung_id: number
  rechnungsnummer: string | null
  datum: string
  menge: string
  einheit: string
  vk_brutto: string
  kunde_id: number | null
  kunde_name: string | null
}

export type ArtikelCreate = {
  typ: ArtikelTyp
  bezeichnung: string
  einheit: string
  steuersatz: string
  vk_brutto: string
  vk_netto?: string
  vk_eingabe?: string
  // null = Feld geleert (beim Ändern wird nur übernommen, was mitgeschickt wird)
  ek_netto?: string | null
  lieferant_id?: number | null
  lieferanten_artikelnr?: string | null
  hersteller?: string | null
  artikelcode?: string | null
  ean?: string | null  // Migration 239; null = leeren
  beschreibung?: string | null
  gruppe_id?: number | null
  erloes_kategorie_id?: number | null  // Issue #678; null = automatisch
  differenzbesteuerung?: boolean
  lager_aktiv?: boolean
  bestand_aktuell?: string
  mindestbestand?: string
  minusbestand_erlaubt?: boolean
  zusatzfelder?: Zusatzfelder | null  // Migration 222
}

export type ArtikelUpdate = Partial<ArtikelCreate> & {
  aktiv?: boolean
  /** Grund der Bestandskorrektur – landet als Kommentar an der Lagerbewegung. */
  bestand_kommentar?: string
}

// --- Branchenvorlagen und Formularfelder (Migration 222) ---
export type Zusatzfelder = Record<string, string>
export type FormularBereich = 'kunde' | 'artikel' | 'dienstleistung'
export type FeldTyp = 'text' | 'zahl' | 'datum' | 'auswahl'
export type Formularfeld = {
  id: number
  bereich: FormularBereich
  schluessel: string
  bezeichnung: string
  typ: FeldTyp
  optionen: string[] | null
  pflicht: boolean
  auf_rechnung: boolean
  ausgeblendet: boolean
  sortierung: number
  herkunft: string  // Schlüssel der Branche oder "eigen"
  genutzt: boolean
}
export type Branche = {
  schluessel: string
  name: string
  symbol: string
  berufsbezeichnung: string
  kammer: string | null
  gewerbe: boolean
  bezeichnung_des_gewerbes: string
  steuerbefreiung_4: string | null
  felder: Record<FormularBereich, { schluessel: string; bezeichnung: string; typ: FeldTyp }[]>
}
export type BrancheUebernehmenErgebnis = {
  branche: string
  neue_felder: { bereich: FormularBereich; bezeichnung: string }[]
}
/** Waren haben eigene Felder, eigene und Fremdleistungen gemeinsame (wie utils/zusatzfelder.py) */
export const bereichFuerArtikel = (typ: string): FormularBereich => (typ === 'artikel' ? 'artikel' : 'dienstleistung')
export const getBranchen = () => request<Branche[]>('/branchen')
export const brancheUebernehmen = (schluessel: string, vorschau = false) =>
  request<BrancheUebernehmenErgebnis>(
    `/branchen/${encodeURIComponent(schluessel)}/uebernehmen${vorschau ? '?vorschau=true' : ''}`, { method: 'POST' })
export const getFormularfelder = (bereich?: FormularBereich) =>
  request<Formularfeld[]>(`/formularfelder${toQuery({ bereich })}`)
export const createFormularfeld = (data: {
  bereich: FormularBereich; bezeichnung: string; typ: FeldTyp; optionen?: string[] | null
  pflicht?: boolean; auf_rechnung?: boolean
}) => request<Formularfeld>('/formularfelder', { method: 'POST', body: JSON.stringify(data) })
export const updateFormularfeld = (id: number, data: Partial<Pick<Formularfeld,
  'bezeichnung' | 'typ' | 'optionen' | 'pflicht' | 'auf_rechnung' | 'ausgeblendet' | 'sortierung'>>) =>
  request<Formularfeld>(`/formularfelder/${id}`, { method: 'PUT', body: JSON.stringify(data) })
export const deleteFormularfeld = (id: number) =>
  request<void>(`/formularfelder/${id}`, { method: 'DELETE' })

export const getLagerwarnungListe = () =>
  request<Artikel[]>('/artikel/lagerwarnung/liste')

export const getArtikel = (params?: { aktiv?: boolean; typ?: string }) => {
  const q: Record<string, string | number | undefined> = {}
  if (params?.aktiv !== undefined) q.aktiv = String(params.aktiv)
  if (params?.typ !== undefined) q.typ = params.typ
  return request<Artikel[]>(`/artikel${toQuery(q)}`)
}
export const sucheArtikel = (q: string) =>
  request<ArtikelSuche[]>(`/artikel/suche?q=${encodeURIComponent(q)}`)
export const createArtikel = (data: ArtikelCreate) =>
  request<Artikel>('/artikel', { method: 'POST', body: JSON.stringify(data) })
export const updateArtikel = (id: number, data: ArtikelUpdate) =>
  request<Artikel>(`/artikel/${id}`, { method: 'PUT', body: JSON.stringify(data) })
export const getArtikelRechnungen = (id: number) =>
  request<ArtikelRechnungKurz[]>(`/artikel/${id}/rechnungen`)

// --- Artikel-Verlauf (Bestandsbewegungen mit laufendem Bestand) ---
export type ArtikelVerlaufEintrag = {
  id: number
  datum: string
  art: string
  art_label: string
  menge: string
  bestand_danach: string
  herkunft?: string | null
  herkunft_id?: number | null
  kommentar?: string | null
  storniert: boolean
}

export type ArtikelVerlauf = {
  artikel_id: number
  einheit: string
  von?: string | null
  bis?: string | null
  anfangsbestand: string
  abgang: string
  storno_abgang: string
  korrektur: string
  endbestand: string
  bestand_aktuell: string
  eintraege: ArtikelVerlaufEintrag[]
}

export const getArtikelVerlauf = (
  id: number,
  filter?: { von?: string; bis?: string; art?: string },
) => {
  const p = new URLSearchParams()
  if (filter?.von) p.set('von', filter.von)
  if (filter?.bis) p.set('bis', filter.bis)
  if (filter?.art) p.set('art', filter.art)
  const qs = p.toString()
  return request<ArtikelVerlauf>(`/artikel/${id}/verlauf${qs ? `?${qs}` : ''}`)
}
export const deleteArtikel = (id: number) =>
  request<void>(`/artikel/${id}`, { method: 'DELETE' })
export const archiviereArtikel = (id: number) =>
  request<Artikel>(`/artikel/${id}/archivieren`, { method: 'PATCH' })

export const getArtikelGruppen = (typ?: ArtikelTyp, nurAktive = false) =>
  request<ArtikelGruppe[]>(`/artikel-gruppen${toQuery({ typ, nur_aktive: nurAktive ? 'true' : undefined })}`)
export const createArtikelGruppe = (data: { typ: ArtikelTyp; name: string }) =>
  request<ArtikelGruppe>('/artikel-gruppen', { method: 'POST', body: JSON.stringify(data) })
export const updateArtikelGruppe = (id: number, name: string) =>
  request<ArtikelGruppe>(`/artikel-gruppen/${id}`, { method: 'PUT', body: JSON.stringify({ name }) })
export const toggleArtikelGruppeAktiv = (id: number) =>
  request<ArtikelGruppe>(`/artikel-gruppen/${id}/aktiv`, { method: 'PATCH' })
export const deleteArtikelGruppe = (id: number) =>
  request<void>(`/artikel-gruppen/${id}`, { method: 'DELETE' })

// --- USt-Sätze ---
export type UstSatz = {
  id: number
  satz: string
  bezeichnung: string | null
  ist_aktiv: boolean
  ist_default: boolean
  ist_standard: boolean
}
export const getUstSaetze = () => request<UstSatz[]>('/ust-saetze')
export const createUstSatz = (data: { satz: string; bezeichnung?: string }) =>
  request<UstSatz>('/ust-saetze', { method: 'POST', body: JSON.stringify(data) })
export const updateUstSatz = (id: number, data: { bezeichnung?: string; ist_aktiv?: boolean; ist_default?: boolean }) =>
  request<UstSatz>(`/ust-saetze/${id}`, { method: 'PUT', body: JSON.stringify(data) })
export const deleteUstSatz = (id: number) =>
  request<void>(`/ust-saetze/${id}`, { method: 'DELETE' })

// --- PDF-Vorlagen ---
export type PdfVorlage = {
  id: number
  name: string
  beschreibung: string
}
export const getPdfVorlagen = () => request<PdfVorlage[]>('/pdf-vorlagen')

export async function openDemoPdf(vorlage: number): Promise<void> {
  const base = await getApiBase()
  await openUrl(mitDateiname(`${base}/pdf-vorlagen/demo?vorlage=${vorlage}`, `Vorschau_Vorlage_${vorlage}`))
}

// --- EKS-Einstellungen ---
export type EksEinstellungen = {
  id?: number
  taetigkeitsart_text?: string | null
  taetigkeitsbeginn?: string | null
  taetigkeitsende?: string | null
  wohnung_gewerblich: boolean
  gewerbliche_raeume?: string | null
  gewerbliche_flaeche?: string | null
  produkte_kostenfrei: boolean
  personal_beschaeftigt: boolean
  anzahl_beschaeftigte?: string | null
  weiteres_personal: boolean
  anzahl_weiteres_personal?: string | null
  personal_ab?: string | null
  umsatzsteuerpflichtig: boolean
  zuschuss_erhalten: boolean
  zuschuss_beantragt: boolean
  darlehen: boolean
  darlehen_hoehe?: string | null
  darlehen_eingang?: string | null
  darlehen_rueckzahlung_ab?: string | null
  darlehen_tilgung?: string | null
  darlehen_ausgaben_art?: string | null
  darlehen_ausgaben_hoehe?: string | null
  kind_ausserhalb: boolean
  unterhalt: boolean
  fahrten_betriebsstaette: boolean
  km_einfach?: string | null
  arbeitstage_pro_woche?: string | null
  mehraufwand_verpflegung: boolean
  arbeitstage_verpflegung?: string | null
}

export const getEksEinstellungen = () =>
  request<EksEinstellungen>('/eks/einstellungen')

export const saveEksEinstellungen = (data: EksEinstellungen) =>
  request<EksEinstellungen>('/eks/einstellungen', {
    method: 'PUT',
    body: JSON.stringify(data),
  })


// ---------------------------------------------------------------------------
// System – Tesseract OCR
// ---------------------------------------------------------------------------

export type TesseractVoraussetzungen = {
  os: 'Windows' | 'Darwin' | 'Linux'
  winget: boolean
  brew: boolean
  apt: boolean
  dnf: boolean
  pacman: boolean
  pkexec: boolean
}

export const pruefeTesseract = () =>
  request<{ installiert: boolean }>('/system/tesseract')

export const tesseractVoraussetzungen = () =>
  request<TesseractVoraussetzungen>('/system/tesseract/voraussetzungen')

export const installiereTesseract = () =>
  request<{ erfolg: boolean; fehler?: string }>('/system/tesseract/installieren', {
    method: 'POST',
  })

// ---------------------------------------------------------------------------
// UStVA
// ---------------------------------------------------------------------------

export type UStVAErgebnis = {
  zeitraum: string
  zeitraum_typ: string
  von: string
  bis: string
  // A – Ausgangsumsätze
  kz_81: string; kz_83: string
  kz_86: string; kz_88: string
  kz_87: string  // 0 % (manuell)
  // B – steuerfreie Umsätze mit Vorsteuerabzug
  kz_41: string; kz_43: string
  kz_48?: string  // Issue #492: steuerfreie Umsätze ohne Vorsteuerabzug
  // Nicht im Inland steuerbare Umsätze
  kz_21: string; kz_45: string
  kz_60?: string  // Migration 221: § 13b im Inland, Kunde schuldet die Steuer
  // C – ig. Erwerb
  kz_89: string; kz_93: string
  kz_90: string; kz_95: string; kz_98: string
  // D – §13b
  kz_46: string; kz_47: string
  kz_84: string; kz_85: string
  // F – Vorsteuer
  kz_66: string; kz_61: string; kz_62: string; kz_67: string
  zahllast: string
  ist_kleinunternehmer: boolean
  // Issue #430: true für Kleinunternehmer UND für eine §18 Abs. 2 Satz 3 UStG Finanzamt-
  // Befreiung (voranmeldungsrhythmus="keine") - entscheidet, ob die volle KZ-Tabelle
  // unterdrückt wird. ist_kleinunternehmer bleibt der präzise §19-Rechtsgrund.
  befreit?: boolean
  hinweis?: string | null
  // Issue #428: ELSTER erwartet Bemessungsgrundlagen in vollen Euro (§123 AO) - gerundet
  // enthält die betroffenen KZs (Schlüssel = reine KZ-Nummer, z.B. "81") mit dem auf volle
  // Euro gerundeten Wert; zahllast bleibt die centgenaue Buchhaltungs-Zahllast,
  // zahllast_elster_voraussichtlich/-differenz sind reine Anzeigehilfe.
  gerundet?: Record<string, string>
  zahllast_elster_voraussichtlich?: string
  zahllast_rundungsdifferenz?: string
}

export type UStVAHistorieEintrag = {
  zeitraum: string
  zeitraum_typ: string
  zahllast: number
  erstellt_am: string
}

export const berechneUStVA = (zeitraum: string) =>
  request<UStVAErgebnis>(`/ustva/berechnen?zeitraum=${encodeURIComponent(zeitraum)}`)

export const speichereUStVA = (data: Omit<UStVAErgebnis, 'zeitraum_typ' | 'von' | 'bis' | 'ist_kleinunternehmer' | 'hinweis'>) =>
  request<{ ok: boolean; zeitraum: string }>('/ustva/speichern', { method: 'POST', body: JSON.stringify(data) })

export const getUStVAHistorie = () =>
  request<UStVAHistorieEintrag[]>('/ustva/historie')

export const getUStVAPdfUrl = async (zeitraum: string): Promise<string> => {
  const base = await getBaseUrl()
  return mitDateiname(`${base}/ustva/pdf?zeitraum=${encodeURIComponent(zeitraum)}`, `UStVA_${zeitraum}`)
}

/** UStVA als ELSTER-XML (Upload-Datei für Mein ELSTER) herunterladen. */
export const downloadUstvaXml = (zeitraum: string): Promise<string> =>
  _downloadElsterDatei(`/ustva/xml?zeitraum=${encodeURIComponent(zeitraum)}`, `UStVA_${zeitraum}_ELSTER.xml`)

export type UStVAPosten = {
  quelle: 'journal' | 'vorsteuer_anspruch' | 'rechnung'
  quelle_id: number
  datum: string
  referenz: string | null
  beschreibung: string
  betrag: string
  rechnung_id: number | null
  rechnungsnummer: string | null
  storniert: boolean
  storno_belegnr: string | null
  ist_storno: boolean
  storno_von_belegnr: string | null
}

export const getUStVAPosten = (zeitraum: string, kz: string) =>
  request<UStVAPosten[]>(`/ustva/posten${toQuery({ zeitraum, kz })}`)

/** Issue #725: widersprüchliche Buchungen (Backend: utils/buchungspruefung.py) */
export type BuchungsTreffer = {
  regel: 'steuer_fehlt' | 'rechnung' | 'ohne_kennzahl' | 'land_kategorie' | 'vorsteuer_fehlt' | 'satz_kategorie'
  text: string
  tipp: string
  quelle: 'journal' | 'rechnung'
  quelle_id: number
  datum: string
  referenz: string | null
  beschreibung: string
  betrag: string
  rechnung_id: number | null
  rechnungsnummer: string | null
}

export const getBuchungsPruefung = (von: string, bis: string) =>
  request<BuchungsTreffer[]>(`/ustva/pruefung${toQuery({ von, bis })}`)

/** Issue #724: Hinweis zu Land/Kategorie als richtig bestätigen bzw. das zurücknehmen */
export const setzeBuchungGeprueft = (t: BuchungsTreffer, geprueft: boolean) =>
  request<void>('/ustva/pruefung/geprueft', {
    method: 'PUT',
    body: JSON.stringify({ quelle: t.quelle, quelle_id: t.quelle_id, regel: t.regel, geprueft }),
  })

export type JahresUStVAErgebnis = {
  jahr: number
  von: string
  bis: string
  ist_kleinunternehmer: boolean
  kz_81: string; kz_83: string; kz_86: string; kz_88: string
  kz_41: string; kz_43: string; kz_87: string; kz_21: string; kz_45: string
  kz_60?: string  // Migration 221
  kz_89: string; kz_93: string
  kz_90: string; kz_95: string; kz_98: string
  kz_46: string; kz_47: string; kz_84: string; kz_85: string
  kz_66: string; kz_61: string; kz_62: string; kz_67: string
  zahllast: string
  kz_48: string
  summe_vorauszahlungen: string
  restschuld: string
  gespeicherte_perioden: number
  hat_ig_transaktionen: boolean
}

export const berechneJahresUStVA = (jahr: number) =>
  request<JahresUStVAErgebnis>(`/ustva/jahreserklarung?jahr=${jahr}`)

export const getJahresUStVAPdfUrl = async (jahr: number): Promise<string> => {
  const base = await getBaseUrl()
  return mitDateiname(`${base}/ustva/jahreserklarung/pdf?jahr=${jahr}`, `JahresUSt_${jahr}`)
}

// --- Zusammenfassende Meldung (ZM) ---

export type ZMPosition = {
  ust_idnr: string
  land: string
  kennzeichen: string
  betrag: string
}

export type ZMErgebnis = {
  zeitraum: string
  zeitraum_label: string
  von: string
  bis: string
  deadline: string
  positionen: ZMPosition[]
  gesamt: string
  ueber_50k: boolean
}

export type ZMPruefung = {
  faellig: boolean
  hat_ig_eintraege: boolean
  zeitraum: string
  zeitraum_label: string
  deadline: string
  grund: string
}

export const pruefZM = () =>
  request<ZMPruefung>('/zm/pruefen')

/** Issue #459: gibt es §13b-/ig.-Erwerb-Buchungen? Dann braucht auch ein Kleinunternehmer die UStVA. */
export const pruefKleinunternehmerUStVA = () =>
  request<{ hat_reverse_charge: boolean }>('/ustva/kleinunternehmer-pruefen')

export const berechneZM = (zeitraum: string) =>
  request<ZMErgebnis>(`/zm/berechnen?zeitraum=${encodeURIComponent(zeitraum)}`)

/** ZM als CSV-Meldeliste (Import-Datei für Mein ELSTER) herunterladen. */
export const downloadZmCsv = (zeitraum: string): Promise<string> =>
  _downloadElsterDatei(`/zm/csv?zeitraum=${encodeURIComponent(zeitraum)}`, `ZM_${zeitraum}_ELSTER.csv`)

// --- EÜR ---

export type EUERZeile = {
  zeile: number
  bezeichnung: string
  abschnitt: string
  betrag: string
}

export type EUERNichtZugeordnet = {
  zeile: number
  betrag: string
  kategorien: string[]
}

export type EUERZeileAuswahl = {
  zeile: number
  bezeichnung: string
  abschnitt: string
}

// Issue #470: gültige EÜR-Zeilen (Basis Vordruck 2025) für die Kategorie-Auswahl
export const getEUERZeilen = () => request<EUERZeileAuswahl[]>('/euer/zeilen')

export type SteuerfreieTaetigkeit = {
  paragraf: SteuerfreiParagraf
  taetigkeit: string
  einnahmen: string
  steuerfrei: string
  freibetrag: string
}

export type EUERErgebnis = {
  jahr: number
  zeilen: EUERZeile[]
  // Issue #470: Beträge auf Zeilen, die RechnungsFee nicht kennt - in keiner Summe enthalten
  nicht_zugeordnet: EUERNichtZugeordnet[]
  summe_einnahmen: string
  summe_ausgaben: string
  gewinn_verlust: string
  // Issue #567: Überschuss vor dem Abzug steuerfreier Einnahmen § 3 Nr. 26/26a (Zeile 78, 2026: 79)
  ueberschuss: string
  abzug_steuerfrei: string
  zeile_steuerfrei: number
  steuerfrei_taetigkeiten: SteuerfreieTaetigkeit[]
  anlage_zugaenge: string
  aveur_afa: string
  aveur_restbuchwert?: string  // Restbuchwert verkaufter Anlagegüter (Zeile 38, 2026: 39)
  zeile_restbuchwert?: number
  bewirtung_nicht_abziehbar?: string  // Issue #617: Zeile 63, Kz 165 – nicht in der Summe
  zeile_bewirtung?: number
  offene_anschaffungen?: OffeneAnschaffung[]  // Issue #607
  ist_kleinunternehmer: boolean
  // Issue #470: Zeilennummern im Vordruck des Wirtschaftsjahres (2026: Ausgaben +1)
  zeile_summe_einnahmen: number
  zeile_summe_ausgaben: number
  zeile_afa: number
}

export const berechneEUER = (jahr: number) =>
  request<EUERErgebnis>(`/euer/berechnen?jahr=${jahr}`)

export const getEUERPdfUrl = async (jahr: number): Promise<string> => {
  const base = await getBaseUrl()
  return mitDateiname(`${base}/euer/pdf?jahr=${jahr}`, `EÜR_${jahr}`)
}

export type EUERKatBuchung = {
  id: number
  datum: string
  belegnr: string
  beschreibung: string
  betrag: string
  rechnung_id: number | null
  rechnungsnummer: string | null
  storniert: boolean
  storno_belegnr: string | null
  ist_storno: boolean
  storno_von_belegnr: string | null
}

export type EUERKatSumme = {
  name: string
  betrag: string
  buchungen: EUERKatBuchung[]
}

export type EUERZeileDetail = {
  zeile: number
  bezeichnung: string
  abschnitt: string
  betrag_gesamt: string
  kategorien: EUERKatSumme[]
}

export type EUERDetailErgebnis = {
  jahr: number
  zeilen: EUERZeileDetail[]
}

export const berechneEUERDetail = (jahr: number) =>
  request<EUERDetailErgebnis>(`/euer/kategorien?jahr=${jahr}`)


// ---------------------------------------------------------------------------
// Anlage S – Einkünfte aus selbstständiger Arbeit
// ---------------------------------------------------------------------------

export type AnlageSKfzHinweis = {
  bezeichnung: string
  kennzeichen: string
  privat_anteil_prozent: string
}

export type AnlageSErgebnis = {
  jahr: number
  vorname: string
  nachname: string
  steuernummer: string
  finanzamt: string
  berufsbezeichnung: string
  gewinn_verlust: string
  kfz_hinweise: AnlageSKfzHinweis[]
  taetigkeitsart: string
  // Issue #567: Zeile 57/58 – Einnahmen aus nebenberuflicher Tätigkeit
  nebentaetigkeiten: AnlageSNebentaetigkeit[]
}

export type AnlageSNebentaetigkeit = {
  zeile: number
  taetigkeit: string
  einnahmen: string
  steuerfrei: string
}

export const berechneAnlageS = (jahr: number) =>
  request<AnlageSErgebnis>(`/anlage-s/berechnen?jahr=${jahr}`)

export const getAnlageSPdfUrl = async (jahr: number): Promise<string> => {
  const base = await getBaseUrl()
  return mitDateiname(`${base}/anlage-s/pdf?jahr=${jahr}`, `AnlageS_${jahr}`)
}

export type AnlageGKfzHinweis = {
  bezeichnung: string
  kennzeichen: string
  privat_anteil_prozent: string
}

export type AnlageGErgebnis = {
  jahr: number
  vorname: string
  nachname: string
  steuernummer: string
  finanzamt: string
  art_des_gewerbes: string
  gewinn_verlust: string
  kfz_hinweise: AnlageGKfzHinweis[]
  taetigkeitsart: string
  gewst_pflichtig: boolean
  gewst_gezahlt: string
  gewst_messbetrag_approx: string
}

export const berechneAnlageG = (jahr: number) =>
  request<AnlageGErgebnis>(`/anlage-g/berechnen?jahr=${jahr}`)

export const getAnlageGPdfUrl = async (jahr: number, messbetrag = 0, hebesatz = 0): Promise<string> => {
  const base = await getBaseUrl()
  return mitDateiname(`${base}/anlage-g/pdf?jahr=${jahr}&messbetrag=${messbetrag.toFixed(2)}&hebesatz=${hebesatz.toFixed(0)}`, `AnlageG_${jahr}`)
}


// ---------------------------------------------------------------------------
// Mail – SMTP-Versand
// ---------------------------------------------------------------------------

export type MailSendenRequest = {
  an: string
  cc?: string
  bcc?: string  // Issue #720, nur SMTP
  betreff: string
  text: string
  rechnung_id?: number
  dokumentenpaket_id?: number
  mahnung_id?: number
  dsgvo_kunde_id?: number
  dsgvo_lieferant_id?: number
  als_kopie?: boolean  // false = bereits ausgegebenes Original unverändert erneut senden
  erinnerung?: boolean  // Issue #701: Erinnerung an ein Angebot (Verlauf „Erinnerung“)
}

// hinweis: Mail gesendet, aber Kopie im Ordner „Gesendet“ (IMAP) fehlgeschlagen (Issue #596)
export const sendeMailMitAnhang = (data: MailSendenRequest) =>
  request<{ ok: boolean; hinweis?: string | null }>('/mail/senden', {
    method: 'POST',
    body: JSON.stringify(data),
  })

export const sendeTestMail = (an: string) =>
  request<{ ok: boolean; hinweis?: string | null }>('/mail/test', {
    method: 'POST',
    body: JSON.stringify({ an }),
  })

// --- Rechnungspostfach (Issue #451) ---
export type PostfachEintrag = {
  id: number
  original_name: string
  mime_type: string
  dateigroesse: number
  absender?: string | null
  betreff?: string | null
  mail_datum?: string | null
  status: 'offen' | 'uebernommen' | 'verworfen'
  rechnung_id?: number | null
  erstellt_am?: string | null
}

export type PostfachAbrufErgebnis = {
  mails_geprueft: number
  neu: number
  dubletten: number
  uebersprungen: string[]
  weitere_mails: boolean
}

// Issue #647: helloCash-Kasse
export type HelloCashTestErgebnis = { zahlungsarten: { id: string; name: string }[]; kassensaldo: string | null }
export const helloCashTesten = () =>
  request<HelloCashTestErgebnis>('/hellocash/test', { method: 'POST' })

// Issue #647: neue Kunden aus helloCash laufend abgleichen (Hintergrund + Kundenliste)
export type HelloCashKundeFall = {
  hellocash_id: string
  hellocash_nummer: string | null
  name: string
  person: string
  anschrift: string
  email: string | null
  vorschlaege: { kunde_id: number; kundennummer: string | null; name: string; anschrift: string }[]
}
export type HelloCashAbweichung = {
  hellocash_id: string
  kunde_id: number
  kundennummer: string | null
  name: string
  felder: HelloCashAbweichungFeld[]
}
// geaendert (nur Artikelabgleich): wo seit dem letzten Abgleich geändert, "neu" = noch nie abgeglichen
export type HelloCashAbweichungFeld = {
  feld: string; label: string; rechnungsfee: string; hellocash: string
  geaendert?: 'hellocash' | 'beide' | 'neu' | null
}
export type HelloCashKundenAbgleich = {
  angelegt: { kunde_id: number; kundennummer: string | null; name: string }[]
  offen: HelloCashKundeFall[]
  geaendert: { kunde_id: number; name: string; aus_hellocash: string[]; nach_hellocash: string[] }[]
  abweichungen: HelloCashAbweichung[]
  hinweise: string[]
}
export type HelloCashKundeKlaerenErgebnis = {
  aktion: string
  kunde_id: number | null
  adresse_ergaenzt: boolean
  ergaenzt: string[]
}
export type HelloCashKundeVerknuepfung = { id: number; hellocash_id: string; hellocash_nummer: string | null }
export const getHelloCashKundenVerknuepfungen = (kundeId: number) =>
  request<HelloCashKundeVerknuepfung[]>(`/hellocash/kunden/verknuepfungen?kunde_id=${kundeId}`)
export const helloCashKundeUebertragen = (kundeId: number) =>
  request<HelloCashKundeVerknuepfung>(`/hellocash/kunden/uebertragen/${kundeId}`, { method: 'POST' })
export const helloCashKundenVerknuepfungLoesen = (id: number) =>
  request<void>(`/hellocash/kunden/verknuepfungen/${id}`, { method: 'DELETE' })
// Query-Schlüssel des letzten Abgleichs (Hintergrund und Fenster teilen ihn → Zahl am Knopf)
export const HELLOCASH_KUNDEN_KEY = ['hellocash-kunden-abgleich']
// hintergrund (Takt, App-Start): zusätzlich Zusatzfelder einer Etappe verknüpfter Kunden; von Hand schnell
export const helloCashKundenAbgleich = (hintergrund = false) =>
  request<HelloCashKundenAbgleich>(`/hellocash/kunden/abgleich${hintergrund ? '?hintergrund=true' : ''}`, { method: 'POST' })
export const helloCashAbweichungKlaeren = (hellocashId: string, auswahl: Record<string, 'rf' | 'hc'>) =>
  request<void>(`/hellocash/kunden/${encodeURIComponent(hellocashId)}/abweichung`, {
    method: 'POST',
    body: JSON.stringify({ auswahl }),
  })
// Issue #647 Stufe 2: Artikel, Dienstleistungen, Warengruppen und Bestand abgleichen
export type HelloCashArtikelEintrag = { artikel_id: number; name: string; bereich?: string | null; nach_hellocash: string[]; text: string | null }
export type HelloCashArtikelAbweichung = {
  bereich: 'artikel' | 'dienstleistung'
  hellocash_id: string
  artikel_id: number
  artikelnummer: string | null
  name: string
  felder: HelloCashAbweichungFeld[]
  zeit_rf: string | null   // zuletzt geändert, ganzer Datensatz (auch Bestand)
  zeit_hc: string | null
}
export type HelloCashArtikelAbgleich = {
  angelegt: HelloCashArtikelEintrag[]
  geaendert: HelloCashArtikelEintrag[]
  abweichungen: HelloCashArtikelAbweichung[]
  bestand: HelloCashArtikelEintrag[]
  hinweise: string[]
}
export const HELLOCASH_ARTIKEL_KEY = ['hellocash-artikel-abgleich']

// Migration 241: Z-Bons als Tagesumsatz je Zahlungsart und Steuersatz buchen
export interface HelloCashZbonGebucht { art?: string; nummer: string; datum: string; betrag: string; buchungen: number; hinweise: string[] }
export interface HelloCashZbonOffen { art?: string; nummer: string; datum: string; betrag: string; grund: string }
export interface HelloCashZbonAbgleich { gebucht: HelloCashZbonGebucht[]; offen: HelloCashZbonOffen[]; hinweise: string[] }
export const HELLOCASH_ZBON_KEY = ['hellocash-zbon-abgleich']

// Migration 242: Mollie-Abrechnungen (Gebühren + Auszahlung als Geldtransit)
export interface MollieGebucht { referenz: string; datum: string; umsatz: string; abzuege: string; gebuehren: string; betrag: string; buchungen: number; hinweise: string[] }
export interface MollieOffen { referenz: string; datum: string; betrag: string; grund: string }
export interface MollieAbgleich { gebucht: MollieGebucht[]; offen: MollieOffen[]; hinweise: string[] }
export const MOLLIE_KEY = ['mollie-abgleich']
export const mollieTesten = () =>
  request<{ abrechnungen: number; letzte: string | null }>('/mollie/test', { method: 'POST' })
export const mollieAbgleich = () => request<MollieAbgleich>('/mollie/abgleich', { method: 'POST' })

// Migration 243: SumUp-Auszahlungen (Stufe 1: Verbindungstest)
export const sumupTesten = () =>
  request<{ haendler: string; auszahlungen: number; letzte: string | null }>('/sumup/test', { method: 'POST' })
export const SUMUP_KEY = ['sumup-abgleich']
export const sumupAbgleich = () => request<MollieAbgleich>('/sumup/abgleich', { method: 'POST' })
export const helloCashZbonAbgleich = () =>
  request<HelloCashZbonAbgleich>('/hellocash/zbons/abgleich', { method: 'POST' })
// hintergrund (Takt, App-Start): zusätzlich eine Etappe Einzelabfragen (Warengruppe, Lager, Kommentar);
// von Hand (Fenster) nur Listen und nötige Einzelabfragen, damit es schnell geht
export const helloCashArtikelAbgleich = (hintergrund = false) =>
  request<HelloCashArtikelAbgleich>(`/hellocash/artikel/abgleich${hintergrund ? '?hintergrund=true' : ''}`, { method: 'POST' })
export const helloCashArtikelAbweichungKlaeren = (bereich: string, hellocashId: string, auswahl: Record<string, 'rf' | 'hc'>) =>
  request<void>(`/hellocash/artikel/${bereich}/${encodeURIComponent(hellocashId)}/abweichung`, {
    method: 'POST',
    body: JSON.stringify({ auswahl }),
  })
export const helloCashKundeKlaeren = (hellocashId: string, aktion: 'zuordnen' | 'anlegen' | 'ignorieren', kundeId?: number) =>
  request<HelloCashKundeKlaerenErgebnis>(`/hellocash/kunden/${encodeURIComponent(hellocashId)}/klaeren`, {
    method: 'POST',
    body: JSON.stringify({ aktion, kunde_id: kundeId ?? null }),
  })

// Issue #647: geparkte Belege aus helloCash als Rechnungs-Entwurf übernehmen
export type HelloCashGeparkterBeleg = {
  id: string
  name: string
  positionen: number
  brutto: string
  geaendert_am: string | null
  rechnung_id: number | null
}
export type HelloCashGeparktListe = {
  belege: HelloCashGeparkterBeleg[]
  mitarbeiter: { id: string; name: string }[]
  mitarbeiter_fehler: string | null
}
export type HelloCashGeparktErgebnis = { rechnung_id: number; name: string; verworfen: boolean; hinweis: string | null }
export const getHelloCashGeparkt = () => request<HelloCashGeparktListe>('/hellocash/geparkt')
export const helloCashGeparktUebernehmen = (belegId: string, mitarbeiterId: number) =>
  request<HelloCashGeparktErgebnis>(`/hellocash/geparkt/${encodeURIComponent(belegId)}/uebernehmen`, {
    method: 'POST',
    body: JSON.stringify({ mitarbeiter_id: mitarbeiterId }),
  })

// Issue #647: Stammdaten aus helloCash übernehmen (vorschau = gleicher Lauf ohne Speichern)
export type HelloCashUebernahmeAuswahl = { artikel: boolean; dienstleistungen: boolean; kunden: boolean; bestaende: boolean }
export type HelloCashUebernahmeZeile = {
  hellocash_id: string
  name: string
  aktion: 'neu' | 'verknuepfen' | 'verknuepft' | 'uebersprungen'
  grund: string
  ziel_id: number | null
  ziel_nummer: string | null
  bestand_alt: string | null
  bestand_neu: string | null
}
export type HelloCashUebernahmeErgebnis = {
  vorschau: boolean
  artikel: HelloCashUebernahmeZeile[]
  dienstleistungen: HelloCashUebernahmeZeile[]
  kunden: HelloCashUebernahmeZeile[]
  hinweise: string[]
}
export type HelloCashLadeStand = {
  laeuft: boolean
  fertig: boolean
  bereich: 'artikel' | 'dienstleistungen' | 'kunden' | null
  bereiche: ('artikel' | 'dienstleistungen' | 'kunden')[]
  geholt: number
  gesamt: number
  rest_minuten: number
  fehler: string | null
}
export const helloCashLaden = (auswahl: HelloCashUebernahmeAuswahl) =>
  request<HelloCashLadeStand>('/hellocash/uebernahme/laden', { method: 'POST', body: JSON.stringify(auswahl) })
export const helloCashLadeStand = () => request<HelloCashLadeStand>('/hellocash/uebernahme/laden')
export const helloCashLadenAbbrechen = () =>
  request<void>('/hellocash/uebernahme/laden', { method: 'DELETE' })
export const helloCashUebernehmen = (auswahl: HelloCashUebernahmeAuswahl, vorschau: boolean) =>
  request<HelloCashUebernahmeErgebnis>(`/hellocash/uebernahme?vorschau=${vorschau}`, {
    method: 'POST', body: JSON.stringify(auswahl),
  })

export const postfachTesten = () =>
  request<{ ok: boolean; ordner: string; anzahl_mails: number }>('/postfach/test', { method: 'POST' })
export const postfachAbrufen = () =>
  request<PostfachAbrufErgebnis>('/postfach/abrufen', { method: 'POST' })
export const getPostfachEingang = () =>
  request<PostfachEintrag[]>('/postfach/eingang')
export const postfachDateiPfad = (id: number) => `/postfach/eingang/${id}/datei`
// hinweis: z. B. "Mail konnte nicht verschoben werden" - Übernahme/Verwerfen ist trotzdem erledigt
export type PostfachEintragMitHinweis = PostfachEintrag & { hinweis?: string | null }
export const postfachUebernommen = (id: number, rechnungId: number | null) =>
  request<PostfachEintragMitHinweis>(`/postfach/eingang/${id}/uebernommen`, {
    method: 'POST',
    body: JSON.stringify({ rechnung_id: rechnungId }),
  })
export const postfachVerwerfen = (id: number) =>
  request<PostfachEintragMitHinweis>(`/postfach/eingang/${id}/verwerfen`, { method: 'POST' })

/** Datei eines Postfach-Eintrags als File holen - für den unveränderten Einzelimport. */
export async function ladePostfachDatei(e: PostfachEintrag): Promise<File> {
  const base = await getApiBase()
  const res = await apiFetch(`${base}${postfachDateiPfad(e.id)}`)
  if (!res.ok) throw new Error('Datei aus dem Postfach-Eingang konnte nicht geladen werden.')
  return new File([await res.blob()], e.original_name, { type: e.mime_type })
}

// ---------------------------------------------------------------------------
// Wiederkehrende Ausgangsrechnungen
// ---------------------------------------------------------------------------

export type VorlagePosition = {
  beschreibung: string
  menge: string
  einheit: string
  netto: string
  ust_satz: string
  artikel_id?: number | null
  kategorie_id?: number | null
}

export type Preisaenderung = {
  beschreibung: string
  artikel_id: number
  preis_vorlage: string
  preis_aktuell: string
}

export type EntwurfErgebnis = {
  vorlage_id: number
  vorlage_bezeichnung: string
  rechnung_id: number
  rechnungsnummer: string | null  // Issue #465: Entwurf ohne Nummer
  preisaenderungen: Preisaenderung[]
}

export type Rechnungsvorlage = {
  id: number
  bezeichnung: string
  intervall: 'taeglich' | 'woechentlich' | 'alle4wochen' | 'monatlich' | 'quartalsweise' | 'jaehrlich'
  naechstes_datum: string
  aktiv: boolean
  beendet: boolean
  kunde_id: number | null
  kunde_name: string | null
  zahlungsziel_tage: number | null
  notizen: string | null
  positionen: VorlagePosition[]
  /** Issue #710: Bedeutung von positionen[].netto – Einzelpreis ohne (netto) oder mit USt (brutto) */
  eingabemodus: 'netto' | 'brutto'
  letzte_erstellung: string | null
  erstellte_rechnungen: number
  erstellt_am: string
  auftrag_id: number | null
  auftrag_nr: string | null
  beleg_id: number | null
  beleg_name: string | null
}

export type VorlageCreate = Omit<Rechnungsvorlage, 'id' | 'kunde_name' | 'auftrag_nr' | 'beleg_id' | 'beleg_name' | 'letzte_erstellung' | 'erstellte_rechnungen' | 'erstellt_am' | 'beendet'>
export type VorlageUpdate = Partial<VorlageCreate>

export const getVorlagen = () => request<Rechnungsvorlage[]>('/wiederkehrend')
export const createVorlage = (data: VorlageCreate) =>
  request<Rechnungsvorlage>('/wiederkehrend', { method: 'POST', body: JSON.stringify(data) })
export const updateVorlage = (id: number, data: VorlageUpdate) =>
  request<Rechnungsvorlage>(`/wiederkehrend/${id}`, { method: 'PUT', body: JSON.stringify(data) })
export const deleteVorlage = (id: number) =>
  request<void>(`/wiederkehrend/${id}`, { method: 'DELETE' })
export const pruefenWiederkehrend = () =>
  request<EntwurfErgebnis[]>('/wiederkehrend/pruefen', { method: 'POST' })
export const entwurfJetzt = (id: number) =>
  request<EntwurfErgebnis>(`/wiederkehrend/${id}/jetzt`, { method: 'POST' })
export const preiseSynchronisieren = (id: number) =>
  request<Rechnungsvorlage>(`/wiederkehrend/${id}/preise-sync`, { method: 'POST' })
export type VorlageRechnungKompakt = {
  id: number
  rechnungsnummer: string | null
  datum: string
  brutto_gesamt: string
  zahlungsstatus: string | null
  ist_entwurf: boolean
  kunde_name: string | null
}

export const getVorlageRechnungen = (id: number) =>
  request<VorlageRechnungKompakt[]>(`/wiederkehrend/${id}/rechnungen`)

export const uploadVertragVorlage = (id: number, datei: File) => {
  const form = new FormData()
  form.append('datei', datei)
  return request<Rechnungsvorlage>(`/wiederkehrend/${id}/vertrag`, { method: 'POST', body: form })
}
export const deleteVertragVorlage = (id: number) =>
  request<Rechnungsvorlage>(`/wiederkehrend/${id}/vertrag`, { method: 'DELETE' })
export const beendenVorlage = (id: number) =>
  request<Rechnungsvorlage>(`/wiederkehrend/${id}/beenden`, { method: 'POST' })

// ---------------------------------------------------------------------------
// Buchungsvorlagen (Wiederkehrende Buchungen)
// ---------------------------------------------------------------------------

export type Buchungsvorlage = {
  id: number
  bezeichnung: string
  lieferant_id: number | null
  lieferant_name: string | null
  kategorie_id: number | null
  kategorie_name: string | null
  konto_id: number | null
  konto_name: string | null
  // Issue #566: Zahlungsart der Buchung und Kunde bei Einnahme-Vorlagen
  zahlungsart: 'Bank' | 'Bar' | 'Karte' | 'PayPal'
  kunde_id: number | null
  kunde_name: string | null
  betrag: string
  ist_brutto: boolean
  ust_satz: string
  intervall: 'taeglich' | 'alle4wochen' | 'woechentlich' | 'monatlich' | 'quartalsweise' | 'jaehrlich'
  naechstes_datum: string
  aktiv: boolean
  modus: 'direkt' | 'beleg'
  art: 'Einnahme' | 'Ausgabe'
  notizen: string | null
  beleg_id: number | null
  beleg_name: string | null
  letzte_buchung: string | null
  erstellte_buchungen: number
  erstellt_am: string
}

export type BuchungsvorlageCreate = Omit<Buchungsvorlage,
  'id' | 'lieferant_name' | 'kategorie_name' | 'konto_name' | 'kunde_name' |
  'beleg_id' | 'beleg_name' | 'letzte_buchung' | 'erstellte_buchungen' | 'erstellt_am'>

export const getBuchungsvorlagen = () =>
  request<Buchungsvorlage[]>('/buchungsvorlagen')
export const getBuchungsvorlage = (id: number) =>
  request<Buchungsvorlage>(`/buchungsvorlagen/${id}`)
export const getFaelligeBuchungsvorlagen = () =>
  request<Buchungsvorlage[]>('/buchungsvorlagen/faellige')
export const createBuchungsvorlage = (data: BuchungsvorlageCreate) =>
  request<Buchungsvorlage>('/buchungsvorlagen', { method: 'POST', body: JSON.stringify(data) })
export const updateBuchungsvorlage = (id: number, data: Partial<BuchungsvorlageCreate>) =>
  request<Buchungsvorlage>(`/buchungsvorlagen/${id}`, { method: 'PUT', body: JSON.stringify(data) })
export const deleteBuchungsvorlage = (id: number) =>
  request<void>(`/buchungsvorlagen/${id}`, { method: 'DELETE' })
export const buchungAusfuehren = (id: number, belegIds: number[] = []) =>
  request<JournalEintrag>(`/buchungsvorlagen/${id}/buchen`, { method: 'POST', body: JSON.stringify({ beleg_ids: belegIds }) })
export const uploadBuchungsvorlageBeleg = (id: number, datei: File) => {
  const form = new FormData()
  form.append('datei', datei)
  return request<{ id: number; original_name: string }>(`/buchungsvorlagen/${id}/beleg`, { method: 'POST', body: form })
}
export const deleteBuchungsvorlageBeleg = (id: number) =>
  request<void>(`/buchungsvorlagen/${id}/beleg`, { method: 'DELETE' })
export const erledigtVorlage = (id: number) =>
  request<unknown>(`/buchungsvorlagen/${id}/erledigt`, { method: 'POST' })

// --- Anlageverzeichnis (AVEÜR) ---
export type AnlagegutTyp = 'kfz' | 'edv' | 'sonstig'

export type Anlagegut = {
  id: number
  bezeichnung: string
  typ: AnlagegutTyp
  kaufdatum: string
  kaufpreis_netto: string
  nutzungsdauer_jahre: number
  afa_methode: string
  afa_sofort?: boolean  // Issue #578: voller Abzug im Anschaffungsjahr (EDV, ND 1)
  kennzeichen: string | null
  privat_anteil_prozent: string
  verkauft_am: string | null
  notizen: string | null
  aktiv: boolean
  journal_id?: number | null  // Issue #607: Buchung, aus der das Gut eingetragen wurde
  erstellt_am: string
  aktualisiert_am: string
}

export type AnlagegutCreate = Omit<Anlagegut, 'id' | 'erstellt_am' | 'aktualisiert_am'>

/** Issue #607: Buchung auf einer Anlage-Kategorie ohne Eintrag im Anlagenverzeichnis */
export type OffeneAnschaffung = {
  journal_id: number
  datum: string
  belegnr: string
  beschreibung: string
  kategorie: string | null
  betrag: number
}

export type AnlagegutVorschlag = {
  bezeichnung: string
  typ: AnlagegutTyp
  kaufdatum: string
  kaufpreis_netto: string
  nutzungsdauer_jahre: number
  afa_sofort: boolean
  journal_id: number
}

export const getAnlagegutVorschlag = (journalId: number) =>
  request<AnlagegutVorschlag>(`/anlageverzeichnis/vorschlag/${journalId}`)

export type AfaPlanZeile = {
  jahr: number
  afa_brutto: number
  afa_abziehbar: number
  restbuchwert_ende: number
  wechsel_zu_linear: boolean
}

export const getAnlagegueter = () => request<Anlagegut[]>('/anlageverzeichnis')
export const createAnlagegut = (data: AnlagegutCreate) =>
  request<Anlagegut>('/anlageverzeichnis', { method: 'POST', body: JSON.stringify(data) })
export const updateAnlagegut = (id: number, data: AnlagegutCreate) =>
  request<Anlagegut>(`/anlageverzeichnis/${id}`, { method: 'PUT', body: JSON.stringify(data) })
export const deleteAnlagegut = (id: number) =>
  request<void>(`/anlageverzeichnis/${id}`, { method: 'DELETE' })
export const getAfaPlan = (id: number) => request<AfaPlanZeile[]>(`/anlageverzeichnis/${id}/plan`)
export const getAveurZusammenfassung = (jahr: number) =>
  request<{ jahr: number; gesamt_afa: number; einzel: { id: number; bezeichnung: string; typ: string; afa_abziehbar: number }[] }>(
    `/anlageverzeichnis/zusammenfassung?jahr=${jahr}`
  )
export async function getAveurPdfUrl(jahr: number): Promise<string> {
  const base = await getBaseUrl()
  return mitDateiname(`${base}/anlageverzeichnis/pdf?jahr=${jahr}`, `anlageverzeichnis_${jahr}`)
}

// --- Steuer-Fristenliste ---

export interface SteuerFrist {
  typ: 'UStVA' | 'ESt-VZ' | 'GewSt-VZ'
  bezeichnung: string
  zeitraum: string
  faellig_original: string
  faellig: string
  hinweis: string | null
}

export interface FristenResponse {
  fristen: SteuerFrist[]
  bundesland: string | null
  bundesland_name: string
  rhythmus: string | null
  dauerfristverlaengerung: boolean
  est_aktiv: boolean
  gewst_aktiv: boolean
  ist_kleinunternehmer: boolean
  konfiguriert: boolean
}

export const getFristen = (monate: number) =>
  request<FristenResponse>(`/fristen?monate=${monate}`)


// ---------------------------------------------------------------------------
// GuV – Gewinn- und Verlustrechnung (§ 141 AO Schwellenwert-Prüfung)
// ---------------------------------------------------------------------------

export type GUVZeileBetrag = {
  zeile: number
  bezeichnung: string
  betrag: string
}

export type GUVPosition = {
  nr: number
  bezeichnung: string
  typ: 'ertrag' | 'aufwand'
  betrag: string
  euer_zeilen: GUVZeileBetrag[]
}

export type GUVErgebnis = {
  jahr: number
  positionen: GUVPosition[]
  summe_ertraege: string
  summe_aufwendungen: string
  jahresergebnis: string
}

export type GUVSchwellenwert = {
  jahr: number
  umsatz_aktuell: string
  gewinn_aktuell: string
  umsatz_grenze: string
  gewinn_grenze: string
  umsatz_prozent: number
  gewinn_prozent: number
  warnung_aktiv: boolean
  grenze_erreicht: boolean
  guv_aktiv: boolean
}

export const berechneGUV = (jahr: number) =>
  request<GUVErgebnis>(`/guv/berechnen?jahr=${jahr}`)

export const getGUVSchwellenwert = () =>
  request<GUVSchwellenwert>('/guv/schwellenwert')


// ---------------------------------------------------------------------------
// Kontenübersicht
// ---------------------------------------------------------------------------

export type KontenuebersichtZeile = {
  kategorie_id: number
  kategorie_name: string
  kontonummer: string | null
  anzahl: number
  summe: string
  buchungen: EUERKatBuchung[]  // Issue #628: Einzelbuchungen zum Aufklappen
}

export type KontenuebersichtErgebnis = {
  kontenrahmen: string
  von: string
  bis: string
  zeilen: KontenuebersichtZeile[]
}

export const berechneKontenuebersicht = (von: string, bis: string) =>
  request<KontenuebersichtErgebnis>(`/kontenuebersicht/berechnen?von=${von}&bis=${bis}`)

export const getKontenuebersichtExportUrl = async (
  von: string, bis: string, format: 'pdf' | 'csv'
): Promise<string> => {
  const base = await getApiBase()
  const url = `${base}/kontenuebersicht/export?von=${von}&bis=${bis}&format=${format}`
  return format === 'pdf' ? mitDateiname(url, `Kontenuebersicht_${von}_${bis}`) : url
}


// ---------------------------------------------------------------------------
// Inventurliste
// ---------------------------------------------------------------------------

export type InventurZeile = {
  artikel_id: number
  artikelnummer: string
  bezeichnung: string
  einheit: string
  bestand: string
  ek_netto: string | null
  wert: string | null
}

export type InventurlisteErgebnis = {
  stichtag: string
  zeilen: InventurZeile[]
  gesamtwert: string
}

export const berechneInventurliste = (stichtag: string) =>
  request<InventurlisteErgebnis>(`/inventurliste/berechnen?stichtag=${stichtag}`)

export const getInventurlisteExportUrl = async (
  stichtag: string, format: 'pdf' | 'csv'
): Promise<string> => {
  const base = await getApiBase()
  const url = `${base}/inventurliste/export?stichtag=${stichtag}&format=${format}`
  return format === 'pdf' ? mitDateiname(url, `Inventurliste_${stichtag}`) : url
}


// ---------------------------------------------------------------------------
// Schnellbuchungen (Journal-Presets)
// ---------------------------------------------------------------------------

export type Schnellbuchung = {
  id: number
  name: string
  art: 'Einnahme' | 'Ausgabe'
  kategorie_id: number
  kategorie_name: string
  zahlungsart: 'Bar' | 'Karte' | 'Bank' | 'PayPal'
  beschreibung: string
  reihenfolge: number
}

export type SchnellbuchungCreate = {
  name: string
  art: 'Einnahme' | 'Ausgabe'
  kategorie_id: number
  zahlungsart: 'Bar' | 'Karte' | 'Bank' | 'PayPal'
  beschreibung: string
}

export const getSchnellbuchungen = () =>
  request<Schnellbuchung[]>('/schnellbuchungen')
export const createSchnellbuchung = (data: SchnellbuchungCreate) =>
  request<Schnellbuchung>('/schnellbuchungen', { method: 'POST', body: JSON.stringify(data) })
export const updateSchnellbuchung = (id: number, data: SchnellbuchungCreate) =>
  request<Schnellbuchung>(`/schnellbuchungen/${id}`, { method: 'PUT', body: JSON.stringify(data) })
export const deleteSchnellbuchung = (id: number) =>
  request<void>(`/schnellbuchungen/${id}`, { method: 'DELETE' })


// ---------------------------------------------------------------------------
// Bank CSV-Import
// ---------------------------------------------------------------------------

export type BankTemplate = {
  id: string
  name: string
  bank: string
  format: string
  delimiter: string
  encoding: string
  decimal_separator: string
  date_format: string
  skip_rows: number
  column_mapping: Record<string, string>
  ist_system: boolean
  autor?: string | null
}

export type BankTransaktionVorschau = {
  datum: string
  valuta?: string | null
  buchungstext?: string | null
  verwendungszweck?: string | null
  partner_name?: string | null
  partner_iban?: string | null
  betrag: string
  waehrung: string
  saldo?: string | null
  referenz?: string | null
  quell_konto?: string | null
  quell_konto_name?: string | null
  konto_id?: number | null
  dedupe_hash: string
  ist_duplikat: boolean
}

export type BankKontenGruppe = {
  quell_konto: string
  quell_konto_name: string | null
  art: 'iban' | 'email' | 'id'
  anzahl: number
  konto_id: number | null
  konto_name: string | null
  erkannt_ueber: 'iban' | 'kennung' | 'name' | null
  privat?: boolean  // als Privatkonto erkannt → Gruppe steht automatisch auf „Privat – nicht übernehmen"
}

export type BankVorschauResponse = {
  erkanntes_template: string | null
  template_name: string | null
  encoding: string
  konto_iban: string | null
  erkanntes_konto_id: number | null
  erkannte_email: string | null
  email_konto_ids: number[]
  konten: BankKontenGruppe[]
  transaktionen: BankTransaktionVorschau[]
}

export type BankImportKontoErgebnis = {
  konto_id: number
  import_id: number
  erfolg: number
  duplikate: number
  fehler: number
}

export type BankImportResult = {
  import_id: number
  erfolg: number
  duplikate: number
  fehler: number
  konten: BankImportKontoErgebnis[]
  nicht_gespeichert: string[]
}

export type RechnungKurzinfo = {
  rechnungsnummer: string
  partner: string
  brutto_gesamt: string
  gebuchter_betrag: string
}

export type BankTransaktion = {
  id: number
  import_id: number
  konto_id: number
  datum: string
  valuta?: string | null
  buchungstext?: string | null
  verwendungszweck?: string | null
  partner_name?: string | null
  partner_iban?: string | null
  betrag: string
  waehrung: string
  saldo?: string | null
  ist_geschaeftlich: boolean
  ist_privatentnahme: boolean
  ist_einlage: boolean
  ist_rueckerstattung: boolean
  ignoriert: boolean
  auto_vorschlag?: string | null
  user_ueberschrieben: boolean
  kategorie_id?: number | null
  rechnung_id?: number | null
  journal_id?: number | null
  ist_umbuchung: boolean
  forderung_id?: number | null
  dedupe_hash?: string | null
  notiz?: string | null
  rechnung_info?: RechnungKurzinfo | null
  weitere_rechnungen?: string[]  // Issue #686: weitere Rechnungen einer Sammelzahlung
  hinweis?: string | null  // Issue #497, nur in der Antwort aufs Buchen
}

export type BankAbgleichVorschlag = {
  rechnung_id: number
  typ: 'eingang' | 'ausgang'
  dokument_typ: string
  rechnungsnummer: string
  externe_belegnr?: string | null
  partner: string
  datum: string
  brutto_gesamt: string
  restbetrag: string
  score: number
  betrag_match: boolean
  nummer_match: boolean
  name_match: boolean
  skonto_betrag?: string | null   // Issue #686: Betrag mit Skonto, wenn am Zahlungstag gültig
  skonto_bis?: string | null
  sammel_moeglich?: boolean
}

// Issue #686: Sammelzahlung – eine Bank-Zahlung auf mehrere Rechnungen
export type BankSammelVorschau = {
  fall: 'skonto' | 'voll' | 'teilweise_skonto' | 'verteilt'
  positionen: { rechnung_id: number; rechnungsnummer: string; restbetrag: string; betrag: string; skonto: boolean }[]
  zahlung: string
  ueberschuss: string
  text: string
}

export type AutoFilterVorschlag = {
  vorschlag: string | null
  kategorie_id: number | null
  quelle: string | null
}

export const getBankTemplates = () =>
  request<BankTemplate[]>('/bank-templates')

export async function vorschauBankImport(
  datei: File,
  kontoId?: number,
  templateId?: string,
): Promise<BankVorschauResponse> {
  const base = await getBaseUrl()
  const form = new FormData()
  form.append('datei', datei)
  if (kontoId != null) form.append('konto_id', String(kontoId))
  if (templateId) form.append('template_id', templateId)
  const res = await apiFetch(`${base}/bank-import/vorschau`, { method: 'POST', body: form })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail ?? `Fehler ${res.status}`)
  }
  return res.json()
}

export async function importiereBankTransaktionen(payload: {
  konto_id?: number
  template_id: string
  dateiname: string
  transaktionen: BankTransaktionVorschau[]
  zuordnungen_speichern?: { quell_konto: string; konto_id: number }[]
}): Promise<BankImportResult> {
  return request<BankImportResult>('/bank-import/importieren', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export type BankTransaktionenListe = {
  total: number
  transaktionen: BankTransaktion[]
}

export const getBankTransaktionen = (
  kontoId: number,
  opts: { limit?: number; offset?: number; von?: string; bis?: string } = {},
) => {
  const { limit = 200, offset = 0, von, bis } = opts
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) })
  if (von) params.set('von', von)
  if (bis) params.set('bis', bis)
  return request<BankTransaktionenListe>(`/bank-import/${kontoId}?${params.toString()}`)
}

export type AutoBuchenResult = {
  gebucht: number
  offen: number
  forderungen: number
  fehler: number
  hinweis?: string | null  // Issue #497
}

export const autoBuchen = (kontoId: number, importId?: number) =>
  request<AutoBuchenResult>(`/bank-import/${kontoId}/auto-buchen${importId != null ? `?import_id=${importId}` : ''}`, { method: 'POST' })

export const klassifiziereBankTransaktion = (
  txId: number,
  data: { ist_geschaeftlich?: boolean; ist_privatentnahme?: boolean; ist_einlage?: boolean; ignoriert?: boolean; kategorie_id?: number | null; notiz?: string | null },
) => request<BankTransaktion>(`/bank-import/transaktion/${txId}`, { method: 'PATCH', body: JSON.stringify(data) })

export const loescheBankImport = (importId: number) =>
  request<void>(`/bank-import/import/${importId}`, { method: 'DELETE' })

export const loescheTransaktion = (txId: number) =>
  request<void>(`/bank-import/transaktion/${txId}`, { method: 'DELETE' })

export const loescheGebuchte = (kontoId: number) =>
  request<void>(`/bank-import/${kontoId}/gebuchte`, { method: 'DELETE' })

export const loescheUngebuchte = (kontoId: number) =>
  request<void>(`/bank-import/${kontoId}/ungebuchte`, { method: 'DELETE' })

export const abgleichTransaktion = (txId: number) =>
  request<BankAbgleichVorschlag[]>(`/bank-import/transaktion/${txId}/abgleich`)

// Umbuchung zwischen eigenen Konten (Geldtransit)
export type UmbuchungGegenstueck = {
  tx_id: number
  konto_id: number
  konto_name: string
  datum: string
  betrag: string
  partner_name?: string | null
  verwendungszweck?: string | null
}
export const getUmbuchungVorschlag = (txId: number) =>
  request<{ gegenstuecke: UmbuchungGegenstueck[]; kassenstand: string }>(`/bank-import/transaktion/${txId}/umbuchung`)
export const bucheUmbuchung = (txId: number, gegenseite: 'transaktion' | 'kasse' | 'keine', gegenTxId?: number) =>
  request<BankTransaktion[]>(`/bank-import/transaktion/${txId}/umbuchung`, {
    method: 'POST', body: JSON.stringify({ gegenseite, gegen_tx_id: gegenTxId ?? null }),
  })
export const macheUmbuchungRueckgaengig = (txId: number) =>
  request<BankTransaktion[]>(`/bank-import/transaktion/${txId}/umbuchung-rueckgaengig`, { method: 'POST' })

export const sammelVorschau = (txId: number, rechnungIds: number[]) =>
  request<BankSammelVorschau>(`/bank-import/transaktion/${txId}/sammel-vorschau`, {
    method: 'POST', body: JSON.stringify({ rechnung_ids: rechnungIds }),
  })
export const bucheSammel = (txId: number, rechnungIds: number[]) =>
  request<BankTransaktion>(`/bank-import/transaktion/${txId}/buchen-sammel`, {
    method: 'POST', body: JSON.stringify({ rechnung_ids: rechnungIds }),
  })

export const bucheTransaktion = (
  txId: number,
  rechnungId: number | null = null,
  betragZuBuchen?: number,
  restPrivat = false,
  kategorieId?: number,
) =>
  request<BankTransaktion>(`/bank-import/transaktion/${txId}/buchen`, {
    method: 'POST',
    body: JSON.stringify({
      rechnung_id: rechnungId, betrag_zu_buchen: betragZuBuchen ?? null, rest_privat: restPrivat,
      kategorie_id: kategorieId ?? null,
    }),
  })

export const verknuepfeBankTransaktionMitJournal = (txId: number, journalId: number) =>
  request<BankTransaktion>(`/bank-import/transaktion/${txId}/journal-verknuepfen`, {
    method: 'POST',
    body: JSON.stringify({ journal_id: journalId }),
  })

// ---------------------------------------------------------------------------
// Forderungen
// ---------------------------------------------------------------------------

export type Forderung = {
  id: number
  typ: string
  status: string  // offen | ausgeglichen | ausgebucht
  betrag: string
  waehrung: string
  faellig_am?: string | null
  partner_typ?: string | null
  partner_id?: number | null
  rechnung_id?: number | null
  journal_id?: number | null
  ausgleich_journal_id?: number | null
  notiz?: string | null
  erstellt_am: string
  // Überschuss liegt auf dem Verrechnungskonto (false = Guthaben von vor v0.7.16)
  ueber_verrechnungskonto?: boolean
}

export const getOffeneForderungen = () =>
  request<Forderung[]>('/forderungen/offen')

export const getKundenguthaben = (kundeId: number) =>
  request<Forderung[]>(`/forderungen/offen?kunde_id=${kundeId}`)

export const getLieferantenguthaben = (lieferantId: number) =>
  request<Forderung[]>(`/forderungen/offen?lieferant_id=${lieferantId}`)

export const forderungVerrechnen = (forderungId: number, rechnungId: number) =>
  request<Forderung>(`/forderungen/${forderungId}/verrechnen`, {
    method: 'POST',
    body: JSON.stringify({ rechnung_id: rechnungId }),
  })

export const createForderung = (data: {
  typ?: string
  betrag: number
  partner_typ?: string
  partner_id?: number
  rechnung_id?: number
  journal_id?: number
  notiz?: string
}) => request<Forderung>('/forderungen', { method: 'POST', body: JSON.stringify(data) })

export const forderungAusbuchen = (forderungId: number, kategorieId: number, notiz?: string) =>
  request<Forderung>(`/forderungen/${forderungId}/ausbuchen`, {
    method: 'PATCH',
    body: JSON.stringify({ kategorie_id: kategorieId, notiz }),
  })

export const getBankVorschlag = (data: {
  partner_name?: string | null
  verwendungszweck?: string | null
  betrag?: number | null
}) => request<AutoFilterVorschlag>('/auto-filter/vorschlag', { method: 'POST', body: JSON.stringify(data) })

// ── Cockpit ────────────────────────────────────────────────────────────────────

export type CockpitMonatsbalken = {
  monat: string
  monat_nr: number
  einnahmen: number
  ausgaben: number
  gewinn: number
  in_periode: boolean
}

export type CockpitKategorie = {
  name: string
  betrag: number
}

export type CockpitUStSatz = {
  satz: string
  betrag: number
}

export type CockpitDaten = {
  zeitraum_label: string
  kpis: {
    einnahmen: number
    ausgaben: number
    gewinn: number
    gewinn_marge_prozent: number
  }
  monatsbalken: CockpitMonatsbalken[]
  ausgaben_kategorien: CockpitKategorie[]
  einnahmen_nach_ust: CockpitUStSatz[]
  offene_anschaffungen?: OffeneAnschaffung[]  // Issue #607
}

export const getCockpit =(zeitraum: 'monat' | 'quartal' | 'jahr', wert: string) =>
  request<CockpitDaten>(`/cockpit?zeitraum=${zeitraum}&wert=${encodeURIComponent(wert)}`)

// Issue #603: Überleitung Dashboard-Kacheln (brutto) → Cockpit (netto, EÜR-relevant)
export interface UeberleitungZeile {
  kategorie_id: number | null
  kategorie: string
  kontenart: string | null
  euer_zeile: number | null
  anzahl: number
  brutto: number
  cockpit_einnahmen: number
  cockpit_ausgaben: number
  grund: string
}

export interface UeberleitungDaten {
  von: string
  bis: string
  eingaenge: UeberleitungZeile[]
  ausgaenge: UeberleitungZeile[]
  nicht_in_kacheln: UeberleitungZeile[]
  summen: { kachel_eingaenge: number; kachel_ausgaenge: number; cockpit_einnahmen: number; cockpit_ausgaben: number }
}

export const getCockpitUeberleitung = (von: string, bis: string) =>
  request<UeberleitungDaten>(`/cockpit/ueberleitung?von=${von}&bis=${bis}`)

// ---------------------------------------------------------------------------
// Datenübernahme / CSV-Import
// ---------------------------------------------------------------------------

export type ImportVorschauZeile = {
  zeile: number
  daten: Record<string, string>
  status: 'neu' | 'duplikat' | 'fehler'
  duplikat_id?: number | null
  fehler?: string | null
}

export type ImportSpaltenResponse = {
  spaltennamen: string[]
  vorschau: string[][]
  delimiter: string
  encoding: string
}

export type ImportMappingVorlage = {
  id: number
  name: string
  typ: string
  hat_header: boolean
  mapping_json: string
  typ_erkennung_aktiv: boolean
  erstellt_am: string
}

export type ImportErgebnis = {
  importiert: number
  aktualisiert: number
  ignoriert: number
  fehler: { zeile: number; fehler: string }[]
}

export type ImportZeileAktion = {
  zeile: number
  daten: Record<string, string>
  aktion: 'übernehmen' | 'ignorieren' | 'überschreiben'
  duplikat_id?: number | null
}

export async function getMusterCsv(typ: string): Promise<Blob> {
  const base = await getBaseUrl()
  const res = await apiFetch(`${base}/datenmigration/muster-csv/${typ}`)
  if (!res.ok) throw new Error(await res.text())
  return res.blob()
}

export async function getSpalten(datei: File, hatHeader: boolean): Promise<ImportSpaltenResponse> {
  const form = new FormData()
  form.append('datei', datei)
  form.append('hat_header', String(hatHeader))
  return request<ImportSpaltenResponse>('/datenmigration/spalten', { method: 'POST', body: form })
}

export async function getImportVorschau(
  typ: string,
  datei: File,
  hatHeader: boolean,
  mappingJson: string,
  typErkennungAktiv: boolean,
): Promise<ImportVorschauZeile[]> {
  const form = new FormData()
  form.append('datei', datei)
  form.append('hat_header', String(hatHeader))
  form.append('mapping_json', mappingJson)
  form.append('typ_erkennung_aktiv', String(typErkennungAktiv))
  return request<ImportVorschauZeile[]>(`/datenmigration/vorschau/${typ}`, { method: 'POST', body: form })
}

export const importDurchfuehren = (
  typ: string,
  zeilen: ImportZeileAktion[],
) =>
  request<ImportErgebnis>(`/datenmigration/importieren/${typ}`, {
    method: 'POST',
    body: JSON.stringify({ zeilen }),
  })

export const getMappingVorlagen = () =>
  request<ImportMappingVorlage[]>('/datenmigration/mapping-vorlagen')

export const saveMappingVorlage = (data: Omit<ImportMappingVorlage, 'id' | 'erstellt_am'>) =>
  request<ImportMappingVorlage>('/datenmigration/mapping-vorlagen', {
    method: 'POST',
    body: JSON.stringify(data),
  })

export const deleteMappingVorlage = (id: number) =>
  request<void>(`/datenmigration/mapping-vorlagen/${id}`, { method: 'DELETE' })

export type RechnungenImportVorschauZeile = {
  zeile: number
  rechnungsnummer: string | null
  partner: string | null
  datum: string | null
  brutto: string | null
  bezahlt_betrag: string | null
  bezahlt_am: string | null
  kategorie: string | null
  kategorie_quelle: string | null
  kategorie_match: boolean
  fehler: string[]
  warnungen: string[]
}
export type RechnungenImportZeileErgebnis = {
  zeile: number
  rechnungsnummer: string | null
  partner: string | null
  status: 'importiert' | 'uebersprungen' | 'fehler'
  begruendung: string | null
  rechnung_id: number | null
  zahlung_id: number | null
  warnungen: string[]
}
export type RechnungenImportErgebnis = {
  importiert: number
  uebersprungen: number
  fehler: number
  zeilen: RechnungenImportZeileErgebnis[]
}

export async function getRechnungenImportMuster(typ: 'rechnungen' | 'belege'): Promise<Blob> {
  const base = await getBaseUrl()
  const res = await apiFetch(`${base}/rechnungen-import/muster-csv/${typ}`)
  if (!res.ok) throw new Error(await res.text())
  return res.blob()
}

async function rechnungenImportRequest<T>(path: string, datei: File, typ: 'rechnungen' | 'belege', mapping: Record<string, string> = {}): Promise<T> {
  const form = new FormData()
  form.append('datei', datei)
  form.append('typ', typ)
  form.append('kategorie_mapping', JSON.stringify(mapping))
  return request<T>(`/rechnungen-import/${path}`, { method: 'POST', body: form })
}
export const getRechnungenImportVorschau = (datei: File, typ: 'rechnungen' | 'belege', mapping: Record<string, string>) =>
  rechnungenImportRequest<RechnungenImportVorschauZeile[]>('vorschau', datei, typ, mapping)
export const importRechnungenCsv = (datei: File, typ: 'rechnungen' | 'belege', mapping: Record<string, string>) =>
  rechnungenImportRequest<RechnungenImportErgebnis>('importieren', datei, typ, mapping)

// --- Mahnwesen (docs/plan-mahnwesen.md) ---
export type Mahnstufe = {
  id: number
  stufe: number
  bezeichnung: string
  tage_nach_faelligkeit: number
  tage_nach_vorheriger: number
  betreff_vorlage: string | null
  text_vorlage: string | null
  mahngebuehr_aktiv: boolean
  mahngebuehr_privat: string
  mahngebuehr_gewerblich: string
  aktiv: boolean
  anhang_rechnung: boolean
  anhang_bisherige_mahnungen: boolean
  anhang_kontokorrent: boolean
  loeschbar: boolean
}

export type MahnstufeCreate = Omit<Mahnstufe, 'id' | 'loeschbar'>
export type MahnstufeUpdate = Partial<MahnstufeCreate>

export type MahnwesenEinstellungen = {
  id: number
  aktiv: boolean
  automation_modus: 'manuell' | 'halb' | 'voll'
  versand_mail: boolean
  versand_pdf: boolean
  konsolidiert_ab_stufe: number  // 0 = nie zusammenfassen (Issue #635)
  kundensperrung_aktiv: boolean
  kundensperrung_warnung_ab_stufe: number | null
  kundensperrung_sperrung_ab_stufe: number | null
  verzugszinsen_aktiv: boolean
  verzugszinsen_ab_stufe: number
  basiszinssatz: string
  verzugszinsen_aufschlag_privat: string
  verzugszinsen_aufschlag_gewerblich: string
  mahnstufen: Mahnstufe[]
}

export type MahnwesenEinstellungenUpdate = Partial<Omit<MahnwesenEinstellungen, 'id' | 'mahnstufen'>>

export type MahnungFaelligItem = {
  rechnung_id: number
  rechnungsnummer: string | null
  kunde_id: number | null
  kunde_name: string
  faellig_am: string | null
  offener_betrag: string
  mahnstufe_aktuell: number
  empfohlene_stufe: number
  empfohlene_stufe_bezeichnung: string
}

export type MahnungVorschauPosition = {
  rechnung_id: number
  rechnungsnummer: string | null
  offener_betrag: string
  tage_ueberfaellig: number
}

export type MahnungVorschau = {
  kunde_id: number | null
  kunde_name: string
  stufe: number
  bezeichnung: string
  positionen: MahnungVorschauPosition[]
  offener_betrag_gesamt: string
  mahngebuehr: string
  verzugszinsen: string
  gebuehr_vorperioden: string
  gesamtforderung: string
}

export type Mahnung = {
  id: number
  mahnnummer: string | null
  kunde_id: number | null
  stufe: number
  bezeichnung: string | null
  erstellt_am: string
  versendet_am: string | null
  mahngebuehr: string
  verzugszinsen: string
  mahngebuehr_bezahlt: string
  verzugszinsen_bezahlt: string
  uebernommene_gebuehr_vorperioden: string
  uebertragen_in_mahnung_id: number | null
  offener_betrag_gesamt: string | null
  status: 'entwurf' | 'versendet' | 'storniert'
  rechnung_ids: number[]
}

export type MahnungHistorieItem = Mahnung & {
  kunde_name: string
  kunde_email: string | null
  kunde_email_cc?: string | null  // Issue #720
  rechnungsnummern: string
}

export type MahnwesenRechnungMini = {
  rechnung_id: number
  rechnungsnummer: string | null
  dokument_typ?: string | null
  faellig_am: string | null
  offener_betrag: string
  mahnstufe_aktuell: number
  zahlungserinnerung_faellig: boolean
  letzter_mahnung_status: 'entwurf' | 'versendet' | null
  /** Issue #635: Stufe, die für diese Rechnung allein ansteht (bei „nie zusammenfassen“ auch > 1) */
  faellige_stufe?: number | null
}

export type MahnwesenKundeUebersicht = {
  kunde_id: number
  kunde_name: string
  anzahl_offene_rechnungen: number
  aeltestes_faellig_am: string | null
  offener_betrag_gesamt: string
  aktionsfaellig: boolean
  naechste_stufe: number | null
  naechste_stufe_bezeichnung: string | null
  anzahl_zahlungserinnerung_faellig: number
  anzahl_entwurf: number
  anzahl_versendet: number
  anzahl_offen: number
  mahnsperre_bis: string | null
  mahnsperre_grund: string | null
  rechnungen: MahnwesenRechnungMini[]
  nur_offene_gebuehr: boolean
}

export const getMahnwesenEinstellungen = () =>
  request<MahnwesenEinstellungen>('/mahnwesen/einstellungen')
// Importierte Rechnung: im Altsystem bereits verschickte Mahnstufe (0 = keine) und deren Datum
export const setzeAltsystemMahnstufe = (rechnungId: number, stufe: number, datum: string | null) =>
  request<{ altsystem_mahnstufe: number; altsystem_gemahnt_am: string | null; mahnstufe_aktuell: number }>(
    `/mahnwesen/rechnungen/${rechnungId}/altsystem`,
    { method: 'PUT', body: JSON.stringify({ stufe, datum }) },
  )
export const updateMahnwesenEinstellungen = (data: MahnwesenEinstellungenUpdate) =>
  request<MahnwesenEinstellungen>('/mahnwesen/einstellungen', { method: 'PUT', body: JSON.stringify(data) })
export const createMahnstufe = (data: MahnstufeCreate) =>
  request<Mahnstufe>('/mahnwesen/mahnstufen', { method: 'POST', body: JSON.stringify(data) })
export const updateMahnstufe = (id: number, data: MahnstufeUpdate) =>
  request<Mahnstufe>(`/mahnwesen/mahnstufen/${id}`, { method: 'PUT', body: JSON.stringify(data) })
// Nur löschbar solange noch nie eine Mahnung diese Stufe verwendet hat (stufe.loeschbar) - sonst
// nur über updateMahnstufe(..., { aktiv: false }) deaktivierbar. Server lehnt es zur Sicherheit
// auch selbst ab, siehe mahnstufe_delete().
export const deleteMahnstufe = (id: number) =>
  request<void>(`/mahnwesen/mahnstufen/${id}`, { method: 'DELETE' })
export const getMahnungenFaellig = () =>
  request<MahnungFaelligItem[]>('/mahnwesen/faellig')
export const getMahnwesenKundenUebersicht = () =>
  request<MahnwesenKundeUebersicht[]>('/mahnwesen/kunden')
export const setMahnsperre = (kundeId: number, bis: string, grund?: string) =>
  request<void>(`/mahnwesen/kunden/${kundeId}/sperre`, { method: 'PUT', body: JSON.stringify({ bis, grund: grund || undefined }) })
export const clearMahnsperre = (kundeId: number) =>
  request<void>(`/mahnwesen/kunden/${kundeId}/sperre`, { method: 'DELETE' })
export const kundensperrungAufheben = (kundeId: number) =>
  request<void>(`/mahnwesen/kunden/${kundeId}/entsperren`, { method: 'POST' })
export const mahnungVorschau = (rechnung_ids: number[], stufe?: number) =>
  request<MahnungVorschau>('/mahnwesen/vorschau', { method: 'POST', body: JSON.stringify({ rechnung_ids, stufe }) })
export const mahnungErstellen = (rechnung_ids: number[], stufe?: number) =>
  request<Mahnung>('/mahnwesen/erstellen', { method: 'POST', body: JSON.stringify({ rechnung_ids, stufe }) })
/** Reine Gebühren-Eskalation ohne Rechnung (Kunde hat keine offene Rechnung mehr, aber noch
 *  offene Mahngebühr/Verzugszinsen - Kontokorrent-Konsistenz). */
export const mahnungVorschauGebuehr = (kundeId: number, stufe?: number) =>
  request<MahnungVorschau>('/mahnwesen/vorschau', { method: 'POST', body: JSON.stringify({ rechnung_ids: [], kunde_id: kundeId, stufe }) })
export const mahnungErstellenGebuehr = (kundeId: number, stufe?: number) =>
  request<Mahnung>('/mahnwesen/erstellen', { method: 'POST', body: JSON.stringify({ rechnung_ids: [], kunde_id: kundeId, stufe }) })
export const bezahleMahngebuehrKunde = (kundeId: number, betrag: string, datum: string, zahlungsart: string) =>
  request<{ verrechnet: string; kundenguthaben: string }>(`/mahnwesen/kunden/${kundeId}/gebuehr-zahlung`, {
    method: 'POST', body: JSON.stringify({ betrag, datum, zahlungsart }),
  })
export type MahnungZahlungPosition = { rechnung_id: number; rechnungsnummer: string | null; betrag: string }
export type MahnungZahlungResult = { verteilung: MahnungZahlungPosition[]; gebuehr_verrechnet: string; kundenguthaben: string }
/** Verteilt einen Zahlungseingang auf die Rechnungen einer (ggf. konsolidierten) Mahnung -
 *  älteste fällige Rechnung zuerst voll auffüllen, Rest gegen offene Mahngebühr/Verzugszinsen
 *  des Kunden, danach verbleibender Überschuss als Kundenguthaben. */
export const mahnungZahlungErfassen = (mahnungId: number, betrag: string, datum: string, zahlungsart: string) =>
  request<MahnungZahlungResult>(`/mahnwesen/${mahnungId}/zahlung`, {
    method: 'POST', body: JSON.stringify({ betrag, datum, zahlungsart }),
  })
export const deleteMahnung = (mahnungId: number) =>
  request<void>(`/mahnwesen/${mahnungId}`, { method: 'DELETE' })
export const getMahnungenHistorie = (status?: string) =>
  request<MahnungHistorieItem[]>(`/mahnwesen/mahnungen${status ? `?status=${status}` : ''}`)
export const getRechnungMahnungen = (rechnungId: number) =>
  request<Mahnung[]>(`/rechnungen/${rechnungId}/mahnungen`)
export const getKundeMahnungen = (kundeId: number) =>
  request<MahnungHistorieItem[]>(`/kunden/${kundeId}/mahnungen`)
/** Issue #621: Mahnnummer vergeben (Entwürfe haben noch keine) - vor Drucken, Thunderbird und
 *  Mailprogramm, damit Dateiname, Betreff und Text die Nummer schon kennen. */
export const vergebeMahnnummer = (mahnungId: number) =>
  request<{ mahnnummer: string | null }>(`/mahnwesen/${mahnungId}/nummer`, { method: 'POST' })
export const getMahnungPdfUrl = async (mahnungId: number, nurAnsehen = false, mahnnummer?: string | null): Promise<string> => {
  const base = await getBaseUrl()
  // Speichername wie mahnung_pdf_bytes() (api/mahnwesen.py)
  return mitDateiname(`${base}/mahnwesen/${mahnungId}/pdf${nurAnsehen ? '?nur_ansehen=true' : ''}`, mahnnummer || 'Mahnung')
}
/** Lädt das Inkasso-Paket (ZIP: Deckblatt, Kontokorrent, Rechnungs-/Mahnungs-PDFs) eines Kunden herunter. */
export async function downloadInkassoPaket(kundeId: number): Promise<void> {
  const base = await getBaseUrl()
  const res = await apiFetch(`${base}/mahnwesen/kunden/${kundeId}/inkasso-paket`)
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(String(err.detail ?? 'Inkasso-Paket fehlgeschlagen'))
  }
  const blob = await res.blob()
  const cd = res.headers.get('Content-Disposition') ?? ''
  const match = cd.match(/filename[*]?=(?:UTF-8''|"?)([^";\r\n]+)/i)
  await _triggerBlobDownload(blob, match?.[1]?.trim() ?? `Inkasso_Kunde_${kundeId}.zip`)
}

/** Lädt eine Mahnungs-PDF als Datei herunter (kein Viewer) - Mail-Fallback ohne SMTP,
 *  analog downloadPdfForMail(). Zählt wie Drucken/SMTP-Versand als "verlässt das Haus". */
// Issue #582: Zusatzanhänge der Mahnstufe (Rechnungen, bisherige Mahnungen, Kontokorrent)
// für Thunderbird bzw. das Mailprogramm - bisher nur beim SMTP-Versand
export const getMahnungZusatzanhaenge = (mahnungId: number) =>
  request<{ index: number; dateiname: string }[]>(`/mahnwesen/${mahnungId}/zusatzanhaenge`)
export async function getMahnungZusatzanhangUrl(mahnungId: number, index: number): Promise<string> {
  const base = await getBaseUrl()
  return `${base}/mahnwesen/${mahnungId}/zusatzanhaenge/${index}`
}
export async function downloadMahnungZusatzanhang(mahnungId: number, index: number, dateiname: string): Promise<void> {
  const res = await apiFetch(await getMahnungZusatzanhangUrl(mahnungId, index))
  if (!res.ok) throw new Error(`Anhang-Download fehlgeschlagen: ${res.status}`)
  await _triggerBlobDownload(await res.blob(), dateiname)
}

export async function downloadMahnungPdfForMail(mahnungId: number): Promise<void> {
  const base = await getBaseUrl()
  const res = await apiFetch(`${base}/mahnwesen/${mahnungId}/pdf?download=true`)
  if (!res.ok) throw new Error(`PDF-Download fehlgeschlagen: ${res.status}`)
  const blob = await res.blob()
  const cd = res.headers.get('Content-Disposition') ?? ''
  const match = cd.match(/filename[*]?=(?:UTF-8''|"?)([^";\r\n]+)/i)
  await _triggerBlobDownload(blob, match?.[1]?.trim() ?? 'mahnung.pdf')
}
