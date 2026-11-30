import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

// Testing-Library räumt nach jedem Test das DOM auf.
afterEach(() => cleanup())

// jsdom kennt einige Browser-APIs nicht, die Radix (Popover, Select) braucht
if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
}
if (!Element.prototype.scrollIntoView) Element.prototype.scrollIntoView = () => {}
if (!Element.prototype.hasPointerCapture) Element.prototype.hasPointerCapture = () => false
