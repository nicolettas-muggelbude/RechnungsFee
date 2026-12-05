import { describe, it, expect, beforeAll } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import {
  Sidebar,
  SidebarContent,
  SidebarProvider,
  SidebarRail,
  SidebarTrigger,
} from './sidebar'

// v0.8.0 (Barrierefreiheit, #455): Seitenleiste als benannte Landmarke,
// deutsche Screenreader-Texte und Strg+B ohne Konflikt mit bestehenden Kürzeln.

beforeAll(() => {
  // jsdom kennt ResizeObserver und matchMedia nicht
  if (!window.ResizeObserver) {
    window.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver
  }
  // Desktop-Breite (kein Mobil-Sheet)
  if (!window.matchMedia) {
    window.matchMedia = ((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    })) as typeof window.matchMedia
  }
})

function Aufbau() {
  return (
    <SidebarProvider>
      <Sidebar collapsible="icon">
        <SidebarContent role="navigation" aria-label="Hauptnavigation">
          <a href="/">Cockpit</a>
        </SidebarContent>
        <SidebarRail />
      </Sidebar>
      <SidebarTrigger />
      <textarea aria-label="Notiz" />
    </SidebarProvider>
  )
}

function trigger() {
  return screen.getByRole('button', { name: /Navigation (aus|ein)blenden/ })
}

describe('Sidebar – Barrierefreiheit', () => {
  it('stellt die Navigation als benannte Landmarke bereit', () => {
    render(<Aufbau />)
    expect(screen.getByRole('navigation', { name: 'Hauptnavigation' })).toBeTruthy()
  })

  it('Umschalter hat eine deutsche Beschriftung und meldet den Zustand per aria-expanded', () => {
    render(<Aufbau />)
    expect(trigger().getAttribute('aria-label')).toBe('Navigation ausblenden')
    expect(trigger().getAttribute('aria-expanded')).toBe('true')
    fireEvent.click(trigger())
    expect(trigger().getAttribute('aria-label')).toBe('Navigation einblenden')
    expect(trigger().getAttribute('aria-expanded')).toBe('false')
  })

  it('Breiten-Griff ist ein beschrifteter Trenner', () => {
    render(<Aufbau />)
    const griff = screen.getByRole('separator', { name: 'Breite der Navigation ändern' })
    expect(griff.getAttribute('aria-valuetext')).toMatch(/Pixel|Eingeklappt/)
  })

  it('Strg+B klappt die Navigation außerhalb von Eingabefeldern um', () => {
    render(<Aufbau />)
    fireEvent.keyDown(window, { key: 'b', ctrlKey: true })
    expect(trigger().getAttribute('aria-expanded')).toBe('false')
  })

  it('Strg+B in einem Textfeld bleibt beim Feld (z. B. Fett im MarkdownTextfeld)', () => {
    render(<Aufbau />)
    fireEvent.keyDown(screen.getByLabelText('Notiz'), { key: 'b', ctrlKey: true })
    expect(trigger().getAttribute('aria-expanded')).toBe('true')
  })

  it('bereits behandeltes Strg+B löst die Navigation nicht zusätzlich aus', () => {
    render(<Aufbau />)
    const ereignis = new KeyboardEvent('keydown', { key: 'b', ctrlKey: true, bubbles: true, cancelable: true })
    ereignis.preventDefault()
    window.dispatchEvent(ereignis)
    expect(trigger().getAttribute('aria-expanded')).toBe('true')
  })
})
