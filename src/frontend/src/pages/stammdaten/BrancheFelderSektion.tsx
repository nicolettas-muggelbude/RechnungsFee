/**
 * Migration 222 (Branchenvorlagen Stufe 1): Einstellungen → Unternehmen → Branche & Felder.
 * Branche wählen und ihre Felder übernehmen (nur hinzufügen, nie ändern oder löschen), Felder je
 * Bereich anpassen, eigene Felder anlegen.
 */
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  brancheUebernehmen, createFormularfeld, deleteFormularfeld, getBranchen, getFormularfelder, updateFormularfeld,
  type BrancheUebernehmenErgebnis, type FeldTyp, type Formularfeld, type FormularBereich, type Unternehmen,
} from '../../api/client'

const BEREICHE: { id: FormularBereich; label: string; hinweis: string }[] = [
  { id: 'kunde', label: 'Kunden', hinweis: 'Erscheinen im Kundenformular und in der Detailansicht.' },
  { id: 'artikel', label: 'Waren', hinweis: 'Artikel vom Typ „Artikel“.' },
  { id: 'dienstleistung', label: 'Dienstleistungen', hinweis: 'Eigene Leistungen und Fremdleistungen.' },
]

const TYPEN: { id: FeldTyp; label: string }[] = [
  { id: 'text', label: 'Text' },
  { id: 'zahl', label: 'Zahl' },
  { id: 'datum', label: 'Datum' },
  { id: 'auswahl', label: 'Auswahl' },
]

const EINGABE = 'rounded-lg border border-slate-300 dark:border-slate-600 px-3 py-1.5 text-sm dark:bg-slate-700 dark:text-slate-100'
const KNOPF = 'px-3 py-1.5 text-sm rounded-lg border border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-40'
const KNOPF_PRIMAER = 'px-3 py-1.5 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50'

const optionenAusText = (t: string) => t.split(',').map(s => s.trim()).filter(Boolean)

function BrancheWahl({ data }: { data: Unternehmen }) {
  const qc = useQueryClient()
  const { data: branchen = [] } = useQuery({ queryKey: ['branchen'], queryFn: getBranchen, staleTime: Infinity })
  const [auswahl, setAuswahl] = useState(data.branche ?? '')
  const [vorschau, setVorschau] = useState<BrancheUebernehmenErgebnis | null>(null)
  const [fehler, setFehler] = useState<string | null>(null)

  const pruefen = useMutation({
    mutationFn: () => brancheUebernehmen(auswahl, true),
    onSuccess: setVorschau,
    onError: (e: Error) => setFehler(e.message),
  })
  const uebernehmen = useMutation({
    mutationFn: () => brancheUebernehmen(auswahl),
    onSuccess: () => {
      setVorschau(null)
      qc.invalidateQueries({ queryKey: ['unternehmen'] })
      qc.invalidateQueries({ queryKey: ['formularfelder'] })
    },
    onError: (e: Error) => setFehler(e.message),
  })

  const bereichLabel = (b: FormularBereich) => BEREICHE.find(x => x.id === b)?.label ?? b

  return (
    <section className="space-y-3">
      <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">Branche</h3>
      <p className="text-xs text-slate-500 dark:text-slate-400">
        Eine Branche bringt passende Felder für Kunden, Waren und Dienstleistungen mit. Beim Übernehmen kommen nur
        Felder dazu, die es noch nicht gibt. Vorhandene Felder und deine Änderungen bleiben unverändert.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor="branche-wahl" className="sr-only">Branche</label>
        <select
          id="branche-wahl" value={auswahl}
          onChange={e => { setAuswahl(e.target.value); setVorschau(null); setFehler(null) }}
          className={`${EINGABE} min-w-[16rem] bg-white`}
        >
          <option value="">– keine –</option>
          {branchen.map(b => <option key={b.schluessel} value={b.schluessel}>{b.symbol} {b.name}</option>)}
        </select>
        <button
          type="button" className={KNOPF} disabled={!auswahl || pruefen.isPending}
          onClick={() => { setFehler(null); pruefen.mutate() }}
        >
          {auswahl && auswahl === data.branche ? 'Auf neue Felder prüfen' : 'Übernehmen …'}
        </button>
      </div>
      {vorschau && (
        <div className="rounded-lg border border-blue-200 dark:border-blue-800 bg-blue-50 dark:bg-blue-950 px-3 py-2 text-sm text-slate-700 dark:text-slate-200 space-y-2">
          {vorschau.neue_felder.length === 0 ? (
            <p>Keine neuen Felder – alle Felder dieser Branche sind schon vorhanden.</p>
          ) : (
            <>
              <p>Diese Felder kommen dazu:</p>
              <ul className="list-disc ps-5">
                {vorschau.neue_felder.map(f => <li key={`${f.bereich}-${f.bezeichnung}`}>{bereichLabel(f.bereich)}: {f.bezeichnung}</li>)}
              </ul>
            </>
          )}
          <div className="flex gap-2">
            <button type="button" className={KNOPF_PRIMAER} disabled={uebernehmen.isPending} onClick={() => uebernehmen.mutate()}>
              {vorschau.neue_felder.length ? 'Übernehmen' : 'Branche speichern'}
            </button>
            <button type="button" className={KNOPF} onClick={() => setVorschau(null)}>Abbrechen</button>
          </div>
        </div>
      )}
      {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}
    </section>
  )
}

