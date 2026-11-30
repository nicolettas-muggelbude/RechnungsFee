import { type RefObject, useLayoutEffect, useRef } from "react";

import {
  CALENDAR_SLIDE_MS,
  CALENDAR_SLIDE_PX,
} from "../constants/calendar";
import { prefersReducedMotion } from "../lib/calendar";

/**
 * Slides a month's weeks in from the side they came from when the month
 * changes. The caption and weekday row stay put.
 */
export function useCalendarMonthSlide(
  ref: RefObject<HTMLElement | null>,
  month: number
) {
  const previous = useRef(month);
  const running = useRef<Animation | null>(null);

  useLayoutEffect(() => {
    const from = previous.current;
    previous.current = month;
    const weeks = ref.current?.querySelector<HTMLElement>(
      "[data-slot=calendar-weeks]"
    );
    if (from === month || !weeks?.animate || prefersReducedMotion()) {
      return;
    }
    const rtl = getComputedStyle(weeks).direction === "rtl";
    const offset = month > from === rtl ? -CALENDAR_SLIDE_PX : CALENDAR_SLIDE_PX;
    running.current?.cancel();
    running.current = weeks.animate(
      [
        { opacity: 0, transform: `translateX(${offset}px)` },
        { opacity: 1, transform: "translateX(0)" },
      ],
      { duration: CALENDAR_SLIDE_MS, easing: "cubic-bezier(0.22,1,0.36,1)" }
    );
  }, [month, ref]);
}
