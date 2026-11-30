#!/usr/bin/env python3
"""Kontraste von Farbpaaren nach WCAG 2.x prüfen (für Themes, Issue #614).

Farben als Tailwind-v4-Name (z. B. slate-500, white) oder als Hex-Wert (#62748e).
Tailwind-Farben werden aus src/frontend/node_modules/tailwindcss/theme.css gelesen
(vorher einmal `npm install` in src/frontend).

Aufrufe:
  python3 scripts/kontrast_pruefen.py slate-500:white blue-600:white:3
      Paar = vordergrund:hintergrund[:ziel]. Ziel ohne Angabe 4.5 (normaler Text);
      3 für großen Text sowie Rahmen und Symbole von Bedienelementen (WCAG 1.4.11).
  python3 scripts/kontrast_pruefen.py --datei theme-paare.txt
      Eine Zeile je Paar im selben Format, # leitet Kommentare ein.
  python3 scripts/kontrast_pruefen.py --zaehlen
      Zählt, wie oft welche Tailwind-Farbklasse (bg/text/border/ring/divide) in
      src/frontend/src/**/*.tsx vorkommt, getrennt nach hell und dark:.

Rückgabewert 1, wenn mindestens ein Paar sein Ziel verfehlt (für CI geeignet).
"""
import argparse
import math
import re
import sys
from collections import Counter
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
FRONTEND = WURZEL / "src" / "frontend"
THEME_CSS = FRONTEND / "node_modules" / "tailwindcss" / "theme.css"


def lade_tailwind_farben() -> dict[str, tuple[float, float, float]]:
    if not THEME_CSS.is_file():
        return {}
    farben = {}
    for m in re.finditer(r"--color-([a-z]+-\d+):\s*oklch\(([\d.]+)%\s+([\d.]+)\s+([\d.]+)\)", THEME_CSS.read_text()):
        farben[m.group(1)] = tuple(float(x) for x in m.group(2, 3, 4))
    return farben


FARBEN = lade_tailwind_farben()


def _oklch_linear(l: float, c: float, h: float) -> tuple[float, float, float]:
    """OKLCH → lineares sRGB (auf 0..1 begrenzt)."""
    l /= 100
    a, b = c * math.cos(math.radians(h)), c * math.sin(math.radians(h))
    l_ = l + 0.3963377774 * a + 0.2158037573 * b
    m_ = l - 0.1055613458 * a - 0.0638541728 * b
    s_ = l - 0.0894841775 * a - 1.2914855480 * b
    L, M, S = l_ ** 3, m_ ** 3, s_ ** 3
    r = 4.0767416621 * L - 3.3077115913 * M + 0.2309699292 * S
    g = -1.2684380046 * L + 2.6097574011 * M - 0.3413193965 * S
    bl = -0.0041960863 * L - 0.7034186147 * M + 1.7076147010 * S
    return tuple(min(max(v, 0.0), 1.0) for v in (r, g, bl))


def _hex_linear(wert: str) -> tuple[float, float, float]:
    wert = wert.lstrip("#")
    if len(wert) == 3:
        wert = "".join(z * 2 for z in wert)
    srgb = [int(wert[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in srgb)


def linear(farbe: str) -> tuple[float, float, float]:
    if farbe == "white":
        return (1.0, 1.0, 1.0)
    if farbe == "black":
        return (0.0, 0.0, 0.0)
    if farbe.startswith("#"):
        return _hex_linear(farbe)
    if farbe not in FARBEN:
        hinweis = "" if FARBEN else " (theme.css nicht gefunden – npm install in src/frontend?)"
        raise SystemExit(f"Unbekannte Farbe: {farbe}{hinweis}")
    return _oklch_linear(*FARBEN[farbe])


def hexwert(farbe: str) -> str:
    srgb = [12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055 for v in linear(farbe)]
    return "#" + "".join(f"{round(v * 255):02x}" for v in srgb)


def kontrast(vordergrund: str, hintergrund: str) -> float:
    def lum(f):
        r, g, b = linear(f)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    hell, dunkel = sorted((lum(vordergrund), lum(hintergrund)), reverse=True)
    return (hell + 0.05) / (dunkel + 0.05)


def pruefe(paare: list[str]) -> int:
    fehler = 0
    for paar in paare:
        teile = paar.split(":")
        if len(teile) not in (2, 3):
            raise SystemExit(f"Paar im Format vordergrund:hintergrund[:ziel] angeben: {paar}")
        vg, hg = teile[0], teile[1]
        ziel = float(teile[2]) if len(teile) == 3 else 4.5
        k = kontrast(vg, hg)
        ok = k >= ziel
        fehler += not ok
        print(f"{'OK  ' if ok else 'NEIN'} {k:5.2f}:1 (Ziel {ziel:g})  {vg} {hexwert(vg)} auf {hg} {hexwert(hg)}")
    return 1 if fehler else 0


def zaehle() -> None:
    zaehl_hell, zaehl_dunkel = Counter(), Counter()
    muster = re.compile(
        r"(dark:)?(?:hover:|focus:|group-hover:|disabled:)*(bg|text|border|ring|divide)-([a-z]+-\d{2,3}|white|black)\b"
    )
    for datei in (FRONTEND / "src").rglob("*.tsx"):
        for m in muster.finditer(datei.read_text(encoding="utf-8")):
            (zaehl_dunkel if m.group(1) else zaehl_hell)[(m.group(2), m.group(3))] += 1
    for titel, zaehler, praefix in (("Hell", zaehl_hell, ""), ("Dunkel", zaehl_dunkel, "dark:")):
        print(f"== {titel} ({sum(zaehler.values())} Klassen) ==")
        for (art, farbe), n in zaehler.most_common(40):
            print(f"{n:5}  {praefix}{art}-{farbe}  {hexwert(farbe)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paare", nargs="*", help="vordergrund:hintergrund[:ziel]")
    parser.add_argument("--datei", type=Path, help="Datei mit einem Paar je Zeile")
    parser.add_argument("--zaehlen", action="store_true", help="Farbklassen im Frontend zählen")
    args = parser.parse_args()

    if args.zaehlen:
        zaehle()
    paare = list(args.paare)
    if args.datei:
        for zeile in args.datei.read_text(encoding="utf-8").splitlines():
            # Kommentar: Zeile beginnt mit # (außer einer Hex-Farbe wie #62748e:…), oder „ #“
            # nach dem Paar
            zeile = zeile.strip()
            if zeile.startswith("#") and not re.match(r"#[0-9a-fA-F]{3,6}:", zeile):
                continue
            zeile = re.sub(r"\s+#.*$", "", zeile).strip()
            if zeile:
                paare.append(zeile)
    if not paare and not args.zaehlen:
        parser.print_help()
        return 0
    return pruefe(paare) if paare else 0


if __name__ == "__main__":
    sys.exit(main())
