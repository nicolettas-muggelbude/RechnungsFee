import { useState } from 'react'

const STORAGE_KEY = 'adressvorschlaege'

/**
 * Adressvorschläge (OpenPLZ API) sind optional und standardmäßig AUS: erst die Checkbox im
 * Adressblock aktiviert sie. Die Wahl gilt geräteweit, damit sie nicht in jedem Formular neu
 * gesetzt werden muss - gleiches Muster wie die übrigen Ansichts-Schalter (z. B. Stornos
 * ausblenden im Journal).
 */
export function useAdressvorschlaege(): [boolean, (v: boolean) => void] {
  const [aktiv, setAktiv] = useState(() => {
    try { return localStorage.getItem(STORAGE_KEY) === '1' } catch { return false }
  })

  function setzen(v: boolean) {
    setAktiv(v)
    try { localStorage.setItem(STORAGE_KEY, v ? '1' : '0') } catch { /* Speicher nicht verfügbar */ }
  }

  return [aktiv, setzen]
}
