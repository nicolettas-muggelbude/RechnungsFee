"""
Issue #667 (hschroeder24): Der Rechnungstitel stand im Fenster des Umschlags. Nach DIN 5008
Form B reicht das Anschriftfeld bis 90 mm, der Text beginnt frühestens bei 98,46 mm.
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
from utils.pdf_rechnung_base import TEXT_START_Y

MM = 72 / 25.4
UNT = {"firmenname": "Firma", "strasse": "Weg", "hausnummer": "1", "plz": "12345", "ort": "Ort"}


def _oberkante_mm(pdf_bytes: bytes, text: str) -> float:
    seite = pymupdf.open(stream=pdf_bytes, filetype="pdf")[0]
    (treffer, *_) = seite.search_for(text)
    return treffer.y0 / MM


@pytest.fixture
def rechnung():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(**UNT))
    k = Kunde(firmenname="Max Mustermann", strasse="Winkelgasse", hausnummer="77", plz="12345", ort="Ort")
    s.add(k)
    s.commit()
    r = create_rechnung(RechnungCreate(
        typ="ausgang", datum=date(2026, 12, 1), ist_entwurf=False, kunde_id=k.id,
        positionen=[RechnungspositionCreate(beschreibung="x", menge=Decimal("1"), netto=Decimal("10"),
                                            ust_satz=Decimal("19"))]), s)
    yield s.get(Rechnung, r.id)
    s.close()


@pytest.mark.parametrize("modul", ["utils.pdf_rechnung", "utils.pdf_rechnung_vorlage1"])
def test_rechnungstitel_unter_dem_anschriftfeld(rechnung, modul):
    import importlib
    gen = importlib.import_module(modul)
    erzeuge = getattr(gen, "generate_rechnung_pdf", None) or getattr(gen, "generate_rechnung_pdf_vorlage1")
    pdf = erzeuge(rechnung, UNT)
    assert _oberkante_mm(pdf, f"Rechnung {rechnung.rechnungsnummer}") >= TEXT_START_Y - 0.5


def test_mahnung_text_unter_dem_anschriftfeld():
    class _Kunde:
        firmenname = "Kunde GmbH"; vorname = nachname = z_hd = None
        strasse = "Weg"; hausnummer = "1"; plz = "12345"; ort = "Ort"; land = "DE"

    pdf = erstelle_mahnung_pdf(
        unternehmen=UNT, kunde=_Kunde(), mahnnummer="MA-1", bezeichnung="Zahlungserinnerung",
        datum="2026-12-01", mahntext="Text", positionen=[], offener_betrag_gesamt=0,
        mahngebuehr=0, verzugszinsen=0,
    )
    assert _oberkante_mm(pdf, "Zahlungserinnerung") >= TEXT_START_Y - 0.5
