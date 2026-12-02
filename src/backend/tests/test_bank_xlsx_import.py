"""
XLSX-Unterstützung im Bank-Import.

Bank-Exporte kommen zunehmend als Excel-Arbeitsbuch statt CSV. Die Datei wird im
Parser in CSV-Text umgewandelt (Datum als Excel-Serienwert, Zahlen mit dem
Dezimaltrennzeichen der Vorlage), damit Template-Erkennung und parse_csv()
unverändert greifen.
"""
import csv
import io
import zipfile
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database.connection import Base
from database.models import BankTemplate
from database.seed import seed_bank_templates
from utils.bank_csv_parser import (
    find_best_template,
    is_xlsx,
    is_zip,
    parse_csv_mit_template,
    xlsx_zu_csv_text,
)

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

KOPFZEILE = [
    "Buchungstag", "Referenzkonto", "Name Referenzkonto", "Betrag", "Kontostand",
    "Waehrung", "Beguenstigter/Auftraggeber", "IBAN Beguenstigter/Auftraggeber",
    "Verwendungszweck", "E-Ref",
]


def _spalte(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def _xlsx_bauen(zeilen: list[list[object]], datum_stil: bool = True) -> bytes:
    """Baut ein minimales XLSX mit Shared Strings, Zahlen und Datumsformat (Stil 1)."""
    shared: list[str] = []
    sheet_rows = []
    for r, zeile in enumerate(zeilen, start=1):
        zellen = []
        for c, wert in enumerate(zeile):
            ref = f"{_spalte(c)}{r}"
            if isinstance(wert, (int, float)) and not isinstance(wert, bool):
                stil = ' s="1"' if datum_stil and r > 1 and c == 0 else ""
                zellen.append(f'<c r="{ref}"{stil}><v>{wert}</v></c>')
            elif wert is None or wert == "":
                continue
            else:
                shared.append(str(wert))
                zellen.append(f'<c r="{ref}" t="s"><v>{len(shared) - 1}</v></c>')
        sheet_rows.append(f'<row r="{r}">{"".join(zellen)}</row>')

    sheet = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<worksheet xmlns="{_NS}"><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>'
    )
    shared_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<sst xmlns="{_NS}" count="{len(shared)}" uniqueCount="{len(shared)}">'
        + "".join(f"<si><t>{s}</t></si>" for s in shared)
        + "</sst>"
    )
    styles = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<styleSheet xmlns="{_NS}"><cellXfs count="2">'
        f'<xf numFmtId="0"/><xf numFmtId="14"/>'
        f"</cellXfs></styleSheet>"
    )
    workbook = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<workbook xmlns="{_NS}" xmlns:r="{_REL_NS}"><sheets>'
        f'<sheet name="Export" sheetId="1" r:id="rId1"/>'
        f"</sheets></workbook>"
    )
    rels = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<Relationships xmlns="{_PKG_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_REL_NS}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{_REL_NS}/sharedStrings" Target="sharedStrings.xml"/>'
        f'<Relationship Id="rId3" Type="{_REL_NS}/styles" Target="styles.xml"/>'
        f"</Relationships>"
    )

    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet)
        zf.writestr("xl/sharedStrings.xml", shared_xml)
        zf.writestr("xl/styles.xml", styles)
    return puffer.getvalue()


@pytest.fixture
def templates():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    seed_bank_templates(db)
    yield db.query(BankTemplate).all()
    db.close()


def test_xlsx_wird_als_excel_und_nicht_als_zip_erkannt():
    raw = _xlsx_bauen([KOPFZEILE])
    assert is_zip(raw) is True
    assert is_xlsx(raw) is True


def test_xlsx_zu_csv_text_wandelt_datum_und_zahlen():
    raw = _xlsx_bauen([
        KOPFZEILE,
        [46357, "konto-1", "Girokonto", -15.76, 2828.76, "EUR", "Amazon", "", "Rechnung 1", "REF1"],
    ])
    zeilen = xlsx_zu_csv_text(raw).splitlines()
    assert zeilen[0].startswith("Buchungstag;Referenzkonto;Name Referenzkonto;Betrag")
    felder = next(csv.reader([zeilen[1]], delimiter=";", quotechar='"'))
    assert felder[0] == "01.12.2026"
    assert felder[3] == "-15,76"
    assert felder[4] == "2828,76"


def test_xlsx_mit_punkt_dezimaltrennzeichen():
    raw = _xlsx_bauen([
        KOPFZEILE,
        [46357, "konto-1", "Girokonto", -15.76, 2828.76, "EUR", "Amazon", "", "Rechnung 1", "REF1"],
    ])
    felder = next(csv.reader([xlsx_zu_csv_text(raw, ".").splitlines()[1]], delimiter=";", quotechar='"'))
    assert felder[3] == "-15.76"
    assert felder[4] == "2828.76"


def test_multi_konto_export_wird_erkannt_und_geparst(templates):
    raw = _xlsx_bauen([
        KOPFZEILE,
        [46357, "konto-1", "Girokonto (Commerzbank)", -15.76, 2828.76, "EUR", "Amazon", "", "Rechnung 1", "REF1"],
        [46356, "konto-2", "Girokonto (Sparkasse)", 1553.14, 1994.81, "EUR", "Rentenversicherung", "DE08600501010008038108", "Rente 11.2026", "REF2"],
    ])
    header = next(csv.reader([xlsx_zu_csv_text(raw).splitlines()[0]], delimiter=";", quotechar='"'))
    vorlage = find_best_template(header, templates)
    assert vorlage is not None and vorlage.id == "multi-konto-export"

    txs, _ = parse_csv_mit_template(raw, vorlage)
    assert len(txs) == 2
    assert txs[0]["datum"] == date(2026, 12, 1)
    assert txs[0]["betrag"] == Decimal("-15.76")
    assert txs[0]["saldo"] == Decimal("2828.76")
    assert txs[0]["partner_name"] == "Amazon"
    assert txs[0]["verwendungszweck"] == "Rechnung 1"
    assert txs[0]["referenz"] == "REF1"
    assert txs[1]["datum"] == date(2026, 11, 30)
    assert txs[1]["betrag"] == Decimal("1553.14")
    assert txs[1]["partner_iban"] == "DE08600501010008038108"
