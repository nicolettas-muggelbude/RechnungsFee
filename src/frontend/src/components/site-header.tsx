import { Link, useLocation } from 'react-router-dom'

import { NavIcon } from '@/components/nav-icon'
import { Button } from '@/components/button/components/button'
import { Separator } from '@/components/ui/separator'
import {
  Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator,
} from '@/components/ui/breadcrumb'
import { SidebarTrigger, useSidebar } from '@/components/sidebar/components/sidebar'
import { openUrl } from '@/api/client'
import { seitenBereich, seitenTitel } from '@/lib/navigation'

export function SiteHeader() {
  const { pathname } = useLocation()
  const { isMobile } = useSidebar()
  const bereich = seitenBereich(pathname)

  return (
    <header className="flex h-(--header-height) shrink-0 items-center gap-2 border-b border-border transition-[width,height] ease-linear">
      <div className="flex w-full items-center gap-1 px-4 lg:gap-2 lg:px-6">
        {isMobile ? (
          <>
            <SidebarTrigger aria-label="Navigation ein- oder ausblenden" />
            <Separator orientation="vertical" className="mx-2 data-[orientation=vertical]:h-4" />
          </>
        ) : null}
        {/* Der Seitentitel selbst steht im PageHeader der Seite */}
        <Breadcrumb>
          <BreadcrumbList>
            {bereich && (
              <>
                <BreadcrumbItem className="hidden sm:inline-flex">
                  <BreadcrumbLink asChild>
                    <Link to={bereich.to}>{bereich.label}</Link>
                  </BreadcrumbLink>
                </BreadcrumbItem>
                <BreadcrumbSeparator className="hidden sm:block" />
              </>
            )}
            <BreadcrumbItem>
              <BreadcrumbPage>{seitenTitel(pathname)}</BreadcrumbPage>
            </BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>
        <div className="ml-auto flex items-center gap-2">
          <Button
            variant="ghost"
            size="sm"
            className="hidden sm:flex"
            onClick={() => openUrl('https://rechnungsfee.app/handbuch')}
            title="Handbuch öffnen (F1)"
          >
            <NavIcon name="help" />
            Handbuch
          </Button>
        </div>
      </div>
    </header>
  )
}
