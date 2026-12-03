"""
Multi-Konto-Datei mit einem Privatkonto.

Ein als privat gekennzeichnetes Konto wird über IBAN/Kennung erkannt, aber nicht als Importziel
gesetzt: die Gruppe kommt mit privat=True zurück, der Import-Dialog stellt sie automatisch auf
„Privat – nicht übernehmen". Die Zeilen bekommen kein konto_id.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.bank_import import TransaktionVorschau, _konten_gruppen, _konten_mit_kennung
from database.connection import Base
from database.models import Konto


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _konto(db, name: str, kontotyp: str, **kw) -> Konto:
    konto = Konto(name=name, anbieter="Bank", kontoart="bank", kontotyp=kontotyp, **kw)
    db.add(konto)
    db.commit()
    return konto


def _tx(hash_wert: str, quelle: str, name: str) -> TransaktionVorschau:
    return TransaktionVorschau(
        datum=date(2026, 1, 2),
        betrag=Decimal("-12.34"),
        dedupe_hash=hash_wert,
        quell_konto=quelle,
        quell_konto_name=name,
    )


def test_privatkonto_gruppe_wird_als_privat_markiert_und_nicht_zugeordnet(db):
    geschaeft = _konto(db, "Geschaeftskonto", "geschaeftlich", iban="DE89370400440532013000")
    privat = _konto(db, "Privatgiro", "privat", iban="DE02120300000000202051")
    txs = [
        _tx("g1", "DE89370400440532013000", "Giro"),
        _tx("p1", "DE02120300000000202051", "Tagesgeld"),
    ]

    gruppen = {g.quell_konto: g for g in _konten_gruppen(db, txs)}

    g_geschaeft = gruppen["DE89370400440532013000"]
    assert g_geschaeft.konto_id == geschaeft.id
    assert g_geschaeft.privat is False

    g_privat = gruppen["DE02120300000000202051"]
    assert g_privat.privat is True
    assert g_privat.konto_name == privat.name
    assert g_privat.erkannt_ueber == "iban"

    zeilen = {t.dedupe_hash: t.konto_id for t in txs}
    assert zeilen == {"g1": geschaeft.id, "p1": None}


def test_privatkonto_wird_ueber_kennung_erkannt(db):
    _konto(db, "Geschaeftskonto", "geschaeftlich", iban="DE89370400440532013000")
    _konto(db, "Privat PayPal", "privat", kennung="tim@example.org, f171f908")
    txs = [
        _tx("g1", "DE89370400440532013000", "Giro"),
        _tx("p1", "f171f908", "C24 Smartkonto"),
    ]

    g_privat = next(g for g in _konten_gruppen(db, txs) if g.quell_konto == "f171f908")

    assert g_privat.privat is True
    assert g_privat.erkannt_ueber == "kennung"


def test_privatkonto_bleibt_bei_einzeldatei_per_email_nicht_waehlbar(db):
    _konto(db, "Privat PayPal", "privat", kennung="tim@example.org")

    assert _konten_mit_kennung(db, "tim@example.org") == []
