import { useState } from 'react'
import { meldeProfilAn, isTauri, type ProfilStart as ProfilStartDaten } from '../api/client'
import { neustart } from '../pages/profile/ProfilePage'
import { SelectFeld } from '@/components/SelectFeld'
import { Input } from '@/components/ui/input'
import { Field, FieldLabel } from '@/components/ui/field'
import { Button } from '@/components/button/components/button'
import { TitleCard } from '@/components/card/components/title-card'

/** Issue #593: Startbildschirm vor der App. Erscheint, wenn das aktive Profil ein Passwort hat
 *  (Backend sperrt bis zur Anmeldung) oder die Profilauswahl beim Start eingeschaltet ist.
 *  Anderes Profil gewählt → Backend stellt um, App startet neu (Profil lädt nur beim Start). */
export function ProfilStart({ start, onFertig }: { start: ProfilStartDaten; onFertig: () => void }) {
  const aktiv = start.profile.find((p) => p.aktiv)?.name ?? start.profile[0]?.name ?? ''
  const [gewaehlt, setGewaehlt] = useState(aktiv)
  const [passwort, setPasswort] = useState('')
  const [fehler, setFehler] = useState<string | null>(null)
  const [laeuft, setLaeuft] = useState(false)
  const [neustartNoetig, setNeustartNoetig] = useState(false)

  const profil = start.profile.find((p) => p.name === gewaehlt)
  const mitAuswahl = start.auswahl_anzeigen

  async function oeffnen() {
    if (!gewaehlt) return
    setLaeuft(true)
    setFehler(null)
    try {
      const { neustart_erforderlich } = await meldeProfilAn(gewaehlt, passwort)
      if (!neustart_erforderlich) { onFertig(); return }
      setNeustartNoetig(true)
      await neustart()
    } catch (err) {
      setFehler((err as Error).message)
      setPasswort('')
    } finally {
      setLaeuft(false)
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-50 dark:bg-slate-900 px-4">
      {/* Startkarte: Titel als h1 im Kartenkopf, Formular im Inhalt */}
      <TitleCard
        className="w-full max-w-sm"
        headingAs="div"
        heading={<h1 className="truncate text-lg font-medium">RechnungsFee</h1>}
        icon={<span aria-hidden="true">🧾</span>}
        contentClassName="p-6"
      >
      <form
        onSubmit={(e) => { e.preventDefault(); void oeffnen() }}
        className="space-y-4"
      >
        <p className="text-sm text-slate-500 dark:text-slate-400">
          {mitAuswahl ? 'Wähle dein Profil.' : `Profil „${gewaehlt}“ ist mit einem Passwort geschützt.`}
        </p>

        {mitAuswahl && (
          <Field>
            <FieldLabel htmlFor="profil-start-auswahl">
              Profil
            </FieldLabel>
            <SelectFeld
              id="profil-start-auswahl"
              value={gewaehlt}
              onChange={(e) => { setGewaehlt(e.target.value); setPasswort(''); setFehler(null) }}
              className="w-full"
            >
              {start.profile.map((p) => (
                <option key={p.name} value={p.name}>{p.name}{p.passwort ? ' 🔒' : ''}</option>
              ))}
            </SelectFeld>
          </Field>
        )}

        {profil?.passwort && (
          <Field>
            <FieldLabel htmlFor="profil-start-passwort">
              Passwort
            </FieldLabel>
            <Input
              id="profil-start-passwort"
              type="password"
              value={passwort}
              onChange={(e) => setPasswort(e.target.value)}
              autoFocus
              autoComplete="current-password"
            />
          </Field>
        )}

        {fehler && (
          <p role="alert" className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg px-3 py-2">
            {fehler}
          </p>
        )}

        {neustartNoetig && !isTauri() && (
          <p className="text-sm text-amber-700 dark:text-amber-300">
            Profil umgestellt – starte das Backend neu und lade die Seite danach neu.
          </p>
        )}

        <Button size="lg"
          type="submit"
          disabled={laeuft || neustartNoetig || !gewaehlt || (!!profil?.passwort && !passwort)}
          className="w-full"
        >
          {neustartNoetig ? 'Wird neu gestartet…' : laeuft ? 'Wird geöffnet…' : gewaehlt !== aktiv ? 'Öffnen (Neustart)' : 'Öffnen'}
        </Button>
      </form>
      </TitleCard>
    </div>
  )
}
