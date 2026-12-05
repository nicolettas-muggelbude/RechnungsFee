import { createContext, use } from "react";

import type { CalendarPickerContextValue } from "../types/calendar";

export const CalendarPickerContext =
  createContext<CalendarPickerContextValue | null>(null);

export function useCalendarPicker() {
  const picker = use(CalendarPickerContext);
  if (!picker) {
    throw new Error("Calendar parts must be used inside <Calendar>.");
  }
  return picker;
}
