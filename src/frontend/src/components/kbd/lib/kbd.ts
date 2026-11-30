import type { ReactNode } from "react";

import { KBD_GLYPH_BY_CHAR } from "../constants/kbd";
import type { KbdToken } from "../types/kbd";

function toPlainText(children: ReactNode): string | null {
  if (typeof children === "string" || typeof children === "number") {
    return String(children);
  }
  if (!Array.isArray(children)) {
    return null;
  }
  let text = "";
  for (const child of children) {
    if (typeof child !== "string" && typeof child !== "number") {
      return null;
    }
    text += String(child);
  }
  return text;
}

/**
 * Splits a key label like "⌥⇧⌘S" or "Ctrl K" into glyphs and text runs.
 * Whitespace only separates runs; the key's gap does the spacing. Returns
 * null for anything that isn't plain text, which `Kbd` renders as is.
 */
export function tokenizeKbd(children: ReactNode): KbdToken[] | null {
  const text = toPlainText(children);
  if (text === null) {
    return null;
  }

  const tokens: KbdToken[] = [];
  let run = "";
  let runStart = 0;
  let offset = 0;
  let spaced = false;

  const flush = () => {
    if (run) {
      tokens.push({ kind: "text", id: `t${runStart}`, spaced, text: run });
      run = "";
      spaced = false;
    }
  };

  for (const char of text) {
    const glyph = KBD_GLYPH_BY_CHAR[char];
    if (glyph) {
      flush();
      tokens.push({ kind: "glyph", id: `g${offset}`, spaced, char, glyph });
      spaced = false;
    } else if (char.trim() === "") {
      flush();
      spaced = tokens.length > 0;
    } else {
      if (!run) {
        runStart = offset;
      }
      run += char;
    }
    offset += char.length;
  }
  flush();

  return tokens;
}
