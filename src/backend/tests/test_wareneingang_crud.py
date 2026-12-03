"""
Wareneingang – CRUD des Eingangslieferscheins (Phase 2).

Kopf und Sollpositionen anlegen, ändern, löschen – solange nichts angekommen ist. Sobald eine
Anlieferung existiert, sind Positionen und Löschen gesperrt (409), damit die Istmengen nicht
auf verschwundene Sollpositionen zeigen.
"""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.schemas_wareneingang import (
    AnlieferungCreate, AnlieferungPositionCreate, WareneingangLieferscheinCreate,
    WareneingangLieferscheinUpdate, WareneingangPositionCreate,
)
from api.wareneingang import (
    create_lieferschein, delete_lieferschein, erfasse_anlieferung, get_lieferschein,
    list_lieferscheine, offene_positionen, update_lieferschein,
)
from database.connection import Base
from database.models import Artikel, Lieferant, Nummernkreis, Unternehmen

HEUTE = date.today()


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="T", strasse="S", hausnummer="1", plz="12345", ort="O",
                            wareneingang_aktiv=True, lagerführung_aktiv=True))
    session.add(Nummernkreis(bezeichnung="Wareneingänge", typ="wareneingang", format="WE-YY####",
                             naechste_nr=1, reset_jaehrlich=True, aktiv=True))
    session.add(Lieferant(firmenname="Schrauben Groß", lieferantennummer="LI-0001"))
    session.add(Artikel(artikelnummer="ART-1", bezeichnung="Schraube M6", typ="artikel", einheit="Stk.",
                        vk_netto=Decimal("1"), vk_brutto=Decimal("1.19"), steuersatz=Decimal("19"),
                        lager_aktiv=True, bestand_aktuell=Decimal("0")))
    session.commit()
    yield session
    session.close()


def _lieferant_id(db) -> int:
    return db.query(Lieferant).one().id


def _artikel_id(db) -> int:
    return db.query(Artikel).one().id


def _daten(db, nummer="LS-77", menge="10", positionen=None) -> WareneingangLieferscheinCreate:
    return WareneingangLieferscheinCreate(
        lieferscheinnummer=nummer,
        lieferant_id=_lieferant_id(db),
        datum=HEUTE,
        positionen=positionen or [
            WareneingangPositionCreate(artikel_id=_artikel_id(db), beschreibung="Schraube M6",
                                       menge_soll=Decimal(menge)),
        ],
    )


def test_anlegen_vergibt_eigene_nummer_und_status_offen(db):
    antwort = create_lieferschein(_daten(db), db)
    assert antwort.eigene_nummer == "WE-260001"
    assert antwort.status == "offen"
    assert antwort.ueberliefert is False
    assert antwort.positionen[0].position_nr == 1
    assert antwort.positionen[0].geliefert == Decimal("0")
    assert antwort.positionen[0].offen == Decimal("10")
    assert antwort.offene_positionen == 1
    assert antwort.offene_menge == Decimal("10")


def test_positionen_werden_fortlaufend_nummeriert(db):
    positionen = [
        WareneingangPositionCreate(beschreibung="A", menge_soll=Decimal("1")),
        WareneingangPositionCreate(beschreibung="B", menge_soll=Decimal("2")),
        WareneingangPositionCreate(beschreibung="C", menge_soll=Decimal("3")),
    ]
    antwort = create_lieferschein(_daten(db, positionen=positionen), db)
    assert [p.position_nr for p in antwort.positionen] == [1, 2, 3]


def test_unbekannter_lieferant_404(db):
    daten = _daten(db)
    daten.lieferant_id = 999
    with pytest.raises(HTTPException) as fehler:
        create_lieferschein(daten, db)
    assert fehler.value.status_code == 404


def test_unbekannter_artikel_404(db):
    positionen = [WareneingangPositionCreate(artikel_id=999, beschreibung="X", menge_soll=Decimal("1"))]
    with pytest.raises(HTTPException) as fehler:
        create_lieferschein(_daten(db, positionen=positionen), db)
    assert fehler.value.status_code == 404


