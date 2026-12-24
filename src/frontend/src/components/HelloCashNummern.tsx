// Issue #647: helloCash-Nummern eines Kunden (mehrere, wenn Dubletten in helloCash zugeordnet
// wurden), je mit „lösen“ für versehentliche Zuordnungen. Gelöste Einträge erscheinen wieder unter
// Kunden → „Aus helloCash“.
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { getHelloCashKundenVerknuepfungen, helloCashKundenVerknuepfungLoesen } from '../api/client'

export function HelloCashNummern({ kundeId, loesbar }: { kundeId: number; loesbar: boolean }) {
  const qc = useQueryClient()
  const { data: verknuepfungen = [] } = useQuery({
    queryKey: ['hellocash-verknuepfungen', kundeId],
    queryFn: () => getHelloCashKundenVerknuepfungen(kundeId),
  })

  async function loesen(id: number, nummer: string) {
    if (!window.confirm(`Zuordnung zu helloCash-Nr. ${nummer} lösen? Der Eintrag erscheint danach wieder unter „Aus helloCash“.`)) return
    try {
      await helloCashKundenVerknuepfungLoesen(id)
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Lösen fehlgeschlagen')
    }
    qc.invalidateQueries({ queryKey: ['hellocash-verknuepfungen', kundeId] })
    qc.invalidateQueries({ queryKey: ['kunden'] })
  }

  if (verknuepfungen.length === 0) return null
  return (
    <div>
      <span className="font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1">helloCash-Nr.</span>
      {verknuepfungen.map(v => {
        const nummer = v.hellocash_nummer ?? `ID ${v.hellocash_id}`
        return (
          <span key={v.id} className="flex items-center gap-2">
            <span className="text-slate-700 dark:text-slate-200 font-mono">{nummer}</span>
            {loesbar && (
              <button type="button" onClick={() => loesen(v.id, nummer)}
                title="Zuordnung zu diesem helloCash-Kunden lösen"
                className="text-xs text-slate-400 hover:text-red-600 dark:hover:text-red-400 underline">
                lösen
              </button>
            )}
          </span>
        )
      })}
    </div>
  )
}
