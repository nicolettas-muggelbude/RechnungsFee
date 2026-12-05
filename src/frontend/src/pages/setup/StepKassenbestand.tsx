import { Input } from '@/components/ui/input'
import { Field, FieldLabel } from '@/components/ui/field'
import { Button } from '@/components/button/components/button'

type Props = {
  onNext: (betrag: string) => void
  onBack: () => void
  isLoading?: boolean
}

export function StepKassenbestand({ onNext, onBack, isLoading }: Props) {
  return (
    <div className="space-y-5">
      <p className="text-sm text-slate-600 dark:text-slate-300">
        Falls du bereits Bargeld in deiner Kasse hast, trag hier den aktuellen Bestand ein.
        Dieser Anfangsbestand wird als unveränderlicher Journaleintrag gespeichert.
      </p>
      <div className="rounded-lg bg-blue-50 dark:bg-blue-950 border border-blue-200 dark:border-blue-800 px-4 py-3 text-sm text-blue-700 dark:text-blue-300">
        <strong>Kein Bargeld?</strong> Kein Problem – einfach 0 lassen und überspringen.
      </div>

      <Field>
        <FieldLabel htmlFor="kassenbestand">
          Bargeld-Anfangsbestand (€)
        </FieldLabel>
        <Input
          id="kassenbestand"
          type="number"
          min="0"
          step="0.01"
          defaultValue="0"
        />
      </Field>

      <div className="pt-2 flex justify-between">
        <Button variant="ghost" size="lg"
          type="button"
          onClick={onBack}
        >
          ← Zurück
        </Button>
        <Button size="lg"
          type="button"
          disabled={isLoading}
          onClick={() => {
            const input = document.getElementById('kassenbestand') as HTMLInputElement
            onNext(input.value || '0')
          }}
        >
          {isLoading ? 'Speichern…' : 'Einrichtung abschließen ✓'}
        </Button>
      </div>
    </div>
  )
}
