import type { RefObject } from "react";
import type {
  CalendarMonth,
  DateRange,
  ChevronProps,
  DayProps,
  DayButtonProps,
  DayPickerProps,
  MonthCaptionProps,
  MonthProps,
  NavProps,
  RootProps,
} from "react-day-picker";

export type CalendarCaptionLayout =
  | "label"
  | "dropdown"
  | "dropdown-months"
  | "dropdown-years";

/** What the grid shows: the days of a month, or a picker for one. */
export type CalendarView = "days" | "months" | "years";

// DayPickerProps is a union over `mode`, so the omit has to distribute over
// it, or picking a mode stops narrowing `selected` and `onSelect`.
type WithoutCaptionLayout<Props> = Props extends unknown
  ? Omit<Props, "captionLayout">
  : never;

export type CalendarProps = WithoutCaptionLayout<DayPickerProps> & {
  /**
   * `"dropdown"` turns the caption into a button that swaps the days for a
   * month picker, then a year picker. `"dropdown-months"` and
   * `"dropdown-years"` offer only one of them.
   */
  captionLayout?: CalendarCaptionLayout;
  /** Names of the arrows while the month or year picker is open. */
  pickerLabels?: Partial<CalendarPickerLabels>;
  /**
   * In range mode, once the first end is picked, the band follows the pointer
   * or focus to show the range the next click would pick. Turns on
   * `resetOnSelect` unless it is set.
   */
  rangePreview?: boolean;
};

export interface CalendarPickerLabels {
  previousYear: string;
  nextYear: string;
  previousYears: string;
  nextYears: string;
}

export interface CalendarPickerState {
  views: CalendarView[];
  view: CalendarView;
  /** The year the month picker shows, or one on the year picker's page. */
  year: number;
  setView: (view: CalendarView) => void;
  setYear: (year: number) => void;
}

export interface CalendarPickerContextValue extends CalendarPickerState {
  labels: CalendarPickerLabels;
  /** The caption button, which gets focus back when the picker closes. */
  captionRef: RefObject<HTMLButtonElement | null>;
}

/** How a day cell looks, worked out from DayPicker's modifiers. */
export interface CalendarDayState {
  /** A neighbouring month's day that its own month also shows. */
  repeat: boolean;
  outside: boolean;
  selected: boolean;
  /** Inside a range, between its two ends. */
  inRange: boolean;
  /** Picked on its own, or an end of a range. */
  filled: boolean;
  today: boolean;
  disabled: boolean;
}

export interface CalendarPreviewRange {
  from: Date;
  to: Date;
  /** The day under the pointer or focus, where the range would end. */
  end: Date;
}

export interface CalendarPreviewContextValue {
  /** The range a click on the hovered or focused day would pick. */
  range: CalendarPreviewRange | undefined;
  setDay: (day: Date | undefined) => void;
}

export type CalendarSelectedRange = DateRange | undefined;

export interface CalendarCellLayersProps {
  today: boolean;
  filled: boolean;
}

export interface CalendarPickerItem {
  value: string;
  label: string;
  /** Read out instead of `label`, e.g. the full month name. */
  ariaLabel?: string;
  today: boolean;
  disabled: boolean;
}

export interface CalendarPickerGridProps {
  /** Overrides the grid's placement, e.g. to show it outside a calendar. */
  className?: string;
  /** Names the group for screen readers. */
  label: string;
  items: CalendarPickerItem[];
  /** The item on show, or `""` when it's on another page. */
  value: string;
  onPick: (value: string) => void;
}

export type CalendarDayButtonProps = DayButtonProps;

export type CalendarDayProps = DayProps;

export type CalendarDisplayedMonth = CalendarMonth;

export type CalendarMonthProps = MonthProps;

export type CalendarMonthCaptionProps = MonthCaptionProps;

export type CalendarNavProps = NavProps;

export type CalendarRootProps = RootProps;

export type CalendarChevronProps = ChevronProps;
