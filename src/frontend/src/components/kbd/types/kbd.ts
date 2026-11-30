export type KbdGlyphName =
  | "command"
  | "shift"
  | "option"
  | "control"
  | "return"
  | "backspace"
  | "tab"
  | "arrowUp"
  | "arrowDown"
  | "arrowLeft"
  | "arrowRight";

/**
 * A key symbol drawn on a grid where 0 is the cap height and 10 the baseline,
 * so every glyph lines up with the letters next to it.
 */
export interface KbdGlyph {
  /** Grid width; the height is always 10. */
  width: number;
  /** Stroked paths, drawn with `KBD_GLYPH_STROKE`. */
  paths: readonly string[];
}

interface KbdTokenBase {
  id: string;
  /** Whitespace came before it in the label; kept for screen readers. */
  spaced: boolean;
}

export type KbdToken =
  | (KbdTokenBase & { kind: "glyph"; char: string; glyph: KbdGlyphName })
  | (KbdTokenBase & { kind: "text"; text: string });
