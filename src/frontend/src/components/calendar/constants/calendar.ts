export const CALENDAR_EASE = "ease-[cubic-bezier(0.22,1,0.36,1)]";

/** The theme's primary fill, shaded like the Stepper's, for picked days. */
export const CALENDAR_FILL =
  "bg-linear-to-b from-primary to-[color-mix(in_oklab,var(--color-primary,var(--primary))_88%,black)] shadow-[inset_0_0.0625rem_0_#FFFFFF33,0_0.0625rem_0.125rem_color-mix(in_oklab,var(--color-primary,var(--primary))_20%,transparent)]";

/** The raised chip the Stepper uses for its current step, for today. */
export const CALENDAR_TODAY =
  "bg-linear-to-b from-white to-[#F2F2F2] shadow-[0_0.0625rem_0.25rem_#28282833,0_0_0_0.0625rem_#1E1E1E0D] dark:from-[#3A3A40] dark:to-[#2C2C31] dark:shadow-[0_0.0625rem_0.25rem_#00000099,0_0_0_0.0625rem_#FFFFFF1A]";

/** The tinted band that joins the two ends of a range. */
export const CALENDAR_RANGE_BAND = "bg-primary/10 dark:bg-primary/[0.14]";

/** Day corners, the same squircle as dropdown and select rows. */
export const CALENDAR_DAY_RADIUS = "rounded-[0.625rem] [corner-shape:squircle]";

export const CALENDAR_SWEEP_KEYFRAMES: Keyframe[] = [
  { maskPosition: "-80% 0" },
  { maskPosition: "180% 0" },
];

export const CALENDAR_SWEEP_MS = 700;

/** How far a new month slides in from, and how long it takes. */
export const CALENDAR_SLIDE_PX = 12;
export const CALENDAR_SLIDE_MS = 240;

/** Shared by day, month and year cells. */
export const CALENDAR_CELL =
  "relative isolate flex cursor-pointer items-center justify-center text-sm tabular-nums outline-none select-none transition-[color,background-color,scale] duration-150 focus-visible:ring-[0.1875rem] focus-visible:ring-primary/40 focus-visible:outline-solid focus-visible:outline-1 focus-visible:-outline-offset-1 focus-visible:outline-foreground/30 active:scale-[0.94] disabled:cursor-not-allowed disabled:active:scale-100 motion-reduce:transition-none";

export const CALENDAR_CELL_IDLE =
  "text-foreground hover:bg-foreground/[0.05] dark:hover:bg-foreground/[0.07]";

export const CALENDAR_CELL_DISABLED =
  "text-muted-foreground/40 hover:bg-transparent dark:hover:bg-transparent";

/** Years on one page of the year picker, in a 3 × 4 grid like the months. */
export const CALENDAR_YEARS_PER_PAGE = 12;

export const CALENDAR_PICKER_LABELS = {
  previousYear: "Previous year",
  nextYear: "Next year",
  previousYears: "Previous years",
  nextYears: "Next years",
} as const;

/**
 * Months sit side by side from 40rem and stack below. Override `months` in
 * `classNames` when something sits beside the calendar.
 */
export const CALENDAR_MONTHS_CLASS_NAME =
  "relative flex flex-col gap-5 sm:flex-row";
