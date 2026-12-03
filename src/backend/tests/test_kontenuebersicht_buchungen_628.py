"""Issue #628 (Markus): Kontenübersicht liefert je Kategorie die Einzelbuchungen zum Aufklappen
(wie die Aufschlüsselung der EÜR) - ohne stornierte Paare, chronologisch, mit Rechnungsbezug."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.kontenuebersicht import berechne_kontenuebersicht
from database.connection import Base
from database.models import Journaleintrag, Kategorie, Rechnung, Unternehmen

D = Decimal


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="T", strasse="S", hausnummer="1", plz="12345", ort="O", kontenrahmen="SKR03"))
    s.add(Kategorie(name="Gewährte Skonti", kontenart="Erlös", konto_skr03="8736", konto_skr04="4736"))
    s.commit()
    yield s
    s.close()


def _buchung(db, belegnr, datum, betrag, **extra) -> Journaleintrag:
    e = Journaleintrag(
        datum=datum, belegnr=belegnr, beschreibung=extra.pop("beschreibung", f"Skonto {belegnr}"),
        kategorie_id=db.query(Kategorie).one().id, zahlungsart="Bank", art="Einnahme",
        netto_betrag=betrag, ust_satz=D("0"), ust_betrag=D("0"), brutto_betrag=betrag, **extra,
    )
    db.add(e)
    db.commit()
    return e


def test_buchungen_je_kategorie(db):
    r = Rechnung(typ="ausgang", rechnungsnummer="RE-260001", datum=date(2026, 3, 1),
                 brutto_gesamt=D("100"), netto_gesamt=D("100"), ust_gesamt=D("0"), ist_entwurf=False)
    db.add(r)
    db.commit()
    _buchung(db, "B-2", date(2026, 5, 2), D("-3.00"))
    _buchung(db, "B-1", date(2026, 3, 5), D("-2.00"), rechnung_id=r.id)
    original = _buchung(db, "B-3", date(2026, 6, 1), D("-9.00"))
    _buchung(db, "B-4", date(2026, 6, 2), D("-9.00"), beschreibung="STORNO B-3: Skonto", gruppe_id=original.id)

    zeile = berechne_kontenuebersicht(date(2026, 1, 1), date(2026, 12, 31), db).zeilen[0]

    assert [b.belegnr for b in zeile.buchungen] == ["B-1", "B-2"]
    assert zeile.buchungen[0].rechnungsnummer == "RE-260001"
    assert sum(D(b.betrag) for b in zeile.buchungen) == D(zeile.summe)
    assert zeile.anzahl == len(zeile.buchungen)
