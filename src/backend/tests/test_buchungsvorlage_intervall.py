"""
Buchungsvorlagen: Intervalle „Täglich", „Alle 4 Wochen" und „Wöchentlich".
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.buchungsvorlagen import (
    INTERVALLE, BuchungsvorlageCreate, _vorruecken, buche_vorlage, erstelle_vorlage,
)
from database.connection import Base
from database.models import Buchungsvorlage, Journaleintrag


@pytest.mark.parametrize("intervall,erwartet", [
    ("taeglich", date(2026, 12, 29)),
    ("alle4wochen", date(2027, 1, 25)),
    ("woechentlich", date(2027, 1, 4)),
    ("monatlich", date(2027, 1, 28)),
    ("quartalsweise", date(2027, 3, 28)),
    ("jaehrlich", date(2027, 12, 28)),
])
def test_vorruecken_je_intervall(intervall, erwartet):
    assert _vorruecken(date(2026, 12, 28), intervall) == erwartet


def test_alle_intervalle_sind_bekannt():
    assert INTERVALLE == {"taeglich", "alle4wochen", "woechentlich", "monatlich",
                          "quartalsweise", "jaehrlich"}


def test_alle4wochen_bleibt_bei_monatswechsel_bei_28_tagen():
    assert _vorruecken(date(2027, 1, 31), "alle4wochen") == date(2027, 2, 28)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def test_alle4wochen_buchen_rueckt_um_28_tage_vor(db):
    v = erstelle_vorlage(BuchungsvorlageCreate(
        bezeichnung="Wartung", betrag=Decimal("50"), naechstes_datum=date(2026, 12, 28),
        intervall="alle4wochen"), db)
    buche_vorlage(v.id, db=db)
    db.expire_all()
    gespeichert = db.get(Buchungsvorlage, v.id)
    assert gespeichert.naechstes_datum == date(2027, 1, 25)
    assert db.query(Journaleintrag).filter(Journaleintrag.buchungsvorlage_id == v.id).count() == 1
