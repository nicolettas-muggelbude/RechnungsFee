"""
Manueller Lagerabzug mit Kommentar (Artikelverwaltung).

Bewusst ohne Charge, Qualität oder Seriennummer: ein Abzug ist Menge plus Begründung, landet
als Lagerbewegung und ist damit nachvollziehbar.
"""
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.artikel import manueller_abzug
from api.schemas_artikel import AbzugCreate
from database.connection import Base
from database.models import Artikel, Lagerbewegung, Unternehmen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="T", strasse="S", hausnummer="1", plz="12345", ort="O"))
    session.add(Artikel(
        artikelnummer="ART-1", bezeichnung="Schraube M6", typ="artikel", einheit="Stk.",
        vk_netto=Decimal("1"), vk_brutto=Decimal("1.19"), steuersatz=Decimal("19"),
        lager_aktiv=True, bestand_aktuell=Decimal("10"), minusbestand_erlaubt=False,
    ))
    session.commit()
    yield session
    session.close()


def _artikel(db) -> Artikel:
    a = db.query(Artikel).one()
    db.refresh(a)
    return a


def test_abzug_verringert_bestand_und_protokolliert_kommentar(db):
    antwort = manueller_abzug(1, AbzugCreate(menge=Decimal("3"), kommentar="Bruch beim Umlagern"), db)
    assert antwort.bestand_aktuell == Decimal("7")
    bewegung = db.query(Lagerbewegung).one()
    assert bewegung.art == "abzug_manuell"
    assert bewegung.menge == Decimal("-3")
    assert bewegung.kommentar == "Bruch beim Umlagern"
    assert bewegung.rechnung_id is None
    assert bewegung.wareneingang_anlieferung_position_id is None


def test_abzug_ohne_kommentar_abgelehnt():
    with pytest.raises(ValueError):
        AbzugCreate(menge=Decimal("1"), kommentar="   ")


def test_abzug_menge_muss_positiv_sein():
    with pytest.raises(ValueError):
        AbzugCreate(menge=Decimal("0"), kommentar="Test")


def test_abzug_ueber_bestand_409(db):
    with pytest.raises(HTTPException) as fehler:
        manueller_abzug(1, AbzugCreate(menge=Decimal("11"), kommentar="Test"), db)
    assert fehler.value.status_code == 409
    assert _artikel(db).bestand_aktuell == Decimal("10")
    assert db.query(Lagerbewegung).count() == 0


def test_abzug_bei_minusbestand_erlaubt(db):
    artikel = _artikel(db)
    artikel.minusbestand_erlaubt = True
    db.commit()
    antwort = manueller_abzug(1, AbzugCreate(menge=Decimal("12"), kommentar="Inventurdifferenz"), db)
    assert antwort.bestand_aktuell == Decimal("-2")


def test_abzug_ohne_lagerfuehrung_409(db):
    artikel = _artikel(db)
    artikel.lager_aktiv = False
    db.commit()
    with pytest.raises(HTTPException) as fehler:
        manueller_abzug(1, AbzugCreate(menge=Decimal("1"), kommentar="Test"), db)
    assert fehler.value.status_code == 409


def test_abzug_unbekannter_artikel_404(db):
    with pytest.raises(HTTPException) as fehler:
        manueller_abzug(999, AbzugCreate(menge=Decimal("1"), kommentar="Test"), db)
    assert fehler.value.status_code == 404


def test_mehrere_abzuege_summieren_sich(db):
    manueller_abzug(1, AbzugCreate(menge=Decimal("2"), kommentar="Schwund"), db)
    manueller_abzug(1, AbzugCreate(menge=Decimal("3"), kommentar="Eigenverbrauch"), db)
    assert _artikel(db).bestand_aktuell == Decimal("5")
    assert [b.kommentar for b in db.query(Lagerbewegung).order_by(Lagerbewegung.id)] == [
        "Schwund", "Eigenverbrauch",
    ]
