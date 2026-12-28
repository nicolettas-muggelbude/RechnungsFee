"""
Basis-Klasse für Rechnungs-PDFs (DIN 5008 / §14 UStG).

Unterklassen implementieren:
  _render_positionen()    Positionstabelle; muss self._sum_x/_sum_lbl_w/_sum_val_w setzen
  _render_zahlungsblock() Zahlungshinweis / Bezahldaten-Block

Optional überschreibbar:
  _render_nach_titel()    Inhalte zwischen Titel und Tabelle (z.B. Anrede in Vorlage 1)

Klassenattribute für Vorlage-Anpassungen:
  _faellig_label          Label für Fälligkeitsdatum
  _ln_nach_positionen     Abstand Positionen → Summenblock
  _ln_nach_summen         Abstand Summenblock → §19-Hinweis
  _ln_nach_19             Abstand §19-Hinweis → Zahlungsblock
"""

import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from fpdf import FPDF
from utils.dokument_adressen import adressfeld_adresse, adresszeilen_weitere_adresse, lieferzeile_adresse
from utils.logo import logo_datei
from utils.pdf_shared import build_hr_zeile, embed_unterschrift
from utils.kontoinhaber import abweichender_kontoinhaber

_STANDARDTEXT_TYP_SUFFIX = {
    "Angebot": "_angebot", "Auftrag": "_auftrag",
    "Proforma": "_proforma", "Lieferschein": "_lieferschein",
}


def _standardtext(unt: dict, feld: str, dokument_typ: str) -> str:
    """Issue #368: liefert den Standard-Einleitungs-/Schlusstext für den jeweiligen
    Dokumenttyp aus dem Unternehmens-Snapshot-Dict. Rechnung/Gutschrift/Storno nutzen das
    unpräfigierte Basisfeld (feld selbst), die vier optionalen Dokumenttypen ihr eigenes -
    bewusst KEIN Fallback auf den Rechnung-Text wenn das typspezifische Feld leer ist, sonst
    würde ein leer gelassenes Angebots-Feld fälschlich den Rechnungstext übernehmen (genau
    das ursprüngliche Problem aus Issue #368)."""
    if dokument_typ == "Abschlagsrechnung":
        # Issue #609: eigener Text, leer (oder Snapshot von vorher ohne Schlüssel) = Text der
        # Rechnung - so bleiben bestehende Abschlagsrechnungen unverändert
        return (unt.get(f"{feld}_abschlag") or "").strip() or (unt.get(feld) or "").strip()
    suffix = _STANDARDTEXT_TYP_SUFFIX.get(dokument_typ, "")
    return (unt.get(f"{feld}{suffix}") or "").strip()


def steuerfrei_4_hinweis(schluessel: str | None) -> str:
    """Issue #492: Hinweis auf die Steuerbefreiung nach § 4 UStG (Rechnung und E-Rechnung BT-120).
    Schlüssel aus dem Absender-Snapshot; fehlt er, bleibt der allgemeine Hinweis."""
    from api.schemas import STEUERBEFREIUNGEN_4
    paragraph = STEUERBEFREIUNGEN_4.get(schluessel or "")
    return f"Steuerfreie Leistung nach {paragraph}." if paragraph else "Steuerfreie Leistung nach § 4 UStG."


def dokument_text(r, unt: dict, feld: str) -> str:
    """Einleitungs-/Schlusstext eines Dokuments: eigener Text, sonst der Standard des Dokumenttyps.
    Eingangsrechnungen bilden das Dokument des Lieferanten ab - die eigenen Standardtexte
    („Vielen Dank für Ihren Auftrag …“) gehören dort nicht hinein (Issue #504)."""
    eigener = (getattr(r, feld, None) or "").strip()
    if eigener or getattr(r, "typ", None) == "eingang":
        return eigener
    dokument_typ = getattr(r, "dokument_typ", "Rechnung") or "Rechnung"
    return _standardtext(unt, feld, dokument_typ)


def ohne_ust_spalte(unt: dict, r) -> bool:
    """Issue #586: Ausgangsdokument eines Kleinunternehmers (§ 19 UStG) - keine Spalte „USt %“.
    Maßgeblich ist der Status im Absender-Snapshot (bzw. in den aktuellen Stammdaten)."""
    return bool(unt.get("ist_kleinunternehmer")) and getattr(r, "typ", "ausgang") == "ausgang"


def art_nr_spalte(unt: dict, positionen) -> bool:
    """Issue #562: Spalte „Art.-Nr.“ anzeigen? Über den Schalter in Einstellungen →
    Rechnungsvorlagen, sobald mindestens eine Position einen Artikel hat. Snapshots finalisierter
    Dokumente ohne den Schlüssel (vor #562) behalten das alte Verhalten: Spalte nur, wenn ein
    Artikel einen eigenen Eintrag im Feld Artikelcode hat (Issue #169)."""
    if "pdf_artikelnummer" in unt:
        return bool(unt.get("pdf_artikelnummer")) and any(getattr(p, "artikel", None) for p in positionen)
    return any(getattr(p, "artikel", None) and p.artikel.artikelcode for p in positionen)


def pos_datum_spalten(unt: dict, vorlage1: bool) -> tuple[bool, bool]:
    """Issue #594: Spalten „Pos.“ und „Datum“ (in dieser Reihenfolge) - in beiden Vorlagen über die
    Schalter in Einstellungen → Rechnungsvorlagen. Snapshots finalisierter Dokumente ohne den
    Schlüssel pdf_positionsdatum (vor #594) behalten das alte Verhalten: „Sandra grün“ zeigt beide
    Spalten immer, die Standardvorlage „Pos.“ nach Schalter und kein Datum."""
    if "pdf_positionsdatum" in unt:
        return bool(unt.get("pdf_positionsnummern")), bool(unt.get("pdf_positionsdatum"))
    if vorlage1:
        return True, True
    return bool(unt.get("pdf_positionsnummern")), False


def positionsdatum(pos, r) -> str:
    """Issue #594: Datum in der Spalte „Datum“ - eigenes Leistungsdatum der Position, sonst
    Leistungsbeginn des Dokuments, sonst Rechnungsdatum."""
    d = getattr(pos, "leistungsdatum", None) or getattr(r, "leistung_von", None) or r.datum
    return _iso_zu_de(str(d))


def art_nr_anzeige(pos, unt: dict) -> str:
    """Issue #562: Inhalt der Spalte „Art.-Nr.“ - der eigene Eintrag im Feld Artikelcode, sonst
    (nur mit dem neuen Schalter) der automatisch vergebene Code ART-#### (DB-Feld artikelnummer)."""
    artikel = getattr(pos, "artikel", None)
    if artikel is None:
        return ""
    eigener = (artikel.artikelcode or "").strip()
    if eigener or "pdf_artikelnummer" not in unt:
        return eigener
    return artikel.artikelnummer or ""


def absender_name(unt: dict) -> str:
    """Issue #558: Name des Ausstellers - Firmenname, sonst Vor- und Nachname (Freiberufler
    ohne Firmenbezeichnung). Bisher nahm die Absenderzeile nur den Firmennamen."""
    return (unt.get("firmenname") or "").strip() or " ".join(
        filter(None, [(unt.get("vorname") or "").strip(), (unt.get("nachname") or "").strip()])
    )


ANREDE_STANDARD = "Hallo {vorname} {nachname},"
ANREDE_FALLBACK_STANDARD = "Hallo,"
# Finalisierte Dokumente mit einem Snapshot von vor Issue #440 kennen den Schlüssel
# "anrede_text" nicht - dort bleibt die damals fest eingebaute Anrede erhalten (GoBD).
_ANREDE_VOR_440 = "Hallo {vorname},"

_ANREDE_ANSPRACHE = {"herr": "Herr", "frau": "Frau"}
_ANREDE_SEHR_GEEHRTE = {"herr": "Sehr geehrter Herr", "frau": "Sehr geehrte Frau"}