function FeldZeile({ feld, oben, unten, onVerschieben }: {
  feld: Formularfeld
  oben: boolean
  unten: boolean
  onVerschieben: (richtung: -1 | 1) => void
}) {
  const qc = useQueryClient()
  const [bearbeiten, setBearbeiten] = useState(false)
  const [bezeichnung, setBezeichnung] = useState(feld.bezeichnung)
  const [typ, setTyp] = useState<FeldTyp>(feld.typ)
  const [optionen, setOptionen] = useState((feld.optionen ?? []).join(', '))
  const [fehler, setFehler] = useState<string | null>(null)

  const neuLaden = () => qc.invalidateQueries({ queryKey: ['formularfelder'] })
  const aendern = useMutation({
    mutationFn: (d: Parameters<typeof updateFormularfeld>[1]) => updateFormularfeld(feld.id, d),
    onSuccess: () => { setBearbeiten(false); setFehler(null); neuLaden() },
    onError: (e: Error) => setFehler(e.message),
  })
  const loeschen = useMutation({
    mutationFn: () => deleteFormularfeld(feld.id),
    onSuccess: neuLaden,
    onError: (e: Error) => setFehler(e.message),
  })

  if (bearbeiten) {
    return (
      <li className="py-2 space-y-2">
        <div className="flex flex-wrap gap-2">
          <input aria-label="Bezeichnung" value={bezeichnung} onChange={e => setBezeichnung(e.target.value)} className={`${EINGABE} flex-1 min-w-[10rem]`} />
          <select aria-label="Typ" value={typ} onChange={e => setTyp(e.target.value as FeldTyp)} disabled={feld.genutzt}
                  title={feld.genutzt ? 'Der Typ lässt sich nur ändern, solange das Feld nirgends ausgefüllt ist.' : undefined}
                  className={`${EINGABE} bg-white`}>
            {TYPEN.map(t => <option key={t.id} value={t.id}>{t.label}</option>)}
          </select>
        </div>
        {typ === 'auswahl' && (
          <input aria-label="Auswahlwerte" value={optionen} onChange={e => setOptionen(e.target.value)}
                 placeholder="Werte, mit Komma getrennt" className={`${EINGABE} w-full`} />
        )}
        <div className="flex gap-2">
          <button type="button" className={KNOPF_PRIMAER} disabled={aendern.isPending || !bezeichnung.trim()}
                  onClick={() => aendern.mutate({
                    bezeichnung: bezeichnung.trim(), typ,
                    optionen: typ === 'auswahl' ? optionenAusText(optionen) : null,
                  })}>Speichern</button>
          <button type="button" className={KNOPF} onClick={() => { setBearbeiten(false); setFehler(null) }}>Abbrechen</button>
        </div>
        {fehler && <p className="text-sm text-red-600 dark:text-red-400">{fehler}</p>}
      </li>
    )
  }

  return (
    <li className={`py-2 ${feld.ausgeblendet ? 'opacity-60' : ''}`}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <div className="flex-1 min-w-[10rem]">
          <span className="text-sm font-medium text-slate-800 dark:text-slate-100">{feld.bezeichnung}</span>
          <span className="ms-2 text-xs text-slate-400 dark:text-slate-500">
            {TYPEN.find(t => t.id === feld.typ)?.label}
            {feld.typ === 'auswahl' && feld.optionen?.length ? ` (${feld.optionen.join(', ')})` : ''}
            {feld.herkunft === 'eigen' ? ' · eigenes Feld' : ''}
          </span>
        </div>
        <label className="flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300">
          <input type="checkbox" checked={!feld.ausgeblendet} onChange={e => aendern.mutate({ ausgeblendet: !e.target.checked })} />
          sichtbar
        </label>
        <label className="flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300">
          <input type="checkbox" checked={feld.pflicht} onChange={e => aendern.mutate({ pflicht: e.target.checked })} />
          Pflicht
        </label>
        {feld.bereich !== 'kunde' && (
          <label className="flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300">
            <input type="checkbox" checked={feld.auf_rechnung} onChange={e => aendern.mutate({ auf_rechnung: e.target.checked })} />
            auf Rechnung
          </label>
        )}
        <div className="flex items-center gap-1">
          <button type="button" className={KNOPF} disabled={oben} onClick={() => onVerschieben(-1)} aria-label={`${feld.bezeichnung} nach oben`}>↑</button>
          <button type="button" className={KNOPF} disabled={unten} onClick={() => onVerschieben(1)} aria-label={`${feld.bezeichnung} nach unten`}>↓</button>
          <button type="button" className={KNOPF} onClick={() => setBearbeiten(true)}>Bearbeiten</button>
          <button type="button" className={KNOPF} disabled={feld.genutzt || loeschen.isPending}
                  title={feld.genutzt ? 'Schon ausgefüllt – lässt sich nur ausblenden, damit keine Daten verloren gehen.' : undefined}
                  onClick={() => { if (window.confirm(`Feld „${feld.bezeichnung}“ löschen?`)) loeschen.mutate() }}>
            Löschen
          </button>
        </div>
      </div>
      {fehler && <p className="mt-1 text-sm text-red-600 dark:text-red-400">{fehler}</p>}
    </li>
  )
}

