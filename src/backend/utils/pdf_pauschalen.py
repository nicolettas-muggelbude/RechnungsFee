"""PDF-Export für die Pauschalen-Auswertung (genutzte und mögliche Absetzungen)."""

from decimal import Decimal
from pathlib import Path

from fpdf import FPDF


def _find_dejavu_dir() -> Path:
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


COL = {"name": 62, "satz": 48, "genutzt": 26, "moeglich": 27, "potenzial": 27}
ROW_H = 6.5


class PauschalenPDF(FPDF):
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


def _row(pdf: FPDF, name: str, satz: str, genutzt: str, moeglich: str, potenzial: str,
         bold: bool = False, fill: bool = False, fill_color: tuple = (240, 240, 240)):
    style = "B" if bold else ""
    pdf.set_font("DejaVu", style, 8.5)
    if fill:
        pdf.set_fill_color(*fill_color)
    pdf.cell(COL["name"],     ROW_H, name,     border=0, fill=fill)
    pdf.cell(COL["satz"],     ROW_H, satz,     border=0, fill=fill)
    pdf.cell(COL["genutzt"],  ROW_H, genutzt,  border=0, align="R", fill=fill)
    pdf.cell(COL["moeglich"], ROW_H, moeglich, border=0, align="R", fill=fill)
    pdf.cell(COL["potenzial"], ROW_H, potenzial, border=0, align="R", fill=fill, ln=True)


def erstelle_pauschalen_pdf(unternehmen: dict, positionen: list[dict], summen: dict, jahr: int) -> bytes:
    pdf = PauschalenPDF(unternehmen, f"Pauschalen {jahr} – genutzte und mögliche Absetzungen")

    _row(pdf, "Pauschale", "Satz", "Genutzt", "Möglich", "Potenzial",
         bold=True, fill=True, fill_color=(220, 220, 220))
    pdf.set_draw_color(200, 200, 200)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())

    for i, p in enumerate(positionen):
        _row(
            pdf,
            p["name"][:40],
            p["satz"][:36],
            _fmt_euro(p["genutzt"]),
            _fmt_euro(p["moeglich"]) if p["moeglich"] else "—",
            _fmt_euro(p["potenzial"]) if p["potenzial"] else "—",
            fill=i % 2 == 0,
            fill_color=(248, 248, 248),
        )

    pdf.set_draw_color(200, 200, 200)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.set_font("DejaVu", "B", 8.5)
    pdf.set_fill_color(235, 245, 255)
    pdf.cell(COL["name"] + COL["satz"], ROW_H, "  Summe", border=0, fill=True)
    pdf.cell(COL["genutzt"], ROW_H, _fmt_euro(summen["genutzt"]), border=0, align="R", fill=True)
    pdf.cell(COL["moeglich"], ROW_H, _fmt_euro(summen["moeglich"]), border=0, align="R", fill=True)
    pdf.cell(COL["potenzial"], ROW_H, _fmt_euro(summen["potenzial"]), border=0, align="R", fill=True, ln=True)

    pdf.ln(4)
    pdf.set_font("DejaVu", "B", 9)
    pdf.cell(0, 6, "Hinweise", ln=True)
    pdf.set_font("DejaVu", "", 8)
    for p in positionen:
        pdf.set_font("DejaVu", "B", 8)
        pdf.multi_cell(0, 4.5, f"{p['name']} ({p['rechtsgrundlage']})", align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("DejaVu", "", 8)
        pdf.multi_cell(0, 4.5, p["hinweis"], align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1)

    return bytes(pdf.output())
