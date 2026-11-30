import type { ComponentProps } from 'react'
import { NavLink, useLocation, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  Analytics01Icon,
  BalanceScaleIcon,
  BankIcon,
  BookOpen01Icon,
  Building01Icon,
  Building03Icon,
  Calendar01Icon,
  Calendar03Icon,
  CalendarAdd01Icon,
  ChartIncreaseIcon,
  CheckListIcon,
  Contact01Icon,
  Copy01Icon,
  DashboardSquare01Icon,
  DeliveryTruck01Icon,
  Factory01Icon,
  FavouriteIcon,
  File01Icon,
  File02Icon,
  FloppyDiskIcon,
  FolderZipIcon,
  Globe02Icon,
  HashIcon,
  Home01Icon,
  InformationCircleIcon,
  Invoice01Icon,
  Invoice03Icon,
  LeftToRightListDashIcon,
  LegalHammerIcon,
  Message01Icon,
  Money01Icon,
  News01Icon,
  Package01Icon,
  PercentIcon,
  RepeatIcon,
  Settings01Icon,
  SlidersHorizontalIcon,
  Tag01Icon,
  Task01Icon,
  Upload01Icon,
  UserIcon,
  UserIdVerificationIcon,
  UserSwitchIcon,
  Wallet01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { cn } from 'cn'

import {
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuSeparator,
} from '@/components/dropdown-menu/components/dropdown-menu'
import { SidebarNav } from '@/components/app-sidebar/components/sidebar-nav'
import { SidebarSearch } from '@/components/app-sidebar/components/sidebar-search'
import { SidebarHeaderRow } from '@/components/app-sidebar/components/sidebar-switcher'
import { SidebarUserMenu } from '@/components/app-sidebar/components/sidebar-user-menu'
import { useScrollMore } from '@/components/app-sidebar/hooks/use-scroll-more'
import type { SidebarLinkRender, SidebarNavGroup } from '@/components/app-sidebar/types/app-sidebar'
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  SidebarTrigger,
  useSidebar,
} from '@/components/sidebar/components/sidebar'
import {
  getFaelligeBuchungsvorlagen,
  getMahnwesenEinstellungen,
  getProfile,
  getUnternehmen,
  openUrl,
  pruefKleinunternehmerUStVA,
  pruefZM,
} from '@/api/client'
import { useAnsicht } from '@/hooks/useAnsicht'
import {
  auswertungAlle,
  buchhaltungBasis,
  buchhaltungOptional,
  buchungsvorlagenPunkt,
  einstellungen as einstellungenNav,
  fakturierungAlle,
  istAktiv,
  mahnwesenPunkt,
  sonstige,
  stammdaten,
  type NavKontext,
  type NavPunkt,
} from '@/lib/navigation'

const MENU_ITEM_CLASS_NAME = 'cursor-pointer py-1.5'

const BEREICH_FARBE = {
  fakturierung: 'text-blue-600 dark:text-blue-400',
  buchhaltung: 'text-violet-600 dark:text-violet-400',
  auswertung: 'text-teal-600 dark:text-teal-400',
  stammdaten: 'text-fuchsia-600 dark:text-fuchsia-400',
  einstellungen: 'text-muted-foreground',
} as const

type Icon = typeof Home01Icon

