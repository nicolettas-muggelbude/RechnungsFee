import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { Modal } from './Modal'
import { SelectFeld } from './SelectFeld'

// v0.8.0 (#455): SelectFeld (shadcn/Radix Select mit nativer <select>-API)

function Aufbau({ onChange = vi.fn(), onClose = vi.fn() }) {
  return (
    <Modal title="Kategorie" onClose={onClose}>
      <label htmlFor="art">Art</label>
      <SelectFeld id="art" value="a" onChange={onChange} aria-describedby="art-hilfe" required>
        <option value="a">Einnahme</option>
        <option value="b">Ausgabe</option>
      </SelectFeld>
      <p id="art-hilfe">Bestimmt die Buchungsrichtung</p>
    </Modal>
  )
}

describe('SelectFeld – Barrierefreiheit', () => {
  it('ist über das Label benannt und gibt Hilfetext und Pflicht weiter', () => {
    render(<Aufbau />)
    const feld = screen.getByRole('combobox', { name: 'Art' })
    expect(feld.getAttribute('aria-describedby')).toBe('art-hilfe')
    expect(feld.getAttribute('aria-required')).toBe('true')
  })

  it('öffnet die Optionsliste innerhalb des Dialogs (aria-modal)', () => {
    render(<Aufbau />)
    const feld = screen.getByRole('combobox', { name: 'Art' })
    fireEvent.keyDown(feld, { key: 'ArrowDown' })
    const liste = screen.getByRole('listbox')
    expect(screen.getByRole('dialog').contains(liste)).toBe(true)
  })

  it('Escape schließt zuerst die Liste, nicht den Dialog', () => {
    const onClose = vi.fn()
    render(<Aufbau onClose={onClose} />)
    const feld = screen.getByRole('combobox', { name: 'Art' })
    fireEvent.keyDown(feld, { key: 'ArrowDown' })
    fireEvent.keyDown(screen.getByRole('listbox'), { key: 'Escape' })
    expect(screen.queryByRole('listbox')).toBeNull()
    expect(onClose).not.toHaveBeenCalled()
  })
})
