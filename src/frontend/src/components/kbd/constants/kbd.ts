import type { KbdGlyph, KbdGlyphName } from "../types/kbd";

/**
 * Stroke width on the 10-unit cap-height grid. About the stem weight of
 * Inter Medium, so symbols and letters in one key look equally heavy.
 */
export const KBD_GLYPH_STROKE = 1.4;

/** Grid height: 0 is the cap height, 10 the baseline. */
export const KBD_GLYPH_HEIGHT = 10;

// Letters and glyphs in one shortcut sit tight ("⌘K"); a space in the label
// ("Ctrl K") adds this on top of the Kbd flex gap so words stay apart.
export const KBD_WORD_GAP = "ms-[0.18em]";

/*
 * Font symbols like ⌘ ⇧ ⌥ come in at different sizes, weights and heights in
 * every typeface, so a key like "⌥⇧⌘S" never looks even. These are drawn
 * inset by half a stroke, so their outer edges sit exactly on the cap height
 * and the baseline.
 */
export const KBD_GLYPHS = {
  command: {
    width: 10,
    paths: [
      "M6.45 2.1V7.9A1.45 1.45 0 1 0 7.9 6.45H2.1A1.45 1.45 0 1 0 3.55 7.9V2.1A1.45 1.45 0 1 0 2.1 3.55H7.9A1.45 1.45 0 1 0 6.45 2.1",
    ],
  },
  shift: {
    width: 10,
    paths: ["M5 0.65L9.35 5.3H6.75V9.35H3.25V5.3H0.65Z"],
  },
  option: {
    width: 11,
    paths: ["M0.65 0.65H3.7L7.3 9.35H10.35", "M6.6 0.65H10.35"],
  },
  control: {
    width: 8.4,
    paths: ["M0.65 4.6L4.2 0.65L7.75 4.6"],
  },
  return: {
    width: 10,
    paths: [
      "M9.35 0.65V5.1A1.4 1.4 0 0 1 7.95 6.5H0.65",
      "M3.5 3.65L0.65 6.5L3.5 9.35",
    ],
  },
  backspace: {
    width: 13.5,
    paths: [
      "M4.4 0.65H11.6A1.25 1.25 0 0 1 12.85 1.9V8.1A1.25 1.25 0 0 1 11.6 9.35H4.4L0.65 5Z",
      "M6.75 3.35L10.05 6.65M10.05 3.35L6.75 6.65",
    ],
  },
  tab: {
    width: 11,
    paths: ["M0.65 5H8.1", "M4.9 1.8L8.1 5L4.9 8.2", "M10.35 0.65V9.35"],
  },
  arrowUp: {
    width: 9,
    paths: ["M4.5 9.35V0.65", "M1 4.15L4.5 0.65L8 4.15"],
  },
  arrowDown: {
    width: 9,
    paths: ["M4.5 0.65V9.35", "M1 5.85L4.5 9.35L8 5.85"],
  },
  arrowLeft: {
    width: 10,
    paths: ["M9.35 5H0.65", "M4.15 1.5L0.65 5L4.15 8.5"],
  },
  arrowRight: {
    width: 10,
    paths: ["M0.65 5H9.35", "M5.85 1.5L9.35 5L5.85 8.5"],
  },
} as const satisfies Record<KbdGlyphName, KbdGlyph>;

/** Characters `Kbd` swaps for a drawn glyph. Everything else stays text. */
export const KBD_GLYPH_BY_CHAR: Readonly<Record<string, KbdGlyphName>> = {
  "⌘": "command",
  "⇧": "shift",
  "⌥": "option",
  "⌃": "control",
  "↵": "return",
  "↩": "return",
  "⏎": "return",
  "⌫": "backspace",
  "⇥": "tab",
  "↑": "arrowUp",
  "↓": "arrowDown",
  "←": "arrowLeft",
  "→": "arrowRight",
};
