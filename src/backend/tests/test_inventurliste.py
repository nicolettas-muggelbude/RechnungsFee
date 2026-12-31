"""
Inventurliste (§240 HGB, schlanke Variante): Bestandsliste zum Stichtag für Artikel mit
aktiver Lagerführung. Prüft die zentrale Filterlogik (nur lager_aktiv+aktiv, konsistent zu
api/artikel.py::get_lagerwarnung) und die Wertberechnung (Bestand × EK-Preis).
"""
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.inventurliste import _inventur_zeilen
from database.connection import Base
from database.models import Artikel, Unternehmen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    session.add(Unternehmen(firmenname="Test GmbH", strasse="Teststr.", hausnummer="1", plz="12345", ort="Testort"))
    session.commit()
    yield session
    session.close()


def _artikel(db, **kwargs) -> Artikel:
    defaults = dict(
        artikelnummer="ART-0001", typ="artikel", bezeichnung="Testartikel",
        einheit="Stück", vk_brutto=Decimal("11.90"), vk_netto=Decimal("10.00"),
        lager_aktiv=True, aktiv=True, bestand_aktuell=Decimal("5"),
    )
    defaults.update(kwargs)
    a = Artikel(**defaults)
    db.add(a)
    db.commit()
    return a


def test_nur_lagerartikel_erscheinen(db):
    _artikel(db, artikelnummer="ART-0001", ek_netto=Decimal("4.00"), bestand_aktuell=Decimal("5"))
    _artikel(db, artikelnummer="ART-0002", lager_aktiv=False, bezeichnung="Dienstleistung ohne Lager")
    _artikel(db, artikelnummer="ART-0003", aktiv=False, bezeichnung="Archivierter Lagerartikel")

    zeilen = _inventur_zeilen(db)

    assert len(zeilen) == 1
    assert zeilen[0].artikelnummer == "ART-0001"


def test_wert_ist_bestand_mal_ek(db):
    _artikel(db, ek_netto=Decimal("4.50"), bestand_aktuell=Decimal("3"))

    zeilen = _inventur_zeilen(db)

    assert zeilen[0].wert == "13.50"


def test_ohne_ek_preis_ist_wert_none(db):
    _artikel(db, ek_netto=None, bestand_aktuell=Decimal("3"))

    zeilen = _inventur_zeilen(db)

    assert zeilen[0].ek_netto is None
    assert zeilen[0].wert is None


def test_csv_mit_gesamtwert_und_deutscher_menge(db):
    from datetime import date
    from api.inventurliste import inventurliste_export
    _artikel(db, artikelnummer="ART-1", ek_netto=Decimal("4.50"), bestand_aktuell=Decimal("12.000"))
    _artikel(db, artikelnummer="ART-2", ek_netto=Decimal("2"), bestand_aktuell=Decimal("1.500"), einheit="m")
    zeilen = inventurliste_export(stichtag=date(2026, 12, 31), format="csv", db=db).body.decode("utf-8-sig").splitlines()
    assert zeilen[1:] == ["ART-1;Testartikel;12;Stück;4,50;54,00", "ART-2;Testartikel;1,5;m;2,00;3,00", "Gesamtwert;;;;;57,00"]


def test_pdf_kuerzt_lange_bezeichnung_nicht(db):
    from datetime import date
    import pymupdf
    from api.inventurliste import inventurliste_export
    lang = "Netzwerkkabel Cat 6a doppelt geschirmt halogenfrei 25 Meter grau ENDE"
    for i in range(80):
        _artikel(db, artikelnummer=f"4006381333{i:03d}-LANG", ek_netto=Decimal("1234.50"), bestand_aktuell=Decimal("3"), bezeichnung=lang)
    pdf = inventurliste_export(stichtag=date(2026, 12, 31), format="pdf", db=db).body
    text = " ".join(s.get_text() for s in pymupdf.open(stream=pdf, filetype="pdf"))
    assert text.count("ENDE") == 80 and "296.280,00 €" in text


def test_minusbestand_zaehlt_mit_wert_0(db):
    from api.inventurliste import _gesamtwert
    _artikel(db, artikelnummer="ART-1", ek_netto=Decimal("10"), bestand_aktuell=Decimal("-7"), minusbestand_erlaubt=True)
    _artikel(db, artikelnummer="ART-2", ek_netto=Decimal("4"), bestand_aktuell=Decimal("5"))
    zeilen = _inventur_zeilen(db)
    assert [(Decimal(z.bestand), z.wert) for z in zeilen] == [(Decimal("-7"), "0.00"), (Decimal("5"), "20.00")]
    assert _gesamtwert(zeilen) == Decimal("20.00")
