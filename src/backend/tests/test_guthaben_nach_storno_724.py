"""
Issue #724 (pstirnberg): Storno und Zahlungsrücknahme lösen auch das Guthaben auf, das aus derselben
Zahlung entstand, und geben die Bank-Transaktion wieder frei. Vorher blieb das Guthaben stehen und
kam bei einer neuen Zuordnung ein zweites Mal dazu; nach einem Rechnungsstorno blieb die
Transaktion dauerhaft „gebucht“.
"""
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException

from api.bank_import import BuchungsRequest, SammelRequest, buche_sammel, buche_transaktion
from api.forderungen import VerrechnenRequest, forderung_verrechnen
from api.journal import storno_eintrag
from api.rechnungen import ZahlungKorrigieren, storno_rechnung, zahlung_bar_erstellen, zahlung_korrigieren
from api.schemas import StornoRequest
from api.schemas_rechnungen import BarZahlungCreate
from database.models import BankTransaktion, Forderung, Journaleintrag, Kategorie
from database.seed import VERRECHNUNGSKONTO_NAME
from tests.test_verrechnungskonto_502 import TX_DATUM, _ausgangsrechnung, _db, _eingangsrechnung, _tx

D = Decimal


@pytest.fixture
def db():
    s = _db()
    yield s
    s.close()


def _buchen(db, tx, r, **extra):
    return buche_transaktion(tx.id, BuchungsRequest(rechnung_id=r.id, **extra), db)


def _zurueck(db, r, journal_id):
    zahlung_korrigieren(r.id, journal_id, ZahlungKorrigieren(neues_datum=TX_DATUM, neuer_betrag=D("0")), db)


def _saldo(db, kategorie=None):
    """Bewegung über alle Zahlungskonten bzw. auf einer Kategorie."""
    q = db.query(Journaleintrag).filter(Journaleintrag.zahlungsart != "Verrechnung")
    if kategorie:
        q = q.join(Kategorie, Kategorie.id == Journaleintrag.kategorie_id).filter(Kategorie.name == kategorie)
    return sum((e.brutto_betrag if e.art == "Einnahme" else -e.brutto_betrag for e in q), D("0"))


def _status(db):
    return [(f.betrag, f.status) for f in db.query(Forderung).order_by(Forderung.id)]


def _weg(db, weg, r, tx):
    if weg == "storno":
        storno_rechnung(r.id, StornoRequest(grund="falsch"), db)
    else:
        _zurueck(db, r, tx.journal_id)
    db.refresh(tx)


@pytest.mark.parametrize("weg", ["storno", "ruecknahme"])
@pytest.mark.parametrize("typ", ["eingang", "ausgang"])
def test_guthaben_faellt_weg_und_entsteht_nur_einmal_neu(db, weg, typ):
    neu = _eingangsrechnung if typ == "eingang" else _ausgangsrechnung
    r = neu(db, "14.00")
    tx = _tx(db, "-25.22" if typ == "eingang" else "27.88")
    rest = D("11.22")
    _buchen(db, tx, r)
    assert _status(db) == [(rest, "offen")]

    _weg(db, weg, r, tx)
    assert _status(db) == [(rest, "storniert")]
    assert tx.journal_id is None
    assert _saldo(db) == 0 and _saldo(db, VERRECHNUNGSKONTO_NAME) == 0

    _buchen(db, tx, neu(db, "14.00"))
    assert _status(db) == [(rest, "storniert"), (rest, "offen")]
    assert _saldo(db) == tx.betrag


@pytest.mark.parametrize("weg", ["storno", "ruecknahme"])
def test_privatanteil_faellt_mit_weg(db, weg):
    r = _eingangsrechnung(db, "14.00")
    tx = _tx(db, "-25.22")
    _buchen(db, tx, r, rest_privat=True)
    _weg(db, weg, r, tx)
    assert tx.journal_id is None
    assert _saldo(db) == 0


def test_verrechnetes_guthaben(db):
    r, zweite = _eingangsrechnung(db, "14.00"), _eingangsrechnung(db, "50.00")
    tx = _tx(db, "-25.22")
    _buchen(db, tx, r)
    f = db.query(Forderung).one()
    forderung_verrechnen(f.id, VerrechnenRequest(rechnung_id=zweite.id), db)

    with pytest.raises(HTTPException) as e:
        _zurueck(db, r, tx.journal_id)
    assert e.value.status_code == 409 and "Guthaben" in e.value.detail

    # Verrechnung zurücknehmen öffnet das Guthaben wieder, danach geht auch die Zahlung zurück
    verrechnung = db.query(Journaleintrag).filter(Journaleintrag.zahlungsart == "Verrechnung").one()
    _zurueck(db, zweite, verrechnung.id)
    assert _status(db) == [(D("11.22"), "offen")]
    _zurueck(db, r, tx.journal_id)
    assert _status(db) == [(D("11.22"), "storniert")]
    assert _saldo(db) == 0


