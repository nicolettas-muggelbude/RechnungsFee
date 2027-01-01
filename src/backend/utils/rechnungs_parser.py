"""
ZUGFeRD / XRechnung Parsing für Eingangsrechnungs-Import (Stufe 2).

Unterstützte Formate:
  - PDF mit eingebettetem ZUGFeRD-XML  (factur-x)
  - Standalone XRechnung-XML           (lxml)
  - Normales PDF                        → format='pdf', keine Felder
"""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Optional
import re


# ---------------------------------------------------------------------------
# Ergebnis-Datenklassen
# ---------------------------------------------------------------------------

@dataclass
class AnalysePosition:
    beschreibung: str
    menge: str = "1.000"
    einheit: str = "Stück"
    netto: str = "0.00"
    ust_satz: str = "0"
    artikel_nr: Optional[str] = None


@dataclass
class AnalyseErgebnis:
    format: str                          # zugferd | xrechnung | pdf
    felder: dict = field(default_factory=dict)
    positionen: list[AnalysePosition] = field(default_factory=list)
    warnungen: list[str] = field(default_factory=list)
    konfidenz: dict = field(default_factory=dict)  # Feld → "ok"|"warnung"|"fehlt"
    positionen_modus: str = "netto"      # "netto" | "brutto" – Eingabemodus für Positionen
    ist_gutschrift: bool = False         # E-Rechnung ist eine Gutschrift (Art 381 / UBL CreditNote)
    gutschrift_bezug: Optional[str] = None  # Nummer der Originalrechnung (BT-25, Issue #658)
    empfaenger_name: Optional[str] = None  # Käufer laut E-Rechnung (Issue #663, Abgleich mit Stammdaten)


# UNTDID 1001: Gutschrift-Arten. Eine Gutschrift trägt positive Beträge, die Art kehrt die
# Richtung um – als Eingangsrechnung übernommen würde sie zur zu zahlenden Rechnung.
_GUTSCHRIFT_ARTEN = {"381", "261", "262", "296", "308", "396", "420", "458", "532"}


def _gutschrift_hinweis(ergebnis: "AnalyseErgebnis", bezug: Optional[str]) -> None:
    ergebnis.ist_gutschrift = True
    bezug = (bezug or "").strip() or None
    ergebnis.gutschrift_bezug = bezug
    zu = f" zu Rechnung {bezug}" if bezug else ""
    ergebnis.warnungen.insert(0, (
        f"Diese E-Rechnung ist eine Gutschrift{zu}, keine Rechnung. Öffne die Eingangsrechnung "
        "und lege dort über „↩ Gutschrift“ die Gutschrift an. Die Datei kannst du danach als "
        "Beleg anhängen."
    ))


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def _leistung_setzen(felder: dict, von: Optional[str], bis: Optional[str], tag: Optional[str]) -> None:
    """Issue #663: Leistungszeitraum (BG-14, Vorrang) bzw. Lieferdatum (BT-72) → leistung_von/leistung_bis
    (ISO). Ein Zeitraum aus nur einem Tag wird zum einzelnen Leistungsdatum."""
    def iso(w: Optional[str]) -> Optional[str]:
        w = (w or "").strip()
        if len(w) == 8 and w.isdigit():
            return f"{w[:4]}-{w[4:6]}-{w[6:8]}"
        return w[:10] if len(w) >= 10 and w[4] == "-" and w[7] == "-" else None
    von, bis, tag = iso(von), iso(bis), iso(tag)
    if von or bis:
        von = von or bis
        felder["leistung_von"] = von
        if bis and bis != von:
            felder["leistung_bis"] = bis
    elif tag:
        felder["leistung_von"] = tag


def _d(text: Optional[str]) -> Optional[str]:
    """XML-Betrag → '1234.56'-String oder None."""
    if not text:
        return None
    try:
        return str(Decimal(text.strip()).quantize(Decimal("0.01")))
    except InvalidOperation:
        return None


def _menge(text: Optional[str]) -> str:
    if not text:
        return "1.000"
    try:
        return str(Decimal(text.strip()).quantize(Decimal("0.001")))
    except InvalidOperation:
        return "1.000"


_EINHEIT_MAP = {
    "C62": "Stück", "HUR": "Std", "DAY": "Tag", "WEE": "Woche",
    "MON": "Monat", "MIN": "Min", "KGM": "kg", "GRM": "g",
    "LTR": "l", "MLT": "ml", "MTR": "m", "MTK": "m²", "MTQ": "m³",
    "KMT": "km", "LS": "Pauschal",
}


def _einheit(code: Optional[str]) -> str:
    return _EINHEIT_MAP.get(code or "", "Stück")


def _ns(root):
    """Gibt das Namespace-Dict für lxml zurück."""
    return root.nsmap


def _build_konfidenz(felder: dict) -> dict:
    """
    Bewertet je Feld die Extraktionsqualität.
    ok      = vorhanden und plausibel
    warnung = vorhanden, aber verdächtig
    fehlt   = nicht extrahiert
    """
    K: dict[str, str] = {}
    today = date.today()

    def _bewerte(schluessel: str, check_fn=None) -> None:
        val = felder.get(schluessel)
        if not val:
            K[schluessel] = "fehlt"
            return
        if check_fn:
            K[schluessel] = check_fn(val)
        else:
            K[schluessel] = "ok"

    def _datum_check(val: str) -> str:
        try:
            d = datetime.strptime(val, "%Y-%m-%d").date()
        except ValueError:
            return "warnung"
        if d > today:
            return "warnung"
        if (today - d).days > 5 * 365:
            return "warnung"
        return "ok"

    def _betrag_check(val: str) -> str:
        try:
            Decimal(val)
            return "ok"
        except InvalidOperation:
            return "warnung"

    def _name_check(val: str) -> str:
        return "ok" if len(val.strip()) >= 3 else "warnung"

    _bewerte("externe_belegnr")
    _bewerte("datum", _datum_check)
    _bewerte("faellig_am", _datum_check)
    _bewerte("gesamt_brutto", _betrag_check)
    _bewerte("gesamt_netto", _betrag_check)
    _bewerte("gesamt_ust", _betrag_check)
    _bewerte("lieferant_name", _name_check)

    # Plausibilität: netto + ust ≈ brutto (Toleranz 0.02 €)
    netto = felder.get("gesamt_netto")
    ust = felder.get("gesamt_ust")
    brutto = felder.get("gesamt_brutto")
    if netto and ust and brutto:
        try:
            diff = abs(Decimal(netto) + Decimal(ust) - Decimal(brutto))
            if diff > Decimal("0.02"):
                K["gesamt_brutto"] = "warnung"
        except InvalidOperation:
            pass

    return K


def _datum_de_zu_iso(text: str) -> Optional[str]:
    """DD.MM.YYYY oder D.M.YY → ISO-String, sonst None."""
    m = re.match(r"(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{2,4})", text.strip())
    if not m:
        return None
    day, month, year = m.group(1), m.group(2), m.group(3)
    if len(year) == 2:
        year = f"20{year}"
    # Plausibilitätsprüfung: Jahreszahl muss im realistischen Bereich liegen
    # (verhindert z.B. "0172" wenn OCR "2025-02-01720..." als "25-02-0172" liest)
    if not (1990 <= int(year) <= 2099):
        return None
    try:
        return date(int(year), int(month), int(day)).isoformat()
    except ValueError:
        return None


def _betrag_de(text: str) -> Optional[str]:
    """Deutschen Betrag (1.234,56 / 1234,56 / 1234.56) → Decimal-String oder None."""
    text = text.strip().replace("€", "").replace("EUR", "").strip()
    # Vorzeichen abtrennen ("- 21,01" mit Leerzeichen, "-1.234,56" mit Tausenderpunkt; Issue #438)
    vz = ""
    if text.startswith(("-", "–")):
        vz, text = "-", text[1:].strip()
    try:
        if re.match(r"^\d{1,3}(?:\.\d{3})*,\d{2}$", text):
            return str(Decimal(vz + text.replace(".", "").replace(",", ".")))
        if re.match(r"^\d+,\d{2}$", text):
            return str(Decimal(vz + text.replace(",", ".")))
        return str(Decimal(vz + text.replace(",", ".")))
    except InvalidOperation:
        return None


_GUELTIGE_UST = {0, 7, 9, 16, 19}  # in DE vorkommende Sätze