def anrede_zeile(r, unt: dict, nur_wenn_konfiguriert: bool = False) -> str:
    """Issue #440: Anrede-Zeile vor dem Einleitungstext.

    Reihenfolge: eigene Anrede am Kunden > globaler Anrede-Satz > Standard.
    Platzhalter: {vorname} {nachname} {firma} {anrede} (Herr/Frau) und {sehr_geehrte}
    ("Sehr geehrter Herr"/"Sehr geehrte Frau", bei divers/ohne Angabe geschlechtsneutral
    "Guten Tag {vorname}"). Bleibt ein benutzter Personen-Platzhalter leer (kein Name, oder
    {anrede} ohne Herr/Frau), greift die Ersatzanrede statt eines halben Satzes.
    nur_wenn_konfiguriert: Vorlage 0 zeigt die Anrede nur, wenn etwas eingestellt ist.
    Bewusst str.replace statt str.format (unbekannte {…} bleiben stehen, kein KeyError).
    Eingangsrechnungen: keine Anrede - das Dokument stammt vom Lieferanten (Issue #504).
    """
    if r.typ == "eingang":
        return ""
    partner = getattr(r, "kunde", None) if r.typ == "ausgang" else getattr(r, "lieferant", None)
    if "anrede_text" in unt:
        individuell = (getattr(partner, "anrede_individuell", None) or "").strip()
        global_text = (unt.get("anrede_text") or "").strip()
        if nur_wenn_konfiguriert and not individuell and not global_text:
            return ""
        vorlage = individuell or global_text or ANREDE_STANDARD
    else:
        if nur_wenn_konfiguriert:
            return ""
        vorlage = _ANREDE_VOR_440
    fallback = (unt.get("anrede_fallback") or "").strip() or ANREDE_FALLBACK_STANDARD

    vorname  = (getattr(partner, "vorname", None) or "").strip()
    nachname = (getattr(partner, "nachname", None) or "").strip()
    firma    = (getattr(partner, "firmenname", None) or "").strip() or \
               (getattr(r, "partner_freitext", None) or "").strip()
    geschlecht = (getattr(partner, "anrede", None) or "").strip().lower()
    werte = {
        "{vorname}":     vorname,
        "{nachname}":    nachname,
        "{firma}":       firma,
        "{anrede}":      _ANREDE_ANSPRACHE.get(geschlecht, ""),
        "{sehr_geehrte}": _ANREDE_SEHR_GEEHRTE.get(geschlecht) or f"Guten Tag {vorname}".strip(),
    }

    hat_name = bool(vorname or nachname)

    def _unvollstaendig(text: str) -> bool:
        benutzt = [p for p in werte if p in text]
        return (any(p in benutzt for p in ("{vorname}", "{nachname}", "{sehr_geehrte}")) and not hat_name) \
            or ("{anrede}" in benutzt and not werte["{anrede}"]) \
            or ("{firma}" in benutzt and not firma)

    def _ersetzen(text: str) -> str:
        for p, w in werte.items():
            text = text.replace(p, w)
        # Leerer Vor- oder Nachname hinterlässt sonst doppelte Leerzeichen / " ,"
        text = re.sub(r" {2,}", " ", text)
        text = re.sub(r" +([,.!])", r"\1", text)
        return text.strip()

    if _unvollstaendig(vorlage):
        # Die Ersatzanrede darf selbst Platzhalter tragen (z. B. „Moin {firma}“ für Firmenkunden
        # ohne Ansprechpartner) – wurde bis v0.7.10 roh mit „{firma}“ gedruckt. Fehlt auch dafür
        # ein Wert, bleibt nur der neutrale Standard.
        if _unvollstaendig(fallback):
            return ANREDE_FALLBACK_STANDARD
        return _ersetzen(fallback)
    return _ersetzen(vorlage)


# ---------------------------------------------------------------------------
# Konstanten
# ---------------------------------------------------------------------------

GRAU_HELL   = (245, 246, 248)
GRAU_RAND   = (210, 213, 220)
TEXT_GRAU   = (110, 115, 125)
TEXT_DUNKEL = (20, 24, 35)

L_MARGIN    = 20
R_MARGIN    = 15
PAGE_W      = 210
NUTZ_W      = PAGE_W - L_MARGIN - R_MARGIN   # 175 mm

ADRESS_Y      = 45.0
HEADER_LINE_Y = 43.0
# Issue #667: DIN 5008 Form B – das Anschriftfeld reicht von 45 bis 90 mm, der Text beginnt
# frühestens auf Höhe der Betreffzeile (98,46 mm). Vorher begann er 10 mm unter der letzten
# Adresszeile (bei drei Zeilen ≈ 78 mm) und war im Fenster des Umschlags zu sehen.
TEXT_START_Y  = 98.5

# Issue #667 (Markus3089): Falzmarken für DIN-lang-Umschläge (Form B: 105 und 210 mm) und
# Lochmarke (Blattmitte 148,5 mm), kurze Striche am linken Rand, nur auf der ersten Seite
FALZMARKEN_Y = (105.0, 210.0)
LOCHMARKE_Y  = 148.5


def zeichne_falzmarken(pdf, unt: dict) -> None:
    """Falz- und Lochmarken, wenn pdf_falzmarken gesetzt ist (Snapshots ohne Schlüssel: aus)."""
    if not unt.get("pdf_falzmarken") or pdf.page_no() != 1:
        return
    breite_alt = pdf.line_width
    pdf.set_draw_color(*TEXT_GRAU)
    pdf.set_line_width(0.2)
    for y in FALZMARKEN_Y:
        pdf.line(4, y, 9, y)
    pdf.line(4, LOCHMARKE_Y, 11, LOCHMARKE_Y)
    pdf.set_line_width(breite_alt)

BLOCK_X = L_MARGIN + 95
BLOCK_W = PAGE_W - R_MARGIN - BLOCK_X

# Absenderblock oben rechts (Rechnungsvorlagen + Mahnung): Zeilenabstand der kleinen Zeilen
KOPF_ZEILE_H       = 4.0
KOPF_ZEILE_MIN_H   = 3.4   # 8-pt-Schrift bleibt bei diesem Abstand gut lesbar
KOPF_LUFT_ZU_LINIE = 1.5


def kopf_zeilenabstand(top: float, namens_hoehe: float, anzahl_kleine_zeilen: int) -> float:
    """Issue #623: Mit Firma, Inhaber, Berufsbezeichnung, Anschrift, Telefon, E-Mail und Web
    reichte der Absenderblock bis 44 mm und damit über die Trennlinie bei 43 mm. Passen die
    kleinen Zeilen mit dem üblichen Abstand nicht mehr darüber, rücken sie enger zusammen -
    bei weniger Angaben bleibt das Bild wie bisher. Trennlinie und Adressfeld bleiben an ihrer
    festen Position (Anschriftfeld nach DIN 5008)."""
    if anzahl_kleine_zeilen <= 0:
        return KOPF_ZEILE_H
    platz = HEADER_LINE_Y - KOPF_LUFT_ZU_LINIE - top - namens_hoehe
    return max(KOPF_ZEILE_MIN_H, min(KOPF_ZEILE_H, platz / anzahl_kleine_zeilen))

FOOTER_H = 28.0


# ---------------------------------------------------------------------------
# Issue #673: lange Angaben (z. B. 41-stelliger Firmenname) in Kopf, Absenderzeile und
# Fußzeile einpassen statt über die Nachbarspalte zu schreiben. Erst die Schrift bis zu einer
# Untergrenze verkleinern, danach umbrechen bzw. (einzeilige Absenderzeile) kürzen. Was passt,
# bleibt exakt wie bisher.
# ---------------------------------------------------------------------------

def schrift_einpassen(pdf, text: str, breite: float, stil: str, groesse: float,
                      minimum: float) -> tuple[float, list[str]]:
    """Schriftgröße (≤ groesse, ≥ minimum), mit der text in breite passt, und die Zeilen dazu.
    Passt er auch mit minimum nicht, wird an Leerzeichen umgebrochen. Setzt die Schrift.
    breite ist die Zellenbreite; der Innenabstand der Zelle (c_margin) wird abgezogen."""
    breite -= 2 * pdf.c_margin
    pdf.set_font("DejaVu", stil, groesse)
    w = pdf.get_string_width(text)
    if w <= breite:
        return groesse, [text]
    g = max(minimum, groesse * breite / w * 0.995)
    pdf.set_font("DejaVu", stil, g)
    if pdf.get_string_width(text) <= breite:
        return g, [text]
    zeilen, akt = [], ""
    for wort in text.split():
        probe = f"{akt} {wort}".strip()
        if akt and pdf.get_string_width(probe) > breite:
            zeilen.append(akt)
            akt = wort
        else:
            akt = probe
    if akt:
        zeilen.append(akt)
    return g, zeilen


def einzeilig_einpassen(pdf, text: str, breite: float, stil: str, groesse: float, minimum: float) -> str:
    """Wie schrift_einpassen, aber immer eine Zeile: reicht minimum nicht, wird mit „…“ gekürzt."""
    _, zeilen = schrift_einpassen(pdf, text, breite, stil, groesse, minimum)
    breite -= 2 * pdf.c_margin
    if len(zeilen) == 1 and pdf.get_string_width(text) <= breite:
        return text
    while text and pdf.get_string_width(text + "…") > breite:
        text = text[:-1]
    return text.rstrip() + "…"


def absenderzeile(pdf, unt: dict) -> None:
    """Kleine Absenderzeile über dem Anschriftfeld (90 mm breit, DIN 5008)."""
    teile = list(filter(None, [
        absender_name(unt),  # Issue #558
        f"{unt.get('strasse', '')} {unt.get('hausnummer', '')}".strip(),
        f"{unt.get('plz', '')} {unt.get('ort', '')}".strip(),
    ]))
    pdf.set_text_color(*TEXT_GRAU)
    text = "  ·  ".join(teile)
    _, zeilen = schrift_einpassen(pdf, text, 90, "", 6.5, 5.0)
    if len(zeilen) > 1:  # vor dem Kürzen erst engere Trenner
        text = " · ".join(teile)
        _, zeilen = schrift_einpassen(pdf, text, 90, "", 6.5, 5.0)
        if len(zeilen) > 1 and len(teile) > 1:
            # Reicht auch das nicht, wird der Name gekürzt – Straße und Ort bleiben vollständig
            rest = " · " + " · ".join(teile[1:])
            frei = 90 - 2 * pdf.c_margin - pdf.get_string_width(rest)
            name = teile[0]
            while name and pdf.get_string_width(name + "…") > frei:
                name = name[:-1]
            text = (name.rstrip() + "…" if name else "") + rest
    text = einzeilig_einpassen(pdf, text, 90, "", 6.5, 5.0)
    pdf.set_xy(L_MARGIN, ADRESS_Y)
    pdf.cell(90, 4.5, text)
    pdf.set_font("DejaVu", "", 6.5)
    pdf.set_draw_color(*GRAU_RAND)
    pdf.line(L_MARGIN, ADRESS_Y + 5, L_MARGIN + 90, ADRESS_Y + 5)


