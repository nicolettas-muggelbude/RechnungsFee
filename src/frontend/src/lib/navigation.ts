import type { Unternehmen, ZMPruefung } from '@/api/client'

// ---------------------------------------------------------------------------
// Navigationsstruktur der App-Sidebar
// ---------------------------------------------------------------------------

export type NavPunkt = {
  to: string
  label: string
  icon: string
  badge?: boolean
}

export type NavKontext = {
  unt: Unternehmen | undefined
  zm: ZMPruefung | undefined
  kuReverseCharge?: boolean
}

type ZeigenFn = (k: NavKontext) => boolean

export const fakturierungAlle: (NavPunkt & { zeigen: (u: Unternehmen | undefined) => boolean })[] = [
  { to: '/angebote',            label: 'Angebote',            icon: 'request_quote',  zeigen: (u) => !!u?.angebote_aktiv },
  { to: '/auftraege',           label: 'Aufträge',            icon: 'assignment',     zeigen: (u) => !!u?.auftraege_aktiv },
  { to: '/proformas',           label: 'Proforma',            icon: 'description',    zeigen: (u) => !!u?.proforma_aktiv },
  { to: '/lieferscheine',       label: 'Lieferscheine',       icon: 'local_shipping', zeigen: (u) => !!u?.lieferschein_aktiv },
  { to: '/abschlagsrechnungen', label: 'Abschlagsrechnungen', icon: 'payments',       zeigen: (u) => !!u?.abschlagsrechnungen_aktiv },
  { to: '/rechnungen',          label: 'Rechnungen',          icon: 'receipt_long',   zeigen: () => true },
  { to: '/wiederkehrend',       label: 'Wiederkehrend',       icon: 'autorenew',      zeigen: (u) => !!u?.wiederkehrend_aktiv },
]

export const mahnwesenPunkt: NavPunkt = { to: '/mahnwesen', label: 'Mahnwesen', icon: 'gavel' }

export const buchhaltungBasis: NavPunkt[] = [
  { to: '/journal',          label: 'Journal',         icon: 'menu_book' },
  { to: '/tagesabschluesse', label: 'Tagesabschlüsse', icon: 'today' },
]

export const buchungsvorlagenPunkt: NavPunkt = { to: '/buchungsvorlagen', label: 'Buchungsvorlagen', icon: 'repeat' }

export const buchhaltungOptional: (NavPunkt & { zeigen: (u: Unternehmen | undefined) => boolean })[] = [
  { to: '/bank-import', label: 'Bank-Import', icon: 'account_balance', zeigen: (u) => !!u?.bank_import_aktiv },
]

export const auswertungAlle: (NavPunkt & { zeigen: ZeigenFn })[] = [
  { to: '/cockpit',           label: 'Cockpit',           icon: 'dashboard',       zeigen: () => true },
  { to: '/euer',              label: 'EÜR',               icon: 'bar_chart',       zeigen: () => true },
  { to: '/anlageverzeichnis', label: 'AVEÜR',             icon: 'domain',          zeigen: () => true },
  { to: '/guv',               label: 'GuV',               icon: 'trending_up',     zeigen: ({ unt }) => !!unt?.guv_aktiv },
  { to: '/kontenuebersicht',  label: 'Kontenübersicht',   icon: 'view_list',       zeigen: ({ unt }) => !!unt?.kontenuebersicht_aktiv },
  { to: '/inventurliste',     label: 'Inventurliste',     icon: 'checklist',       zeigen: ({ unt }) => !!unt?.lagerführung_aktiv },
  { to: '/kontokorrent',      label: 'Kontokorrent',      icon: 'balance',         zeigen: () => true },
  { to: '/verbindlichkeiten', label: 'Verbindlichkeiten', icon: 'payments',        zeigen: () => true },
  { to: '/ustva',             label: 'UStVA',             icon: 'account_balance', zeigen: ({ unt, kuReverseCharge }) => !unt?.ist_kleinunternehmer || !!kuReverseCharge },  // Issue #459
  { to: '/jahres-ust',        label: 'Jahres-USt',        icon: 'calendar_month',  zeigen: () => true },
  { to: '/zm',                label: 'ZM',                icon: 'public',          zeigen: ({ zm }) => !!zm?.hat_ig_eintraege },
  { to: '/anlage-s',          label: 'Anlage S',          icon: 'article',         zeigen: ({ unt }) => unt?.taetigkeitsart !== 'gewerbe' },
  { to: '/anlage-g',          label: 'Anlage G',          icon: 'article',         zeigen: ({ unt }) => unt?.taetigkeitsart === 'gewerbe' || unt?.taetigkeitsart === 'gemischt' },
  { to: '/eks',               label: 'EKS',               icon: 'assignment_ind',  zeigen: ({ unt }) => !!unt?.bezieht_transferleistungen },
  { to: '/fristen',           label: 'Fristen',           icon: 'event',           zeigen: () => true },
  { to: '/exporte',           label: 'Exporte',           icon: 'upload_file',     zeigen: () => true },
]

