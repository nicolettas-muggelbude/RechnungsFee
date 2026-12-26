import type { Kategorie } from '../api/client'

// Issue #689/#709: Kategorien nach Kontenart gruppiert (Überschrift), je Gruppe A–Z;
// '' = unbekannte Kontenart
const GRUPPEN: [string, string][] = [
  ['Erlös', 'Erlöse'],
  ['Aufwand', 'Betriebsausgaben'],
  ['Anlage', 'Investitionen'],
  ['Privat', 'Privat'],
  ['Neutral', 'Durchlaufende Posten'],
  ['', 'Sonstige'],
]

/** `<optgroup>`-Blöcke für ein `<select>`; leere Gruppen entfallen. */
export function KategorieGruppen({ kategorien }: { kategorien: Kategorie[] | undefined }) {
  return (
    <>
      {GRUPPEN.map(([art, label]) => {
        const liste = (kategorien ?? [])
          .filter((k) => (GRUPPEN.some(([a]) => a === k.kontenart) ? k.kontenart : '') === art)
          .sort((a, b) => a.name.localeCompare(b.name, 'de'))
        return liste.length > 0 && (
          <optgroup key={art} label={label}>
            {liste.map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}
          </optgroup>
        )
      })}
    </>
  )
}
