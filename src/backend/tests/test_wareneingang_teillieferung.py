"""
Wareneingang – Teillieferungen, Überlieferung, Storno, Charge/Qualität (Phase 3).

Kern der Anforderung: die Ware kommt in mehreren Teilmengen an, jede Ankunft wird sofort
vermerkt, der offene Rest bleibt sichtbar und der Lagerbestand wächst mit jeder Anlieferung.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.schemas_wareneingang import (
    AnlieferungCreate, AnlieferungPositionCreate, StornoCreate,
    WareneingangLieferscheinCreate, WareneingangLieferscheinUpdate, WareneingangPositionCreate,
)
from api.wareneingang import (
    create_lieferschein, delete_lieferschein, erfasse_anlieferung, get_lieferschein,
    storniere_anlieferung, update_lieferschein,
)
from database.connection import Base
from database.models import (
    Artikel, Lagerbewegung, Lieferant, Nummernkreis, Unternehmen, WareneingangLieferschein,
)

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
    session.add(Lieferant(firmenname="Schrauben Groß"))
    session.add(Artikel(artikelnummer="ART-1", bezeichnung="Schraube M6", typ="artikel", einheit="Stk.",
                        vk_netto=Decimal("1"), vk_brutto=Decimal("1.19"), steuersatz=Decimal("19"),
                        lager_aktiv=True, bestand_aktuell=Decimal("0")))
    session.commit()
    yield session
    session.close()


def _artikel(db) -> Artikel:
    a = db.query(Artikel).one()
    db.refresh(a)
    return a


def _lieferschein(db, menge="10"):
    return create_lieferschein(WareneingangLieferscheinCreate(
        lieferscheinnummer="LS-77",
        lieferant_id=db.query(Lieferant).one().id,
        datum=HEUTE,
        positionen=[WareneingangPositionCreate(
            artikel_id=_artikel(db).id, beschreibung="Schraube M6", menge_soll=Decimal(menge))],
    ), db)


def _ankunft(db, lieferschein, menge, **kwargs):
    notiz = kwargs.pop("notiz", None)
    return erfasse_anlieferung(lieferschein.id, AnlieferungCreate(
        ankunftsdatum=kwargs.pop("ankunftsdatum", HEUTE),
        notiz=notiz,
        positionen=[AnlieferungPositionCreate(
            wareneingang_position_id=lieferschein.positionen[0].id,
            menge=Decimal(menge), **kwargs)],
    ), db)


def test_teillieferung_4_3_3(db):
    ls = _lieferschein(db, "10")

    ls = _ankunft(db, ls, "4")
    assert ls.status == "teilgeliefert"
    assert ls.positionen[0].geliefert == Decimal("4")
    assert ls.positionen[0].offen == Decimal("6")
    assert ls.offene_menge == Decimal("6")
    assert _artikel(db).bestand_aktuell == Decimal("4")

    ls = _ankunft(db, ls, "3")
    assert ls.status == "teilgeliefert"
    assert ls.positionen[0].offen == Decimal("3")
    assert _artikel(db).bestand_aktuell == Decimal("7")

    ls = _ankunft(db, ls, "3")
    assert ls.status == "vollstaendig"
    assert ls.positionen[0].offen == Decimal("0")
    assert ls.offene_positionen == 0
    assert _artikel(db).bestand_aktuell == Decimal("10")
    assert len(ls.anlieferungen) == 3


def test_ueberlieferung_wird_vermerkt(db):
    ls = _lieferschein(db, "10")
    ls = _ankunft(db, ls, "12")
    assert ls.status == "vollstaendig"
    assert ls.ueberliefert is True
    assert ls.positionen[0].offen == Decimal("0")
    assert _artikel(db).bestand_aktuell == Decimal("12")


def test_storno_bucht_zurueck_und_setzt_status(db):
    ls = _lieferschein(db, "10")
    ls = _ankunft(db, ls, "4")
    ls = _ankunft(db, ls, "6")
    assert ls.status == "vollstaendig"
    assert _artikel(db).bestand_aktuell == Decimal("10")

    letzte = ls.anlieferungen[-1]
    ls = storniere_anlieferung(letzte.id, StornoCreate(grund="Falsche Menge erfasst"), db)

    assert ls.status == "teilgeliefert"
    assert ls.positionen[0].geliefert == Decimal("4")
    assert ls.positionen[0].offen == Decimal("6")
    assert _artikel(db).bestand_aktuell == Decimal("4")
    storniert = [a for a in ls.anlieferungen if a.id == letzte.id][0]
    assert storniert.storniert is True
    assert storniert.storno_grund == "Falsche Menge erfasst"
    assert storniert.storno_datum == HEUTE


def test_storno_zweimal_409(db):
    ls = _lieferschein(db, "10")
    ls = _ankunft(db, ls, "4")
    anlieferung_id = ls.anlieferungen[0].id
    storniere_anlieferung(anlieferung_id, StornoCreate(grund="Test"), db)
    with pytest.raises(HTTPException) as fehler:
        storniere_anlieferung(anlieferung_id, StornoCreate(grund="Test"), db)
    assert fehler.value.status_code == 409


def test_storno_ohne_grund_abgelehnt():
    with pytest.raises(ValueError):
        StornoCreate(grund="   ")


def test_bewegungen_protokollieren_zugang_und_storno(db):
    ls = _lieferschein(db, "10")
    ls = _ankunft(db, ls, "4")
    storniere_anlieferung(ls.anlieferungen[0].id, StornoCreate(grund="Test"), db)
    bewegungen = db.query(Lagerbewegung).order_by(Lagerbewegung.id).all()
    assert [(b.art, b.menge, b.rechnung_id) for b in bewegungen] == [
        ("zugang", Decimal("4"), None),
        ("zugang_storno", Decimal("-4"), None),
    ]
    assert all(b.wareneingang_anlieferung_position_id for b in bewegungen)


def test_bemerkung_pro_anlieferungsposition(db):
    ls = _lieferschein(db, "10")
    ls = _ankunft(db, ls, "4", bemerkung="Palette beschädigt")
    position = ls.anlieferungen[0].positionen[0]
    assert position.bemerkung == "Palette beschädigt"
    assert _artikel(db).bestand_aktuell == Decimal("4")


def test_zwei_teilpositionen_in_einer_anlieferung(db):
    ls = _lieferschein(db, "10")
    ls = erfasse_anlieferung(ls.id, AnlieferungCreate(
        ankunftsdatum=HEUTE,
        positionen=[
            AnlieferungPositionCreate(wareneingang_position_id=ls.positionen[0].id,
                                      menge=Decimal("4"), bemerkung="Kiste A"),
            AnlieferungPositionCreate(wareneingang_position_id=ls.positionen[0].id,
                                      menge=Decimal("2"), bemerkung="Kiste B"),
        ],
    ), db)
    assert ls.positionen[0].geliefert == Decimal("6")
    assert [p.bemerkung for p in ls.anlieferungen[0].positionen] == ["Kiste A", "Kiste B"]
    assert _artikel(db).bestand_aktuell == Decimal("6")


def test_position_aus_fremdem_lieferschein_422(db):
    ls = _lieferschein(db, "10")
    anderer = create_lieferschein(WareneingangLieferscheinCreate(
        lieferscheinnummer="LS-78",
        lieferant_id=db.query(Lieferant).one().id,
        datum=HEUTE,
        positionen=[WareneingangPositionCreate(beschreibung="Anderes", menge_soll=Decimal("1"))],
    ), db)
    with pytest.raises(HTTPException) as fehler:
        erfasse_anlieferung(ls.id, AnlieferungCreate(
            ankunftsdatum=HEUTE,
            positionen=[AnlieferungPositionCreate(
                wareneingang_position_id=anderer.positionen[0].id, menge=Decimal("1"))],
        ), db)
    assert fehler.value.status_code == 422


def test_ankunftsdatum_in_der_zukunft_abgelehnt():
    with pytest.raises(ValueError):
        AnlieferungCreate(
            ankunftsdatum=HEUTE + timedelta(days=1),
            positionen=[AnlieferungPositionCreate(wareneingang_position_id=1, menge=Decimal("1"))],
        )


def test_artikel_ohne_lagerfuehrung_bewegt_keinen_bestand(db):
    artikel = _artikel(db)
    artikel.lager_aktiv = False
    db.commit()
    ls = _lieferschein(db, "10")
    ls = _ankunft(db, ls, "4")
    assert ls.positionen[0].geliefert == Decimal("4")
    assert _artikel(db).bestand_aktuell == Decimal("0")
    assert db.query(Lagerbewegung).count() == 0


def test_detail_zeigt_anlieferungshistorie(db):
    ls = _lieferschein(db, "10")
    _ankunft(db, ls, "4", ankunftsdatum=HEUTE - timedelta(days=2), notiz="erste Teillieferung")
    _ankunft(db, ls, "6", notiz="Rest")
    detail = get_lieferschein(ls.id, db)
    assert [a.notiz for a in detail.anlieferungen] == ["erste Teillieferung", "Rest"]
    assert detail.status == "vollstaendig"


# ---------------------------------------------------------------------------
# Bearbeitbarkeit nach Storno (Regression: Lieferschein blieb gesperrt)
# ---------------------------------------------------------------------------

def test_bearbeiten_nach_storno_wieder_moeglich(db):
    """Gemeldeter Fehler: trotz Storno liess sich der Lieferschein nicht bearbeiten, weil
    _hat_anlieferung auch stornierte Anlieferungen zaehlte."""
    ls = _lieferschein(db, "10")
    ls = _ankunft(db, ls, "4")
    anlieferung_id = ls.anlieferungen[0].id
    storniere_anlieferung(anlieferung_id, StornoCreate(grund="Fehlbuchung"), db)

    geaendert = update_lieferschein(ls.id, WareneingangLieferscheinUpdate(
        lieferscheinnummer="LS-77",
        lieferant_id=db.query(Lieferant).one().id,
        datum=HEUTE,
        positionen=[WareneingangPositionCreate(
            artikel_id=_artikel(db).id, beschreibung="Schraube M6", menge_soll=Decimal("12"))],
    ), db)

    assert geaendert.positionen[0].menge_soll == Decimal("12")
    assert geaendert.status == "offen"
    assert geaendert.positionen[0].offen == Decimal("12")


def test_bearbeiten_mit_wirksamer_anlieferung_bleibt_gesperrt(db):
    ls = _lieferschein(db, "10")
    _ankunft(db, ls, "4")
    with pytest.raises(HTTPException) as fehler:
        update_lieferschein(ls.id, WareneingangLieferscheinUpdate(
            lieferscheinnummer="LS-77",
            lieferant_id=db.query(Lieferant).one().id,
            datum=HEUTE,
            positionen=[WareneingangPositionCreate(
                artikel_id=_artikel(db).id, beschreibung="Schraube M6", menge_soll=Decimal("12"))],
        ), db)
    assert fehler.value.status_code == 409


def test_position_ergaenzen_nach_storno(db):
    ls = _lieferschein(db, "10")
    ls = _ankunft(db, ls, "4")
    storniere_anlieferung(ls.anlieferungen[0].id, StornoCreate(grund="Fehlbuchung"), db)

    geaendert = update_lieferschein(ls.id, WareneingangLieferscheinUpdate(
        lieferscheinnummer="LS-77",
        lieferant_id=db.query(Lieferant).one().id,
        datum=HEUTE,
        positionen=[
            WareneingangPositionCreate(
                artikel_id=_artikel(db).id, beschreibung="Schraube M6", menge_soll=Decimal("12")),
            WareneingangPositionCreate(beschreibung="Mutter M6", menge_soll=Decimal("5")),
        ],
    ), db)

    assert [p.beschreibung for p in geaendert.positionen] == ["Schraube M6", "Mutter M6"]


def test_position_behaelt_id_beim_bearbeiten(db):
    """Der Rebuild haette die Verweise stornierter Anlieferungspositionen zerstoert."""
    ls = _lieferschein(db, "10")
    ls = _ankunft(db, ls, "4")
    position_id = ls.positionen[0].id
    storniere_anlieferung(ls.anlieferungen[0].id, StornoCreate(grund="Fehlbuchung"), db)

    geaendert = update_lieferschein(ls.id, WareneingangLieferscheinUpdate(
        lieferscheinnummer="LS-77",
        lieferant_id=db.query(Lieferant).one().id,
        datum=HEUTE,
        positionen=[WareneingangPositionCreate(
            artikel_id=_artikel(db).id, beschreibung="Schraube M6", menge_soll=Decimal("12"))],
    ), db)

    assert geaendert.positionen[0].id == position_id


def test_loeschen_nach_storno_moeglich(db):
    ls = _lieferschein(db, "10")
    ls = _ankunft(db, ls, "4")
    storniere_anlieferung(ls.anlieferungen[0].id, StornoCreate(grund="Fehlbuchung"), db)

    delete_lieferschein(ls.id, db)
    assert db.query(WareneingangLieferschein).count() == 0
