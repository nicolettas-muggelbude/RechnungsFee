"""
CSV-Parser für Bank-Kontoauszüge.

Verwendet stdlib csv + charset-normalizer (kein pandas).
Gibt list[dict] zurück – kein SQLAlchemy-Bezug.
"""

import csv
import io
import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Optional

# IBAN-Muster: Länderkürzel + Prüfziffern + volle 4er-Gruppen + optionale Restgruppe (1–4 Zeichen).
# {2,6} volle Gruppen + Restgruppe deckt alle gängigen IBANs (DE 22 Stellen: 4 Gruppen + Rest "78").
_IBAN_RE = re.compile(r'[A-Z]{2}\d{2}(?:\s?[0-9A-Z]{4}){2,6}\s?[0-9A-Z]{1,4}')

from charset_normalizer import from_bytes


# ---------------------------------------------------------------------------
# Encoding & Delimiter
# ---------------------------------------------------------------------------

# Bei sehr wenig Nicht-ASCII-Text (z.B. DATEV-Exporte mit nur vereinzelten Umlauten)
# rät charset_normalizer mangels Signal manchmal auf exotische DOS-Codepages.
# Deutsche Business-Exporte (DATEV, Banken) sind praktisch nie DOS-kodiert,
# sondern cp1252/iso-8859-1 – bei so einem Treffer daher cp1252 bevorzugen (Issue #250).
_UNPLAUSIBLE_DOS_CODEPAGES = {
    "cp437", "cp720", "cp737", "cp775", "cp850", "cp852", "cp855",
    "cp857", "cp858", "cp860", "cp861", "cp862", "cp863", "cp864",
    "cp865", "cp866", "cp869", "cp874",
}


def detect_encoding(raw: bytes) -> str:
    # UTF-8-BOM (z.B. PayPal-Exporte) explizit behandeln – sonst landet "﻿" im
    # ersten Spaltennamen und Template-Erkennung/Mapping schlagen komplett fehl (Issue #248).
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    result = from_bytes(raw).best()
    if result is None:
        return "UTF-8"
    encoding = result.encoding or "UTF-8"
    if encoding.lower() in _UNPLAUSIBLE_DOS_CODEPAGES:
        try:
            raw.decode("cp1252")
            return "cp1252"
        except UnicodeDecodeError:
            pass
    return encoding


def decode_csv_text(raw: bytes, encoding: str) -> str:
    """Dekodiert raw und entfernt ein führendes BOM immer, unabhängig von encoding.

    Ein Bank-Template hat i.d.R. eine fest hinterlegte encoding (z.B. "UTF-8" statt
    "utf-8-sig", siehe seed.py) - die gewinnt beim Aufruf bewusst gegen die BOM-fähige
    detect_encoding()-Erkennung (Vorlagen-encoding soll normalerweise Vorrang haben).
    Ohne diesen Schritt landet ein UTF-8-BOM dadurch als sichtbares U+FEFF vor dem
    ersten Spaltennamen im Text, der Feldabgleich schlägt für jede Zeile still fehl und
    es werden 0 Transaktionen erkannt (Issue #398). Bei Dateien ohne BOM ist dies ein
    No-Op, ändert also nichts am bestehenden Verhalten.
    """
    return raw.decode(encoding, errors="replace").removeprefix("﻿")


def detect_delimiter(text: str) -> str:
    """Zählt Vorkommen typischer Delimiter in der ersten Zeile."""
    first_line = text.split("\n")[0]
    counts = {";": first_line.count(";"), ",": first_line.count(","), "\t": first_line.count("\t")}
    return max(counts, key=lambda k: counts[k])


# ---------------------------------------------------------------------------
# Template-Matching
# ---------------------------------------------------------------------------

def match_score(header: list[str], erkennungs_spalten: list[str]) -> float:
    """Gibt Anteil der Erkennungsspalten zurück die im Header vorkommen (0.0–1.0)."""
    if not erkennungs_spalten:
        return 0.0
    header_clean = [h.strip().strip('"') for h in header]
    treffer = sum(1 for s in erkennungs_spalten if s in header_clean)
    return treffer / len(erkennungs_spalten)


