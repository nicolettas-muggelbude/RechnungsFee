import type { IconSvgElement } from "@hugeicons/react";
import type { ComponentProps } from "react";

import type { Badge } from "../components/ui/badge";

export interface StatusBadgeAppearance {
  variant: NonNullable<ComponentProps<typeof Badge>["variant"]>;
  icon?: IconSvgElement;
  square?: boolean;
  /** Rotates the icon, for in-progress states. */
  spin?: boolean;
}

export interface StatusBadgeProps extends Omit<ComponentProps<"span">, "children"> {
  label: string;
  appearance: StatusBadgeAppearance;
}
