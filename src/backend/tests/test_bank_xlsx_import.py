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
from database.models import BankImport, BankTemplate, BankTransaktion, Konto
from database.seed import seed_bank_templates
from api.bank_import import ImportiereRequest, _konten_mit_kennung, _vorschau_fuer_bytes, importieren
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


@pytest.fixture
def db_mit_vorlagen():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    seed_bank_templates(db)
    yield db
    db.close()


def _multi_konto_xlsx() -> bytes:
    return _xlsx_bauen([
        KOPFZEILE,
        [46357, "konto-1", "Girokonto (Commerzbank)", -15.76, 2828.76, "EUR", "Amazon", "", "Rechnung 1", "REF1"],
        [46356, "konto-2", "Girokonto (Sparkasse)", 1553.14, 1994.81, "EUR", "Rentenversicherung", "DE08600501010008038108", "Rente 11.2026", "REF2"],
    ])


def test_multi_konto_datei_wird_nach_konten_gruppiert(db_mit_vorlagen):
    db = db_mit_vorlagen
    db.add_all([
        Konto(name="Girokonto (Commerzbank)", anbieter="Commerzbank"),
        Konto(name="Girokonto (Sparkasse)", anbieter="Sparkasse"),
    ])
    db.commit()

    vorschau = _vorschau_fuer_bytes(_multi_konto_xlsx(), None, None, db)

    assert [g.quell_konto for g in vorschau.konten] == ["konto-1", "konto-2"]
    assert [g.quell_konto_name for g in vorschau.konten] == [
        "Girokonto (Commerzbank)",
        "Girokonto (Sparkasse)",
    ]
    assert [g.anzahl for g in vorschau.konten] == [1, 1]
    assert [g.erkannt_ueber for g in vorschau.konten] == ["name", "name"]
    assert {t.konto_id for t in vorschau.transaktionen} == {g.konto_id for g in vorschau.konten}


def test_kurze_oder_mehrdeutige_kontonamen_ordnen_nicht_zu(db_mit_vorlagen):
    db = db_mit_vorlagen
    db.add_all([
        Konto(name="2", anbieter="PayPal", kontoart="zahlungsdienstleister", kennung="a@example.org"),
        Konto(name="Girokonto", anbieter="Bank", iban="DE42700500000856354258"),
    ])
    db.commit()
    raw = _xlsx_bauen([
        KOPFZEILE,
        [46357, "konto-1", "C24 Smartkonto", -1.5, 10, "EUR", "A", "", "x", "R1"],
        [46357, "konto-2", "Girokonto (Commerzbank)", -2.5, 20, "EUR", "B", "", "y", "R2"],
        [46357, "konto-3", "Girokonto (Sparkasse)", -3.5, 30, "EUR", "C", "", "z", "R3"],
    ])

    gruppen = {g.quell_konto_name: g for g in _vorschau_fuer_bytes(raw, None, None, db).konten}

    assert gruppen["C24 Smartkonto"].konto_id is None
    assert gruppen["Girokonto (Commerzbank)"].konto_id is None
    assert gruppen["Girokonto (Sparkasse)"].konto_id is None


def test_zuordnung_ueber_iban_und_email(db_mit_vorlagen):
    db = db_mit_vorlagen
    giro = Konto(name="Hausbank", anbieter="Sparkasse", iban="DE89500105175592776384")
    paypal = Konto(name="PayPal", anbieter="PayPal", kontoart="zahlungsdienstleister", kennung="ich@example.com")
    db.add_all([giro, paypal])
    db.commit()
    raw = _xlsx_bauen([
        KOPFZEILE,
        [46357, "DE89500105175592776384", "Extra-Konto", -1.5, 10, "EUR", "A", "", "x", "R1"],
        [46357, "ich@example.com", "ich@example.com", -2.5, 20, "EUR", "B", "", "y", "R2"],
        [46357, "3ea87ccf-9b5f", "Unbekannt", -3.5, 30, "EUR", "C", "", "z", "R3"],
    ])

    gruppen = {g.quell_konto: g for g in _vorschau_fuer_bytes(raw, None, None, db).konten}

    assert gruppen["DE89500105175592776384"].art == "iban"
    assert gruppen["DE89500105175592776384"].konto_id == giro.id
    assert gruppen["DE89500105175592776384"].erkannt_ueber == "iban"
    assert gruppen["ich@example.com"].art == "email"
    assert gruppen["ich@example.com"].konto_id == paypal.id
    assert gruppen["ich@example.com"].erkannt_ueber == "kennung"
    assert gruppen["3ea87ccf-9b5f"].art == "id"
    assert gruppen["3ea87ccf-9b5f"].konto_id is None


