/**
 * Notra-Look für Such-Comboboxen (Stammdaten, Länder): das Eingabefeld hat die
 * Depth-Fläche des Outline-Buttons, die Liste die Fläche und Einträge des
 * Notra-Dropdowns.
 */
export const COMBOBOX_INPUT_CLASS_NAME =
  "h-9 w-full min-w-0 rounded-lg border border-border bg-linear-to-b from-background to-muted px-3 text-sm text-foreground shadow-[inset_0_1px_0_rgba(255,255,255,0.7),0_1px_2px_rgba(0,0,0,0.06)] outline-none transition-[border-color,box-shadow] [corner-shape:squircle] placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/40 supports-[corner-shape:squircle]:rounded-[0.75rem] dark:from-input dark:to-muted dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.06),0_1px_2px_rgba(0,0,0,0.4)]";

/** Fläche der Liste in einem shadcn-Popover (an das Eingabefeld geheftet). */
export const COMBOBOX_POPOVER_CLASS_NAME =
  "w-(--radix-popover-trigger-width) max-h-64 gap-0 overflow-y-auto overscroll-contain rounded-[0.875rem] border border-border bg-popover bg-linear-to-b from-background to-[color-mix(in_oklab,var(--color-background),var(--color-foreground)_2.5%)] p-1 text-popover-foreground ring-0 shadow-[inset_0_1px_0_rgba(255,255,255,0.8),0_1px_2px_rgba(0,0,0,0.05),0_12px_32px_-8px_rgba(0,0,0,0.16)] [corner-shape:squircle] dark:border-input dark:from-muted dark:to-shell dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.06),0_2px_4px_rgba(0,0,0,0.3),0_16px_32px_-8px_rgba(0,0,0,0.6)]";

export const COMBOBOX_ITEM_CLASS_NAME =
  "relative flex min-h-8 w-full cursor-pointer select-none items-center gap-2 rounded-[0.625rem] px-2.5 py-1 text-left text-sm leading-5 outline-hidden [overflow-wrap:anywhere] [corner-shape:squircle] data-highlighted:bg-foreground/[0.05] data-highlighted:text-foreground dark:data-highlighted:bg-foreground/[0.07] dark:data-highlighted:shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]";

export const COMBOBOX_EMPTY_CLASS_NAME =
  "flex items-center gap-2 px-2.5 py-2 text-sm text-muted-foreground";

export const COMBOBOX_FOOTER_CLASS_NAME =
  "mt-1 border-t border-border px-2.5 pt-1.5 pb-1 text-xs text-muted-foreground";
