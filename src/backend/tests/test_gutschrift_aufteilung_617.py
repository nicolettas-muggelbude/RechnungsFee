"""
Folgefund zu Issue #617/#503: Gutschrift zu einer aufgeteilten Eingangsrechnung. Sie übernahm die
Aufteilung nicht und nahm deshalb die volle Vorsteuer zurück, obwohl nur der betriebliche Teil
abgezogen war. Rechnung + volle Gutschrift müssen sich in jeder Kategorie auf null aufheben.
"""
from datetime import date
from decimal import Decimal

import pytest

from api.bank_import import BuchungsRequest, buche_transaktion
from api.euer import _berechne_euer
from api.rechnungen import (
    GutschriftVerrechnenRequest, ZahlungKorrigieren, create_gutschrift, create_rechnung, finalisiere_rechnung,
    gutschrift_verrechnen, storno_rechnung, zahlung_korrigieren,
)
from api.schemas import StornoRequest
from api.schemas_rechnungen import RechnungCreate
from database.models import (
    BankImport, BankTransaktion, Journaleintrag, Kategorie, Konto, Rechnung, VorsteuerAnspruch,
)
from test_aufteilung_617 import BEW, BEW_NA, TEL, _bewirtung, _kat, _pos, _summe, _zahlen, db, db_soll  # noqa: F401

NULL = Decimal("0")


def _telefon(db, kat=TEL, satz="19", nr="T-1"):
    k = _kat(db, kat).id
    resp = create_rechnung(RechnungCreate(
        typ="eingang", datum=date(2026, 3, 1), ist_entwurf=False, lieferant_id=db.lieferant_id,
        kategorie_id=k, externe_belegnr=nr, aufteilung_prozent=Decimal("20"),
        positionen=[_pos("Vertrag", "100.00", satz, k)]), db)
    return db.get(Rechnung, resp.id)


def _gutschrift(db, r):
    gs = create_gutschrift(r.id, db)
    db.get(Rechnung, gs.id).datum = date(2026, 3, 5)
    finalisiere_rechnung(gs.id, db)
    return db.get(Rechnung, gs.id)


def _alle(db):
    return db.query(Journaleintrag).order_by(Journaleintrag.id).all()


def _je_kategorie_null(db):
    for feld in ("netto_betrag", "brutto_betrag", "ust_betrag", "vorsteuer_betrag"):
        for kat_id in {e.kategorie_id for e in _alle(db)}:
            assert _summe(_alle(db), feld, kat_id) == NULL, (feld, kat_id)


def test_gutschrift_uebernimmt_aufteilung(db):
    gs = _gutschrift(db, _bewirtung(db))
    assert gs.aufteilung_prozent == Decimal("30")
    assert gs.aufteilung_kategorie_id == _kat(db, BEW_NA).id


def test_erstattung_hebt_zahlung_auf(db):
    r = _telefon(db)
    _zahlen(db, r)
    gs = _gutschrift(db, r)
    teile = _zahlen(db, gs)
    assert [(e.brutto_betrag, e.vorsteuer_betrag) for e in teile] == [
        (Decimal("-95.20"), Decimal("-15.20")), (Decimal("-23.80"), NULL)]
    assert teile[1].privatanteil_zu_id == teile[0].id
    db.refresh(gs)
    assert gs.zahlungsstatus == "bezahlt"
    _je_kategorie_null(db)
    assert _berechne_euer(2026, db)["gewinn_verlust"] == NULL


def test_bewirtung_mehrere_steuersaetze(db):
    r = _bewirtung(db)
    _zahlen(db, r)
    assert len(_zahlen(db, _gutschrift(db, r))) == 6
    _je_kategorie_null(db)


