"use client";

import { Tooltip as TooltipPrimitive } from "@base-ui/react/tooltip";
import { cn } from "cn";
import {
  createContext,
  type Dispatch,
  type ReactNode,
  type SetStateAction,
  use,
  useLayoutEffect,
  useMemo,
  useState,
} from "react";

import { tooltipContentClassName } from "../constants/tooltip";

type TooltipPlacement = Pick<
  TooltipPrimitive.Positioner.Props,
  "align" | "alignOffset" | "side" | "sideOffset"
>;

type TooltipContentProps = TooltipPrimitive.Popup.Props & TooltipPlacement;

type SharedPopupProps = Omit<
  TooltipPrimitive.Popup.Props,
  "children" | "className"
>;

interface SharedTooltipPayload extends TooltipPlacement {
  children: ReactNode;
  className?: string;
  popupProps?: SharedPopupProps;
}

interface SharedTooltipItem {
  payload: SharedTooltipPayload | undefined;
  setPayload: Dispatch<SetStateAction<SharedTooltipPayload | undefined>>;
}

const TOOLTIP_ARROW_CLASS_NAME =
  "bg-(--tooltip-arrow) fill-(--tooltip-arrow) -z-10 size-2.5 translate-y-[calc(-50%-2px)] rotate-45 rounded-[2px] data-[side=bottom]:top-1 data-[side=inline-end]:top-1/2! data-[side=inline-end]:-left-1 data-[side=inline-end]:-translate-y-1/2 data-[side=inline-start]:top-1/2! data-[side=inline-start]:-right-1 data-[side=inline-start]:-translate-y-1/2 data-[side=left]:top-1/2! data-[side=left]:-right-1 data-[side=left]:-translate-y-1/2 data-[side=right]:top-1/2! data-[side=right]:-left-1 data-[side=right]:-translate-y-1/2 data-[side=top]:-bottom-2.5";

const SHARED_POSITIONER_CLASS_NAME =
  "h-(--positioner-height) w-(--positioner-width) transition-[top,left,right,bottom] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none";
const SHARED_POPUP_CLASS_NAME =
  "h-(--popup-height) w-(--popup-width) max-w-none p-0 has-[[data-slot=kbd]]:pr-0 transition-[opacity,scale,translate,width,height] motion-reduce:transition-opacity";
const SHARED_VIEWPORT_CLASS_NAME =
  "relative m-0! overflow-hidden rounded-[inherit] [&>[data-previous]]:hidden";
const SHARED_CONTENT_CLASS_NAME =
  "w-max max-w-xs px-2.5 py-1 has-[[data-slot=kbd]]:pr-1 *:data-[slot=kbd]:ms-1.5";
const SHARED_ARROW_CLASS_NAME =
  "transition-[left,top] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none";

const SharedTooltipContext =
  createContext<TooltipPrimitive.Handle<SharedTooltipPayload> | null>(null);
const SharedTooltipItemContext = createContext<SharedTooltipItem | null>(null);

function TooltipFrame({
  align = "center",
  alignOffset = 0,
  children,
  className,
  contentClassName,
  shared = false,
  side = "top",
  sideOffset = 4,
  ...props
}: TooltipContentProps & { contentClassName?: string; shared?: boolean }) {
  return (
    <TooltipPrimitive.Portal>
      <TooltipPrimitive.Positioner
        align={align}
        alignOffset={alignOffset}
        side={side}
        sideOffset={sideOffset}
        className={cn(
          "isolate z-50 w-max",
          shared && SHARED_POSITIONER_CLASS_NAME
        )}
      >
        <TooltipPrimitive.Popup
          data-slot="tooltip-content"
          className={cn(
            tooltipContentClassName,
            className,
            shared && contentClassName,
            shared && SHARED_POPUP_CLASS_NAME
          )}
          {...props}
        >
          {shared ? (
            <TooltipPrimitive.Viewport className={SHARED_VIEWPORT_CLASS_NAME}>
              <div className={cn(SHARED_CONTENT_CLASS_NAME, contentClassName)}>
                {children}
              </div>
            </TooltipPrimitive.Viewport>
          ) : (
            children
          )}
          <TooltipPrimitive.Arrow
            className={cn(
              TOOLTIP_ARROW_CLASS_NAME,
              shared && SHARED_ARROW_CLASS_NAME
            )}
          />
        </TooltipPrimitive.Popup>
      </TooltipPrimitive.Positioner>
    </TooltipPrimitive.Portal>
  );
}