# Issue #438: "Rabatt <Beschreibung> <Betrag>" ist eine Rabatt-POSITION (z.B. "Rabatt
# meinGlasfaser 150 6M - 21,01 €"), kein Summenlabel wie "Rabatt: -5,00" / "Rabatt 10 % -5,00" /
# "Rabatt gesamt -5,00". Nur dann gilt sie als Position, wenn nach "Rabatt" ein Wort folgt.
_RABATT_POSITION_RE = re.compile(
    r"^rabatt\s+(?!(?:gesamt|summe|betrag|netto|brutto|in|von|auf)\b)[A-Za-zÄÖÜäöüß]{3,}",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Belegtyp-Erkennung (strukturbasiert, markenunabhängig)
# ---------------------------------------------------------------------------

def _erkenne_belegtyp(text: str) -> str:
    """
    Erkennt den Belegtyp anhand der Dokumentstruktur – ohne Markennamen.

    Rückgabe: "kassenbon" | "tankquittung" | "rechnung"

    Kassenbon  (Supermarkt, Drogerie, …)
      – Betragszeilen enden mit Steuerklasse A oder B
      – ODER Steuertabelle mit A/B-Codes am Bon-Ende
    Tankquittung  (Markentankstellen, freie Tankstellen)
      – Mengenangabe in Liter + Preis pro Liter auf Produktzeilen
    Rechnung  (Standard-Lieferantenrechnung, Dienstleister)
      – Keines der obigen Muster
    """
    ausschnitt = text[:1500]

    # Kassenbon: Betrag gefolgt von Steuercode A oder B am Zeilenende
    # "Happy End 8x200  4,90 A"  /  "Milch 0,5l  0,99 B"
    if re.search(r"\d+[,.]\d{2}\s+[AB]\s*$", ausschnitt, re.MULTILINE):
        return "kassenbon"
    # Kassenbon: Steuertabelle "A= 19,0% ..."  /  "B= 7,0% ..."
    if re.search(r"\b[AB]\s*[=:]\s*\d+[,.]\d+\s*%", ausschnitt, re.IGNORECASE):
        return "kassenbon"

    # Tankquittung: Mengenangabe in Liter + Preis pro Liter
    if (re.search(r"\b(?:Liter|[Ll]tr\.?)\b", ausschnitt, re.IGNORECASE) and
            re.search(r"(?:pro\s+Liter|EUR\s+pro\s+Liter|€\s*/\s*[Ll]\b|EUR\s*/\s*[Ll]\b)",
                      ausschnitt, re.IGNORECASE)):
        return "tankquittung"

    return "rechnung"


def _faellig_aus_text(text: str, datum_iso: Optional[str]) -> Optional[str]:
    """Fälligkeitsdatum aus Freitext: erst explizites Datum, dann X-Tage-Berechnung."""
    _dp = r"\d{1,2}[.\-/]\d{1,2}[.\-/]\d{2,4}"
    m = re.search(
        r"(?:F[äa]llig(?:keit(?:s?datum)?)?|zahlbar\s+bis|zu\s+zahlen\s+bis)\s*:?\s*(" + _dp + r")",
        text, re.IGNORECASE,
    )
    if m:
        return _datum_de_zu_iso(m.group(1))
    return _faellig_aus_zahlungsziel(datum_iso, text)


def _faellig_aus_zahlungsziel(datum_iso: Optional[str], ziel_text: str) -> Optional[str]:
    """Berechnet Fälligkeitsdatum aus Datum + 'X Tage'-Text (wie Plain-PDF-Fallback)."""
    if not datum_iso or not ziel_text:
        return None
    m = re.search(
        r"Rechnungsdatum\s*\+\s*(\d+)\s*(?:Werk)?[Tt]age?"
        r"|(?:Zahlungsziel|Zahlbar\s+innerhalb|netto\s+(?:sofort\s+)?innerhalb|innerhalb)\s*[:\s]*(\d+)\s*(?:Werk)?[Tt]age?"
        r"|(\d+)\s*(?:Werk)?[Tt]age?\s*(?:Zahlungsziel|netto|Zahlung|ab\s+Rechnung)?"
        r"|Zahlung\s+(?:innerhalb|binnen)\s*(\d+)\s*(?:Werk)?[Tt]age?"
        r"|netto\s+(\d+)\s*[Tt]age?",
        ziel_text, re.IGNORECASE,
    )
    if not m:
        return None
    try:
        from datetime import timedelta
        tage = int(next(g for g in m.groups() if g is not None))
        return (date.fromisoformat(datum_iso) + timedelta(days=tage)).isoformat()
    except (ValueError, TypeError, StopIteration):
        return None


def _normalize_ust_satz(val: Optional[str]) -> Optional[str]:
    """'19.00' → '19', '7.0' → '7', None/'' → None."""
    if not val:
        return None
    try:
        return str(int(Decimal(val)))
    except (InvalidOperation, ValueError):
        return val


def _ust_satz_aus_betraegen(netto_str: Optional[str], ust_str: Optional[str]) -> Optional[str]:
    """Leitet USt-Satz (%) aus Netto- und USt-Betrag ab, gerundet auf DE-Standardsatz."""
    if not netto_str or not ust_str:
        return None
    try:
        netto = Decimal(netto_str)
        ust = Decimal(ust_str)
        if netto <= 0:
            return None
        rate = int((ust / netto * 100).quantize(Decimal("1")))
        closest = min(_GUELTIGE_UST, key=lambda s: abs(s - rate))
        return str(closest)
    except (InvalidOperation, ValueError, ZeroDivisionError):
        return None


def _berechne_fehlende_summen(felder: dict) -> None:
    """Berechnet fehlendes Brutto/Netto/USt und leitet ust_satz ab wenn möglich."""
    try:
        n = Decimal(felder["gesamt_netto"]) if felder.get("gesamt_netto") else None
        u = Decimal(felder["gesamt_ust"]) if felder.get("gesamt_ust") else None
        b = Decimal(felder["gesamt_brutto"]) if felder.get("gesamt_brutto") else None
        q = Decimal("0.01")
        if n and u and not b:
            b = (n + u).quantize(q)
            felder["gesamt_brutto"] = str(b)
        elif n and b and not u:
            u = (b - n).quantize(q)
            if (u < 0) != (b < 0) and u != 0:
                # Issue #450: Netto > Brutto bei positiver Rechnung - typischerweise wurde eine
                # Zwischensumme VOR einem Rabatt als Netto gelesen (100 − 40 Rabatt = 60 Brutto
                # ergab USt −40). Eine USt mit falschem Vorzeichen ist nie plausibel: das Netto
                # verwerfen statt eine negative USt abzuleiten - Brutto bleibt maßgeblich.
                felder.pop("gesamt_netto", None)
                n = u = None
            else:
                felder["gesamt_ust"] = str(u)
        elif u and b and not n:
            n = (b - u).quantize(q)
            if (n < 0) != (b < 0) and n != 0:
                # analog: USt > Brutto ist ebenso unplausibel (Issue #450)
                felder.pop("gesamt_ust", None)
                n = u = None
            else:
                felder["gesamt_netto"] = str(n)

        # ust_satz aus USt/Netto-Verhältnis ableiten wenn er fehlt
        if not felder.get("ust_satz") and n and n > 0:
            ust_val = u if u else (b - n if b and b > n else None)
            if ust_val and ust_val > 0:
                ratio = (ust_val / n) * 100
                for satz in (19, 7, 5, 20, 10, 16):
                    if abs(ratio - satz) < Decimal("0.6"):
                        felder["ust_satz"] = str(satz)
                        break
    except (InvalidOperation, KeyError, ZeroDivisionError):
        pass


def _extrahiere_positionen(text: str, ust_satz_default: Optional[str]) -> list["AnalysePosition"]:
    """
    Versucht Einzelpositionen aus PDF-Freitext zu extrahieren.
    Gibt leere Liste zurück wenn kein verwertbares Ergebnis erkennbar ist.
    """
    # Betrag am Zeilenende.
    # Erlaubt nach dem Betrag: Währung, Steuerklassen-Kürzel (A/B/C oder "fz" etc.),
    # dezimalen USt-Satz (19%, 19,0%, 7,0%) in beliebiger Reihenfolge.
    # Typisches Tankquittungs-Format: "57,48  B  19,0%"  oder  "57,48  19,0%  B"
    # Kassenbon-Format: "Produkt 1,99 B"  oder  "Produkt 1,99 fz"
    # group(3): nachgestelltes Steuerklassen-Kürzel (1-3 Buchstaben, z.B. "B", "fz", "sz")
    _BETRAG_END = re.compile(
        r"\s+(-?\d{1,3}(?:\.\d{3})*,\d{2}|-?\d+,\d{2}|-?\d+\.\d{2})"   # group(1): Betrag (auch negativ für Rabatte)
        r"\s*(?:€|EUR|CHF)?"                                         # optionale Währung
        r"\s*(?:[A-C]\s*(?=\d))?"                                    # Steuerkürzel VOR %-Zahl (nur wenn Zahl folgt)
        r"(?:(\d+)[,.]?\d*\s*%)?"                                   # group(2): opt. USt-Satz
        r"\s*(?:([A-Za-z]{1,3})\s*)?"                               # group(3): nachgestelltes Steuerklassen-Kürzel
        r"\s*$",
        re.IGNORECASE,
    )
    _SUMMENLABEL = re.compile(
        # Issue #525: "Netto-/Bruttorechnungsbetrag" (otelo), OCR-"Gesantbetrag" sowie
        # Zahlungszeilen am Bon-Ende ("Geg. VISA EUR 2,99", "Rückgeld") sind keine Positionen
        r"^(?:(?:netto|brutto)rechnungsbetrag|geg(?:eben)?\.?|r[üu]ckgeld|wechselgeld|"
        r"netto(?:betrag|summe|preis)?|brutto(?:betrag|summe)?|"
        r"gesa[mn]t(?:betrag|summe|preis|wert)?|zwischensumme|rechnungsbetrag|total|"
        r"zu\s+zahlen(?:\w+)?|summe(?:betrag)?(?:\s+netto)?|"
        r"(?:\w*preis)(?:\s+(?:netto|brutto|gesamt))?|"  # "Preis", "Gesamtpreis", "Preis Netto" …
        r"(?:ust|mwst|umsatzsteuer)\.?\s*(?:\d+[,.]?\d*)?\s*%?|"  # auch 19,0% / 7,0%
        r"\d+[,.]?\d*\s*%\s*(?:ust|mwst|umsatzsteuer)|"
        r"rabatt|skonto|aufschlag|mindermenge)"
        r"\s*(?:[:\s]|$)"                       # Label-Ende (Doppelpunkt, Leerzeichen …)
        r"(?:€|EUR|CHF|USD|GBP)?\s*",           # optionales Währungssymbol nach Label
        re.IGNORECASE,
    )
    _HEADER = re.compile(
        r"(?:anzahl|beschreibung|bezeichnung|artikel|leistung|pos(?:ition)?\s*(?:nr|no|#)?)"
        r".{0,55}"
        r"(?:betrag|preis|ep|gp|netto?|brutto?|total|gesamt|summe|eur|€)",
        re.IGNORECASE,
    )
    _EINHEIT = re.compile(
        r"^(Stk\.?|Stück|Std\.?|[Hh](?:r(?:s|[.])?)?\.?|[Tt]ag(?:e|en)?\.?|"
        r"[Ww]ochen?\.?|[Mm]onate?n?\.?|[Kk][Gg]\.?|[Gg](?:ram)?\.?|"
        r"[Ll](?:iter)?\.?|m[l]?\.?|[Mm]eter?\.?|[Kk][Mm]\.?|"
        r"[Pp](?:auschal(?:e)?|sch\.?))\s+",
        re.IGNORECASE,
    )
    _EINHEIT_MAP = {
        "stk": "Stück", "stück": "Stück",
        "std": "Std", "h": "Std", "hr": "Std", "hrs": "Std",
        "tag": "Tag", "tage": "Tag", "tagen": "Tag",
        "woche": "Woche", "wochen": "Woche",
        "monat": "Monat", "monate": "Monat",
        "kg": "kg", "g": "g", "gram": "g",
        "l": "l", "liter": "l", "ml": "ml",
        "m": "m", "meter": "m", "km": "km",
        "pauschal": "Pauschal", "pauschale": "Pauschal", "psch": "Pauschal",
    }

    alle_zeilen = text.split("\n")
    positionen: list[AnalysePosition] = []

    # Steuerklassen-Karte aus USt-Tabellenzeilen aufbauen
    # Format: "B= 7,0% 24,25 1,70 25,95"  oder  "fz 19,0% 4,12 6,78 4,90"
    # Ermöglicht Zuordnung nachgestellter Kürzel ("1,99 B", "1,99 fz") zum USt-Satz
    #
    # Voreinstellung: EU/DE Standard-Retail-Codes (A = Regelsatz 19%, B = erm. Satz 7%)
    # Hintergrund: Tesseract liest "A" in der Steuertabelle gelegentlich als "fz" →
    # dann fehlt "A" in der Karte. Die Voreinstellung stellt sicher, dass "Produkt 4,90 A"
    # auch ohne expliziten Tabelleneintrag mit 19% importiert wird.
    # Dokumenten-eigene Tabellenzeilen überschreiben diese Voreinstellung.
    steuerklassen_map: dict[str, str] = {"A": "19", "B": "7"}
    for z_scan in alle_zeilen:
        s_scan = z_scan.strip()
        m_smap = re.match(r"^([A-Za-z]{1,3})[=\s]+(\d+)[,.]?\d*\s*%", s_scan, re.IGNORECASE)
        if (m_smap
                and len(re.findall(r"\d+[,.]\d{2}", s_scan)) >= 2
                and int(m_smap.group(2)) in _GUELTIGE_UST):
            steuerklassen_map[m_smap.group(1).upper()] = m_smap.group(2)

    start, end = 0, len(alle_zeilen)
    for i, z in enumerate(alle_zeilen):
        s = z.strip()
        if _HEADER.search(s):
            start = i + 1
        if i > start and _SUMMENLABEL.match(s) and _BETRAG_END.search(s) and not _RABATT_POSITION_RE.match(s):
            end = i
            break

    prev_zeile = ""   # letzte Zeile ohne Preis → potenzieller Produktname (z.B. "Super 95")
    kontext_ust = ust_satz_default or "0"  # Abschnitts-USt: "19" oder "7" als eigene Zeile (PENNY)

    wartet_auf_bezeichnung: Optional[AnalysePosition] = None  # Issue #525, Böttcher

    for z in alle_zeilen[start:end]:
        s = z.strip()
        if not s:
            prev_zeile = ""
            continue
        # Bezeichnung in der Zeile unter der Positionszeile (Böttcher, Issue #525)
        if wartet_auf_bezeichnung is not None:
            pos_ohne_text, wartet_auf_bezeichnung = wartet_auf_bezeichnung, None
            if (not re.search(r"\d+[,.]\d{2}", s) and not _SUMMENLABEL.match(s)
                    and re.search(r"[A-Za-zÄÖÜäöüß]{3,}", s)):
                pos_ohne_text.beschreibung = s
                continue
        # Positionszeile nur aus Codes: "10 60418b 1 PAK 1 V 11,10 11,10"
        # (Pos Artikel-Nr. Menge ME PE Steuerkennz. Einzelpreis Gesamtpreis)
        m_code = _POS_CODEZEILE_RE.match(s)
        if m_code:
            try:
                menge_d = Decimal(m_code.group("m").replace(",", "."))
                ep = Decimal(_betrag_de(m_code.group("ep")) or "x")
                gp = Decimal(_betrag_de(m_code.group("gp")) or "x")
                passt = menge_d > 0 and abs(ep * menge_d - gp) <= Decimal("0.02")
            except InvalidOperation:
                passt = False
            if passt:
                me = m_code.group("me")
                pos_neu = AnalysePosition(
                    beschreibung=f"Position {m_code.group('pos')}",
                    menge=str(menge_d),
                    einheit=_EINHEIT_MAP.get(me.lower(), me),
                    netto=str(ep),
                    ust_satz=kontext_ust,
                    artikel_nr=m_code.group("art"),
                )
                positionen.append(pos_neu)
                wartet_auf_bezeichnung = pos_neu
                prev_zeile = ""
                continue
        # USt-Abschnitts-Header: "19" oder "7" allein auf einer Zeile → Kontext-USt setzen
        # PENNY druckt die Rate als Gruppen-Header vor jedem Steuerblock
        m_ust_hdr = re.match(r"^(\d{1,2})\s*%?\s*$", s)
        if m_ust_hdr and int(m_ust_hdr.group(1)) in _GUELTIGE_UST:
            kontext_ust = m_ust_hdr.group(1)
            continue
        # USt-Aufschlüsselungszeile überspringen: "A 19 10,08 1,92 12,00" (auch Punktformat)
        if re.match(r"^[A-Z]\s+\d{1,2}\s+\d+[,.]\d{2}\s+\d+[,.]\d{2}\s+\d+[,.]\d{2}\s*$", s):
            continue
        # USt-Aufschlüsselungs-Tabellenzeile mit Dezimalrate: "fz 19,0% 4,12 6,78 4,90"
        # oder "B= 7,0% 24,25 1,70 25,95" – Code + %-Rate + 3 Beträge → kein Positionseintrag
        # Issue #525 (Galaxus): Artikelzeile mit Satzspalte ("Funkmaus schwarz 46537128 1
        # 19.00% 38.57 45.90 38.57 45.90") ist keine Aufschlüsselung - dort steht vor dem
        # Satz nur ein Kürzel oder ein Steuerlabel
        m_pct = re.search(r"\d+[,.]?\d*\s*%", s)
        if m_pct and len(re.findall(r"\d+[,.]\d{2}", s)) >= 3:
            vor_satz = s[:m_pct.start()]
            if (not re.search(r"[A-Za-zÄÖÜäöüß]{3,}", vor_satz)
                    or re.match(r"^\s*(?:mwst|ust|umsatzsteuer|steuer|vat|summe|gesamt|netto|brutto)",
                                vor_satz, re.IGNORECASE)):
                continue
        # Spalten "Menge Satz% Preis exkl. Preis inkl. Betrag exkl. Betrag inkl." (Galaxus)
        m_exin = _EXKL_INKL_ZEILE_RE.match(s)
        if m_exin:
            try:
                menge_d = Decimal(m_exin.group("m").replace(",", "."))
                satz_d = Decimal(m_exin.group("s"))
                pe, pi, be = (Decimal(_betrag_de(m_exin.group(g)) or "x") for g in ("pe", "pi", "be"))
                passt = (abs(pe * (1 + satz_d / 100) - pi) <= Decimal("0.02")
                         and abs(pe * menge_d - be) <= Decimal("0.02"))
            except InvalidOperation:
                passt = False
            if passt and int(satz_d) in _GUELTIGE_UST:
                beschr = re.sub(r"\s+\d{1,2}\.\d{1,2}\.\d{2,4}$", "", m_exin.group("b").strip())
                m_artnr = re.search(r"\s+(\d{5,})$", beschr)
                if m_artnr:
                    beschr = beschr[:m_artnr.start()].strip()
                positionen.append(AnalysePosition(
                    beschreibung=beschr,
                    menge=str(menge_d),
                    einheit="",
                    netto=str(pe),
                    ust_satz=str(int(satz_d)),
                    artikel_nr=m_artnr.group(1) if m_artnr else None,
                ))
                prev_zeile = ""
                continue
        # Mengen-Aufschlüsselung überspringen: "2 Stk x 2,45" / "1,5 l x 1,599" / "2 x 2,45"
        # Format: Zahl [optionale Einheit] × Einzelpreis → ist Preisdetail, keine eigene Position
        if re.match(r"^\d+[,.]?\d*\s+(?:\S+\s+)?[x×]\s+\d+[,.]\d+", s, re.IGNORECASE):
            continue
        # Reine Betragszeile ohne Text ("14,09 2,68 EUR 16,77") = Summen-/Steuerzeile, keine
        # Position - sonst übernahm sie die Beschreibung der Vorzeile (Issue #525, Böttcher)
        if (re.match(r"^[\d\s.,\-€]*(?:EUR)?[\d\s.,\-€]*$", s, re.IGNORECASE)
                and len(re.findall(r"\d+[,.]\d{2}", s)) >= 2):
            prev_zeile = ""
            continue
        m = _BETRAG_END.search(s)
        if not m:
            # Zeile ohne Preis merken (nur wenn sie wie ein Produktname aussieht)
            if (len(s) > 2
                    and not _SUMMENLABEL.match(s)
                    and not re.match(r"^\d+[,.]\d+$", s)
                    # Spaltenkopf-Rest "inkl. USt. inkl. USt." ist kein Produktname (Issue #525)
                    and not re.fullmatch(r"(?:(?:inkl|exkl|zzgl)\.?\s*(?:USt|MwSt)\.?\s*)+", s, re.IGNORECASE)):
                prev_zeile = s
            continue
        betrag = _betrag_de(m.group(1))
        if not betrag:
            continue
        try:
            if Decimal(betrag) == 0:
                continue  # Null-Beträge überspringen; negative Beträge (Rabatte) erlaubt
        except InvalidOperation:
            continue

        vor = s[:m.start()].strip()
        # OCR-Artefakt: führendes Sonderzeichen entfernen
        # Kassenbon-Asterisks → Leerzeichen → bleibt manchmal " oder ` am Anfang
        vor = re.sub(r'^[“”"""\'`°]+\s*', '', vor).strip()
        if not vor or (_SUMMENLABEL.match(vor) and not _RABATT_POSITION_RE.match(vor)):
            continue
        # Abgesetztes Minus vor dem Betrag ("... 6M - 21,01 €", Issue #438): _BETRAG_END
        # liest dann nur "21,01". Als negativ werten nur bei eindeutigen Abzugs-Positionen,
        # sonst könnte ein Gedankenstrich als Trenner ("Artikel - 5,00") ein Vorzeichen werden.
        if vor.endswith(("-", "–")):
            vor = vor[:-1].strip()
            if re.search(r"rabatt|gutschrift|nachlass|abzug|erstattung", vor, re.IGNORECASE):
                betrag = str(-abs(Decimal(betrag)))

        # USt aus trailing-% (Gruppe 2) oder aus Inline-% in vor bestimmen
        # Dezimale Sätze wie "19,0%" / "7,0%" werden auf den Ganzzahlteil reduziert.
        ust_pos = ust_satz_default or "0"
        if m.group(2) and int(m.group(2)) in _GUELTIGE_UST:
            ust_pos = m.group(2)
        else:
            # Am Zeilenende von vor: "19,0 %" / "7 %" / "19 %"
            m_ust = re.search(r"(\d+)[,.]?\d*\s*%\s*$", vor)
            if m_ust and int(m_ust.group(1)) in _GUELTIGE_UST:
                ust_pos = m_ust.group(1)
                vor = vor[:m_ust.start()].strip()
            else:
                # % irgendwo in der Zeile (z.B. "19,0 % MwSt", "B 19,0% Produktname")
                m_ust2 = re.search(r"\b(\d+)[,.]?\d*\s*%", vor)
                if m_ust2 and int(m_ust2.group(1)) in _GUELTIGE_UST:
                    ust_pos = m_ust2.group(1)

        # Zweiten Betrag (Einzelpreis) in vor abschneiden
        einzelpreis: Optional[str] = None
        m2 = _BETRAG_END.search(vor)
        if m2:
            einzelpreis = _betrag_de(m2.group(1))
            vor = vor[:m2.start()].strip()

        # Nackter USt-Satz (ohne %) am Zeilenende → aus Beschreibung entfernen
        m_naked = re.search(r"(?<!\d)(\d{1,2})\s*$", vor)
        if m_naked and int(m_naked.group(1)) in _GUELTIGE_UST:
            if ust_pos == (ust_satz_default or "0"):
                ust_pos = m_naked.group(1)
            vor = vor[:m_naked.start()].strip()

        # Steuerklassen-Präfix entfernen: "B 19,0%" / "A 7%" / "B" am Zeilenanfang
        # Typisch auf Tankquittungen: Steuerklasse + Satz steht vor dem Produktnamen
        m_stklasse = re.match(r"^[A-C]\s+\d+[,.]?\d*\s*%\s*", vor, re.IGNORECASE)
        if m_stklasse:
            rest = vor[m_stklasse.end():].strip()
            if len(rest) >= 2:          # Produktname muss noch übrig bleiben
                vor = rest
                if ust_pos == (ust_satz_default or "0"):
                    m_stk_ust = re.search(r"(\d+)[,.]?\d*", m_stklasse.group(0))
                    if m_stk_ust and int(m_stk_ust.group(1)) in _GUELTIGE_UST:
                        ust_pos = m_stk_ust.group(1)

        # Nachgestelltes Steuerklassen-Kürzel (group(3) von _BETRAG_END) über die
        # Steuerklassen-Karte auflösen: "Produkt 1,99 B" → B aus "B= 7,0% ..." → 7%
        # Greift auch bei 2-Zeichen-Codes wie "fz" die _BETRAG_END jetzt erfasst
        # Fallback: Kontext-USt aus Abschnitts-Header ("19" / "7" als eigene Zeile, PENNY)
        if ust_pos == (ust_satz_default or "0"):
            stk_code = (m.group(3) or "").upper().strip()
            if stk_code and stk_code in steuerklassen_map:
                ust_pos = steuerklassen_map[stk_code]
            elif kontext_ust != (ust_satz_default or "0"):
                ust_pos = kontext_ust

        # Artikelnummer am Anfang: Ziffernfolge (≥4) oder alphanumerischer Code mit Trennzeichen
        artikel_nr: Optional[str] = None
        m_artnr = re.match(
            r"^(\d{4,}|[A-Z]{1,5}[-./]\d{2,}|[A-Z]{2,}\d{2,})\s+(?=[A-Za-zÀ-ž])",
            vor, re.IGNORECASE,
        )
        if m_artnr and len(vor) - len(m_artnr.group(0)) >= 3:
            artikel_nr = m_artnr.group(1)
            vor = vor[m_artnr.end():].strip()

        # Menge am Anfang: "2x", "4 Std", "1,5 kg" …
        menge, einheit = "1.000", "Stück"
        vor_ohne_menge = vor  # für den Fall, dass die Zahl keine Menge war (siehe unten)
        # Format "[TypCode] [Qty] Beschreibung" (z.B. "A 1 TLD Domain"): einzelner Buchstabe + Zahl
        m_typ_q = re.match(r"^[A-Z]\s+(\d+(?:[,.]\d+)?)\s+(?=[A-Za-zÀ-ž])", vor, re.IGNORECASE)
        if m_typ_q:
            try:
                menge = f"{float(m_typ_q.group(1).replace(',', '.')):.3f}"
            except ValueError:
                pass
            vor = vor[m_typ_q.end():].strip()
        m_menge = re.match(r"^(\d+(?:[,.]\d+)?)\s*", vor)
        if m_menge:
            nach_zahl = vor[m_menge.end():]
            m_x = re.match(r"^([xX×])\s*", nach_zahl)
            m_ein = _EINHEIT.match(nach_zahl)
            if m_x or m_ein:
                try:
                    menge = f"{float(m_menge.group(1).replace(',', '.')):.3f}"
                except ValueError:
                    pass
                if m_ein:
                    roh = m_ein.group(1).rstrip(". ").lower()
                    einheit = _EINHEIT_MAP.get(roh, m_ein.group(1).rstrip("."))
                    vor = nach_zahl[m_ein.end():].strip()
                else:
                    vor = nach_zahl[m_x.end():].strip()

        # ── Menge mitten in der Beschreibung (z.B. "Super 95  32,69 l  1,759 €/l")
        # Tritt auf wenn der Produktname vor der Mengenzahl steht (Tankquittung, Waage-Bon …)
        if menge == "1.000" and einheit == "Stück":
            m_menge_mitte = re.search(
                r"(?<!\d)(\d+[,.]\d+)\s*(l(?:iter)?|kg|g|ml|m³|m²|km)\b",
                vor, re.IGNORECASE,
            )
            if m_menge_mitte:
                try:
                    menge = f"{float(m_menge_mitte.group(1).replace(',', '.')):.3f}"
                except ValueError:
                    pass
                einheit_roh = m_menge_mitte.group(2).lower().rstrip(".")
                einheit = {
                    "l": "l", "liter": "l",
                    "kg": "kg", "g": "g", "ml": "ml",
                    "m³": "m³", "m²": "m²", "km": "km",
                }.get(einheit_roh, m_menge_mitte.group(2))
                vor_neu = vor[:m_menge_mitte.start()].strip()
                if len(vor_neu) >= 2:
                    vor = vor_neu
                # sonst: Menge war am Anfang, kein Produktname davor

        # ── Preis-pro-Einheit aus Beschreibung entfernen
        # "× 1,759 €/l" / "à 1,759 €/l" / "@ 1,759 €/l" am Zeilenende
        vor = re.sub(
            r"\s*[×xXà@]\s*\d+[,.]\d+\s*(?:€|EUR)?/\S+\s*$", "", vor
        ).strip()
        # "1,759 €/l" ohne Multiplikationszeichen (falls noch nicht entfernt)
        vor = re.sub(
            r"\s+\d+[,.]\d+\s*(?:€|EUR)/\S+\s*$", "", vor
        ).strip()

        # ── Produktname aus vorheriger Zeile wenn Beschreibung leer/bedeutungslos
        # (mehrzeiliges Format: "Super 95\n32,69 l × 1,759 €/l  57,48 €")
        # Auch bei reinen Mengenzeilen wie "88 Liter" oder "34,89 l" → Produktname davor verwenden
        _ist_reine_menge = re.match(
            r'^\d+[,.]?\d*\s+(?:Liter|ltr|[Ll](?:tr)?\.?\b|[Kk][Gg]\b|[Gg]\b|[Mm][Ll]\b|'
            r'm³|kWh|kwh|Stk\.?|Stück|[Hh](?:rs?|std)?\.?\b|m\b|km\b)\s*$',
            vor, re.IGNORECASE
        )
        if prev_zeile and (len(vor) < 2 or re.match(r"^[\d×xXà@€/,.:\s]+$", vor) or _ist_reine_menge):
            vor = prev_zeile
        elif re.match(r"^[\d€/,.:\s]+$", vor) and re.search(r"\d+[,.]\d{2}", vor):
            # nur Beträge übrig ("6,19 €" bei OCR mit Spaltenlayout) - Beschreibung steht
            # woanders, neutrale Bezeichnung statt eines Betrags als Text (Issue #525)
            vor = f"Position {len(positionen) + 1}"
        prev_zeile = ""  # nach jeder gefundenen Position zurücksetzen

        # Issue #525: Der Betrag am Zeilenende ist der Zeilenbetrag, das Formular rechnet aber
        # Menge × Einzelpreis. Bei Menge ≠ 1 muss das wieder den Zeilenbetrag ergeben:
        # - passender Einzelpreis in der Zeile → den übernehmen
        # - Einzelpreis = Zeilenbetrag ("2 kg - Paket 6,19 € 6,19 €") → Zahl war keine Menge
        # - kein Einzelpreis (Tankquittung "32,69 l … 57,48") → Einzelpreis = Betrag / Menge
        try:
            menge_d = Decimal(menge)
            if menge_d not in (0, 1):
                betrag_d = Decimal(betrag)
                einzel_d = Decimal(einzelpreis) if einzelpreis else None
                if einzel_d is not None and abs(einzel_d * menge_d - betrag_d) <= Decimal("0.02"):
                    betrag = str(einzel_d)
                elif einzel_d is not None and einzel_d == betrag_d:
                    menge, einheit = "1.000", "Stück"
                    if len(vor_ohne_menge) >= 2:
                        vor = vor_ohne_menge
                else:
                    betrag = str((betrag_d / menge_d).quantize(Decimal("0.0001"), ROUND_HALF_UP))
        except (InvalidOperation, ZeroDivisionError):
            pass

        if len(vor) < 2 or re.match(r"^\d+$", vor):
            continue
        # Währungssymbol allein → keine valide Beschreibung
        # (z.B. OCR trennt "SUMME" und "EUR 30,85" auf eigene Zeilen → vor = "EUR")
        if re.match(r"^(?:€|EUR|CHF|USD|GBP)\s*$", vor, re.IGNORECASE):
            continue

        positionen.append(AnalysePosition(
            beschreibung=vor,
            menge=menge,
            einheit=einheit,
            netto=betrag,
            ust_satz=ust_pos,
            artikel_nr=artikel_nr,
        ))

    if len(positionen) == 1 and len(positionen[0].beschreibung) < 5:
        return []
    return positionen


def _extrahiere_positionen_multi_amt(lines: list[str], ust_satz_default: Optional[str]) -> list["AnalysePosition"]:
    """
    Erkennt Positionen bei denen Beschreibung und Beträge auf getrennten Zeilen stehen.
    Muster: 'qty net EUR brut EUR total EUR' als eigene Zeile, Beschreibung davor.
    """
    # EUR kann direkt an der nächsten Zahl kleben: "37,73 EUR44,90" → \s*EUR\s*
    _AMT3 = re.compile(
        r"^(\d+(?:[,.]\d+)?)\s+"
        r"(\d{1,3}(?:\.\d{3})*,\d{2})\s*EUR\s*"
        r"(\d{1,3}(?:\.\d{3})*,\d{2})\s*EUR\s*"
        r"(\d{1,3}(?:\.\d{3})*,\d{2})\s*EUR\s*$",
        re.IGNORECASE,
    )
    _ARTNR = re.compile(
        r"^(\d{4,}|[A-Z]{1,5}[-./]\d{2,}|[A-Z]{2,}\d{2,})\s+(?=[A-Za-zÀ-ž])",
        re.IGNORECASE,
    )
    positionen: list[AnalysePosition] = []
    for i, line in enumerate(lines):
        m = _AMT3.match(line.strip())
        if not m:
            continue
        desc_parts: list[str] = []
        for j in range(i - 1, max(i - 6, -1), -1):
            prev = lines[j].strip()
            if not prev:
                break
            if re.search(r"PosNr|Pos\.?\s*Nr|Bezeichn|Descrip", prev, re.IGNORECASE):
                break
            desc_parts.insert(0, prev)
        desc = " ".join(desc_parts).strip()
        desc = re.sub(r"^\d+\s+", "", desc, count=1)  # führende Pos-Nr entfernen
        if len(desc) < 2:
            continue
        # Artikelnummer am Anfang extrahieren
        artikel_nr: Optional[str] = None
        m_artnr = _ARTNR.match(desc)
        if m_artnr and len(desc) - len(m_artnr.group(0)) >= 3:
            artikel_nr = m_artnr.group(1)
            desc = desc[m_artnr.end():].strip()
        try:
            qty_dec = Decimal(m.group(1).replace(",", "."))
            ep_net_dec = Decimal(m.group(2).replace(",", "."))
            netto_pos = str((qty_dec * ep_net_dec).quantize(Decimal("0.01")))
            menge_str = str(qty_dec.quantize(Decimal("0.001")))
        except (InvalidOperation, Exception):
            netto_pos = _betrag_de(m.group(4)) or "0.00"
            menge_str = "1.000"
        positionen.append(AnalysePosition(
            beschreibung=desc,
            menge=menge_str,
            einheit="Stück",
            netto=netto_pos,
            ust_satz=ust_satz_default or "0",
            artikel_nr=artikel_nr,
        ))
    return positionen


def _extrahiere_positionen_pos_kassenbeleg(text: str) -> list["AnalysePosition"]:
    """
    POS-Kassenbons: pypdf extrahiert jede Tabellenspalte als eigene Zeile.
    Format nach 'Gesamt €'-Header: A / 1 / Beschreibung / 19 / 10,00 / 10,00 (je Zeile)
    """
    lines = text.split("\n")

    # Header-Ende: "Gesamt €" nach "Anzahl" + "Beschreibung" in den vorangegangenen Zeilen
    header_end = -1
    for i, line in enumerate(lines):
        if re.match(r"^\s*Gesamt\s*€?\s*$", line.strip(), re.IGNORECASE):
            block = " ".join(l.strip() for l in lines[max(0, i - 5):i + 1]).lower()
            if "anzahl" in block and "beschreibung" in block:
                header_end = i
                break

    if header_end < 0:
        return []

    # Daten bis "Summe"
    summe_idx = len(lines)
    for i in range(header_end + 1, len(lines)):
        if re.match(r"^\s*Summe\s*$", lines[i].strip(), re.IGNORECASE):
            summe_idx = i
            break

    data_lines = [l.strip() for l in lines[header_end + 1:summe_idx] if l.strip()]

    def _parse_pos_betrag(s: str) -> Optional[str]:
        try:
            return str(Decimal(s.replace(".", "").replace(",", ".")).quantize(Decimal("0.01")))
        except Exception:
            return None

    positionen: list[AnalysePosition] = []
    i = 0
    while i < len(data_lines):
        if not re.match(r"^[A-Z]$", data_lines[i]):
            i += 1
            continue
        i += 1  # TypeCode

        if i >= len(data_lines) or not re.match(r"^\d+$", data_lines[i]):
            continue
        try:
            menge = f"{float(data_lines[i]):.3f}"
        except ValueError:
            menge = "1.000"
        i += 1

        # Beschreibung: alles bis zur USt%-Zahl (1-2stellig)
        beschreibung_parts: list[str] = []
        while i < len(data_lines) and not re.match(r"^\d{1,2}$", data_lines[i]):
            beschreibung_parts.append(data_lines[i])
            i += 1

        if not beschreibung_parts or i >= len(data_lines):
            continue

        beschreibung = " ".join(beschreibung_parts)
        ust_satz = data_lines[i]
        i += 1

        if i + 1 >= len(data_lines):
            continue

        i += 1  # Einzelpreis (überspringen; Gesamt reicht)
        gesamt = _parse_pos_betrag(data_lines[i])
        i += 1

        if gesamt is None:
            continue

        positionen.append(AnalysePosition(
            beschreibung=beschreibung,
            menge=menge,
            einheit="Stück",
            netto=gesamt,
            ust_satz=ust_satz,
        ))

    return positionen


def _extrahiere_positionen_telecom(text: str) -> list["AnalysePosition"]:
    """
    Telekommunikationsrechnungen (Vodafone, Telekom): pdfplumber liefert Zeilen
    im Format  "1 Beschreibung - Detail (Datum) Betrag MwSt%"
    Beispiel:  "1 DSLAnschluss - Monatspreis (03.01.25-02.02.25) 0,0000 19"
    """
    positionen: list[AnalysePosition] = []
    # Muster: Anzahl  Beschreibung  Betrag(xx,xxxx)  MwSt(1-2 Ziffern)
    _pat = re.compile(
        r"^(\d+)\s+(.+?)\s+(\d+[,\.]\d+)\s+(\d{1,2})\s*$"
    )
    for line in text.splitlines():
        m = _pat.match(line.strip())
        if not m:
            continue
        menge   = m.group(1)
        beschr  = m.group(2).strip()
        betrag  = _betrag_de(m.group(3))
        ust_satz = m.group(4)
        if not betrag:
            continue
        # Abschnittsüberschriften (kein "-" im Beschreibungsteil → überspringen)
        if not re.search(r"-", beschr):
            continue
        positionen.append(AnalysePosition(
            beschreibung=beschr,
            menge=menge,
            einheit="",
            netto=betrag,
            ust_satz=ust_satz,
        ))
    return positionen


# Issue #525 (Böttcher): Positionszeile ohne Bezeichnung, die folgt in der nächsten Zeile
# "10 60418b 1 PAK 1 V 11,10 11,10" = Pos ArtNr Menge ME [PE] [Steuerkennz.] Einzelpreis Gesamtpreis
_POS_CODEZEILE_RE = re.compile(
    r"^(?P<pos>\d{1,4})\s+(?P<art>\S+)\s+(?P<m>\d+(?:,\d+)?)\s+(?P<me>[A-Za-z]{1,5}\.?)\s+"
    r"(?:\d+\s+)?(?:[A-Z]\s+)?"
    r"(?P<ep>-?\d{1,3}(?:\.\d{3})*,\d{2})\s+(?P<gp>-?\d{1,3}(?:\.\d{3})*,\d{2})$"
)

# Issue #525 (Galaxus): "Bezeichnung [ArtNr] [Datum] Menge 19.00% Preis-exkl Preis-inkl Betrag-exkl Betrag-inkl"
_BETRAG_SPALTE = r"\d{1,3}(?:[.,]\d{3})*[.,]\d{2}"
_EXKL_INKL_ZEILE_RE = re.compile(
    rf"^(?P<b>.*[A-Za-zÄÖÜäöüß]{{3,}}.*?)\s+(?P<m>\d+(?:[,.]\d+)?)\s+(?P<s>\d{{1,2}})(?:[.,]\d+)?\s*%\s+"
    rf"(?P<pe>{_BETRAG_SPALTE})\s+(?P<pi>{_BETRAG_SPALTE})\s+(?P<be>{_BETRAG_SPALTE})\s+{_BETRAG_SPALTE}$"
)

# Issue #525: Telekommunikationszeilen mit Netto auf 4 Nachkommastellen
# otelo:    "Allnet-Flat 01.03.2026 - 31.03.2026 19% 16,7983"   (Satz vor dem Netto)
# Vodafone: "GigaZuhause 01.03.26-31.03.26 1 16,7984 19 % 19,99" (Zeitraum Menge Netto Satz Brutto)
_TELKO_SATZ_NETTO_RE = re.compile(
    r"^(?P<b>.+?)\s+(?P<s>\d{1,2})\s*%\s+(?P<n>-?\d{1,3}(?:\.\d{3})*,\d{2,4})$"
)
_TELKO_SPALTEN_RE = re.compile(
    r"^(?P<b>.*?)\s*(?P<z>\d{2}\.\d{2}\.\d{2,4}\s*-\s*\d{2}\.\d{2}\.\d{2,4})\s+(?P<m>\d+(?:,\d+)?)\s+"
    r"(?P<n>-?\d{1,3}(?:\.\d{3})*,\d{2,4})\s+(?P<s>\d{1,2})\s*%\s+-?\d{1,3}(?:\.\d{3})*,\d{2}$"
)
# Kundenanschrift, die bei Spaltenlayouts vorn in die Positionszeile rutscht ("Musterstr. 4 …")
_FUEHRENDE_STRASSE_RE = re.compile(
    r"^\S*(?:str\.|straße|strasse|weg|gasse|allee|platz|ring|damm)\s+\d+\s?[a-zA-Z]?\s+", re.IGNORECASE,
)


_SPALTENKOPF_BEZEICHNUNG_RE = re.compile(
    r"^(?:Artikel|Artikelbezeichnung|Bezeichnung|Beschreibung|Leistung|Leistungsbeschreibung|Produkt)$",
    re.IGNORECASE,
)
_KEINE_BEZEICHNUNG_RE = re.compile(
    r"rechnung|datum|nummer|menge|summe|seite|preis|betrag|steuer|ust|mwst|kunde|auftrag",
    re.IGNORECASE,
)


def _bezeichnungen_aus_spalte(text: str, positionen: list["AnalysePosition"]) -> None:
    """Issue #525 (DHL, OCR): Tabelle spaltenweise gelesen - unter dem allein stehenden
    Spaltenkopf "Artikelbezeichnung" stehen alle Bezeichnungen, die Betragszeilen folgen
    weiter unten ohne Text. Passt die Zahl der Textzeilen genau zur Zahl der Positionen
    (und folgt danach ein Label statt weiterer Bezeichnungen), werden sie der Reihe nach
    zugeordnet. Sonst bleibt alles unverändert."""
    if not positionen:
        return
    zeilen = [z.strip() for z in text.split("\n") if z.strip()]
    for i, z in enumerate(zeilen):
        if not _SPALTENKOPF_BEZEICHNUNG_RE.match(z):
            continue
        kandidaten = zeilen[i + 1:i + 1 + len(positionen)]
        danach = zeilen[i + 1 + len(positionen)] if i + 1 + len(positionen) < len(zeilen) else ""
        if (len(kandidaten) == len(positionen)
                and all(re.search(r"[A-Za-zÄÖÜäöüß]{3,}", k) and not re.search(r"\d+[,.]\d{2}", k)
                        and not _KEINE_BEZEICHNUNG_RE.search(k) for k in kandidaten)
                and (not danach or _KEINE_BEZEICHNUNG_RE.search(danach))):
            for p, k in zip(positionen, kandidaten):
                p.beschreibung = k
        return


def _extrahiere_positionen_telko_netto(text: str) -> list["AnalysePosition"]:
    """Positionen aus Telekommunikationsrechnungen mit 4-stelligen Netto-Beträgen.
    Nullpositionen (inklusive Optionen) entfallen; eine Zeile ohne Beschreibung, die eine
    bereits erfasste Position wiederholt (Vodafone-Vertragsübersicht), ebenfalls."""
    positionen: list[AnalysePosition] = []
    gesehen: set[tuple[str, str]] = set()
    for line in text.splitlines():
        s = line.strip()
        m = _TELKO_SPALTEN_RE.match(s)
        if m:
            menge, zeitraum = m.group("m").replace(",", "."), m.group("z")
        else:
            m = _TELKO_SATZ_NETTO_RE.match(s)
            if not m:
                continue
            menge, zeitraum = "1", ""
        satz = m.group("s")
        netto = _betrag_de(m.group("n"))
        if not netto or int(satz) not in _GUELTIGE_UST:
            continue
        try:
            if Decimal(netto) == 0:
                continue
        except InvalidOperation:
            continue
        beschr = _FUEHRENDE_STRASSE_RE.sub("", m.group("b").strip()).strip()
        if re.match(r"^(?:umsatzsteuer|mwst|ust|netto|brutto|summe|zwischensumme|gesamt)",
                    beschr, re.IGNORECASE):
            continue
        if (netto, zeitraum) in gesehen and not beschr:
            continue
        gesehen.add((netto, zeitraum))
        positionen.append(AnalysePosition(
            beschreibung=beschr or f"Leistung {zeitraum}".strip(),
            menge=menge,
            einheit="",
            netto=netto,
            ust_satz=satz,
        ))
    return positionen


def _finde_tesseract_binary() -> str | None:
    """
    Gibt den Pfad zur tesseract-Binärdatei zurück oder None.
    Prüft zuerst PATH, dann bekannte Installationsverzeichnisse.
    Hintergrund: Paketmanager (winget, apt, brew) aktualisieren den Benutzer-PATH
    im System, aber der laufende Prozess erbt den alten PATH – selbst nach App-
    Neustart kann das auf Windows passieren, weil Explorer die Umgebungsvariablen
    erst nach Abmeldung neu einliest.
    """
    import shutil as _shutil
    import platform as _platform
    import os as _os

    pfad = _shutil.which("tesseract")
    if pfad:
        return pfad

    bekannte: dict[str, list[str]] = {
        "Windows": [
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            _os.path.join(_os.environ.get("LOCALAPPDATA", ""), r"Programs\Tesseract-OCR\tesseract.exe"),
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        ],
        "Darwin": [
            "/opt/homebrew/bin/tesseract",   # Apple Silicon
            "/usr/local/bin/tesseract",       # Intel
        ],
        "Linux": [
            "/usr/bin/tesseract",
            "/usr/local/bin/tesseract",
        ],
    }
    for p in bekannte.get(_platform.system(), []):
        if p and _os.path.isfile(p):
            return p
    return None


import contextlib


@contextlib.contextmanager
def _tesseract_subprocess_env_fix():
    """
    Der PyInstaller-Onefile-Bootloader setzt LD_LIBRARY_PATH auf sein
    Extraktionsverzeichnis, damit die mitgelieferten Shared Libraries gefunden
    werden (und sichert den ursprünglichen Wert in LD_LIBRARY_PATH_ORIG).
    pytesseract ruft das System-Tesseract per subprocess auf und erbt dabei
    unveraendert die komplette Prozessumgebung - das System-Binary versucht dann,
    seine eigenen dynamischen Bibliotheken (libleptonica, libjpeg, ...) aus dem
    PyInstaller-Temp-Verzeichnis zu laden statt aus dem System, was zu
    Ladefehlern fuehrt (Tesseract "installiert", OCR schlaegt trotzdem fehl).
    Empfohlener Fix laut PyInstaller-Recipe:
    https://github.com/pyinstaller/pyinstaller/wiki/Recipe-subprocess-and-onefile-apps
    Außerhalb eines PyInstaller-Onefile-Bundles (z.B. normaler venv-Betrieb) ist
    LD_LIBRARY_PATH_ORIG nicht gesetzt - dann greift dieser Fix gar nicht ein.
    """
    import os as _os
    key = "LD_LIBRARY_PATH"
    orig_key = key + "_ORIG"
    if orig_key not in _os.environ:
        yield
        return
    saved = _os.environ.get(key)
    orig = _os.environ.get(orig_key)
    if orig:
        _os.environ[key] = orig
    else:
        _os.environ.pop(key, None)
    try:
        yield
    finally:
        if saved is not None:
            _os.environ[key] = saved
        else:
            _os.environ.pop(key, None)


def _ocr_pdf(pdf_bytes: bytes) -> "tuple[str, str]":
    """
    OCR-Fallback für gescannte PDFs / Foto-Scans.
    Gibt (extrahierter_text, warnung_wenn_fehler) zurück.

    Abhängigkeiten:
    - pymupdf  (pip install pymupdf)  – Seiten-Rendering, keine Systemabhängigkeit
    - pytesseract (pip install pytesseract) + tesseract-ocr (Systempaket)
      Linux:   sudo apt install tesseract-ocr tesseract-ocr-deu
      Windows: https://github.com/UB-Mannheim/tesseract/wiki
    """
    try:
        import fitz  # pymupdf
    except ImportError:
        return "", "OCR nicht verfügbar: 'pymupdf' fehlt (pip install pymupdf)."
    except Exception as e:
        # Issue #493: ein Import kann auch mit anderen Fehlern scheitern (z. B. fehlende
        # Datendateien im gebündelten Sidecar) - lesbare Meldung statt Serverfehler
        return "", f"OCR nicht verfügbar: PDF-Bibliothek konnte nicht geladen werden ({type(e).__name__})."

    try:
        import pytesseract
        from PIL import Image
        import io as _io
    except ImportError:
        return "", "OCR nicht verfügbar: 'pytesseract' fehlt (pip install pytesseract)."

    # Tesseract-Binary explizit setzen (PATH wird nicht immer aktualisiert)
    tess_bin = _finde_tesseract_binary()
    if not tess_bin:
        return "", "TESSERACT_FEHLT"
    pytesseract.pytesseract.tesseract_cmd = tess_bin

    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        return "", f"PDF konnte nicht für OCR geöffnet werden: {exc}"

    texte: list[str] = []
    for page in doc:
        # 300 DPI – optimale Auflösung für OCR (scale = DPI / 72)
        mat = fitz.Matrix(300 / 72, 300 / 72)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        img = Image.open(_io.BytesIO(pix.tobytes("png")))
        try:
            with _tesseract_subprocess_env_fix():
                texte.append(
                    pytesseract.image_to_string(img, lang="deu+eng", config="--psm 3")
                )
        except pytesseract.TesseractNotFoundError:
            return "", "TESSERACT_FEHLT"
        except Exception as exc:
            return "", f"OCR-Fehler auf Seite {page.number + 1}: {exc}"

    return "\n".join(texte), ""


# ---------------------------------------------------------------------------
# Text-Extraktion (Schritt 1–3, kein Parsing)
# ---------------------------------------------------------------------------

_CID_RE = re.compile(r"\(cid:\d+\)")


def _ist_unlesbar(text: str) -> bool:
    """Issue #525: Schriften ohne Unicode-Zuordnung liefern nur "(cid:20)(cid:24)…" - formal
    Text, inhaltlich Zeichensalat. Dann wie ein Scan behandeln (OCR), statt nichts zu erkennen."""
    if not text.strip():
        return True
    cid_anteil = sum(len(m) for m in _CID_RE.findall(text))
    if cid_anteil > 0.3 * len(text):
        return True
    # pypdf liefert dieselben Glyphen als Steuerzeichen ("\x14\x18\x17…") statt "(cid:…)"
    zeichen = [c for c in text if not c.isspace()]
    steuer = sum(1 for c in zeichen if ord(c) < 32)
    return bool(zeichen) and steuer > 0.2 * len(zeichen)


def _extrahiere_text(pdf_bytes: bytes) -> "tuple[str, list[str]]":
    """Rohtext aus PDF extrahieren – pdfplumber → pypdf → OCR.
    Gibt (text, warnungen) zurück; text ist leer wenn alle Methoden scheitern.
    """
    import io
    warnungen: list[str] = []
    text = ""

    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            text = "\n".join((page.extract_text() or "") for page in pdf.pages)
    except Exception:
        pass

    if _ist_unlesbar(text):
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(pdf_bytes))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as exc:
            if not text.strip():
                return "", ["Kein eingebettetes XML – Textextraktion fehlgeschlagen.", str(exc)]

    if _ist_unlesbar(text):
        ocr_text, ocr_warnung = _ocr_pdf(pdf_bytes)
        if ocr_text.strip():
            text = ocr_text
            warnungen.append("Kein eingebettetes XML – Text per OCR erkannt, bitte prüfen.")
        else:
            w = ["Kein eingebettetes XML – kein extrahierbarer Text (gescanntes Dokument?)."]
            if ocr_warnung:
                w.append(ocr_warnung)
            return "", w

    return text, warnungen