export const stammdaten: NavPunkt[] = [
  { to: '/kunden',      label: 'Kunden',      icon: 'person' },
  { to: '/lieferanten', label: 'Lieferanten', icon: 'factory' },
  { to: '/artikel',     label: 'Artikel',     icon: 'inventory_2' },
]

export const einstellungen: NavPunkt[] = [
  { to: '/ansicht',                 label: 'Ansicht',           icon: 'tune' },
  { to: '/dokumentenpakete',        label: 'Dokumentenpakete',  icon: 'folder_zip' },
  { to: '/konten',                  label: 'Konten',            icon: 'account_balance_wallet' },
  { to: '/kategorien',              label: 'Kategorien',        icon: 'label' },
  { to: '/nummernkreise',           label: 'Nummernkreise',     icon: 'pin' },
  { to: '/ust-saetze',              label: 'Steuersätze',       icon: 'percent' },
  { to: '/mahnwesen-einstellungen', label: 'Mahnwesen',         icon: 'gavel' },
  { to: '/vorlagen',                label: 'Rechnungsvorlagen', icon: 'file_copy' },
  { to: '/unternehmen',             label: 'Unternehmen',       icon: 'business' },
]

export const sonstige: NavPunkt[] = [
  { to: '/datenmigration', label: 'Datenübernahme', icon: 'upload_file' },
  { to: '/profile',        label: 'Profile',        icon: 'switch_account' },
  { to: '/backup',         label: 'Backup',         icon: 'save' },
  { to: '/info',           label: 'Info & Updates', icon: 'info' },
  { to: '/spenden',        label: 'Spenden',        icon: 'volunteer_activism' },
]

/** Farbiger Rand je Bereich (Einstellung „Menüfarben“ unter Ansicht). */
export const AKZENT_FARBEN = {
  fakturierung:  'border-blue-500 dark:border-blue-400',
  buchhaltung:   'border-violet-500 dark:border-violet-400',
  auswertung:    'border-teal-500 dark:border-teal-400',
  stammdaten:    'border-fuchsia-500 dark:border-fuchsia-400',
  einstellungen: 'border-border',
} as const

/** Ist der Menüpunkt für diesen Pfad aktiv? „/“ nur exakt, sonst auch Unterseiten. */
export function istAktiv(to: string, pathname: string): boolean {
  if (to === '/') return pathname === '/'
  return pathname === to || pathname.startsWith(`${to}/`)
}

/** Bereich der Seitenleiste, zu dem der Pfad gehört (für die Brotkrumen). */
export function seitenBereich(pathname: string): { label: string; to: string } | undefined {
  const bereiche: Array<[string, string, NavPunkt[]]> = [
    ['Fakturierung', '/rechnungen', [...fakturierungAlle, mahnwesenPunkt]],
    ['Buchhaltung', '/journal', [...buchhaltungBasis, buchungsvorlagenPunkt, ...buchhaltungOptional]],
    ['Auswertung', '/cockpit', auswertungAlle],
    ['Stammdaten', '/kunden', stammdaten],
    ['Einstellungen', '/ansicht', einstellungen],
  ]
  const treffer = bereiche.find(([, , punkte]) => punkte.some((n) => istAktiv(n.to, pathname)))
  return treffer ? { label: treffer[0], to: treffer[1] } : undefined
}

/** Seitentitel für den Kopfbereich, abgeleitet aus den Menüpunkten. */
export function seitenTitel(pathname: string): string {
  if (pathname === '/') return 'Dashboard'
  const alle: NavPunkt[] = [
    ...fakturierungAlle, mahnwesenPunkt,
    ...buchhaltungBasis, buchungsvorlagenPunkt, ...buchhaltungOptional,
    ...auswertungAlle, ...stammdaten, ...sonstige,
  ]
  // Einstellungen zuletzt: „/mahnwesen-einstellungen“ heißt im Menü nur „Mahnwesen“
  const treffer = alle.find((n) => istAktiv(n.to, pathname))
  if (treffer) return treffer.label
  const einst = einstellungen.find((n) => istAktiv(n.to, pathname))
  if (einst) return einst.to === '/mahnwesen-einstellungen' ? 'Mahnwesen-Einstellungen' : einst.label
  return 'RechnungsFee'
}
