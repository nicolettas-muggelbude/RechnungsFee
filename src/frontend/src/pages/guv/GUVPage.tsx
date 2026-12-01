import { Fragment, useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { berechneGUV, getUnternehmen, type GUVErgebnis } from '../../api/client'
import { formatWirtschaftsjahrLabel } from '../../utils/wirtschaftsjahr'
import { useBuchungsjahre } from '../../hooks/useBuchungsjahre'
import { SelectFeld } from '@/components/SelectFeld'
import { Field, FieldLabel } from '@/components/ui/field'
import { TitleCard } from '@/components/card/components/title-card'
import { TableCell, TableRow } from '@/components/table/components/table'
import { ZeilenTabelle, Zeile, SummenZeile, ErgebnisZeile } from '@/components/zeilen-tabelle'
import { PageContainer, PageHeader } from '@/components/page/page'

function euroFmt(v: string | number): string {
  const n = typeof v === 'string' ? parseFloat(v) : v
  return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
}

/** Aufschlüsselung einer Position nach EÜR-Zeilen */
function DetailZeile({ zeile, bezeichnung, wert, negativ = false }: {
  zeile: number | string; bezeichnung: string; wert: ReactNode; negativ?: boolean
}) {
  return (
    <TableRow>
      <TableCell className="h-9" />
      <TableCell className="text-muted-foreground h-9 pl-8 text-xs">
        <span className="font-mono mr-2">Z. {zeile}</span>{bezeichnung}
      </TableCell>
      <TableCell className={`h-9 text-right text-xs ${negativ ? 'text-destructive' : 'text-muted-foreground'}`}>{wert}</TableCell>
    </TableRow>
  )
}

export function GUVPage() {
  const now = new Date()
  const [jahr, setJahr] = useState(now.getFullYear() - (now.getMonth() < 3 ? 1 : 0))
  const jahre = useBuchungsjahre()  // Issue #589: nur Jahre mit Buchungen + aktuelles
  const { data: unternehmen } = useQuery({ queryKey: ['unternehmen'], queryFn: getUnternehmen })
  const [detailansicht, setDetailansicht] = useState(false)

  const { data: ergebnis, isLoading, error } = useQuery<GUVErgebnis>({
    queryKey: ['guv-berechnen', jahr],
    queryFn: () => berechneGUV(jahr),
  })

  const ertraege     = ergebnis?.positionen.filter(p => p.typ === 'ertrag')  ?? []
  const aufwendungen = ergebnis?.positionen.filter(p => p.typ === 'aufwand') ?? []
  const jahresergebnis = ergebnis ? parseFloat(ergebnis.jahresergebnis) : 0

  return (
    <PageContainer>
      <PageHeader title="GuV – Gewinn- und Verlustrechnung" description="Näherung auf Basis der EÜR-Daten (Ist-Versteuerung). Für eine prüfungsfähige GuV nach §&nbsp;275 HGB ist ein Steuerberater hinzuzuziehen." />

      {/* Jahresauswahl */}
      <TitleCard heading="Wirtschaftsjahr" headingAs="h2" contentClassName="flex items-center gap-4">
        <Field>
          <FieldLabel htmlFor="guvpage-wirtschaftsjahr">Wirtschaftsjahr</FieldLabel>
          <SelectFeld id="guvpage-wirtschaftsjahr"
            value={jahr}
            onChange={e => setJahr(Number(e.target.value))}
          >
            {jahre.map(j => <option key={j} value={j}>{formatWirtschaftsjahrLabel(j, unternehmen?.geschaeftsjahr_beginn)}</option>)}
          </SelectFeld>
        </Field>
        {isLoading && <span className="text-sm text-slate-500 dark:text-slate-400">Berechne…</span>}
        {ergebnis && !isLoading && (
          <div className="ml-auto">
            <button
              onClick={() => setDetailansicht(v => !v)}
              className={`px-3 py-1.5 text-xs font-medium border rounded-lg transition-colors ${
                detailansicht
                  ? 'bg-blue-600 border-blue-600 text-white hover:bg-blue-700'
                  : 'border-slate-200 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700'
              }`}>
              🔍 Aufschlüsselung
            </button>
          </div>
        )}
      </TitleCard>

      {error && (
        <div className="bg-red-50 dark:bg-red-950 border border-red-200 dark:border-red-800 rounded-xl p-4 mb-6 text-sm text-red-700 dark:text-red-300">
          {(error as Error).message}
        </div>
      )}

      {ergebnis && (
        <>
          {/* Erträge */}
          <ZeilenTabelle titel="Erträge" nrKopf="Nr." bezeichnungKopf="Position"
            fuss={<SummenZeile label="Summe Erträge" wert={euroFmt(ergebnis.summe_ertraege)}
              negativ={parseFloat(ergebnis.summe_ertraege) < 0} />}>
            {ertraege.map(p => (
              <Fragment key={p.nr}>
                <Zeile nr={`${p.nr}.`} label={p.bezeichnung} wert={euroFmt(p.betrag)} negativ={parseFloat(p.betrag) < 0} />
                {detailansicht && p.euer_zeilen.map(z => (
                  <DetailZeile key={z.zeile} zeile={z.zeile} bezeichnung={z.bezeichnung} wert={euroFmt(z.betrag)} />
                ))}
              </Fragment>
            ))}
          </ZeilenTabelle>

          {/* Aufwendungen: als Abzug mit Minuszeichen */}
          <ZeilenTabelle titel="Aufwendungen" nrKopf="Nr." bezeichnungKopf="Position"
            fuss={<SummenZeile label="Summe Aufwendungen"
              wert={<>{parseFloat(ergebnis.summe_aufwendungen) > 0 ? '−' : ''}{euroFmt(ergebnis.summe_aufwendungen)}</>}
              negativ />}>
            {aufwendungen.map(p => (
              <Fragment key={p.nr}>
                <Zeile nr={`${p.nr}.`} label={p.bezeichnung} negativ
                  wert={<>{parseFloat(p.betrag) > 0 ? '−' : ''}{euroFmt(p.betrag)}</>} />
                {detailansicht && p.euer_zeilen.map(z => (
                  <DetailZeile key={z.zeile} zeile={z.zeile} bezeichnung={z.bezeichnung} negativ
                    wert={<>{parseFloat(z.betrag) > 0 ? '−' : ''}{euroFmt(z.betrag)}</>} />
                ))}
              </Fragment>
            ))}
          </ZeilenTabelle>

          {/* Jahresergebnis */}
          <ErgebnisZeile className="mb-4"
            label={jahresergebnis >= 0 ? 'Jahresüberschuss (Gewinn)' : 'Jahresfehlbetrag (Verlust)'}
            wert={euroFmt(ergebnis.jahresergebnis)}
            negativ={jahresergebnis < 0}
          />

          {/* Hinweis */}
          <div className="p-4 bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 rounded-xl text-xs text-blue-700 dark:text-blue-300 leading-relaxed">
            <strong>Hinweis:</strong> Vereinnahmte USt (EÜR Zeile 17) und abziehbare Vorsteuer (Zeile 57)
            sind Steuer-Durchlaufposten und werden in der GuV nicht ausgewiesen. Das Jahresergebnis
            kann daher vom steuerlichen Gewinn der EÜR abweichen.
            Eine prüfungsfähige GuV nach §&nbsp;275 HGB erstellt dein Steuerberater.
          </div>
        </>
      )}
    </PageContainer>
  )
}
