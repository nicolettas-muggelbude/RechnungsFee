"use client";

import { Toggle } from "@base-ui/react/toggle";
import { ToggleGroup } from "@base-ui/react/toggle-group";
import { Button } from "../../button/components/button";
import { cn } from "cn";
import { type KeyboardEvent, useEffect, useMemo, useRef } from "react";
import { useDayPicker } from "react-day-picker";

import {
  CALENDAR_CELL,
  CALENDAR_CELL_DISABLED,
  CALENDAR_CELL_IDLE,
  CALENDAR_DAY_RADIUS,
  CALENDAR_EASE,
  CALENDAR_YEARS_PER_PAGE,
} from "../constants/calendar";
import { useCalendarPicker } from "../hooks/use-calendar-picker";
import { isMonthOutside, isYearOutside, utcMonth, yearPageStart } from "../lib/calendar";
import type {
  CalendarMonthCaptionProps,
  CalendarNavProps,
  CalendarPickerGridProps,
  CalendarView,
} from "../types/calendar";
import { CalendarCellLayers } from "./calendar-cell";

const MONTHS = Array.from({ length: 12 }, (_, month) => month);

function useLocaleCode() {
  const { dayPickerProps } = useDayPicker();
  return dayPickerProps.locale?.code ?? "en-US";
}

/** The level above `view`, or `days` to close the picker from the top. */
function nextView(views: CalendarView[], view: CalendarView): CalendarView {
  return views[views.indexOf(view) + 1] ?? "days";
}

/**
 * The month caption. With a picker, it becomes a button that swaps the days
 * for months, then years. Only the first month gets it.
 */
export function CalendarCaption({
  calendarMonth,
  displayIndex,
  children,
  className,
  ...props
}: CalendarMonthCaptionProps) {
  const { views, view, year, setView, setYear, captionRef } = useCalendarPicker();
  const hasPicker = views.length > 1 && displayIndex === 0;

  if (!hasPicker) {
    return (
      <div className={className} {...props}>
        {children}
      </div>
    );
  }

  const pageStart = yearPageStart(year);
  const isOpen = view !== "days";
  const label =
    view === "months"
      ? String(year)
      : view === "years"
        ? `${pageStart} – ${pageStart + CALENDAR_YEARS_PER_PAGE - 1}`
        : children;

  return (
    <div className={className} {...props}>
      <Button
        type="button"
        aria-expanded={isOpen}
        className="-mx-1 gap-1 px-2 text-sm font-medium tabular-nums"
        onClick={() => {
          const next = nextView(views, view);
          if (view === "days") {
            setYear(calendarMonth.date.getFullYear());
          }
          setView(next);
        }}
        ref={captionRef}
        size="sm"
        variant="ghost"
      >
        {label}
        <svg
          aria-hidden="true"
          className={cn(
            "text-muted-foreground size-3.5 transition-transform duration-200 motion-reduce:transition-none",
            CALENDAR_EASE,
            nextView(views, view) === "days" && isOpen && "rotate-180",
          )}
          fill="none"
          viewBox="0 0 16 16"
        >
          <path
            d="M4.5 6.5 8 10l3.5-3.5"
            stroke="currentColor"
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeWidth={1.75}
          />
        </svg>
      </Button>
    </div>
  );
}

/**
 * The previous and next buttons. In the pickers they step a year, or a page
 * of years, without moving the days until something is picked.
 */
export function CalendarNav({
  onPreviousClick,
  onNextClick,
  previousMonth,
  nextMonth,
  ...props
}: CalendarNavProps) {
  const { view, year, setYear, labels: pickerLabels } = useCalendarPicker();
  const { classNames, components, dayPickerProps, labels } = useDayPicker();
  const { startMonth, endMonth } = dayPickerProps;

  const step = view === "years" ? CALENDAR_YEARS_PER_PAGE : 1;
  const pageStart = view === "years" ? yearPageStart(year) : year;
  const pageEnd = pageStart + step - 1;
  const isPicker = view !== "days";
  const canGoBack = isPicker
    ? !isYearOutside(pageStart - 1, startMonth, undefined)
    : Boolean(previousMonth);
  const canGoForward = isPicker
    ? !isYearOutside(pageEnd + 1, undefined, endMonth)
    : Boolean(nextMonth);
  const pageLabels =
    view === "years"
      ? { previous: pickerLabels.previousYears, next: pickerLabels.nextYears }
      : { previous: pickerLabels.previousYear, next: pickerLabels.nextYear };

  // The buttons stay focusable once they reach a bound, so paging to the
  // first or last month with the keyboard doesn't drop focus.
  return (
    <nav {...props}>
      <Button
        type="button"
        aria-label={isPicker ? pageLabels.previous : labels.labelPrevious(previousMonth)}
        className={classNames.button_previous}
        disabled={!canGoBack}
        onClick={(event) => {
          if (isPicker) {
            setYear(year - step);
          } else {
            onPreviousClick?.(event);
          }
        }}
        size="icon-sm"
        variant="outline"
      >
        <components.Chevron
          className={classNames.chevron}
          disabled={!canGoBack}
          orientation="left"
        />
      </Button>
      <Button
        type="button"
        aria-label={isPicker ? pageLabels.next : labels.labelNext(nextMonth)}
        className={classNames.button_next}
        disabled={!canGoForward}
        onClick={(event) => {
          if (isPicker) {
            setYear(year + step);
          } else {
            onNextClick?.(event);
          }
        }}
        size="icon-sm"
        variant="outline"
      >
        <components.Chevron
          className={classNames.chevron}
          disabled={!canGoForward}
          orientation="right"
        />
      </Button>
    </nav>
  );
}