def _normalisiere_text(text: str) -> str:
    """Sonderzeichen und OCR-Artefakte bereinigen – gilt für alle Belegtypen."""
    # * → Leerzeichen (Kassenbons: "*Super 95*", Tankquittungen: "57,48 *")
    text = text.replace("*", " ")
    # Mehrfach-Leerzeichen zusammenführen
    text = re.sub(r"[ \t]{2,}", " ", text)
    # OCR-Artefakt: "25, 95" → "25,95"
    text = re.sub(r"(\d),\s+(\d{2})\b", r"\1,\2", text)
    # OCR-Artefakt: "01. 02. 2025" → "01.02.2025"
    text = re.sub(r"(\d{1,2})\.\s+(\d{1,2})\.\s+(20\d{2}|\d{2})\b", r"\1.\2.\3", text)
    return text


# Issue #438: Lieferantenadresse aus PDF-Text (nur Heuristik, Ergebnis landet editierbar im Formular)
# "40839 Ratingen" / "40839Ratingen" (pdfplumber ohne Leerzeichen) / "D-40839 Ratingen"
_PLZ_ORT_RE = re.compile(r"^(?:D\s*-\s*)?(\d{5})\s*([A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß .\-/()]{1,40})$")
# "Musterstraße 12a" / "Am Markt 3-5" / "Musterstraße12" / "Postfach 10 10 52"
_STRASSE_RE = re.compile(
    r"^(?:Postfach\s*[\d ]{2,12}"
    r"|[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß .\-]{1,60}?\s*\d{1,4}\s*[a-zA-Z]?(?:\s*[-/]\s*\d{1,4}\s*[a-zA-Z]?)?)$"
)
_ADRESS_TRENNER_RE = re.compile(r"\s*[,·•|]\s*|\s+[-–]\s+")
# Ausgeschriebene Monate ("17. März 2026") - lange Namen vor Abkürzungen (Regex-Alternation)
_MONATE = {
    "januar": 1, "februar": 2, "märz": 3, "maerz": 3, "april": 4, "mai": 5, "juni": 6,
    "juli": 7, "august": 8, "september": 9, "oktober": 10, "november": 11, "dezember": 12,
    "jan": 1, "feb": 2, "mär": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sept": 9,
    "sep": 9, "okt": 10, "nov": 11, "dez": 12,
}
# Zeile, die nur aus Firmenname + Rechtsform besteht ("Vodafone GmbH", "Muster & Co. KG")
_NUR_FIRMENNAME_RE = re.compile(
    r"^[A-Za-zÄÖÜäöüß][\wÄÖÜäöüß&.'\- ]{0,50}?\s"
    r"(?:GmbH(?:\s*&\s*Co\.?\s*KG)?|AG|UG(?:\s*\(haftungsbeschränkt\))?|KG|OHG|GbR|SE|e\.\s?K\.|e\.\s?V\.)$"
)


