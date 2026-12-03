"""
Issue #622 (Markus): Teilzahlung einer Ausgangsrechnung mit mehreren Gruppen (USt-Sätze bzw.
Kategorie je Position) schon beim Kassieren selbst aufteilen - statt erst automatisch anteilig
zu buchen und danach per Storno umzubuchen.

- GET /zahlung-aufteilung liefert Gruppen, offenen Betrag und Vorschlag (= automatische Verteilung).
- BarZahlungCreate.aufteilung bucht die gewählten Beträge, Prüfung: Summe = Zahlung, je Gruppe
  höchstens offen.
- Eine weitere automatische Zahlung verteilt nach dem noch offenen Betrag je Satz (wie #567).
"""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.rechnungen import create_rechnung, finalisiere_rechnung, zahlung_aufteilung, zahlung_bar_erstellen
from api.schemas_rechnungen import BarZahlungCreate, RechnungCreate, RechnungspositionCreate, ZahlungAufteilung
from database.connection import Base
from database.models import Journaleintrag, Kategorie, Kunde, Nummernkreis, Rechnung, Unternehmen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="Muster", strasse="Weg", hausnummer="1", plz="12345", ort="Ort",
                            ist_kleinunternehmer=False))
    for typ, fmt in [("rechnung_ausgang", "RE-YY####"), ("journal", "YY####")]:
        session.add(Nummernkreis(bezeichnung=typ, typ=typ, format=fmt, naechste_nr=1, reset_jaehrlich=True, aktiv=True))
    session.add_all([
        Kategorie(name="Betriebseinnahmen", kontenart="Erlös", euer_zeile=15, konto_skr03="8400", konto_skr04="4400",
                  ust_satz_standard=19),
        Kategorie(name="Betriebseinnahmen (7%)", kontenart="Erlös", euer_zeile=15, konto_skr03="8300",
                  konto_skr04="4300", ust_satz_standard=7),
        Kategorie(name="Betriebseinnahmen (Kleinunternehmer)", kontenart="Erlös", euer_zeile=12,
                  konto_skr03="8192", konto_skr04="4184", ust_satz_standard=0),
        Kategorie(name="Übungsleiter § 3 Nr. 26", kontenart="Erlös", euer_zeile=15, konto_skr03="8400",
                  konto_skr04="4400", ust_satz_standard=19),
        Kunde(firmenname="Kunde", strasse="Str", hausnummer="2", plz="12345", ort="Ort", kundennummer="K-1"),
    ])
    session.commit()
    yield session
    session.close()


def _rechnung(db, positionen) -> Rechnung:
    r = create_rechnung(RechnungCreate(
        typ="ausgang", datum=date(2026, 3, 10), kunde_id=db.query(Kunde).one().id, positionen=positionen,
    ), db)
    finalisiere_rechnung(r.id, db)
    return db.query(Rechnung).filter(Rechnung.id == r.id).one()


def _pos(beschreibung, netto, satz="19", kategorie=None):
    return RechnungspositionCreate(beschreibung=beschreibung, netto=Decimal(netto), ust_satz=Decimal(satz),
                                   kategorie_id=kategorie.id if kategorie else None)


def _zahlen(db, r, betrag, aufteilung=None):
    db.expire_all()  # wie eine neue Anfrage: Buchungsliste der Rechnung frisch laden
    return zahlung_bar_erstellen(r.id, BarZahlungCreate(
        datum=date(2026, 3, 20), zahlungsart="Bank", betrag=Decimal(betrag),
        aufteilung=[ZahlungAufteilung(schluessel=k, betrag=Decimal(v)) for k, v in (aufteilung or {}).items()] or None,
    ), db)


def _je_satz(db, r) -> dict[int, Decimal]:
    erg: dict[int, Decimal] = {}
    for e in db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id).all():
        erg[int(e.ust_satz)] = erg.get(int(e.ust_satz), Decimal("0")) + e.brutto_betrag
    return erg


# 100 € netto 19 % = 119,00 brutto; 50 € netto 7 % = 53,50 brutto; gesamt 172,50

def test_vorschlag_entspricht_automatischer_verteilung(db):
    r = _rechnung(db, [_pos("Leistung", "100"), _pos("Buch", "50", "7")])
    gruppen = zahlung_aufteilung(r.id, Decimal("100"), db)
    assert [(g.schluessel, g.offen) for g in gruppen] == [("7|", Decimal("53.50")), ("19|", Decimal("119.00"))]
    assert sum(g.vorschlag for g in gruppen) == Decimal("100.00")
    _zahlen(db, r, "100")
    assert _je_satz(db, r) == {7: gruppen[0].vorschlag, 19: gruppen[1].vorschlag}