function NeuesFeld({ bereich }: { bereich: FormularBereich }) {
  const qc = useQueryClient()
  const [offen, setOffen] = useState(false)
  const [bezeichnung, setBezeichnung] = useState('')
  const [typ, setTyp] = useState<FeldTyp>('text')
  const [optionen, setOptionen] = useState('')
  const [aufRechnung, setAufRechnung] = useState(false)
  const anlegen = useMutation({
    mutationFn: () => createFormularfeld({
      bereich, bezeichnung: bezeichnung.trim(), typ,
      optionen: typ === 'auswahl' ? optionenAusText(optionen) : null,
      auf_rechnung: bereich !== 'kunde' && aufRechnung,
    }),
    onSuccess: () => {
      setOffen(false); setBezeichnung(''); setTyp('text'); setOptionen(''); setAufRechnung(false)
      qc.invalidateQueries({ queryKey: ['formularfelder'] })
    },
  })
  if (!offen) {
    return <button type="button" className={KNOPF} onClick={() => setOffen(true)}>+ Feld hinzufügen</button>
  }
  return (
    <div className="space-y-2 rounded-lg border border-slate-200 dark:border-slate-700 p-3">
      <div className="flex flex-wrap gap-2">
        <input aria-label="Bezeichnung des neuen Felds" value={bezeichnung} onChange={e => setBezeichnung(e.target.value)}
               placeholder="Bezeichnung, z. B. Akkukapazität (Wh)" className={`${EINGABE} flex-1 min-w-[12rem]`} />
        <select aria-label="Typ des neuen Felds" value={typ} onChange={e => setTyp(e.target.value as FeldTyp)} className={`${EINGABE} bg-white`}>
          {TYPEN.map(t => <option key={t.id} value={t.id}>{t.label}</option>)}
        </select>
      </div>
      {typ === 'auswahl' && (
        <input aria-label="Auswahlwerte" value={optionen} onChange={e => setOptionen(e.target.value)}
               placeholder="Werte, mit Komma getrennt, z. B. Bosch, Shimano, Yamaha" className={`${EINGABE} w-full`} />
      )}
      {bereich !== 'kunde' && (
        <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
          <input type="checkbox" checked={aufRechnung} onChange={e => setAufRechnung(e.target.checked)} />
          auf der Rechnung unter der Position anzeigen
        </label>
      )}
      <div className="flex gap-2">
        <button type="button" className={KNOPF_PRIMAER} disabled={!bezeichnung.trim() || anlegen.isPending} onClick={() => anlegen.mutate()}>Anlegen</button>
        <button type="button" className={KNOPF} onClick={() => setOffen(false)}>Abbrechen</button>
      </div>
      {anlegen.isError && <p className="text-sm text-red-600 dark:text-red-400">{(anlegen.error as Error).message}</p>}
    </div>
  )
}

