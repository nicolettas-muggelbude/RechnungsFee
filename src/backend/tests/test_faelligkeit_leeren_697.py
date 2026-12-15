"""
Issue #697 (Holger): Die Fälligkeit eines Entwurfs ließ sich im Formular leeren, kam beim Speichern
aber wieder. Das Formular ließ das leere Feld weg und das Backend übernahm nur gesetzte Werte.
Jetzt schickt das Formular null, und ein ausdrücklich gesendetes null leert die Fälligkeit.
Ein fehlendes Feld lässt sie unverändert.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.rechnungen import create_rechnung, update_rechnung
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate, RechnungUpdate
from database.connection import Base
from database.models import Rechnung, Unternehmen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="Testfirma GmbH", strasse="Weg", hausnummer="1",
                            plz="12345", ort="Ort", steuernummer="12/345/67890"))
    session.commit()
    yield session
    session.close()


def _entwurf(db) -> int:
    r = create_rechnung(RechnungCreate(
        typ="ausgang", dokument_typ="Rechnung", datum=date(2026, 12, 1), faellig_am=date(2026, 12, 15),
        ist_entwurf=True, partner_freitext="Kunde",
        positionen=[RechnungspositionCreate(beschreibung="Pos", menge=Decimal("1"), netto=Decimal("10"),
                                            ust_satz=Decimal("19"))]), db)
    return r.id


def test_geleerte_faelligkeit_bleibt_leer(db):
    rid = _entwurf(db)
    update_rechnung(rid, RechnungUpdate(faellig_am=None), db)
    assert db.get(Rechnung, rid).faellig_am is None


def test_fehlendes_feld_laesst_faelligkeit_stehen(db):
    rid = _entwurf(db)
    update_rechnung(rid, RechnungUpdate(partner_freitext="Kunde 2"), db)
    assert db.get(Rechnung, rid).faellig_am == date(2026, 12, 15)


def test_neue_faelligkeit_wird_gesetzt(db):
    rid = _entwurf(db)
    update_rechnung(rid, RechnungUpdate(faellig_am=date(2027, 1, 10)), db)
    assert db.get(Rechnung, rid).faellig_am == date(2027, 1, 10)
