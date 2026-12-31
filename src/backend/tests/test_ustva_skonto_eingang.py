"""
Skonto auf Eingangsrechnungen in der UStVA. Ab dem Stichtag (Vorsteuer nach Rechnungsdatum, #338) blieb
die Vorsteuer in voller Höhe stehen; davor zog das Storno die Skonto-Vorsteuer doppelt ab.
"""
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.rechnungen import (
    ZahlungKorrigieren, create_rechnung, storno_rechnung, zahlung_bar_erstellen, zahlung_korrigieren,
)
from api.schemas import StornoRequest
from api.schemas_rechnungen import BarZahlungCreate, RechnungCreate, RechnungspositionCreate
from api.ustva import _berechne_kz
from database.connection import Base
from database.models import Journaleintrag, Kategorie, Rechnung, Unternehmen

ALT, NEU, ZAHLTAG = date(2026, 8, 10), date(2026, 10, 20), date(2026, 11, 5)
OKT = (date(2026, 10, 1), date(2026, 10, 31))
NOV = (date(2026, 11, 1), date(2026, 11, 30))
ALLES = (date(2026, 1, 1), date(2035, 12, 31))


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Test GmbH", strasse="Weg", hausnummer="1", plz="12345", ort="Ort",
                      ist_kleinunternehmer=False))
    for i, name, skr03, prozent, sf in [
        (1, "Büromaterial", "4930", 100, None), (2, "Bauleistungen / §13b Abs. 2", "3120", 100, "13b_abs2"),
        (3, "Wareneinkauf EU", "3425", 100, "ig_erwerb"), (4, "Halber Abzug", "4900", 50, None),
        (5, "Erhaltene Skonti", "3736", 100, None),
    ]:
        s.add(Kategorie(id=i, name=name, kontenart="Aufwand", konto_skr03=skr03, vorsteuer_prozent=prozent,
                        ust_satz_standard=19, ust_sonderfall=sf))
    s.add(Kategorie(id=6, name="Privatentnahme", kontenart="Privat", vorsteuer_prozent=0, ust_satz_standard=0,
                    euer_zeile=106))
    s.commit()
    yield s
    s.close()


def _bezahlt(db, positionen, skonto="2.38", tag=NEU, zahltag=ZAHLTAG, **extra):
    r = create_rechnung(RechnungCreate(
        typ="eingang", datum=tag, partner_freitext="Lieferant", externe_belegnr="A-1", ist_entwurf=False,
        positionen=[RechnungspositionCreate(beschreibung="P", menge=D("1"), netto=D("100"), ust_satz=D(satz),
                                            kategorie_id=kat) for kat, satz in positionen], **extra), db)
    zahlung_bar_erstellen(r.id, BarZahlungCreate(
        datum=zahltag, zahlungsart="Bank", kategorie_id=positionen[0][0], betrag=r.brutto_gesamt - D(skonto),
        skonto_betrag=D(skonto)), db)
    return db.get(Rechnung, r.id)


def _kz(db, zeitraum, *nummern):
    kz, posten = _berechne_kz(*zeitraum, db)
    for nr in nummern:  # Aufschlüsselung und Summe dürfen nie auseinanderlaufen
        assert sum((p["betrag"] for p in posten[f"kz_{nr}"]), D("0")) == kz[f"kz_{nr}"]
    return tuple(kz[f"kz_{nr}"] for nr in nummern)


def test_skonto_mindert_vorsteuer_im_zahlungsmonat(db):
    _bezahlt(db, [(1, "19")])
    assert _kz(db, OKT, 66) == (D("19.00"),)
    assert _kz(db, NOV, 66) == (D("-0.38"),)
    assert _berechne_kz(*ALLES, db)[0]["zahllast"] == D("-18.62")


def test_rechnung_nach_zahlungsdatum_unveraendert(db):
    _bezahlt(db, [(1, "19")], tag=ALT)
    assert _kz(db, ALLES, 66) == (D("18.62"),)


def test_reverse_charge_und_ig_erwerb(db):
    _bezahlt(db, [(2, "19")], skonto="2.00")
    _bezahlt(db, [(3, "19")], skonto="2.00")
    assert _kz(db, NOV, 84, 85, 67, 89, 61, 66) == (
        D("-2.00"), D("-0.38"), D("-0.38"), D("-2.00"), D("-0.38"), D("0"))
    assert _berechne_kz(*ALLES, db)[0]["zahllast"] == D("0.00")


def test_mehrere_saetze(db):
    # 119 + 107 = 226, 2 % Skonto = 4,52: davon 2,38 zu 19 % und 2,14 zu 7 %
    _bezahlt(db, [(1, "19"), (1, "7")], skonto="4.52")
    assert _kz(db, NOV, 66) == (D("-0.52"),)


def test_gekuerzter_abzug_und_privater_anteil(db):
    _bezahlt(db, [(4, "19")])
    assert _kz(db, NOV, 66) == (D("-0.19"),)
    _bezahlt(db, [(1, "19")], skonto="11.90", aufteilung_prozent=D("20"))  # 1,90 € Steuer, 80 % abziehbar
    assert _kz(db, NOV, 66) == (D("-0.19") - D("1.52"),)


def test_kleinunternehmer_ohne_vorsteuer(db):
    db.query(Unternehmen).update({"ist_kleinunternehmer": True})
    db.commit()
    _bezahlt(db, [(1, "19")])
    assert _kz(db, ALLES, 66) == (D("0"),)


@pytest.mark.parametrize("tag", [ALT, NEU])
def test_storno_der_rechnung(db, tag):
    r = _bezahlt(db, [(1, "19")], tag=tag)
    vorher = _kz(db, NOV, 66)
    storno_rechnung(r.id, StornoRequest(grund="falsch"), db)
    if tag == NEU:
        # Storno an einem anderen Tag als die Zahlung: gemeldeter Monat bleibt, wie er war
        from database.models import VorsteuerAnspruch
        tag_storno = date(2027, 2, 3)
        r.storno_datum = tag_storno
        db.query(VorsteuerAnspruch).filter(VorsteuerAnspruch.typ == "korrektur").update({"datum": tag_storno})
        db.commit()
        assert _kz(db, NOV, 66) == vorher == (D("-0.38"),)
        assert _kz(db, (date(2027, 2, 1), date(2027, 2, 28)), 66) == (D("-18.62"),)
    assert _kz(db, ALLES, 66) == (D("0.00"),)


@pytest.mark.parametrize("tag,erwartet", [(ALT, "18.62"), (NEU, "19.00")])
def test_skonto_zurueckgenommen(db, tag, erwartet):
    r = _bezahlt(db, [(1, "19")], tag=tag)
    sk = db.query(Journaleintrag).filter(Journaleintrag.zahlungsart == "Skonto").one()
    zahlung_korrigieren(r.id, sk.id, ZahlungKorrigieren(neues_datum=ZAHLTAG, neuer_betrag=D("0")), db)
    assert _kz(db, ALLES, 66) == (D(erwartet),)