EMP_ZEILE_H = 5.5


def empfaenger_zeilen_setzen(pdf, zeilen: list[str], top: float) -> float:
    """Empfängeranschrift im Adressfeld (90 mm). Zu lange Zeilen (z. B. Firmenname) werden erst
    leicht verkleinert, dann an Leerzeichen umgebrochen statt in die Datumsspalte zu laufen
    (Issue #694). Erste Zeile fett, auch ihre Fortsetzung. Gibt das y danach zurück."""
    y = top
    pdf.set_text_color(*TEXT_DUNKEL)
    for i, zeile in enumerate(zeilen):
        stil = "B" if i == 0 else ""
        groesse, teile = schrift_einpassen(pdf, zeile, 90, stil, 9.5, 8.5)
        for teil in teile:
            pdf.set_font("DejaVu", stil, groesse)
            pdf.set_xy(L_MARGIN, y)
            pdf.cell(90, EMP_ZEILE_H, teil)
            y += EMP_ZEILE_H
    return y


def kopf_namenszeilen(pdf, unt: dict, top: float) -> float:
    """Firmen- und Inhabername oben rechts im Absenderblock. Gibt das y danach zurück."""
    firmenname = unt.get("firmenname") or ""
    inhaber = " ".join(filter(None, [unt.get("vorname") or "", unt.get("nachname") or ""]))
    y = top
    pdf.set_text_color(*TEXT_DUNKEL)
    _, zeilen = schrift_einpassen(pdf, firmenname or inhaber or "RechnungsFee", BLOCK_W, "B", 10, 8)
    zeile_h = 5.5 if len(zeilen) == 1 else 4.3
    for z in zeilen:
        pdf.set_xy(BLOCK_X, y)
        pdf.cell(BLOCK_W, zeile_h, z, align="L")
        y += zeile_h
    if firmenname and inhaber:
        pdf.set_xy(BLOCK_X, y)
        pdf.cell(BLOCK_W, 4.5, einzeilig_einpassen(pdf, inhaber, BLOCK_W, "", 9, 7), align="L")
        y += 4.5
    return y


def kopf_kleine_zeile(pdf, y: float, zeile_h: float, text: str) -> None:
    """Anschrift/Kontakt im Absenderblock (8 pt, notfalls kleiner bzw. gekürzt)."""
    pdf.set_xy(BLOCK_X, y)
    pdf.cell(BLOCK_W, zeile_h, einzeilig_einpassen(pdf, text, BLOCK_W, "", 8, 6.5), align="L")
    pdf.set_font("DejaVu", "", 8)


def fusszeilen_spalte(pdf, x: float, start_y: float, breite: float, zeilen: list[str],
                      erste_fett: bool = False, lh: float = 3.8) -> None:
    """Eine Spalte der Fußzeile; zu lange Zeilen werden kleiner gesetzt und notfalls umgebrochen."""
    y = start_y
    for i, z in enumerate(zeilen):
        if not z:
            continue
        fett = erste_fett and i == 0
        _, teile = schrift_einpassen(pdf, z, breite, "B" if fett else "", 7.5 if fett else 7, 6 if fett else 5.5)
        for teil in teile:
            pdf.set_xy(x, y)
            pdf.cell(breite, lh, teil)
            y += lh
    pdf.set_font("DejaVu", "", 7)


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def _md(text: str) -> str:
    """Konvertiert Standard-Markdown zu fpdf2-Syntax.
    *kursiv* → __kursiv__  (fpdf2 nutzt __ statt *)
    **fett** bleibt unverändert (Lookahead/Lookbehind schützt Doppel-Sternchen).
    """
    return re.sub(r'(?<!\*)\*(?!\*)([^*\n]+?)(?<!\*)\*(?!\*)', r'__\1__', text)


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
    raise FileNotFoundError(
        "DejaVu-Fonts nicht gefunden. Bitte 'fonts-dejavu-core' installieren "
        "(sudo apt install fonts-dejavu-core)."
    )


def _fmt_euro(val: Any) -> str:
    try:
        n = float(str(val))
    except (ValueError, TypeError):
        n = 0.0
    sign = "-" if n < 0 else ""
    formatted = f"{abs(n):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sign}{formatted} €"


def _fmt_abzug(val: Any, strich: str = "-") -> str:
    """Rabattzeile: „- 9,99 €“. In einer Gutschrift (negative Beträge) ist der Rabatt negativ und
    erhöht den Betrag Richtung null – dann „+ 9,99 €“ statt „- -9,99 €“."""
    try:
        n = Decimal(str(val))
    except Exception:
        n = Decimal("0")
    return f"+ {_fmt_euro(-n)}" if n < 0 else f"{strich} {_fmt_euro(n)}"


def _fmt_zahl(val: Any) -> str:
    """Menge oder Prozentwert im deutschen Format ohne überflüssige Nachkommastellen:
    1.5 → "1,5", 10.00 → "10", 1250 → "1.250", -1.5 → "-1,5".
    Format "f" statt str(), weil normalize() glatte Zehner als Exponent liefert (10 → "1E+1")."""
    normalisiert = Decimal(str(val)).normalize()
    return f"{normalisiert:,f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_ust_satz(satz: Any) -> str:
    """19.00 → "19", 7.00 → "7", 7.80 → "7,8", 10.00 → "10" – analog zu zugferd.py::_ust_satz(),
    aber mit deutschem Komma für die PDF-Anzeige. Issue #406: int(pos.ust_satz) kappte bei eigenen
    Steuersätzen mit Nachkommastelle (z.B. 7,8 % Pauschalierung §24 UStG) die Dezimalstelle,
    obwohl Berechnung/Speicherung korrekt waren - reiner Anzeigefehler in der PDF-Positionszeile."""
    return _fmt_zahl(Decimal(str(satz)).quantize(Decimal("0.01")))


def _iso_zu_de(iso: str) -> str:
    try:
        y, m, d = str(iso)[:10].split("-")
        return f"{d}.{m}.{y}"
    except Exception:
        return str(iso)


def _ust_aufschluesselung(positionen) -> list[tuple[Decimal, Decimal, Decimal]]:
    """Gruppiert Positionen nach USt-Satz. Gibt [(satz, netto_sum, ust_sum), ...] zurück.
    Decimal statt float (Issue: TypeError bei gemischten USt-Sätzen, ust_sum * _s mit
    _s als Decimal-Vorzeichen in _render_summenblock) – auch sonst Projektkonvention
    für Geldbeträge (keine floats, siehe CLAUDE.md).
    Gruppierungs-Key ist der normalisierte Satz (19.00 → 19, 7.80 → 7.8), nicht int(satz)
    (Issue #406-Nebenfund): mit int() als Key hätten zwei Sätze, die zufällig auf denselben
    Integer abschneiden (z.B. 7,8 % und das gesetzliche 7 % auf derselben Rechnung), ihre
    Summen unbemerkt in einen gemeinsamen Bucket zusammengerechnet."""
    netto_by: dict[Decimal, Decimal] = {}
    ust_by:   dict[Decimal, Decimal] = {}
    for pos in positionen:
        satz  = Decimal(str(pos.ust_satz)).quantize(Decimal("0.01")).normalize()
        # pos.brutto/pos.ust_betrag sind bereits fertige Positionssummen (Einzelpreis x Menge,
        # nach Positionsrabatt) - keine Stückpreise, keine Multiplikation mit Menge mehr (Issue #332).
        netto_eff = Decimal(str(pos.brutto)) - Decimal(str(pos.ust_betrag))
        netto_by[satz] = netto_by.get(satz, Decimal("0")) + netto_eff
        ust_by[satz]   = ust_by.get(satz, Decimal("0"))   + Decimal(str(pos.ust_betrag))
    return sorted([(s, netto_by[s], ust_by[s]) for s in netto_by], key=lambda x: x[0])


def hat_positionsrabatt(pos) -> bool:
    return bool(getattr(pos, "rabatt_betrag", None)) or (getattr(pos, "rabatt_prozent", None) or Decimal("0")) > 0


def rabatt_spalte(unt: dict, r) -> bool:
    """Issue #713: eigene Spalte „Rabatt“, Betragsspalte nach Rabatt - nur wenn eine Position
    Rabatt hat, nie auf dem Lieferschein. Snapshots ohne den Schlüssel (vor #713 finalisiert)
    behalten die alte Darstellung mit Rabatt-Unterzeile."""
    if not unt.get("rabatt_spalte") or getattr(r, "dokument_typ", "Rechnung") == "Lieferschein":
        return False
    return any(hat_positionsrabatt(p) for p in r.positionen if not ist_abschlag_abzug(p))


def rabatt_anzeige(pos) -> str:
    """Inhalt der Spalte „Rabatt“: „10 %“ bzw. „30,00 €“, leer ohne Rabatt."""
    betrag = getattr(pos, "rabatt_betrag", None)
    if betrag:
        return _fmt_euro(abs(Decimal(str(betrag))))
    prozent = getattr(pos, "rabatt_prozent", None) or Decimal("0")
    return f"{_fmt_zahl(prozent)} %" if prozent > 0 else ""


