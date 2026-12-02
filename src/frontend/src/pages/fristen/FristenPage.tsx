import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { getFristen, type FristenResponse } from '../../api/client'
import { SelectFeld } from '@/components/SelectFeld'
import { PageContainer, PageHeader } from '@/components/page/page'
import { Alert, AlertDescription, AlertTitle } from '@/components/alert/components/alert'
import { LeerZustand } from '@/components/leer-zustand'
import { Calendar03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { Badge } from '@/components/status-badge/components/ui/badge'
import { cn } from 'cn'

// Art der Frist als Badge; die Farbe der Karte zeigt die Dringlichkeit
const TYP_BADGE: Record<string, 'info' | 'secondary' | 'merged'> = {
  UStVA: 'info',
  'ESt-VZ': 'secondary',
  'GewSt-VZ': 'merged',
}

function datumDE(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

function tageNoch(iso: string): number {
  const heute = new Date()
  heute.setHours(0, 0, 0, 0)
  const frist = new Date(iso)
  return Math.round((frist.getTime() - heute.getTime()) / 86_400_000)
}

function dringlichkeitText(tage: number): string {
  if (tage < 0) return 'abgelaufen'
  if (tage === 0) return 'heute!'
  return `in ${tage} ${tage === 1 ? 'Tag' : 'Tagen'}`
}

/** Variante der Notra-Alert-Karte nach Dringlichkeit */
function dringlichkeitVariante(tage: number): 'destructive' | 'warning' | 'default' {
  if (tage <= 7) return 'destructive'
  if (tage <= 30) return 'warning'
  return 'default'
}

const MONATE_OPTIONS = [
  { value: 3, label: '3 Monate' },
  { value: 6, label: '6 Monate' },
  { value: 12, label: '12 Monate' },
]

export function FristenPage() {
  const [monate, setMonate] = useState(3)

  const { data, isLoading, error } = useQuery<FristenResponse>({
    queryKey: ['fristen', monate],
    queryFn: () => getFristen(monate),
    staleTime: 60_000,
  })

  return (
    <PageContainer>
      <PageHeader
        title="Steuer-Fristenliste"
        description={data?.bundesland_name && <>
          Bundesland: {data.bundesland_name}
          {data.dauerfristverlaengerung && ' · Dauerfristverlängerung aktiv'}
        </>}
        actions={<SelectFeld
          value={monate}
          onChange={e => setMonate(Number(e.target.value))}
        >
          {MONATE_OPTIONS.map(o => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
        </SelectFeld>}
      />

      {!data?.konfiguriert && !isLoading && (
        <Alert variant="warning">
          <AlertTitle>Bundesland nicht hinterlegt</AlertTitle>
          <AlertDescription>
            Hinterlege dein Bundesland in{' '}
            <Link to="/unternehmen?tab=steuer">Einstellungen → Unternehmen → Steuer &amp; Recht</Link>,
            damit Fristverschiebungen durch Feiertage korrekt berechnet werden.
          </AlertDescription>
        </Alert>
      )}

      {data?.ist_kleinunternehmer && (
        <Alert variant="info">
          Als Kleinunternehmer §19 bist du von der UStVA befreit. Nur ESt- und GewSt-Vorauszahlungen werden angezeigt,
          falls du diese in den Stammdaten aktiviert hast.
        </Alert>
      )}

      {isLoading && (
        <LeerZustand laedt text="Lade Fristen…" />
      )}

      {error && (
        <Alert variant="destructive">Fehler beim Laden der Fristen.</Alert>
      )}

      {data && !isLoading && data.fristen.length === 0 && (
        <LeerZustand
          icon={Calendar03Icon}
          text={<>
            Keine Fristen im gewählten Zeitraum.
            {!data.est_aktiv && !data.gewst_aktiv && !data.ist_kleinunternehmer && (
              <span className="mt-1 block text-xs">Aktiviere ESt- oder GewSt-Vorauszahlungen in den Stammdaten für mehr Termine.</span>
            )}
          </>}
        />
      )}

      {data && !isLoading && data.fristen.length > 0 && (
        <div className="space-y-3" role="list" aria-label="Fristen">
          {data.fristen.map((f, i) => {
            const tage = tageNoch(f.faellig)
            const verschoben = f.faellig !== f.faellig_original
            const variante = dringlichkeitVariante(tage)
            return (
              <Alert
                key={i}
                // Listeneintrag statt role="alert": sonst liest der Screenreader jede Frist als Warnung vor
                role="listitem"
                variant={variante}
                icon={variante === 'default' ? <HugeiconsIcon icon={Calendar03Icon} strokeWidth={2} /> : undefined}
                action={
                  <div className="text-right">
                    <div className="text-foreground text-sm font-semibold tabular-nums">{datumDE(f.faellig)}</div>
                    <div className={cn('text-xs', variante === 'default' ? 'text-muted-foreground' : 'font-semibold text-(--alert-tone)')}>
                      {dringlichkeitText(tage)}
                    </div>
                  </div>
                }
              >
                <AlertTitle className="flex min-w-0 items-center gap-2">
                  <Badge shape="rounded" variant={TYP_BADGE[f.typ] ?? 'outline'}>{f.typ}</Badge>
                  <span className="truncate">{f.bezeichnung}</span>
                </AlertTitle>
                {(f.hinweis || verschoben) && (
                  <AlertDescription>
                    {f.hinweis && <p>{f.hinweis}</p>}
                    {verschoben && <p>Ursprünglich {datumDE(f.faellig_original)} – auf nächsten Werktag verschoben</p>}
                  </AlertDescription>
                )}
              </Alert>
            )
          })}
        </div>
      )}

      <p className="text-muted-foreground text-center text-xs">
        Alle Angaben ohne Gewähr. Fristen können sich durch individuelle Bescheide oder Dauerfristverlängerung verschieben.
        Kein Ersatz für steuerliche Beratung.
      </p>
    </PageContainer>
  )
}
