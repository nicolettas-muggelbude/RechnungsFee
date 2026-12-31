// Warnung, wenn eine DATEV-Nummer schon anderswo eingetragen ist (utils/datevNummern.ts)
export function DatevDoppeltHinweis({ nummer, andere }: { nummer: string | null | undefined; andere: string[] }) {
  if (andere.length === 0) return null
  return (
    <p role="status" className="mt-1 text-xs text-amber-700 dark:text-amber-400">
      {(nummer ?? '').trim()} nutzt auch {andere.join(', ')}. Im DATEV-Export landen sie auf demselben Konto.
    </p>
  )
}
