import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  stornoJournaleintrag, getUnternehmen, getJournalBelegUrl, getJournalAnhangUrl, journalBelege, openUrl, isTauri, type JournalEintrag,
  signaturAlsText, zahlungsartAnzeige,
} from '../../api/client'
import { InfoTooltip } from '../../components/InfoTooltip'
import { sendeUeberThunderbird, ThunderbirdNichtGefundenError } from '../../utils/thunderbirdVersand'

function BelegnrKopieren({ belegnr }: { belegnr: string }) {
  const [kopiert, setKopiert] = useState(false)

  function kopieren() {
    navigator.clipboard.writeText(belegnr).then(() => {
      setKopiert(true)
      setTimeout(() => setKopiert(false), 1500)
    })
  }

  return (
    <button
      type="button"
      onClick={kopieren}
      title="Belegnummer in Zwischenablage kopieren"
      className="inline-flex items-center gap-1 font-mono hover:text-blue-500 dark:hover:text-blue-400 transition-colors cursor-copy select-all"
    >
      {kopiert ? (
        <span className="text-green-500 dark:text-green-400 not-italic">✓ Kopiert</span>
      ) : (
        <>
          {belegnr}
          <svg xmlns="http://www.w3.org/2000/svg" className="w-3.5 h-3.5 opacity-50" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <rect x="9" y="9" width="13" height="13" rx="2" ry="2"/>
            <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>
          </svg>
        </>
      )}
    </button>
  )
}

interface Props {
  eintrag: JournalEintrag
  bereitsStorniert: boolean
  onClose: () => void
  onBearbeiten?: (eintrag: JournalEintrag) => void
}

function formatEuro(val: string): string {
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(parseFloat(val))
}

async function oeffneBelegFenster(id: number, drucken: boolean) {
  const url = await getJournalBelegUrl(id, drucken)
  await openUrl(url)
}

function istImKorrekturfenster(erstellt_am: string): boolean {
  // Backend gibt UTC ohne Z-Suffix zurück → explizit als UTC parsen
  const utc = erstellt_am.endsWith('Z') || erstellt_am.includes('+') ? erstellt_am : erstellt_am + 'Z'
  return (Date.now() - new Date(utc).getTime()) < 6 * 60 * 1000  // 6 Min. (Server: 5 Min.)
}

