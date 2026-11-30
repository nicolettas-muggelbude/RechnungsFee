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
  type KeyboardEvent,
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
import { getCalendarViews, getDayState, isRepeatedDay } from "../lib/calendar";
import type {
  CalendarChevronProps,
  CalendarDayButtonProps,
  CalendarDayProps,
  CalendarDayState,
  CalendarMonthProps,
  CalendarProps,
  CalendarRootProps,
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
const RANGE_BAND = cn(
  CALENDAR_RANGE_BAND,
  NOT_OUTSIDE,
  "[corner-shape:squircle] first:rounded-s-[0.625rem] last:rounded-e-[0.625rem] [:not([data-selected]:not([data-repeat],[data-hidden]))+&]:rounded-s-[0.625rem] [&:not(:has(+[data-selected]:not([data-repeat],[data-hidden])))]:rounded-e-[0.625rem]"
);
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

  return (
    <CalendarPickerContext value={picker}>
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
          day: "relative aspect-square min-w-(--cell-size) flex-1 p-0 text-center",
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
        {...props}
      />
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
  ...props
}: CalendarRootProps) {
  const { view, setView, captionRef } = useCalendarPicker();

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    onKeyDown?.(event);
    if (event.key === "Escape" && view !== "days") {
      event.stopPropagation();
      setView("days");
      captionRef.current?.focus();
    }
  };

  return (
    <div
      className={className}
      data-slot="calendar"
      onKeyDown={handleKeyDown}
      ref={rootRef}
      {...props}
    />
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

/** The day cell. It marks repeated days so the range band can skip them. */
// `modifiers` wird nur herausgezogen, damit es nicht als Attribut im <td> landet
// eslint-disable-next-line @typescript-eslint/no-unused-vars
function CalendarDay({ day, modifiers: _modifiers, ...props }: CalendarDayProps) {
  const { months } = useDayPicker();
  return (
    <td
      data-repeat={isRepeatedDay(day, months) ? "" : undefined}
      {...(props as ComponentProps<"td">)}
    />
  );
}

function dayClassName(state: CalendarDayState) {
  let tone: string = CALENDAR_CELL_IDLE;
  if (state.filled) {
    tone = "font-medium text-white";
  } else if (state.inRange) {
    tone =
      "text-violet-950 hover:bg-violet-500/10 dark:text-violet-100 dark:hover:bg-violet-400/15";
  }
  return cn(
    CALENDAR_CELL,
    CALENDAR_DAY_RADIUS,
    CALENDAR_EASE,
    "size-full",
    tone,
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
  ...props
}: CalendarDayButtonProps) {
  const ref = useRef<HTMLButtonElement>(null);
  const { months } = useDayPicker();
  const state = getDayState(modifiers, isRepeatedDay(day, months));

  // DayPicker moves focus between days by flagging the one to focus.
  useEffect(() => {
    if (modifiers.focused) {
      ref.current?.focus();
    }
  }, [modifiers.focused]);

  return (
    <ButtonPrimitive
      className={cn(dayClassName(state), className)}
      data-filled={state.filled ? "" : undefined}
      data-range-middle={state.inRange ? "" : undefined}
      data-slot="calendar-day"
      data-today={state.today ? "" : undefined}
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