def find_best_template(header: list[str], templates: list) -> Optional[object]:
    """Gibt das Template mit dem höchsten Match-Score zurück (mind. 0.8)."""
    best = None
    best_score = 0.0
    for tpl in templates:
        mapping = json.loads(tpl.column_mapping) if isinstance(tpl.column_mapping, str) else tpl.column_mapping
        erkennungs = mapping.get("__erkennungs__", [])
        score = match_score(header, erkennungs)
        if score > best_score:
            best_score = score
            best = tpl
    if best_score >= 0.8:
        return best
    return None


_HEADER_SUCH_FENSTER = 20


def find_header_row(lines: list[str], delimiter: str, erkennungs_spalten: list[str]) -> Optional[int]:
    """Sucht innerhalb der ersten Zeilen (Fenster _HEADER_SUCH_FENSTER) die Zeile mit dem
    besten Spalten-Treffer gegen erkennungs_spalten und gibt deren Index zurück, oder None
    wenn keine Zeile eine ausreichende Übereinstimmung liefert (score >= 0.8, wie
    find_best_template()).

    Manche Banken (z.B. DKB) stellen vor der eigentlichen Spaltenüberschrift eine Anzahl
    Metazeilen voran (Kontobezeichnung, Kontostand), die zwischen Exports variieren kann - ein
    fest hinterlegtes skip_rows trifft dann nicht mehr zuverlässig (Issue #398)."""
    if not erkennungs_spalten:
        return None
    best_idx = None
    best_score = 0.0
    for i, zeile in enumerate(lines[:_HEADER_SUCH_FENSTER]):
        row = next(csv.reader([zeile], delimiter=delimiter, quotechar='"'), [])
        score = match_score(row, erkennungs_spalten)
        if score > best_score:
            best_score = score
            best_idx = i
    if best_score >= 0.8:
        return best_idx
    return None


# ---------------------------------------------------------------------------
# Datums- & Betrags-Konvertierung
# ---------------------------------------------------------------------------

def parse_datum(wert: str, fmt: str) -> Optional[date]:
    wert = wert.strip()
    if not wert:
        return None
    try:
        return datetime.strptime(wert, fmt).date()
    except ValueError:
        pass
    # Nicht-null-gepolsterte Datumsangaben: D.M.YYYY oder D/M/YYYY (z. B. Deutsche Bank)
    m = re.match(r'^(\d{1,2})[./](\d{1,2})[./](\d{2,4})$', wert)
    if m:
        try:
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if y < 100:
                y += 2000
            return date(y, mo, d)
        except ValueError:
            pass
    for fallback in ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(wert, fallback).date()
        except ValueError:
            continue
    # Datum mit angehängter Uhrzeit, z. B. Finom-Kurzexport "27.11.2026 09:42:03"
    m = re.match(r'^(\S+)[ T]\d{1,2}:\d{2}(?::\d{2})?$', wert)
    if m:
        return parse_datum(m.group(1), fmt)
    return None


def parse_betrag(wert: str, decimal_sep: str = ",") -> Optional[Decimal]:
    wert = wert.strip().replace(" ", "").replace("\xa0", "")
    if not wert:
        return None
    if decimal_sep == ",":
        wert = wert.replace(".", "").replace(",", ".")
    else:
        wert = wert.replace(",", "")
    try:
        return Decimal(wert)
    except InvalidOperation:
        return None


# ---------------------------------------------------------------------------
# Haupt-Parser
# ---------------------------------------------------------------------------