def test_teilweise_verrechnetes_guthaben_kommt_vollstaendig_zurueck(db):
    r, zweite = _eingangsrechnung(db, "14.00"), _eingangsrechnung(db, "5.00")
    _buchen(db, _tx(db, "-25.22"), r)
    forderung_verrechnen(db.query(Forderung).one().id, VerrechnenRequest(rechnung_id=zweite.id), db)
    assert _status(db) == [(D("6.22"), "offen")]
    storno_rechnung(zweite.id, StornoRequest(grund="falsch"), db)
    assert _status(db) == [(D("11.22"), "offen")]


def test_storno_mit_verrechnetem_guthaben_laesst_transaktion_gebucht(db):
    r, zweite = _eingangsrechnung(db, "14.00"), _eingangsrechnung(db, "50.00")
    tx = _tx(db, "-25.22")
    _buchen(db, tx, r)
    forderung_verrechnen(db.query(Forderung).one().id, VerrechnenRequest(rechnung_id=zweite.id), db)
    storno_rechnung(r.id, StornoRequest(grund="falsch"), db)
    db.refresh(tx)
    assert tx.journal_id is not None          # 11,22 € davon gelten weiter
    assert _status(db) == [(D("11.22"), "ausgeglichen")]


def test_echte_rueckzahlung_laesst_die_zahlung_stehen(db):
    r = _eingangsrechnung(db, "14.00")
    tx = _tx(db, "-14.00")
    _buchen(db, tx, r)
    storno_rechnung(r.id, StornoRequest(grund="Geld zurück", datum=TX_DATUM + timedelta(days=9)), db)
    db.refresh(tx)
    assert tx.journal_id is not None


def test_korrigierte_zahlung_behaelt_ihr_guthaben(db):
    r = _eingangsrechnung(db, "14.00")
    tx = _tx(db, "-25.22")
    _buchen(db, tx, r)
    zahlung_korrigieren(r.id, tx.journal_id, ZahlungKorrigieren(neues_datum=TX_DATUM + timedelta(days=1)), db)
    db.refresh(tx)
    assert _status(db) == [(D("11.22"), "offen")]
    _zurueck(db, r, tx.journal_id)
    assert _status(db) == [(D("11.22"), "storniert")]


def test_sammelzahlung_wird_erst_mit_der_letzten_rechnung_frei(db):
    a, b = _eingangsrechnung(db, "14.00"), _eingangsrechnung(db, "11.22")
    tx = _tx(db, "-25.22")
    buche_sammel(tx.id, SammelRequest(rechnung_ids=[a.id, b.id]), db)
    storno_rechnung(a.id, StornoRequest(grund="falsch"), db)
    db.refresh(tx)
    assert tx.journal_id is not None and tx.rechnung_id == b.id
    storno_rechnung(b.id, StornoRequest(grund="falsch"), db)
    db.refresh(tx)
    assert tx.journal_id is None and tx.rechnung_id is None


def test_barzahlung_mit_ueberzahlung(db):
    r = _ausgangsrechnung(db, "100.00")
    zahlung_bar_erstellen(r.id, BarZahlungCreate(datum=TX_DATUM, betrag=D("130.00"), zahlungsart="Bar"), db)
    assert _status(db) == [(D("11.00"), "offen")]
    storno_rechnung(r.id, StornoRequest(grund="falsch"), db)
    assert _status(db) == [(D("11.00"), "storniert")]
    assert _saldo(db) == 0


def test_uebrig_gebliebenes_guthaben_ueber_das_journal_aufloesen(db):
    """Weg für Altfälle: Buchung „Überzahlung … auf Verrechnungskonto“ im Journal stornieren."""
    r, zweite = _eingangsrechnung(db, "14.00"), _eingangsrechnung(db, "50.00")
    _buchen(db, _tx(db, "-25.22"), r)
    ueberzahlung = db.query(Journaleintrag).filter(Journaleintrag.beschreibung.like("Überzahlung %")).one()
    storno_eintrag(ueberzahlung.id, StornoRequest(grund="Altfall"), db)
    assert _status(db) == [(D("11.22"), "storniert")]
    assert _saldo(db, VERRECHNUNGSKONTO_NAME) == 0

    _buchen(db, _tx(db, "-61.22"), zweite)
    neu = db.query(Journaleintrag).filter(Journaleintrag.beschreibung.like("Überzahlung %")).order_by(Journaleintrag.id.desc()).first()
    dritte = _eingangsrechnung(db, "50.00")
    f = db.query(Forderung).filter(Forderung.status == "offen").one()
    forderung_verrechnen(f.id, VerrechnenRequest(rechnung_id=dritte.id), db)
    with pytest.raises(HTTPException):
        storno_eintrag(neu.id, StornoRequest(grund="x"), db)
