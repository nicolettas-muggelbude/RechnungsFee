import { cva } from "class-variance-authority";
import { cn } from "cn";

export const alertVariants = cva(
  cn(
    "group/alert text-foreground relative flex w-full items-start gap-2.5 rounded-xl bg-(--alert-surface) p-3.5 text-left text-sm [--alert-surface:var(--color-background)]",
    "shadow-[0_0_0_1px_rgba(0,0,0,0.07),0_1px_2px_rgba(0,0,0,0.05)]",
    "dark:shadow-[0_0_0_1px_rgba(255,255,255,0.07)] dark:[--alert-surface:color-mix(in_oklab,var(--color-muted)_60%,var(--color-background))]",
    "[--alert-info:var(--info,oklch(0.55_0.13_250))] [--alert-success:var(--success,oklch(0.55_0.109_155))] [--alert-warning:var(--warning,oklch(0.57_0.113_55))]",
    "dark:[--alert-info:var(--info,oklch(0.7_0.12_250))] dark:[--alert-success:var(--success,oklch(0.7_0.125_155))] dark:[--alert-warning:var(--warning,oklch(0.7_0.125_55))]"
  ),
  {
    variants: {
      variant: {
        default: "[--alert-tone:var(--color-muted-foreground)]",
        info: "[--alert-tone:var(--alert-info)]",
        success: "[--alert-tone:var(--alert-success)]",
        warning: "[--alert-tone:var(--alert-warning)]",
        destructive: "[--alert-tone:var(--color-destructive)]",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
);

export const alertIconClassName =
  "flex size-6 shrink-0 items-center justify-center rounded-lg bg-(--alert-tone)/12 text-(--alert-tone) [corner-shape:squircle] [&_svg]:size-3.5";

export const alertContentClassName =
  "min-w-0 flex-1 self-center [&_a]:text-foreground [&_a]:font-medium [&_a]:underline [&_a]:decoration-foreground/30 [&_a]:underline-offset-3 [&_a]:transition-colors [&_a:hover]:decoration-foreground";
