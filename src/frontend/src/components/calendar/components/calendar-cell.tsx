"use client";

import { cn } from "cn";
import { useRef } from "react";

import {
  CALENDAR_DAY_RADIUS,
  CALENDAR_EASE,
  CALENDAR_FILL,
  CALENDAR_TODAY,
} from "../constants/calendar";
import { useCalendarSweep } from "../hooks/use-calendar-sweep";
import type { CalendarCellLayersProps } from "../types/calendar";

/**
 * The layers under a day, month or year: the raised chip for today and the
 * primary fill for the picked one, with a band of light as the fill lands.
 */
export function CalendarCellLayers({ today, filled }: CalendarCellLayersProps) {
  const sweepRef = useRef<HTMLSpanElement>(null);
  useCalendarSweep(sweepRef, filled);

  return (
    <>
      <span
        aria-hidden="true"
        className={cn(
          "absolute inset-0 -z-10 transition-opacity duration-200",
          CALENDAR_DAY_RADIUS,
          CALENDAR_TODAY,
          today && !filled ? "opacity-100" : "opacity-0"
        )}
      />
      <span
        aria-hidden="true"
        className={cn(
          "absolute inset-0 -z-10 overflow-hidden transition-[opacity,scale] duration-300 motion-reduce:transition-none",
          CALENDAR_DAY_RADIUS,
          CALENDAR_FILL,
          CALENDAR_EASE,
          filled ? "scale-100 opacity-100" : "scale-75 opacity-0"
        )}
        data-slot="calendar-cell-fill"
      >
        <span
          className="absolute inset-0 bg-white/50 [mask-image:linear-gradient(90deg,transparent,#000_50%,transparent)] [mask-size:40%_100%] [mask-position:-80%_0] [mask-repeat:no-repeat] motion-reduce:hidden"
          ref={sweepRef}
        />
      </span>
    </>
  );
}