def test_13b_privater_teil(db):
    db.add(Kategorie(name="EU-DL", kontenart="Aufwand", konto_skr03="3123", konto_skr04="5923", euer_zeile=60,
                     vorsteuer_prozent=100, ust_satz_standard=19, ust_sonderfall="13b_abs1"))
    db.commit()
    r = _telefon(db, "EU-DL")
    _zahlen(db, r)
    _zahlen(db, _gutschrift(db, r))
    _je_kategorie_null(db)
    assert _berechne_euer(2026, db)["gewinn_verlust"] == NULL


def test_soll_prinzip_nimmt_nur_abgezogene_vorsteuer_zurueck(db_soll):
    r = _telefon(db_soll)
    _gutschrift(db_soll, r)
    werte = [v.vorsteuer_betrag for v in db_soll.query(VorsteuerAnspruch).order_by(VorsteuerAnspruch.id)]
    assert werte == [Decimal("15.20"), Decimal("-15.20")]


def test_bank_import_der_erstattung(db):
    konto = Konto(name="Bank", anbieter="Bank", kontoart="bank")
    db.add(konto)
    db.flush()
    imp = BankImport(konto_id=konto.id, template_id="T", dateiname="a.csv")
    db.add(imp)
    db.flush()
    gs = _gutschrift(db, _telefon(db))
    tx = BankTransaktion(konto_id=konto.id, import_id=imp.id, datum=date(2026, 3, 10), betrag=Decimal("119.00"),
                         partner_name="Restaurant", verwendungszweck="Erstattung", ist_geschaeftlich=True)
    db.add(tx)
    db.commit()
    buche_transaktion(tx.id, BuchungsRequest(rechnung_id=gs.id), db)
    assert [(e.brutto_betrag, e.vorsteuer_betrag) for e in _alle(db)] == [
        (Decimal("-95.20"), Decimal("-15.20")), (Decimal("-23.80"), NULL)]


def test_verrechnung_teilt_beide_seiten(db):
    alt, neu = _telefon(db), _telefon(db, nr="T-2")
    _zahlen(db, alt)
    gs = _gutschrift(db, alt)
    gutschrift_verrechnen(gs.id, GutschriftVerrechnenRequest(rechnung_id=neu.id), db)
    verrechnet = [e for e in _alle(db) if e.zahlungsart == "Verrechnung"]
    assert [e.brutto_betrag for e in verrechnet] == [
        Decimal("-95.20"), Decimal("-23.80"), Decimal("95.20"), Decimal("23.80")]
    assert len({e.belegnr for e in _alle(db)}) == len(_alle(db))
    db.refresh(gs), db.refresh(neu)
    assert gs.zahlungsstatus == neu.zahlungsstatus == "bezahlt"
    assert _summe(_alle(db), "vorsteuer_betrag") == Decimal("15.20")


@pytest.mark.parametrize("teil", [0, 1])
def test_erstattung_korrigieren_behaelt_vorzeichen(db, teil):
    gs = _gutschrift(db, _telefon(db))
    e = _zahlen(db, gs)[teil]
    zahlung_korrigieren(gs.id, e.id, ZahlungKorrigieren(
        neues_datum=date(2026, 3, 11), neuer_betrag=abs(e.brutto_betrag) / 2), db)
    neu = [x for x in _alle(db) if x.datum == date(2026, 3, 11)]
    assert [x.brutto_betrag for x in neu] == [Decimal("-47.60"), Decimal("-11.90")]
    db.refresh(gs)
    assert gs.bezahlt_betrag == Decimal("-59.50")


def test_storno_der_erstatteten_gutschrift(db):
    gs = _gutschrift(db, _telefon(db))
    _zahlen(db, gs)
    storno_rechnung(gs.id, StornoRequest(grund="Fehler"), db)
    # Storno bucht die Gegenrichtung entweder negativ oder als Einnahme
    saldo = sum((e.brutto_betrag if e.art == "Ausgabe" else -e.brutto_betrag for e in _alle(db)), NULL)
    assert saldo == NULL


def test_ohne_aufteilung_eine_buchung(db):
    gs = _gutschrift(db, _bewirtung(db, prozent=None, ziel=None))
    assert len(_zahlen(db, gs)) == 3
