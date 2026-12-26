"""
Issue #712 (thomaskron): Angebot, Auftrag und Proforma duplizieren (wie Rechnung, #560) und einen
Auftrag auch im Status „In Bearbeitung“/„Laufend“ bearbeiten, solange kein Folgedokument dagegen
spricht. Ein Lieferschein-Entwurf aus dem Auftrag übernimmt die geänderten Positionen.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.rechnungen import (
    auftrag_erstellen, create_rechnung, lieferschein_aus_auftrag, rechnung_aus_auftrag,
    rechnung_duplizieren, update_rechnung,
)
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate, RechnungUpdate
from database.connection import Base
from database.models import Kunde, Rechnung, Unternehmen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="T", strasse="S", hausnummer="1", plz="12345", ort="O", standard_zahlungsziel=14))
    s.add(Kunde(firmenname="Werkstatt GmbH", strasse="Str", hausnummer="2", plz="12345", ort="Ort"))
    s.commit()
    yield s
    s.close()


def _pos(beschreibung="Reparatur", menge="1", netto="100"):
    return RechnungspositionCreate(beschreibung=beschreibung, menge=Decimal(menge), einheit="Stk.",
                                   netto=Decimal(netto), ust_satz=Decimal("19"))


def _kunde(db):
    return db.query(Kunde).one().id


def _auftrag(db) -> Rechnung:
    a = auftrag_erstellen(RechnungCreate(
        typ="ausgang", dokument_typ="Auftrag", datum=date(2026, 3, 1), kunde_id=_kunde(db),
        einleitungstext="Wie besprochen:", kunden_bestellnummer="PO-7", positionen=[_pos()],
    ), db)
    return db.query(Rechnung).filter(Rechnung.id == a.id).one()


# ── Duplizieren ─────────────────────────────────────────────────────────────

def test_angebot_duplizieren(db):
    alt = create_rechnung(RechnungCreate(
        typ="ausgang", dokument_typ="Angebot", datum=date(2026, 3, 1), gueltig_bis=date(2026, 3, 15),
        kunde_id=_kunde(db), positionen=[_pos()],
    ), db)
    neu = rechnung_duplizieren(alt.id, mit_positionen=True, db=db)
    assert neu.dokument_typ == "Angebot" and neu.ist_entwurf
    assert neu.rechnungsnummer != alt.rechnungsnummer
    assert neu.datum == date.today()
    assert neu.gueltig_bis == date.today() + timedelta(days=14)
    assert neu.angebot_status == "offen"
    assert Decimal(str(neu.brutto_gesamt)) == Decimal("119.00")


def test_auftrag_duplizieren(db):
    alt = _auftrag(db)
    alt.auftrag_status = "abgeschlossen"
    db.commit()
    neu = rechnung_duplizieren(alt.id, mit_positionen=True, db=db)
    assert neu.dokument_typ == "Auftrag" and neu.ist_entwurf
    assert neu.auftrag_status == "offen"
    assert neu.rechnungsnummer and neu.rechnungsnummer != alt.rechnungsnummer
    assert neu.einleitungstext == "Wie besprochen:"
    assert neu.kunden_bestellnummer is None
    assert len(neu.positionen) == 1


def test_proforma_duplizieren_ohne_positionen(db):
    alt = create_rechnung(RechnungCreate(
        typ="ausgang", dokument_typ="Proforma", datum=date(2026, 3, 1), kunde_id=_kunde(db),
        positionen=[_pos()],
    ), db)
    neu = rechnung_duplizieren(alt.id, mit_positionen=False, db=db)
    assert neu.dokument_typ == "Proforma" and neu.ist_entwurf
    assert neu.faellig_am == date.today() + timedelta(days=14)
    assert len(neu.positionen) == 1 and neu.positionen[0].beschreibung == ""


def test_lieferschein_nicht_duplizierbar(db):
    ls = Rechnung(typ="ausgang", dokument_typ="Lieferschein", datum=date(2026, 3, 1))
    db.add(ls)
    db.commit()
    with pytest.raises(HTTPException) as exc:
        rechnung_duplizieren(ls.id, mit_positionen=True, db=db)
    assert exc.value.status_code == 422


# ── Auftrag bearbeiten ──────────────────────────────────────────────────────

@pytest.mark.parametrize("status", ["in_bearbeitung", "laufend"])
def test_auftrag_mit_status_von_hand_bearbeitbar(db, status):
    a = _auftrag(db)
    a.auftrag_status = status
    db.commit()
    neu = update_rechnung(a.id, RechnungUpdate(positionen=[_pos(), _pos("Ersatzteil", "1", "20")]), db)
    assert len(neu.positionen) == 2
    assert Decimal(str(neu.brutto_gesamt)) == Decimal("142.80")


@pytest.mark.parametrize("status", ["rechnung_gestellt", "abgeschlossen", "storniert"])
def test_auftrag_gesperrt(db, status):
    a = _auftrag(db)
    a.auftrag_status = status
    db.commit()
    with pytest.raises(HTTPException) as exc:
        update_rechnung(a.id, RechnungUpdate(positionen=[_pos()]), db)
    assert exc.value.status_code == 409


def test_lieferschein_entwurf_wird_angepasst(db):
    a = _auftrag(db)
    ls = lieferschein_aus_auftrag(a.id, db)
    update_rechnung(a.id, RechnungUpdate(positionen=[_pos(), _pos("Ersatzteil", "2", "10")]), db)
    db.expire_all()
    ls = db.query(Rechnung).filter(Rechnung.id == ls.id).one()
    assert ls.ist_entwurf
    assert [p.beschreibung for p in sorted(ls.positionen, key=lambda p: p.position_nr)] == ["Reparatur", "Ersatzteil"]
    assert Decimal(str(ls.brutto_gesamt)) == Decimal("142.80")


def test_finalisierter_lieferschein_sperrt(db):
    a = _auftrag(db)
    ls = lieferschein_aus_auftrag(a.id, db)
    db.query(Rechnung).filter(Rechnung.id == ls.id).one().ist_entwurf = False
    db.commit()
    with pytest.raises(HTTPException) as exc:
        update_rechnung(a.id, RechnungUpdate(positionen=[_pos()]), db)
    assert exc.value.status_code == 409


def test_rechnung_aus_auftrag_sperrt(db):
    a = _auftrag(db)
    rechnung_aus_auftrag(a.id, db)
    with pytest.raises(HTTPException) as exc:
        update_rechnung(a.id, RechnungUpdate(positionen=[_pos()]), db)
    assert exc.value.status_code == 409
