"""
Gutschrift aus einer Rechnung mit Rabatt oder Brutto-Eingabe: Die Gutschrift übernahm weder
Rechnungs- noch Positionsrabatt noch die Eingabeart und rechnete netto × Menge nach. Sie war
dadurch höher als die Rechnung und ließ sich nicht finalisieren („überschreitet den zulässigen
Betrag“). Jetzt spiegelt sie die Summen der Rechnung und übernimmt Rabatte und Eingabeart.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.rechnungen import _neu_berechnen, create_gutschrift, create_rechnung, finalisiere_rechnung
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate
from database.connection import Base
from database.models import Kunde, Rechnung, Unternehmen
from utils.pdf_rechnung_base import _fmt_abzug


def _gutschrift(kopf: dict, pos_rabatt=None, modus="netto"):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add(Unternehmen(firmenname="T", strasse="S", hausnummer="1", plz="12345", ort="O", ist_kleinunternehmer=False))
    k = Kunde(firmenname="K")
    db.add(k)
    db.commit()
    pos = dict(beschreibung="A", menge=Decimal("3"), netto=Decimal("33.33"), ust_satz=Decimal("19"))
    if pos_rabatt:
        pos["rabatt_prozent"] = Decimal(pos_rabatt)
    r = create_rechnung(RechnungCreate(typ="ausgang", datum=date(2026, 12, 1), kunde_id=k.id, eingabemodus=modus,
                                       positionen=[RechnungspositionCreate(**pos)], **kopf), db)
    finalisiere_rechnung(r.id, db)
    gs = create_gutschrift(r.id, db)
    return db, db.get(Rechnung, r.id), db.get(Rechnung, gs.id)


def _summen(r):
    return (r.netto_gesamt, r.ust_gesamt, r.brutto_gesamt)


@pytest.mark.parametrize("kopf,pos_rabatt,modus", [
    ({}, None, "netto"),
    ({"rabatt_prozent": Decimal("10")}, None, "netto"),
    ({"rabatt_betrag": Decimal("20")}, None, "netto"),
    ({"rabatt_betrag": Decimal("20")}, None, "brutto"),
    ({}, "10", "netto"),
    ({}, None, "brutto"),
])
def test_gutschrift_spiegelt_rechnung(kopf, pos_rabatt, modus):
    db, original, gutschrift = _gutschrift(kopf, pos_rabatt, modus)
    gespiegelt = tuple(-w for w in _summen(original))
    assert _summen(gutschrift) == gespiegelt

    # eine spätere Neuberechnung (Speichern im Formular) ergibt dieselben Beträge
    _neu_berechnen(gutschrift, db)
    assert _summen(gutschrift) == gespiegelt
    db.rollback()

    finalisiere_rechnung(gutschrift.id, db)
    db.refresh(gutschrift)
    assert _summen(gutschrift) == gespiegelt


def test_euro_rabatt_bleibt_positiv():
    _, original, gutschrift = _gutschrift({"rabatt_betrag": Decimal("20")})
    assert gutschrift.rabatt_betrag == original.rabatt_betrag == Decimal("20")


def test_abzugszeile_im_pdf():
    assert _fmt_abzug(Decimal("9.99")) == "- 9,99 €"
    assert _fmt_abzug(Decimal("-9.99")) == "+ 9,99 €"
    assert _fmt_abzug(Decimal("1.11"), "−") == "− 1,11 €"
