"use client";

import { Button as ButtonPrimitive } from "@base-ui/react/button";
import { cn } from "cn";
import {
  ChevronDownIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  ChevronUpIcon,
} from "lucide-react";
import {
  type ComponentProps,
  type FocusEvent,
  type KeyboardEvent,
  type MouseEvent,
  type PointerEvent,
  use,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { DayPicker, useDayPicker } from "react-day-picker";

import {
  CALENDAR_CELL,
  CALENDAR_CELL_DISABLED,
  CALENDAR_CELL_IDLE,
  CALENDAR_DAY_RADIUS,
  CALENDAR_EASE,
  CALENDAR_MONTHS_CLASS_NAME,
  CALENDAR_PICKER_LABELS,
  CALENDAR_RANGE_BAND,
} from "../constants/calendar";
import { useCalendarHydrated } from "../hooks/use-calendar-hydrated";
import { useCalendarMonthSlide } from "../hooks/use-calendar-month-slide";
import {
  CalendarPickerContext,
  useCalendarPicker,
} from "../hooks/use-calendar-picker";
import {
  CalendarPreviewContext,
  CalendarRangePreviewEnabledContext,
  useCalendarPreview,
} from "../hooks/use-calendar-preview";
import {
  getCalendarViews,
  getDayState,
  getRangePreview,
  isInRange,
  isRepeatedDay,
  isSameDay,
} from "../lib/calendar";
import type {
  CalendarChevronProps,
  CalendarDayButtonProps,
  CalendarDayProps,
  CalendarDayState,
  CalendarMonthProps,
  CalendarProps,
  CalendarRootProps,
  CalendarSelectedRange,
  CalendarView,
} from "../types/calendar";
import { CalendarCellLayers } from "./calendar-cell";
import {
  CalendarCaption,
  CalendarNav,
  CalendarPickerPanel,
} from "./calendar-picker";

// A neighbouring month's day that its own month also shows stays out of a
// range: no band, no fill. On a single month it is the only copy, so it keeps
// both.
const NOT_OUTSIDE = "data-repeat:bg-transparent";
// The band rounds off wherever the next cell isn't part of it: at the ends of
// the range and of a week, next to a week number, and next to a repeated or
// hidden day. The ends need it too, or the band's square corners show behind
// the fill when a range starts on the last day of a week or ends on the first.
const BAND_SHAPE =
  "[corner-shape:squircle] first:rounded-s-[0.625rem] last:rounded-e-[0.625rem] [:not(:is([data-selected],[data-preview]):not([data-repeat],[data-hidden]))+&]:rounded-s-[0.625rem] [&:not(:has(+:is([data-selected],[data-preview]):not([data-repeat],[data-hidden])))]:rounded-e-[0.625rem]";
const RANGE_BAND = cn(CALENDAR_RANGE_BAND, NOT_OUTSIDE, BAND_SHAPE);
// While the first end of a range is set, the band follows the pointer or
// focus to show what the next click would pick.
const PREVIEW_BAND = cn(
  "data-preview:bg-primary/10 dark:data-preview:bg-primary/[0.14]",
  BAND_SHAPE
);
const NO_PREVIEW = () => undefined;
const CHEVRONS = {
  down: ChevronDownIcon,
  left: ChevronLeftIcon,
  right: ChevronRightIcon,
  up: ChevronUpIcon,
};
// The arrows are Notra outline Buttons (see CalendarNav); this only sizes them.
const NAV_BUTTON =
  "size-7 text-muted-foreground hover:text-foreground [&_svg]:size-4";

function Calendar({
  className,
  classNames,
  components,
  captionLayout,
  pickerLabels,
  rangePreview = false,
  showOutsideDays = true,
  ...props
}: CalendarProps) {
  const views = useMemo(() => getCalendarViews(captionLayout), [captionLayout]);
  const [view, setView] = useState<CalendarView>("days");
  const [year, setYear] = useState(() => new Date().getFullYear());
  const captionRef = useRef<HTMLButtonElement>(null);
  const hydrated = useCalendarHydrated();
  const picker = useMemo(
    () => ({
      captionRef,
      labels: { ...CALENDAR_PICKER_LABELS, ...pickerLabels },
      setView,
      setYear,
      view,
      views,
      year,
    }),
    [pickerLabels, view, views, year]
  );

  // The preview only shows while one end is set, so a click on a finished
  // range starts a new one unless `resetOnSelect` says otherwise.
  const dayPickerProps =
    rangePreview && props.mode === "range"
      ? { ...props, resetOnSelect: props.resetOnSelect ?? true }
      : props;

  return (
    <CalendarPickerContext value={picker}>
      <CalendarRangePreviewEnabledContext value={rangePreview}>
      <DayPicker
        className={cn(
          "group/calendar w-fit p-3 [--cell-size:--spacing(9)] sm:[--cell-size:--spacing(8)]",
          className
        )}
        classNames={{
          months: CALENDAR_MONTHS_CLASS_NAME,
          month: "relative flex w-full flex-col gap-3",
          // The nav row sits over the caption, so it lets clicks through to
          // the caption button between its own buttons.
          nav: "pointer-events-none absolute inset-x-0 top-0 z-10 flex items-center justify-between *:pointer-events-auto",
          button_previous: NAV_BUTTON,
          button_next: NAV_BUTTON,
          month_caption:
            "flex h-7 items-center justify-center px-9 text-sm font-medium",
          caption_label: "select-none",
          // Kept in place under a picker, so the calendar doesn't resize.
          month_grid: "w-full border-collapse [[data-picker]_&]:invisible",
          weekdays: "flex",
          weekday:
            "text-muted-foreground min-w-(--cell-size) flex-1 pb-1 text-xs font-normal select-none",
          week: "mt-1 flex w-full",
          week_number_header: "min-w-(--cell-size) select-none",
          week_number:
            "text-muted-foreground/70 min-w-(--cell-size) text-xs tabular-nums select-none",
          day: cn(
            "relative aspect-square min-w-(--cell-size) flex-1 p-0 text-center",
            PREVIEW_BAND
          ),
          range_start: RANGE_BAND,
          range_middle: RANGE_BAND,
          range_end: RANGE_BAND,
          hidden: "invisible",
          footer: "text-muted-foreground pt-3 text-sm",
          ...classNames,
        }}
        components={{
          Root: CalendarRoot,
          Chevron: CalendarChevron,
          Day: CalendarDay,
          DayButton: CalendarDayButton,
          Month: CalendarMonth,
          MonthCaption: CalendarCaption,
          Nav: CalendarNav,
          Weeks: CalendarWeeks,
          WeekNumber: ({ children, ...weekProps }) => (
            <td {...weekProps}>
              <div className="flex size-(--cell-size) items-center justify-center">
                {children}
              </div>
            </td>
          ),
          ...components,
        }}
        // Rebuilds the server-rendered grid with the browser's dates.
        key={hydrated ? "client" : "server"}
        showOutsideDays={showOutsideDays}
        {...dayPickerProps}
      />
      </CalendarRangePreviewEnabledContext>
    </CalendarPickerContext>
  );
}

/**
 * Escape closes an open month or year picker from anywhere in the calendar,
 * the arrows and caption included. When no picker is open it bubbles on, so
 * a popover around the calendar still closes.
 */
function CalendarRoot({
  className,
  rootRef,
  onKeyDown,
  onBlur,
  onFocus,
  onPointerLeave,
  onPointerOver,
  ...props
}: CalendarRootProps) {
  const { view, setView, captionRef } = useCalendarPicker();
  const { selected, dayPickerProps } = useDayPicker();
  const [previewDay, setPreviewDay] = useState<Date>();
  const previewing =
    use(CalendarRangePreviewEnabledContext) && dayPickerProps.mode === "range";
  const resetOnSelect =
    dayPickerProps.mode === "range" && Boolean(dayPickerProps.resetOnSelect);
  const preview = useMemo(
    () => ({
      range: previewing
        ? getRangePreview(
            selected as CalendarSelectedRange,
            previewDay,
            resetOnSelect
          )
        : undefined,
      setDay: previewing ? setPreviewDay : NO_PREVIEW,
    }),
    [previewing, selected, previewDay, resetOnSelect]
  );

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    onKeyDown?.(event);
    if (event.key === "Escape" && view !== "days") {
      event.stopPropagation();
      setView("days");
      captionRef.current?.focus();
    }
  };

  // The caption, the arrows and the weekday row end the preview; the gaps
  // between the weeks of a month don't.
  const clearOutsideDays = (target: EventTarget) => {
    if (
      target instanceof Element &&
      !target.closest("[data-slot=calendar-weeks]")
    ) {
      setPreviewDay(undefined);
    }
  };

  const handleFocus = (event: FocusEvent<HTMLDivElement>) => {
    onFocus?.(event);
    clearOutsideDays(event.target);
  };

  const handlePointerOver = (event: PointerEvent<HTMLDivElement>) => {
    onPointerOver?.(event);
    clearOutsideDays(event.target);
  };

  const handleBlur = (event: FocusEvent<HTMLDivElement>) => {
    onBlur?.(event);
    if (!event.currentTarget.contains(event.relatedTarget)) {
      setPreviewDay(undefined);
    }
  };

  const handlePointerLeave = (event: PointerEvent<HTMLDivElement>) => {
    onPointerLeave?.(event);
    setPreviewDay(undefined);
  };

  return (
    <CalendarPreviewContext value={preview}>
      <div
        className={className}
        data-slot="calendar"
        onBlur={handleBlur}
        onFocus={handleFocus}
        onKeyDown={handleKeyDown}
        onPointerLeave={handlePointerLeave}
        onPointerOver={handlePointerOver}
        ref={rootRef}
        {...props}
      />
    </CalendarPreviewContext>
  );
}

