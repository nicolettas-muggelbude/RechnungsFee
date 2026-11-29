"""
Issue #613: Bei Kleinunternehmern (§19 UStG) buchte die Verrechnung eines Lieferantenguthabens
(und die Verrechnung einer Gutschrift mit einer Rechnung) Vorsteuer - EÜR-Zeile 57 und DATEV BU 9,
die Betriebsausgabe war um die Vorsteuer zu niedrig. Beispiel aus dem Report: 32,50 € brutto,
27,31 € Wareneinkauf, 5,19 € Vorsteuer. Richtig wie bei der normalen Zahlung: voller Betrag als
Ausgabe, kein Vorsteuerabzug. Migration 208 korrigiert bestehende Buchungen.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from api.datev import _bu
from api.euer import _euer_haupt_beitrag, _euer_ust_beitraege
from api.forderungen import ForderungCreate, VerrechnenRequest, create_forderung, forderung_verrechnen
from api.rechnungen import GutschriftVerrechnenRequest, gutschrift_verrechnen
from database.connection import Base
from database.models import Journaleintrag, Kategorie, Lieferant, Rechnung, Rechnungsposition, Unternehmen
from main import _repariere_verrechnung_ku_613


def _db(ku=True):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Test", strasse="S", hausnummer="1", plz="12345", ort="O",
                      kontenrahmen="SKR03", ist_kleinunternehmer=ku))
    kat = Kategorie(name="Wareneinkauf", kontenart="Aufwand", konto_skr03="3200", konto_skr04="5200",
                    euer_zeile=27, vorsteuer_prozent=100, ust_satz_standard=19)
    lf = Lieferant(firmenname="Großhandel GmbH")
    s.add_all([kat, lf])
    s.commit()
    s.kat_id, s.lf_id = kat.id, lf.id
    return s


@pytest.fixture
def db():
    s = _db()
    yield s
    s.close()


def _eingang(db, brutto="32.50", dokument_typ="Rechnung", nr="ER-1"):
    b = Decimal(brutto)
    vz = -1 if dokument_typ == "Gutschrift" else 1
    netto = (b / Decimal("1.19")).quantize(Decimal("0.01"))
    r = Rechnung(typ="eingang", dokument_typ=dokument_typ, rechnungsnummer=nr, datum=date(2026, 3, 1),
                 brutto_gesamt=vz * b, netto_gesamt=vz * netto, ust_gesamt=vz * (b - netto), ist_entwurf=False,
                 zahlungsstatus="offen", bezahlt_betrag=Decimal("0"), kategorie_id=db.kat_id, lieferant_id=db.lf_id)
    db.add(r)
    db.flush()
    db.add(Rechnungsposition(rechnung_id=r.id, position_nr=1, beschreibung="Ware", menge=Decimal(vz), einheit="Stk.",
                             netto=netto, ust_satz=Decimal("19"), ust_betrag=vz * (b - netto), brutto=vz * b,
                             kategorie_id=db.kat_id))
    db.commit()
    db.refresh(r)
    return r


def _pruefe_ohne_vorsteuer(e: Journaleintrag, brutto: Decimal):
    assert (e.vorsteuerabzug, e.vorsteuer_betrag) == (False, Decimal("0.00"))
    assert e.steuerbefreiung_grund == "§19 UStG"
    # EÜR: voller Betrag als Betriebsausgabe, keine Vorsteuer in Zeile 57
    assert _euer_haupt_beitrag(e)[1] == brutto
    assert not any(z == 57 for z, _, _ in _euer_ust_beitraege(e))
    assert _bu(e, "SKR03", "3200") == ""


def test_verrechnung_lieferantenguthaben_ohne_vorsteuer(db):
    r = _eingang(db)
    f = create_forderung(ForderungCreate(typ="lieferantenguthaben", betrag=Decimal("32.50"), partner_typ="lieferant",
                                         partner_id=db.lf_id), db)
    forderung_verrechnen(f.id, VerrechnenRequest(rechnung_id=r.id), db)
    db.refresh(f)
    e = db.query(Journaleintrag).filter(Journaleintrag.id == f.ausgleich_journal_id).one()
    assert e.brutto_betrag == Decimal("32.50")
    _pruefe_ohne_vorsteuer(e, Decimal("32.50"))


def test_gutschrift_verrechnung_ohne_vorsteuer(db):
    r = _eingang(db, "32.50", nr="ER-1")
    gs = _eingang(db, "10.00", dokument_typ="Gutschrift", nr="GS-1")
    gs.gutschrift_zu_rechnung_id = None
    db.commit()
    gutschrift_verrechnen(gs.id, GutschriftVerrechnenRequest(rechnung_id=r.id), db)
    eintraege = db.query(Journaleintrag).filter(Journaleintrag.zahlungsart == "Verrechnung").all()
    assert len(eintraege) == 2
    for e in eintraege:
        assert (e.vorsteuerabzug, e.vorsteuer_betrag, e.steuerbefreiung_grund) == (False, Decimal("0.00"), "§19 UStG")


def test_regelbesteuert_unveraendert_mit_vorsteuer():
    s = _db(ku=False)
    r = _eingang(s)
    f = create_forderung(ForderungCreate(typ="lieferantenguthaben", betrag=Decimal("32.50"), partner_typ="lieferant",
                                         partner_id=s.lf_id), s)
    forderung_verrechnen(f.id, VerrechnenRequest(rechnung_id=r.id), s)
    s.refresh(f)
    e = s.query(Journaleintrag).filter(Journaleintrag.id == f.ausgleich_journal_id).one()
    assert (e.vorsteuerabzug, e.vorsteuer_betrag, e.netto_betrag) == (True, Decimal("5.19"), Decimal("27.31"))


# ---------------------------------------------------------------------------
# Migration 208: bestehende Buchungen
# ---------------------------------------------------------------------------

def _alte_buchung(db, beschreibung, art="Ausgabe", vorsteuer="5.19", belegnr="J-1", gruppe_id=None):
    e = Journaleintrag(
        datum=date(2026, 3, 5), belegnr=belegnr, beschreibung=beschreibung, kategorie_id=db.kat_id,
        konto_skr03="3200", konto_skr04="5200", konto_ust_skr03="1576", konto_ust_skr04="1406",
        zahlungsart="Verrechnung", art=art, netto_betrag=Decimal("27.31"), ust_satz=Decimal("19"),
        ust_betrag=Decimal("5.19"), vorsteuer_betrag=Decimal(vorsteuer), brutto_betrag=Decimal("32.50"),
        vorsteuerabzug=True, gruppe_id=gruppe_id, immutable=True,
    )
    db.add(e)
    db.commit()
    return e


def _migration(db) -> int:
    with db.get_bind().connect() as conn:
        n = _repariere_verrechnung_ku_613(conn)
        conn.commit()
    db.expire_all()
    return n


def test_migration_korrigiert_verrechnung_und_storno(db):
    alt = _alte_buchung(db, "Verrechnung Lieferantenguthaben: Großhandel GmbH")
    storno = _alte_buchung(db, "STORNO J-1: Fehler", art="Einnahme", vorsteuer="-5.19", belegnr="J-2", gruppe_id=alt.id)
    gs = _alte_buchung(db, "Verrechnung Rechnung ER-1 mit Gutschrift GS-1", belegnr="J-3")
    normal = _alte_buchung(db, "Zahlung ER-9: Großhandel GmbH", belegnr="J-4")
    normal.zahlungsart = "Bank"
    db.commit()

    assert _migration(db) == 3
    for e in (alt, storno, gs):
        db.refresh(e)
        assert (e.vorsteuerabzug, e.vorsteuer_betrag) == (False, Decimal("0.00"))
        assert (e.brutto_betrag, e.ust_betrag) == (Decimal("32.50"), Decimal("5.19"))   # Beträge bleiben
    db.refresh(normal)
    assert normal.vorsteuer_betrag == Decimal("5.19")   # andere Buchungen unberührt
    eintraege = db.execute(text("SELECT COUNT(*) FROM aenderungsprotokoll WHERE migration_version = 208")).scalar()
    assert eintraege == 6
    assert _migration(db) == 0   # zweiter Lauf ändert nichts


def test_migration_nicht_bei_regelbesteuerung():
    s = _db(ku=False)
    e = _alte_buchung(s, "Verrechnung Lieferantenguthaben: Großhandel GmbH")
    assert _migration(s) == 0
    s.refresh(e)
    assert e.vorsteuer_betrag == Decimal("5.19")
