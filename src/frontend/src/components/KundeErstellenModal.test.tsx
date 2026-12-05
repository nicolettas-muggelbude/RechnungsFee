import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { KundeErstellenModal } from './KundeErstellenModal'

// v0.8.0 (#455): Alle Labels sind mit ihren Feldern verknüpft (shadcn Field/FieldLabel)

describe('KundeErstellenModal – Labels', () => {
  it('jedes Feld ist über seine Beschriftung erreichbar', () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <KundeErstellenModal onSave={vi.fn()} onClose={vi.fn()} />
      </QueryClientProvider>,
    )
    for (const name of ['Firmenname', 'Vorname', 'Nachname', 'E-Mail', 'Telefon', 'Kundennummer', 'Notizen']) {
      const feld = screen.getByLabelText(name)
      expect(['INPUT', 'TEXTAREA']).toContain(feld.tagName)
    }
    // IDs sind eindeutig: jedes Label zeigt auf genau ein Feld
    const ids = Array.from(document.querySelectorAll('[data-slot="field-label"]')).map((l) => l.getAttribute('for'))
    expect(new Set(ids).size).toBe(ids.length)
  })
})
