import { useState, useEffect } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { getKontenAlle, updateKonto, deleteKonto, getKontoDatevVorschlag, getKontostaende, getUnternehmen, type Konto } from '../../api/client'
import { useMxAuto } from '../../hooks/useAnsicht'
import { KontoModal } from '../../components/KontoModal'
import { KontoblattDialog } from '../../components/KontoblattDialog'
import { DatevDoppeltHinweis } from '../../components/DatevDoppeltHinweis'
import { datevDoppeltFuerKonto, datevGlobaleNummern } from '../../utils/datevNummern'

const KONTOARTEN: Record<Konto['kontoart'], { label: string; cls: string }> = {
  bank:                  { label: 'Bankkonto',             cls: 'bg-blue-100 text-blue-700 dark:bg-blue-900 dark:text-blue-300' },
  zahlungsdienstleister: { label: 'Zahlungsdienstleister', cls: 'bg-violet-100 text-violet-700 dark:bg-violet-900 dark:text-violet-300' },
  kasse:                 { label: 'Kasse',                 cls: 'bg-amber-100 text-amber-700 dark:bg-amber-900 dark:text-amber-300' },
}

const KONTOTYPEN: Record<Konto['kontotyp'], string> = {
  geschaeftlich: 'Geschäftlich',
  mischkonto:    'Mischkonto',
  privat:        'Privat',
}

function formatIban(iban: string) {
  return iban.replace(/(.{4})/g, '$1 ').trim()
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
      <button
        type="button"
        onClick={() => uebernehmen.mutate(data.kontonummer!)}
        disabled={uebernehmen.isPending}
        className="mt-1.5 px-2.5 py-1 rounded-lg bg-amber-600 text-white font-medium hover:bg-amber-700 disabled:opacity-50"
      >
        {data.kontonummer} übernehmen
      </button>
    </div>
  )
}

// ---------------------------------------------------------------------------
// KontenPage
// ---------------------------------------------------------------------------

