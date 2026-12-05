"use client";

import { mergeProps } from "@base-ui/react/merge-props";
import { Toggle as TogglePrimitive } from "@base-ui/react/toggle";
import { ToggleGroup as ToggleGroupPrimitive } from "@base-ui/react/toggle-group";
import { useRender } from "@base-ui/react/use-render";
import { cva } from "class-variance-authority";
import { createContext, use } from "react";

import { cn } from "cn";
import { useKlassisch } from "@/hooks/useAnsicht";

import type {
  MetricPanelGridContextValue,
  MetricPanelGridProps,
  MetricPanelItemProps,
  MetricPanelToggleGroupProps,
  MetricPanelValueProps,
} from "../types/metric-panel";

const MetricPanelGridContext = createContext<MetricPanelGridContextValue>({
  variant: "cells",
  columns: 4,
});

const METRIC_PANEL_FRAME_CLASS =
  "@container/metric-panel min-w-0 rounded-2xl border border-shell-border bg-shell px-0.5 pb-0.5";

/**
 * After cells the chart overlaps their bottom padding, so the dividers end
 * behind its corners. First in the frame or after tiles it sits two pixels
 * below, like the rim.
 */
const METRIC_PANEL_CHART_CLASS =
  "relative -mt-5 rounded-[14px] border border-table-card-border bg-table-card p-4 shadow-table-card first:mt-0.5 [[data-variant=tiles]+&]:mt-0.5";

/** Design „Klassisch“: eine weiße Karte mit Rand, ohne graue Einfassung. */
const KLASSISCH_FRAME_CLASS =
  "@container/metric-panel min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800";
const KLASSISCH_CHART_CLASS =
  "relative border-t border-slate-200 p-4 first:border-t-0 dark:border-slate-700";

const metricPanelGridVariants = cva("group/metric-panel-grid grid", {
  variants: {
    variant: {
      cells: "pb-5 last:pb-0",
      tiles: "gap-0.5 pt-0.5",
    },
    columns: {
      3: "grid-cols-1 @sm/metric-panel:grid-cols-3",
      4: "grid-cols-1 @xs/metric-panel:grid-cols-2 @3xl/metric-panel:grid-cols-4",
    },
  },
  defaultVariants: { variant: "cells", columns: 4 },
});

const metricPanelItemVariants = cva("flex min-w-0 flex-col gap-2", {
  variants: {
    variant: {
      cells:
        "overflow-hidden border-border border-b px-4 py-4 last:border-b-0 @sm/metric-panel:px-5 @3xl/metric-panel:px-6",
      // A tile reads quieter until it is active; its label and value inherit
      // the color. The active tile is raised like the chart.
      tiles:
        "relative rounded-[14px] border border-transparent p-4 text-muted-foreground transition-colors has-[>[data-slot=metric-panel-toggle]]:hover:text-foreground data-active:border-table-card-border data-active:bg-table-card data-active:text-foreground data-active:shadow-table-card has-[>[data-pressed]]:border-table-card-border has-[>[data-pressed]]:bg-table-card has-[>[data-pressed]]:text-foreground has-[>[data-pressed]]:shadow-table-card",
    },
    columns: { 3: "", 4: "" },
  },
  compoundVariants: [
    {
      variant: "cells",
      columns: 3,
      className:
        "@sm/metric-panel:border-r @sm/metric-panel:border-b-0 @sm/metric-panel:last:border-r-0",
    },
    {
      variant: "cells",
      columns: 4,
      className:
        "@xs/metric-panel:odd:border-r @xs/metric-panel:nth-[n+3]:border-b-0 @3xl/metric-panel:border-r @3xl/metric-panel:border-b-0 @3xl/metric-panel:last:border-r-0",
    },
  ],
  defaultVariants: { variant: "cells", columns: 4 },
});

const metricPanelLabelVariants = cva(
  "min-w-0 text-sm leading-5 font-semibold tracking-tight",
  {
    variants: {
      variant: {
        cells: "text-foreground/75 text-pretty",
        tiles: "",
      },
    },
    defaultVariants: { variant: "cells" },
  }
);

