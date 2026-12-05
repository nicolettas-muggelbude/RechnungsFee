"use client";

import { cn } from "cn";
import { ChevronsUpDownIcon } from "lucide-react";
import { Select as SelectPrimitive } from "radix-ui";
import type { ComponentProps } from "react";

import {
  Select,
  SelectGroup,
  SelectItem as ShadcnSelectItem,
  SelectLabel as ShadcnSelectLabel,
  SelectScrollDownButton,
  SelectScrollUpButton,
  SelectSeparator as ShadcnSelectSeparator,
  SelectValue,
} from "@/components/ui/select";

import { buttonVariants } from "../../button/components/button";
import {
  DROPDOWN_ITEM_CLASS_NAME,
  DROPDOWN_LABEL_CLASS_NAME,
  DROPDOWN_POPUP_CLASS_NAME,
} from "../../dropdown-menu/constants/dropdown-menu";

function SelectTrigger({
  className,
  size = "default",
  variant = "default",
  children,
  ...props
}: ComponentProps<typeof SelectPrimitive.Trigger> & {
  size?: "sm" | "default";
  variant?: "default" | "ghost";
}) {
  return (
    <SelectPrimitive.Trigger
      data-size={size}
      data-slot="select-trigger"
      data-variant={variant}
      className={buttonVariants({
        variant: variant === "ghost" ? "ghost" : "outline",
        size: size === "sm" ? "sm" : "default",
        className: cn(
          "data-[placeholder]:text-muted-foreground w-fit justify-between font-normal transition-[background-color,border-color,box-shadow,filter] active:scale-100 *:data-[slot=select-value]:line-clamp-1 *:data-[slot=select-value]:flex *:data-[slot=select-value]:items-center *:data-[slot=select-value]:gap-1.5 motion-reduce:transition-none",
          className,
        ),
      })}
      {...props}
    >
      {children}
      <SelectPrimitive.Icon asChild>
        <ChevronsUpDownIcon className="text-muted-foreground pointer-events-none size-4" />
      </SelectPrimitive.Icon>
    </SelectPrimitive.Trigger>
  );
}

function SelectContent({
  className,
  children,
  side = "bottom",
  sideOffset = 4,
  align = "start",
  alignOffset = 0,
  container,
  ...props
}: ComponentProps<typeof SelectPrimitive.Content> & {
  /** Ziel des Portals, z. B. der umgebende Dialog (Standard: document.body) */
  container?: HTMLElement | null
}) {
  return (
    <SelectPrimitive.Portal container={container ?? undefined}>
      <SelectPrimitive.Content
        align={align}
        alignOffset={alignOffset}
        className={cn(
          DROPDOWN_POPUP_CLASS_NAME,
          "relative isolate max-h-[min(24rem,var(--radix-select-content-available-height))] w-(--radix-select-trigger-width) min-w-36 origin-(--radix-select-content-transform-origin) p-0 data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95",
          className,
        )}
        data-slot="select-content"
        position="popper"
        side={side}
        sideOffset={sideOffset}
        {...props}
      >
        <SelectScrollUpButton />
        <SelectPrimitive.Viewport className="p-1">{children}</SelectPrimitive.Viewport>
        <SelectScrollDownButton />
      </SelectPrimitive.Content>
    </SelectPrimitive.Portal>
  );
}

function SelectLabel({ className, ...props }: ComponentProps<typeof ShadcnSelectLabel>) {
  return <ShadcnSelectLabel className={cn(DROPDOWN_LABEL_CLASS_NAME, className)} {...props} />;
}

function SelectItem({ className, ...props }: ComponentProps<typeof ShadcnSelectItem>) {
  return (
    <ShadcnSelectItem
      className={cn(DROPDOWN_ITEM_CLASS_NAME, "w-full pr-8 *:first:right-2.5", className)}
      {...props}
    />
  );
}

function SelectSeparator({ className, ...props }: ComponentProps<typeof ShadcnSelectSeparator>) {
  return <ShadcnSelectSeparator className={cn("mx-2", className)} {...props} />;
}

export {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectScrollDownButton,
  SelectScrollUpButton,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
};