def positions_ersparnis(r, ist_netto: bool) -> Decimal:
    """Issue #713: Summe der Positionsrabatte (vor − nach Rabatt) in der Eingaberichtung,
    Vorzeichen wie die Positionen (Gutschrift negativ)."""
    summe = Decimal("0")
    for p in r.positionen:
        if ist_abschlag_abzug(p) or not hat_positionsrabatt(p):
            continue
        vor = Decimal(str(p.netto)) * Decimal(str(p.menge))
        nach = Decimal(str(p.brutto)) - (Decimal(str(p.ust_betrag)) if ist_netto else Decimal("0"))
        summe += vor - nach
    return summe.quantize(Decimal("0.01"))


def ist_abschlag_abzug(pos) -> bool:
    """Issue #600: automatisch erzeugte Abzugszeile einer verrechneten Abschlagsrechnung - steht
    im PDF nicht in der Positionstabelle, sondern im Summenblock der Schlussrechnung."""
    return bool(getattr(pos, "abschlag_rechnung_id", None))


def abschlag_abzuege(positionen) -> list[dict]:
    """Issue #600: Abzüge je verrechneter Abschlagsrechnung als positive Beträge
    {bezeichnung, netto, ust, brutto, ust_je_satz: [(satz, ust)]}. Nach § 14 Abs. 5 Satz 2 UStG
    (UStAE 14.8 Abs. 7) sind in der Endrechnung die gezahlten Entgelte UND die darauf
    entfallenden Steuerbeträge abzusetzen - bisher stand nur der Steuersatz in der Zeile.
    Noch nicht bezahlte Abschläge (Markierungszeile mit 0 €) erscheinen nicht."""
    gruppen: dict[int, dict] = {}
    for pos in positionen:
        if not ist_abschlag_abzug(pos):
            continue
        ust = -Decimal(str(pos.ust_betrag or 0))
        brutto = -Decimal(str(pos.brutto or 0))
        ab = getattr(pos, "abschlag_rechnung", None)
        g = gruppen.setdefault(pos.abschlag_rechnung_id, {
            "bezeichnung": _abschlag_bezeichnung(pos),
            "nummer": getattr(ab, "rechnungsnummer", None), "datum": getattr(ab, "datum", None),
            "netto": Decimal("0"), "ust": Decimal("0"),
            "brutto": Decimal("0"), "ust_satz": {},
        })
        g["netto"] += brutto - ust
        g["ust"] += ust
        g["brutto"] += brutto
        satz = Decimal(str(pos.ust_satz or 0)).quantize(Decimal("0.01")).normalize()
        g["ust_satz"][satz] = g["ust_satz"].get(satz, Decimal("0")) + ust
    ergebnis = []
    for g in gruppen.values():
        if g["brutto"] == 0:
            continue
        g["ust_je_satz"] = sorted((s, u) for s, u in g.pop("ust_satz").items() if s > 0)
        ergebnis.append(g)
    return ergebnis


def _abschlag_bezeichnung(pos) -> str:
    ab = getattr(pos, "abschlag_rechnung", None)
    nr = getattr(ab, "rechnungsnummer", None) if ab is not None else None
    if not nr:
        return pos.beschreibung or "Abschlagsrechnung"
    datum = getattr(ab, "datum", None)
    return f"Abschlagsrechnung {nr}" + (f" vom {_iso_zu_de(datum)}" if datum else "")


def _person_bezeichnung(rechtsform: str) -> str:
    rf = (rechtsform or "").lower()
    if any(k in rf for k in ("gmbh", "ug", "ag", "se", "kgaa", "eg")):
        return "GF:"
    if any(k in rf for k in ("gbr", "ohg", "kg", "partg")):
        return "GS:"
    return "Inh.:"


def _logo_abmessungen(pfad: str, max_h: float = 25.0, max_w: float = 55.0) -> tuple[float, float]:
    try:
        from PIL import Image as PilImage
        with PilImage.open(pfad) as img:
            px_w, px_h = img.size
        h = max_h
        w = h * px_w / px_h
        if w > max_w:
            w = max_w
            h = w * px_h / px_w
        return round(w, 2), round(h, 2)
    except Exception:
        return 0.0, 0.0


def _adresszeilen(obj) -> list[str]:
    if obj is None:
        return []
    zeilen: list[str] = []
    firma    = (getattr(obj, "firmenname", None) or "").strip()
    vorname  = (getattr(obj, "vorname",    None) or "").strip()
    nachname = (getattr(obj, "nachname",   None) or "").strip()
    person   = " ".join(filter(None, [vorname, nachname]))
    # Issue #720: optionale Zeile direkt unter dem Namen (Abteilung, Einrichtung), nur beim Kunden
    zusatz   = (getattr(obj, "adresszusatz", None) or "").strip()
    if firma:
        zeilen.append(firma)
        if zusatz:
            zeilen.append(zusatz)
        if person:
            zeilen.append(person)
    else:
        zeilen.extend(filter(None, [person, zusatz]))
    z_hd = (getattr(obj, "z_hd", None) or "").strip()
    if z_hd:
        zeilen.append(f"z.Hd. {z_hd}")
    strasse = getattr(obj, "strasse",    None) or ""
    hausnr  = getattr(obj, "hausnummer", None) or ""
    if strasse:
        zeilen.append(f"{strasse} {hausnr}".strip())
    plz = getattr(obj, "plz", None) or ""
    ort = getattr(obj, "ort", None) or ""
    if plz or ort:
        zeilen.append(f"{plz} {ort}".strip())
    land = (getattr(obj, "land", None) or "DE").upper()
    if land != "DE":
        zeilen.append(land)
    return zeilen


# ---------------------------------------------------------------------------
# Basisklasse
# ---------------------------------------------------------------------------

