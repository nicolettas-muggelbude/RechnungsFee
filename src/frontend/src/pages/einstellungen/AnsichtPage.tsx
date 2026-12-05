import { istLinux, useAnsicht, type AnsichtEinstellungen } from '../../hooks/useAnsicht'
import { isTauri } from '../../api/client'
import { PageContainer, PageHeader } from '@/components/page/page'

function OptionCard({
  aktiv,
  onClick,
  titel,
  beschreibung,
}: {
  aktiv: boolean
  onClick: () => void
  titel: string
  beschreibung: string
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`w-full text-left px-4 py-3 rounded-xl border-2 transition-colors ${
        aktiv
          ? 'border-indigo-500 bg-indigo-50 dark:bg-indigo-950 dark:border-indigo-400'
          : 'border-slate-200 dark:border-slate-700 hover:border-slate-300 dark:hover:border-slate-600'
      }`}
    >
      <div className="flex items-center gap-3">
        <div className={`w-4 h-4 rounded-full border-2 flex items-center justify-center shrink-0 ${
          aktiv ? 'border-indigo-500 dark:border-indigo-400' : 'border-slate-300 dark:border-slate-600'
        }`}>
          {aktiv && <div className="w-2 h-2 rounded-full bg-indigo-500 dark:bg-indigo-400" />}
        </div>
        <div>
          <p className={`text-sm font-medium ${aktiv ? 'text-indigo-700 dark:text-indigo-300' : 'text-slate-800 dark:text-slate-100'}`}>{titel}</p>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">{beschreibung}</p>
        </div>
      </div>
    </button>
  )
}