def parse_csv(
    raw: bytes,
    column_mapping: dict,
    delimiter: Optional[str] = None,
    encoding: Optional[str] = None,
    decimal_separator: str = ",",
    date_format: str = "%d.%m.%Y",
    skip_rows: int = 0,
) -> list[dict]:
    """
    Parst eine Bank-CSV-Datei anhand des column_mapping und gibt eine Liste
    von normalisierten Transaktions-Dicts zurück.

    Jedes Dict enthält die Schlüssel:
        datum, valuta, buchungstext, verwendungszweck,
        partner_name, partner_iban, partner_bic,
        betrag, waehrung, saldo, referenz
    """
    enc = encoding or detect_encoding(raw)
    text = decode_csv_text(raw, enc)
    delim = delimiter or detect_delimiter(text)

    # Mapping ohne internen Sonderkey
    mapping = {k: v for k, v in column_mapping.items() if not k.startswith("__")}

    lines = text.splitlines()
    lines = lines[skip_rows:]  # Kopfzeilen überspringen (z.B. ING hat 13 Metazeilen)
    reader = csv.DictReader(lines, delimiter=delim, quotechar='"')

    ergebnis = []
    for row in reader:
        tx: dict = {
            "datum": None,
            "valuta": None,
            "buchungstext": None,
            "verwendungszweck": None,
            "partner_name": None,
            "partner_iban": None,
            "partner_bic": None,
            "betrag": None,
            "waehrung": "EUR",
            "saldo": None,
            "referenz": None,
            "quell_konto": None,
            "quell_konto_name": None,
            "roh": dict(row),  # Originaldaten für Debugging
        }

        for csv_spalte, ziel_feld in mapping.items():
            # csv.DictReader füllt zu kurze Zeilen mit None statt "" auf (restval) –
            # row.get(..., "") hilft dort nicht, da der Schlüssel existiert, nur der Wert None ist (Issue #247)
            wert = (row.get(csv_spalte) or "").strip()
            # Manche Banken (z.B. Finom) schreiben "N/A" statt eines leeren Felds, u.a. bei
            # Kartenzahlungen ohne Verwendungszweck - ohne diese Normalisierung landet der
            # Literal-String "N/A" in der Buchung (Issue #342).
            if wert.upper() == "N/A":
                wert = ""
            if not wert:
                continue

            if ziel_feld == "datum":
                tx["datum"] = parse_datum(wert, date_format)
            elif ziel_feld == "valuta":
                tx["valuta"] = parse_datum(wert, date_format)
            elif ziel_feld == "betrag":
                tx["betrag"] = parse_betrag(wert, decimal_separator)
            elif ziel_feld == "saldo":
                tx["saldo"] = parse_betrag(wert, decimal_separator)
            elif ziel_feld == "waehrung":
                tx["waehrung"] = wert[:3].upper()
            elif ziel_feld == "partner_name" and not tx["partner_name"]:
                tx["partner_name"] = wert[:200]
            elif ziel_feld == "partner_name_alt" and not tx["partner_name"]:
                # Fallback-Feld (z.B. DKB: Zahlungspflichtiger vs. Zahlungsempfänger)
                tx["partner_name"] = wert[:200]
            elif ziel_feld in tx:
                tx[ziel_feld] = wert

        # Zeile nur übernehmen wenn Datum und Betrag vorhanden
        if tx["datum"] is not None and tx["betrag"] is not None:
            ergebnis.append(tx)

    return ergebnis


def _spalten_key(name: str) -> str:
    """Spaltennamen vergleichbar machen: Großschreibung, Umlaute, Leerzeichen und Bindestriche fallen weg."""
    s = name.strip().lower()
    for alt, neu in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(alt, neu)
    return re.sub(r"[^a-z0-9]", "", s)


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def extract_eigene_email(raw: bytes) -> Optional[str]:
    """Eigene Adresse aus Absender- und Empfänger-Spalte, wenn der Export keine IBAN trägt.

    Die eigene Adresse steht in (fast) jeder Zeile, die Gegenstelle nur in einzelnen.
    „Absender E-Mail-Adresse“ und „Absender-E-Mail-Adresse“ gelten als dieselbe Spalte.
    Gibt None zurück, wenn die Spalten fehlen oder zwei Adressen gleich oft vorkommen.
    """
    enc = detect_encoding(raw)
    text = decode_csv_text(raw, enc)
    delim = detect_delimiter(text)
    zeilen = list(csv.reader(io.StringIO(text), delimiter=delim, quotechar='"'))

    header_idx = absender_i = empfaenger_i = None
    for i, row in enumerate(zeilen[:_HEADER_SUCH_FENSTER]):
        keys = [_spalten_key(zelle) for zelle in row]
        absender = next((j for j, k in enumerate(keys) if k.startswith("absender") and "email" in k), None)
        empfaenger = next((j for j, k in enumerate(keys) if k.startswith("empfaenger") and "email" in k), None)
        if absender is not None and empfaenger is not None:
            header_idx, absender_i, empfaenger_i = i, absender, empfaenger
            break
    if header_idx is None:
        return None

    zaehler: dict[str, int] = {}
    original: dict[str, str] = {}
    for row in zeilen[header_idx + 1:]:
        if not any(zelle.strip() for zelle in row):
            continue
        gesehen: set[str] = set()
        for idx in (absender_i, empfaenger_i):
            if idx >= len(row):
                continue
            wert = row[idx].strip()
            if not _EMAIL_RE.match(wert):
                continue
            key = wert.lower()
            if key in gesehen:
                continue
            gesehen.add(key)
            zaehler[key] = zaehler.get(key, 0) + 1
            original.setdefault(key, wert)
    if not zaehler:
        return None
    beste = max(zaehler.values())
    kandidaten = [key for key, anzahl in zaehler.items() if anzahl == beste]
    if len(kandidaten) != 1:
        return None
    return original[kandidaten[0]]


