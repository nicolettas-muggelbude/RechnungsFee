"""
Issue #657: Kontokorrent zählte den unbezahlten Rest verrechneter Abschlagsrechnungen doppelt.

Fall aus der Meldung (Kleinunternehmer): Leistung 8.000 €, AR1 4.000 € (2.500 € gezahlt),
AR2 2.000 € (500 € gezahlt), Schlussrechnung 8.000 € − 3.000 € = 5.000 €. Offen ist nur die
Schlussrechnung, das Kontokorrent zeigte 8.000 €.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.kontokorrent import _altersgliederung
from api.kunden import _kontokorrent_bewegungen, kontokorrent_kunde
from api.rechnungen import create_rechnung, storno_rechnung, zahlung_bar_erstellen
from api.schemas import StornoRequest
from api.schemas_rechnungen import BarZahlungCreate, RechnungCreate, RechnungResponse, RechnungspositionCreate
from database.connection import Base
from database.models import Kunde, Rechnung, Unternehmen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="Testfirma", strasse="Str.", hausnummer="1", plz="12345", ort="Ort",
                            ist_kleinunternehmer=True, abschlagsrechnungen_aktiv=True))
    kunde = Kunde(firmenname="Kunde GmbH")
    session.add(kunde)
    session.commit()
    yield session, kunde.id
    session.close()


def _pos(beschreibung, netto, menge="1", abschlag_id=None):
    return RechnungspositionCreate(beschreibung=beschreibung, menge=Decimal(menge), netto=Decimal(netto),
                                   ust_satz=Decimal("0"), abschlag_rechnung_id=abschlag_id)


def _abschlag(s, k, betrag, tag) -> Rechnung:
    resp = create_rechnung(RechnungCreate(
        typ="ausgang", dokument_typ="Abschlagsrechnung", datum=date(2026, 11, tag), ist_entwurf=False,
        kunde_id=k, positionen=[_pos("Abschlag", betrag)],
    ), s)
    return s.get(Rechnung, resp.id)


def _zahlung(s, r, betrag, tag):
    zahlung_bar_erstellen(r.id, BarZahlungCreate(datum=date(2026, 11, tag), zahlungsart="Bank",
                                                 betrag=Decimal(betrag)), s)


def _fall(s, k, schluss_entwurf=False):
    ar1 = _abschlag(s, k, "4000.00", 2)
    _zahlung(s, ar1, "2500.00", 3)
    ar2 = _abschlag(s, k, "2000.00", 4)
    _zahlung(s, ar2, "500.00", 5)
    resp = create_rechnung(RechnungCreate(
        typ="ausgang", dokument_typ="Rechnung", datum=date(2026, 11, 20), ist_entwurf=schluss_entwurf,
        kunde_id=k, positionen=[
            _pos("Gesamtleistung", "8000.00"),
            _pos("Abzgl. AR1", "2500.00", "-1", ar1.id),
            _pos("Abzgl. AR2", "500.00", "-1", ar2.id),
        ],
    ), s)
    return ar1, ar2, s.get(Rechnung, resp.id)


def test_saldo_nur_schlussrechnung(db):
    s, k = db
    ar1, ar2, schluss = _fall(s, k)
    assert schluss.brutto_gesamt == Decimal("5000.00")

    bewegungen = kontokorrent_kunde(k, s)
    assert bewegungen[-1].saldo == 5000.00
    verrechnung = [b for b in bewegungen if b.typ == "verrechnung"]
    assert sorted(b.betrag for b in verrechnung) == [-1500.00, -1500.00]
    assert all(b.datum == "2026-11-20" for b in verrechnung)


def test_zeitraum_kontokorrent_pdf(db):
    s, k = db
    _fall(s, k)
    bewegungen, _ = _kontokorrent_bewegungen(k, date(2026, 1, 1), date(2026, 12, 31), s)
    assert bewegungen[-1]["saldo"] == 5000.00


def test_altersgliederung_ohne_verrechnete_abschlaege(db):
    s, k = db
    _fall(s, k)
    alter = _altersgliederung(s, date(2026, 11, 25))
    assert sum(alter[("kunde", k)].values()) == Decimal("5000.00")


def test_response_meldet_verrechnet_abgeschlossen(db):
    s, k = db
    ar1, _, _ = _fall(s, k)
    assert RechnungResponse.from_orm_extended(ar1).verrechnet_abgeschlossen is True


def test_schlussrechnung_entwurf_abschlaege_bleiben_offen(db):
    s, k = db
    ar1, _, _ = _fall(s, k, schluss_entwurf=True)
    bewegungen = kontokorrent_kunde(k, s)
    assert not [b for b in bewegungen if b.typ == "verrechnung"]
    assert bewegungen[-1].saldo == 3000.00  # 6.000 € Abschläge − 3.000 € Zahlungen
    assert RechnungResponse.from_orm_extended(ar1).verrechnet_abgeschlossen is False


def test_storno_schlussrechnung_abschlaege_wieder_offen(db):
    s, k = db
    ar1, _, schluss = _fall(s, k)
    storno_rechnung(schluss.id, StornoRequest(grund="Test"), s)
    bewegungen = kontokorrent_kunde(k, s)
    assert not [b for b in bewegungen if b.typ == "verrechnung"]
    assert bewegungen[-1].saldo == 3000.00


def test_voll_bezahlter_abschlag_ohne_verrechnungszeile(db):
    s, k = db
    ar = _abschlag(s, k, "1000.00", 2)
    _zahlung(s, ar, "1000.00", 3)
    create_rechnung(RechnungCreate(
        typ="ausgang", dokument_typ="Rechnung", datum=date(2026, 11, 20), ist_entwurf=False, kunde_id=k,
        positionen=[_pos("Gesamtleistung", "3000.00"), _pos("Abzgl.", "1000.00", "-1", ar.id)],
    ), s)
    bewegungen = kontokorrent_kunde(k, s)
    assert not [b for b in bewegungen if b.typ == "verrechnung"]
    assert bewegungen[-1].saldo == 2000.00
