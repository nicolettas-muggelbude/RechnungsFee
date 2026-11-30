import { createContext } from 'react'

/** DOM-Knoten im App-Layout neben dem Seitenbereich, in den Seiten ihr Panel portieren. */
export const SeitenPanelKontext = createContext<HTMLElement | null>(null)
