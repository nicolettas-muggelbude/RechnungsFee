"""
Lagerführung je Artikel setzt die Unternehmens-Lagerführung voraus.

Ohne diese Sperre ließe sich über die API ein bestandsführender Artikel anlegen, obwohl die
Lagerführung aus ist – der Wareneingang würde buchen, ohne dass Inventurliste oder
Lager-Dashboard verfügbar wären.
"""
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.artikel import create_artikel, update_artikel
from api.schemas_artikel import ArtikelCreate, ArtikelUpdate
from database.connection import Base
from database.models import Artikel, Unternehmen, UstSatz


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(UstSatz(satz=Decimal("19"), bezeichnung="Regelsteuersatz"))
    session.commit()
    yield session
    session.close()


def _unternehmen(db, lagerfuehrung: bool) -> Unternehmen:
    unt = Unternehmen(firmenname="T", strasse="S", hausnummer="1", plz="12345", ort="O",
                      lagerführung_aktiv=lagerfuehrung)
    db.add(unt)
    db.commit()
    return unt


def _artikel_create(**kwargs) -> ArtikelCreate:
    daten = dict(typ="artikel", bezeichnung="Schraube", einheit="Stück",
                 steuersatz=Decimal("19"), vk_brutto=Decimal("1.19"))
    daten.update(kwargs)
    return ArtikelCreate(**daten)


def test_artikel_mit_lager_ohne_lagerfuehrung_409(db):
    _unternehmen(db, lagerfuehrung=False)
    with pytest.raises(HTTPException) as fehler:
        create_artikel(_artikel_create(lager_aktiv=True), db)
    assert fehler.value.status_code == 409


def test_artikel_ohne_lager_bleibt_erlaubt(db):
    _unternehmen(db, lagerfuehrung=False)
    artikel = create_artikel(_artikel_create(lager_aktiv=False), db)
    assert artikel.lager_aktiv is False


def test_artikel_mit_lager_bei_aktiver_lagerfuehrung(db):
    _unternehmen(db, lagerfuehrung=True)
    artikel = create_artikel(_artikel_create(lager_aktiv=True), db)
    assert artikel.lager_aktiv is True


def test_update_schaltet_lager_ohne_lagerfuehrung_nicht_ein(db):
    _unternehmen(db, lagerfuehrung=False)
    artikel = create_artikel(_artikel_create(lager_aktiv=False), db)
    with pytest.raises(HTTPException) as fehler:
        update_artikel(artikel.id, ArtikelUpdate(lager_aktiv=True), db)
    assert fehler.value.status_code == 409


def test_update_ohne_lager_bleibt_erlaubt(db):
    _unternehmen(db, lagerfuehrung=False)
    artikel = create_artikel(_artikel_create(lager_aktiv=False), db)
    geaendert = update_artikel(artikel.id, ArtikelUpdate(bezeichnung="Mutter"), db)
    assert geaendert.bezeichnung == "Mutter"


def test_bestehender_lagerartikel_bleibt_aenderbar(db):
    """Ein bereits bestandsführender Artikel darf weiter bearbeitet werden, auch wenn die
    Lagerführung im Unternehmen später ausgeschaltet wurde."""
    _unternehmen(db, lagerfuehrung=True)
    artikel = create_artikel(_artikel_create(lager_aktiv=True), db)
    db.query(Unternehmen).one().lagerführung_aktiv = False
    db.commit()

    geaendert = update_artikel(artikel.id, ArtikelUpdate(bezeichnung="Mutter"), db)
    assert geaendert.bezeichnung == "Mutter"
    assert geaendert.lager_aktiv is True