function CalendarChevron({
  className,
  orientation = "down",
}: CalendarChevronProps) {
  const Icon = CHEVRONS[orientation];
  return <Icon className={cn("size-4 rtl:rotate-180", className)} />;
}

function CalendarMonth({
  calendarMonth,
  displayIndex,
  children,
  ...props
}: CalendarMonthProps) {
  const ref = useRef<HTMLDivElement>(null);
  const { view } = useCalendarPicker();
  const showPicker = displayIndex === 0 && view !== "days";
  useCalendarMonthSlide(ref, calendarMonth.date.getTime());

  return (
    <div
      data-picker={showPicker ? "" : undefined}
      data-slot="calendar-month"
      ref={ref}
      {...props}
    >
      {children}
      {showPicker ? <CalendarPickerPanel /> : null}
    </div>
  );
}

function CalendarWeeks(props: ComponentProps<"tbody">) {
  return <tbody data-slot="calendar-weeks" {...props} />;
}

/**
 * The day cell. It marks repeated days so the range band can skip them, and
 * the days a click would add to the range.
 */
function CalendarDay({ day, modifiers, ...props }: CalendarDayProps) {
  const { months } = useDayPicker();
  const { range } = useCalendarPreview();
  const repeat = isRepeatedDay(day, months);
  const inPreview =
    range !== undefined &&
    !repeat &&
    !modifiers.hidden &&
    isInRange(day.date, range);
  return (
    <td
      data-preview={inPreview ? "" : undefined}
      data-repeat={repeat ? "" : undefined}
      {...(props as ComponentProps<"td">)}
    />
  );
}