def _extrahiere_lieferant_adresse(lines: list[str], name_zeile: int, name: str) -> dict:
    """Straße/PLZ/Ort des Lieferanten suchen – im Rest der Namenszeile
    ("Vodafone GmbH, Postfach 10 10 52, 40839 Ratingen") oder in den direkt folgenden Zeilen.

    Nur wenn eine PLZ+Ort gefunden wird; die Straße zählt nur, wenn sie unmittelbar davor steht.
    Bewusst eng gefasst: lieber keine Adresse als die des Rechnungsempfängers.
    """
    zeile = lines[name_zeile]
    if zeile.startswith(name) and zeile != name:
        rest = zeile[len(name):]
        kandidaten = [s.strip() for s in _ADRESS_TRENNER_RE.split(rest) if s.strip()]
    else:
        # Name umfasst die ganze Zeile ("Firma GmbH · Weg 12 · 50667 Köln" – die Namenserkennung
        # trennt nur am Komma): Zeile selbst zerlegen, erstes Segment ist der Name
        kandidaten = [s.strip() for s in _ADRESS_TRENNER_RE.split(zeile) if s.strip()][1:]
    kandidaten += lines[name_zeile + 1:name_zeile + 4]

    for i, segment in enumerate(kandidaten):
        m = _PLZ_ORT_RE.match(segment)
        if not m:
            continue
        adresse = {"lieferant_plz": m.group(1), "lieferant_ort": m.group(2).strip()}
        if i > 0 and _STRASSE_RE.match(kandidaten[i - 1]):
            strasse = re.sub(r"\s+", " ", kandidaten[i - 1]).strip()
            # pdfplumber ohne Leerzeichen: "Musterstraße12" → "Musterstraße 12"
            strasse = re.sub(r"(?<=[A-Za-zäöüß.])(?=\d)", " ", strasse, count=1)
            adresse["lieferant_strasse"] = strasse
        return adresse
    return {}