function TooltipProvider({
  children,
  delay = 0,
  ...props
}: TooltipPrimitive.Provider.Props) {
  const [handle] = useState(() =>
    TooltipPrimitive.createHandle<SharedTooltipPayload>()
  );

  return (
    <TooltipPrimitive.Provider
      data-slot="tooltip-provider"
      delay={delay}
      {...props}
    >
      <SharedTooltipContext value={handle}>
        {children}
        <TooltipPrimitive.Root disableHoverablePopup handle={handle}>
          {({ payload }) => {
            const {
              children: content,
              className: contentClassName,
              popupProps,
              ...frameProps
            } = (payload as SharedTooltipPayload | undefined) ?? {};
            return (
              <TooltipFrame
                contentClassName={contentClassName}
                shared
                {...popupProps}
                {...frameProps}
              >
                {content}
              </TooltipFrame>
            );
          }}
        </TooltipPrimitive.Root>
      </SharedTooltipContext>
    </TooltipPrimitive.Provider>
  );
}

function Tooltip({ ...props }: TooltipPrimitive.Root.Props) {
  const handle = use(SharedTooltipContext);
  const [payload, setPayload] = useState<SharedTooltipPayload>();
  const item = useMemo(() => ({ payload, setPayload }), [payload]);

  if (handle) {
    return (
      <SharedTooltipItemContext value={item}>
        {props.children as ReactNode}
      </SharedTooltipItemContext>
    );
  }

  return <TooltipPrimitive.Root data-slot="tooltip" {...props} />;
}

function TooltipTrigger({ ...props }: TooltipPrimitive.Trigger.Props) {
  const handle = use(SharedTooltipContext);
  const item = use(SharedTooltipItemContext);

  if (handle && item) {
    return (
      <TooltipPrimitive.Trigger
        data-slot="tooltip-trigger"
        disabled={!item.payload}
        handle={handle}
        payload={item.payload}
        {...props}
      />
    );
  }

  return <TooltipPrimitive.Trigger data-slot="tooltip-trigger" {...props} />;
}

const isSamePopupProps = (
  a: SharedPopupProps | undefined,
  b: SharedPopupProps | undefined
) => {
  const aKeys = Object.keys(a ?? {}) as (keyof SharedPopupProps)[];
  const bKeys = Object.keys(b ?? {});
  return (
    aKeys.length === bKeys.length && aKeys.every((key) => a?.[key] === b?.[key])
  );
};

const isSamePayload = (
  a: SharedTooltipPayload | undefined,
  b: SharedTooltipPayload
) =>
  a !== undefined &&
  a.align === b.align &&
  a.alignOffset === b.alignOffset &&
  a.children === b.children &&
  a.className === b.className &&
  a.side === b.side &&
  a.sideOffset === b.sideOffset &&
  isSamePopupProps(a.popupProps, b.popupProps);

function SharedTooltipContent({
  hidden,
  setPayload,
  ...payload
}: SharedTooltipPayload & {
  hidden?: boolean;
  setPayload: SharedTooltipItem["setPayload"];
}) {
  useLayoutEffect(() => {
    if (hidden) {
      setPayload(undefined);
      return;
    }
    setPayload((current) =>
      isSamePayload(current, payload) ? current : payload
    );
  });

  useLayoutEffect(() => () => setPayload(undefined), [setPayload]);

  return null;
}

function TooltipContent({
  children,
  className,
  ...props
}: TooltipContentProps) {
  const item = use(SharedTooltipItemContext);

  if (item) {
    const { align, alignOffset, hidden, side, sideOffset, ...popupProps } =
      props;
    return (
      <SharedTooltipContent
        align={align}
        alignOffset={alignOffset}
        className={typeof className === "string" ? className : undefined}
        hidden={hidden}
        popupProps={popupProps}
        setPayload={item.setPayload}
        side={side}
        sideOffset={sideOffset}
      >
        {children as ReactNode}
      </SharedTooltipContent>
    );
  }

  return (
    <TooltipFrame className={className} {...props}>
      {children}
    </TooltipFrame>
  );
}

export {
  Tooltip,
  TooltipTrigger,
  TooltipContent,
  TooltipProvider,
};
