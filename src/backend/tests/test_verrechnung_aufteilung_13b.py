"""
Folgefunde zu Issue #617/#503:
1. Lieferantenguthaben mit einer aufgeteilten Rechnung verrechnen: Buchung wird wie eine Zahlung geteilt.
2. „Korrigierte Rechnung erfassen“ nach einem Storno übernimmt die Aufteilung.
3. Gutschrift oder Guthaben mit einer §13b-Rechnung verrechnen: Steuer obendrauf statt herausgerechnet.
"""
from datetime import date
from decimal import Decimal

from api.forderungen import VerrechnenRequest, forderung_verrechnen
from api.rechnungen import (
    GutschriftVerrechnenRequest, ZahlungKorrigieren, create_rechnung, ersatzrechnung_erstellen,
    gutschrift_verrechnen, storno_rechnung, zahlung_korrigieren,
)
from api.schemas import StornoRequest
from api.schemas_rechnungen import RechnungCreate
from api.ustva import _berechne_kz
from database.models import Forderung, Journaleintrag, Kategorie, Rechnung
from test_aufteilung_617 import _pos
from test_gutschrift_aufteilung_617 import _alle, _gutschrift, _telefon
from test_verrechnungskonto_502 import _datev, db  # noqa: F401
from utils.verrechnungskonto import guthaben_anlegen

D = Decimal
TAG = date(2026, 3, 5)


def _guthaben(db, betrag):
    f = guthaben_anlegen(db, typ="lieferantenguthaben", betrag=D(betrag), partner_typ="lieferant",
                         partner_id=db.lieferant_id, partner_name="Telekom", notiz="", datum=TAG,
                         zahlungsart="Bank", konto_id=db.konto_id)
    db.commit()
    return f.id


def _rechnung_13b(db, prozent=None, sonderfall="13b_abs1", satz="19"):
    kat = Kategorie(name=f"RC {sonderfall}", kontenart="Aufwand", konto_skr03="4964", konto_skr04="6837", euer_zeile=60,
                    vorsteuer_prozent=100, ust_satz_standard=19, ust_sonderfall=sonderfall)
    db.add(kat)
    db.commit()
    r = create_rechnung(RechnungCreate(
        typ="eingang", datum=date(2026, 3, 1), ist_entwurf=False, lieferant_id=db.lieferant_id,
        kategorie_id=kat.id, externe_belegnr="INV-1", aufteilung_prozent=D(prozent) if prozent else None,
        positionen=[_pos("Software", "100.00", satz, kat.id)]), db)
    return db.get(Rechnung, r.id)


def _verrechnet(db):
    return [e for e in _alle(db) if e.zahlungsart == "Verrechnung" and not e.beschreibung.startswith("STORNO")]


def _werte(e):
    return (e.netto_betrag, e.ust_betrag, e.vorsteuer_betrag, e.brutto_betrag)


def test_guthaben_mit_aufgeteilter_rechnung(db):
    r = _telefon(db)  # 119 €, 20 % privat
    forderung_verrechnen(_guthaben(db, "59.50"), VerrechnenRequest(rechnung_id=r.id), db)
    haupt, teil = _verrechnet(db)
    assert _werte(haupt) == (D("40.00"), D("7.60"), D("7.60"), D("47.60"))
    assert _werte(teil) == (D("10.00"), D("1.90"), D("0"), D("11.90"))
    assert teil.kategorie.kontenart == "Privat" and teil.privatanteil_zu_id == haupt.id
    db.refresh(r)
    assert r.bezahlt_betrag == D("59.50") and r.zahlungsstatus == "teilweise"
    # DATEV: beide Teile gegen das Verrechnungskonto
    _, zeilen = _datev(db)
    assert {z[10] for z in zeilen} >= {haupt.belegnr, teil.belegnr}