# ---------------------------------------------------------------------------
# Basisklasse + Spezialisierungen
# ---------------------------------------------------------------------------

def _warne_bei_summenabweichung(
    felder: dict, positionen: "list[AnalysePosition]", modus: str, warnungen: list,
) -> None:
    """Issue #525: Das Formular rechnet die Summe aus den Positionen neu - weichen sie vom
    erkannten Gesamtbetrag ab, wäre die Rechnung still falsch. Positionen werden bewusst NICHT
    verworfen (Abbild der Rechnung, Issue #119: Verwerfen traf korrekte Rabatt-Positionen),
    nur ein sichtbarer Hinweis."""
    if not positionen or not felder.get("gesamt_brutto"):
        return
    try:
        brutto_beleg = Decimal(felder["gesamt_brutto"])
        summe = Decimal("0")
        for p in positionen:
            zeile = Decimal(p.menge) * Decimal(p.netto)
            if modus != "brutto":
                zeile *= 1 + Decimal(p.ust_satz or "0") / 100
            summe += zeile
        summe = summe.quantize(Decimal("0.01"), ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return
    if abs(summe - brutto_beleg) > Decimal("0.05"):
        def eur(d: Decimal) -> str:
            return f"{d:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        warnungen.append(
            f"Die erkannten Positionen ergeben {eur(summe)} €, der Beleg weist {eur(brutto_beleg)} € aus "
            "– bitte Positionen und Beträge prüfen."
        )


