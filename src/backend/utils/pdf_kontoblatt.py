"""
Issue #670: Kontoblatt eines Zahlungskontos als PDF (A4 quer, Aufbau wie der Journal-Export).
Daten kommen unverändert aus utils/kontostaende.py::kontoblatt().
"""

from datetime import date
from decimal import Decimal
from typing import Optional

from fpdf import FPDF

from utils.pdf_journal import _find_dejavu_dir, _fmt_datum, _fmt_euro

COL = {
    "datum":        22,
    "belegnr":      28,
    "beschreibung": 85,
    "kategorie":    45,
    "zahlung":      18,
    "einnahme":     26,
    "ausgabe":      26,
    "saldo":        27,
}
ROW_H = 6


def _geld(v: Optional[str]) -> str:
    if v is None:
        return ""
    d = Decimal(v)
    return _fmt_euro(d) if d >= 0 else f"−{_fmt_euro(-d)}"


KONTOARTEN = {"bank": "Bankkonto", "zahlungsdienstleister": "Zahlungsdienstleister", "kasse": "Kassensystem"}


class KontoblattPDF(FPDF):
    def __init__(self, firmenname: str, anschrift: str, zeilen: list[str]):
        super().__init__(orientation="L", unit="mm", format="A4")
        self.firmenname = firmenname
        self.anschrift = anschrift
        self.zeilen = zeilen
        font_dir = _find_dejavu_dir()
        self.add_font("DejaVu", "", str(font_dir / "DejaVuSans.ttf"))
        self.add_font("DejaVu", "B", str(font_dir / "DejaVuSans-Bold.ttf"))
        self.set_auto_page_break(auto=True, margin=15)
        self.add_page()

    def header(self):
        # links Unternehmen, rechts der Titel
        y = self.get_y()
        self.set_font("DejaVu", "B", 11)
        self.cell(0, 7, self.firmenname, new_x="LMARGIN", new_y="NEXT")
        if self.anschrift:
            self.set_font("DejaVu", "", 8)
            self.set_text_color(100, 100, 100)
            self.cell(0, 4, self.anschrift, new_x="LMARGIN", new_y="NEXT")
            self.set_text_color(0, 0, 0)
        unten = self.get_y()
        self.set_xy(self.l_margin, y)
        self.set_font("DejaVu", "B", 14)
        self.cell(0, 7, "Kontoblatt", align="R")
        self.set_y(max(unten, y + 7) + 2)
        self.set_font("DejaVu", "", 9)
        for z in self.zeilen:
            self.cell(0, 5, z, new_x="LMARGIN", new_y="NEXT")
        self.ln(2)
        self.set_draw_color(180, 180, 180)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(3)
        if self.page_no() > 1:
            _kopf(self)

    def footer(self):
        self.set_y(-12)
        self.set_font("DejaVu", "", 8)
        self.set_text_color(150, 150, 150)
        self.cell(0, 5, f"Seite {self.page_no()}", align="C")
        self.set_text_color(0, 0, 0)


def _row(pdf: FPDF, cols: dict, bold: bool = False, fill: bool = False,
         fill_color: tuple = (248, 248, 248)):
    pdf.set_font("DejaVu", "B" if bold else "", 8)
    if fill:
        pdf.set_fill_color(*fill_color)
    for key, breite in COL.items():
        rechts = key in ("einnahme", "ausgabe", "saldo")
        letzte = key == "saldo"
        pdf.cell(breite, ROW_H, cols.get(key, ""), border=0, fill=fill,
                 align="R" if rechts else "L",
                 new_x="LMARGIN" if letzte else "RIGHT", new_y="NEXT" if letzte else "TOP")


def _kopf(pdf: FPDF):
    _row(pdf, {
        "datum": "Datum", "belegnr": "Beleg-Nr.", "beschreibung": "Beschreibung",
        "kategorie": "Kategorie", "zahlung": "Zahlung",
        "einnahme": "Einnahme", "ausgabe": "Ausgabe", "saldo": "Kontostand",
    }, bold=True, fill=True, fill_color=(220, 220, 220))
    pdf.set_draw_color(200, 200, 200)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())


def _zeitraum(blatt: dict) -> str:
    """Immer von–bis: ohne Bis-Datum gilt heute (Buchungen in der Zukunft gibt es nicht),
    ohne Von-Datum (kein Anfangsbestand) die erste Bewegung."""
    von = blatt.get("von") or (blatt["zeilen"][0]["datum"] if blatt["zeilen"] else None)
    bis = blatt.get("bis") or date.today().isoformat()
    return f"{_fmt_datum(von)} bis {_fmt_datum(bis)}" if von else f"bis {_fmt_datum(bis)}"


def erstelle_kontoblatt_pdf(firmenname: str, blatt: dict, iban: Optional[str] = None,
                            anschrift: str = "") -> bytes:
    konto = f"Konto: {blatt['name']} ({KONTOARTEN.get(blatt.get('kontoart'), blatt.get('kontoart') or '')})"
    if iban:
        konto += f" · IBAN {iban}"
    zeilen = [konto, f"Zeitraum: {_zeitraum(blatt)}"]
    if blatt.get("anfangsbestand_fehlt"):
        zeilen.append("Ohne Anfangsbestand – Bewegungen ohne Kontostand")
    pdf = KontoblattPDF(firmenname, anschrift, zeilen)
    _kopf(pdf)

    if blatt.get("anfangsstand") is not None:
        _row(pdf, {"datum": _fmt_datum(blatt["von"]) if blatt.get("von") else "",
                   "beschreibung": "Anfangsbestand", "saldo": _geld(blatt["anfangsstand"])}, bold=True)

    sum_ein = Decimal("0")
    sum_aus = Decimal("0")
    for i, z in enumerate(blatt["zeilen"]):
        if z["einnahme"]:
            sum_ein += Decimal(z["einnahme"])
        if z["ausgabe"]:
            sum_aus += Decimal(z["ausgabe"])
        _row(pdf, {
            "datum":        _fmt_datum(z["datum"]),
            "belegnr":      (z["belegnr"] or "")[:14],
            "beschreibung": (z["beschreibung"] or "")[:52],
            "kategorie":    (z["kategorie"] or "")[:27],
            "zahlung":      (z["zahlungsart"] or "")[:10],
            "einnahme":     _geld(z["einnahme"]),
            "ausgabe":      _geld(z["ausgabe"]),
            "saldo":        _geld(z["saldo"]),
        }, fill=i % 2 == 0)

    if not blatt["zeilen"]:
        pdf.set_font("DejaVu", "", 8)
        pdf.set_text_color(120, 120, 120)
        pdf.cell(0, ROW_H, "Keine Bewegungen im Zeitraum.", new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0, 0, 0)

    pdf.set_draw_color(200, 200, 200)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    links = sum(COL[k] for k in ("datum", "belegnr", "beschreibung", "kategorie", "zahlung"))
    pdf.set_font("DejaVu", "B", 8)
    pdf.set_fill_color(235, 245, 255)
    pdf.cell(links, ROW_H, "  Summe / Endbestand" if blatt.get("endstand") is not None else "  Summe",
             fill=True)
    pdf.cell(COL["einnahme"], ROW_H, _fmt_euro(sum_ein), align="R", fill=True)
    pdf.cell(COL["ausgabe"], ROW_H, _fmt_euro(sum_aus), align="R", fill=True)
    pdf.cell(COL["saldo"], ROW_H, _geld(blatt.get("endstand")), align="R", fill=True,
             new_x="LMARGIN", new_y="NEXT")

    return bytes(pdf.output())