def test_eigene_aufteilung_wird_gebucht(db):
    r = _rechnung(db, [_pos("Leistung", "100"), _pos("Buch", "50", "7")])
    _zahlen(db, r, "100", {"7|": "53.50", "19|": "46.50"})
    assert _je_satz(db, r) == {7: Decimal("53.50"), 19: Decimal("46.50")}
    e7 = db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id, Journaleintrag.ust_satz == 7).one()
    assert e7.ust_betrag == Decimal("3.50") and e7.netto_betrag == Decimal("50.00")
    # kein Storno entstanden
    assert db.query(Journaleintrag).filter(Journaleintrag.beschreibung.like("STORNO%")).count() == 0


def test_weitere_zahlung_verteilt_nach_offenem(db):
    r = _rechnung(db, [_pos("Leistung", "100"), _pos("Buch", "50", "7")])
    _zahlen(db, r, "100", {"7|": "53.50", "19|": "46.50"})
    gruppen = zahlung_aufteilung(r.id, None, db)
    assert [(g.schluessel, g.offen, g.vorschlag) for g in gruppen] == [
        ("7|", Decimal("0.00"), Decimal("0.00")), ("19|", Decimal("72.50"), Decimal("72.50")),
    ]
    _zahlen(db, r, "72.50")
    assert _je_satz(db, r) == {7: Decimal("53.50"), 19: Decimal("119.00")}
    db.refresh(r)
    assert r.zahlungsstatus == "bezahlt"


def test_summe_muss_stimmen(db):
    r = _rechnung(db, [_pos("Leistung", "100"), _pos("Buch", "50", "7")])
    with pytest.raises(HTTPException) as exc:
        _zahlen(db, r, "100", {"7|": "50", "19|": "40"})
    assert exc.value.status_code == 422


def test_gruppe_hoechstens_offen(db):
    r = _rechnung(db, [_pos("Leistung", "100"), _pos("Buch", "50", "7")])
    with pytest.raises(HTTPException) as exc:
        _zahlen(db, r, "100", {"7|": "60", "19|": "40"})
    assert exc.value.status_code == 422
    assert "noch offen" in exc.value.detail


def test_unbekannter_schluessel(db):
    r = _rechnung(db, [_pos("Leistung", "100"), _pos("Buch", "50", "7")])
    with pytest.raises(HTTPException) as exc:
        _zahlen(db, r, "100", {"16|": "100"})
    assert exc.value.status_code == 422


def test_eine_gruppe_keine_aufteilung(db):
    r = _rechnung(db, [_pos("A", "100"), _pos("B", "50")])
    assert zahlung_aufteilung(r.id, None, db) == []
    with pytest.raises(HTTPException):
        _zahlen(db, r, "50", {"19|": "50"})


def test_kategorie_je_position(db):
    ul = db.query(Kategorie).filter(Kategorie.name == "Übungsleiter § 3 Nr. 26").one()
    r = _rechnung(db, [_pos("Führung", "100"), _pos("Kurs", "100", kategorie=ul)])
    gruppen = zahlung_aufteilung(r.id, None, db)
    assert len(gruppen) == 2
    ul_gruppe = next(g for g in gruppen if "Übungsleiter" in g.bezeichnung)
    andere = next(g for g in gruppen if g is not ul_gruppe)
    _zahlen(db, r, "119", {ul_gruppe.schluessel: "119", andere.schluessel: "0"})
    buchungen = db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id).all()
    assert [(e.kategorie_id, e.brutto_betrag) for e in buchungen] == [(ul.id, Decimal("119.00"))]
    # Rest geht automatisch auf die noch offene Gruppe
    _zahlen(db, r, "119")
    namen = sorted(e.kategorie.name for e in db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id))
    assert namen == ["Betriebseinnahmen", "Übungsleiter § 3 Nr. 26"]


def test_ueberzahlung_aufteilung_auf_restbetrag(db):
    r = _rechnung(db, [_pos("Leistung", "100"), _pos("Buch", "50", "7")])
    res = _zahlen(db, r, "180", {"7|": "53.50", "19|": "119.00"})
    assert _je_satz(db, r) == {7: Decimal("53.50"), 19: Decimal("119.00")}
    assert res.kundenguthaben_betrag == Decimal("7.50")