const metricPanelContentVariants = cva(
  "flex max-w-full min-w-0 self-start",
  {
    variants: {
      variant: {
        cells: "flex-wrap items-center gap-x-3 gap-y-2",
        tiles:
          "flex-col items-start gap-2 @3xl/metric-panel:flex-row @3xl/metric-panel:items-center @3xl/metric-panel:gap-3",
      },
    },
    defaultVariants: { variant: "cells" },
  }
);

/**
 * Headline totals over a chart, in one grey shell. Compose it from a
 * `MetricPanelGrid` of `MetricPanelItem`s and a `MetricPanelChart`; either
 * part can be left out. Use `MetricPanelToggleGroup` in place of the grid
 * when the totals switch the chart.
 */
function MetricPanel({
  className,
  render,
  ...props
}: useRender.ComponentProps<"div">) {
  const klassisch = useKlassisch();
  return useRender({
    defaultTagName: "div",
    props: mergeProps<"div">(
      { className: cn(klassisch ? KLASSISCH_FRAME_CLASS : METRIC_PANEL_FRAME_CLASS, className) },
      props
    ),
    render,
    state: { slot: "metric-panel" },
  });
}

function MetricPanelGrid({
  variant = "cells",
  columns = 4,
  className,
  render,
  ...props
}: MetricPanelGridProps) {
  const grid = useRender({
    defaultTagName: "div",
    props: mergeProps<"div">(
      {
        className: cn(metricPanelGridVariants({ variant, columns }), className),
      },
      props
    ),
    render,
    state: { slot: "metric-panel-grid", variant },
  });
  return (
    <MetricPanelGridContext value={{ variant, columns }}>
      {grid}
    </MetricPanelGridContext>
  );
}

/**
 * Tiles that switch the chart below: a Base UI toggle group with one pressed
 * `MetricPanelToggle` at a time. Give it an `aria-label`.
 */
function MetricPanelToggleGroup<Value extends string>({
  value,
  onValueChange,
  columns = 4,
  className,
  ...props
}: MetricPanelToggleGroupProps<Value>) {
  return (
    <MetricPanelGridContext value={{ variant: "tiles", columns }}>
      <ToggleGroupPrimitive<Value>
        className={cn(
          metricPanelGridVariants({ variant: "tiles", columns }),
          className
        )}
        data-slot="metric-panel-grid"
        data-variant="tiles"
        onValueChange={(next) => {
          // Pressing the pressed tile again would leave none selected.
          const [pressed] = next;
          if (pressed !== undefined) {
            onValueChange(pressed);
          }
        }}
        value={[value]}
        {...props}
      />
    </MetricPanelGridContext>
  );
}

/** One total: a cell, or a tile inside a `tiles` grid or toggle group. */
function MetricPanelItem({
  active = false,
  className,
  render,
  ...props
}: MetricPanelItemProps) {
  const { variant, columns } = use(MetricPanelGridContext);
  return useRender({
    defaultTagName: "div",
    props: mergeProps<"div">(
      {
        className: cn(metricPanelItemVariants({ variant, columns }), className),
      },
      props
    ),
    render,
    state: { slot: "metric-panel-item", active },
  });
}

function MetricPanelLabel({
  className,
  render,
  ...props
}: useRender.ComponentProps<"div">) {
  const { variant } = use(MetricPanelGridContext);
  const klassisch = useKlassisch();
  return useRender({
    defaultTagName: "div",
    props: mergeProps<"div">(
      {
        className: cn(
          metricPanelLabelVariants({ variant }),
          klassisch && "text-xs font-medium tracking-wide text-slate-500 uppercase dark:text-slate-400",
          className
        ),
      },
      props
    ),
    render,
    state: { slot: "metric-panel-label" },
  });
}

/**
 * The label of a selectable tile, used in place of `MetricPanelLabel`. It is
 * the toggle and covers the whole tile, so clicking anywhere presses it; wrap
 * interactive content in `MetricPanelDelta` to keep it above.
 */