class BelegParser:
    """
    Basisparser – gemeinsame Feld- und Positions-Extraktion für alle Belegtypen.

    Unterklassen überschreiben nur was sich unterscheidet:
      ust_satz_default()  – welcher USt-Satz für Positionen gilt wenn keiner erkannt
      bestimme_modus()    – Brutto/Netto-Erkennung
    """

    # ── Überschreibbare Methoden ────────────────────────────────────────────

    def ust_satz_default(self, felder: dict) -> Optional[str]:
        """USt-Satz für Positionen wenn kein Satz aus Feldern bekannt."""
        return felder.get("ust_satz")

    def bestimme_modus(
        self, felder: dict, positionen: "list[AnalysePosition]"
    ) -> "tuple[str, Decimal, Decimal]":
        """
        Ermittelt positionen_modus ('netto'|'brutto') und Summen.
        Rückgabe: (modus, netto_total, pos_summe)
        """
        positionen_modus = "netto"
        netto_total = Decimal("0")
        pos_summe   = Decimal("0")

        if positionen and (felder.get("gesamt_netto") or felder.get("gesamt_brutto")):
            try:
                pos_summe    = sum(Decimal(p.netto) for p in positionen)
                toleranz     = Decimal("0.15")
                netto_total  = Decimal(felder.get("gesamt_netto") or "0")
                brutto_total = Decimal(felder.get("gesamt_brutto") or "0")
                diff_netto   = abs(pos_summe - netto_total)  if netto_total  else Decimal("9999")
                diff_brutto  = abs(pos_summe - brutto_total) if brutto_total else Decimal("9999")
                if diff_brutto <= toleranz and diff_brutto < diff_netto:
                    positionen_modus = "brutto"
            except (InvalidOperation, Exception):
                pass

        # Ratio-Fallback: pos_summe / netto_total ≈ 1,19 / 1,07 → Positionen sind Brutto
        if positionen_modus == "netto" and netto_total > Decimal("0.01") and pos_summe > Decimal("0.01"):
            try:
                ratio = pos_summe / netto_total
                for satz_dec in [Decimal("0.19"), Decimal("0.07"), Decimal("0.20"), Decimal("0.10")]:
                    if abs(ratio - (1 + satz_dec)) / (1 + satz_dec) < Decimal("0.005"):
                        positionen_modus = "brutto"
                        break
            except (InvalidOperation, ZeroDivisionError):
                pass

        return positionen_modus, netto_total, pos_summe

    # ── Gemeinsame Logik ────────────────────────────────────────────────────

    def extrahiere_positionen(
        self, text: str, ust_default: Optional[str]
    ) -> "list[AnalysePosition]":
        """Positions-Extraktion mit dreistufigem Fallback."""
        _nur_betraege = re.compile(r'^[\d\s,.\-EUR€/]+$', re.IGNORECASE)

        positionen = _extrahiere_positionen(text, ust_default)
        if not positionen or all(_nur_betraege.match(p.beschreibung.strip()) for p in positionen):
            pos2 = _extrahiere_positionen_multi_amt(text.split("\n"), ust_default)
            if pos2:
                positionen = pos2
        if not positionen or all(_nur_betraege.match(p.beschreibung.strip()) for p in positionen):
            pos3 = _extrahiere_positionen_pos_kassenbeleg(text)
            if pos3:
                positionen = pos3
        if not positionen or all(_nur_betraege.match(p.beschreibung.strip()) for p in positionen):
            pos4 = _extrahiere_positionen_telecom(text)
            if pos4:
                positionen = pos4
        if not positionen or all(_nur_betraege.match(p.beschreibung.strip()) for p in positionen):
            pos5 = _extrahiere_positionen_telko_netto(text)
            if pos5:
                positionen = pos5
        _bezeichnungen_aus_spalte(text, positionen)
        return positionen

    def _extrahiere_felder(self, text: str) -> dict:
        """Alle Felder per Regex aus dem Text extrahieren."""
        felder: dict = {}

        # Datum
        _datum_pattern = r"\d{1,2}[.\-/]\d{1,2}[.\-/]\d{2,4}(?!\d)"
        m = re.search(
            r"(?:Rechnungs(?:datum)?|Ausstellungsdatum|Ausgestellt(?:\s+am)?|Datum)\s*:?\s*(" + _datum_pattern + r")",
            text, re.IGNORECASE,
        )
        if m:
            iso = _datum_de_zu_iso(m.group(1))
            if iso:
                felder["datum"] = iso
        if not felder.get("datum"):
            # Monat ausgeschrieben: "Datum 17. März 2026" (Vodafone, Issue #525) - sonst griff
            # das erste beliebige Datum im Text (dort das Lastschriftdatum)
            m_mon = re.search(
                r"(?:Rechnungs(?:datum)?|Ausstellungsdatum|Ausgestellt(?:\s+am)?|Datum)\s*:?\s*"
                r"(\d{1,2})\.?\s*(" + "|".join(_MONATE) + r")\.?\s+(\d{4})",
                text, re.IGNORECASE,
            )
            if m_mon:
                try:
                    felder["datum"] = date(
                        int(m_mon.group(3)), _MONATE[m_mon.group(2).lower()], int(m_mon.group(1)),
                    ).isoformat()
                except ValueError:
                    pass
        if not felder.get("datum"):
            m_iso = re.search(r"\b(20\d{2})-(0[1-9]|1[0-2])-([0-2]\d|3[01])", text)
            if m_iso:
                try:
                    felder["datum"] = date(
                        int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
                    ).isoformat()
                except ValueError:
                    pass
        if not felder.get("datum"):
            for treffer in re.findall(_datum_pattern, text):
                iso = _datum_de_zu_iso(treffer)
                if iso:
                    felder["datum"] = iso
                    break

        # Rechnungsnummer / Belegnummer
        _belegnr_label = (
            r"(?:Rechnungs(?:nummer|[-\s]?Nr\.?|nr\.?|snr\.?)"
            r"|Rechnung(?!s?[\s]*(?:datum|sDatum))\s*(?:[-]?\s*Nr\.?|#|:|\s)"
            r"|RE[-.\s]?Nr\.?|RE(?=[\s:]+[A-Z0-9\-])"
            r"|Beleg(?:nummer|[-\s]?Nr\.?|nr\.?)|Beleg(?=[\s:]+\d)"
            r"|Faktura[-\s]?(?:Nr\.?|nummer)?"
            r"|Invoice\s*(?:No\.?|Nr\.?|#))"
        )
        def _belegnr_filter(k: str) -> bool:
            # "Seite 1 von 1" (Vodafone, als "Seite 11 vvoonn 11" doppelt gedruckt) ist keine
            # Belegnummer - stand in der Zeile unter "Rechnungsnummer" (Issue #525)
            return (bool(re.search(r"\d", k)) and not re.match(r"^\d{1,2}[.\-/]\d{1,2}[.\-/]\d{2,4}$", k)
                    and not re.match(r"^(?:Seite|Page|Blatt)\b", k, re.IGNORECASE)
                    # Überschrift "Rechnung", darunter die Absenderzeile "Deutsche Post AG - 53250
                    # Bonn" (DHL, Issue #525) - Rechtsform oder PLZ + Ort ist keine Belegnummer
                    and not re.search(r"[a-zäöüß]\s+(?:GmbH|AG|KG|OHG|UG|SE)\b|\b\d{5}\s+[A-ZÄÖÜ][a-zäöüß]{2,}", k))

        # Einstellige Nummer nur am Zeilenende ("Rechnungsnummer 1") - Issue #525
        for m in re.finditer(_belegnr_label + r"(?:[\s:]*([A-Z0-9][A-Z0-9/\-_. ]{1,39})|[ \t:]*(\d)(?=[ \t]*$))",
                             text, re.IGNORECASE | re.MULTILINE):
            val = re.sub(r"\s+", " ", m.group(1) or m.group(2)).strip()
            if _belegnr_filter(val):
                felder["externe_belegnr"] = val
                break
        if not felder.get("externe_belegnr"):
            for m2 in re.finditer(_belegnr_label + r"[^\n]*\n\s*([A-Z0-9][A-Z0-9/\-_. ]{1,39})", text, re.IGNORECASE):
                val = re.sub(r"\s+", " ", m2.group(1)).strip()
                if _belegnr_filter(val):
                    felder["externe_belegnr"] = val
                    break
        if not felder.get("externe_belegnr"):
            m_pos = re.search(r"Beleg\s+Nr\..*?Datum\s*\n(\d{1,15})\b", text, re.IGNORECASE | re.DOTALL)
            if m_pos:
                felder["externe_belegnr"] = m_pos.group(1)

        # Fälligkeitsdatum
        m_faellig = re.search(
            r"(?:F[äa]llig(?:keit(?:s?datum)?)?|zahlbar\s+bis|zu\s+zahlen\s+bis)\s*:?\s*(" + _datum_pattern + r")",
            text, re.IGNORECASE,
        )
        if m_faellig:
            iso = _datum_de_zu_iso(m_faellig.group(1))
            if iso:
                felder["faellig_am"] = iso
        else:
            m_ziel = re.search(
                r"Rechnungsdatum\s*\+\s*(\d+)\s*(?:Werk)?[Tt]age?"
                r"|(?:Zahlungsziel|Zahlbar\s+innerhalb|netto\s+(?:sofort\s+)?innerhalb|innerhalb)\s*[:\s]*(\d+)\s*(?:Werk)?[Tt]age?"
                r"|(\d+)\s*(?:Werk)?[Tt]age?\s*(?:Zahlungsziel|netto|Zahlung|ab\s+Rechnung)"
                r"|Zahlung\s+(?:innerhalb|binnen)\s*(\d+)\s*(?:Werk)?[Tt]age?"
                r"|netto\s+(\d+)\s*[Tt]age?",
                text, re.IGNORECASE,
            )
            if m_ziel and felder.get("datum"):
                try:
                    from datetime import timedelta
                    tage = int(next(g for g in m_ziel.groups() if g is not None))
                    felder["faellig_am"] = (date.fromisoformat(felder["datum"]) + timedelta(days=tage)).isoformat()
                except (ValueError, TypeError):
                    pass

        # USt-Tabelle "[A-Z] 19 10,08 1,92 12,00"
        m_ust_tab = re.search(
            r"^[A-Z]\s+(\d{1,2})\s+(\d+[,.]\d{2})\s+(\d+[,.]\d{2})\s+(\d+[,.]\d{2})\s*$",
            text, re.IGNORECASE | re.MULTILINE,
        )
        if m_ust_tab:
            felder.setdefault("ust_satz",    m_ust_tab.group(1))
            felder.setdefault("gesamt_netto", _betrag_de(m_ust_tab.group(2)))
            felder.setdefault("gesamt_ust",   _betrag_de(m_ust_tab.group(3)))
            felder.setdefault("gesamt_brutto",_betrag_de(m_ust_tab.group(4)))

        # POS-Kassenbeleg USt-Tabelle "Brutto €\nA\n19\n30,92\n5,88\n36,80"
        if not felder.get("gesamt_netto"):
            m_ust_pos = re.search(
                r"Brutto\s*€?\s*\n[A-Z]\s*\n(\d{1,2})\s*\n(\d+[,.]\d{2})\s*\n(\d+[,.]\d{2})\s*\n(\d+[,.]\d{2})",
                text, re.IGNORECASE,
            )
            if m_ust_pos:
                felder.setdefault("ust_satz",    m_ust_pos.group(1))
                felder["gesamt_netto"]  = _betrag_de(m_ust_pos.group(2))
                felder.setdefault("gesamt_ust",   _betrag_de(m_ust_pos.group(3)))
                felder.setdefault("gesamt_brutto",_betrag_de(m_ust_pos.group(4)))

        # USt-Satz "MwSt-Satz: 19 %"
        if not felder.get("ust_satz"):
            m = re.search(r"(?:MwSt|USt|VAT)\s*[-/ ]*(?:Satz|Rate)\s*[:/\s]+(\d{1,2})\s*%", text, re.IGNORECASE)
            if m:
                felder["ust_satz"] = m.group(1)

        # Telekom/Vodafone-Format: "19% USt. auf 59,95 €   11,39 €"
        # Liefert USt-Satz, Netto-Basis und USt-Betrag in einem Schritt
        if not felder.get("ust_satz") or not felder.get("gesamt_ust"):
            m_tele = re.search(
                r"[+]?\s*(\d{1,2})[,.]?\d*\s*%\s*(?:MwSt\.?|USt\.?|Umsatzsteuer)\s+auf\s*([\d.,]+)\s*(?:€|EUR)?\s+([\d.,]+)",
                text, re.IGNORECASE,
            )
            if not m_tele:
                # Label vor dem Satz: "MwSt.-Betrag 19,00% von 16,80 € 3,19 €" (Issue #438)
                m_tele = re.search(
                    r"(?:MwSt|USt|Umsatzsteuer)\.?(?:\s*-?\s*Betrag)?\s+(\d{1,2})(?:[,.]\d+)?\s*%\s*"
                    r"(?:von|auf)\s*([\d.,]+)\s*(?:€|EUR)?\s+([\d.,]+)",
                    text, re.IGNORECASE,
                )
            if m_tele:
                felder["ust_satz"] = felder.get("ust_satz") or m_tele.group(1)
                netto_basis = _betrag_de(m_tele.group(2))
                ust_betrag  = _betrag_de(m_tele.group(3))
                if netto_basis and not felder.get("gesamt_netto"):
                    felder["gesamt_netto"] = netto_basis
                if ust_betrag and not felder.get("gesamt_ust"):
                    felder["gesamt_ust"] = ust_betrag

        # USt-Satz + Betrag "19 % MwSt: 7,17"  oder  "19% MwSt: 7,17"
        if not felder.get("ust_satz") or not felder.get("gesamt_ust"):
            m = re.search(r"(\d{1,2})\s*%\s*(?:MwSt\.?|USt\.?|Umsatzsteuer)\s*[:\s]+([\d.,]+)", text, re.IGNORECASE)
            if m:
                felder["ust_satz"] = felder.get("ust_satz") or m.group(1)
                v = _betrag_de(m.group(2))
                if v:
                    felder["gesamt_ust"] = v
            else:
                # Vodafone-Format: "MwSt. 19% 9,20"  (Label, dann Satz%, dann Betrag)
                m = re.search(
                    # Satz auch mit Nachkommastellen "MwSt. 19.00% 7.33" (Issue #525)
                    # Satz in Klammern "MwSt. (19% = 3,19 €) 3,1917 €" (Vodafone, Issue #525)
                    r"^(?:MwSt\.?|USt\.?|Umsatzsteuer)(?:\s*/[^\n0-9]{0,20})?\s*"
                    r"(?:\(?\s*(\d{1,2})(?:[.,]\d+)?\s*%(?:[^)\n]{0,20}\))?\s*)?:?\s*(\d[\d.,]*)\s*(?:€|EUR)?",
                    text, re.IGNORECASE | re.MULTILINE,
                )
                if m:
                    if m.group(1) and not felder.get("ust_satz"):
                        felder["ust_satz"] = m.group(1)
                    v = _betrag_de(m.group(2))
                    if v:
                        felder["gesamt_ust"] = v

        # Brutto-Gesamtbetrag
        # "Rechnungsbetrag in EUR 57,60" – Vodafone schreibt "in EUR" nach dem Label
        # Issue #525: "Nettorechnungsbetrag" enthält "rechnungsbetrag" - per Lookbehind
        # ausgeschlossen (otelo: 4,1933 netto landete als Brutto). Klammerzusatz "(brutto, inkl.
        # MwSt)" erlaubt, "(netto, …)" bewusst nicht. Folgt dem Label ein zweiter, größerer
        # Betrag ("Gesamtbetrag 38.57 45.90" = exkl./inkl.), ist der zweite das Brutto.
        m = re.search(
            r"(?<!netto)(?:Gesamtbetrag|Rechnungsbetrag|Zu\s+zahlen(?:der\s+(?:Gesamt)?betrag)?|Brutto(?:summe|betrag)?)"
            r"(?:\s+in\s+(?:€|EUR|CHF))?"
            r"(?:\s+inkl\.?\s*(?:MwSt|USt|Umsatzsteuer)\.?)?"   # "Rechnungsbetrag in EUR inkl. MwSt. 19,99 €" (Issue #438)
            r"(?:\s*\((?:brutto|inkl)[^)\n]{0,30}\))?"
            r"(?:\s*/[^\n0-9]{0,25})?\s*[:\s]*(?:€|EUR|CHF)?\s*(\d[\d.,]*)(?:[ \t]*(?:€|EUR|CHF))?"
            r"(?:[ \t]+(\d+[.,]\d{2})(?![\d.,]))?",
            text, re.IGNORECASE,
        )
        if not m:
            m = re.search(r"Gesamt(?:summe)?\s*/\s*(?!Sub\b)[^\n0-9]{0,25}([\d.,]+)\s*(?:€|EUR|CHF)?", text, re.IGNORECASE)
        if not m:
            m = re.search(r"(?:Gesamt(?:summe)?|Summe)\s*[:\s]*(?:€|EUR|CHF)?\s*([\d.,]+)\s*(?:€|EUR|CHF)?", text, re.IGNORECASE)
        if m:
            v = _betrag_de(m.group(1))
            if v and m.lastindex and m.lastindex >= 2 and m.group(2):
                v2 = _betrag_de(m.group(2))
                try:
                    if v2 and Decimal(v2) > Decimal(v):
                        v = v2
                except InvalidOperation:
                    pass
            if v:
                felder["gesamt_brutto"] = v

        # Netto-Betrag – optional: Steuer-Kürzel in Klammern "(19,0 %)" nach dem Label
        m = re.search(
            # "Rechnungsbetrag (netto, ohne 19% MwSt) 16,7984 €" (Vodafone, Issue #525)
            r"(?:Rechnungsbetrag\s*\(netto[^)\n]{0,30}\)|Netto(?:betrag|summe)?|Zwischensumme(?:\s+netto)?|"
            r"Gesamt\s+ohne\s+(?:MwSt\.?|USt\.?|Steuer|Umsatzsteuer)|net\s+amount)"
            r"(?:\s*/[^\n0-9]{0,25})?"
            r"(?:\s*\([^)]{1,20}\))?"   # opt. "(19,0 %)" o.ä. nach dem Label
            # Betrag muss mit einer Ziffer beginnen - sonst lieferte "(netto, ohne …" nur ","
            r"\s*[:\s.·*\-]*(?:(?:€|EUR)\s*)?(\d[\d.,]*)\s*(?:€|EUR)?",   # "Nettobetrag EUR 16,80 €" (Issue #438)
            text, re.IGNORECASE,
        )
        if m:
            v = _betrag_de(m.group(1))
            if v:
                felder["gesamt_netto"] = v

        # Issue #525: Summenzeile "Netto USt Brutto" ohne eigenes Brutto-Label - entweder mit
        # Summenlabel ("Gesantbetrag 2,51 0,48 2,99", OCR) oder unter einer Kopfzeile mit
        # Netto + MwSt ("Netto MwSt 19% … Gesamtwert" / "14,09 2,68 EUR 16,77"). Nur wenn
        # Netto + USt = Brutto aufgeht - sonst sind es beliebige drei Zahlen.
        if not felder.get("gesamt_brutto"):
            zeilen = text.split("\n")
            for i, zeile in enumerate(zeilen):
                betraege = re.findall(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})*,\d{2}|\d+[,.]\d{2})(?![\d.,%])", zeile)
                if len(betraege) < 3:
                    continue
                vorher = zeilen[i - 1] if i else ""
                if not (re.match(r"^\s*(?:gesa[mn]t\w*|summe\w*)\b", zeile, re.IGNORECASE)
                        or (re.search(r"netto", vorher, re.IGNORECASE)
                            and re.search(r"mwst|ust|steuer", vorher, re.IGNORECASE))):
                    continue
                try:
                    n, u, b = (Decimal(_betrag_de(x) or "x") for x in betraege[-3:])
                except InvalidOperation:
                    continue
                if b > 0 and abs(n + u - b) <= Decimal("0.01"):
                    felder["gesamt_netto"], felder["gesamt_ust"], felder["gesamt_brutto"] = str(n), str(u), str(b)
                    break

        # Issue #525: Zahlungssatz als letzter Anhaltspunkt ("Der Betrag von 12,38 € wird …
        # belastet", "Die Forderung von 16,77 EUR ziehen wir …") - bei OCR mit Spaltenlayout
        # stehen Summenlabel und Beträge sonst auf getrennten Zeilen
        if not felder.get("gesamt_brutto"):
            m_zahl = re.search(
                r"(?:Betrag|Forderung)\s+von\s+(\d[\d.,]*\d)\s*(?:€|EUR)", text, re.IGNORECASE,
            )
            if m_zahl:
                v = _betrag_de(m_zahl.group(1))
                if v:
                    felder["gesamt_brutto"] = v

        # USt-ID
        # auch "Ust.Id.: DE191 352 769" (Schreibweise + Leerzeichen-Gruppen, Issue #438)
        m = re.search(
            r"(?:USt\.?\s*-?\s*Id(?:\.?\s*-?\s*Nr)?\.?|UStIdNr|UID)\s*:?\s*(DE\s?\d{3}\s?\d{3}\s?\d{3})(?!\d)",
            text, re.IGNORECASE,
        )
        if m:
            felder["lieferant_ust_id"] = re.sub(r"\s", "", m.group(1))

        # Lieferantenname
        # \b entfernt: pdfplumber liefert oft "VodafoneGmbH" ohne Leerzeichen
        # → \bGmbH\b würde nicht matchen (kein Word-Boundary zwischen "e" und "G")
        lines = [l.strip() for l in text.split("\n") if l.strip()]
        _rechtsform_re = re.compile(
            # Wortgrenzen für kurze Kürzel (AG, KG etc.) – sonst Match in "Vertrag", "Betrag" usw.
            # e.K./e.V. nur mit Punkt und als eigenes Wort - "e\.?K" traf jedes "ek"/"ev"
            # ("gekündigt", "Revision") und machte beliebige Fließtextzeilen zum Lieferanten
            # (Issue #525, Vodafone)
            r"GmbH(?:\s*&\s*Co)?|\bUG\b|\bAG\b|(?<![^\W\d_])e\.\s?K\.?(?![^\W\d_])|\bKG\b|\bOHG\b|\bGbR\b"
            r"|(?<![^\W\d_])e\.\s?V\.?(?![^\W\d_])|\bSE\b|\bLtd\b|\bInc\b|Co\.",
            re.IGNORECASE,
        )
        name_zeile: int | None = None  # Issue #438: Fundzeile für die Adresserkennung
        for i, line in enumerate(lines[:25]):
            if _rechtsform_re.search(line):
                # Adressteil nach dem ersten Komma entfernen
                # "VodafoneGmbH,Postfach101052,40839Ratingen" → "VodafoneGmbH"
                # "Vodafone GmbH, Postfach 10 10 52, 40839 Ratingen" → "Vodafone GmbH"
                name = line.split(",")[0].strip() if "," in line else line
                # Bankverbindung-Zeilen überspringen (z.B. "Vodafone GmbH Bankverbindung:")
                if re.search(r"Bankverbindung|IBAN|BIC|HRB|USt-Nr|Sitz\s+der", name, re.IGNORECASE):
                    continue
                # Absenderzeile mit anderen Trennern: "Firma GmbH - Weg 12 - 12345 Ort" (Issue #438)
                # - nur kürzen, wenn ein späteres Segment wirklich PLZ+Ort ist (sonst bleiben
                # Namen wie "Müller - Schmidt GmbH" unangetastet)
                segmente = [s.strip() for s in _ADRESS_TRENNER_RE.split(name) if s.strip()]
                # Issue #525 (otelo): PLZ-Segment kann Text der Nachbarspalte tragen
                # ("40878 Ratingen Sie erreichen uns …") - Beginn mit PLZ + Ort genügt
                if len(segmente) > 1 and any(
                        _PLZ_ORT_RE.match(s) or re.match(r"^(?:D\s*-\s*)?\d{5}\s+[A-ZÄÖÜ]", s)
                        for s in segmente[1:]):
                    # "otelo-Team | c/o Vodafone GmbH | …": Rechnungsaussteller ist das
                    # Segment mit der Rechtsform, nicht die Marke davor
                    mit_rechtsform = [s for s in segmente if _rechtsform_re.search(s)]
                    name = re.sub(r"^c/o\s+", "", mit_rechtsform[0] if mit_rechtsform else segmente[0],
                                  flags=re.IGNORECASE)
                # Issue #525: Rest hinter der Rechtsform abschneiden ("Galaxus Deutschland GmbH
                # www.galaxus.de", OCR-"PENNY-MARKT GMBH xx") und Logo-Reste davor ("«K …")
                treffer = list(_rechtsform_re.finditer(name))
                if treffer:
                    name = name[:treffer[-1].end()].strip()
                name = re.sub(r"^(?:\S*[^\w\s&.,'’\-/()]\S*\s+)+", "", name).strip() or name
                felder["lieferant_name"] = name
                name_zeile = i
                break
        # Issue #525: Kopf ohne Rechtsform (Vodafone: "Vodafone Kundenservice", darunter nur die
        # Kundenanschrift) - der Firmenname steht dann allein in der Fußzeile ("Vodafone GmbH").
        # Nur Zeilen, die ausschließlich aus Name + Rechtsform bestehen, sonst greifen Sätze.
        if not felder.get("lieferant_name"):
            for line in lines[25:]:
                if (len(line) <= 60 and _NUR_FIRMENNAME_RE.match(line)
                        and not re.search(r"Bankverbindung|IBAN|HRB|Sitz\s+der", line, re.IGNORECASE)):
                    felder["lieferant_name"] = line
                    break
        if not felder.get("lieferant_name") and lines:
            m_str = re.match(
                r"^(.+?)\s+\S*(?:str\.|straße|gasse|weg|allee|platz|ring|damm)\s+\d+[a-zA-Z]?\s*$",
                lines[0], re.IGNORECASE,
            )
            if m_str:
                k = m_str.group(1).strip()
                if 2 <= len(k) <= 80 and not re.search(r"@|www\.|https?://|tel\b|fax\b", k, re.IGNORECASE):
                    felder["lieferant_name"] = k
                    name_zeile = 0
        if not felder.get("lieferant_name") and len(lines) >= 2:
            first, second = lines[0], lines[1]
            if (3 <= len(first) <= 80
                    and not re.search(r"@|www\.|https?://|tel\b|fax\b|steuernr|ust\.?-?id", first, re.IGNORECASE)
                    and not re.match(r"^\d", first)
                    and re.search(r"\d+[a-zA-Z]?\s*$", second)):
                felder["lieferant_name"] = first
                name_zeile = 0

        if name_zeile is not None:
            felder.update(_extrahiere_lieferant_adresse(lines, name_zeile, felder["lieferant_name"]))

        return felder

    def parse(self, text: str, warnungen: list) -> "AnalyseErgebnis":
        """Vollständiges Parsing: Felder → Konfidenz → Positionen → Modus → Ergebnis."""
        felder = {k: v for k, v in self._extrahiere_felder(text).items() if v is not None}
        # Issue #525: Telekommunikationsrechnungen weisen Summen mit 4 Nachkommastellen aus
        # ("Nettorechnungsbetrag 4,1933") - Belegfelder sind Cent-Beträge
        for k in ("gesamt_netto", "gesamt_ust", "gesamt_brutto"):
            if felder.get(k):
                try:
                    felder[k] = str(Decimal(felder[k]).quantize(Decimal("0.01"), ROUND_HALF_UP))
                except InvalidOperation:
                    felder.pop(k)
        _berechne_fehlende_summen(felder)

        warnungen.append(
            "Kein eingebettetes XML – Felder aus PDF-Text extrahiert, bitte prüfen."
            if felder else
            "Kein eingebettetes XML – keine Felder erkannt, bitte manuell ausfüllen."
        )

        konfidenz = _build_konfidenz(felder)
        for k in list(konfidenz):
            if konfidenz[k] == "ok":
                konfidenz[k] = "warnung"
        for k in ("externe_belegnr", "datum", "gesamt_brutto", "lieferant_name"):
            if k not in felder:
                konfidenz[k] = "fehlt"

        ust_default  = self.ust_satz_default(felder)
        positionen   = self.extrahiere_positionen(text, ust_default)
        positionen_modus, netto_total, pos_summe = self.bestimme_modus(felder, positionen)

        # Kein Verwerfen von Positionen – Import ist ein Abbild der Rechnung, keine Neuberechnung.

        # Netto-Positionen: gesamt_netto aus Positions-Summe ableiten wenn es fehlt,
        # dann ust_satz aus pos_summe vs. gesamt_brutto berechnen
        if positionen_modus == "netto" and pos_summe > Decimal("0.01"):
            if not felder.get("gesamt_netto"):
                felder["gesamt_netto"] = str(pos_summe.quantize(Decimal("0.01")))
                _berechne_fehlende_summen(felder)  # ergänzt ust_satz wenn möglich
            if not felder.get("ust_satz"):
                brutto_total = Decimal(felder.get("gesamt_brutto") or "0")
                if brutto_total > pos_summe:
                    try:
                        ratio = (brutto_total / pos_summe - 1) * 100
                        for satz_str in ("19", "7", "5", "20", "10"):
                            if abs(ratio - Decimal(satz_str)) < Decimal("0.6"):
                                felder["ust_satz"] = satz_str
                                break
                    except (InvalidOperation, ZeroDivisionError):
                        pass
            # abgeleiteten ust_satz auf Positionen ohne Satz übertragen
            if felder.get("ust_satz"):
                for pos in positionen:
                    if pos.ust_satz in ("0", "0.00", None):
                        pos.ust_satz = felder["ust_satz"]

        # USt-Satz aus Brutto/Netto-Verhältnis ableiten (alle Typen)
        if positionen_modus == "brutto" and netto_total > Decimal("0.01") and pos_summe > Decimal("0.01"):
            try:
                ratio = pos_summe / netto_total
                for satz_str, satz_dec in [("19", Decimal("0.19")), ("7", Decimal("0.07")),
                                            ("20", Decimal("0.20")), ("10", Decimal("0.10"))]:
                    if abs(ratio - (1 + satz_dec)) / (1 + satz_dec) < Decimal("0.005"):
                        for pos in positionen:
                            if pos.ust_satz in ("0", "0.00", None):
                                pos.ust_satz = satz_str
                        break
            except (InvalidOperation, ZeroDivisionError):
                pass

        _warne_bei_summenabweichung(felder, positionen, positionen_modus, warnungen)

        return AnalyseErgebnis(
            format="pdf", felder=felder, positionen=positionen,
            positionen_modus=positionen_modus, warnungen=warnungen, konfidenz=konfidenz,
        )


