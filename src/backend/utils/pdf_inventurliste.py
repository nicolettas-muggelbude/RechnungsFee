"""PDF-Export für die Inventurliste (Bestandsliste zum Stichtag, §240 HGB)."""

from datetime import date
from decimal import Decimal

from fpdf import FPDF


def _find_dejavu_dir():
    from pathlib import Path
    import sys
    if getattr(sys, "frozen", False):
        p = Path(sys._MEIPASS) / "fonts"  # type: ignore[attr-defined]
        if (p / "DejaVuSans.ttf").exists():
            return p
    local = Path(__file__).parent.parent / "fonts"
    if (local / "DejaVuSans.ttf").exists():
        return local
    candidates = [
        Path("/usr/share/fonts/truetype/dejavu"),
        Path("/usr/share/fonts/dejavu"),
        Path("/usr/share/fonts/dejavu-sans-fonts"),
        Path("/usr/local/share/fonts/dejavu"),
        Path.home() / ".fonts/dejavu",
    ]
    for p in candidates:
        if (p / "DejaVuSans.ttf").exists():
            return p
    raise FileNotFoundError("DejaVu-Fonts nicht gefunden.")


def _fmt_euro(val) -> str:
    try:
        return f"{Decimal(str(val)):,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")
    except Exception:
        return "0,00 €"


def _fmt_menge(val) -> str:
    d = Decimal(str(val)).normalize()
    return f"{d:f}".replace(".", ",")


SPALTEN = ("artikelnr", "bezeichnung", "bestand", "ek", "wert")
KOPF = ("Artikelnr.", "Bezeichnung", "Bestand", "EK (netto)", "Wert (netto)")
ROW_H = 6.5
ZEILE_H = 4.5          # jede weitere Zeile bei umgebrochenem Text
MAX_ARTIKELNR = 50     # längere Nummern brechen um, damit die Bezeichnung Platz behält


class InventurlistePDF(FPDF):
    def __init__(self, unternehmen: dict, titel: str):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.unt = unternehmen
        self.titel = titel
        font_dir = _find_dejavu_dir()
        self.add_font("DejaVu", "", str(font_dir / "DejaVuSans.ttf"))
        self.add_font("DejaVu", "B", str(font_dir / "DejaVuSans-Bold.ttf"))
        self.set_auto_page_break(auto=True, margin=15)
        self.add_page()

    def header(self):
        name = self.unt.get("firmenname") or " ".join(
            t for t in [self.unt.get("vorname", ""), self.unt.get("nachname", "")] if t
        )
        adresse = f"{self.unt.get('strasse', '')} {self.unt.get('hausnummer', '')}".strip()
        plz_ort = f"{self.unt.get('plz', '')} {self.unt.get('ort', '')}".strip()
        steuernummer = self.unt.get("steuernummer") or "—"

        self.set_font("DejaVu", "B", 12)
        self.cell(0, 6.5, name, ln=True)
        self.set_font("DejaVu", "", 9)
        self.set_text_color(100, 116, 139)
        if adresse or plz_ort:
            self.cell(0, 5, " · ".join(t for t in [adresse, plz_ort] if t), ln=True)
        self.cell(0, 5, f"Steuernummer: {steuernummer}", ln=True)
        self.set_text_color(0, 0, 0)
        self.ln(1)
        self.set_font("DejaVu", "B", 10)
        self.cell(0, 6, self.titel, ln=True)
        self.ln(2)
        self.set_draw_color(180, 180, 180)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(3)

    def footer(self):
        self.set_y(-12)
        self.set_font("DejaVu", "", 8)
        self.set_text_color(150, 150, 150)
        self.cell(0, 5, f"Seite {self.page_no()}", align="C")
        self.set_text_color(0, 0, 0)


def _spaltenbreiten(pdf: FPDF, zeilen: list[tuple]) -> dict[str, float]:
    """Breiten nach dem längsten Inhalt, die Bezeichnung bekommt den Rest der Seite."""
    pdf.set_font("DejaVu", "B", 9)
    breiten = {}
    for i, name in enumerate(SPALTEN):
        if name != "bezeichnung":
            breiten[name] = max(pdf.get_string_width(z[i]) for z in zeilen) + 4
    breiten["artikelnr"] = min(breiten["artikelnr"], MAX_ARTIKELNR)
    breiten["bezeichnung"] = pdf.epw - sum(breiten.values())
    return breiten


def _row(pdf: FPDF, breiten: dict[str, float], werte: tuple,
         bold: bool = False, fill: bool = False, fill_color: tuple = (240, 240, 240)):
    pdf.set_font("DejaVu", "B" if bold else "", 9)
    texte = {name: (pdf.multi_cell(breiten[name], ZEILE_H, wert, align="L", dry_run=True, output="LINES")
                    if name in ("artikelnr", "bezeichnung") else [wert])
             for name, wert in zip(SPALTEN, werte)}
    hoehe = ROW_H + (max(len(t) for t in texte.values()) - 1) * ZEILE_H
    if pdf.will_page_break(hoehe):
        pdf.add_page()
    x, y = pdf.l_margin, pdf.get_y()
    if fill:
        pdf.set_fill_color(*fill_color)
        pdf.rect(x, y, pdf.epw, hoehe, style="F")
    for name in SPALTEN:
        for i, zeile in enumerate(texte[name]):
            pdf.set_xy(x, y + (ROW_H - ZEILE_H) / 2 + i * ZEILE_H)
            pdf.cell(breiten[name], ZEILE_H, zeile, align="L" if name in ("artikelnr", "bezeichnung") else "R")
        x += breiten[name]
    pdf.set_xy(pdf.l_margin, y + hoehe)


def erstelle_inventurliste_pdf(unternehmen: dict, zeilen: list[dict], stichtag: date) -> bytes:
    pdf = InventurlistePDF(unternehmen, f"Inventurliste zum {stichtag.strftime('%d.%m.%Y')}")

    gesamt = sum((Decimal(z["wert"]) for z in zeilen if z["wert"] is not None), Decimal("0"))
    inhalt = [(
        z["artikelnummer"],
        z["bezeichnung"] or "",
        f"{_fmt_menge(z['bestand'])} {z['einheit']}",
        _fmt_euro(z["ek_netto"]) if z["ek_netto"] is not None else "–",
        _fmt_euro(z["wert"]) if z["wert"] is not None else "–",
    ) for z in zeilen]
    breiten = _spaltenbreiten(pdf, [KOPF, *inhalt, ("", "", "", "", _fmt_euro(gesamt))])

    _row(pdf, breiten, KOPF, bold=True, fill=True, fill_color=(220, 220, 220))
    pdf.set_draw_color(200, 200, 200)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())

    for i, werte in enumerate(inhalt):
        _row(pdf, breiten, werte, fill=i % 2 == 0, fill_color=(248, 248, 248))

    if not zeilen:
        pdf.set_font("DejaVu", "", 9)
        pdf.set_text_color(120, 120, 120)
        pdf.cell(0, 8, "Keine Artikel mit aktiver Lagerführung.", ln=True)
        pdf.set_text_color(0, 0, 0)

    pdf.set_draw_color(200, 200, 200)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.set_font("DejaVu", "B", 9)
    pdf.set_fill_color(235, 245, 255)
    pdf.cell(pdf.epw - breiten["wert"], ROW_H, "  Gesamtwert", border=0, fill=True)
    pdf.cell(breiten["wert"], ROW_H, _fmt_euro(gesamt), border=0, align="R", fill=True, ln=True)

    return bytes(pdf.output())
