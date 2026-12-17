"""Kontokorrent-Übersicht: Debitor-/Kreditornummer und Altersgliederung der offenen Rechnungen
(Debitoren-/Kreditorenliste, Forderungsspiegel)."""
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.kontokorrent import altersklasse, kontokorrent_uebersicht
from database.connection import Base
from database.models import Kunde, Lieferant, Rechnung, Unternehmen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="Test GmbH", strasse="Teststr.", hausnummer="1", plz="12345", ort="Testort"))
    session.commit()
    yield session
    session.close()


def _rechnung(db, *, typ="ausgang", kunde=None, lieferant=None, brutto="119.00", bezahlt="0",
              faellig_vor=0, status="offen", nr="R-1", **kw) -> Rechnung:
    heute = date.today()
    r = Rechnung(
        typ=typ, rechnungsnummer=nr, datum=heute - timedelta(days=faellig_vor + 14),
        faellig_am=heute - timedelta(days=faellig_vor),
        kunde_id=kunde.id if kunde else None, lieferant_id=lieferant.id if lieferant else None,
        netto_gesamt=Decimal(brutto), ust_gesamt=Decimal("0"), brutto_gesamt=Decimal(brutto),
        bezahlt_betrag=Decimal(bezahlt), zahlungsstatus=status, ist_entwurf=False,
        dokument_typ="Rechnung", **kw,
    )
    db.add(r)
    db.flush()
    return r


def test_altersklassen_grenzen():
    heute = date(2026, 12, 4)
    assert altersklasse(heute, heute) == "nicht_faellig"
    assert altersklasse(heute + timedelta(days=5), heute) == "nicht_faellig"
    assert altersklasse(heute - timedelta(days=1), heute) == "tage_1_30"
    assert altersklasse(heute - timedelta(days=30), heute) == "tage_1_30"
    assert altersklasse(heute - timedelta(days=31), heute) == "tage_31_60"
    assert altersklasse(heute - timedelta(days=60), heute) == "tage_31_60"
    assert altersklasse(heute - timedelta(days=61), heute) == "tage_61_90"
    assert altersklasse(heute - timedelta(days=90), heute) == "tage_61_90"
    assert altersklasse(heute - timedelta(days=91), heute) == "ueber_90"


def test_uebersicht_nummer_und_altersgliederung(db):
    k = Kunde(firmenname="Bau GmbH", debitor_nr="10023")
    l = Lieferant(firmenname="Holz AG", kreditor_nr="70005")
    db.add_all([k, l])
    db.flush()
    _rechnung(db, kunde=k, brutto="100.00", faellig_vor=-5, nr="R-1")          # nicht fällig
    _rechnung(db, kunde=k, brutto="200.00", bezahlt="50.00", status="teilweise",
              faellig_vor=10, nr="R-2")                                        # 150 in 1–30
    _rechnung(db, kunde=k, brutto="300.00", faellig_vor=120, nr="R-3")         # über 90
    _rechnung(db, kunde=k, brutto="999.00", faellig_vor=40, nr="R-4", storniert=True)
    _rechnung(db, kunde=k, brutto="888.00", faellig_vor=40, nr="R-5", status="bezahlt", bezahlt="888.00")
    _rechnung(db, typ="eingang", lieferant=l, brutto="80.00", faellig_vor=45, nr="ER-1")
    db.commit()

    ergebnis = {(p.partner_typ, p.partner_id): p for p in kontokorrent_uebersicht(db)}
    pk = ergebnis[("kunde", k.id)]
    assert pk.nummer == "10023"
    assert pk.alter.nicht_faellig == 100.0
    assert pk.alter.tage_1_30 == 150.0
    assert pk.alter.tage_31_60 == 0.0
    assert pk.alter.ueber_90 == 300.0

    pl = ergebnis[("lieferant", l.id)]
    assert pl.nummer == "70005"
    assert pl.alter.tage_31_60 == 80.0
