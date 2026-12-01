import { Fragment, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  getProfile, createProfil, aktiviereProfil, benenneProfilUm, archiviereProfil,
  stelleProfilWiederHer, loescheArchiviertesProfil, isTauri,
  setzeProfilPasswort, setzeProfilStartEinstellungen,
} from '../../api/client'
import { Input } from '@/components/ui/input'
import { Field, FieldLabel } from '@/components/ui/field'
import { PageContainer, PageHeader } from '@/components/page/page'
import { Button } from '@/components/button/components/button'
import { TitleCard } from '@/components/card/components/title-card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/table/components/table'
import { TabelleLeer } from '@/components/tabelle-leer'
import { HugeiconsIcon } from '@hugeicons/react'
import { Archive02Icon, Delete02Icon, Key01Icon, LockIcon, PencilEdit02Icon } from '@hugeicons/core-free-icons'

export async function neustart() {
  // Zwingend: nur ein Neustart lädt database/connection.py mit dem neuen Profil-Zeiger
  // neu ein (mehrere Backend-Module binden APP_DATA_DIR-abgeleitete Pfade zur
  // Importzeit, ein Wechsel zur Laufzeit würde zu Datensalat zwischen Profilen führen).
  // Bewusst OHNE kill_backend davor (anders als der Windows-Update-Installer-Pfad in
  // useUpdateCheck.ts) - genau wie beim bestehenden Backup-Wiederherstellen-Neustart
  // (BackupPage.tsx). kill_backend killt nur ein von Tauri selbst gestartetes Sidecar;
  // im lokalen Dev-Workflow (npm run tauri:dev, Backend läuft manuell in einem eigenen
  // Terminal) hat das zu "Connection refused" geführt, weil relaunch() dort die
  // gesamte Dev-Toolchain (Vite) mit beendet statt nur den App-Prozess neu zu starten.
  if (!isTauri()) return
  const { relaunch } = await import('@tauri-apps/plugin-process')
  await relaunch()
}

function NeustartHinweis({ profilName }: { profilName: string }) {
  const [gestartet, setGestartet] = useState(false)
  return (
    <div className="bg-green-50 dark:bg-green-950 border border-green-200 dark:border-green-800 rounded-lg p-4 space-y-3">
      <p className="text-sm font-medium text-green-800 dark:text-green-200">
        „{profilName}" ist bereit – RechnungsFee muss neu gestartet werden, damit der Wechsel wirksam wird.
      </p>
      <Button size="lg"
        type="button"
        onClick={() => { setGestartet(true); neustart() }}
        disabled={gestartet}
      >
        {gestartet ? 'Wird neu gestartet…' : 'Jetzt neu starten'}
      </Button>
    </div>
  )
}

const PW_MIN = 4   // wie profil_zugang.MIN_LAENGE im Backend

function FormFehler({ text }: { text: string | null }) {
  if (!text) return null
  return (
    <p role="alert" className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg px-3 py-2">
      {text}
    </p>
  )
}

/** Live-Hinweis unter dem neuen Passwort: zu kurz / Wiederholung passt nicht. */
function PasswortPruefung({ pw, pw2 }: { pw: string; pw2: string }) {
  if (!pw) return null
  const text = pw.length < PW_MIN
    ? `Noch ${PW_MIN - pw.length} Zeichen – mindestens ${PW_MIN}.`
    : pw2 && pw !== pw2 ? 'Die beiden Passwörter stimmen nicht überein.' : null
  if (!text) return null
  return <p className="text-xs text-amber-700 dark:text-amber-300" aria-live="polite">{text}</p>
}

/** Issue #593: Hinweis beim Anlegen bzw. Festlegen eines Passworts (nicht auf dem Startbildschirm). */
function PasswortHinweis() {
  return (
    <p className="text-xs text-slate-500 dark:text-slate-400">
      Das Passwort sperrt den Zugang zum Profil in RechnungsFee. Die Daten auf der Festplatte werden dadurch
      nicht verschlüsselt – wer an deinen Benutzerordner kommt, kann sie weiterhin lesen. Schutz bei Verlust
      oder Diebstahl des Geräts bietet die Festplattenverschlüsselung deines Betriebssystems (BitLocker,
      FileVault, LUKS). Mindestens 4 Zeichen.
    </p>
  )
}

