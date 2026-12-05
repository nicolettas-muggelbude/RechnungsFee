"use client";

import { cn } from "cn";
import type { ComponentProps } from "react";
import { useKlassisch } from "@/hooks/useAnsicht";

import {
  TableBody,
  TableCaption as ShadcnTableCaption,
  TableCell as ShadcnTableCell,
  TableFooter as ShadcnTableFooter,
  TableHead as ShadcnTableHead,
  TableHeader as ShadcnTableHeader,
  TableRow as ShadcnTableRow,
} from "@/components/ui/table";

const TABLE_CARD_CELLS_CLASS = [
  "[&>tbody>tr>td]:bg-table-card [&>tbody>tr>td]:border-table-row-border [&>tbody>tr>td]:border-b [&>tbody>tr>td]:transition-colors",
  "[&>tbody>tr:hover>td]:bg-muted",
  "[&>tbody>tr:first-child>td]:border-t-table-card-border [&>tbody>tr:first-child>td]:border-t",
  "[&>tbody>tr:last-child>td]:border-b-table-card-border",
  "[&>tbody>tr>td:first-child]:border-l-table-card-border [&>tbody>tr>td:first-child]:border-l",
  "[&>tbody>tr>td:last-child]:border-r-table-card-border [&>tbody>tr>td:last-child]:border-r",
  "[&>tbody>tr:first-child>td:first-child]:rounded-tl-[14px] [&>tbody>tr:first-child>td:last-child]:rounded-tr-[14px]",
  "[&>tbody>tr:last-child>td:first-child]:rounded-bl-[14px] [&>tbody>tr:last-child>td:last-child]:rounded-br-[14px]",
].join(" ");

/** Design „Klassisch“: Zeilen mit Trennlinie, grauer Kopf, keine eingesetzte Kartenfläche. */
const KLASSISCH_ZELLEN_CLASS = [
  "[&>thead>tr]:bg-slate-50 dark:[&>thead>tr]:bg-slate-700/50",
  "[&>thead>tr>th]:border-b [&>thead>tr>th]:border-slate-200 dark:[&>thead>tr>th]:border-slate-700",
  "[&>tbody>tr>td]:border-b [&>tbody>tr>td]:border-slate-100 dark:[&>tbody>tr>td]:border-slate-700 [&>tbody>tr>td]:transition-colors",
  "[&>tbody>tr:last-child>td]:border-b-0",
  "[&>tbody>tr:hover>td]:bg-slate-50 dark:[&>tbody>tr:hover>td]:bg-slate-700/30",
  "[&>tfoot>tr>td]:border-t [&>tfoot>tr>td]:border-slate-200 [&>tfoot>tr>td]:bg-slate-50 dark:[&>tfoot>tr>td]:border-slate-700 dark:[&>tfoot>tr>td]:bg-slate-700/50",
].join(" ");

function Table({ className, ...props }: ComponentProps<"table">) {
  const klassisch = useKlassisch();
  if (klassisch) {
    return (
      <div className="relative w-full min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
        <div className="relative w-full overflow-x-auto" data-slot="table-container">
          <table
            className={cn(
              "w-full caption-bottom border-separate border-spacing-0 text-sm tabular-nums",
              KLASSISCH_ZELLEN_CLASS,
              className,
            )}
            data-slot="table"
            {...props}
          />
        </div>
      </div>
    );
  }
  return (
    <div className="border-table-shell-border bg-table-shell relative w-full min-w-0 rounded-2xl border p-0.5">
      <div className="relative w-full overflow-x-auto rounded-[14px]" data-slot="table-container">
        <table
          className={cn(
            "w-full caption-bottom border-separate border-spacing-0 text-sm tabular-nums",
            TABLE_CARD_CELLS_CLASS,
            className,
          )}
          data-slot="table"
          {...props}
        />
      </div>
    </div>
  );
}

function TableHeader({ className, ...props }: ComponentProps<typeof ShadcnTableHeader>) {
  return <ShadcnTableHeader className={cn("[&_tr]:border-b-0", className)} {...props} />;
}

function TableFooter({ className, ...props }: ComponentProps<typeof ShadcnTableFooter>) {
  return (
    <ShadcnTableFooter
      className={cn("text-muted-foreground border-t-0 bg-transparent", className)}
      {...props}
    />
  );
}

function TableRow({ className, ...props }: ComponentProps<typeof ShadcnTableRow>) {
  return (
    <ShadcnTableRow
      className={cn(
        "group/row border-b-0 hover:bg-transparent has-aria-expanded:bg-transparent data-[state=selected]:bg-transparent",
        className,
      )}
      {...props}
    />
  );
}

function TableHead({ className, ...props }: ComponentProps<typeof ShadcnTableHead>) {
  const klassisch = useKlassisch();
  return (
    <ShadcnTableHead
      className={cn(
        "text-muted-foreground px-4",
        klassisch && "h-auto py-2 text-xs font-semibold tracking-wider text-slate-500 uppercase dark:text-slate-400",
        className,
      )}
      {...props}
    />
  );
}

function TableCell({ className, ...props }: ComponentProps<typeof ShadcnTableCell>) {
  const klassisch = useKlassisch();
  return (
    <ShadcnTableCell
      className={cn("text-foreground h-12 px-4 py-0", klassisch && "h-11 text-slate-700 dark:text-slate-300", className)}
      {...props}
    />
  );
}

function TableCaption({ className, ...props }: ComponentProps<typeof ShadcnTableCaption>) {
  return <ShadcnTableCaption className={cn("mt-0 px-4 py-2.5", className)} {...props} />;
}

export { Table, TableBody, TableCaption, TableCell, TableFooter, TableHead, TableHeader, TableRow };
