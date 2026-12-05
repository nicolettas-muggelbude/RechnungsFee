import { type RefObject, useEffect, useRef } from "react";

import {
  CALENDAR_SWEEP_KEYFRAMES,
  CALENDAR_SWEEP_MS,
} from "../constants/calendar";
import { prefersReducedMotion } from "../lib/calendar";

/**
 * Runs a band of light through a day's fill when the day gets picked. It
 * plays when `filled` turns true, not on mount, so paging to a month with a
 * picked day stays still.
 */
export function useCalendarSweep(
  ref: RefObject<HTMLElement | null>,
  filled: boolean
) {
  const wasFilled = useRef(filled);

  useEffect(() => {
    const turnedOn = filled && !wasFilled.current;
    wasFilled.current = filled;
    const element = ref.current;
    if (!(turnedOn && element?.animate) || prefersReducedMotion()) {
      return;
    }
    const animation = element.animate(CALENDAR_SWEEP_KEYFRAMES, {
      delay: 120,
      duration: CALENDAR_SWEEP_MS,
      easing: "ease-out",
    });
    return () => animation.cancel();
  }, [filled, ref]);
}