export function ProfilePage() {
  const qc = useQueryClient()
  const [neuerName, setNeuerName] = useState('')
  const [fehler, setFehler] = useState<string | null>(null)
  const [neustartFuer, setNeustartFuer] = useState<string | null>(null)

  const [umbenennenFuer, setUmbenennenFuer] = useState<string | null>(null)
  const [umbenennenWert, setUmbenennenWert] = useState('')
  const [loeschenFuer, setLoeschenFuer] = useState<string | null>(null)
  const [loeschenEingabe, setLoeschenEingabe] = useState('')

  // Issue #593: optionales Passwort je Profil
  const [neuesPw, setNeuesPw] = useState('')
  const [neuesPw2, setNeuesPw2] = useState('')
  const [aktivierenFuer, setAktivierenFuer] = useState<string | null>(null)
  const [aktivierenPw, setAktivierenPw] = useState('')
  const [passwortFuer, setPasswortFuer] = useState<string | null>(null)
  const [pwAlt, setPwAlt] = useState('')
  const [pwNeu, setPwNeu] = useState('')
  const [pwNeu2, setPwNeu2] = useState('')
  // Meldungen direkt im jeweiligen Passwortformular statt im allgemeinen Fehlerfeld weiter unten
  const [formFehler, setFormFehler] = useState<string | null>(null)
  const [pwMeldung, setPwMeldung] = useState<string | null>(null)

  const { data, isLoading } = useQuery({ queryKey: ['profile'], queryFn: getProfile })

  const createMut = useMutation({
    mutationFn: ({ name, passwort }: { name: string; passwort: string }) => createProfil(name, passwort),
    onSuccess: (_, { name }) => {
      setFehler(null)
      setNeuerName('')
      setNeuesPw('')
      setNeuesPw2('')
      setNeustartFuer(name)
      qc.invalidateQueries({ queryKey: ['profile'] })
    },
    onError: (e: Error) => setFormFehler(e.message),
  })

  const aktivierenMut = useMutation({
    mutationFn: ({ name, passwort }: { name: string; passwort?: string }) => aktiviereProfil(name, passwort),
    onSuccess: (_, { name }) => {
      setFehler(null)
      setAktivierenFuer(null)
      setAktivierenPw('')
      setNeustartFuer(name)
      qc.invalidateQueries({ queryKey: ['profile'] })
    },
    onError: (e: Error) => { setFormFehler(e.message); setAktivierenPw('') },
  })

  const passwortMut = useMutation({
    mutationFn: ({ name, alt, neu }: { name: string; alt: string; neu: string }) => setzeProfilPasswort(name, alt, neu),
    onSuccess: (liste, { name, neu }) => {
      setFehler(null)
      setFormFehler(null)
      setPasswortFuer(null)
      setPwMeldung(neu ? `Passwort für „${name}" gespeichert.` : `Passwort für „${name}" entfernt.`)
      qc.setQueryData(['profile'], liste)
    },
    onError: (e: Error) => { setFormFehler(e.message); setPwAlt('') },
  })

  const startMut = useMutation({
    mutationFn: (an: boolean) => setzeProfilStartEinstellungen(an),
    onSuccess: (liste) => { setFehler(null); qc.setQueryData(['profile'], liste) },
    onError: (e: Error) => setFehler(e.message),
  })

  const umbenennenMut = useMutation({
    mutationFn: ({ alterName, neuerName }: { alterName: string; neuerName: string }) =>
      benenneProfilUm(alterName, neuerName),
    onSuccess: ({ neustart_erforderlich }, { neuerName }) => {
      setFehler(null)
      setUmbenennenFuer(null)
      if (neustart_erforderlich) {
        setNeustartFuer(neuerName)
      } else {
        qc.invalidateQueries({ queryKey: ['profile'] })
      }
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const archivierenMut = useMutation({
    mutationFn: (name: string) => archiviereProfil(name),
    onSuccess: () => {
      setFehler(null)
      qc.invalidateQueries({ queryKey: ['profile'] })
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const wiederherstellenMut = useMutation({
    mutationFn: (name: string) => stelleProfilWiederHer(name),
    onSuccess: () => {
      setFehler(null)
      qc.invalidateQueries({ queryKey: ['profile'] })
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const loeschenMut = useMutation({
    mutationFn: ({ name, eingabe }: { name: string; eingabe: string }) => loescheArchiviertesProfil(name, eingabe),
    onSuccess: () => {
      setFehler(null)
      setLoeschenFuer(null)
      setLoeschenEingabe('')
      qc.invalidateQueries({ queryKey: ['profile'] })
    },
    onError: (e: Error) => setFehler(e.message),
  })

  function anlegen() {
    const name = neuerName.trim()
    if (!name) return
    if (neuesPw && neuesPw.length < PW_MIN) { setFormFehler(`Das Passwort muss mindestens ${PW_MIN} Zeichen lang sein.`); return }
    if (neuesPw !== neuesPw2) { setFormFehler('Die beiden Passwörter stimmen nicht überein.'); return }
    setFormFehler(null)
    createMut.mutate({ name, passwort: neuesPw })
  }

  function aktivieren(name: string, hatPasswort: boolean) {
    setFehler(null)
    setFormFehler(null)
    setPwMeldung(null)
    setPasswortFuer(null)
    if (hatPasswort) { setAktivierenFuer(name); setAktivierenPw(''); return }
    aktivierenMut.mutate({ name })
  }

  function passwortStarten(name: string) {
    setFehler(null)
    setFormFehler(null)
    setPwMeldung(null)
    setAktivierenFuer(null)
    setPasswortFuer(name)
    setPwAlt('')
    setPwNeu('')
    setPwNeu2('')
  }

  function passwortSpeichern(name: string, entfernen = false) {
    if (!entfernen && pwNeu.length < PW_MIN) { setFormFehler(`Das Passwort muss mindestens ${PW_MIN} Zeichen lang sein.`); return }
    if (!entfernen && pwNeu !== pwNeu2) { setFormFehler('Die beiden Passwörter stimmen nicht überein.'); return }
    setFormFehler(null)
    passwortMut.mutate({ name, alt: pwAlt, neu: entfernen ? '' : pwNeu })
  }

  function umbenennenStarten(name: string) {
    setFehler(null)
    setUmbenennenFuer(name)
    setUmbenennenWert(name)
  }

  function umbenennenSpeichern(alterName: string) {
    const neuerName = umbenennenWert.trim()
    if (!neuerName || neuerName === alterName) { setUmbenennenFuer(null); return }
    umbenennenMut.mutate({ alterName, neuerName })
  }

  function archivieren(name: string) {
    if (!window.confirm(
      `Profil „${name}" archivieren? Es verschwindet aus dieser Liste, Datenbank, Belege und Backups bleiben ` +
      `dabei unverändert erhalten – über „Archivierte Profile" jederzeit wiederherstellbar.`
    )) return
    archivierenMut.mutate(name)
  }

  function loeschenStarten(name: string) {
    setFehler(null)
    setLoeschenFuer(name)
    setLoeschenEingabe('')
  }

  return (
    <PageContainer>
      <PageHeader
        title="Profile"
        description={<>
          Mehrere Firmen oder Tätigkeiten getrennt in derselben Installation führen – jedes Profil hat eine
          eigene Datenbank, eigene Belege und eigene Backups. Es findet keine automatische Zusammenrechnung
          von Umsätzen über Profile hinweg statt (z. B. für die §19-Kleinunternehmergrenze oder die UStVA) –
          das bleibt in deiner Verantwortung.
        </>}
      />

      {neustartFuer && <NeustartHinweis profilName={neustartFuer} />}

      {!neustartFuer && (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="text-left">Profil</TableHead>
                <TableHead className="text-left">Status</TableHead>
                <TableHead className="text-right">Aktionen</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {/* Laden als Zeile, die Spaltenköpfe bleiben sichtbar */}
              {isLoading && <TabelleLeer spalten={3} laedt text="Lade Profile…" />}
              {data?.profile.map((p) => (
                <Fragment key={p.name}>
                <TableRow>
                  {umbenennenFuer === p.name ? (
                    <TableCell colSpan={3}>
                    <div className="flex items-center gap-2 flex-1">
                      <Input
                        type="text"
                        value={umbenennenWert}
                        onChange={(e) => setUmbenennenWert(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') umbenennenSpeichern(p.name)
                          if (e.key === 'Escape') setUmbenennenFuer(null)
                        }}
                        autoFocus
                      />
                      <Button size="sm"
                        type="button"
                        onClick={() => umbenennenSpeichern(p.name)}
                        disabled={umbenennenMut.isPending || !umbenennenWert.trim()}
                        className="shrink-0"
                      >
                        Speichern
                      </Button>
                      <Button variant="outline" size="sm"
                        type="button"
                        onClick={() => setUmbenennenFuer(null)}
                        className="shrink-0"
                      >
                        Abbrechen
                      </Button>
                    </div>
                    </TableCell>
                  ) : (
                    <>
                      <TableCell>
                        <div className="flex items-center gap-2">
                          <span className="font-medium">{p.name}</span>
                          {p.passwort && <span title="Mit Passwort geschützt"><HugeiconsIcon icon={LockIcon} size={14} className="text-muted-foreground" aria-label="Mit Passwort geschützt" /></span>}
                        </div>
                      </TableCell>
                      <TableCell>
                        {p.aktiv && (
                          <span className="text-[10px] font-medium text-green-700 dark:text-green-300 bg-green-50 dark:bg-green-950 border border-green-200 dark:border-green-800 rounded px-1.5 py-0.5">
                            aktiv
                          </span>
                        )}
                      </TableCell>
                      <TableCell>
                      <div className="flex items-center justify-end gap-2">
                        {!p.aktiv && (
                          <Button variant="outline" size="sm"
                            type="button"
                            onClick={() => aktivieren(p.name, p.passwort)}
                            disabled={aktivierenMut.isPending}
                          >
                            Aktivieren
                          </Button>
                        )}
                        <Button variant="outline" size="sm"
                          type="button"
                          onClick={() => umbenennenStarten(p.name)}
                          title="Umbenennen"
                          aria-label="Umbenennen"
                        >
                          <HugeiconsIcon icon={PencilEdit02Icon} size={14} aria-hidden="true" />
                        </Button>
                        <Button variant="outline" size="sm"
                          type="button"
                          onClick={() => passwortStarten(p.name)}
                          title={p.passwort ? 'Passwort ändern oder entfernen' : 'Passwort festlegen'}
                          aria-label={p.passwort ? 'Passwort ändern oder entfernen' : 'Passwort festlegen'}
                        >
                          <HugeiconsIcon icon={Key01Icon} size={14} aria-hidden="true" />
                        </Button>
                        {!p.aktiv && (
                          <Button variant="outline" size="sm"
                            type="button"
                            onClick={() => archivieren(p.name)}
                            disabled={archivierenMut.isPending}
                            title="Archivieren (aus der Liste ausblenden, nichts wird gelöscht)"
                            aria-label="Archivieren"
                          >
                            <HugeiconsIcon icon={Archive02Icon} size={14} aria-hidden="true" />
                          </Button>
                        )}
                      </div>
                      </TableCell>
                    </>
                  )}
                </TableRow>

                {aktivierenFuer === p.name && (
                  <TableRow className="hover:[&>td]:bg-table-card!">
                  <TableCell colSpan={3} className="h-auto py-3">
                  <div className="space-y-2">
                  <form
                    onSubmit={(e) => { e.preventDefault(); setFormFehler(null); aktivierenMut.mutate({ name: p.name, passwort: aktivierenPw }) }}
                    className="flex items-end gap-2"
                  >
                    <Field className="flex-1">
                      <FieldLabel htmlFor={`aktivieren-pw-${p.name}`}>
                        Passwort für „{p.name}"
                      </FieldLabel>
                      <Input id={`aktivieren-pw-${p.name}`} type="password" value={aktivierenPw}
                        onChange={(e) => setAktivierenPw(e.target.value)} autoFocus autoComplete="current-password" />
                    </Field>
                    <Button size="sm" type="submit" disabled={aktivierenMut.isPending || !aktivierenPw}
                      className="shrink-0">
                      Wechseln
                    </Button>
                    <Button variant="outline" size="sm" type="button" onClick={() => { setAktivierenFuer(null); setFormFehler(null) }}
                      className="shrink-0">
                      Abbrechen
                    </Button>
                  </form>
                  <FormFehler text={formFehler} />
                  </div>
                  </TableCell>
                  </TableRow>
                )}

                {passwortFuer === p.name && (
                  <TableRow className="hover:[&>td]:bg-table-card!">
                  <TableCell colSpan={3} className="h-auto py-3">
                  <form
                    onSubmit={(e) => { e.preventDefault(); passwortSpeichern(p.name) }}
                    className="bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-lg p-4 space-y-3"
                  >
                    <p className="text-sm font-medium text-slate-800 dark:text-slate-100">
                      {p.passwort ? `Passwort für „${p.name}" ändern oder entfernen` : `Passwort für „${p.name}" festlegen`}
                    </p>
                    {p.passwort && (
                      <Field>
                        <FieldLabel htmlFor={`pw-alt-${p.name}`}>Bisheriges Passwort</FieldLabel>
                        <Input id={`pw-alt-${p.name}`} type="password" value={pwAlt} onChange={(e) => setPwAlt(e.target.value)}
                          autoFocus autoComplete="current-password" />
                      </Field>
                    )}
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      <Field>
                        <FieldLabel htmlFor={`pw-neu-${p.name}`}>Neues Passwort</FieldLabel>
                        <Input id={`pw-neu-${p.name}`} type="password" value={pwNeu} onChange={(e) => setPwNeu(e.target.value)}
                          autoFocus={!p.passwort} autoComplete="new-password" />
                      </Field>
                      <Field>
                        <FieldLabel htmlFor={`pw-neu2-${p.name}`}>Wiederholen</FieldLabel>
                        <Input id={`pw-neu2-${p.name}`} type="password" value={pwNeu2} onChange={(e) => setPwNeu2(e.target.value)}
                          autoComplete="new-password" />
                      </Field>
                    </div>
                    <PasswortPruefung pw={pwNeu} pw2={pwNeu2} />
                    <PasswortHinweis />
                    <FormFehler text={formFehler} />
                    <div className="flex flex-wrap gap-2">
                      <Button size="sm" type="submit" disabled={passwortMut.isPending || pwNeu.length < PW_MIN || pwNeu !== pwNeu2 || (p.passwort && !pwAlt)}>
                        Speichern
                      </Button>
                      {p.passwort && (
                        <Button variant="outline" size="sm" type="button" onClick={() => passwortSpeichern(p.name, true)} disabled={passwortMut.isPending || !pwAlt}>
                          Passwort entfernen
                        </Button>
                      )}
                      <Button variant="outline" size="sm" type="button" onClick={() => { setPasswortFuer(null); setFormFehler(null) }}>
                        Abbrechen
                      </Button>
                    </div>
                  </form>
                  </TableCell>
                  </TableRow>
                )}
                </Fragment>
              ))}
            </TableBody>
          </Table>

          {pwMeldung && (
            <p role="status" className="text-sm text-green-800 dark:text-green-200 bg-green-50 dark:bg-green-950 border border-green-200 dark:border-green-800 rounded-lg px-3 py-2">
              ✓ {pwMeldung}
            </p>
          )}

          <label className="flex items-start gap-3 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl shadow-sm px-4 py-3 cursor-pointer">
            <input
              type="checkbox"
              checked={!!data?.auswahl_beim_start}
              onChange={(e) => startMut.mutate(e.target.checked)}
              disabled={startMut.isPending || !data}
              className="mt-0.5 h-4 w-4 rounded border-slate-300"
            />
            <span>
              <span className="block text-sm font-medium text-slate-800 dark:text-slate-100">Profilauswahl beim Start anzeigen</span>
              <span className="block text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                RechnungsFee fragt beim Start, welches Profil du öffnen möchtest. Profile mit Passwort fragen
                beim Start immer nach dem Passwort, auch ohne diese Auswahl.
              </span>
            </span>
          </label>

          {fehler && (
            <p className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg px-3 py-2">
              {fehler}
            </p>
          )}

          <TitleCard heading="Neues Profil anlegen" headingAs="h2" contentClassName="p-6 space-y-3">
            <p className="text-muted-foreground text-sm">
              Startet mit einer komplett leeren Datenbank – nach dem Neustart führt dich der
              Einrichtungs-Assistent durch die Ersteinrichtung, genau wie bei der ersten Installation.
            </p>
            <form onSubmit={(e) => { e.preventDefault(); anlegen() }} className="space-y-3">
              <Field>
                <FieldLabel htmlFor="profil-neu-name">Name</FieldLabel>
                <Input
                  id="profil-neu-name"
                  type="text"
                  value={neuerName}
                  onChange={(e) => setNeuerName(e.target.value)}
                  placeholder="z. B. Freiberuflich"
                />
              </Field>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <Field>
                  <FieldLabel htmlFor="profil-neu-pw">
                    Passwort (optional)
                  </FieldLabel>
                  <Input id="profil-neu-pw" type="password" value={neuesPw} onChange={(e) => setNeuesPw(e.target.value)}
                    autoComplete="new-password" />
                </Field>
                <Field>
                  <FieldLabel htmlFor="profil-neu-pw2">
                    Passwort wiederholen
                  </FieldLabel>
                  <Input id="profil-neu-pw2" type="password" value={neuesPw2} onChange={(e) => setNeuesPw2(e.target.value)}
                    disabled={!neuesPw} autoComplete="new-password" />
                </Field>
              </div>
              <PasswortPruefung pw={neuesPw} pw2={neuesPw2} />
              <PasswortHinweis />
              <FormFehler text={formFehler} />
              <Button size="lg"
                type="submit"
                disabled={createMut.isPending || !neuerName.trim() || (!!neuesPw && (neuesPw.length < PW_MIN || neuesPw !== neuesPw2))}
              >
                Anlegen
              </Button>
            </form>
          </TitleCard>

          {!!data?.archiviert.length && (
            <TitleCard heading="Archivierte Profile" headingAs="h2" contentClassName="p-0">
              <p className="text-muted-foreground text-sm px-4 py-3 border-b border-slate-100 dark:border-slate-700">
                Ausgeblendet, aber vollständig erhalten – Datenbank, Belege und Backups liegen unverändert bereit.
              </p>
              <div className="p-3">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="text-left">Profil</TableHead>
                    <TableHead className="text-right">Aktionen</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                {data.archiviert.map((name) => (
                  <Fragment key={name}>
                    <TableRow>
                      <TableCell className="font-medium">{name}</TableCell>
                      <TableCell>
                      <div className="flex items-center justify-end gap-2">
                        <Button variant="outline" size="sm"
                          type="button"
                          onClick={() => wiederherstellenMut.mutate(name)}
                          disabled={wiederherstellenMut.isPending}
                        >
                          Wiederherstellen
                        </Button>
                        <Button variant="outline" size="icon-xs"
                          type="button"
                          onClick={() => loeschenStarten(name)}
                          title="Endgültig löschen"
                          aria-label="Endgültig löschen"
                        >
                          <HugeiconsIcon icon={Delete02Icon} size={14} aria-hidden="true" />
                        </Button>
                      </div>
                      </TableCell>
                    </TableRow>

                    {loeschenFuer === name && (
                      <TableRow className="hover:[&>td]:bg-table-card!">
                      <TableCell colSpan={2} className="h-auto py-3">
                      <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-lg p-4 space-y-3">
                        <p className="text-sm font-medium text-red-800 dark:text-red-200">
                          Achtung: Das löscht die komplette Firma „{name}" unwiderruflich – Datenbank, alle
                          Rechnungen und Buchungen, hochgeladene Belege und Backups dieses Profils.
                        </p>
                        <p className="text-xs text-red-700 dark:text-red-300">
                          Für echte Geschäftsvorfälle gilt die 10-jährige GoBD-Aufbewahrungspflicht – lösche
                          nur Test- oder versehentlich angelegte Profile endgültig. Diese Aktion kann nicht
                          rückgängig gemacht werden.
                        </p>
                        <Field>
                          <FieldLabel htmlFor="profil-loeschen-bestaetigung">
                            Gib zur Bestätigung „{name}" ein:
                          </FieldLabel>
                          <Input
                            id="profil-loeschen-bestaetigung"
                            type="text"
                            value={loeschenEingabe}
                            onChange={(e) => setLoeschenEingabe(e.target.value)}
                            autoFocus
                            className="border-red-300 dark:border-red-700 focus:ring-red-500"
                          />
                        </Field>
                        <div className="flex gap-2">
                          <Button variant="destructive" size="lg"
                            type="button"
                            onClick={() => loeschenMut.mutate({ name, eingabe: loeschenEingabe })}
                            disabled={loeschenMut.isPending || loeschenEingabe !== name}
                          >
                            Endgültig löschen
                          </Button>
                          <Button variant="outline" size="lg"
                            type="button"
                            onClick={() => setLoeschenFuer(null)}
                          >
                            Abbrechen
                          </Button>
                        </div>
                      </div>
                      </TableCell>
                      </TableRow>
                    )}
                  </Fragment>
                ))}
                </TableBody>
              </Table>
              </div>
            </TitleCard>
          )}
        </>
      )}
    </PageContainer>
  )
}
