import {
  Alert02Icon,
  AlertCircleIcon,
  CheckmarkCircle02Icon,
  InformationCircleIcon,
} from "@hugeicons/core-free-icons";
import { HugeiconsIcon } from "@hugeicons/react";
import type { VariantProps } from "class-variance-authority";
import { cn } from "cn";
import type { ComponentProps, ReactNode } from "react";

import {
  alertContentClassName,
  alertIconClassName,
  alertVariants,
} from "../constants/alert";

type AlertVariant = NonNullable<VariantProps<typeof alertVariants>["variant"]>;

const defaultIcons: Record<AlertVariant, ReactNode> = {
  default: null,
  info: <HugeiconsIcon icon={InformationCircleIcon} strokeWidth={2} />,
  success: <HugeiconsIcon icon={CheckmarkCircle02Icon} strokeWidth={2} />,
  warning: <HugeiconsIcon icon={Alert02Icon} strokeWidth={2} />,
  destructive: <HugeiconsIcon icon={AlertCircleIcon} strokeWidth={2} />,
};

type AlertProps = ComponentProps<"div"> &
  VariantProps<typeof alertVariants> & {
    /** Replaces the variant's icon. Pass `null` to hide it. */
    icon?: ReactNode;
    /** Buttons or links on the right, centred on the message. */
    action?: ReactNode;
  };

/**
 * An inline message on a quiet card: a hairline ring instead of a border,
 * a soft shadow and the status icon in the tinted chip the toasts use. Put `AlertTitle`,
 * `AlertDescription` or plain text inside, and buttons in `action`.
 */
function Alert({
  className,
  variant,
  icon,
  action,
  children,
  ...props
}: AlertProps) {
  const resolvedVariant = variant ?? "default";
  const resolvedIcon = icon === undefined ? defaultIcons[resolvedVariant] : icon;
  const urgent =
    resolvedVariant === "destructive" || resolvedVariant === "warning";

  return (
    <div
      className={cn(alertVariants({ variant }), className)}
      data-slot="alert"
      data-variant={resolvedVariant}
      role={urgent ? "alert" : "status"}
      {...props}
    >
      {resolvedIcon ? (
        <span aria-hidden="true" className={alertIconClassName}>
          {resolvedIcon}
        </span>
      ) : null}
      <div className={alertContentClassName} data-slot="alert-content">
        {children}
      </div>
      {action ? (
        <div
          className="ms-1.5 flex shrink-0 items-center gap-1.5 self-center"
          data-slot="alert-action"
        >
          {action}
        </div>
      ) : null}
    </div>
  );
}

function AlertTitle({ className, ...props }: ComponentProps<"div">) {
  return (
    <div
      className={cn("leading-snug font-medium", className)}
      data-slot="alert-title"
      {...props}
    />
  );
}

function AlertDescription({ className, ...props }: ComponentProps<"div">) {
  return (
    <div
      className={cn(
        "text-muted-foreground text-[0.8rem] leading-snug text-pretty first:text-sm first:text-foreground [[data-slot=alert-title]+&]:mt-0.5 [&_p:not(:last-child)]:mb-2",
        className
      )}
      data-slot="alert-description"
      {...props}
    />
  );
}

export { Alert, AlertDescription, AlertTitle };
