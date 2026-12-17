// Issue #670: Zahlungskonto beim Buchen wählen – nur mit eingeschalteten Kontoständen und nur, wenn
// es zur Zahlungsart mehrere aktive Konten gibt. Leer = Standardkonto der Zahlungsart (die
// Auswertung ordnet die Buchung dann dort zu), Bedienung mit einem Konto bleibt unverändert.
import { useQuery } from '@tanstack/react-query'
import { getKonten, getUnternehmen } from '../api/client'
import { kontoartFuerZahlungsart } from '../utils/zahlungskonto'

export function ZahlungskontoAuswahl({ zahlungsart, value, onChange, className, id = 'zahlungskonto' }: {
  zahlungsart: string
  value: number | null
  onChange: (kontoId: number | null) => void
  className?: string
  id?: string
}) {
  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen, staleTime: 1000 * 60 * 5 })
  const aktiv = !!unternehmen?.kontostaende_aktiv
  const { data: konten = [] } = useQuery({
    queryKey: ['konten', 'aktiv'], queryFn: getKonten, enabled: aktiv, staleTime: 1000 * 60,
  })
  const art = kontoartFuerZahlungsart(zahlungsart)
  const passend = art ? konten.filter(k => k.kontoart === art) : []
  if (!aktiv || passend.length < 2) return null

  const standard = art === 'bank' ? passend.find(k => k.ist_standard) : undefined
  return (
    <div>
      <label htmlFor={id} className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">Konto</label>
      <select
        id={id}
        value={value ?? ''}
        onChange={e => onChange(e.target.value ? Number(e.target.value) : null)}
        className={className ?? 'w-full border border-slate-300 dark:border-slate-600 rounded-lg px-3 py-2 text-sm dark:bg-slate-700 dark:text-slate-100'}
      >
        <option value="">{standard ? `Standardkonto (${standard.name})` : 'Ohne Zuordnung'}</option>
        {passend.map(k => <option key={k.id} value={k.id}>{k.name}</option>)}
      </select>
    </div>
  )
}