def test_kennung_erkennt_auch_bankkonto(db_mit_vorlagen):
    """Finanzguru führt manche Bankkonten unter einer Konto-ID statt unter der IBAN."""
    db = db_mit_vorlagen
    giro = Konto(
        name="Giro Sparkasse",
        anbieter="Sparkasse",
        kontoart="bank",
        iban="DE89500105175592776384",
        kennung="5a9c45af-755e-3dca-b063-bae6b8b32ce3",
    )
    db.add(giro)
    db.commit()
    raw = _xlsx_bauen([
        KOPFZEILE,
        [46357, "5a9c45af-755e-3dca-b063-bae6b8b32ce3", "Girokonto (Sparkasse)", -1.5, 10, "EUR", "A", "", "x", "R1"],
        [46357, "DE40690514102115072114", "Tagesgeld", -2.5, 20, "EUR", "B", "", "y", "R2"],
    ])

    vorschau = _vorschau_fuer_bytes(raw, None, None, db)
    gruppen = {g.quell_konto: g for g in vorschau.konten}

    assert gruppen["5a9c45af-755e-3dca-b063-bae6b8b32ce3"].konto_id == giro.id
    assert gruppen["5a9c45af-755e-3dca-b063-bae6b8b32ce3"].erkannt_ueber == "kennung"
    assert gruppen["DE40690514102115072114"].konto_id is None
    # Auch der E-Mail-Pfad (_konten_mit_kennung) darf das Bankkonto finden
    assert _konten_mit_kennung(db, "5A9C45AF-755E-3DCA-B063-BAE6B8B32CE3") == [giro.id]


def test_zuordnung_wird_am_konto_hinterlegt(db_mit_vorlagen):
    db = db_mit_vorlagen
    ohne = Konto(name="Neues Giro", anbieter="Bank")
    db.add(ohne)
    db.commit()
    raw = _xlsx_bauen([
        KOPFZEILE,
        [46357, "DE40690514102115072114", "Tagesgeld", -1.5, 10, "EUR", "A", "", "x", "R1"],
        [46357, "f171f908-9bdd", "C24 Smartkonto", -2.5, 20, "EUR", "B", "", "y", "R2"],
    ])
    vorschau = _vorschau_fuer_bytes(raw, None, None, db)
    for tx in vorschau.transaktionen:
        tx.konto_id = ohne.id

    importieren(ImportiereRequest(
        template_id="multi-konto-export",
        dateiname="export.xlsx",
        transaktionen=vorschau.transaktionen,
        zuordnungen_speichern=[
            {"quell_konto": "DE40690514102115072114", "konto_id": ohne.id},
            {"quell_konto": "f171f908-9bdd", "konto_id": ohne.id},
        ],
    ), db)

    db.refresh(ohne)
    assert ohne.iban == "DE40690514102115072114"
    assert ohne.kennung == "f171f908-9bdd"
    zweite = {g.quell_konto: g for g in _vorschau_fuer_bytes(raw, None, None, db).konten}
    assert zweite["DE40690514102115072114"].erkannt_ueber == "iban"
    assert zweite["f171f908-9bdd"].erkannt_ueber == "kennung"


def test_mehrere_kennungen_komma_getrennt(db_mit_vorlagen):
    db = db_mit_vorlagen
    paypal = Konto(
        name="PayPal",
        anbieter="PayPal",
        kontoart="zahlungsdienstleister",
        kennung="ich@example.com, 3ea87ccf-9b5f",
    )
    db.add(paypal)
    db.commit()
    raw = _xlsx_bauen([
        KOPFZEILE,
        [46357, "ich@example.com", "PayPal", -1.5, 10, "EUR", "A", "", "x", "R1"],
        [46357, "3ea87ccf-9b5f", "PayPal", -2.5, 20, "EUR", "B", "", "y", "R2"],
        [46357, "f171f908-9bdd", "Unbekannt", -3.5, 30, "EUR", "C", "", "z", "R3"],
    ])

    gruppen = {g.quell_konto: g for g in _vorschau_fuer_bytes(raw, None, None, db).konten}

    assert gruppen["ich@example.com"].erkannt_ueber == "kennung"
    assert gruppen["3ea87ccf-9b5f"].erkannt_ueber == "kennung"
    assert gruppen["f171f908-9bdd"].konto_id is None

    vorschau = _vorschau_fuer_bytes(raw, None, None, db)
    for tx in vorschau.transaktionen:
        tx.konto_id = paypal.id
    importieren(ImportiereRequest(
        template_id="multi-konto-export",
        dateiname="export.xlsx",
        transaktionen=vorschau.transaktionen,
        zuordnungen_speichern=[{"quell_konto": "f171f908-9bdd", "konto_id": paypal.id}],
    ), db)

    db.refresh(paypal)
    assert paypal.kennung == "ich@example.com, 3ea87ccf-9b5f, f171f908-9bdd"