function BereichFelder({ bereich, label, hinweis }: { bereich: FormularBereich; label: string; hinweis: string }) {
  const qc = useQueryClient()
  const { data: felder = [] } = useQuery({ queryKey: ['formularfelder', bereich], queryFn: () => getFormularfelder(bereich) })
  const verschieben = useMutation({
    mutationFn: async ({ index, richtung }: { index: number; richtung: -1 | 1 }) => {
      // Reihenfolge neu durchnummerieren, dann die beiden Felder tauschen
      const neu = [...felder]
      const [f] = neu.splice(index, 1)
      neu.splice(index + richtung, 0, f)
      await Promise.all(neu.map((x, i) => x.sortierung !== (i + 1) * 10
        ? updateFormularfeld(x.id, { sortierung: (i + 1) * 10 }) : Promise.resolve(x)))
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['formularfelder'] }),
  })
  return (
    <section className="space-y-2">
      <div>
        <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">{label}</h3>
        <p className="text-xs text-slate-500 dark:text-slate-400">{hinweis}</p>
      </div>
      {felder.length > 0 ? (
        <ul className="divide-y divide-slate-100 dark:divide-slate-700">
          {felder.map((f, i) => (
            <FeldZeile key={f.id} feld={f} oben={i === 0} unten={i === felder.length - 1}
                       onVerschieben={r => verschieben.mutate({ index: i, richtung: r })} />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-slate-400 dark:text-slate-500 italic">Keine Felder.</p>
      )}
      <NeuesFeld bereich={bereich} />
    </section>
  )
}

export function BrancheFelderSektion({ data }: { data: Unternehmen }) {
  return (
    <div className="space-y-8">
      <BrancheWahl data={data} />
      <div className="space-y-2">
        <p className="text-xs text-slate-500 dark:text-slate-400">
          Zusätzliche Felder erscheinen im jeweiligen Formular. Felder mit „auf Rechnung“ stehen unter der Position,
          beim Finalisieren werden sie mit dem Dokument festgeschrieben. Ein Feld, das schon ausgefüllt ist, lässt sich
          nicht löschen, nur ausblenden – die Werte bleiben erhalten.
        </p>
      </div>
      {BEREICHE.map(b => <BereichFelder key={b.id} bereich={b.id} label={b.label} hinweis={b.hinweis} />)}
    </div>
  )
}