def test_ruecknahme_oeffnet_das_ganze_guthaben(db):
    for voll in (True, False):  # einmal ganz, einmal nur zum Teil verbraucht
        r = _telefon(db, nr=f"T-{voll}")
        fid = _guthaben(db, "59.50" if voll else "200.00")
        forderung_verrechnen(fid, VerrechnenRequest(rechnung_id=r.id), db)
        assert db.get(Forderung, fid).status == ("ausgeglichen" if voll else "offen")
        if voll:
            e = db.query(Journaleintrag).filter_by(rechnung_id=r.id).order_by(Journaleintrag.id).first()
            zahlung_korrigieren(r.id, e.id, ZahlungKorrigieren(neues_datum=e.datum, neuer_betrag=D("0")), db)
        else:
            storno_rechnung(r.id, StornoRequest(grund="Fehler"), db)
        f = db.get(Forderung, fid)
        assert (f.status, f.betrag) == ("offen", D("59.50") if voll else D("200.00"))


def test_guthaben_mit_13b_rechnung(db):
    r = _rechnung_13b(db)
    assert r.brutto_gesamt == D("100.00")
    forderung_verrechnen(_guthaben(db, "100.00"), VerrechnenRequest(rechnung_id=r.id), db)
    (e,) = _verrechnet(db)
    assert _werte(e) == (D("100.00"), D("19.00"), D("19.00"), D("100.00"))
    assert (e.ust_sonderfall, e.konto_ust_skr03) == ("13b_abs1", "1787")
    kz, _ = _berechne_kz(e.datum, e.datum, db)
    assert (kz["kz_46"], kz["kz_47"], kz["kz_67"]) == (D("100.00"), D("19.00"), D("19.00"))
    assert kz["kz_66"] == 0


def test_guthaben_mit_13b_rechnung_und_privatanteil(db):
    r = _rechnung_13b(db, prozent="50")
    forderung_verrechnen(_guthaben(db, "100.00"), VerrechnenRequest(rechnung_id=r.id), db)
    haupt, teil = _verrechnet(db)
    assert _werte(haupt) == (D("50.00"), D("9.50"), D("9.50"), D("50.00"))
    assert _werte(teil) == (D("50.00"), D("9.50"), D("0"), D("50.00"))


def test_gutschrift_mit_13b_rechnung(db):
    alt = _rechnung_13b(db)
    gs = _gutschrift(db, alt)
    neu = _rechnung_13b(db, sonderfall="ig_erwerb")
    gutschrift_verrechnen(gs.id, GutschriftVerrechnenRequest(rechnung_id=neu.id), db)
    a, b = _verrechnet(db)
    assert _werte(a) == (D("-100.00"), D("-19.00"), D("-19.00"), D("-100.00"))
    assert _werte(b) == (D("100.00"), D("19.00"), D("19.00"), D("100.00"))
    assert (a.ust_sonderfall, b.ust_sonderfall, b.ist_ig_erwerb) == ("13b_abs1", "ig_erwerb", True)


def test_einfuhrumsatzsteuer_ist_der_betrag(db):
    r = _rechnung_13b(db, sonderfall="einfuhr_ust", satz="0")
    forderung_verrechnen(_guthaben(db, "100.00"), VerrechnenRequest(rechnung_id=r.id), db)
    (e,) = _verrechnet(db)
    assert _werte(e) == (D("0.00"), D("100.00"), D("100.00"), D("100.00"))


def test_korrigierte_rechnung_uebernimmt_aufteilung(db):
    ziel = db.query(Kategorie).filter_by(name="Büromaterial").one().id
    r = _telefon(db)
    r.aufteilung_kategorie_id = ziel
    db.commit()
    storno_rechnung(r.id, StornoRequest(grund="falsch"), db)
    neu = db.get(Rechnung, ersatzrechnung_erstellen(r.id, db).id)
    assert (neu.aufteilung_prozent, neu.aufteilung_kategorie_id) == (D("20"), ziel)
