"""
PR #639 (macer-projects): Buchungsvorlagen mit Intervall „wöchentlich“ – Buchen und
„Erledigt“ rücken das nächste Datum um 7 Tage vor, auch über Monats- und Jahresgrenzen.
"""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.buchungsvorlagen import (
    BuchenRequest, BuchungsvorlageCreate, _vorruecken, buche_vorlage, erstelle_vorlage, vorlage_erledigt,
)
from database.connection import Base
from database.models import Buchungsvorlage, Journaleintrag


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _anlegen(db, **kw):
    daten = dict(bezeichnung="Reinigung", betrag=Decimal("50"), naechstes_datum=date(2026, 12, 28),
                 art="Ausgabe", modus="direkt", intervall="woechentlich")
    daten.update(kw)
    return erstelle_vorlage(BuchungsvorlageCreate(**daten), db)


def test_vorruecken_sieben_tage():
    assert _vorruecken(date(2026, 12, 3), "woechentlich") == date(2026, 12, 10)
    assert _vorruecken(date(2026, 12, 28), "woechentlich") == date(2027, 1, 4)
    assert _vorruecken(date(2028, 2, 25), "woechentlich") == date(2028, 3, 3)


def test_buchen_rueckt_eine_woche_vor(db):
    v = _anlegen(db)
    buche_vorlage(v.id, data=BuchenRequest(), db=db)
    e = db.query(Journaleintrag).filter(Journaleintrag.buchungsvorlage_id == v.id).one()
    assert e.datum == date(2026, 12, 28)
    db.expire_all()
    assert db.get(Buchungsvorlage, v.id).naechstes_datum == date(2027, 1, 4)


def test_erledigt_im_beleg_modus(db):
    v = _anlegen(db, modus="beleg", naechstes_datum=date(2026, 12, 3))
    assert vorlage_erledigt(v.id, db=db).naechstes_datum == date(2026, 12, 10)


def test_unbekanntes_intervall_abgelehnt(db):
    with pytest.raises(HTTPException) as fehler:
        _anlegen(db, intervall="stuendlich")
    assert fehler.value.status_code == 422