def extract_konto_iban(raw: bytes, template) -> Optional[str]:
    """
    Sucht in den übersprungenen Header-Zeilen (skip_rows) nach der eigenen Konto-IBAN.
    Gibt die IBAN ohne Leerzeichen zurück oder None.
    """
    skip_rows = getattr(template, "skip_rows", 0)
    if skip_rows == 0:
        return None
    enc = detect_encoding(raw)
    text = decode_csv_text(raw, enc)
    header_text = "\n".join(text.splitlines()[:skip_rows])
    match = _IBAN_RE.search(header_text)
    if match:
        iban = match.group(0).replace(" ", "")
        if len(iban) >= 15:
            return iban
    return None


def is_camt(raw: bytes) -> bool:
    """Erkennt CAMT ISO 20022 XML anhand der ersten 500 Bytes."""
    sniff = raw[:500]
    return b'<Document' in sniff and b'camt.' in sniff.lower()


def is_zip(raw: bytes) -> bool:
    return raw[:4] == b'PK\x03\x04'


def is_xlsx(raw: bytes) -> bool:
    """Erkennt ein Excel-Arbeitsbuch (.xlsx) an der ZIP-Struktur mit xl/workbook.xml.

    Muss vor is_zip() geprüft werden: eine XLSX-Datei ist ebenfalls ein ZIP und würde
    sonst im CAMT-ZIP-Pfad landen ("keine verwertbaren CAMT-XML-Dateien")."""
    if not is_zip(raw):
        return False
    import zipfile, io as _io
    try:
        with zipfile.ZipFile(_io.BytesIO(raw)) as zf:
            return "xl/workbook.xml" in zf.namelist()
    except Exception:
        return False


# ---------------------------------------------------------------------------
# XLSX -> CSV-Text
# ---------------------------------------------------------------------------

_XLSX_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_XLSX_REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_XLSX_PKG_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
# Excel zählt Serientage ab dem 30.12.1899 (inkl. des fiktiven 29.02.1900).
_XLSX_DATUMS_OFFSET = date(1899, 12, 30)


def _xlsx_spalten_index(ref: str) -> int:
    """Wandelt eine Zellreferenz ("C7") in den nullbasierten Spaltenindex (2) um."""
    m = re.match(r"([A-Z]+)", (ref or "").upper())
    if not m:
        return 0
    idx = 0
    for zeichen in m.group(1):
        idx = idx * 26 + (ord(zeichen) - 64)
    return idx - 1


def _xlsx_ist_datumsformat(code: str) -> bool:
    """Prüft einen Zahlenformatcode auf Datums-/Zeitanteile (y, m, d, h, s)."""
    bereinigt = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code or "").lower()
    return bool(re.search(r"[ymdhs]", bereinigt))


