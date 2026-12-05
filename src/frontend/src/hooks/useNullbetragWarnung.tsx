// Warnung vor dem Finalisieren einer 0-€-Rechnung (Dialog:
// components/NullbetragWarnungDialog.tsx). Gleiches Muster wie useRechnungsdatumFrage:
// async Frage-Funktion plus das Dialog-Element, das im JSX gerendert wird.
import { useCallback, useState, type ReactElement } from 'react'
import { NullbetragWarnungDialog, type NullbetragFrage } from '../components/NullbetragWarnungDialog'

const euro = new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' })

/** Abrechnungsdokumente, bei denen 0,00 € auffällig sind. Lieferschein, Angebot und Proforma
 *  bleiben außen vor – dort sind Nullbeträge (unbepreiste Lieferung, Freiposition) normal.
 *  Aufträge prüft AuftraegePage direkt über useNullbetragWarnung('Auftrag'). */
export function istAbrechnungsdokument(dokumentTyp: string | null | undefined): boolean {
  return dokumentTyp === 'Rechnung' || dokumentTyp === 'Gutschrift' || dokumentTyp === 'Abschlagsrechnung'
}

/**
 * Liefert eine async Frage-Funktion und das zugehörige Dialog-Element (im JSX rendern).
 * Ergebnis: true = trotzdem finalisieren, false = abbrechen.
 * Bei Beträgen ab 1 Cent wird nicht gefragt (true).
 * dokumentBezeichnung steht im Dialogtitel, z. B. „Auftrag über 0,00 € finalisieren?".
 */
export function useNullbetragWarnung(dokumentBezeichnung = 'Rechnung'): [
  (brutto: number | string) => Promise<boolean>,
  ReactElement | null,
] {
  const [frage, setFrage] = useState<NullbetragFrage | null>(null)

  const frageNullbetrag = useCallback((brutto: number | string) => {
    const betrag = typeof brutto === 'number' ? brutto : parseFloat(brutto)
    if (!Number.isFinite(betrag) || Math.abs(betrag) >= 0.005) return Promise.resolve(true)
    return new Promise<boolean>((resolve) =>
      setFrage({ betrag: euro.format(Math.abs(betrag)), dokument: dokumentBezeichnung, resolve })
    )
  }, [dokumentBezeichnung])

  const element = frage ? (
    <NullbetragWarnungDialog
      frage={frage}
      onAntwort={(weiter) => { frage.resolve(weiter); setFrage(null) }}
    />
  ) : null

  return [frageNullbetrag, element]
}
