import { pruefeUstIdnrFormat } from '../utils/laender'
import { Button } from '@/components/button/components/button'

const BZST_URL = 'https://www.bzst.de/DE/Unternehmen/Identifikationsnummern/Umsatzsteuer-Identifikationsnummer/eVatR/eVatR_node.html'

function formatDatumKurz(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

/** Formatwarnung + BZSt-eVatR-Link + "über BZSt bestätigt"-Checkbox für ein USt-IdNr.-Feld
 * (Issue #358). `aktiv` steuert ob die Prüfung überhaupt greift - beim Kunden ist das Feld für
 * Deutschland/Drittland auch als normale Steuernummer nutzbar (Issue #335), dort würde ein
 * Formatcheck gegen das USt-IdNr.-Muster falsche Warnungen erzeugen. */
export function UstIdnrPruefung({
  aktiv, land, ustIdnr, validiert, validierungDatum, onValidiertChange,
}: {
  aktiv: boolean
  land: string
  ustIdnr: string
  validiert: boolean
  validierungDatum?: string | null
  onValidiertChange: (validiert: boolean) => void
}) {
  if (!aktiv || !ustIdnr?.trim()) return null
  const formatOk = pruefeUstIdnrFormat(land, ustIdnr)

  return (
    <div className="mt-1.5 space-y-1.5">
      {formatOk === false && (
        <p className="text-xs text-amber-600 dark:text-amber-400">
          ⚠ Format entspricht nicht dem für {land} üblichen Muster – bitte prüfen.
        </p>
      )}
      <div className="flex items-center gap-3 flex-wrap">
        <Button
          variant="link"
          size="xs"
          type="button"
          onClick={() => import('../api/client').then((m) => m.openUrl(BZST_URL))}
          className="h-auto px-0"
        >
          🔍 Bei BZSt online prüfen (eVatR) ↗
        </Button>
        <label className="flex items-center gap-1.5 text-xs text-muted-foreground cursor-pointer">
          <input
            type="checkbox"
            checked={validiert}
            onChange={(e) => onValidiertChange(e.target.checked)}
            className="rounded border-border"
          />
          Über BZSt bestätigt
          {validiert && validierungDatum && (
            <span className="text-muted-foreground">({formatDatumKurz(validierungDatum)})</span>
          )}
        </label>
      </div>
    </div>
  )
}