def _xlsx_zahlenformate(zf) -> list[str]:
    """Gibt je Zellstil (cellXfs-Index) den Zahlenformatcode zurück."""
    # defusedxml statt stdlib ET: XLSX ist eine Nutzerdatei aus dem Import (Bandit B314).
    import defusedxml.ElementTree as ET
    try:
        root = ET.fromstring(zf.read("xl/styles.xml"))
    except Exception:
        return []
    eigene: dict[int, str] = {}
    for fmt in root.iter(f"{_XLSX_NS}numFmt"):
        try:
            eigene[int(fmt.get("numFmtId"))] = fmt.get("formatCode") or ""
        except (TypeError, ValueError):
            continue
    formate: list[str] = []
    xfs = root.find(f"{_XLSX_NS}cellXfs")
    if xfs is not None:
        for xf in xfs.findall(f"{_XLSX_NS}xf"):
            try:
                fid = int(xf.get("numFmtId") or 0)
            except ValueError:
                fid = 0
            if fid in eigene:
                formate.append(eigene[fid])
            elif 14 <= fid <= 22 or 45 <= fid <= 47:
                formate.append("dd.mm.yyyy")
            else:
                formate.append("")
    return formate


def _xlsx_shared_strings(zf) -> list[str]:
    import defusedxml.ElementTree as ET
    try:
        root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    except Exception:
        return []
    return [
        "".join(t.text or "" for t in si.iter(f"{_XLSX_NS}t"))
        for si in root.findall(f"{_XLSX_NS}si")
    ]


def _xlsx_erstes_sheet(zf) -> str:
    """Pfad des ersten Arbeitsblatts innerhalb des Archivs."""
    import defusedxml.ElementTree as ET
    try:
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        sheet = wb.find(f"{_XLSX_NS}sheets/{_XLSX_NS}sheet")
        rid = sheet.get(f"{_XLSX_REL_NS}id") if sheet is not None else None
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        for rel in rels.findall(f"{_XLSX_PKG_REL_NS}Relationship"):
            if rel.get("Id") == rid:
                ziel = (rel.get("Target") or "").lstrip("/")
                return ziel if ziel.startswith("xl/") else f"xl/{ziel.lstrip('./')}"
    except Exception:
        pass
    return "xl/worksheets/sheet1.xml"


def _xlsx_zellwert(cell, shared: list[str], formate: list[str]) -> tuple[str, bool]:
    """Gibt (Text, ist_rohe_Zahl) einer Zelle zurück."""
    typ = cell.get("t")
    if typ == "inlineStr":
        return "".join(t.text or "" for t in cell.iter(f"{_XLSX_NS}t")), False
    v = cell.find(f"{_XLSX_NS}v")
    if v is None or v.text is None:
        return "", False
    roh = v.text
    if typ == "s":
        try:
            return shared[int(roh)], False
        except (ValueError, IndexError):
            return "", False
    if typ in ("str", "e"):
        return roh, False
    if typ == "b":
        return ("ja" if roh == "1" else "nein"), False
    try:
        stil = int(cell.get("s") or 0)
    except ValueError:
        stil = 0
    code = formate[stil] if 0 <= stil < len(formate) else ""
    if code and _xlsx_ist_datumsformat(code):
        try:
            return (_XLSX_DATUMS_OFFSET + timedelta(days=float(roh))).strftime("%d.%m.%Y"), False
        except (ValueError, OverflowError):
            return roh, False
    return roh, True


def _xlsx_zahl(wert: str, decimal_separator: str) -> str:
    """Formatiert einen Excel-Zahlenwert ohne Tausendertrennzeichen und ohne
    Fließkomma-Artefakte (-4.9000000000000004 -> -4,9)."""
    try:
        zahl = Decimal(wert)
        if not zahl.is_finite():
            return wert
        zahl = zahl.quantize(Decimal("0.0000000001")).normalize()
    except (InvalidOperation, ValueError):
        return wert
    text = format(zahl, "f")
    return text.replace(".", decimal_separator) if decimal_separator != "." else text


def _csv_feld(wert: str) -> str:
    if any(zeichen in wert for zeichen in (';', '"', "\n", "\r")):
        return '"' + wert.replace('"', '""') + '"'
    return wert


