"""
Issue #617: Buchungsvorlagen übernehmen beim direkten Buchen die Aufteilungs-Voreinstellung der
Kategorie (z. B. 30 % Bewirtung nicht abziehbar), wie das Buchungsformular - ohne eigenes Feld.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.buchungsvorlagen import BuchenRequest, BuchungsvorlageCreate, buche_vorlage, erstelle_vorlage
from database.connection import Base
from database.models import Journaleintrag, Kategorie, Unternehmen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="Test GmbH", strasse="Str", hausnummer="1", plz="12345", ort="Ort"))
    ziel = Kategorie(name="Bewirtungskosten (nicht abzugsfähig)", kontenart="Aufwand",
                     konto_skr03="4654", konto_skr04="6644", vorsteuer_prozent=100, ust_satz_standard=19)
    session.add(ziel)
    session.flush()
    session.add(Kategorie(name="Bewirtungskosten", kontenart="Aufwand", konto_skr03="4650", konto_skr04="6640",
                          vorsteuer_prozent=100, ust_satz_standard=19,
                          aufteilung_prozent=Decimal("30"), aufteilung_kategorie_id=ziel.id))
    session.add(Kategorie(name="Miete", kontenart="Aufwand", konto_skr03="4210", konto_skr04="6310",
                          vorsteuer_prozent=100, ust_satz_standard=19))
    session.commit()
    yield session
    session.close()


def _buchen(db, kategorie_name: str) -> list[Journaleintrag]:
    kat = db.query(Kategorie).filter(Kategorie.name == kategorie_name).one()
    v = erstelle_vorlage(BuchungsvorlageCreate(
        bezeichnung="Monatliches Geschäftsessen", betrag=Decimal("119"), ust_satz=Decimal("19"),
        naechstes_datum=date(2026, 11, 1), art="Ausgabe", modus="direkt", kategorie_id=kat.id,
    ), db)
    buche_vorlage(v.id, data=BuchenRequest(), db=db)
    return db.query(Journaleintrag).order_by(Journaleintrag.id).all()


def test_voreinstellung_der_kategorie_wird_aufgeteilt(db):
    haupt, teil = _buchen(db, "Bewirtungskosten")
    ziel = db.query(Kategorie).filter(Kategorie.name == "Bewirtungskosten (nicht abzugsfähig)").one()
    assert haupt.brutto_betrag == Decimal("83.30")
    assert teil.brutto_betrag == Decimal("35.70")
    assert teil.kategorie_id == ziel.id
    assert teil.privatanteil_zu_id == haupt.id
    assert haupt.buchungsvorlage_id is not None
    assert haupt.netto_betrag + teil.netto_betrag == Decimal("100.00")


def test_ohne_voreinstellung_eine_buchung(db):
    eintraege = _buchen(db, "Miete")
    assert len(eintraege) == 1
    assert eintraege[0].brutto_betrag == Decimal("119.00")
