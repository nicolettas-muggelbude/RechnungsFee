import { useState, useEffect } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { getKontenAlle, updateKonto, deleteKonto, getKontoDatevVorschlag, type Konto } from '../../api/client'
import { KontoModal } from '../../components/KontoModal'
import { PageContainer, PageHeader } from '@/components/page/page'
import { Button } from '@/components/button/components/button'
import { TitleCard } from '@/components/card/components/title-card'

const KONTOARTEN: Record<Konto['kontoart'], { label: string; cls: string }> = {
  bank:                  { label: 'Bankkonto',             cls: 'bg-blue-100 text-blue-700 dark:bg-blue-900 dark:text-blue-300' },
  zahlungsdienstleister: { label: 'Zahlungsdienstleister', cls: 'bg-violet-100 text-violet-700 dark:bg-violet-900 dark:text-violet-300' },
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
          initialIban={modal === 'neu' ? vorbelegung?.iban : undefined}
          initialKennung={modal === 'neu' ? vorbelegung?.kennung : undefined}
          initialName={modal === 'neu' ? vorbelegung?.name : undefined}
          onClose={() => { setModal(null); setVorbelegung(undefined) }}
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
