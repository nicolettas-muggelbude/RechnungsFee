"""Migration 240 (Issue #647-Nebenfund): Artikelpreise passend zum Kleinunternehmer-Status ableiten.
Ein Wechsel des Status rechnete bisher nicht nach (bei § 19 ist vk_netto = vk_brutto)."""
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.artikel import preise_angleichen
from api.schemas import UnternehmenUpdate
from api.unternehmen import update_unternehmen
from database.connection import Base
from database.models import Artikel, Unternehmen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Laden", strasse="Weg", hausnummer="1", plz="12345", ort="Ort"))
    s.commit()
    yield s
    s.close()


def _artikel(db, nr, brutto, netto, eingabe="brutto", diff=False):
    a = Artikel(artikelnummer=nr, typ="artikel", bezeichnung=nr, einheit="Stück", steuersatz=Decimal("19"),
                vk_brutto=Decimal(brutto), vk_netto=Decimal(netto), vk_eingabe=eingabe, differenzbesteuerung=diff,
                aktiv=True)
    db.add(a)
    db.commit()
    return a


def _preise(db, a):
    db.expire_all()
    a = db.get(Artikel, a.id)
    return Decimal(a.vk_brutto).quantize(Decimal("0.0001")), Decimal(a.vk_netto).quantize(Decimal("0.0001"))


def test_unpassender_nettopreis_wird_neu_abgeleitet(db):
    falsch = _artikel(db, "A1", "20", "20")                  # Altbestand aus § 19-Zeit
    cent = _artikel(db, "A2", "3.50", "2.94")                # CSV-Import, Netto auf den Cent
    netto = _artikel(db, "A3", "3.4986", "2.94", "netto")    # eingegebener Nettopreis bleibt
    diff = _artikel(db, "A4", "50", "50", diff=True)         # § 25a: Netto = Brutto
    assert preise_angleichen(db, False) == 2
    db.commit()
    assert _preise(db, falsch) == (Decimal("20.0000"), Decimal("16.8067"))
    assert _preise(db, cent) == (Decimal("3.5000"), Decimal("2.9412"))
    assert _preise(db, netto) == (Decimal("3.4986"), Decimal("2.9400"))
    assert _preise(db, diff) == (Decimal("50.0000"), Decimal("50.0000"))
    assert preise_angleichen(db, False) == 0                 # zweiter Lauf ändert nichts


def test_wechsel_des_kleinunternehmer_status_rechnet_nach(db):
    a = _artikel(db, "A1", "11.90", "10.0000")
    update_unternehmen(UnternehmenUpdate(ist_kleinunternehmer=True), db=db)
    assert _preise(db, a) == (Decimal("11.9000"), Decimal("11.9000"))
    update_unternehmen(UnternehmenUpdate(ist_kleinunternehmer=False), db=db)
    assert _preise(db, a) == (Decimal("11.9000"), Decimal("10.0000"))


def test_speichern_ohne_statuswechsel_laesst_preise(db):
    a = _artikel(db, "A1", "20", "20")
    update_unternehmen(UnternehmenUpdate(firmenname="Laden 2"), db=db)
    assert _preise(db, a) == (Decimal("20.0000"), Decimal("20.0000"))


def test_rohe_connection(db):
    a = _artikel(db, "A1", "20", "20")
    with db.get_bind().connect() as conn:
        assert preise_angleichen(conn, False) == 1
        conn.commit()
    assert _preise(db, a)[1] == Decimal("16.8067")
