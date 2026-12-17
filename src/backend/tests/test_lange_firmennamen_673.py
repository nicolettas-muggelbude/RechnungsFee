"""
Issue #673 (PatrickWolf): Mit einem langen Firmennamen (41 Zeichen) lief die Absenderzeile über
dem Anschriftfeld in die Rechnungsnummer und der fette Name in der Fußzeile in die mittlere
Spalte; oben rechts ragte er über den Rand. Jetzt wird die Schrift verkleinert und notfalls
umgebrochen (Fußzeile, Kopf) bzw. gekürzt (einzeilige Absenderzeile).
"""
from datetime import date
from decimal import Decimal

import pymupdf
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.rechnungen import create_rechnung
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate
from database.connection import Base
from database.models import Kunde, Rechnung, Unternehmen
from utils.pdf_mahnung import erstelle_mahnung_pdf
from utils.pdf_rechnung import generate_rechnung_pdf
from utils.pdf_rechnung_vorlage1 import generate_rechnung_pdf_vorlage1

MM = 72 / 25.4
LANG = dict(
    firmenname="Wolf Elektrotechnik und Gebäudeautomation", vorname="Patrick", nachname="Wolf",
    strasse="Industriestraße", hausnummer="123a", plz="12345", ort="Musterstadt an der Ems",
    telefon="+49 1234 567890", email="info@wolf-elektrotechnik.de", webseite="www.wolf-elektrotechnik.de",
    ust_idnr="DE123456789", iban="DE02 1203 0000 0000 2020 51", bic="BYLADEM1001",
    bank_name="Sparkasse Musterstadt",
)
KURZ = dict(LANG, firmenname="Wolf GmbH", ort="Ems")


@pytest.fixture
def rechnung():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(**LANG))
    k = Kunde(firmenname="Kunde", strasse="W", hausnummer="7", plz="12345", ort="Ort")
    s.add(k)
    s.commit()
    r = create_rechnung(RechnungCreate(
        typ="ausgang", datum=date(2026, 12, 1), ist_entwurf=False, kunde_id=k.id,
        positionen=[RechnungspositionCreate(beschreibung="Pos", menge=Decimal("1"), netto=Decimal("10"),
                                            ust_satz=Decimal("19"))]), s)
    yield s.get(Rechnung, r.id)
    s.close()


def _spans(pdf: bytes):
    seite = pymupdf.open(stream=pdf, filetype="pdf")[0]
    return seite, [sp for b in seite.get_text("dict")["blocks"] for l in b.get("lines", [])
                   for sp in l["spans"] if sp["text"].strip()]


def _pruefe_layout(pdf: bytes):
    seite, spans = _spans(pdf)
    for i, a in enumerate(spans):
        for b in spans[i + 1:]:
            schnitt = pymupdf.Rect(a["bbox"]) & pymupdf.Rect(b["bbox"])
            assert schnitt.is_empty or schnitt.get_area() <= 1, f"Überlappung: {a['text']!r} / {b['text']!r}"
    rechts = seite.rect.width - 15 * MM
    # nur Absenderblock oben und Fußzeile (die Betragsspalte der Tabelle reicht bewusst bis an den Rand)
    for sp in (s for s in spans if s["bbox"][1] < 45 * MM or s["bbox"][1] > seite.rect.height - 30 * MM):
        assert sp["bbox"][2] <= rechts + 0.5, f"über den rechten Rand: {sp['text']!r}"


@pytest.mark.parametrize("erzeuge", [generate_rechnung_pdf, generate_rechnung_pdf_vorlage1])
def test_langer_firmenname_ohne_ueberlappung(rechnung, erzeuge):
    _pruefe_layout(erzeuge(rechnung, LANG))


def test_mahnung_langer_firmenname_ohne_ueberlappung():
    class _Kunde:
        firmenname = "Kunde GmbH"; vorname = nachname = z_hd = None
        strasse = "Weg"; hausnummer = "1"; plz = "12345"; ort = "Ort"; land = "DE"

    pdf = erstelle_mahnung_pdf(
        unternehmen=LANG, kunde=_Kunde(), mahnnummer="MA-1", bezeichnung="Zahlungserinnerung",
        datum="2026-12-01", mahntext="Text", positionen=[], offener_betrag_gesamt=0, mahngebuehr=0,
        verzugszinsen=0,
    )
    _pruefe_layout(pdf)


def test_kurzer_name_unveraendert(rechnung):
    _, spans = _spans(generate_rechnung_pdf(rechnung, KURZ))
    groessen = {sp["text"]: round(sp["size"], 2) for sp in spans}
    assert groessen["Wolf GmbH"] in (10.0, 7.5)
    assert groessen["Wolf GmbH  ·  Industriestraße 123a  ·  12345 Ems"] == 6.5