const PUNKT_ICONS: Record<string, Icon> = {
  '/angebote': File01Icon,
  '/auftraege': Task01Icon,
  '/proformas': File02Icon,
  '/lieferscheine': DeliveryTruck01Icon,
  '/abschlagsrechnungen': Money01Icon,
  '/rechnungen': Invoice03Icon,
  '/wiederkehrend': RepeatIcon,
  '/mahnwesen': LegalHammerIcon,
  '/journal': BookOpen01Icon,
  '/tagesabschluesse': Calendar03Icon,
  '/buchungsvorlagen': RepeatIcon,
  '/bank-import': BankIcon,
  '/cockpit': DashboardSquare01Icon,
  '/euer': Analytics01Icon,
  '/anlageverzeichnis': Building03Icon,
  '/guv': ChartIncreaseIcon,
  '/kontenuebersicht': LeftToRightListDashIcon,
  '/inventurliste': CheckListIcon,
  '/kontokorrent': BalanceScaleIcon,
  '/verbindlichkeiten': Wallet01Icon,
  '/ustva': BankIcon,
  '/jahres-ust': Calendar01Icon,
  '/zm': Globe02Icon,
  '/anlage-s': News01Icon,
  '/anlage-g': News01Icon,
  '/eks': UserIdVerificationIcon,
  '/fristen': CalendarAdd01Icon,
  '/exporte': Upload01Icon,
  '/kunden': UserIcon,
  '/lieferanten': Factory01Icon,
  '/artikel': Package01Icon,
  '/ansicht': SlidersHorizontalIcon,
  '/dokumentenpakete': FolderZipIcon,
  '/konten': Wallet01Icon,
  '/kategorien': Tag01Icon,
  '/nummernkreise': HashIcon,
  '/ust-saetze': PercentIcon,
  '/mahnwesen-einstellungen': LegalHammerIcon,
  '/vorlagen': Copy01Icon,
  '/unternehmen': Building01Icon,
  '/datenmigration': Upload01Icon,
  '/profile': UserSwitchIcon,
  '/backup': FloppyDiskIcon,
  '/info': InformationCircleIcon,
  '/spenden': FavouriteIcon,
}

function IconEl({ icon, className }: { icon: Icon; className?: string }) {
  return <HugeiconsIcon icon={icon} className={className} aria-hidden="true" />
}

function bereich(
  title: string,
  icon: Icon,
  punkte: NavPunkt[],
  className?: string,
  bevorzugt?: string,
): SidebarNavGroup | null {
  if (punkte.length === 0) return null
  const items = punkte.map((punkt) => ({
    title: punkt.label,
    href: punkt.to,
    badge: punkt.badge ? 'fällig' : undefined,
  }))
  return {
    title,
    href: items.find((item) => item.href === bevorzugt)?.href ?? items[0].href,
    icon: <IconEl icon={icon} className={className} />,
    badge: punkte.some((punkt) => punkt.badge) ? 'fällig' : undefined,
    items,
  }
}

function einzel(punkt: NavPunkt): SidebarNavGroup {
  return {
    title: punkt.label,
    href: punkt.to,
    icon: <IconEl icon={PUNKT_ICONS[punkt.to] ?? InformationCircleIcon} />,
    badge: punkt.badge ? 'fällig' : undefined,
  }
}

function aktiverHref(pathname: string, groups: readonly SidebarNavGroup[]) {
  const hrefs = groups.flatMap((group) => [group.href, ...(group.items ?? []).map((item) => item.href)])
  return hrefs.filter((href) => istAktiv(href, pathname)).sort((a, b) => b.length - a.length)[0] ?? null
}

function seiteSuchen() {
  const feld = document.querySelector<HTMLInputElement>('[data-search-input]')
  if (!feld) return
  feld.focus()
  feld.select()
}