class _PosBeleg(BelegParser):
    """Kassenbon und Tankquittung: Positionen sind immer Brutto – kein Ratio-Check."""

    def bestimme_modus(self, felder, positionen):
        netto_total = Decimal(felder.get("gesamt_netto") or "0")
        pos_summe   = sum((Decimal(p.netto) for p in positionen), Decimal("0")) if positionen else Decimal("0")
        return "brutto", netto_total, pos_summe


class KassenbonParser(_PosBeleg):
    """Supermarkt-Kassenbons, Drogerie-Bons – A/B-Steuerklassen, Brutto-Preise."""


class TankquittungParser(_PosBeleg):
    """Tankstellen-Quittungen – USt 19 % als Default, Brutto-Preise."""

    def ust_satz_default(self, felder):
        return felder.get("ust_satz") or "19"


class RechnungParser(BelegParser):
    """Standard-Rechnung – Brutto/Netto per Ratio-Vergleich ermittelt."""


_PARSER_REGISTRY: dict[str, type[BelegParser]] = {
    "kassenbon":    KassenbonParser,
    "tankquittung": TankquittungParser,
    "rechnung":     RechnungParser,
}


# ---------------------------------------------------------------------------
# Öffentlicher Einstiegspunkt
# ---------------------------------------------------------------------------

def _extrahiere_pdf_text(pdf_bytes: bytes) -> "AnalyseErgebnis":
    """Text aus PDF extrahieren, Belegtyp erkennen und belegtyp-spezifisch parsen."""
    text, warnungen = _extrahiere_text(pdf_bytes)
    if not text:
        return AnalyseErgebnis(format="pdf", warnungen=warnungen)
    text     = _normalisiere_text(text)
    belegtyp = _erkenne_belegtyp(text)
    return _PARSER_REGISTRY.get(belegtyp, RechnungParser)().parse(text, warnungen)


def _x(elem, xpath: str, ns: dict) -> Optional[str]:
    """XPath mit Namespace, gibt ersten Textwert oder None zurück."""
    results = elem.xpath(xpath, namespaces=ns)
    if not results:
        return None
    node = results[0]
    return node.text.strip() if hasattr(node, "text") and node.text else str(node).strip() or None


# ---------------------------------------------------------------------------
# ZUGFeRD / Factur-X / XRechnung – CII-Format (Cross-Industry Invoice)
# ---------------------------------------------------------------------------

def _xml_parser():
    """Gehärteter lxml-Parser für fremde E-Rechnungen (Security-Audit F9).

    lxml löst seit Version 5 keine externen Entitäten mehr auf – darauf soll sich die Sicherheit
    aber nicht allein verlassen: keine Entitäten, kein Netzwerk, keine DTD, kein huge_tree
    (Entity-Expansion/„Billion Laughs“, XXE auf lokale Dateien)."""
    from lxml import etree
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)


def _parse_cii_xml(xml_bytes: bytes) -> AnalyseErgebnis:
    from lxml import etree

    root = etree.fromstring(xml_bytes, parser=_xml_parser())
    ns = {
        "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
        "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
        "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
    }

    warnungen: list[str] = []
    felder: dict = {}
    positionen: list[AnalysePosition] = []

    # Format-Typ aus GuidelineSpecifiedDocumentContextParameter
    profil = _x(root, "//ram:GuidelineSpecifiedDocumentContextParameter/ram:ID", ns) or ""
    if "xrechnung" in profil.lower():
        fmt = "xrechnung"
    else:
        fmt = "zugferd"

    # Rechnungsnummer (BT-1)
    nr = _x(root, "//rsm:ExchangedDocument/ram:ID", ns)
    if nr:
        felder["externe_belegnr"] = nr
    else:
        warnungen.append("BT-1: Rechnungsnummer fehlt")

    # Datum (BT-2)
    datum_raw = _x(root, "//rsm:ExchangedDocument/ram:IssueDateTime/udt:DateTimeString", ns)
    if datum_raw and len(datum_raw) == 8:
        felder["datum"] = f"{datum_raw[:4]}-{datum_raw[4:6]}-{datum_raw[6:8]}"

    # Leistungszeitraum (BG-14) bzw. Lieferdatum (BT-72) – Issue #663
    _leistung_setzen(
        felder,
        _x(root, "//ram:ApplicableHeaderTradeSettlement/ram:BillingSpecifiedPeriod/ram:StartDateTime/udt:DateTimeString", ns),
        _x(root, "//ram:ApplicableHeaderTradeSettlement/ram:BillingSpecifiedPeriod/ram:EndDateTime/udt:DateTimeString", ns),
        _x(root, "//ram:ApplicableHeaderTradeDelivery/ram:ActualDeliverySupplyChainEvent/ram:OccurrenceDateTime"
                 "/udt:DateTimeString", ns),
    )

    # Fälligkeitsdatum (BT-9) – Zahlungsbedingungstext hat Vorrang vor DueDateDateTime
    ziel_text = _x(root, "//ram:SpecifiedTradePaymentTerms/ram:Description", ns) or ""
    iso = _faellig_aus_zahlungsziel(felder.get("datum"), ziel_text)
    if iso:
        felder["faellig_am"] = iso
    else:
        faellig_raw = _x(root, "//ram:SpecifiedTradePaymentTerms/ram:DueDateDateTime/udt:DateTimeString", ns)
        if faellig_raw and len(faellig_raw) == 8:
            felder["faellig_am"] = f"{faellig_raw[:4]}-{faellig_raw[4:6]}-{faellig_raw[6:8]}"
        else:
            warnungen.append("BT-9: Fälligkeitsdatum fehlt")

    # Lieferant (BT-27)
    lieferant_name = _x(root, "//ram:SellerTradeParty/ram:Name", ns)
    if lieferant_name:
        felder["lieferant_name"] = lieferant_name
    else:
        warnungen.append("BT-27: Lieferantenname fehlt")

    felder["lieferant_ust_id"] = _x(root, "//ram:SellerTradeParty/ram:SpecifiedTaxRegistration/ram:ID", ns)
    felder["lieferant_email"] = _x(root, "//ram:SellerTradeParty/ram:URIUniversalCommunication/ram:URIID", ns)

    # Adresse Lieferant
    felder["lieferant_strasse"] = _x(root, "//ram:SellerTradeParty/ram:PostalTradeAddress/ram:LineOne", ns)
    felder["lieferant_plz"] = _x(root, "//ram:SellerTradeParty/ram:PostalTradeAddress/ram:PostcodeCode", ns)
    felder["lieferant_ort"] = _x(root, "//ram:SellerTradeParty/ram:PostalTradeAddress/ram:CityName", ns)

    # Gesamtbeträge (BT-109 / BT-110 / BT-112)
    netto = _d(_x(root, "//ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:TaxBasisTotalAmount", ns))
    ust   = _d(_x(root, "//ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:TaxTotalAmount", ns))
    brutto = _d(_x(root, "//ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:GrandTotalAmount", ns))

    if netto:  felder["gesamt_netto"]  = netto
    if ust:    felder["gesamt_ust"]    = ust
    if brutto: felder["gesamt_brutto"] = brutto
    _berechne_fehlende_summen(felder)
    if not felder.get("gesamt_brutto"):
        warnungen.append("BT-112: Gesamtbetrag (brutto) fehlt")

    # Steuersatz (explizit oder aus Beträgen abgeleitet)
    ust_satz = _normalize_ust_satz(_x(root, "//ram:ApplicableTradeTax/ram:RateApplicablePercent", ns))
    if not ust_satz:
        ust_satz = _ust_satz_aus_betraegen(felder.get("gesamt_netto"), felder.get("gesamt_ust"))
    if ust_satz:
        felder["ust_satz"] = ust_satz

    # Positionen
    for item in root.xpath("//ram:IncludedSupplyChainTradeLineItem", namespaces=ns):
        beschr = _x(item, "ram:SpecifiedTradeProduct/ram:Name", ns) or "Position"
        menge_raw = _x(item, "ram:SpecifiedLineTradeDelivery/ram:BilledQuantity", ns)
        einheit_code = None
        menge_elems = item.xpath("ram:SpecifiedLineTradeDelivery/ram:BilledQuantity", namespaces=ns)
        if menge_elems:
            einheit_code = menge_elems[0].get("unitCode")

        # LineTotalAmount (= EP × Menge, vom Rechnungsaussteller berechnet) direkt als
        # Positions-Netto übernehmen; menge=1 damit das Formular nicht nochmal multipliziert.
        # Fallback: EP aus NetPriceProductTradePrice wenn kein LineTotalAmount vorhanden.
        line_total = _d(_x(item, "ram:SpecifiedLineTradeSettlement/ram:SpecifiedTradeSettlementLineMonetarySummation/ram:LineTotalAmount", ns))
        ep_raw = _d(_x(item, "ram:SpecifiedLineTradeAgreement/ram:NetPriceProductTradePrice/ram:ChargeAmount", ns))
        netto_pos = line_total or ep_raw

        # Menge in Beschreibung aufnehmen wenn > 1 (damit die Info nicht verloren geht)
        try:
            menge_val = Decimal(menge_raw or "1")
            if menge_val != 1 and line_total:
                einheit_label = _einheit(einheit_code)
                beschr = f"{menge_val.normalize()} {einheit_label} × {beschr}"
        except (InvalidOperation, ValueError):
            pass

        ust_pos = _normalize_ust_satz(
            _x(item, "ram:SpecifiedLineTradeSettlement/ram:ApplicableTradeTax/ram:RateApplicablePercent", ns)
            or _x(item, ".//ram:RateApplicablePercent", ns)
        )

        positionen.append(AnalysePosition(
            beschreibung=beschr,
            menge="1.000",
            einheit=_einheit(einheit_code),
            netto=netto_pos or "0.00",
            ust_satz=ust_pos or ust_satz or "0",
        ))

    # Fallback: eine Position aus Gesamtbetrag wenn keine Positionen
    if not positionen and netto:
        positionen.append(AnalysePosition(
            beschreibung=lieferant_name or "Import",
            netto=netto,
            ust_satz=ust_satz or "0",
        ))

    # None-Werte entfernen
    felder = {k: v for k, v in felder.items() if v is not None}

    ergebnis = AnalyseErgebnis(
        format=fmt, felder=felder, positionen=positionen,
        warnungen=warnungen, konfidenz=_build_konfidenz(felder),
    )
    if (_x(root, "//rsm:ExchangedDocument/ram:TypeCode", ns) or "").strip() in _GUTSCHRIFT_ARTEN:
        _gutschrift_hinweis(ergebnis, _x(root, "//ram:InvoiceReferencedDocument/ram:IssuerAssignedID", ns))
    return ergebnis


