"""
Bank-Import: Rückzahlung auf eine negative Schlussrechnung (ROADMAP v0.7.0 / Issue #419).

Übersteigen die verrechneten Abschläge die Leistung, hat die Schlussrechnung einen negativen
Betrag - der Kunde bekommt Geld zurück. Die abgehende Überweisung muss die Schlussrechnung als
Kandidaten finden und wie eine Kundengutschrift buchen (negierte Einnahme). Eine eingehende
Zahlung darf sie nicht finden.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.bank_import import _buche_pfad_a, _offene_rechnungen_fuer_tx
from database.connection import Base
from database.models import (
    BankImport, BankTemplate, BankTransaktion, Kategorie, Konto, Rechnung, Rechnungsposition, Unternehmen,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="Test GmbH", strasse="Teststr.", hausnummer="1", plz="12345", ort="Testort"))
    session.add(Kategorie(
        name="Betriebseinnahmen", kontenart="Erlös", konto_skr03="8400", konto_skr04="4400",
        vorsteuer_prozent=0, ust_satz_standard=19,
    ))
    konto = Konto(name="Testkonto", anbieter="Testbank")
    session.add(konto)
    session.add(BankTemplate(id="t", name="Test", bank="Testbank", format="Standard", column_mapping="{}"))
    session.flush()
    imp = BankImport(konto_id=konto.id, template_id="t", dateiname="test.csv")
    session.add(imp)
    session.commit()
    session.konto_id = konto.id
    session.import_id = imp.id
    yield session
    session.close()


def _tx(db, betrag: str) -> BankTransaktion:
    tx = BankTransaktion(konto_id=db.konto_id, import_id=db.import_id, datum=date(2026, 3, 5), betrag=Decimal(betrag))
    db.add(tx)
    db.commit()
    db.refresh(tx)
    return tx


def _schlussrechnung_negativ(db) -> Rechnung:
    """Leistung 1.000 € netto, Abschläge 1.200 € netto - Schlussrechnung -238,00 € brutto."""
    r = Rechnung(
        typ="ausgang", dokument_typ="Rechnung", rechnungsnummer="RE-2026-9", datum=date(2026, 3, 1),
        brutto_gesamt=Decimal("-238.00"), netto_gesamt=Decimal("-200.00"), ust_gesamt=Decimal("-38.00"),
        ist_entwurf=False, zahlungsstatus="offen", bezahlt_betrag=Decimal("0.00"),
    )
    db.add(r)
    db.flush()
    db.add(Rechnungsposition(
        rechnung_id=r.id, position_nr=1, beschreibung="Leistung", menge=Decimal("1"), einheit="Stk.",
        netto=Decimal("1000.00"), ust_satz=Decimal("19"), ust_betrag=Decimal("190.00"), brutto=Decimal("1190.00"),
    ))
    db.add(Rechnungsposition(
        rechnung_id=r.id, position_nr=2, beschreibung="Abzgl. Abschlagsrechnung", menge=Decimal("1"), einheit="Stk.",
        netto=Decimal("-1200.00"), ust_satz=Decimal("19"), ust_betrag=Decimal("-228.00"), brutto=Decimal("-1428.00"),
    ))
    db.commit()
    db.refresh(r)
    return r


def test_abgehende_tx_findet_negative_schlussrechnung(db):
    r = _schlussrechnung_negativ(db)
    assert r.id in {k.id for k in _offene_rechnungen_fuer_tx(db, _tx(db, "-238.00"))}


def test_eingehende_tx_findet_negative_schlussrechnung_nicht(db):
    r = _schlussrechnung_negativ(db)
    assert r.id not in {k.id for k in _offene_rechnungen_fuer_tx(db, _tx(db, "238.00"))}


def test_rueckzahlung_bucht_negative_einnahme(db):
    r = _schlussrechnung_negativ(db)
    eintrag, forderung = _buche_pfad_a(db, _tx(db, "-238.00"), r)
    db.commit()
    db.refresh(eintrag)
    db.refresh(r)

    assert eintrag.art == "Einnahme"
    assert eintrag.brutto_betrag == Decimal("-238.00")
    assert eintrag.netto_betrag == Decimal("-200.00")
    assert eintrag.ust_betrag == Decimal("-38.00")
    assert eintrag.kategorie_id is not None
    assert forderung is None
    assert r.zahlungsstatus == "bezahlt"