export function BuchungDetail({ eintrag: e, bereitsStorniert, onClose, onBearbeiten }: Props) {
  const qc = useQueryClient()
  const [stornoGrund, setStornoGrund] = useState('')
  const [zeigStornoEingabe, setZeigStornoEingabe] = useState(false)
  const [zeigMailEingabe, setZeigMailEingabe] = useState(false)
  const [mailAdresse, setMailAdresse] = useState('')
  const [belegHinweis, setBelegHinweis] = useState(false)
  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 10 })

  const stornoMutation = useMutation({
    mutationFn: () => stornoJournaleintrag(e.id, stornoGrund),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['journal'] })
      qc.invalidateQueries({ queryKey: ['monats-uebersicht'] })
      onClose()
    },
  })

  const istStorno = !!e.ist_storno
  const istRechnungsBuchung = !!e.rechnung_id
  const kannStorniert = !istStorno && !bereitsStorniert && !istRechnungsBuchung
  const datum = e.datum.split('-').reverse().join('.')

  async function handleMail() {
    const email = e.kunde_email || mailAdresse.trim()
    if (!email) {
      setZeigMailEingabe(true)
      return
    }

    // Issue #582: Thunderbird (falls aktiviert) mit Buchungsbeleg und allen angehängten Belegen
    if (unternehmen?.thunderbird_aktiv) {
      try {
        let text = `anbei der Beleg vom ${datum}.\n\nBeleg-Nr.: ${e.belegnr}\nBetrag: ${formatEuro(e.brutto_betrag)}`
        if (unternehmen.mail_signatur) text += `\n\n${signaturAlsText(unternehmen.mail_signatur)}`
        const anhaenge = [
          { url: await getJournalBelegUrl(e.id, false, true), dateiname: `Beleg_${e.belegnr}.pdf` },
          ...await Promise.all(journalBelege(e).map(async (a) => ({
            url: await getJournalAnhangUrl(e.id, a.anhang_id || undefined), dateiname: a.original_name,
          }))),
        ]
        await sendeUeberThunderbird({ an: email, betreff: `Beleg ${e.belegnr}`, text, anhaenge })
      } catch (err) {
        window.alert(err instanceof ThunderbirdNichtGefundenError
          ? 'Thunderbird wurde nicht gefunden. Prüfe die Installation oder schalte den Thunderbird-Versand in den Einstellungen aus.'
          : err instanceof Error ? err.message : 'Unbekannter Fehler beim Thunderbird-Versand')
      }
      setZeigMailEingabe(false)
      setMailAdresse('')
      return
    }

    // Beleg als Download speichern damit er manuell angehängt werden kann
    const belegUrl = await getJournalBelegUrl(e.id, false, true)
    await openUrl(belegUrl)
    setBelegHinweis(true)

    const subject = encodeURIComponent(`Beleg ${e.belegnr}`)
    let bodyText = `anbei der Beleg vom ${datum}.\n\nBeleg-Nr.: ${e.belegnr}\nBetrag: ${formatEuro(e.brutto_betrag)}\n\nBitte den heruntergeladenen Beleg als Anhang einfügen.`
    if (unternehmen?.mail_signatur) {
      bodyText += `\n\n${signaturAlsText(unternehmen.mail_signatur)}`
    }
    const body = encodeURIComponent(bodyText)
    const mailtoUrl = `mailto:${email}?subject=${subject}&body=${body}`
    if (isTauri()) {
      await openUrl(mailtoUrl)
    } else {
      window.location.href = mailtoUrl
    }
    setZeigMailEingabe(false)
    setMailAdresse('')
  }

  return (
    <tr>
      <td colSpan={7} className="bg-slate-50 dark:bg-slate-900 border-b border-slate-200 dark:border-slate-700 px-4 py-4">

        {/* Aktionsleiste – waagerecht als erste Zeile */}
        {istRechnungsBuchung ? (
          <div className="mb-4 flex items-start gap-2 bg-amber-50 dark:bg-amber-950 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-2 text-sm text-amber-800 dark:text-amber-300">
            <span className="shrink-0 mt-0.5">🧾</span>
            <span>
              Diese Buchung gehört zu Rechnung <strong>{e.rechnung_nr ?? `#${e.rechnung_id}`}</strong> und kann nur über die Rechnung verwaltet werden.
              Drucken, Mail und Storno sind hier gesperrt.
            </span>
          </div>
        ) : (
          <div className="flex flex-wrap gap-2 mb-4">
            {onBearbeiten && !istStorno && !bereitsStorniert && (
              <button
                onClick={() => { onClose(); onBearbeiten(e) }}
                className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-blue-300 dark:border-blue-600 rounded-lg hover:bg-blue-50 dark:hover:bg-blue-950 text-blue-600 dark:text-blue-400"
                title={istImKorrekturfenster(e.erstellt_am) ? 'Direktkorrektur – kein neuer Eintrag' : 'Erzeugt Storno + neue Buchung (GoBD)'}
              >
                ✏️ Bearbeiten{!istImKorrekturfenster(e.erstellt_am) && <span className="text-xs opacity-60 ml-0.5">(Storno)</span>}
              </button>
            )}
            <button
              onClick={() => oeffneBelegFenster(e.id, true)}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-white dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300"
            >
              🖨️ Drucken
            </button>
            <button
              onClick={() => oeffneBelegFenster(e.id, false)}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-white dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300"
            >
              📄 PDF öffnen
            </button>
            {!istStorno && (
              <button
                onClick={handleMail}
                className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-slate-300 dark:border-slate-600 rounded-lg hover:bg-white dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300"
              >
                ✉️ Mail senden{!e.kunde_email ? ' …' : ''}
              </button>
            )}
            {kannStorniert && !zeigStornoEingabe && (
              <div className="flex items-center gap-1">
                <button
                  onClick={() => setZeigStornoEingabe(true)}
                  className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-red-200 rounded-lg hover:bg-red-50 text-red-600"
                >
                  ✕ Stornieren
                </button>
                <InfoTooltip text="Journaleinträge sind nach GoBD §146 unveränderbar – löschen ist nicht erlaubt. Eine Stornierung erzeugt einen Gegeneintrag mit negativem Betrag. Beide Buchungen bleiben sichtbar und bilden gemeinsam die korrekte Buchungshistorie." side="bottom" />
              </div>
            )}
            {bereitsStorniert && (
              <span className="self-center text-xs text-slate-400 dark:text-slate-500 italic">Bereits storniert</span>
            )}
          </div>
        )}

        {/* Issue #569: angehängten Beleg (Quittung, Vertrag …) ansehen - „PDF öffnen“ zeigt nur
            den von RechnungsFee erzeugten Buchungsbeleg */}
        {/* Issue #568 Stufe 2: alle angehängten Belege */}
        {journalBelege(e).length > 0 && (
          <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
            <span className="text-slate-500 dark:text-slate-400">
              📎 {journalBelege(e).length === 1 ? 'Angehängter Beleg:' : 'Angehängte Belege:'}
            </span>
            {journalBelege(e).map((a) => (
              <button
                key={a.anhang_id || a.id}
                type="button"
                onClick={async () => openUrl(await getJournalAnhangUrl(e.id, a.anhang_id || undefined))}
                className="text-blue-600 dark:text-blue-400 hover:underline truncate text-left"
                title="Angehängten Beleg ansehen"
              >
                {a.original_name}
              </button>
            ))}
          </div>
        )}

        {belegHinweis && (
          <div className="mb-3 flex items-start gap-2 bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-lg px-3 py-2 text-xs text-blue-800 dark:text-blue-300">
            <span className="shrink-0 mt-0.5">📎</span>
            <span>Der Beleg wurde geöffnet – bitte als Anhang zur Mail hinzufügen.</span>
          </div>
        )}

        {/* Mail-Eingabe (wenn kein Kunde oder keine E-Mail hinterlegt) */}
        {zeigMailEingabe && (
          <div className="mb-3 flex gap-2 items-center">
            <input
              type="email"
              value={mailAdresse}
              onChange={(ev) => setMailAdresse(ev.target.value)}
              placeholder="E-Mail-Adresse eingeben…"
              className="flex-1 border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-400 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100 dark:placeholder-slate-400"
              autoFocus
              onKeyDown={(ev) => ev.key === 'Enter' && handleMail()}
            />
            <button
              onClick={handleMail}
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

        {/* Storno-Eingabe */}
        {zeigStornoEingabe && (
          <div className="mb-3 flex gap-2 items-center">
            <input
              type="text"
              value={stornoGrund}
              onChange={(ev) => setStornoGrund(ev.target.value)}
              placeholder="Storno-Grund eingeben…"
              className="flex-1 border border-slate-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-red-400 dark:bg-slate-700 dark:border-slate-600 dark:text-slate-100 dark:placeholder-slate-400"
              autoFocus
            />
            <button
              onClick={() => stornoMutation.mutate()}
              disabled={!stornoGrund.trim() || stornoMutation.isPending}
              className="px-3 py-1.5 bg-red-600 text-white rounded-lg text-sm hover:bg-red-700 disabled:opacity-50"
            >
              {stornoMutation.isPending ? '…' : 'Bestätigen'}
            </button>
            <button
              onClick={() => { setZeigStornoEingabe(false); setStornoGrund('') }}
              className="px-3 py-1.5 border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 rounded-lg text-sm hover:bg-slate-50 dark:hover:bg-slate-700"
            >
              Abbrechen
            </button>
          </div>
        )}
        {stornoMutation.isError && (
          <p className="mb-3 text-red-600 text-xs">{(stornoMutation.error as Error).message}</p>
        )}

        {/* Betragsdetails + Kundendaten */}
        <div className="flex gap-6">
          <div className="flex-1 text-sm space-y-1">
            {e.kategorie_name && (
              <div className="flex justify-between text-slate-500 dark:text-slate-400">
                <span>Kategorie</span>
                <span className="text-slate-700 dark:text-slate-200">{e.kategorie_name}</span>
              </div>
            )}
            <div className="flex justify-between text-slate-500 dark:text-slate-400">
              <span title="ohne MwSt">Netto</span>
              <span>{formatEuro(e.netto_betrag)}</span>
            </div>
            <div className="flex justify-between text-slate-500 dark:text-slate-400">
              <span>USt {e.ust_satz} %</span>
              <span>{formatEuro(e.ust_betrag)}</span>
            </div>
            {e.steuerbefreiung_grund && (
              <div className="text-xs text-slate-400 dark:text-slate-500">{e.steuerbefreiung_grund}</div>
            )}
            <div className="flex justify-between font-semibold text-slate-800 dark:text-slate-100 border-t border-slate-200 dark:border-slate-700 pt-1">
              <span title="mit MwSt">Brutto</span>
              <span>{formatEuro(e.brutto_betrag)}</span>
            </div>
            <div className="text-xs text-slate-400 dark:text-slate-500 pt-1 flex items-center gap-1 flex-wrap">
              {e.externe_belegnr && <span>Ext. Belegnr.: {e.externe_belegnr} &nbsp;·&nbsp;</span>}
              {e.zahlungsart === 'Keine' ? '—' : zahlungsartAnzeige(e)} &nbsp;·&nbsp; {new Date(e.erstellt_am).toLocaleString('de-DE')}
              &nbsp;·&nbsp;
              <BelegnrKopieren belegnr={e.belegnr} />
            </div>
          </div>

          <div className="w-52 text-sm">
            {e.kunde_name ? (
              <div className="space-y-0.5">
                <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1">Kunde</p>
                <p className="font-medium text-slate-800 dark:text-slate-100">{e.kunde_name}</p>
                {e.kunde_email ? (
                  <button
                    type="button"
                    onClick={() => openUrl(`mailto:${e.kunde_email}`)}
                    className="text-blue-600 dark:text-blue-400 hover:underline text-xs break-all text-left"
                  >
                    {e.kunde_email}
                  </button>
                ) : (
                  <p className="text-xs text-slate-400 dark:text-slate-500 italic">Keine E-Mail hinterlegt</p>
                )}
              </div>
            ) : e.lieferant_name ? (
              /* Issue #566: Lieferant bei direkt gebuchten Ausgaben */
              <div className="space-y-0.5">
                <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wide mb-1">Lieferant</p>
                <p className="font-medium text-slate-800 dark:text-slate-100">{e.lieferant_name}</p>
              </div>
            ) : (
              <p className="text-slate-300 dark:text-slate-600 text-xs italic">
                {e.art === 'Ausgabe' ? 'Kein Lieferant verknüpft' : 'Kein Kunde verknüpft'}
              </p>
            )}
          </div>
        </div>

      </td>
    </tr>
  )
}