_ZUGFERD1_NS = {
    "urn:ferd:CrossIndustryDocument:invoice:1p0":
        "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:12":
        "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:15":
        "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
}
_ZUGFERD1_NAMEN = {
    "CrossIndustryDocument": "CrossIndustryInvoice",
    "SpecifiedExchangedDocumentContext": "ExchangedDocumentContext",
    "HeaderExchangedDocument": "ExchangedDocument",
    "SpecifiedSupplyChainTradeTransaction": "SupplyChainTradeTransaction",
    "ApplicableSupplyChainTradeAgreement": "ApplicableHeaderTradeAgreement",
    "ApplicableSupplyChainTradeDelivery": "ApplicableHeaderTradeDelivery",
    "ApplicableSupplyChainTradeSettlement": "ApplicableHeaderTradeSettlement",
    "SpecifiedSupplyChainTradeAgreement": "SpecifiedLineTradeAgreement",
    "SpecifiedSupplyChainTradeDelivery": "SpecifiedLineTradeDelivery",
    "SpecifiedSupplyChainTradeSettlement": "SpecifiedLineTradeSettlement",
    "ApplicablePercent": "RateApplicablePercent",
}


def _zugferd1_zu_cii(root) -> bytes:
    """Issue #479: ZUGFeRD 1.0 (rsm:CrossIndustryDocument) auf die CII-Struktur von
    ZUGFeRD 2.x/XRechnung umschreiben - gleiche Fachinhalte, nur andere Namespaces und
    Elementnamen. Danach liest _parse_cii_xml() sie wie jede andere E-Rechnung.
    Die Summenblöcke heißen in 1.0 auf Kopf- und Positionsebene gleich
    (SpecifiedTradeSettlementMonetarySummation) und werden über das Elternelement unterschieden."""
    from lxml import etree

    for el in root.iter():
        if not isinstance(el.tag, str) or not el.tag.startswith("{"):
            continue
        ns, name = el.tag[1:].split("}", 1)
        if name == "SpecifiedTradeSettlementMonetarySummation":
            # Elternelement ist beim Durchlauf in Dokumentreihenfolge schon umbenannt
            eltern = etree.QName(el.getparent()).localname if el.getparent() is not None else ""
            name = ("SpecifiedTradeSettlementLineMonetarySummation"
                    if eltern in ("SpecifiedSupplyChainTradeSettlement", "SpecifiedLineTradeSettlement")
                    else "SpecifiedTradeSettlementHeaderMonetarySummation")
        else:
            name = _ZUGFERD1_NAMEN.get(name, name)
        el.tag = f"{{{_ZUGFERD1_NS.get(ns, ns)}}}{name}"
    etree.cleanup_namespaces(root)
    return etree.tostring(root)


# ---------------------------------------------------------------------------
# UBL-Format (manche XRechnungen nutzen UBL statt CII)
# ---------------------------------------------------------------------------

def _parse_ubl_xml(xml_bytes: bytes) -> AnalyseErgebnis:
    from lxml import etree

    root = etree.fromstring(xml_bytes, parser=_xml_parser())
    ns = {
        "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
        "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    }

    warnungen: list[str] = []
    felder: dict = {}
    positionen: list[AnalysePosition] = []

    nr = _x(root, "/*/cbc:ID", ns)   # nur Kopf (BT-1), nicht eine Referenz-ID
    if nr:
        felder["externe_belegnr"] = nr

    datum = _x(root, "//cbc:IssueDate", ns)
    if datum:
        felder["datum"] = datum

    # Leistungszeitraum (BG-14) bzw. Lieferdatum (BT-72) – Issue #663
    _leistung_setzen(felder, _x(root, "/*/cac:InvoicePeriod/cbc:StartDate", ns),
                     _x(root, "/*/cac:InvoicePeriod/cbc:EndDate", ns),
                     _x(root, "/*/cac:Delivery/cbc:ActualDeliveryDate", ns))

    # Zahlungsbedingungstext hat Vorrang vor explizitem DueDate
    ziel_text = _x(root, "//cac:PaymentTerms/cbc:Note", ns) or ""
    iso = _faellig_aus_zahlungsziel(felder.get("datum"), ziel_text)
    if iso:
        felder["faellig_am"] = iso
    else:
        faellig = (
            _x(root, "//cbc:DueDate", ns)
            or _x(root, "//cac:PaymentMeans/cbc:PaymentDueDate", ns)
            or _x(root, "//cac:PaymentTerms/cbc:PaymentDueDate", ns)
        )
        if faellig:
            felder["faellig_am"] = faellig

    lieferant_name = (
        _x(root, "//cac:AccountingSupplierParty/cac:Party/cac:PartyName/cbc:Name", ns)
        or _x(root, "//cac:AccountingSupplierParty/cac:Party/cac:PartyLegalEntity/cbc:RegistrationName", ns)
    )
    if lieferant_name:
        felder["lieferant_name"] = lieferant_name
    else:
        warnungen.append("BT-27: Lieferantenname fehlt")

    felder["lieferant_ust_id"] = _x(root, "//cac:AccountingSupplierParty/cac:Party/cac:PartyTaxScheme/cbc:CompanyID", ns)
    felder["lieferant_email"] = _x(root, "//cac:AccountingSupplierParty/cac:Party/cac:Contact/cbc:ElectronicMail", ns)
    felder["lieferant_strasse"] = _x(root, "//cac:AccountingSupplierParty/cac:Party/cac:PostalAddress/cbc:StreetName", ns)
    felder["lieferant_plz"] = _x(root, "//cac:AccountingSupplierParty/cac:Party/cac:PostalAddress/cbc:PostalZone", ns)
    felder["lieferant_ort"] = _x(root, "//cac:AccountingSupplierParty/cac:Party/cac:PostalAddress/cbc:CityName", ns)

    brutto = _d(_x(root, "//cac:LegalMonetaryTotal/cbc:PayableAmount", ns))
    netto  = _d(_x(root, "//cac:LegalMonetaryTotal/cbc:TaxExclusiveAmount", ns))
    ust    = _d(_x(root, "//cac:TaxTotal/cbc:TaxAmount", ns))
    ust_satz = _x(root, "//cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory/cbc:Percent", ns)

    if netto:  felder["gesamt_netto"]  = netto
    if ust:    felder["gesamt_ust"]    = ust
    if brutto: felder["gesamt_brutto"] = brutto
    _berechne_fehlende_summen(felder)
    if not felder.get("gesamt_brutto"):
        warnungen.append("BT-112: Gesamtbetrag (brutto) fehlt")
    # Steuersatz (explizit oder aus Beträgen abgeleitet)
    ust_satz = _normalize_ust_satz(ust_satz)
    if not ust_satz:
        ust_satz = _ust_satz_aus_betraegen(felder.get("gesamt_netto"), felder.get("gesamt_ust"))
    if ust_satz: felder["ust_satz"] = ust_satz

    # UBL-Gutschrift (Root CreditNote): Zeilen CreditNoteLine, Menge CreditedQuantity
    for item in root.xpath("//cac:InvoiceLine | //cac:CreditNoteLine", namespaces=ns):
        beschr = _x(item, "cac:Item/cbc:Name", ns) or "Position"
        menge_raw = _x(item, "cbc:InvoicedQuantity", ns) or _x(item, "cbc:CreditedQuantity", ns)
        einheit_code = None
        menge_elems = item.xpath("cbc:InvoicedQuantity | cbc:CreditedQuantity", namespaces=ns)
        if menge_elems:
            einheit_code = menge_elems[0].get("unitCode")

        # LineExtensionAmount (= EP × Menge, vom Rechnungsaussteller berechnet) direkt als
        # Positions-Netto übernehmen; menge=1 damit das Formular nicht nochmal multipliziert.
        # Fallback: PriceAmount (EP) wenn kein LineExtensionAmount vorhanden.
        line_total_ubl = _d(_x(item, "cbc:LineExtensionAmount", ns))
        ep_raw = _d(_x(item, "cac:Price/cbc:PriceAmount", ns))
        netto_pos = line_total_ubl or ep_raw

        # Menge in Beschreibung aufnehmen wenn > 1 (damit die Info nicht verloren geht)
        try:
            menge_val = Decimal(menge_raw or "1")
            if menge_val != 1 and line_total_ubl:
                einheit_label = _einheit(einheit_code)
                beschr = f"{menge_val.normalize()} {einheit_label} × {beschr}"
        except (InvalidOperation, ValueError):
            pass

        ust_pos = _normalize_ust_satz(
            _x(item, "cac:Item/cac:ClassifiedTaxCategory/cbc:Percent", ns)
            or _x(item, "cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory/cbc:Percent", ns)
            or _x(item, ".//cac:TaxCategory/cbc:Percent", ns)
        )

        positionen.append(AnalysePosition(
            beschreibung=beschr,
            menge="1.000",
            einheit=_einheit(einheit_code),
            netto=netto_pos or "0.00",
            ust_satz=ust_pos or ust_satz or "0",
        ))

    if not positionen and netto:
        positionen.append(AnalysePosition(
            beschreibung=lieferant_name or "Import",
            netto=netto,
            ust_satz=ust_satz or "0",
        ))

    felder = {k: v for k, v in felder.items() if v is not None}
    ergebnis = AnalyseErgebnis(
        format="xrechnung", felder=felder, positionen=positionen,
        warnungen=warnungen, konfidenz=_build_konfidenz(felder),
    )
    art = (_x(root, "/*/cbc:CreditNoteTypeCode", ns) or _x(root, "/*/cbc:InvoiceTypeCode", ns) or "").strip()
    if "CreditNote" in (root.tag or "") or art in _GUTSCHRIFT_ARTEN:
        _gutschrift_hinweis(ergebnis, _x(root, "/*/cac:BillingReference/cac:InvoiceDocumentReference/cbc:ID", ns))
    return ergebnis


# ---------------------------------------------------------------------------
# Öffentliche API
# ---------------------------------------------------------------------------

def analysiere_datei(dateiname: str, inhalt: bytes) -> AnalyseErgebnis:
    """
    Erkennt das Format und gibt das Analyse-Ergebnis zurück.
    Wirft keine Exception – Fehler landen in warnungen.
    """
    lower = dateiname.lower()

    # 1. Standalone XML
    if lower.endswith(".xml"):
        return _analysiere_xml(inhalt)

    # 2. PDF – ZUGFeRD-XML extrahieren
    if lower.endswith(".pdf") or inhalt[:4] == b"%PDF":
        try:
            from facturx import get_facturx_xml_from_pdf
            result = get_facturx_xml_from_pdf(inhalt)
            # factur-x gibt (dateiname, xml_bytes) zurück
            xml_bytes = result[1] if isinstance(result, tuple) else result
            if xml_bytes:
                ergebnis = _analysiere_xml(xml_bytes)
                if ergebnis.format == "xrechnung":
                    ergebnis.format = "xrechnung"
                else:
                    ergebnis.format = "zugferd"
                # Fälligkeit aus PDF-Text wenn XML keinen Zahlungstext hat
                if not ergebnis.felder.get("faellig_am") or \
                        ergebnis.felder.get("faellig_am") == ergebnis.felder.get("datum"):
                    try:
                        import io
                        from pypdf import PdfReader
                        pdf_text = "\n".join(
                            p.extract_text() or "" for p in PdfReader(io.BytesIO(inhalt)).pages
                        )
                        faellig = _faellig_aus_text(pdf_text, ergebnis.felder.get("datum"))
                        if faellig:
                            ergebnis.felder["faellig_am"] = faellig
                    except Exception:
                        pass
                return ergebnis
        except Exception:
            pass
        return _extrahiere_pdf_text(inhalt)

    return AnalyseErgebnis(format="unbekannt", warnungen=["Dateiformat nicht unterstützt."])


def _analysiere_xml(xml_bytes: bytes) -> AnalyseErgebnis:
    """Erkennt CII vs. UBL anhand des Root-Elements."""
    try:
        from lxml import etree
        root = etree.fromstring(xml_bytes, parser=_xml_parser())
        tag = root.tag or ""
        if "CrossIndustryInvoice" in tag:
            ergebnis = _parse_cii_xml(xml_bytes)
        elif "CrossIndustryDocument" in tag:
            # Issue #479: ZUGFeRD 1.0 (2014) - auf CII-Struktur (ZUGFeRD 2.x) umschreiben
            xml_bytes = _zugferd1_zu_cii(root)
            ergebnis = _parse_cii_xml(xml_bytes)
        elif "Invoice" in tag or "CreditNote" in tag:
            ergebnis = _parse_ubl_xml(xml_bytes)
        else:
            return AnalyseErgebnis(format="xml", warnungen=[f"Unbekanntes XML-Root-Element: {tag}"])
    except Exception as e:
        return AnalyseErgebnis(format="xml", warnungen=[f"XML-Parsing fehlgeschlagen: {e}"])
    _pflichtangaben_pruefen(ergebnis, xml_bytes)
    return ergebnis


def _pflichtangaben_pruefen(ergebnis: AnalyseErgebnis, xml_bytes: bytes) -> None:
    """Issue #663: Pflichtangaben für den Vorsteuerabzug prüfen (nicht bei Gutschriften, die
    werden ohnehin nicht als Rechnung übernommen – dort nur das Vorzeichen der Beträge). Fehler der
    Prüfung brechen den Import nie ab."""
    try:
        from lxml import etree
        from utils.erechnung_pflichtangaben import daten_aus_xml, gutschrift_vorzeichen, pruefe_pflichtangaben
        daten = daten_aus_xml(etree.fromstring(xml_bytes, parser=_xml_parser()))
        if not daten:
            return
        if ergebnis.ist_gutschrift:
            ergebnis.warnungen += gutschrift_vorzeichen(daten)
            return
        ergebnis.empfaenger_name = daten.get("empfaenger_name")
        hinweise = pruefe_pflichtangaben(daten)
        # Stufe 2: offizielle Regeln (EN 16931, XRechnung) per Schematron, lokal
        from utils import erechnung_norm
        hinweise += erechnung_norm.hinweise(erechnung_norm.pruefen(xml_bytes))
        if hinweise:
            # Die Einzelmeldungen zu Rechnungsnummer/Lieferantenname stecken dann im Sammelhinweis
            ergebnis.warnungen = [w for w in ergebnis.warnungen
                                  if not w.startswith(("BT-1:", "BT-27:"))] + hinweise
    except Exception:
        pass
