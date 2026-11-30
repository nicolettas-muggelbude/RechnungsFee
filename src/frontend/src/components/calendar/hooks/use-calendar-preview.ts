import { createContext, use } from "react";

import type { CalendarPreviewContextValue } from "../types/calendar";

export const CalendarPreviewContext =
  createContext<CalendarPreviewContextValue>({
    range: undefined,
    setDay: () => undefined,
  });

/** Set by the `rangePreview` prop. */
export const CalendarRangePreviewEnabledContext = createContext(false);

export const useCalendarPreview = () => use(CalendarPreviewContext);
