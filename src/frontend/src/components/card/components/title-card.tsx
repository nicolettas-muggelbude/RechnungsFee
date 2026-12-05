import { cn } from "cn";

import { useKlassisch } from "@/hooks/useAnsicht";
import type { TitleCardProps } from "../types/card";

export function TitleCard({
  heading,
  as: Root = "div",
  headingAs: Heading = "p",
  icon,
  action,
  footer,
  accentColor,
  hoverBackground,
  className,
  contentClassName,
  footerClassName,
  accentClassName,
  disabled = false,
  children,
  ...props
}: TitleCardProps) {
  const klassisch = useKlassisch();
  if (klassisch) {
    // Design „Klassisch“: weiße Karte mit grauem Rand und Kopfzeile wie vor dem Redesign
    return (
      <Root
        aria-disabled={disabled || undefined}
        className={cn(
          "flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800",
          disabled && "cursor-not-allowed",
          className
        )}
        {...props}
      >
        <div className="flex items-center justify-between gap-4 border-b border-slate-200 px-4 py-2.5 dark:border-slate-700">
          <div className="flex min-w-0 flex-1 items-center gap-2">
            {icon ? (
              <div className="flex shrink-0 items-center justify-center text-slate-400 dark:text-slate-500 [&_svg]:size-4">
                {icon}
              </div>
            ) : null}
            <Heading className="min-w-0 flex-1 truncate text-sm font-semibold text-slate-700 dark:text-slate-200">
              {heading}
            </Heading>
          </div>
          {action ? <div className="flex shrink-0 items-center gap-2">{action}</div> : null}
        </div>
        <div className={cn("flex-1 px-4 py-3", contentClassName)}>{children}</div>
        {footer ? (
          <div
            className={cn(
              "flex items-center justify-between gap-4 border-t border-slate-200 bg-slate-50 px-4 py-3 dark:border-slate-700 dark:bg-slate-700/40",
              footerClassName
            )}
          >
            {footer}
          </div>
        ) : null}
      </Root>
    );
  }
  return (
    <Root
      aria-disabled={disabled || undefined}
      className={cn(
        "group border-shell-border bg-shell relative isolate flex flex-col overflow-hidden rounded-2xl border px-0.5 pb-0.5",
        disabled && "cursor-not-allowed",
        className
      )}
      {...props}
    >
      {accentColor ? (
        <div
          aria-hidden
          className={cn(
            "pointer-events-none absolute inset-0 -z-10 opacity-0",
            !disabled && "group-hover:opacity-100",
            accentClassName ?? "transition-opacity duration-200 ease-out"
          )}
          style={{
            backgroundImage: `linear-gradient(to bottom right, ${accentColor}20 0%, transparent 50%)`,
          }}
        />
      ) : null}
      {hoverBackground ? (
        <div aria-hidden className="pointer-events-none absolute inset-0 -z-10">
          {hoverBackground}
        </div>
      ) : null}
      <div className="flex min-h-10 items-center justify-between gap-4 px-3.5">
        <div className="flex min-w-0 flex-1 items-center gap-2">
          {icon ? (
            <div className="text-muted-foreground flex size-8 shrink-0 items-center justify-center [&_svg]:size-5">
              {icon}
            </div>
          ) : null}
          <Heading className="min-w-0 flex-1 truncate text-lg font-medium">
            {heading}
          </Heading>
        </div>
        {action ? (
          <div className="flex shrink-0 items-center gap-2">{action}</div>
        ) : null}
      </div>
      <div className="border-table-card-border bg-table-card shadow-table-card flex flex-1 flex-col overflow-hidden rounded-[14px] border">
        <div className={cn("flex-1 px-4 py-3", contentClassName)}>
          {children}
        </div>
        {footer ? (
          <div
            className={cn(
              "border-border/80 flex items-center justify-between gap-4 border-t px-4 py-3",
              footerClassName
            )}
          >
            {footer}
          </div>
        ) : null}
      </div>
    </Root>
  );
}