export function AppSidebar({ className, ...props }: ComponentProps<typeof Sidebar>) {
  const { einstellungen } = useAnsicht()
  const location = useLocation()
  const navigate = useNavigate()
  const { isMobile, setOpenMobile } = useSidebar()
  const { hasMore: scrollHatMehr, ref: scrollRef } = useScrollMore<HTMLDivElement>()
  const farbig = einstellungen.menueFarben
  const farbe = (bereichName: keyof typeof BEREICH_FARBE) =>
    farbig ? BEREICH_FARBE[bereichName] : undefined

  const { data: untRoh } = useQuery({
    queryKey: ['unternehmen'],
    queryFn: getUnternehmen,
    staleTime: 1000 * 60 * 5,
  })
  const unt = untRoh ?? undefined

  const { data: profilListe } = useQuery({
    queryKey: ['profile'],
    queryFn: getProfile,
    staleTime: 1000 * 60 * 5,
  })
  const aktivesProfil = profilListe?.profile.find((profil) => profil.aktiv)?.name
  const mehrereProfile = (profilListe?.profile.length ?? 0) > 1

  const { data: zmPruefung } = useQuery({
    queryKey: ['zm-pruefen'],
    queryFn: pruefZM,
    staleTime: 1000 * 60 * 10,
    enabled: !unt?.ist_kleinunternehmer,
  })

  const { data: mahnwesenEinst } = useQuery({
    queryKey: ['mahnwesen-einstellungen'],
    queryFn: getMahnwesenEinstellungen,
    staleTime: 1000 * 60 * 5,
  })

  const { data: kuPruefung } = useQuery({
    queryKey: ['ustva-ku-pruefen'],
    queryFn: pruefKleinunternehmerUStVA,
    staleTime: 1000 * 60 * 10,
    enabled: !!unt?.ist_kleinunternehmer,
  })

  const { data: faelligeBuchungen = [] } = useQuery({
    queryKey: ['buchungsvorlagen-faellig'],
    queryFn: getFaelligeBuchungsvorlagen,
    enabled: !!unt?.buchungsvorlagen_aktiv,
    refetchInterval: 5 * 60 * 1000,
  })

  const navKontext: NavKontext = { unt, zm: zmPruefung, kuReverseCharge: kuPruefung?.hat_reverse_charge }
  const faellig = faelligeBuchungen.length > 0

  const fakturierung: NavPunkt[] = [
    ...fakturierungAlle.filter((punkt) => punkt.zeigen(unt)),
    ...(mahnwesenEinst?.aktiv ? [mahnwesenPunkt] : []),
  ]
  const buchhaltung: NavPunkt[] = [
    ...buchhaltungBasis,
    ...(unt?.buchungsvorlagen_aktiv ? [{ ...buchungsvorlagenPunkt, badge: faellig }] : []),
    ...buchhaltungOptional.filter((punkt) => punkt.zeigen(unt)),
  ]
  const weitere = sonstige.filter((punkt) => {
    if (punkt.to === '/datenmigration') return !!unt?.datenmigration_aktiv
    if (punkt.to === '/profile') return !!unt?.profilmanager_aktiv || mehrereProfile
    return true
  })

  const hauptGruppen = [
    {
      title: 'Dashboard',
      href: '/',
      icon: <IconEl icon={Home01Icon} />,
    } satisfies SidebarNavGroup,
    bereich('Fakturierung', Invoice01Icon, fakturierung, farbe('fakturierung'), '/rechnungen'),
    bereich('Buchhaltung', BookOpen01Icon, buchhaltung, farbe('buchhaltung'), '/journal'),
    bereich('Auswertung', ChartIncreaseIcon, auswertungAlle.filter((punkt) => punkt.zeigen(navKontext)), farbe('auswertung'), '/cockpit'),
    bereich('Stammdaten', Contact01Icon, stammdaten, farbe('stammdaten'), '/kunden'),
    bereich('Einstellungen', Settings01Icon, einstellungenNav, farbe('einstellungen'), '/ansicht'),
  ].filter((gruppe): gruppe is SidebarNavGroup => gruppe !== null)

  const fussGruppen = weitere.map(einzel)
  const activeHref = aktiverHref(location.pathname, [...hauptGruppen, ...fussGruppen])

  const anzeigeName =
    unt?.firmenname?.trim() ||
    [unt?.vorname, unt?.nachname].filter(Boolean).join(' ') ||
    'Mein Unternehmen'
  const unterzeile = mehrereProfile && aktivesProfil ? `Profil: ${aktivesProfil}` : unt?.email
  const profileAnzeigen = !!unt?.profilmanager_aktiv || mehrereProfile

  const gehe = (to: string) => {
    navigate(to)
    if (isMobile) setOpenMobile(false)
  }

  const linkRender: SidebarLinkRender = ({ href, onClick, children, ...linkProps }) => (
    <NavLink
      to={href}
      end={href === '/'}
      {...linkProps}
      onClick={(event) => {
        onClick?.(event)
        if (isMobile) setOpenMobile(false)
      }}
    >
      {children}
    </NavLink>
  )

  return (
    <Sidebar collapsible="icon" className={cn('border-none', className)} {...props}>
      <SidebarHeader className="pt-px pb-0.5">
        <SidebarHeaderRow trigger={<SidebarTrigger aria-label="Navigation ein- oder ausblenden" />}>
          <SidebarMenu>
            <SidebarMenuItem>
              <SidebarMenuButton
                size="lg"
                tooltip="RechnungsFee"
                aria-label={`RechnungsFee ${__APP_VERSION__}, zur Startseite`}
                className="h-auto p-1 [--sidebar-lg-icon:1.75rem] group-data-[collapsible=icon]:h-12 group-data-[collapsible=icon]:p-0!"
                render={(props) => <NavLink to="/" end {...props} />}
              >
                <img
                  src="/logo.svg"
                  alt=""
                  className="size-16 shrink-0 transition-[width,height] duration-200 ease-(--sidebar-ease) group-data-[collapsible=icon]:size-7 motion-reduce:transition-none"
                />
                <span className="text-xs text-muted-foreground group-data-[collapsible=icon]:hidden">v{__APP_VERSION__}</span>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarHeaderRow>
      </SidebarHeader>
      <div className="px-2 pt-2.5 pb-3">
        <SidebarSearch label="Suchen" shortcut="Ctrl F" onClick={seiteSuchen} />
      </div>
      <SidebarContent ref={scrollRef} role="navigation" aria-label="Hauptnavigation">
        <SidebarGroup>
          <SidebarNav groups={hauptGruppen} activeHref={activeHref} linkRender={linkRender} />
        </SidebarGroup>
        <SidebarGroup className="mt-auto gap-1 pb-0">
          {fussGruppen.length > 0 && (
            <SidebarNav groups={fussGruppen} activeHref={activeHref} linkRender={linkRender} />
          )}
          <SidebarMenu>
            <SidebarMenuItem>
              <SidebarMenuButton tooltip="Handbuch" onClick={() => openUrl('https://rechnungsfee.app/handbuch')}>
                <IconEl icon={BookOpen01Icon} />
                <span>Handbuch</span>
              </SidebarMenuButton>
            </SidebarMenuItem>
            <SidebarMenuItem>
              <SidebarMenuButton tooltip="Community" onClick={() => openUrl('https://community.rechnungsfee.app')}>
                <IconEl icon={Message01Icon} />
                <span>Community</span>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarGroup>
      </SidebarContent>
      <div className="relative shrink-0">
        {scrollHatMehr ? (
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-x-0 bottom-full z-10 h-8 bg-linear-to-t from-sidebar to-transparent group-data-[collapsible=icon]:hidden"
          />
        ) : null}
      </div>
      <SidebarFooter className="pt-1.75">
        <SidebarUserMenu name={anzeigeName} email={unterzeile}>
          <DropdownMenuGroup>
            <DropdownMenuItem className={MENU_ITEM_CLASS_NAME} onSelect={() => gehe('/unternehmen')}>
              <IconEl icon={Building01Icon} />
              Unternehmen
            </DropdownMenuItem>
            {profileAnzeigen && (
              <DropdownMenuItem className={MENU_ITEM_CLASS_NAME} onSelect={() => gehe('/profile')}>
                <IconEl icon={UserSwitchIcon} />
                Profil wechseln
              </DropdownMenuItem>
            )}
            <DropdownMenuItem className={MENU_ITEM_CLASS_NAME} onSelect={() => gehe('/ansicht')}>
              <IconEl icon={SlidersHorizontalIcon} />
              Ansicht
            </DropdownMenuItem>
          </DropdownMenuGroup>
          <DropdownMenuSeparator />
          <DropdownMenuItem className={MENU_ITEM_CLASS_NAME} onSelect={() => gehe('/backup')}>
            <IconEl icon={FloppyDiskIcon} />
            Backup
          </DropdownMenuItem>
        </SidebarUserMenu>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}
