import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { Calendar01Icon, Calendar03Icon } from '@hugeicons/core-free-icons'
import { SegmentTabs } from './SegmentTabs'

// v0.8.0 (#455): einheitlicher Umschalter (Notra-Icon-Tabs) statt selbstgebauter Knopfgruppen

function Aufbau({ value = 'monat', onChange = vi.fn() }: { value?: string; onChange?: (v: string) => void }) {
  return (
    <SegmentTabs<string>
      value={value}
      onChange={onChange}
      aria-label="Filtermodus"
      tabs={[
        { value: 'monat', label: 'Monat', icon: Calendar03Icon },
        { value: 'datum', label: 'Tag', icon: Calendar01Icon },
      ]}
    />
  )
}

describe('SegmentTabs', () => {
  it('ist eine benannte Tab-Leiste mit markiertem aktivem Tab', () => {
    render(<Aufbau />)
    expect(screen.getByRole('tablist', { name: 'Filtermodus' })).toBeTruthy()
    expect(screen.getByRole('tab', { name: /Monat/ }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByRole('tab', { name: /Tag/ }).getAttribute('aria-selected')).toBe('false')
  })

  it('meldet die Auswahl per Klick', () => {
    const onChange = vi.fn()
    render(<Aufbau onChange={onChange} />)
    fireEvent.click(screen.getByRole('tab', { name: /Tag/ }))
    expect(onChange).toHaveBeenCalledWith('datum')
  })

  it('Symbole sind für Screenreader ausgeblendet', () => {
    render(<Aufbau />)
    for (const svg of document.querySelectorAll('svg')) {
      expect(svg.closest('[aria-hidden="true"]') ?? svg.getAttribute('aria-hidden')).toBeTruthy()
    }
  })
})