def test_vorhandene_iban_wird_nicht_ueberschrieben(db_mit_vorlagen):
    db = db_mit_vorlagen
    konto = Konto(name="Giro", anbieter="Bank", iban="DE02120300000000202051")
    db.add(konto)
    db.commit()
    raw = _xlsx_bauen([
        KOPFZEILE,
        [46357, "DE40690514102115072114", "Tagesgeld", -1.5, 10, "EUR", "A", "", "x", "R1"],
        [46357, "andere-id", "Sonstiges", -2.5, 20, "EUR", "B", "", "y", "R2"],
    ])
    vorschau = _vorschau_fuer_bytes(raw, None, None, db)
    for tx in vorschau.transaktionen:
        tx.konto_id = konto.id

    ergebnis = importieren(ImportiereRequest(
        template_id="multi-konto-export",
        dateiname="export.xlsx",
        transaktionen=vorschau.transaktionen,
        zuordnungen_speichern=[{"quell_konto": "DE40690514102115072114", "konto_id": konto.id}],
    ), db)

    db.refresh(konto)
    assert konto.iban == "DE02120300000000202051"
    assert ergebnis.nicht_gespeichert == ["DE40690514102115072114"]


def test_import_legt_je_konto_einen_import_an(db_mit_vorlagen):
    db = db_mit_vorlagen
    db.add_all([
        Konto(name="Girokonto (Commerzbank)", anbieter="Commerzbank"),
        Konto(name="Girokonto (Sparkasse)", anbieter="Sparkasse"),
    ])
    db.commit()

    vorschau = _vorschau_fuer_bytes(_multi_konto_xlsx(), None, None, db)
    ergebnis = importieren(ImportiereRequest(
        konto_id=None,
        template_id="multi-konto-export",
        dateiname="export.xlsx",
        transaktionen=vorschau.transaktionen,
    ), db)

    assert ergebnis.erfolg == 2
    assert len(ergebnis.konten) == 2
    assert db.query(BankImport).count() == 2
    for gruppe in ergebnis.konten:
        assert db.query(BankTransaktion).filter(BankTransaktion.konto_id == gruppe.konto_id).count() == 1


def test_ein_herkunftskonto_wird_wie_kopf_iban_erkannt(db_mit_vorlagen):
    """Nur ein Herkunftskonto in der Datei: keine Gruppen, das Konto wird trotzdem über
    IBAN bzw. E-Mail-Kennung erkannt (vorher: „Kein Konto in der CSV erkannt“)."""
    db = db_mit_vorlagen
    giro = Konto(name="Hausbank", anbieter="Sparkasse", iban="DE89500105175592776384")
    paypal = Konto(name="PayPal", anbieter="PayPal", kontoart="zahlungsdienstleister", kennung="ich@example.com")
    db.add_all([giro, paypal])
    db.commit()

    def vorschau(quelle, name="X"):
        return _vorschau_fuer_bytes(_xlsx_bauen([
            KOPFZEILE,
            [46357, quelle, name, -1.5, 10, "EUR", "A", "", "x", "R1"],
            [46358, quelle, name, 2.5, 12.5, "EUR", "B", "", "y", "R2"],
        ]), None, None, db)

    v = vorschau("DE89 5001 0517 5592 7763 84")
    assert v.konten == [] and v.erkanntes_konto_id == giro.id and v.konto_iban

    v = vorschau("ich@example.com")
    assert v.erkanntes_konto_id == paypal.id and v.erkannte_email == "ich@example.com"

    v = vorschau("DE02120300000000202051")               # IBAN ohne Konto → Hinweis mit Anlegen
    assert v.erkanntes_konto_id is None and v.konto_iban == "DE02120300000000202051"

    v = vorschau("konto-1", name="Hausbank")             # nur Name: bewusst keine Zuordnung
    assert v.erkanntes_konto_id is None and v.konto_iban is None