export function AnsichtPage() {
  const { einstellungen, setEinstellungen } = useAnsicht()

  function set(patch: Partial<AnsichtEinstellungen>) {
    setEinstellungen({ ...einstellungen, ...patch })
  }

  return (
    <PageContainer>
      <PageHeader title="Ansicht" description="Einstellungen werden sofort übernommen und pro Gerät gespeichert." />

      {/* Farbschema */}
      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-300 uppercase tracking-wide">Farbschema</h2>
        <div className="space-y-2">
          <OptionCard
            aktiv={einstellungen.farbschema === 'system'}
            onClick={() => set({ farbschema: 'system' })}
            titel="Systemeinstellung (Standard)"
            beschreibung="Folgt automatisch der Hell/Dunkel-Einstellung des Betriebssystems."
          />
          <OptionCard
            aktiv={einstellungen.farbschema === 'hell'}
            onClick={() => set({ farbschema: 'hell' })}
            titel="Hell"
            beschreibung="Immer helles Design, unabhängig von der Systemeinstellung."
          />
          <OptionCard
            aktiv={einstellungen.farbschema === 'dunkel'}
            onClick={() => set({ farbschema: 'dunkel' })}
            titel="Dunkel"
            beschreibung="Immer dunkles Design, unabhängig von der Systemeinstellung."
          />
        </div>
        <label className="flex items-start gap-3 px-4 py-3 rounded-xl border-2 border-border cursor-pointer">
          <input
            type="checkbox"
            className="mt-0.5 h-4 w-4 shrink-0 accent-primary"
            checked={einstellungen.hoherKontrast}
            onChange={e => set({ hoherKontrast: e.target.checked })}
          />
          <span>
            <span className="block text-sm font-medium text-foreground">Hoher Kontrast</span>
            <span className="block text-xs text-muted-foreground mt-0.5">
              Kräftigere Schrift, Rahmen und Fokusmarkierung – hell und dunkel, für jedes Theme.
            </span>
          </span>
        </label>
      </section>

      {/* Theme */}
      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-300 uppercase tracking-wide">Theme</h2>
        <div className="space-y-2">
          <OptionCard
            aktiv={einstellungen.design === 'neu'}
            onClick={() => set({ design: 'neu' })}
            titel="Neu (Standard)"
            beschreibung="Das neue Design mit einklappbarer Seitenleiste und neutralen Grautönen."
          />
          <OptionCard
            aktiv={einstellungen.design === 'klassisch'}
            onClick={() => set({ design: 'klassisch' })}
            titel="Klassisch"
            beschreibung="Aussehen und Aufbau wie bisher, mit der gewohnten Seitenleiste."
          />
        </div>
      </section>

      {/* Inhaltsausrichtung */}
      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-300 uppercase tracking-wide">Inhaltsausrichtung</h2>
        <div className="space-y-2">
          <OptionCard
            aktiv={einstellungen.ausrichtung === 'links'}
            onClick={() => set({ ausrichtung: 'links' })}
            titel="Linksbündig (Standard)"
            beschreibung="Inhalt beginnt am linken Rand – nutzt die gesamte verfügbare Breite."
          />
          <OptionCard
            aktiv={einstellungen.ausrichtung === 'zentriert'}
            onClick={() => set({ ausrichtung: 'zentriert' })}
            titel="Zentriert"
            beschreibung="Inhalt ist auf max. 1400 px begrenzt und auf breiten Bildschirmen zentriert."
          />
        </div>
      </section>

      {/* Menü-Akzentfarben */}
      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-300 uppercase tracking-wide">Menü-Akzentfarben</h2>
        <div className="space-y-2">
          <OptionCard
            aktiv={!einstellungen.menueFarben}
            onClick={() => set({ menueFarben: false })}
            titel="Aus (Standard)"
            beschreibung="Die Menübereiche in der Seitenleiste sind einheitlich grau."
          />
          <OptionCard
            aktiv={einstellungen.menueFarben}
            onClick={() => set({ menueFarben: true })}
            titel="An"
            beschreibung="Jeder Menübereich (Fakturierung, Buchhaltung, Auswertung, Stammdaten, Einstellungen) bekommt einen farbigen Rand zur schnelleren Orientierung."
          />
        </div>
      </section>

      {/* Spaltenbreite */}
      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-300 uppercase tracking-wide">Spaltenbreite (Listen mit Detail-Panel)</h2>
        <div className="space-y-2">
          <OptionCard
            aktiv={einstellungen.splitter === 'auto'}
            onClick={() => set({ splitter: 'auto' })}
            titel="Automatisch (Standard)"
            beschreibung="Beim Bearbeiten nimmt die Liste 1/3 der Breite ein, das Formular den Rest. Die Detailansicht hat eine feste Breite."
          />
          <OptionCard
            aktiv={einstellungen.splitter === 'manuell'}
            onClick={() => set({ splitter: 'manuell' })}
            titel="Manuell verschiebbar"
            beschreibung="Die Trennlinie zur Detailansicht und zum Formular lässt sich per Maus ziehen, ein Doppelklick setzt sie zurück. Die Breite wird pro Seite gespeichert."
          />
        </div>
      </section>

      {/* Issue #618: nur Linux - eingebauter PDF-Betrachter (WebKitGTK) bleibt auf manchen Rechnern leer */}
      {isTauri() && istLinux() && (
        <section className="space-y-3">
          <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-300 uppercase tracking-wide">PDFs öffnen</h2>
          <div className="space-y-2">
            <OptionCard
              aktiv={!einstellungen.pdfExtern}
              onClick={() => set({ pdfExtern: false })}
              titel="Im RechnungsFee-Fenster (Standard)"
              beschreibung="Rechnungen, Berichte und Belege öffnen sich in einem eigenen Fenster von RechnungsFee."
            />
            <OptionCard
              aktiv={einstellungen.pdfExtern}
              onClick={() => set({ pdfExtern: true })}
              titel="Im eigenen PDF-Programm"
              beschreibung="PDFs öffnen sich in deinem Standard-PDF-Programm (z. B. Atril, Evince, Okular). Hilfreich, wenn das RechnungsFee-Fenster leer bleibt."
            />
          </div>
        </section>
      )}
    </PageContainer>
  )
}
