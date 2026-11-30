import type { CalendarDay, Modifiers } from "react-day-picker";

import { CALENDAR_YEARS_PER_PAGE } from "../constants/calendar";
import type {
  CalendarCaptionLayout,
  CalendarDayState,
  CalendarDisplayedMonth,
  CalendarView,
} from "../types/calendar";

export const prefersReducedMotion = () =>
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** First year on the page of the year picker that holds `year`. */
export const yearPageStart = (year: number) =>
  Math.floor(year / CALENDAR_YEARS_PER_PAGE) * CALENDAR_YEARS_PER_PAGE;

const monthIndex = (date: Date) => date.getFullYear() * 12 + date.getMonth();

/** Whether a month falls outside `startMonth`/`endMonth`. */
export function isMonthOutside(
  year: number,
  month: number,
  start: Date | undefined,
  end: Date | undefined
) {
  const index = year * 12 + month;
  return (
    (start !== undefined && index < monthIndex(start)) ||
    (end !== undefined && index > monthIndex(end))
  );
}

/** Whether a whole year falls outside `startMonth`/`endMonth`. */
export function isYearOutside(
  year: number,
  start: Date | undefined,
  end: Date | undefined
) {
  return (
    (start !== undefined && year < start.getFullYear()) ||
    (end !== undefined && year > end.getFullYear())
  );
}

/** The views the caption steps through, from the days up. */
export function getCalendarViews(
  captionLayout: CalendarCaptionLayout | undefined
): CalendarView[] {
  switch (captionLayout) {
    case "dropdown":
      return ["days", "months", "years"];
    case "dropdown-months":
      return ["days", "months"];
    case "dropdown-years":
      return ["days", "years"];
    default:
      return ["days"];
  }
}

/**
 * Whether a neighbouring month's day is also shown in its own month, as with
 * two months side by side. Only then does it stay out of a selection; on a
 * single month it is the only place that day appears.
 */
export function isRepeatedDay(
  day: CalendarDay,
  months: readonly CalendarDisplayedMonth[]
) {
  return (
    day.outside &&
    months.some(
      (month) =>
        month.date.getFullYear() === day.date.getFullYear() &&
        month.date.getMonth() === day.date.getMonth()
    )
  );
}

export function getDayState(
  modifiers: Modifiers,
  repeat: boolean
): CalendarDayState {
  const selected = Boolean(modifiers.selected) && !repeat;
  const inRange = selected && Boolean(modifiers.range_middle);
  return {
    repeat,
    outside: Boolean(modifiers.outside),
    selected,
    inRange,
    filled: selected && !inRange,
    today: Boolean(modifiers.today),
    disabled: Boolean(modifiers.disabled),
  };
}

/** Formats months in UTC, so the server and the browser agree on the name. */
export const utcMonth = (year: number, month: number) =>
  new Date(Date.UTC(year, month, 15));