class RechnungPDFBase(FPDF):

    _faellig_label      = "Fällig bis"
    _ln_nach_positionen = 3
    _ln_nach_summen     = 6
    _ln_nach_19         = 2

    def __init__(self, unternehmen: dict, rechnung,
                 ist_kopie: bool = False, ist_entwurf: bool = False, ist_netto: bool = True):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.set_margins(L_MARGIN, 10, R_MARGIN)
        self.set_auto_page_break(auto=True, margin=FOOTER_H + 4)
        dv_dir = _find_dejavu_dir()
        self.add_font("DejaVu", style="",   fname=str(dv_dir / "DejaVuSans.ttf"))
        self.add_font("DejaVu", style="B",  fname=str(dv_dir / "DejaVuSans-Bold.ttf"))
        if (dv_dir / "DejaVuSans-Oblique.ttf").exists():
            self.add_font("DejaVu", style="I",  fname=str(dv_dir / "DejaVuSans-Oblique.ttf"))
            self.add_font("DejaVu", style="BI", fname=str(dv_dir / "DejaVuSans-BoldOblique.ttf"))
        self._unt         = unternehmen
        self._r           = rechnung
        self._ist_kopie   = ist_kopie
        self._ist_entwurf = ist_entwurf
        self._ist_netto   = ist_netto
        self._druckdatum  = datetime.now().strftime("%d.%m.%Y")
        # Summenblock-Geometrie – wird von _render_positionen() gesetzt
        self._sum_x     = 0.0
        self._sum_lbl_w = 0.0
        self._sum_val_w = 0.0

    # -------------------------------------------------------------------------
    # Seitenumbruch in der Positionstabelle (Issue #462)
    # -------------------------------------------------------------------------

    def _positionshoehe(self, beschreibungen: list[tuple[float, str]], zeilen_h: float,
                        min_h: float, versatz: float, zusatz: float,
                        art_nr: tuple[float, str] | None = None) -> float:
        """Vorab berechnete Höhe einer Positionszeile: die längste mehrzeilige Spalte
        (Beschreibung im aktuellen Font, ggf. Art.-Nr. in ihrer angepassten Schriftgröße),
        mindestens min_h, plus Zusatz (Rabatt-Unterzeile, Abstand)."""
        zeilen = max(
            (len(self.multi_cell(breite, zeilen_h, text or "", align="L", dry_run=True, output="LINES"))
             for breite, text in beschreibungen),
            default=1,
        )
        if art_nr:
            breite, text = art_nr
            basis = self.font_size_pt
            self.set_font_size(self._art_nr_groesse(text, breite))
            zeilen = max(zeilen, len(self.multi_cell(breite, zeilen_h, text or "", align="L",
                                                     dry_run=True, output="LINES")))
            self.set_font_size(basis)
        return max(min_h, versatz + zeilen * zeilen_h) + zusatz

    # Issue #626: lange Artikelnummern (z. B. ART-2026-0023) passen nicht in die Spalte „Art.-Nr.“ -
    # die Schrift wird bis ART_NR_MIN_PT kleiner, erst danach bricht die Nummer um
    ART_NR_MIN_PT = 7.0

    def _art_nr_groesse(self, text: str, breite: float) -> float:
        basis = self.font_size_pt
        verfuegbar = breite - 2 * self.c_margin
        w = self.get_string_width(text or "")
        if w <= verfuegbar:
            return basis
        return max(self.ART_NR_MIN_PT, basis * verfuegbar / w * 0.995)

    def _art_nr_zelle(self, breite: float, h: float, text: str) -> None:
        """Art.-Nr. in die Spalte schreiben (Cursor danach rechts daneben, gleiche Höhe)."""
        basis = self.font_size_pt
        self.set_font_size(self._art_nr_groesse(text, breite))
        self.multi_cell(breite, h, text, new_x="RIGHT", new_y="TOP", align="L")
        self.set_font_size(basis)

    def _umbruch_vor_position(self, hoehe: float, kopf_hoehe: float, vor_umbruch=None) -> bool:
        """Fügt vor einer Position einen Seitenumbruch ein, wenn sie nicht mehr vollständig auf die
        Seite passt - sonst landeten Beträge und Beschreibung auf verschiedenen Seiten (Issue #462:
        Beträge auf Seite 1, Nummer auf Seite 2, Beschreibung auf Seite 3). Eine Position, die
        selbst auf einer leeren Seite keinen Platz hätte, wird nicht verschoben (würde nur eine
        leere Seite erzeugen) und bricht wie bisher innerhalb der Beschreibung um.
        vor_umbruch (optional) läuft noch auf der alten Seite, z. B. um deren Tabellenrahmen zu schließen.
        Gibt True zurück, wenn umgebrochen wurde - der Aufrufer zeichnet dann den Tabellenkopf neu."""
        if self.get_y() + hoehe <= self.page_break_trigger:
            return False
        if hoehe > self.page_break_trigger - ADRESS_Y - kopf_hoehe:
            return False
        if vor_umbruch:
            vor_umbruch()
        self.add_page()  # header() setzt y auf ADRESS_Y
        return True

    # -------------------------------------------------------------------------
    # Header / Footer (identisch in allen Vorlagen)
    # -------------------------------------------------------------------------

    def header(self):
        unt = self._unt
        top = 10.0
        zeichne_falzmarken(self, unt)

        # Issue #454: gespeicherter (ggf. absoluter, systemfremder) Pfad → tatsächliche Datei
        logo = logo_datei(unt.get("logo_pfad"))
        if logo:
            try:
                lw, lh = _logo_abmessungen(str(logo))
                if lw > 0:
                    self.image(str(logo), x=L_MARGIN, y=top, w=lw, h=lh)
            except Exception:
                pass

        strasse  = f"{unt.get('strasse', '')} {unt.get('hausnummer', '')}".strip()
        plz_ort  = f"{unt.get('plz', '')} {unt.get('ort', '')}".strip()
        telefon  = unt.get("telefon") or ""
        email    = unt.get("email") or ""
        webseite = unt.get("webseite") or ""
        berufsbezeichnung = unt.get("berufsbezeichnung") or ""

        y = kopf_namenszeilen(self, unt, top)  # Issue #673

        self.set_font("DejaVu", "", 8)
        self.set_text_color(*TEXT_GRAU)
        kleine_zeilen = list(filter(None, [
            berufsbezeichnung, strasse, plz_ort,
            f"Tel: {telefon}" if telefon else "",
            f"E-Mail: {email}" if email else "",
            f"Web: {webseite}" if webseite else "",
        ]))
        zeile_h = kopf_zeilenabstand(top, y - top, len(kleine_zeilen))  # Issue #623
        for zeile in kleine_zeilen:
            kopf_kleine_zeile(self, y, zeile_h, zeile)
            y += zeile_h

        self.set_draw_color(*GRAU_RAND)
        self.line(L_MARGIN, HEADER_LINE_Y, PAGE_W - R_MARGIN, HEADER_LINE_Y)
        self.set_y(ADRESS_Y)
        self.set_text_color(0, 0, 0)

    def footer(self):
        unt = self._unt
        self.set_y(-FOOTER_H)
        self.set_draw_color(*GRAU_RAND)
        self.line(L_MARGIN, self.get_y(), PAGE_W - R_MARGIN, self.get_y())
        self.ln(1.5)

        self.set_font("DejaVu", "", 7)
        self.set_text_color(*TEXT_GRAU)

        col_w   = NUTZ_W / 3
        lh      = 3.8
        start_y = self.get_y()

        firmenname = unt.get("firmenname") or ""
        vorname    = unt.get("vorname") or ""
        nachname   = unt.get("nachname") or ""
        strasse    = f"{unt.get('strasse', '')} {unt.get('hausnummer', '')}".strip()
        plz_ort    = f"{unt.get('plz', '')} {unt.get('ort', '')}".strip()
        telefon    = unt.get("telefon") or ""
        email      = unt.get("email") or ""
        webseite   = unt.get("webseite") or ""
        ust_id     = unt.get("ust_idnr") or ""
        steuernr   = unt.get("steuernummer") or ""
        iban       = unt.get("iban") or ""
        bic        = unt.get("bic") or ""
        bank       = unt.get("bank_name") or ""

        inhaber_f = " ".join(filter(None, [vorname, nachname])) if firmenname else ""

        def _col(x: float, zeilen: list[str], erste_fett: bool = False):
            fusszeilen_spalte(self, x, start_y, col_w, zeilen, erste_fett, lh)  # Issue #673

        name_zeilen = [firmenname, inhaber_f] if (firmenname and inhaber_f) else [firmenname or inhaber_f]
        _col(L_MARGIN, list(filter(None, name_zeilen + [
            strasse, plz_ort,
            f"Tel: {telefon}" if telefon else "",
            f"E-Mail: {email}" if email else "",
            f"Web: {webseite}" if webseite else "",
        ])), erste_fett=True)

        inhaber      = " ".join(filter(None, [vorname, nachname])) if firmenname else ""
        person_label = _person_bezeichnung(unt.get("rechtsform") or "")
        steuer   = f"USt-ID: {ust_id}" if ust_id else (f"StNr: {steuernr}" if steuernr else "")
        hr_zeile = build_hr_zeile(unt)
        kammer   = unt.get("kammer_mitgliedschaft") or ""
        _col(L_MARGIN + col_w, list(filter(None, [
            f"{person_label} {inhaber}" if inhaber else "",
            steuer, hr_zeile, kammer,
        ])))

        _col(L_MARGIN + 2 * col_w, list(filter(None, [
            bank,
            f"Kontoinhaber: {abweichender_kontoinhaber(unt)}" if abweichender_kontoinhaber(unt) else "",  # Issue #604
            f"IBAN: {iban}" if iban else "",
            f"BIC: {bic}" if bic else "",
            f"Seite {self.page_no()}  ·  {self._druckdatum}",
        ])))

        self.set_text_color(0, 0, 0)

    # -------------------------------------------------------------------------
    # Gemeinsame Render-Methoden
    # -------------------------------------------------------------------------

    def _render_kopf(self) -> tuple[float, float]:
        """Absender-Kurzzeile, Empfänger-Adresse, Metadaten. Gibt (emp_bottom, meta_y) zurück."""
        r   = self._r
        unt = self._unt

        absenderzeile(self, unt)  # Issue #558/#673

        partner_obj = r.kunde if r.typ == "ausgang" else r.lieferant
        freitext    = r.partner_freitext
        # Issue #495: Filiale/Standort im Adressfeld (Empfänger, Rechnungs- bzw. beim Lieferschein Lieferadresse)
        feld_adresse = adressfeld_adresse(r)
        adresszeilen = (adresszeilen_weitere_adresse(feld_adresse, partner_obj) if feld_adresse
                        else _adresszeilen(partner_obj))
        if not adresszeilen and freitext:
            adresszeilen = [freitext]
            strasse = getattr(r, "partner_strasse", None) or ""
            hausnr  = getattr(r, "partner_hausnummer", None) or ""
            plz     = getattr(r, "partner_plz", None) or ""
            ort     = getattr(r, "partner_ort", None) or ""
            land    = (getattr(r, "partner_land", None) or "DE").upper()
            if strasse:
                adresszeilen.append(f"{strasse} {hausnr}".strip())
            if plz or ort:
                adresszeilen.append(f"{plz} {ort}".strip())
            if land != "DE":
                adresszeilen.append(land)

        emp_bottom = empfaenger_zeilen_setzen(self, adresszeilen, ADRESS_Y + 6.5)  # Issue #694

        meta_x   = L_MARGIN + 95
        meta_lbl = 42.0
        meta_val = PAGE_W - R_MARGIN - meta_x - meta_lbl
        meta_y   = ADRESS_Y

        def _meta(lbl: str, val: str, dim: bool = False):
            nonlocal meta_y
            self.set_xy(meta_x, meta_y)
            self.set_font("DejaVu", "", 8)
            self.set_text_color(*TEXT_GRAU)
            self.cell(meta_lbl, 5.5, lbl)
            self.set_font("DejaVu", "" if dim else "B", 8)
            self.set_text_color(*TEXT_GRAU if dim else TEXT_DUNKEL)
            self.cell(meta_val, 5.5, val)
            meta_y += 5.5

        _dok_meta  = getattr(r, "dokument_typ", "Rechnung") or "Rechnung"
        _ist_storno = getattr(r, "storniert", False) and _dok_meta == "Rechnung"
        if _ist_storno:
            _nr_label = "Stornorechnung-Nr."
        else:
            _nr_label = {
                "Angebot":      "Angebotsnr.",
                "Lieferschein": "Lieferscheinnr.",
                "Proforma":     "Proforma-Nr.",
                "Auftrag":      "Auftragsnr.",
                "Gutschrift":   "Gutschriftnr.",
            }.get(_dok_meta, "Rechnungsnummer" if r.typ == "ausgang" else "Eingangsrechn.-Nr.")
        _storno_nr = getattr(r, "storno_rechnungsnummer", None) if _ist_storno else None
        partner_nr = getattr(partner_obj, "kundennummer", None) or getattr(partner_obj, "lieferantennummer", None)
        if partner_nr:
            _meta("Kundennr." if r.typ == "ausgang" else "Lieferantennr.", partner_nr)
        _meta(_nr_label, _storno_nr or r.rechnungsnummer or "—")
        if _ist_storno:
            storno_datum = getattr(r, "storno_datum", None)
            if storno_datum:
                _meta("Stornodatum", _iso_zu_de(str(storno_datum)))
            _meta("Originaldatum", _iso_zu_de(str(r.datum)), dim=True)
        else:
            _datum_label = {
                "Angebot":      "Angebotsdatum",
                "Auftrag":      "Auftragsdatum",
                "Proforma":     "Proformadatum",
                "Lieferschein": "Lieferdatum",
                "Gutschrift":   "Gutschriftdatum",
            }.get(_dok_meta, "Rechnungsdatum")
            _meta(_datum_label, _iso_zu_de(str(r.datum)))
        if r.leistung_von and r.leistung_bis:
            _meta("Leistungszeitraum", f"{_iso_zu_de(str(r.leistung_von))} – {_iso_zu_de(str(r.leistung_bis))}")
        elif r.leistung_von and str(r.leistung_von) != str(r.datum):
            _meta("Leistungsdatum", _iso_zu_de(str(r.leistung_von)))
        if getattr(r, "kunden_bestellnummer", None):
            _meta("Bestellnummer", r.kunden_bestellnummer)
        dokument_typ_meta = getattr(r, "dokument_typ", "Rechnung") or "Rechnung"
        if dokument_typ_meta == "Angebot":
            gueltig_bis = getattr(r, "gueltig_bis", None)
            if gueltig_bis:
                _meta("Gültig bis", _iso_zu_de(str(gueltig_bis)))
        elif r.faellig_am:
            _meta(self._faellig_label, _iso_zu_de(str(r.faellig_am)))
        # Issue #495: Lieferadresse bei Auftrag/Proforma/Rechnung – nicht, wenn sie schon im Adressfeld steht
        la = lieferzeile_adresse(r)
        if la:
            la_zeilen = [z for z in [
                (getattr(la, "name", None) or "").strip(),
                (la.bezeichnung or "").strip(),
                f"z.Hd. {la.z_hd.strip()}" if (la.z_hd or "").strip() else "",
                " ".join(filter(None, [la.strasse, la.hausnummer])),
                " ".join(filter(None, [la.plz, la.ort])),
                la.land.upper() if (la.land or "DE").upper() != "DE" else "",
            ] if z]
            for i, zeile in enumerate(la_zeilen):
                _meta("Lieferadresse" if i == 0 else "", zeile)
        quell_angebot_nr = getattr(r, "_quell_angebot_nr", None)
        if quell_angebot_nr:
            _meta("Angebot", quell_angebot_nr, dim=True)
        quell_auftrag_nr = getattr(r, "_quell_auftrag_nr", None)
        if quell_auftrag_nr:
            _meta("Auftrag", quell_auftrag_nr, dim=True)

        return emp_bottom, meta_y

    def _render_titel(self):
        r = self._r
        dokument_typ = getattr(r, "dokument_typ", "Rechnung") or "Rechnung"
        ist_storno = getattr(r, "storniert", False) and dokument_typ in ("Rechnung", "Abschlagsrechnung")
        if ist_storno:
            _snr = getattr(r, "storno_rechnungsnummer", None) or r.rechnungsnummer or ""
            titel = f"Stornorechnung {_snr}".strip()
        elif dokument_typ == "Gutschrift":
            titel = f"Gutschrift {r.rechnungsnummer or ''}".strip()
        elif dokument_typ == "Lieferschein":
            titel = f"Lieferschein {r.rechnungsnummer or ''}".strip()
        elif dokument_typ == "Angebot":
            titel = f"Angebot {r.rechnungsnummer or ''}".strip()
        elif dokument_typ == "Proforma":
            titel = f"Proforma-Rechnung {r.rechnungsnummer or ''}".strip()
        elif dokument_typ == "Auftrag":
            titel = f"Auftragsbestätigung {r.rechnungsnummer or ''}".strip()
        elif dokument_typ == "Abschlagsrechnung":
            titel = f"Abschlagsrechnung {r.rechnungsnummer or ''}".strip()
        elif r.typ == "ausgang":
            titel = f"Rechnung {r.rechnungsnummer or ''}".strip()
        else:
            titel = f"Eingangsrechnung {r.rechnungsnummer or ''}".strip()
        self.set_font("DejaVu", "B", 16)
        self.set_text_color(*TEXT_DUNKEL)
        self.cell(0, 9, titel, new_x="LMARGIN", new_y="NEXT")

        if ist_storno:
            self.set_font("DejaVu", "", 9)
            self.set_text_color(*TEXT_GRAU)
            self.cell(0, 5,
                      f"Stornierung zu Rechnung {r.rechnungsnummer or '–'} vom {_iso_zu_de(str(r.datum))}",
                      new_x="LMARGIN", new_y="NEXT")
            storno_grund = getattr(r, "storno_grund", None)
            if storno_grund:
                self.ln(1)
                self.set_font("DejaVu", "", 8.5)
                self.multi_cell(0, 5,
                                f"Stornobegründung: {storno_grund}",
                                new_x="LMARGIN", new_y="NEXT", align="L")
                self.ln(1)
        elif dokument_typ == "Gutschrift":
            gutschrift_nr = getattr(r, "_gutschrift_original_nr", None)
            if gutschrift_nr:
                self.set_font("DejaVu", "", 9)
                self.set_text_color(*TEXT_GRAU)
                self.cell(0, 5, f"Gutschrift zu Rechnung {gutschrift_nr}", new_x="LMARGIN", new_y="NEXT")

        if self._ist_entwurf:
            self.set_font("DejaVu", "", 8)
            self.set_text_color(*TEXT_GRAU)
            self.cell(0, 5, "– Entwurf –", new_x="LMARGIN", new_y="NEXT")
        elif self._ist_kopie:
            self.set_font("DejaVu", "", 8)
            self.set_text_color(*TEXT_GRAU)
            self.cell(0, 5, "– Kopie –", new_x="LMARGIN", new_y="NEXT")

    def _render_nach_titel(self):
        """Hook zwischen Titel und Positionen: Anrede (nur wenn konfiguriert, Issue #440),
        Einleitungstext, dann Abstand."""
        anrede = anrede_zeile(self._r, self._unt, nur_wenn_konfiguriert=True)
        if anrede:
            self.set_font("DejaVu", "", 9.5)
            self.set_text_color(*TEXT_DUNKEL)
            self.set_x(L_MARGIN)
            self.cell(0, 6, anrede, new_x="LMARGIN", new_y="NEXT")
            self.ln(1)
        text = dokument_text(self._r, self._unt, "einleitungstext")
        if text:
            self.set_font("DejaVu", "", 9)
            self.set_text_color(*TEXT_DUNKEL)
            self.set_x(L_MARGIN)
            self.multi_cell(NUTZ_W, 5, _md(text), markdown=True, align="L")
            self.ln(2)
        else:
            self.ln(4)
        self._render_bemerkung_erechnung()

    def _render_bemerkung_erechnung(self):
        """Issue #474: eigene Bemerkung für die E-Rechnung (BT-22) - steht auch im PDF,
        damit PDF und XML inhaltlich übereinstimmen. Klartext, kein Markdown (im XML ebenso)."""
        text = (getattr(self._r, "bemerkung_erechnung", None) or "").strip()
        if text:
            self.set_font("DejaVu", "", 9)
            self.set_text_color(*TEXT_DUNKEL)
            self.set_x(L_MARGIN)
            self.multi_cell(NUTZ_W, 5, text, align="L")
            self.ln(2)

    def _render_schlusstext(self):
        """Issue #368: Hook kurz vor den Notizen - Pendant zu _render_nach_titel(), aber
        NACH Positionen/Summenblock/Zahlungsblock statt davor. Läuft unabhängig vom
        Dokumenttyp, genau wie der Einleitungstext-Hook auch immer aufgerufen wird."""
        text = dokument_text(self._r, self._unt, "schlusstext")
        if text:
            abstand, x, breite = self._schlusstext_layout()
            if abstand:
                self.ln(abstand)
            self.set_font("DejaVu", "", 9)
            self.set_text_color(*TEXT_DUNKEL)
            self.set_x(x)
            self.multi_cell(breite, 5, _md(text), markdown=True, align="L")
            self.ln(2)

    def _schlusstext_layout(self) -> tuple[float, float, float]:
        """Issue #441: (Abstand davor, x, Breite) des Schlusstexts - Vorlagen mit eigenem
        Block davor (Vorlage 1: Bezahldaten-Box) richten ihn daran aus."""
        return 0, L_MARGIN, NUTZ_W

    def _render_positionen(self):
        """Positionstabelle. Muss self._sum_x, self._sum_lbl_w, self._sum_val_w setzen."""
        raise NotImplementedError

    def _render_summenblock(self):
        r   = self._r
        unt = self._unt
        sum_x   = self._sum_x
        lbl_w   = self._sum_lbl_w
        val_w   = self._sum_val_w

        def _sum_row(lbl: str, wert: str, bold: bool = False, trenn: bool = False, grau: bool = False):
            if trenn:
                self.set_draw_color(*GRAU_RAND)
                self.line(sum_x, self.get_y(), PAGE_W - R_MARGIN, self.get_y())
            self.set_x(sum_x)
            self.set_font("DejaVu", "B" if bold else "", 8.5 if bold else 8)
            self.set_text_color(*TEXT_GRAU)
            self.cell(lbl_w, 5.5, lbl, align="R")
            self.set_text_color(*TEXT_GRAU if grau else TEXT_DUNKEL)
            self.cell(val_w, 5.5, wert, align="R", new_x="LMARGIN", new_y="NEXT")

        ist_storno_sum = getattr(r, "storniert", False) and (getattr(r, "dokument_typ", "Rechnung") or "Rechnung") == "Rechnung"
        _s = Decimal("-1") if ist_storno_sum else Decimal("1")

        abzuege = abschlag_abzuege(r.positionen)
        if abzuege:
            self._render_summenblock_schluss(abzuege, _s)
            return

        aufschluesselung = _ust_aufschluesselung(r.positionen)
        re_rabatt_proz   = getattr(r, "rabatt_prozent", Decimal("0")) or Decimal("0")
        re_rabatt_betrag = getattr(r, "rabatt_betrag", None)
        hat_rabatt = bool(re_rabatt_proz or re_rabatt_betrag)

        # Vor-Rabatt-Summen aus Positionen berechnen (Positions-Ebene bereits eingerechnet)
        if hat_rabatt:
            _Q4 = Decimal("0.0001")
            _Q2 = Decimal("0.01")
            pos_netto_sum = sum(
                (Decimal(str(pos.brutto)) - Decimal(str(pos.ust_betrag)))
                for pos in r.positionen
            ).quantize(_Q4)
            pos_ust_sum   = sum(
                Decimal(str(pos.ust_betrag))
                for pos in r.positionen
            ).quantize(_Q4)
            pos_brutto_sum = (pos_netto_sum + pos_ust_sum).quantize(_Q4)
            if re_rabatt_betrag:
                # gespeichert immer positiv; in einer Gutschrift mindert er den negativen Betrag
                rabatt_brutto = abs(Decimal(str(re_rabatt_betrag))).quantize(_Q2).copy_sign(pos_brutto_sum or Decimal("1"))
                rabatt_netto  = (pos_netto_sum - r.netto_gesamt).quantize(_Q2)
                rabatt_lbl = "Abzug"
            else:
                rabatt_netto  = (pos_netto_sum  * re_rabatt_proz / 100).quantize(_Q2)
                rabatt_brutto = (pos_brutto_sum * re_rabatt_proz / 100).quantize(_Q2)
                rabatt_lbl = f"Rabatt {_fmt_zahl(re_rabatt_proz)} %"

        if self._ist_netto:
            if hat_rabatt:
                _sum_row("Zwischensumme", _fmt_euro(pos_netto_sum * _s))
                _sum_row(rabatt_lbl, _fmt_abzug(rabatt_netto * _s), grau=True)
            _sum_row("Nettobetrag", _fmt_euro(r.netto_gesamt * _s))
            if len(aufschluesselung) > 1:
                ust_lbl = "  |  ".join(
                    f"{str(satz).replace('.', ',')} %: {_fmt_euro(ust_sum * _s)}" for satz, _, ust_sum in aufschluesselung
                )
                _sum_row(f"USt {ust_lbl}", _fmt_euro(r.ust_gesamt * _s))
            else:
                _sum_row("Umsatzsteuer", _fmt_euro(r.ust_gesamt * _s))
            _sum_row("Gesamtbetrag", _fmt_euro(r.brutto_gesamt * _s), bold=True, trenn=True)
        else:
            if hat_rabatt:
                _sum_row("Zwischensumme", _fmt_euro(pos_brutto_sum * _s))
                _sum_row(rabatt_lbl, _fmt_abzug(rabatt_brutto * _s), grau=True)
            if not unt.get("ist_kleinunternehmer"):
                # Netto nach Steuersatz + Nettobetrag + USt - auch auf einer Bruttorechnung
                # Pflichtangabe (§14 Abs. 4 Nr. 7/8 UStG: Entgelt je Steuersatz, Steuersatz,
                # Steuerbetrag), vor dem Gesamtbetrag (Nutzer-Feedback 2026-08-05).
                saetze_mit_werten = [(satz, netto_sum, ust_sum) for satz, netto_sum, ust_sum in aufschluesselung if satz > 0]
                if len(saetze_mit_werten) > 1:
                    netto_lbl = "  |  ".join(
                        f"{str(satz).replace('.', ',')} %: {_fmt_euro(netto_sum * _s)}" for satz, netto_sum, _ in saetze_mit_werten
                    )
                    _sum_row(f"Netto {netto_lbl}", _fmt_euro(r.netto_gesamt * _s), grau=True)
                else:
                    _sum_row("Nettobetrag", _fmt_euro(r.netto_gesamt * _s), grau=True)
                _sum_row("enthaltene USt", _fmt_euro(r.ust_gesamt * _s), grau=True)
            _sum_row("Gesamtbetrag", _fmt_euro(r.brutto_gesamt * _s), bold=True, trenn=True)

        # Issue #713: gesamte Ersparnis (Positionsrabatte + Rabatt aufs Dokument), nur mit Rabattspalte
        if rabatt_spalte(unt, r):
            ersparnis = positions_ersparnis(r, self._ist_netto)
            if hat_rabatt:
                ersparnis += rabatt_netto if self._ist_netto else rabatt_brutto
            if ersparnis:
                _sum_row("Ersparnis gesamt" + (" (netto)" if self._ist_netto else ""),
                         _fmt_euro(ersparnis * _s), grau=True)

    def _render_summenblock_schluss(self, abzuege: list[dict], _s: Decimal):
        """Issue #600: Summenblock einer Schlussrechnung mit verrechneten Abschlagsrechnungen
        (§ 14 Abs. 5 Satz 2 UStG, UStAE 14.8 Abs. 7/8): erst die gesamte Leistung mit Entgelt und
        Steuer, dann je Abschlag der gezahlte Bruttobetrag mit dem darin enthaltenen Entgelt und
        Steuerbetrag, zuletzt der Restbetrag. Die gespeicherten Summen der Rechnung (= Restbetrag)
        bleiben unverändert - UStVA/EÜR rechnen wie bisher, nur die Darstellung ist neu.
        Netto- und Bruttorechnung gleich aufgebaut; Kleinunternehmer ohne Steuerzeilen."""
        r = self._r
        val_w = self._sum_val_w
        # Abschlag-Bezeichnungen brauchen mehr Platz als die normalen Summenzeilen
        lbl_w = max(self._sum_lbl_w, 100.0)
        x0 = PAGE_W - R_MARGIN - val_w - lbl_w

        def zeile(lbl: str, wert: Decimal | None, bold: bool = False, trenn: bool = False, grau: bool = False):
            if trenn:
                self.set_draw_color(*GRAU_RAND)
                self.line(x0, self.get_y(), PAGE_W - R_MARGIN, self.get_y())
            self.set_x(x0)
            self.set_font("DejaVu", "B" if bold else "", 8.5 if bold else (7.5 if grau else 8))
            self.set_text_color(*TEXT_GRAU)
            self.cell(lbl_w, 5 if grau else 5.5, lbl, align="R")
            self.set_text_color(*TEXT_DUNKEL)
            self.cell(val_w, 5 if grau else 5.5, "" if wert is None else _fmt_euro(wert * _s),
                      align="R", new_x="LMARGIN", new_y="NEXT")

        def satz_txt(satz: Decimal) -> str:
            return f"{str(satz).replace('.', ',')} %"

        abz_netto = sum((a["netto"] for a in abzuege), Decimal("0"))
        abz_ust = sum((a["ust"] for a in abzuege), Decimal("0"))
        rest_netto = Decimal(str(r.netto_gesamt or 0))
        rest_ust = Decimal(str(r.ust_gesamt or 0))
        rest_brutto = Decimal(str(r.brutto_gesamt or 0))
        leist_netto = rest_netto + abz_netto
        leist_ust = rest_ust + abz_ust

        if ohne_ust_spalte(self._unt, r):
            zeile("Gesamtbetrag der Leistung", rest_brutto + abz_netto + abz_ust)
            for a in abzuege:
                zeile(f"abzgl. {a['bezeichnung']}", -a["brutto"])
            zeile("Zu zahlen", rest_brutto, bold=True, trenn=True)
            return

        hat_rabatt = bool(getattr(r, "rabatt_prozent", None) or getattr(r, "rabatt_betrag", None))
        leistung = _ust_aufschluesselung([p for p in r.positionen if not ist_abschlag_abzug(p)])
        saetze = [(s, u) for s, _, u in leistung if s > 0]

        zeile("Leistung gesamt netto" + (" (nach Rabatt)" if hat_rabatt else ""), leist_netto)
        if len(saetze) > 1 and not hat_rabatt:
            for satz, ust in saetze:
                zeile(f"zzgl. USt {satz_txt(satz)}", ust)
        else:
            zeile(f"zzgl. USt {satz_txt(saetze[0][0])}" if len(saetze) == 1 else "zzgl. Umsatzsteuer", leist_ust)
        zeile("Gesamtbetrag der Leistung", leist_netto + leist_ust, trenn=True)

        for a in abzuege:
            zeile(f"abzgl. {a['bezeichnung']}", -a["brutto"])
            teile = [f"netto {_fmt_euro(a['netto'] * _s)}"] + [
                f"USt {satz_txt(s)} {_fmt_euro(u * _s)}" for s, u in a["ust_je_satz"]
            ]
            zeile("darin " + " · ".join(teile), None, grau=True)

        zeile("Restbetrag netto", rest_netto, trenn=True)
        zeile("Umsatzsteuer", rest_ust)
        zeile("Zu zahlen", rest_brutto, bold=True, trenn=True)

    def _render_19_hinweis(self):
        unt = self._unt
        r = self._r
        self.set_font("DejaVu", "", 7.5)
        self.set_text_color(*TEXT_GRAU)
        # Issue #492: Pflichthinweis auf die Steuerbefreiung (§ 14 Abs. 4 Nr. 8 UStG) - ersetzt bei
        # Kleinunternehmern den § 19-Hinweis, die Befreiung nach § 4 geht vor
        steuerfrei_4 = bool(getattr(r, "steuerfrei_4", False))
        # Folge Issue #464: Dienstleistung eines Kleinunternehmers an einen Unternehmer im Ausland
        # (§ 3a Abs. 2 UStG) ist in Deutschland nicht steuerbar - § 19 betrifft den Umsatz nicht,
        # es gilt nur der Hinweis des Sonderfalls unten (Reverse Charge bzw. Drittland)
        leistungsort_ausland = bool(getattr(r, "ist_reverse_charge", False) or getattr(r, "ist_drittland_leistung", False))
        if steuerfrei_4:
            self.cell(0, 5, steuerfrei_4_hinweis(unt.get("steuerbefreiung_4")),
                      new_x="LMARGIN", new_y="NEXT")
        elif unt.get("ist_kleinunternehmer") and not leistungsort_ausland:
            self.cell(0, 5, "Gemäß § 19 UStG wird keine Umsatzsteuer berechnet.",
                      new_x="LMARGIN", new_y="NEXT")
        # §13b Reverse Charge: innergemeinschaftliche Dienstleistung an Unternehmer im EU-Ausland
        ist_reverse_charge = bool(getattr(r, "ist_reverse_charge", False))
        if ist_reverse_charge:
            self.multi_cell(0, 4.5,
                            "Steuerschuldnerschaft des Leistungsempfängers (§13b UStG). "
                            "Diese Rechnung enthält keine Umsatzsteuer.",
                            new_x="LMARGIN", new_y="NEXT", align="L")
        # Migration 221: § 13b im Inland (Bauleistungen, Gebäudereinigung u. a.) - Pflichthinweis
        # nach § 14a Abs. 5 UStG, die USt-IdNr. des Kunden ist hier keine Pflichtangabe
        ist_rc_inland = bool(getattr(r, "ist_rc_inland", False))
        if ist_rc_inland:
            self.multi_cell(0, 4.5,
                            "Steuerschuldnerschaft des Leistungsempfängers (§13b Abs. 2 und 5 UStG). "
                            "Diese Rechnung enthält keine Umsatzsteuer.",
                            new_x="LMARGIN", new_y="NEXT", align="L")
        # §4 Nr. 1b UStG: innergemeinschaftliche Lieferung (Ware) an Unternehmer im EU-Ausland
        ist_eu_lieferung = bool(getattr(r, "ist_eu_lieferung", False))
        if ist_eu_lieferung:
            self.multi_cell(0, 4.5,
                            "Steuerfreie innergemeinschaftliche Lieferung (§4 Nr. 1b i.V.m. §6a UStG). "
                            "Diese Rechnung enthält keine Umsatzsteuer.",
                            new_x="LMARGIN", new_y="NEXT", align="L")
        # §14a Abs. 1 UStG: bei grenzüberschreitender Dienstleistung (§3a Abs. 2, Reverse Charge)
        # und innergemeinschaftlicher Lieferung (§6a) ist die USt-IdNr. des Leistungsempfängers
        # Pflichtangabe auf der Rechnung - anders als beim rein inländischen §13b-Fall (§14a Abs. 5:
        # dort nur "sofern vorhanden"). Issue #365.
        if ist_reverse_charge or ist_eu_lieferung:
            kunde_ust_idnr = getattr(getattr(r, "kunde", None), "ust_idnr", None)
            if kunde_ust_idnr:
                self.cell(0, 5, f"USt-IdNr. Kunde: {kunde_ust_idnr}", new_x="LMARGIN", new_y="NEXT")
        # §3a Abs. 2 UStG: Dienstleistung an Unternehmer im Drittland (z.B. Schweiz, GB, USA) -
        # Leistungsort beim Empfaenger, nicht steuerbar in Deutschland (Issue #315)
        ist_drittland_leistung = bool(getattr(r, "ist_drittland_leistung", False))
        if ist_drittland_leistung:
            self.multi_cell(0, 4.5,
                            "Nicht steuerbar in Deutschland - Leistungsort im Drittland (§3a Abs. 2 UStG). "
                            "Diese Rechnung enthält keine Umsatzsteuer.",
                            new_x="LMARGIN", new_y="NEXT", align="L")
        # §4 Nr. 1a i.V.m. §6 UStG: Ausfuhrlieferung (Ware) ins Drittland (Issue #323)
        ist_ausfuhrlieferung = bool(getattr(r, "ist_ausfuhrlieferung", False))
        if ist_ausfuhrlieferung:
            self.multi_cell(0, 4.5,
                            "Steuerfreie Ausfuhrlieferung (§4 Nr. 1a i.V.m. §6 UStG). "
                            "Diese Rechnung enthält keine Umsatzsteuer.",
                            new_x="LMARGIN", new_y="NEXT", align="L")
        # §25a-Hinweis: positionsweise, wenn mindestens eine Differenzbesteuerungs-Position vorhanden
        hat_diff = any(getattr(pos, "differenzbesteuerung", False) for pos in (r.positionen or []))
        if hat_diff:
            self.multi_cell(0, 4.5,
                            "Sonderregelung nach § 25a UStG: Für gekennzeichnete Positionen gilt die "
                            "Differenzbesteuerung (Gebrauchtgegenstände). "
                            "Der Umsatzsteuerbetrag wird nicht gesondert ausgewiesen.",
                            new_x="LMARGIN", new_y="NEXT", align="L")
        if unt.get("ist_kleinunternehmer") or steuerfrei_4 or ist_reverse_charge or ist_rc_inland or ist_eu_lieferung or ist_drittland_leistung or ist_ausfuhrlieferung or hat_diff:
            self.ln(self._ln_nach_19)

    def _render_zahlungsblock(self):
        raise NotImplementedError

    def _render_notizen(self):
        r = self._r
        notizen = r.notizen or ""
        # Alten Autotext "Gutschrift zu ..." herausfiltern (wird im Titel bereits angezeigt)
        if getattr(r, "dokument_typ", "Rechnung") == "Gutschrift" and notizen.startswith("Gutschrift zu "):
            notizen = ""
        if notizen:
            self.set_font("DejaVu", "", 8)
            self.set_text_color(*TEXT_GRAU)
            self.multi_cell(0, 5, notizen, align="L")

    def render(self) -> bytes:
        self.add_page()
        emp_bottom, meta_y = self._render_kopf()
        body_y = max(max(emp_bottom, meta_y) + 10, TEXT_START_Y)
        self.set_xy(L_MARGIN, body_y)
        self._render_titel()
        self._render_nach_titel()
        self._render_positionen()
        self.ln(self._ln_nach_positionen)
        _dt = getattr(self._r, "dokument_typ", "Rechnung") or "Rechnung"
        ist_lieferschein = _dt == "Lieferschein"
        ist_angebot      = _dt == "Angebot"
        ist_auftrag      = _dt == "Auftrag"
        ist_storno_rnd   = getattr(self._r, "storniert", False) and _dt == "Rechnung"
        if not ist_lieferschein:
            self._render_summenblock()
            self.ln(self._ln_nach_summen)
            self._render_19_hinweis()
            if not ist_angebot and not ist_auftrag and not ist_storno_rnd:
                self._render_zahlungsblock()
        self._render_schlusstext()
        self._render_notizen()
        if ist_lieferschein:
            self._render_empfangsbestaetigung()
        elif not ist_storno_rnd:
            embed_unterschrift(self, self._unt, L_MARGIN)
        self.set_text_color(0, 0, 0)
        return bytes(self.output())

    def _render_empfangsbestaetigung(self):
        self.ln(12)
        self.set_draw_color(*GRAU_RAND)
        self.set_font("DejaVu", "", 8)
        self.set_text_color(*TEXT_GRAU)
        col = (PAGE_W - L_MARGIN - R_MARGIN) / 2 - 5
        x1 = L_MARGIN
        x2 = L_MARGIN + col + 10
        y = self.get_y()
        self.set_xy(x1, y)
        self.cell(col, 5, "Datum, Ort")
        self.set_xy(x2, y)
        self.cell(col, 5, "Unterschrift Warenempfänger")
        self.ln(7)
        y2 = self.get_y()
        self.line(x1, y2, x1 + col, y2)
        self.line(x2, y2, x2 + col, y2)
