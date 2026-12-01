import type { ToggleGroup as ToggleGroupPrimitive } from "@base-ui/react/toggle-group";
import type { useRender } from "@base-ui/react/use-render";

export type MetricPanelColumns = 3 | 4;

/**
 * `cells`: read-only totals separated by dividers.
 * `tiles`: totals on their own tiles; the active one is raised like the chart.
 */
export type MetricPanelVariant = "cells" | "tiles";

export interface MetricPanelGridContextValue {
  variant: MetricPanelVariant;
  columns: MetricPanelColumns;
}

export type MetricPanelGridProps = useRender.ComponentProps<"div"> & {
  variant?: MetricPanelVariant;
  /** Columns on a wide panel. Four wrap to two, three stay in one row. */
  columns?: MetricPanelColumns;
};

/** Single select: exactly one tile stays pressed. */
export type MetricPanelToggleGroupProps<Value extends string> = Omit<
  ToggleGroupPrimitive.Props<Value>,
  "value" | "defaultValue" | "onValueChange" | "multiple"
> & {
  value: Value;
  onValueChange: (value: Value) => void;
  columns?: MetricPanelColumns;
};

export type MetricPanelItemProps = useRender.ComponentProps<"div"> & {
  /**
   * Raises a tile that has no toggle, e.g. the selected tile of a skeleton.
   * A tile with a pressed `MetricPanelToggle` is raised on its own.
   */
  active?: boolean;
};

export type MetricPanelValueProps = useRender.ComponentProps<"span"> & {
  /** For a missing value, such as a dash. */
  muted?: boolean;
};