function dayClassName(
  state: CalendarDayState,
  preview: "middle" | "end" | null
) {
  let tone: string = CALENDAR_CELL_IDLE;
  if (state.filled) {
    tone = "font-medium text-primary-foreground";
  } else if (state.inRange || preview) {
    tone = "text-foreground hover:bg-primary/10 dark:hover:bg-primary/15";
  }
  return cn(
    CALENDAR_CELL,
    CALENDAR_DAY_RADIUS,
    CALENDAR_EASE,
    "size-full",
    tone,
    preview === "end" &&
      "ring-1 ring-primary/45 ring-inset",
    state.outside && !state.selected && "text-muted-foreground/60",
    state.disabled && CALENDAR_CELL_DISABLED,
    state.today && !state.selected && "font-medium"
  );
}

function CalendarDayButton({
  className,
  day,
  modifiers,
  children,
  onFocus,
  onMouseEnter,
  ...props
}: CalendarDayButtonProps) {
  const ref = useRef<HTMLButtonElement>(null);
  const { months } = useDayPicker();
  const { range, setDay } = useCalendarPreview();
  const repeat = isRepeatedDay(day, months);
  const state = getDayState(modifiers, repeat);
  let preview: "middle" | "end" | null = null;
  if (range && !repeat && !state.selected && isInRange(day.date, range)) {
    preview = isSameDay(day.date, range.end) ? "end" : "middle";
  }
  const showPreview = () => setDay(modifiers.disabled ? undefined : day.date);

  // DayPicker moves focus between days by flagging the one to focus.
  useEffect(() => {
    if (modifiers.focused) {
      ref.current?.focus();
    }
  }, [modifiers.focused]);

  return (
    <ButtonPrimitive
      className={cn(dayClassName(state, preview), className)}
      data-filled={state.filled ? "" : undefined}
      data-range-middle={state.inRange ? "" : undefined}
      data-slot="calendar-day"
      data-today={state.today ? "" : undefined}
      onFocus={(event: FocusEvent<HTMLButtonElement>) => {
        onFocus?.(event);
        showPreview();
      }}
      onMouseEnter={(event: MouseEvent<HTMLButtonElement>) => {
        onMouseEnter?.(event);
        showPreview();
      }}
      ref={ref}
      {...props}
    >
      <CalendarCellLayers
        filled={state.filled}
        today={state.today && !state.selected}
      />
      {children}
    </ButtonPrimitive>
  );
}

export { Calendar, CalendarDayButton };