function MetricPanelToggle<Value extends string>({
  className,
  ...props
}: TogglePrimitive.Props<Value>) {
  return (
    <TogglePrimitive<Value>
      className={cn(
        metricPanelLabelVariants({ variant: "tiles" }),
        "cursor-pointer self-start text-left outline-none after:absolute after:inset-0 after:rounded-[14px] focus-visible:after:ring-2 focus-visible:after:ring-ring focus-visible:after:ring-inset",
        className
      )}
      data-slot="metric-panel-toggle"
      {...props}
    />
  );
}

/** The row under the label: a `MetricPanelValue` and its delta. */
function MetricPanelContent({
  className,
  render,
  ...props
}: useRender.ComponentProps<"div">) {
  const { variant } = use(MetricPanelGridContext);
  return useRender({
    defaultTagName: "div",
    props: mergeProps<"div">(
      { className: cn(metricPanelContentVariants({ variant }), className) },
      props
    ),
    render,
    state: { slot: "metric-panel-content" },
  });
}

/**
 * The headline number. Pass `render` to let another component draw it, e.g.
 * `render={<AnimatedNumber value={n} />}`.
 */
function MetricPanelValue({
  muted = false,
  className,
  render,
  ...props
}: MetricPanelValueProps) {
  const klassisch = useKlassisch();
  return useRender({
    defaultTagName: "span",
    props: mergeProps<"span">(
      {
        className: cn(
          "min-w-0 text-2xl leading-none font-semibold tracking-tight tabular-nums @4xl/metric-panel:text-3xl",
          klassisch && "text-xl font-bold tracking-normal text-slate-800 @4xl/metric-panel:text-xl dark:text-slate-100",
          muted && "text-muted-foreground",
          className
        ),
      },
      props
    ),
    render,
    state: { slot: "metric-panel-value" },
  });
}

/** A change badge beside the value; stays clickable above a toggle tile. */
function MetricPanelDelta({
  className,
  render,
  ...props
}: useRender.ComponentProps<"span">) {
  return useRender({
    defaultTagName: "span",
    props: mergeProps<"span">(
      { className: cn("relative z-10 inline-flex", className) },
      props
    ),
    render,
    state: { slot: "metric-panel-delta" },
  });
}

/** The raised card under the totals, usually holding a chart. */
function MetricPanelChart({
  className,
  render,
  ...props
}: useRender.ComponentProps<"section">) {
  const klassisch = useKlassisch();
  return useRender({
    defaultTagName: "section",
    props: mergeProps<"section">(
      { className: cn(klassisch ? KLASSISCH_CHART_CLASS : METRIC_PANEL_CHART_CLASS, className) },
      props
    ),
    render,
    state: { slot: "metric-panel-chart" },
  });
}

function MetricPanelChartHeader({
  className,
  render,
  ...props
}: useRender.ComponentProps<"div">) {
  return useRender({
    defaultTagName: "div",
    props: mergeProps<"div">(
      {
        className: cn(
          "mb-3 flex min-w-0 items-center justify-between gap-3",
          className
        ),
      },
      props
    ),
    render,
    state: { slot: "metric-panel-chart-header" },
  });
}

function MetricPanelChartTitle({
  className,
  render,
  ...props
}: useRender.ComponentProps<"h2">) {
  return useRender({
    defaultTagName: "h2",
    props: mergeProps<"h2">(
      { className: cn("text-sm font-medium", className) },
      props
    ),
    render,
    state: { slot: "metric-panel-chart-title" },
  });
}

/** Controls to the right of the title, e.g. a legend or a zoom chip. */
function MetricPanelChartAction({
  className,
  render,
  ...props
}: useRender.ComponentProps<"div">) {
  return useRender({
    defaultTagName: "div",
    props: mergeProps<"div">(
      { className: cn("flex min-w-0 items-center gap-2", className) },
      props
    ),
    render,
    state: { slot: "metric-panel-chart-action" },
  });
}

export {
  MetricPanel,
  MetricPanelChart,
  MetricPanelChartAction,
  MetricPanelChartHeader,
  MetricPanelChartTitle,
  MetricPanelContent,
  MetricPanelDelta,
  MetricPanelGrid,
  MetricPanelItem,
  MetricPanelLabel,
  MetricPanelToggle,
  MetricPanelToggleGroup,
  MetricPanelValue,
};