def xlsx_zu_csv_text(raw: bytes, decimal_separator: str = ",") -> str:
    """Wandelt das erste Arbeitsblatt einer XLSX-Datei in CSV-Text (Delimiter ';') um.

    Datumszellen werden als dd.mm.yyyy ausgegeben, Zahlen mit dem übergebenen
    Dezimaltrennzeichen – so läuft dieselbe Template-Erkennung und derselbe
    parse_csv()-Pfad wie bei einer CSV-Datei."""
    import zipfile, io as _io
    import defusedxml.ElementTree as ET
    with zipfile.ZipFile(_io.BytesIO(raw)) as zf:
        shared = _xlsx_shared_strings(zf)
        formate = _xlsx_zahlenformate(zf)
        root = ET.fromstring(zf.read(_xlsx_erstes_sheet(zf)))

    zeilen: list[str] = []
    daten = root.find(f"{_XLSX_NS}sheetData")
    for row in (daten.findall(f"{_XLSX_NS}row") if daten is not None else []):
        werte: dict[int, str] = {}
        for cell in row.findall(f"{_XLSX_NS}c"):
            wert, ist_zahl = _xlsx_zellwert(cell, shared, formate)
            if ist_zahl and wert:
                wert = _xlsx_zahl(wert, decimal_separator)
            # Zeilenumbrüche in Zellwerten (z. B. mehrzeiliger Verwendungszweck) zu Leerzeichen:
            # parse_csv() liest zeilenweise, ein Umbruch im Feld würde den Datensatz zerreißen.
            wert = wert.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
            werte[_xlsx_spalten_index(cell.get("r"))] = wert
        if not any(werte.values()):
            continue
        breite = max(werte) + 1
        zeilen.append(";".join(_csv_feld(werte.get(i, "")) for i in range(breite)))
    return "\n".join(zeilen)


def extract_xml_from_zip(raw: bytes) -> Optional[bytes]:
    """Gibt den Inhalt der ersten XML-Datei aus einem ZIP zurück (Legacy)."""
    import zipfile, io as _io
    try:
        with zipfile.ZipFile(_io.BytesIO(raw)) as zf:
            xml_names = sorted(n for n in zf.namelist() if n.lower().endswith('.xml'))
            if xml_names:
                return zf.read(xml_names[0])
    except Exception:
        pass
    return None


def parse_camt_from_zip(raw: bytes) -> tuple[Optional[str], list[dict]]:
    """Parst alle CAMT-XMLs aus einem ZIP-Archiv und gibt (konto_iban, transaktionen) zurück.
    Sparkasse und andere Banken liefern ZIP mit einer XML pro Monat.
    """
    import zipfile, io as _io
    try:
        with zipfile.ZipFile(_io.BytesIO(raw)) as zf:
            xml_names = sorted(n for n in zf.namelist() if n.lower().endswith('.xml'))
            if not xml_names:
                return None, []
            konto_iban: Optional[str] = None
            alle: list[dict] = []
            for name in xml_names:
                xml_raw = zf.read(name)
                if konto_iban is None:
                    konto_iban = extract_konto_iban_camt(xml_raw)
                alle.extend(parse_camt(xml_raw))
            return konto_iban, alle
    except Exception:
        pass
    return None, []


def extract_konto_iban_camt(raw: bytes) -> Optional[str]:
    """Extrahiert die eigene Konto-IBAN aus einem CAMT.053/054-XML."""
    # defusedxml statt stdlib ET: schützt vor Entity-Expansion-DoS bei präparierten
    # Bank-Export-Dateien (externe/Nutzerdaten-Import, Bandit B314).
    import defusedxml.ElementTree as ET
    try:
        root = ET.fromstring(raw)
        ns_match = re.match(r'\{([^}]+)\}', root.tag)
        p = f'{{{ns_match.group(1)}}}' if ns_match else ''
        for path in [
            f'.//{p}Stmt/{p}Acct/{p}Id/{p}IBAN',
            f'.//{p}Ntfctn/{p}Acct/{p}Id/{p}IBAN',
            f'.//{p}Acct/{p}Id/{p}IBAN',
        ]:
            el = root.find(path)
            if el is not None and el.text:
                return el.text.strip().replace(' ', '')
    except Exception:
        pass
    return None


