export const DROPDOWN_POPUP_CLASS_NAME =
  "ring-0 p-1 shadow-none z-50 overflow-x-hidden overflow-y-auto rounded-[0.875rem] border border-border bg-popover bg-linear-to-b from-background to-[color-mix(in_oklab,var(--color-background),var(--color-foreground)_2.5%)] text-popover-foreground shadow-[inset_0_1px_0_rgba(255,255,255,0.8),0_1px_2px_rgba(0,0,0,0.05),0_12px_32px_-8px_rgba(0,0,0,0.16)] outline-none transition-[opacity,scale] duration-150 ease-[cubic-bezier(0.23,1,0.32,1)] [corner-shape:squircle] data-ending-style:opacity-0 data-ending-style:duration-100 data-starting-style:opacity-0 motion-safe:data-ending-style:scale-[0.97] motion-safe:data-starting-style:scale-[0.97] motion-reduce:transition-none dark:border-input dark:from-muted dark:to-shell dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.06),0_2px_4px_rgba(0,0,0,0.3),0_16px_32px_-8px_rgba(0,0,0,0.6)]";

export const DROPDOWN_ITEM_CLASS_NAME =
  "relative flex min-h-8 cursor-pointer select-none items-center gap-2 rounded-[0.625rem] px-2.5 py-1 text-sm leading-5 outline-hidden [overflow-wrap:anywhere] transition-none [corner-shape:squircle] data-inset:pl-[2.125rem] focus:bg-foreground/[0.05] dark:focus:bg-foreground/[0.07] focus:text-foreground focus:**:text-foreground data-highlighted:bg-foreground/[0.05] data-highlighted:text-foreground dark:data-highlighted:bg-foreground/[0.07] dark:data-highlighted:shadow-[inset_0_1px_0_rgba(255,255,255,0.04)] data-popup-open:bg-foreground/[0.05] dark:data-popup-open:bg-foreground/[0.07] data-popup-open:text-foreground data-open:bg-transparent data-open:text-foreground data-disabled:pointer-events-none data-disabled:cursor-not-allowed data-disabled:opacity-50 *:[svg]:text-muted-foreground data-highlighted:*:[svg]:text-foreground [&_svg:not([class*='size-'])]:size-4 [&_svg]:pointer-events-none [&_svg]:shrink-0";

export const DROPDOWN_INDICATOR_ITEM_CLASS_NAME =
  "pr-[2.125rem] *:data-[slot$=indicator]:right-2.5 *:data-[slot$=indicator]:size-4";

export const DROPDOWN_LABEL_CLASS_NAME =
  "px-2.5 pt-1.5 pb-1 text-xs font-medium text-muted-foreground data-inset:pl-[2.125rem]";

export const DROPDOWN_SHORTCUT_CLASS_NAME =
  "ml-auto shrink-0 pl-4 font-sans text-xs tracking-wider text-muted-foreground/70 tabular-nums group-focus/dropdown-menu-item:text-muted-foreground/70";