export function KontenPage() {
  const mxAuto = useMxAuto()
  const qc = useQueryClient()
  const [modal, setModal] = useState<'neu' | Konto | null>(null)
  const [vorbelegung, setVorbelegung] = useState<{ iban?: string; kennung?: string; name?: string } | undefined>()
  const [zuLoeschen, setZuLoeschen] = useState<Konto | null>(null)
  const [loeschFehler, setLoeschFehler] = useState<string | null>(null)
  const [searchParams] = useSearchParams()

  useEffect(() => {
    const iban = searchParams.get('iban')
    const kennung = searchParams.get('kennung')
    if (iban) { setVorbelegung({ iban }); setModal('neu') }
    else if (kennung) { setVorbelegung({ kennung, name: searchParams.get('name') ?? '' }); setModal('neu') }
  }, [])

  const { data: konten = [], isLoading } = useQuery({
    queryKey: ['konten'],
    queryFn: getKontenAlle,
  })
  // Issue #670: Kontostände nur mit Schalter unter Funktionen
  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen })
  const kontostaendeAktiv = !!unternehmen?.kontostaende_aktiv
  const { data: staende } = useQuery({
    // alles, was die Zuordnung ändert (aktiv, Standard, Kontoart), lädt die Stände neu
    queryKey: ['kontostaende', konten.map(k =>
      `${k.id}:${k.aktiv}:${k.ist_standard}:${k.kontoart}:${k.anfangsbestand}:${k.anfangsbestand_datum}`).join(',')],
    queryFn: getKontostaende,
    enabled: kontostaendeAktiv,
  })
  const [kontoblatt, setKontoblatt] = useState<Konto | null>(null)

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
    <div className={`p-6 max-w-2xl ${mxAuto}`}>
      {/* Header */}
      <div className="flex items-center justify-between mb-6">
        <div>
          <h2 className="text-2xl font-bold text-slate-800 dark:text-slate-100">Bankkonten</h2>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">
            Bankkonten und Zahlungsdienstleister für den Bank-Import
          </p>
        </div>
        <button
          onClick={() => setModal('neu')}
          className="flex items-center gap-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium px-4 py-2 rounded-lg transition-colors"
        >
          + Neues Konto
        </button>
      </div>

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
          <div
            key={k.id}
            className={`bg-white dark:bg-slate-800 border rounded-xl px-5 py-4 flex items-start justify-between gap-4 transition-opacity ${
              k.aktiv
                ? 'border-slate-200 dark:border-slate-700'
                : 'border-slate-100 dark:border-slate-800 opacity-50'
            }`}
          >
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="font-semibold text-slate-800 dark:text-slate-100">{k.name}</span>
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
              {k.aktiv && unternehmen && (
                <DatevDoppeltHinweis nummer={k.datev_kontonummer}
                  andere={datevDoppeltFuerKonto(k.datev_kontonummer, k.kontoart, k.id, konten, datevGlobaleNummern(unternehmen))} />
              )}
              {!k.datev_kontonummer && k.aktiv && k.kontoart === 'zahlungsdienstleister' && <DatevNummerVorschlag konto={k} />}
              {kontostaendeAktiv && k.aktiv && (() => {
                const s = staende?.konten.find(x => x.konto_id === k.id)
                return (
                  <p className="text-sm mt-1.5">
                    {s?.saldo != null ? (
                      <span className="font-medium text-slate-700 dark:text-slate-200">
                        Kontostand: {Number(s.saldo).toLocaleString('de-DE', { style: 'currency', currency: 'EUR' })}
                      </span>
                    ) : (
                      <span className="text-amber-700 dark:text-amber-400">Anfangsbestand fehlt</span>
                    )}
                    <button type="button" onClick={() => setKontoblatt(k)} className="ml-3 text-blue-600 dark:text-blue-400 hover:underline">
                      Kontoblatt
                    </button>
                  </p>
                )
              })()}
            </div>
            <div className="flex items-center gap-1 shrink-0 pt-0.5">
              <button
                onClick={() => setModal(k)}
                title="Bearbeiten"
                className="p-1.5 text-slate-400 hover:text-blue-600 dark:hover:text-blue-400 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-700 transition-colors"
              >✏️</button>
              <button
                onClick={() => toggleAktiv.mutate(k)}
                title={k.aktiv ? 'Deaktivieren' : 'Aktivieren'}
                className="p-1.5 text-slate-400 hover:text-amber-600 dark:hover:text-amber-400 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-700 transition-colors"
              >{k.aktiv ? '🔒' : '🔓'}</button>
              <button
                onClick={() => { setZuLoeschen(k); setLoeschFehler(null) }}
                title="Löschen"
                className="p-1.5 text-slate-400 hover:text-red-600 dark:hover:text-red-400 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-700 transition-colors"
              >🗑️</button>
            </div>
          </div>
        ))}
      </div>

      {/* Neu / Bearbeiten Modal */}
      {modal !== null && (
        <KontoModal
          konto={modal === 'neu' ? null : modal}
          initialIban={modal === 'neu' ? vorbelegung?.iban : undefined}
          initialKennung={modal === 'neu' ? vorbelegung?.kennung : undefined}
          initialName={modal === 'neu' ? vorbelegung?.name : undefined}
          onClose={() => { setModal(null); setVorbelegung(undefined) }}
        />
      )}

      {kontoblatt && <KontoblattDialog konto={kontoblatt} onClose={() => setKontoblatt(null)} />}

      {kontostaendeAktiv && !!staende?.nicht_zugeordnet && (
        <p role="status" className="mt-4 text-xs bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 text-amber-900 dark:text-amber-100 rounded-lg px-3 py-2">
          {staende.nicht_zugeordnet} Buchung{staende.nicht_zugeordnet === 1 ? '' : 'en'} ohne eindeutiges Konto: Es gibt mehrere Konten derselben Art und keins ist als Standard markiert. Diese Buchungen fehlen in den Kontoständen.
        </p>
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
              <button onClick={() => setZuLoeschen(null)} className="px-4 py-2 text-sm text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700 rounded-lg transition-colors">
                Abbrechen
              </button>
              <button
                onClick={() => loeschen.mutate(zuLoeschen.id!)}
                disabled={loeschen.isPending}
                className="px-4 py-2 text-sm font-medium bg-red-600 hover:bg-red-700 disabled:bg-red-300 text-white rounded-lg transition-colors"
              >{loeschen.isPending ? 'Löscht…' : 'Löschen'}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
