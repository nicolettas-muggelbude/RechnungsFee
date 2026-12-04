"""Teillieferscheine: aus einer bezahlten Rechnung nur einen Teil der Mengen liefern und
weitere Lieferscheine nachliefern, bis alles geliefert ist. Außerdem Lieferscheine an einen
bestehenden Rechnungsentwurf anhängen (statt nur eine neue Sammelrechnung zu erzeugen)."""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.rechnungen import (
    LieferscheinAusRechnungCreate, LieferscheinPositionMenge, SammelrechnungCreate,
    create_rechnung, lieferschein_aus_rechnung, lieferschein_offene_positionen,
    sammelrechnung_erstellen,
)
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate
from database.connection import Base
from database.models import Kunde, Nummernkreis, Rechnung, Rechnungsposition, Unternehmen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="T", strasse="S", hausnummer="1", plz="12345", ort="O",
                            lagerführung_aktiv=False, lieferschein_aktiv=True))
    for typ, fmt in [("rechnung_ausgang", "RE-YY####"), ("lieferschein", "LS-YY####")]:
        session.add(Nummernkreis(bezeichnung=typ, typ=typ, format=fmt, naechste_nr=1,
                                 reset_jaehrlich=True, aktiv=True))
    session.add(Kunde(firmenname="Kunde GmbH"))
    session.commit()
    yield session
    session.close()


def _kunde(db) -> Kunde:
    return db.query(Kunde).one()


def _position(beschreibung: str, menge: str, netto: str) -> RechnungspositionCreate:
    return RechnungspositionCreate(beschreibung=beschreibung, menge=Decimal(menge), einheit="Stk.",
                                   netto=Decimal(netto), ust_satz=Decimal("19"))


def _rechnung(db, ist_entwurf: bool = False, positionen=None):
    return create_rechnung(RechnungCreate(
        typ="ausgang", dokument_typ="Rechnung", datum=date(2026, 12, 1), kunde_id=_kunde(db).id,
        ist_entwurf=ist_entwurf,
        positionen=positionen or [_position("A", "5", "10.00"), _position("B", "2", "20.00")],
    ), db)


def _lieferschein(db):
    return create_rechnung(RechnungCreate(
        typ="ausgang", dokument_typ="Lieferschein", datum=date(2026, 12, 1), kunde_id=_kunde(db).id,
        ist_entwurf=False, positionen=[_position("A", "1", "10.00")],
    ), db)


def test_teillieferschein_liefert_nur_gewaehlte_menge(db):
    r = _rechnung(db)
    pos_a = r.positionen[0]

    ls = lieferschein_aus_rechnung(r.id, db, data=LieferscheinAusRechnungCreate(
        positionen=[LieferscheinPositionMenge(position_id=pos_a.id, menge=Decimal("2"))],
    ))

    assert len(ls.positionen) == 1
    assert ls.positionen[0].menge == Decimal("2")
    assert ls.positionen[0].quelle_position_id == pos_a.id
    offen = {p.position_id: p.offen for p in lieferschein_offene_positionen(r.id, db)}
    assert offen[pos_a.id] == Decimal("3")
    assert offen[r.positionen[1].id] == Decimal("2")


def test_weitere_teillieferscheine_bis_alles_geliefert(db):
    r = _rechnung(db)
    pos_a, pos_b = r.positionen

    lieferschein_aus_rechnung(r.id, db, data=LieferscheinAusRechnungCreate(
        positionen=[LieferscheinPositionMenge(position_id=pos_a.id, menge=Decimal("2"))],
    ))
    rest = lieferschein_aus_rechnung(r.id, db)

    assert {p.quelle_position_id for p in rest.positionen} == {pos_a.id, pos_b.id}
    assert sum(p.menge for p in rest.positionen) == Decimal("5")
    assert all(p.offen == 0 for p in lieferschein_offene_positionen(r.id, db))

    with pytest.raises(HTTPException) as exc:
        lieferschein_aus_rechnung(r.id, db)
    assert exc.value.status_code == 409


def test_mehr_als_offen_wird_abgelehnt(db):
    r = _rechnung(db)
    pos_a = r.positionen[0]

    with pytest.raises(HTTPException) as exc:
        lieferschein_aus_rechnung(r.id, db, data=LieferscheinAusRechnungCreate(
            positionen=[LieferscheinPositionMenge(position_id=pos_a.id, menge=Decimal("6"))],
        ))
    assert exc.value.status_code == 422


def test_altbestand_lieferschein_gilt_als_voll_geliefert(db):
    r = _rechnung(db)
    ls = Rechnung(typ="ausgang", rechnungsnummer="LS-ALT", datum=date(2026, 12, 1),
                  kunde_id=_kunde(db).id, dokument_typ="Lieferschein",
                  lieferschein_zu_rechnung_id=r.id, ist_entwurf=False,
                  netto_gesamt=Decimal("0"), ust_gesamt=Decimal("0"), brutto_gesamt=Decimal("0"))
    db.add(ls)
    db.flush()
    for nr, pos in enumerate(r.positionen, 1):
        db.add(Rechnungsposition(
            rechnung_id=ls.id, position_nr=nr, beschreibung=pos.beschreibung, menge=pos.menge,
            einheit=pos.einheit, netto=pos.netto, ust_satz=pos.ust_satz,
            ust_betrag=pos.ust_betrag, brutto=pos.brutto,
        ))
    db.commit()

    assert all(p.offen == 0 for p in lieferschein_offene_positionen(r.id, db))
    with pytest.raises(HTTPException) as exc:
        lieferschein_aus_rechnung(r.id, db)
    assert exc.value.status_code == 409


def test_sammelrechnung_ergaenzt_bestehenden_entwurf(db):
    ls1_resp = _lieferschein(db)
    ls2_resp = _lieferschein(db)
    ziel = _rechnung(db, ist_entwurf=True, positionen=[_position("Bestand", "1", "5.00")])
    brutto_vorher = ziel.brutto_gesamt

    erg = sammelrechnung_erstellen(SammelrechnungCreate(
        lieferschein_ids=[ls1_resp.id, ls2_resp.id], datum=date(2026, 12, 2), rechnung_id=ziel.id,
    ), db)

    assert erg.id == ziel.id
    assert len(erg.positionen) == 3
    assert erg.brutto_gesamt == brutto_vorher + ls1_resp.brutto_gesamt + ls2_resp.brutto_gesamt
    ls1 = db.query(Rechnung).filter(Rechnung.id == ls1_resp.id).one()
    ls2 = db.query(Rechnung).filter(Rechnung.id == ls2_resp.id).one()
    assert ls1.lieferschein_zu_rechnung_id == ziel.id
    assert ls2.lieferschein_zu_rechnung_id == ziel.id