def parse_camt(raw: bytes) -> list[dict]:
    """Parst CAMT.053/054 ISO 20022 XML und gibt normalisierte Transaktionsdicts zurück."""
    # defusedxml statt stdlib ET: schützt vor Entity-Expansion-DoS bei präparierten
    # Bank-Export-Dateien (externe/Nutzerdaten-Import, Bandit B314).
    import defusedxml.ElementTree as ET
    from decimal import InvalidOperation as _IE

    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return []

    ns_match = re.match(r'\{([^}]+)\}', root.tag)
    p = f'{{{ns_match.group(1)}}}' if ns_match else ''

    ergebnis = []
    for ntry in root.iter(f'{p}Ntry'):
        tx: dict = {
            'datum': None, 'valuta': None, 'buchungstext': None,
            'verwendungszweck': None, 'partner_name': None, 'partner_iban': None,
            'partner_bic': None, 'betrag': None, 'waehrung': 'EUR',
            'saldo': None, 'referenz': None,
        }

        # Betrag + Vorzeichen
        amt_el = ntry.find(f'{p}Amt')
        if amt_el is None or not (amt_el.text or '').strip():
            continue
        try:
            betrag = Decimal(amt_el.text.strip())
        except (InvalidOperation, AttributeError):
            continue
        tx['waehrung'] = amt_el.get('Ccy', 'EUR')
        ind = ntry.find(f'{p}CdtDbtInd')
        if ind is not None and (ind.text or '').strip() == 'DBIT':
            betrag = -betrag
        tx['betrag'] = betrag

        # Buchungsdatum
        for date_tag in (f'{p}BookgDt/{p}Dt', f'{p}ValDt/{p}Dt'):
            el = ntry.find(date_tag)
            if el is not None and (el.text or '').strip():
                try:
                    tx['datum'] = datetime.strptime(el.text.strip(), '%Y-%m-%d').date()
                    break
                except ValueError:
                    pass
        if tx['datum'] is None:
            continue

        # Valutadatum
        val_el = ntry.find(f'{p}ValDt/{p}Dt')
        if val_el is not None and (val_el.text or '').strip():
            try:
                tx['valuta'] = datetime.strptime(val_el.text.strip(), '%Y-%m-%d').date()
            except ValueError:
                pass

        # Buchungstext
        addtl = ntry.find(f'{p}AddtlNtryInf')
        if addtl is not None and addtl.text:
            tx['buchungstext'] = addtl.text.strip()[:255]

        # Transaktionsdetails
        for td in ntry.iter(f'{p}TxDtls'):
            if not tx['verwendungszweck']:
                el = td.find(f'{p}RmtInf/{p}Ustrd')
                if el is not None and el.text:
                    tx['verwendungszweck'] = el.text.strip()[:500]

            if not tx['partner_name']:
                for nm_path in (
                    f'{p}RltdPties/{p}Cdtr/{p}Nm',
                    f'{p}RltdPties/{p}Dbtr/{p}Nm',
                ):
                    el = td.find(nm_path)
                    if el is not None and el.text:
                        tx['partner_name'] = el.text.strip()[:200]
                        break

            if not tx['partner_iban']:
                for iban_path in (
                    f'{p}RltdPties/{p}CdtrAcct/{p}Id/{p}IBAN',
                    f'{p}RltdPties/{p}DbtrAcct/{p}Id/{p}IBAN',
                ):
                    el = td.find(iban_path)
                    if el is not None and el.text:
                        tx['partner_iban'] = el.text.strip().replace(' ', '')
                        break

            if not tx['partner_bic']:
                for bic_path in (
                    f'{p}RltdAgts/{p}CdtrAgt/{p}FinInstnId/{p}BICFI',
                    f'{p}RltdAgts/{p}DbtrAgt/{p}FinInstnId/{p}BICFI',
                ):
                    el = td.find(bic_path)
                    if el is not None and el.text:
                        tx['partner_bic'] = el.text.strip()
                        break

            if not tx['referenz']:
                el = td.find(f'{p}Refs/{p}EndToEndId')
                if el is not None and el.text:
                    tx['referenz'] = el.text.strip()[:100]

        ergebnis.append(tx)
    return ergebnis


_BUNQ_LETZTE_SPALTE_RE = re.compile(r'^(.*,)""([^"].*)""$')


