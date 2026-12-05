import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "cn";
import { type ComponentProps, useId } from "react";

import {
  Button as ShadcnButton,
  buttonVariants as shadcnButtonVariants,
} from "@/components/ui/button";

import { useKlassisch } from "@/hooks/useAnsicht";

import { ButtonContent } from "./button-content";

const depthVariants = cva("relative", {
  variants: {
    variant: {
      default:
        "border-primary/60 text-primary-foreground bg-linear-to-b from-[color-mix(in_oklab,var(--color-primary),black_8%)] to-[color-mix(in_oklab,var(--color-primary),black_20%)] shadow-[inset_0_1px_0_rgba(255,255,255,0.28),0_1px_2px_rgba(0,0,0,0.18)] [corner-shape:squircle] hover:brightness-110 not-in-data-[slot=button-group]:supports-[corner-shape:squircle]:rounded-[0.75rem]",
      outline:
        "border-border from-background to-muted text-foreground aria-expanded:from-secondary aria-expanded:to-secondary dark:from-input dark:to-muted bg-linear-to-b shadow-[inset_0_1px_0_rgba(255,255,255,0.7),0_1px_2px_rgba(0,0,0,0.06)] [corner-shape:squircle] hover:brightness-[0.97] not-in-data-[slot=button-group]:supports-[corner-shape:squircle]:rounded-[0.75rem] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.06),0_1px_2px_rgba(0,0,0,0.4)] dark:hover:brightness-125",
      secondary:
        "border-foreground/60 from-foreground/85 to-foreground text-background hover:from-foreground/70 hover:to-foreground/85 dark:from-foreground/85 dark:to-foreground dark:hover:from-foreground/70 dark:hover:to-foreground/85 bg-linear-to-b shadow-[inset_0_1px_0_rgba(255,255,255,0.28),0_1px_2px_rgba(0,0,0,0.18)] [corner-shape:squircle] not-in-data-[slot=button-group]:supports-[corner-shape:squircle]:rounded-[0.75rem]",
      ghost: "",
      "ghost-muted": "text-muted-foreground",
      destructive:
        "border-destructive/60 from-destructive focus-visible:border-destructive/40 focus-visible:ring-destructive/20 dark:focus-visible:ring-destructive/40 bg-linear-to-b to-[color-mix(in_oklab,var(--color-destructive),black_12%)] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.28),0_1px_2px_rgba(0,0,0,0.18)] [corner-shape:squircle] hover:brightness-110 not-in-data-[slot=button-group]:supports-[corner-shape:squircle]:rounded-[0.75rem] dark:from-[color-mix(in_oklab,var(--color-destructive),black_20%)] dark:to-[color-mix(in_oklab,var(--color-destructive),black_30%)]",
      link: "text-foreground",
    },
  },
  defaultVariants: {
    variant: "default",
  },
});

/** Design „Klassisch“: flache Knöpfe wie vor dem Redesign (blau gefüllt, grau umrandet). */
const klassischVariants = cva("rounded-lg shadow-none bg-none", {
  variants: {
    variant: {
      default:
        "border-transparent bg-primary text-primary-foreground hover:bg-[color-mix(in_oklab,var(--primary),black_12%)]",
      outline:
        "border-slate-300 bg-transparent text-slate-600 hover:bg-slate-50 hover:text-slate-700 dark:border-slate-600 dark:bg-transparent dark:text-slate-300 dark:hover:bg-slate-700 dark:hover:text-slate-100",
      secondary:
        "border-transparent bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-700 dark:text-slate-200 dark:hover:bg-slate-600",
      ghost:
        "text-slate-600 hover:bg-slate-100 hover:text-slate-800 dark:text-slate-300 dark:hover:bg-slate-700 dark:hover:text-slate-100",
      "ghost-muted":
        "text-slate-500 hover:bg-slate-100 hover:text-slate-700 dark:text-slate-400 dark:hover:bg-slate-700 dark:hover:text-slate-200",
      destructive:
        "border-red-300 bg-transparent text-red-600 hover:bg-red-50 dark:border-red-800 dark:bg-transparent dark:text-red-400 dark:hover:bg-red-950",
      link: "text-blue-600 hover:underline dark:text-blue-400",
    },
    size: {
      default: "px-3",
      xs: "",
      sm: "h-8 px-3 text-sm",
      lg: "px-4",
      icon: "",
      "icon-xs": "",
      "icon-sm": "",
      "icon-lg": "",
    },
  },
  defaultVariants: {
    variant: "default",
    size: "default",
  },
});

type ButtonVariant = NonNullable<VariantProps<typeof depthVariants>["variant"]>;

type ButtonVariantProps = Omit<VariantProps<typeof shadcnButtonVariants>, "variant"> & {
  variant?: ButtonVariant | null;
};

// shadcn's Button has no ghost-muted, so it renders as ghost and depthVariants
// adds the muted text.
function baseVariant(variant: ButtonVariant) {
  return variant === "ghost-muted" ? "ghost" : variant;
}

function buttonVariants({
  className,
  variant,
  ...props
}: ButtonVariantProps & { className?: string } = {}) {
  return cn(
    shadcnButtonVariants({
      ...props,
      variant: variant ? baseVariant(variant) : variant,
    }),
    depthVariants({ variant }),
    className,
  );
}

type ButtonProps = Omit<ComponentProps<typeof ShadcnButton>, "variant"> & {
  variant?: ButtonVariant;
  /** Swaps the label for bouncing dots while an action runs. */
  loading?: boolean;
  /**
   * Fills the button from the left, from 0 to 100, e.g. while a file
   * uploads. Set it back to `undefined` when the work is done: the bar fills
   * up and fades out. For work you can't measure, use `loading`.
   */
  progress?: number;
};

function Button({
  className,
  variant = "default",
  size = "default",
  loading = false,
  progress,
  disabled,
  "aria-describedby": ariaDescribedBy,
  children,
  ...props
}: ButtonProps) {
  const hasProgress = progress !== undefined;
  const busy = loading || hasProgress;
  const progressTextId = useId();
  const klassisch = useKlassisch();

  return (
    <ShadcnButton
      aria-busy={busy || undefined}
      aria-describedby={
        hasProgress ? [ariaDescribedBy, progressTextId].filter(Boolean).join(" ") : ariaDescribedBy
      }
      className={cn(
        klassisch ? klassischVariants({ variant, size }) : depthVariants({ variant }),
        "has-data-[clip]:overflow-hidden",
        busy && "cursor-progress",
        className,
      )}
      data-loading={loading ? "" : undefined}
      disabled={disabled || busy}
      size={size}
      variant={baseVariant(variant)}
      {...props}
    >
      <ButtonContent loading={loading} progress={progress} progressTextId={progressTextId}>
        {children}
      </ButtonContent>
    </ShadcnButton>
  );
}

export { Button, buttonVariants };
export type { ButtonProps };
