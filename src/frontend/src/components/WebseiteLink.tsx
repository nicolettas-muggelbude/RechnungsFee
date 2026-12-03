import { openUrl } from '../api/client'

/** Issue #630: Webseite aus den Stammdaten – „www.beispiel.de“ wird als https:// geöffnet.
 *  Nur http(s) wird übernommen, alles andere bekommt https:// davor (kein file:, javascript: …). */
export function webseiteUrl(eingabe: string): string {
  const s = eingabe.trim()
  return /^https?:\/\//i.test(s) ? s : `https://${s.replace(/^[a-z][a-z0-9+.-]*:\/*/i, '')}`
}

export function WebseiteLink({ url }: { url: string }) {
  return (
    <button
      type="button"
      onClick={() => { void openUrl(webseiteUrl(url)) }}
      className="text-sm text-blue-600 dark:text-blue-400 hover:underline break-all text-left"
      title="Im Browser öffnen"
    >
      {url}
    </button>
  )
}