const GRID_COLUMNS = 3;

/**
 * A 3 × 4 grid of months or years on Base UI's ToggleGroup: one tab stop,
 * arrow keys between the cells, and the one on show marked as pressed.
 * Picking the pressed one again still counts as a pick.
 */
function CalendarPickerGrid({ label, items, value, onPick }: CalendarPickerGridProps) {
  const ref = useRef<HTMLDivElement>(null);

  // Opening a picker moves focus to the month or year on show, or the first
  // one that can be picked. Paging with the arrows leaves focus alone.
  // It waits a frame so ToggleGroup has registered its cells, and its roving
  // focus starts from the focused one.
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      const root = ref.current;
      const target =
        root?.querySelector<HTMLButtonElement>("[data-pressed]:not(:disabled)") ??
        root?.querySelector<HTMLButtonElement>("[data-slot=calendar-picker-cell]:not(:disabled)");
      target?.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(frame);
  }, [label]);

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    // ToggleGroup moves along a row; up and down jump a row in the grid.
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") {
      return;
    }
    const cells = [
      ...(ref.current?.querySelectorAll<HTMLButtonElement>("[data-slot=calendar-picker-cell]") ??
        []),
    ];
    const from = cells.indexOf(event.target as HTMLButtonElement);
    const step = event.key === "ArrowDown" ? GRID_COLUMNS : -GRID_COLUMNS;
    const target = cells[from + step];
    event.preventDefault();
    if (from !== -1 && target && !target.disabled) {
      target.focus();
    }
  };

  return (
    <ToggleGroup
      aria-label={label}
      className="absolute inset-x-0 top-10 bottom-0 grid grid-cols-3 grid-rows-4 gap-1 animate-in fade-in-0 zoom-in-[0.98] duration-200 motion-reduce:animate-none"
      data-slot="calendar-picker"
      onKeyDown={handleKeyDown}
      onValueChange={(next) => onPick(next[0] ?? value)}
      ref={ref}
      value={[value]}
    >
      {items.map((item) => (
        <Toggle
          aria-label={item.ariaLabel}
          className={cn(
            CALENDAR_CELL,
            CALENDAR_DAY_RADIUS,
            CALENDAR_EASE,
            "size-full data-pressed:font-medium data-pressed:text-primary-foreground",
            item.value === value ? null : CALENDAR_CELL_IDLE,
            item.today && "font-medium",
            item.disabled && CALENDAR_CELL_DISABLED,
          )}
          data-slot="calendar-picker-cell"
          disabled={item.disabled}
          key={item.value}
          value={item.value}
        >
          <CalendarCellLayers filled={item.value === value} today={item.today} />
          {item.label}
        </Toggle>
      ))}
    </ToggleGroup>
  );
}

function CalendarMonthPicker() {
  const { views, year, setView, captionRef } = useCalendarPicker();
  const { months, goToMonth, dayPickerProps, labels } = useDayPicker();
  const locale = useLocaleCode();
  const shown = months[0]?.date ?? new Date();
  const today = dayPickerProps.today ?? new Date();
  const { short, long } = useMemo(
    () => ({
      short: new Intl.DateTimeFormat(locale, {
        month: "short",
        timeZone: "UTC",
      }),
      long: new Intl.DateTimeFormat(locale, {
        month: "long",
        timeZone: "UTC",
        year: "numeric",
      }),
    }),
    [locale],
  );

  return (
    <CalendarPickerGrid
      items={MONTHS.map((month) => {
        const date = utcMonth(year, month);
        return {
          ariaLabel: long.format(date),
          disabled: isMonthOutside(year, month, dayPickerProps.startMonth, dayPickerProps.endMonth),
          label: short.format(date),
          today: today.getFullYear() === year && today.getMonth() === month,
          value: String(month),
        };
      })}
      label={labels.labelMonthDropdown()}
      onPick={(month) => {
        goToMonth(new Date(year, Number(month), 1));
        setView(views[0] ?? "days");
        captionRef.current?.focus();
      }}
      value={shown.getFullYear() === year ? String(shown.getMonth()) : ""}
    />
  );
}

function CalendarYearPicker() {
  const { views, year, setView, setYear, captionRef } = useCalendarPicker();
  const { months, goToMonth, dayPickerProps, labels } = useDayPicker();
  const pageStart = yearPageStart(year);
  const shown = months[0]?.date ?? new Date();
  const today = dayPickerProps.today ?? new Date();

  return (
    <CalendarPickerGrid
      items={Array.from({ length: CALENDAR_YEARS_PER_PAGE }, (_, offset) => {
        const pick = pageStart + offset;
        return {
          disabled: isYearOutside(pick, dayPickerProps.startMonth, dayPickerProps.endMonth),
          label: String(pick),
          today: pick === today.getFullYear(),
          value: String(pick),
        };
      })}
      label={labels.labelYearDropdown()}
      onPick={(picked) => {
        const pick = Number(picked);
        setYear(pick);
        if (views.includes("months")) {
          setView("months");
          return;
        }
        goToMonth(new Date(pick, shown.getMonth(), 1));
        setView("days");
        captionRef.current?.focus();
      }}
      value={String(shown.getFullYear())}
    />
  );
}

/**
 * Covers the weeks of the first month with the month or year picker. Escape
 * is handled on the calendar root, so it works from the arrows too.
 */
export function CalendarPickerPanel() {
  const { view } = useCalendarPicker();
  return view === "months" ? <CalendarMonthPicker /> : <CalendarYearPicker />;
}
