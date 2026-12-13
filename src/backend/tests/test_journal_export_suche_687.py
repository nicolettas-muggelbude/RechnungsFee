"""Issue #687 (st3phan76): Die Suche im Journal galt nur für die Liste, nicht für den PDF-/CSV-Export.
Der Export filtert jetzt mit denselben Regeln, nennt den Suchbegriff in der Filterzeile und die CSV
bekommt den Zeitraum als eigene Zeile."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.journal import journal_export
from database.connection import Base
from database.models import Journaleintrag, Unternehmen
from utils.journal_suche import betrag_passt, suchbetrag

D = Decimal


@pytest.mark.parametrize("eingabe, erwartet", [
    ("119", (11900, False)), ("119,50", (11950, True)), ("1.190,50", (119050, True)),
    ("-49,90 €", (4990, True)), ("119.50", (11950, True)), ("1.190", (119000, False)), ("RE-26", None),
])
def test_suchbetrag_wie_frontend(eingabe, erwartet):
    assert suchbetrag(eingabe) == erwartet


def test_betrag_passt():
    assert betrag_passt("119", D("119.99")) and betrag_passt("119", D("-119.00"))
    assert betrag_passt("119,50", D("119.50")) and not betrag_passt("119,50", D("119.51"))


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Test", strasse="Weg", hausnummer="1", plz="12345", ort="Ort"))
    for nr, text, betrag in [("J-1", "Miete Ferienhaus", "500"), ("J-2", "Zahlung RE-260042", "107"),
                             ("J-3", "Büromaterial", "23.80")]:
        s.add(Journaleintrag(datum=date(2026, 12, 1), belegnr=nr, beschreibung=text, zahlungsart="Bank",
                             art="Einnahme", netto_betrag=D(betrag), ust_satz=0, ust_betrag=0,
                             brutto_betrag=D(betrag)))
    s.commit()
    yield s
    s.close()


def _csv(db, **kw) -> str:
    return journal_export(format="csv", db=db, **{"monat": "2026-12", "datum_von": None, "datum_bis": None,
                                                  "kategorie_id": None, "art": None, "zahlungsart_typ": None,
                                                  "suche": None, **kw}).body.decode("utf-8-sig")


def test_export_mit_textsuche(db):
    inhalt = _csv(db, suche="re-260042")
    assert "J-2" in inhalt and "J-1" not in inhalt and "J-3" not in inhalt
    assert "Suche: „re-260042“" in inhalt


def test_export_mit_betragssuche(db):
    inhalt = _csv(db, suche="23,80")
    assert "J-3" in inhalt and "J-1" not in inhalt


def test_export_ohne_suche_vollstaendig_mit_zeitraum(db):
    inhalt = _csv(db)
    assert all(nr in inhalt for nr in ("J-1", "J-2", "J-3"))
    assert inhalt.splitlines()[0] == "Zeitraum:;Dezember 2026"


def test_pdf_mit_suche(db):
    resp = journal_export(monat="2026-12", datum_von=None, datum_bis=None, kategorie_id=None, art=None,
                          zahlungsart_typ=None, suche="Miete", format="pdf", db=db)
    assert resp.body.startswith(b"%PDF")
