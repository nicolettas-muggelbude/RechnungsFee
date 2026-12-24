// Issue #647: helloCash-Nummern eines Kunden (mehrere, wenn Dubletten in helloCash zugeordnet
// wurden), je mit „lösen“ für versehentliche Zuordnungen. Ohne Verknüpfung: „An helloCash
// übertragen“ legt den Kunden in helloCash an. Lösen und Übertragen nur mit eingeschalteter
// Anbindung (aktiv), sonst nur Anzeige.
import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { getHelloCashKundenVerknuepfungen, helloCashKundenVerknuepfungLoesen, helloCashKundeUebertragen } from '../api/client'

const LABEL = 'font-medium text-slate-400 dark:text-slate-500 uppercase tracking-wide block mb-1'

export function HelloCashNummern({ kundeId, aktiv }: { kundeId: number; aktiv: boolean }) {
  const qc = useQueryClient()
  const [laeuft, setLaeuft] = useState(false)
  const { data: verknuepfungen, isLoading } = useQuery({
    queryKey: ['hellocash-verknuepfungen', kundeId],
    queryFn: () => getHelloCashKundenVerknuepfungen(kundeId),
  })

  function neuLaden() {
    qc.invalidateQueries({ queryKey: ['hellocash-verknuepfungen', kundeId] })
    qc.invalidateQueries({ queryKey: ['kunden'] })
  }

  async function loesen(id: number, nummer: string) {
    if (!window.confirm(`Zuordnung zu helloCash-Nr. ${nummer} lösen? Der Eintrag erscheint danach wieder unter „Aus helloCash“.`)) return
    try {
      await helloCashKundenVerknuepfungLoesen(id)
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Lösen fehlgeschlagen')
    }
    neuLaden()
  }

  async function uebertragen() {
    if (!window.confirm('Kunden in helloCash anlegen? Er ist danach an der Kasse auswählbar und mit diesem Kunden verknüpft.')) return
    setLaeuft(true)
    try {
      await helloCashKundeUebertragen(kundeId)
    } catch (e) {
      window.alert(e instanceof Error ? e.message : 'Übertragen fehlgeschlagen')
    } finally {
      setLaeuft(false)
    }
    neuLaden()
  }

  if (isLoading || !verknuepfungen) return null
  if (verknuepfungen.length === 0) {
    if (!aktiv) return null
    return (
      <div>
        <span className={LABEL}>helloCash</span>
        <button type="button" onClick={uebertragen} disabled={laeuft}
          className="text-xs text-blue-600 dark:text-blue-400 hover:underline disabled:opacity-50">
          {laeuft ? 'Übertrage…' : 'An helloCash übertragen'}
        </button>
      </div>
    )
  }
  return (
    <div>
      <span className={LABEL}>helloCash-Nr.</span>
      {verknuepfungen.map(v => {
        const nummer = v.hellocash_nummer ?? `ID ${v.hellocash_id}`
        return (
          <span key={v.id} className="flex items-center gap-2">
            <span className="text-slate-700 dark:text-slate-200 font-mono">{nummer}</span>
            {aktiv && (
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
