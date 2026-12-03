"""
Wiederkehrende Rechnungen: Intervalle „Täglich", „Wöchentlich" und „Alle 4 Wochen".

Dieselben Intervalle gibt es bereits bei den Buchungsvorlagen; hier wird sichergestellt,
dass Vorlagen für Ausgangsrechnungen sie genauso vorrücken und nachholen.
"""
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.wiederkehrend import INTERVALLE, _naechstes_datum, entwurf_jetzt
from database.connection import Base
from database.models import Rechnung, Rechnungsposition, Rechnungsvorlage, Unternehmen


@pytest.mark.parametrize("intervall,erwartet", [
    ("taeglich", date(2026, 12, 29)),
    ("woechentlich", date(2027, 1, 4)),
    ("alle4wochen", date(2027, 1, 25)),
    ("monatlich", date(2027, 1, 28)),
    ("quartalsweise", date(2027, 3, 28)),
    ("jaehrlich", date(2027, 12, 28)),
])
def test_naechstes_datum_je_intervall(intervall, erwartet):
    assert _naechstes_datum(date(2026, 12, 28), intervall) == erwartet


def test_alle_intervalle_sind_bekannt():
    assert INTERVALLE == {"taeglich", "woechentlich", "alle4wochen", "monatlich",
                          "quartalsweise", "jaehrlich"}


def test_alle4wochen_bleibt_bei_monatswechsel_bei_28_tagen():
    assert _naechstes_datum(date(2027, 1, 31), "alle4wochen") == date(2027, 2, 28)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="Test GmbH", strasse="Teststr.", hausnummer="1",
                            plz="12345", ort="Testort"))
    session.commit()
    yield session
    session.close()


def _vorlage(db, naechstes_datum: date, intervall: str) -> Rechnungsvorlage:
    v = Rechnungsvorlage(
        bezeichnung="Wartung", intervall=intervall, naechstes_datum=naechstes_datum,
        positionen_json='[{"beschreibung": "Wartung", "menge": "1", "netto": "100.00", "ust_satz": "19"}]',
    )
    db.add(v)
    db.commit()
    db.refresh(v)
    return v


def test_alle4wochen_entwurf_rueckt_um_28_tage_vor(db):
    v = _vorlage(db, date(2026, 12, 28), "alle4wochen")

    entwurf_jetzt(v.id, db)

    db.expire_all()
    gespeichert = db.get(Rechnungsvorlage, v.id)
    assert gespeichert.naechstes_datum == date(2027, 1, 25)
    assert db.query(Rechnung).filter(Rechnung.vorlage_id == v.id).count() == 1


def test_taeglich_holt_verpasste_tage_in_einer_rechnung_nach(db):
    """Drei fällige Tage (vorgestern, gestern, heute) landen in einer Sammelrechnung,
    danach steht das nächste Datum auf morgen."""
    heute = date.today()
    v = _vorlage(db, heute - timedelta(days=2), "taeglich")

    entwurf_jetzt(v.id, db)

    db.expire_all()
    gespeichert = db.get(Rechnungsvorlage, v.id)
    assert gespeichert.naechstes_datum == heute + timedelta(days=1)
    rechnung = db.query(Rechnung).filter(Rechnung.vorlage_id == v.id).one()
    positionen = db.query(Rechnungsposition).filter(
        Rechnungsposition.rechnung_id == rechnung.id).all()
    assert len(positionen) == 3
    assert any("Periode" in p.beschreibung for p in positionen)
