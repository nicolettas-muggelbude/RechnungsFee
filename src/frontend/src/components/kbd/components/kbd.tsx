import { Fragment } from "react";

import {
  KBD_GLYPH_HEIGHT,
  KBD_GLYPH_STROKE,
  KBD_GLYPHS,
  KBD_WORD_GAP,
} from "../constants/kbd";
import { tokenizeKbd } from "../lib/kbd";
import { cn } from "cn";
import type { KbdGlyphName } from "../types/kbd";

function KbdGlyph({
  char,
  className,
  name,
}: {
  char: string;
  className?: string;
  name: KbdGlyphName;
}) {
  const { width, paths } = KBD_GLYPHS[name];
  return (
    <>
      <svg
        aria-hidden="true"
        // `size-auto` opts out of parents' `[&_svg:not([class*='size-'])]`
        // rules; the inline size and min size beat the rest.
        className={cn("size-auto shrink-0 overflow-visible", className)}
        data-slot="kbd-glyph"
        fill="none"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth={KBD_GLYPH_STROKE}
        style={{
          height: "1cap",
          minHeight: 0,
          minWidth: 0,
          width: `calc(1cap * ${width / KBD_GLYPH_HEIGHT})`,
        }}
        viewBox={`0 0 ${width} ${KBD_GLYPH_HEIGHT}`}
      >
        {paths.map((d) => (
          <path d={d} key={d} />
        ))}
      </svg>
      <span className="sr-only">{char}</span>
    </>
  );
}

/**
 * A keycap. Plain-text labels like "⌘K", "⌥⇧⌘S" or "Ctrl ↵" are split into
 * letters and drawn modifier glyphs sized to the cap height, so symbols and
 * letters share one weight and one optical centre. Put a whole shortcut in
 * one Kbd; use KbdGroup for alternatives like ↑ and ↓. Height, padding,
 * radius and glyphs all scale with `size`.
 */
function Kbd({
  className,
  children,
  size = "default",
  ...props
}: React.ComponentProps<"kbd"> & { size?: "default" | "lg" | "xl" }) {
  const tokens = tokenizeKbd(children);

  return (
    <kbd
      data-size={size}
      data-slot="kbd"
      className={cn(
        "pointer-events-none inline-flex h-[1.6667em] w-fit min-w-[1.6667em] shrink-0 items-center justify-center gap-[0.12em] rounded-[0.3em] border border-border bg-background px-[0.5em] font-sans text-xs leading-none data-[size=lg]:text-sm data-[size=xl]:text-xl font-medium text-muted-foreground tabular-nums shadow-[0_1px_2px_rgba(0,0,0,0.06)] select-none dark:bg-muted dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.04),0_1px_2px_rgba(0,0,0,0.4)]",
        "in-data-[slot=tooltip-content]:border-transparent in-data-[slot=tooltip-content]:bg-background/20 in-data-[slot=tooltip-content]:text-background in-data-[slot=tooltip-content]:shadow-none dark:in-data-[slot=tooltip-content]:bg-background/10 dark:in-data-[slot=tooltip-content]:shadow-none",
        "group-data-[variant=default]/button:border-primary-foreground/20 group-data-[variant=default]/button:bg-primary-foreground/10 group-data-[variant=default]/button:text-primary-foreground/80 group-data-[variant=default]/button:shadow-none dark:group-data-[variant=default]/button:bg-primary-foreground/10 dark:group-data-[variant=default]/button:shadow-none",
        // A trailing keycap nests in its button: a little more room after
        // the label and the same inset on the right as above and below.
        "in-data-[slot=button]:last:ms-1 in-data-[slot=button]:last:-me-[5px]",
        "[&_svg:not([class*='size-'])]:size-3",
        className
      )}
      {...props}
    >
      {tokens
        ? tokens.map((token) => (
            <Fragment key={token.id}>
              {token.spaced ? " " : null}
              {token.kind === "glyph" ? (
                <KbdGlyph
                  char={token.char}
                  className={token.spaced ? KBD_WORD_GAP : undefined}
                  name={token.glyph}
                />
              ) : (
                <span
                  className={cn(
                    "[text-box:trim-both_cap_alphabetic]",
                    token.spaced && KBD_WORD_GAP
                  )}
                  data-slot="kbd-text"
                >
                  {token.text}
                </span>
              )}
            </Fragment>
          ))
        : children}
    </kbd>
  );
}

function KbdGroup({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <kbd
      data-slot="kbd-group"
      className={cn("inline-flex items-center gap-1", className)}
      {...props}
    />
  );
}

export { Kbd, KbdGroup };
