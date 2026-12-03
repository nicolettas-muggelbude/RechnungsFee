"""Geleerte Felder (Artikelcode, Hersteller, Lieferanten-Artikelnr., EK) bleiben beim Ändern nicht stehen.

Das Formular schickte leere Felder als undefined, das Backend übernimmt beim Ändern nur
mitgeschickte Felder. Jetzt kommt null an und muss den alten Wert löschen.
"""
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.artikel import update_artikel
from api.schemas_artikel import ArtikelUpdate
from database.connection import Base
from database.models import Artikel


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _artikel(db):
    a = Artikel(artikelnummer="ART-0001", typ="fremdleistung", bezeichnung="Montage", einheit="Stück",
                artikelcode="M-100", hersteller="Firma X", lieferanten_artikelnr="L-7",
                ek_netto=Decimal("10.00"), ek_brutto=Decimal("11.90"),
                vk_brutto=Decimal("50"), vk_netto=Decimal("42.0168"), steuersatz=Decimal("19"), aktiv=True)
    db.add(a)
    db.commit()
    return a


def test_null_leert_felder(db):
    a = _artikel(db)
    update_artikel(a.id, ArtikelUpdate(artikelcode=None, hersteller=None, lieferanten_artikelnr=None,
                                       ek_netto=None), db=db)
    db.refresh(a)
    assert a.artikelcode is None
    assert a.hersteller is None
    assert a.lieferanten_artikelnr is None
    assert a.ek_netto is None and a.ek_brutto is None


def test_nicht_mitgeschickt_bleibt(db):
    a = _artikel(db)
    update_artikel(a.id, ArtikelUpdate(bezeichnung="Montage neu"), db=db)
    db.refresh(a)
    assert a.artikelcode == "M-100"
    assert a.hersteller == "Firma X"