def test_aendern_ohne_anlieferung(db):
    antwort = create_lieferschein(_daten(db), db)
    geaendert = update_lieferschein(antwort.id, WareneingangLieferscheinUpdate(
        lieferscheinnummer="LS-88",
        lieferant_id=_lieferant_id(db),
        datum=HEUTE,
        notizen="korrigiert",
        positionen=[WareneingangPositionCreate(beschreibung="Schraube M8", menge_soll=Decimal("4"))],
    ), db)
    assert geaendert.lieferscheinnummer == "LS-88"
    assert geaendert.notizen == "korrigiert"
    assert len(geaendert.positionen) == 1
    assert geaendert.positionen[0].menge_soll == Decimal("4")
    assert geaendert.offene_menge == Decimal("4")


def test_loeschen_ohne_anlieferung(db):
    antwort = create_lieferschein(_daten(db), db)
    delete_lieferschein(antwort.id, db)
    assert list_lieferscheine(db=db) == []


def test_aendern_nach_anlieferung_409(db):
    antwort = create_lieferschein(_daten(db), db)
    erfasse_anlieferung(antwort.id, AnlieferungCreate(
        ankunftsdatum=HEUTE,
        positionen=[AnlieferungPositionCreate(
            wareneingang_position_id=antwort.positionen[0].id, menge=Decimal("4"))],
    ), db)
    with pytest.raises(HTTPException) as fehler:
        update_lieferschein(antwort.id, WareneingangLieferscheinUpdate(
            lieferscheinnummer="LS-99", lieferant_id=_lieferant_id(db), datum=HEUTE,
            positionen=[WareneingangPositionCreate(beschreibung="X", menge_soll=Decimal("1"))],
        ), db)
    assert fehler.value.status_code == 409


def test_loeschen_nach_anlieferung_409(db):
    antwort = create_lieferschein(_daten(db), db)
    erfasse_anlieferung(antwort.id, AnlieferungCreate(
        ankunftsdatum=HEUTE,
        positionen=[AnlieferungPositionCreate(
            wareneingang_position_id=antwort.positionen[0].id, menge=Decimal("4"))],
    ), db)
    with pytest.raises(HTTPException) as fehler:
        delete_lieferschein(antwort.id, db)
    assert fehler.value.status_code == 409


def test_unbekannter_lieferschein_404(db):
    with pytest.raises(HTTPException) as fehler:
        get_lieferschein(999, db)
    assert fehler.value.status_code == 404


def test_liste_filtert_nach_status(db):
    erst = create_lieferschein(_daten(db, nummer="LS-1"), db)
    create_lieferschein(_daten(db, nummer="LS-2"), db)
    erfasse_anlieferung(erst.id, AnlieferungCreate(
        ankunftsdatum=HEUTE,
        positionen=[AnlieferungPositionCreate(
            wareneingang_position_id=erst.positionen[0].id, menge=Decimal("10"))],
    ), db)
    assert len(list_lieferscheine(db=db)) == 2
    assert [ls.lieferscheinnummer for ls in list_lieferscheine(status="offen", db=db)] == ["LS-2"]
    assert [ls.lieferscheinnummer for ls in list_lieferscheine(status="vollstaendig", db=db)] == ["LS-1"]


def test_liste_sucht_nach_lieferant(db):
    create_lieferschein(_daten(db), db)
    assert len(list_lieferscheine(q="Schrauben", db=db)) == 1
    assert list_lieferscheine(q="Kabel", db=db) == []


def test_offene_positionen(db):
    antwort = create_lieferschein(_daten(db), db)
    offen = offene_positionen(db=db)
    assert len(offen) == 1
    assert offen[0].offen == Decimal("10")
    assert offen[0].lieferant_name == "Schrauben Groß"

    erfasse_anlieferung(antwort.id, AnlieferungCreate(
        ankunftsdatum=HEUTE,
        positionen=[AnlieferungPositionCreate(
            wareneingang_position_id=antwort.positionen[0].id, menge=Decimal("10"))],
    ), db)
    assert offene_positionen(db=db) == []
