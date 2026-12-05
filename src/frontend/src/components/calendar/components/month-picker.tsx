"use client";

import { cn } from "cn";
import { ChevronLeftIcon, ChevronRightIcon } from "lucide-react";
import { useMemo, useState } from "react";

import { Button } from "../../button/components/button";
import { isMonthOutside, isYearOutside, utcMonth } from "../lib/calendar";
import { CalendarPickerGrid } from "./calendar-picker";

const MONTHS = Array.from({ length: 12 }, (_, month) => month);
const NAV_BUTTON = "size-7 text-muted-foreground hover:text-foreground [&_svg]:size-4";

const DEFAULT_LABELS = {
  grid: "Pick a month",
  previousYear: "Previous year",
  nextYear: "Next year",
};

interface MonthPickerProps {
  /** Any day in the picked month. */
  selected?: Date;
  /** Called with the first day of the picked month. */
  onSelect: (month: Date) => void;
  startMonth?: Date;
  endMonth?: Date;
  /** BCP 47 code for the month names, e.g. "de-DE". */
  locale?: string;
  labels?: Partial<typeof DEFAULT_LABELS>;
  className?: string;
}

/**
 * The Calendar's month picker on its own: a year with arrows above the
 * 3 × 4 grid of months, in the same cells as the Calendar.
 */
export function MonthPicker({
  selected,
  onSelect,
  startMonth,
  endMonth,
  locale = "en-US",
  labels,
  className,
}: MonthPickerProps) {
  const text = { ...DEFAULT_LABELS, ...labels };
  const today = new Date();
  const [year, setYear] = useState(() => (selected ?? today).getFullYear());
  const { short, long } = useMemo(
    () => ({
      short: new Intl.DateTimeFormat(locale, { month: "short", timeZone: "UTC" }),
      long: new Intl.DateTimeFormat(locale, { month: "long", year: "numeric", timeZone: "UTC" }),
    }),
    [locale],
  );

  return (
    <div className={cn("w-fit p-3", className)} data-slot="month-picker">
      <div className="flex h-7 items-center justify-between">
        <Button
          aria-label={text.previousYear}
          className={NAV_BUTTON}
          disabled={isYearOutside(year - 1, startMonth, undefined)}
          onClick={() => setYear(year - 1)}
          size="icon-sm"
          type="button"
          variant="outline"
        >
          <ChevronLeftIcon />
        </Button>
        <span aria-live="polite" className="text-sm font-medium tabular-nums select-none">
          {year}
        </span>
        <Button
          aria-label={text.nextYear}
          className={NAV_BUTTON}
          disabled={isYearOutside(year + 1, undefined, endMonth)}
          onClick={() => setYear(year + 1)}
          size="icon-sm"
          type="button"
          variant="outline"
        >
          <ChevronRightIcon />
        </Button>
      </div>
      <CalendarPickerGrid
        className="relative inset-auto mt-3 h-48 w-64"
        items={MONTHS.map((month) => {
          const date = utcMonth(year, month);
          return {
            ariaLabel: long.format(date),
            disabled: isMonthOutside(year, month, startMonth, endMonth),
            label: short.format(date),
            today: today.getFullYear() === year && today.getMonth() === month,
            value: String(month),
          };
        })}
        label={text.grid}
        onPick={(month) => onSelect(new Date(year, Number(month), 1))}
        value={selected?.getFullYear() === year ? String(selected.getMonth()) : ""}
      />
    </div>
  );
}