def _bunq_zeilen_reparieren(text: str) -> str:
    """Issue #466: bunq schreibt die letzte Spalte (Description) doppelt gequotet, z. B.
    `,"Firma",""Rechnung, Oktober""`. Für einen CSV-Parser ist das ein leeres Feld mit
    nachfolgendem Text - am Verwendungszweck blieb `""` hängen, und Kommas darin schnitten ihn ab.
    Wird in ein regulär gequotetes Feld umgeschrieben (innere Anführungszeichen verdoppelt)."""
    zeilen = []
    for zeile in text.splitlines():
        m = _BUNQ_LETZTE_SPALTE_RE.match(zeile)
        if m:
            zeile = f'{m.group(1)}"{m.group(2).replace(chr(34), chr(34) * 2)}"'
        zeilen.append(zeile)
    return "\n".join(zeilen)


def _kontist_vorgemerkte_entfernen(text: str, delimiter: str) -> str:
    """Issue #705: Kontist exportiert auch vorgemerkte (noch nicht endgültig gebuchte) Umsätze,
    Spalte "Buchungsstatus" = "Vorgemerkt". Sie kommen später gebucht ein zweites Mal - beim
    Import auslassen, sonst entstehen Dubletten mit abweichendem Datum/Betrag."""
    zeilen = list(csv.reader(io.StringIO(text), delimiter=delimiter, quotechar='"'))
    spalte = next(
        ((i, z.index("Buchungsstatus")) for i, z in enumerate(zeilen) if "Buchungsstatus" in z), None,
    )
    if spalte is None:
        return text
    kopf, idx = spalte
    behalten = zeilen[:kopf + 1] + [
        z for z in zeilen[kopf + 1:]
        if not (len(z) > idx and z[idx].strip().lower() == "vorgemerkt")
    ]
    if len(behalten) == len(zeilen):
        return text
    aus = io.StringIO()
    csv.writer(aus, delimiter=delimiter, quotechar='"', lineterminator="\n").writerows(behalten)
    return aus.getvalue()


def parse_csv_mit_template(raw: bytes, template) -> tuple[list[dict], str]:
    """
    Parst raw-Bytes mit einem BankTemplate-Objekt.
    Gibt (transaktionen, erkannte_encoding) zurück.
    """
    mapping = json.loads(template.column_mapping) if isinstance(template.column_mapping, str) else template.column_mapping
    ist_excel = is_xlsx(raw)
    if ist_excel:
        raw = xlsx_zu_csv_text(raw, template.decimal_separator).encode("utf-8")
    enc = detect_encoding(raw)
    effective_encoding = "UTF-8" if ist_excel else (template.encoding or enc)
    if getattr(template, "id", None) == "bunq":
        raw = _bunq_zeilen_reparieren(decode_csv_text(raw, effective_encoding)).encode("utf-8")
        effective_encoding = "UTF-8"
    elif getattr(template, "id", None) == "kontist":
        raw = _kontist_vorgemerkte_entfernen(
            decode_csv_text(raw, effective_encoding), template.delimiter,
        ).encode("utf-8")
        effective_encoding = "UTF-8"

    # skip_rows ist am Template fest hinterlegt, manche Banken (z.B. DKB) stellen der
    # eigentlichen Spaltenüberschrift aber eine je nach Export wechselnde Anzahl Metazeilen
    # voran (Kontobezeichnung, Kontostand) - ein starres skip_rows trifft dann nicht mehr
    # zuverlässig. Nur ein Fallback (Issue #398): stimmt die konfigurierte Zeile bereits mit
    # den Erkennungsspalten überein, ändert sich am Ergebnis nichts.
    skip_rows = template.skip_rows
    erkennungs = mapping.get("__erkennungs__", [])
    if erkennungs:
        text = decode_csv_text(raw, effective_encoding)
        lines = text.splitlines()
        konfigurierte_zeile = next(
            csv.reader(lines[skip_rows:skip_rows + 1], delimiter=template.delimiter, quotechar='"'), []
        )
        if match_score(konfigurierte_zeile, erkennungs) < 0.8:
            gefunden = find_header_row(lines, template.delimiter, erkennungs)
            if gefunden is not None:
                skip_rows = gefunden

    transaktionen = parse_csv(
        raw=raw,
        column_mapping=mapping,
        delimiter=template.delimiter,
        encoding=effective_encoding,
        decimal_separator=template.decimal_separator,
        date_format=template.date_format,
        skip_rows=skip_rows,
    )
    return transaktionen, enc
