"""
Wareneingang – Positionen aus einer Eingangsrechnung übernehmen.

Die Rechnung liefert die Sollmengen; der Lieferschein entsteht daraus, die Ankünfte werden
danach wie gewohnt einzeln vermerkt.
"""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.wareneingang import eingangsrechnungen, rechnung_positionen
from database.connection import Base
from database.models import Artikel, Lieferant, Rechnung, Rechnungsposition, Unternehmen

HEUTE = date.today()


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="T", strasse="S", hausnummer="1", plz="12345", ort="O"))
    session.add(Lieferant(firmenname="Schrauben Groß"))
    session.add(Artikel(artikelnummer="ART-1", bezeichnung="Schraube M6", typ="artikel", einheit="Stk.",
                        vk_netto=Decimal("1"), vk_brutto=Decimal("1.19"), steuersatz=Decimal("19"),
                        lager_aktiv=True, bestand_aktuell=Decimal("0")))
    session.commit()
    yield session
    session.close()


def _rechnung(db, nummer="ER-1", typ="eingang", lieferant_id=None, positionen=None,
              storniert=False, entwurf=False) -> Rechnung:
    r = Rechnung(
        typ=typ, rechnungsnummer=nummer, datum=HEUTE, lieferant_id=lieferant_id,
        netto_gesamt=Decimal("100"), ust_gesamt=Decimal("19"), brutto_gesamt=Decimal("119"),
        storniert=storniert, ist_entwurf=entwurf,
    )
    db.add(r)
    db.flush()
    for nr, (beschreibung, menge, einheit, artikel_id) in enumerate(
        positionen or [("Schraube M6", Decimal("10"), "Stk.", 1)], start=1
    ):
        db.add(Rechnungsposition(
            rechnung_id=r.id, position_nr=nr, artikel_id=artikel_id, beschreibung=beschreibung,
            menge=menge, einheit=einheit, netto=Decimal("1"), brutto=Decimal("1.19"),
            ust_satz=Decimal("19"), ust_betrag=Decimal("0.19"),
        ))
    db.commit()
    return r


def test_liste_zeigt_eingangsrechnungen(db):
    _rechnung(db, "ER-1")
    _rechnung(db, "ER-2")
    _rechnung(db, "AR-1", typ="ausgang")
    liste = eingangsrechnungen(db=db)
    assert [r.rechnungsnummer for r in liste] == ["ER-2", "ER-1"]
    assert liste[0].positionen_anzahl == 1


def test_liste_blendet_storno_und_entwurf_aus(db):
    _rechnung(db, "ER-1")
    _rechnung(db, "ER-2", storniert=True)
    _rechnung(db, "ER-3", entwurf=True)
    assert [r.rechnungsnummer for r in eingangsrechnungen(db=db)] == ["ER-1"]


def test_liste_filtert_nach_lieferant(db):
    lieferant_id = db.query(Lieferant).one().id
    _rechnung(db, "ER-1", lieferant_id=lieferant_id)
    _rechnung(db, "ER-2")
    assert [r.rechnungsnummer for r in eingangsrechnungen(lieferant_id=lieferant_id, db=db)] == ["ER-1"]
    # ohne Filter bleibt die Rechnung ohne Lieferant wählbar
    assert len(eingangsrechnungen(db=db)) == 2


def test_liste_sucht_nach_nummer_und_lieferant(db):
    lieferant_id = db.query(Lieferant).one().id
    _rechnung(db, "ER-1", lieferant_id=lieferant_id)
    _rechnung(db, "ER-2")
    assert [r.rechnungsnummer for r in eingangsrechnungen(q="ER-1", db=db)] == ["ER-1"]
    assert [r.rechnungsnummer for r in eingangsrechnungen(q="Schrauben", db=db)] == ["ER-1"]


def test_positionen_werden_uebernommen(db):
    r = _rechnung(db, positionen=[
        ("Schraube M6", Decimal("10"), "Stk.", 1),
        ("Mutter M6", Decimal("2.5"), "kg", None),
    ])
    positionen = rechnung_positionen(r.id, db)
    assert [(p.beschreibung, p.menge, p.einheit) for p in positionen] == [
        ("Schraube M6", Decimal("10.000"), "Stk."),
        ("Mutter M6", Decimal("2.500"), "kg"),
    ]
    assert positionen[0].artikel_id == 1
    assert positionen[0].artikelnummer == "ART-1"
    assert positionen[1].artikel_id is None


def test_positionen_in_positionsreihenfolge(db):
    r = _rechnung(db, positionen=[
        ("Erste", Decimal("1"), "Stk.", None),
        ("Zweite", Decimal("2"), "Stk.", None),
    ])
    assert [p.beschreibung for p in rechnung_positionen(r.id, db)] == ["Erste", "Zweite"]


def test_ausgangsrechnung_abgelehnt(db):
    r = _rechnung(db, typ="ausgang")
    with pytest.raises(HTTPException) as fehler:
        rechnung_positionen(r.id, db)
    assert fehler.value.status_code == 422


def test_unbekannte_rechnung_404(db):
    with pytest.raises(HTTPException) as fehler:
        rechnung_positionen(999, db)
    assert fehler.value.status_code == 404
