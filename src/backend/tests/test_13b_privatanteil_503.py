"""
Issue #503: Reverse Charge (§13b UStG) mit privatem Anteil.

Davids Fall: 18 € netto EU-Dienstleistung, 50 % privat. Steuer voll (§ 13b Abs. 5 UStG:
KZ 46 18,00 / KZ 47 3,42), Vorsteuer nur betrieblich (KZ 67 1,71). EÜR: 9 € Betriebsausgabe,
privater Netto-Teil Privatentnahme, seine Steuer (1,71 €) in Zeile 17 - Ergebnis wie der Weg
über die unentgeltliche Wertabgabe.
"""
import asyncio
from datetime import date
from decimal import Decimal
from urllib.parse import unquote

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.bank_import import BuchungsRequest, buche_transaktion
from api.datev import datev_buchungsstapel
from api.euer import _euer_ust_beitraege, euer_berechnen
from api.journal import create_eintrag, storno_eintrag, update_eintrag
from api.rechnungen import ZahlungKorrigieren, create_rechnung, storno_rechnung, zahlung_bar_erstellen, zahlung_korrigieren
from api.schemas import JournalEintragCreate, StornoRequest
from api.schemas_rechnungen import BarZahlungCreate, RechnungCreate, RechnungspositionCreate
from api.ustva import _berechne_kz
from database.connection import Base
from database.models import (
    BankImport, BankTemplate, BankTransaktion, Journaleintrag, Kategorie, Konto, Lieferant, Rechnung,
    Unternehmen, VorsteuerAnspruch,
)
from database.seed import STANDARD_KATEGORIEN
from utils.privatanteil_13b import privatanteil_normalisieren

EU_DL = "EU-Dienstleistungen (§13b Abs. 1)"
ZAHLTAG = date(2026, 3, 10)


def _db(cutover=None, monkeypatch=None):
    if cutover is not None:
        import api.rechnungen as r_api
        import api.ustva as u_api
        monkeypatch.setattr(r_api, "CUTOVER_DATUM_VORSTEUER", cutover)
        monkeypatch.setattr(u_api, "CUTOVER_DATUM_VORSTEUER", cutover)
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Test GmbH", strasse="Teststr.", hausnummer="1", plz="12345", ort="Testort",
                      kontenrahmen="SKR03", ist_kleinunternehmer=False))
    for k in STANDARD_KATEGORIEN:
        s.add(Kategorie(**k))
    s.add(Kategorie(name=EU_DL, kontenart="Aufwand", konto_skr03="3123", konto_skr04="5923", euer_zeile=60,
                    vorsteuer_prozent=100, ust_satz_standard=19, ust_sonderfall="13b_abs1"))
    konto = Konto(name="Geschäftskonto", anbieter="Testbank", datev_kontonummer="1210")
    lieferant = Lieferant(firmenname="Software Ltd.")
    s.add_all([konto, lieferant, BankTemplate(id="CAMT_XML", name="CAMT", bank="T", format="CAMT", column_mapping="{}")])
    s.flush()
    imp = BankImport(konto_id=konto.id, template_id="CAMT_XML", dateiname="t.xml")
    s.add(imp)
    s.commit()
    s.konto_id, s.import_id, s.lieferant_id = konto.id, imp.id, lieferant.id
    return s


@pytest.fixture
def db():
    """Rechnungsdatum vor dem Soll-Stichtag: Vorsteuer/KZ aus der Zahlung (Journal)."""
    s = _db()
    yield s
    s.close()


@pytest.fixture
def db_soll(monkeypatch):
    """Soll-Prinzip aktiv: KZ 46/47/67 aus dem Vorsteuer-Anspruch beim Finalisieren."""
    s = _db(cutover=date(2020, 1, 1), monkeypatch=monkeypatch)
    yield s
    s.close()


def _kat(db, name):
    return db.query(Kategorie).filter(Kategorie.name == name).one()


def _rechnung(db, privat="50", datum=date(2026, 3, 1)) -> Rechnung:
    resp = create_rechnung(RechnungCreate(
        typ="eingang", dokument_typ="Rechnung", datum=datum, ist_entwurf=False,
        lieferant_id=db.lieferant_id, kategorie_id=_kat(db, EU_DL).id, externe_belegnr="INV-1",
        privatanteil_prozent=Decimal(privat) if privat else None,
        positionen=[RechnungspositionCreate(beschreibung="Software-Abo", menge=Decimal("1"), netto=Decimal("18.00"),
                                            ust_satz=Decimal("19"), kategorie_id=_kat(db, EU_DL).id)],
    ), db)
    return db.query(Rechnung).filter(Rechnung.id == resp.id).one()


def _zahlung(db, r):
    zahlung_bar_erstellen(r.id, BarZahlungCreate(datum=ZAHLTAG, zahlungsart="Bank"), db)
    eintraege = db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id).order_by(Journaleintrag.id).all()
    return eintraege


def _kz(db, von=date(2026, 3, 1), bis=date(2026, 3, 31)):
    kz, _ = _berechne_kz(von, bis, db)
    return kz["kz_46"], kz["kz_47"], kz["kz_67"]


def _euer_zeile(db, nr):
    # Vordruck 2026: Basiszeile 60 (Sonstige Betriebsausgaben) steht dort in Zeile 61
    erg = euer_berechnen(jahr=2026, db=db)
    return sum((z.betrag for z in erg.zeilen if z.zeile == nr), Decimal("0"))


# ---------------------------------------------------------------------------
# Rechnung + Zahlung
# ---------------------------------------------------------------------------

def test_zahlung_wird_in_betrieblichen_und_privaten_teil_aufgeteilt(db):
    r = _rechnung(db)
    assert r.privatanteil_prozent == Decimal("50.00")
    betr, priv = _zahlung(db, r)

    assert (betr.netto_betrag, betr.ust_betrag, betr.vorsteuer_betrag) == (Decimal("9.00"), Decimal("1.71"), Decimal("1.71"))
    assert betr.kategorie_id == _kat(db, EU_DL).id
    assert priv.kategorie_id == _kat(db, "Privatentnahme").id
    assert (priv.netto_betrag, priv.brutto_betrag, priv.ust_betrag, priv.vorsteuer_betrag) == (
        Decimal("9.00"), Decimal("9.00"), Decimal("1.71"), Decimal("0.00"))
    assert (priv.ust_sonderfall, priv.vorsteuerabzug, priv.privatanteil_zu_id) == ("13b_abs1", False, betr.id)
    db.refresh(r)
    assert r.zahlungsstatus == "bezahlt"


def test_ustva_steuer_voll_vorsteuer_anteilig_aus_der_zahlung(db):
    r = _rechnung(db)
    _zahlung(db, r)
    assert _kz(db) == (Decimal("18.00"), Decimal("3.42"), Decimal("1.71"))


def test_ustva_soll_prinzip_aus_dem_vorsteuer_anspruch(db_soll):
    r = _rechnung(db_soll)
    va = db_soll.query(VorsteuerAnspruch).filter(VorsteuerAnspruch.rechnung_id == r.id).one()
    assert (va.netto_betrag, va.ust_betrag, va.vorsteuer_betrag) == (Decimal("18.00"), Decimal("3.42"), Decimal("1.71"))
    _zahlung(db_soll, r)   # Zahlung zählt hier nicht noch einmal
    assert _kz(db_soll) == (Decimal("18.00"), Decimal("3.42"), Decimal("1.71"))


def test_euer_betriebsausgabe_nur_betrieblich_und_steuer_privat_in_zeile_17(db):
    r = _rechnung(db)
    _zahlung(db, r)
    assert _euer_zeile(db, 61) == Decimal("9.00")
    assert _euer_zeile(db, 17) == Decimal("1.71")
    assert _euer_zeile(db, 57) == Decimal("0")   # Reverse Charge: Vorsteuer neutral


def test_ohne_privatanteil_unveraendert(db):
    r = _rechnung(db, privat=None)
    eintraege = _zahlung(db, r)
    assert len(eintraege) == 1
    assert (eintraege[0].netto_betrag, eintraege[0].ust_betrag, eintraege[0].vorsteuer_betrag) == (
        Decimal("18.00"), Decimal("3.42"), Decimal("3.42"))
    assert _kz(db) == (Decimal("18.00"), Decimal("3.42"), Decimal("3.42"))


def test_bank_import_teilt_ebenfalls_auf(db):
    r = _rechnung(db)
    tx = BankTransaktion(konto_id=db.konto_id, import_id=db.import_id, datum=ZAHLTAG, betrag=Decimal("-18.00"),
                         partner_name="Software Ltd.", verwendungszweck="INV-1", ist_geschaeftlich=True)
    db.add(tx)
    db.commit()
    buche_transaktion(tx.id, BuchungsRequest(rechnung_id=r.id), db)

    eintraege = db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id).order_by(Journaleintrag.id).all()
    assert len(eintraege) == 2
    db.refresh(tx)
    assert tx.journal_id == eintraege[0].id
    assert all(e.konto_id == db.konto_id for e in eintraege)


# ---------------------------------------------------------------------------
# Storno und Korrektur - beide Teile gemeinsam
# ---------------------------------------------------------------------------

def test_storno_der_rechnung_storniert_beide_teile(db):
    r = _rechnung(db)
    _zahlung(db, r)
    storno_rechnung(r.id, StornoRequest(grund="Fehler"), db)
    assert _kz(db) == (Decimal("0.00"), Decimal("0.00"), Decimal("0.00"))
    assert _euer_zeile(db, 61) == Decimal("0")
    assert _euer_zeile(db, 17) == Decimal("0")


def test_zahlung_zuruecknehmen_trifft_beide_teile(db):
    r = _rechnung(db)
    betr, priv = _zahlung(db, r)
    zahlung_korrigieren(r.id, priv.id, ZahlungKorrigieren(neues_datum=ZAHLTAG, neuer_betrag=Decimal("0")), db)

    db.refresh(r)
    assert r.zahlungsstatus == "offen"
    assert _kz(db) == (Decimal("0.00"), Decimal("0.00"), Decimal("0.00"))


def test_zahlung_korrigieren_datum_bucht_beide_teile_neu(db):
    r = _rechnung(db)
    betr, _ = _zahlung(db, r)
    neu_datum = date(2026, 4, 2)
    zahlung_korrigieren(r.id, betr.id, ZahlungKorrigieren(neues_datum=neu_datum), db)

    assert _kz(db) == (Decimal("0.00"), Decimal("0.00"), Decimal("0.00"))
    assert _kz(db, date(2026, 4, 1), date(2026, 4, 30)) == (Decimal("18.00"), Decimal("3.42"), Decimal("1.71"))
    neue = db.query(Journaleintrag).filter(Journaleintrag.datum == neu_datum).order_by(Journaleintrag.id).all()
    assert len(neue) == 2 and neue[1].privatanteil_zu_id == neue[0].id
    db.refresh(r)
    assert r.zahlungsstatus == "bezahlt"


def test_korrektur_reverse_charge_betrag_rechnet_steuer_obendrauf(db):
    """Nebenfund: bisher wurde die Steuer aus dem neuen Betrag herausgerechnet."""
    r = _rechnung(db, privat=None)
    (e,) = _zahlung(db, r)
    zahlung_korrigieren(r.id, e.id, ZahlungKorrigieren(neues_datum=ZAHLTAG, neuer_betrag=Decimal("10.00")), db)
    neu = db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id).order_by(Journaleintrag.id.desc()).first()
    assert (neu.netto_betrag, neu.brutto_betrag, neu.ust_betrag) == (Decimal("10.00"), Decimal("10.00"), Decimal("1.90"))


# ---------------------------------------------------------------------------
# Direkte Journalbuchung
# ---------------------------------------------------------------------------

def _journal(db, privat="50"):
    return create_eintrag(JournalEintragCreate(
        datum=ZAHLTAG, beschreibung="Google Ads", kategorie_id=_kat(db, EU_DL).id, zahlungsart="Bank",
        art="Ausgabe", brutto_betrag=Decimal("18.00"), ust_satz=Decimal("19"), vorsteuerabzug=True,
        ust_sonderfall="13b_abs1", privatanteil_prozent=Decimal(privat),
    ), db)


def test_journalbuchung_mit_privatanteil(db):
    _journal(db)
    assert _kz(db) == (Decimal("18.00"), Decimal("3.42"), Decimal("1.71"))
    assert _euer_zeile(db, 61) == Decimal("9.00")
    assert _euer_zeile(db, 17) == Decimal("1.71")


def test_journal_storno_storniert_beide_teile(db):
    e = _journal(db)
    storno_eintrag(e.id, StornoRequest(grund="Fehler"), db)
    assert _kz(db) == (Decimal("0.00"), Decimal("0.00"), Decimal("0.00"))
    assert _euer_zeile(db, 17) == Decimal("0")


def test_journal_bearbeiten_eines_teils_gesperrt(db):
    e = _journal(db)
    with pytest.raises(HTTPException) as exc:
        update_eintrag(e.id, JournalEintragCreate(
            datum=ZAHLTAG, beschreibung="x", kategorie_id=_kat(db, EU_DL).id, zahlungsart="Bank",
            art="Ausgabe", brutto_betrag=Decimal("20.00"), ust_satz=Decimal("19"), ust_sonderfall="13b_abs1",
        ), db)
    assert exc.value.status_code == 409


# ---------------------------------------------------------------------------
# DATEV (vorläufig) und Eingaben
# ---------------------------------------------------------------------------

def _datev(db):
    response = datev_buchungsstapel(von=date(2026, 1, 1), bis=date(2026, 12, 31), mit_belegen=False, db=db)

    async def _lesen():
        return [t async for t in response.body_iterator]

    zeilen = [z.split(";") for z in b"".join(asyncio.run(_lesen())).decode("utf-8-sig").split("\r\n")[2:]]
    return response, zeilen


def test_datev_betrieblich_bu_94_privat_bu_95(db):
    """BU 94 = §13b mit Vorsteuerabzug, BU 95 = ohne (DATEV-Kontenrahmen 2026, Fußnote 21)."""
    r = _rechnung(db)
    betr, priv = _zahlung(db, r)
    response, zeilen = _datev(db)
    zb = next(z for z in zeilen if z[10] == betr.belegnr)
    zp = next(z for z in zeilen if z[10] == priv.belegnr)
    assert (zb[0], zb[6], zb[7], zb[8]) == ("9,00", "3123", "1210", "94")
    assert (zp[0], zp[6], zp[7], zp[8]) == ("9,00", "1800", "1210", "95")
    assert response.headers["X-Datev-13b-Privat"] == ""


def test_datev_privater_teil_mit_7_prozent_ohne_bu_mit_hinweis(db):
    e = create_eintrag(JournalEintragCreate(
        datum=ZAHLTAG, beschreibung="Bauleistung", kategorie_id=_kat(db, EU_DL).id, zahlungsart="Bank",
        art="Ausgabe", brutto_betrag=Decimal("100.00"), ust_satz=Decimal("7"), vorsteuerabzug=True,
        ust_sonderfall="13b_abs2", privatanteil_prozent=Decimal("50"),
    ), db)
    priv = db.query(Journaleintrag).filter(Journaleintrag.privatanteil_zu_id == e.id).one()
    response, zeilen = _datev(db)
    assert next(z for z in zeilen if z[10] == priv.belegnr)[8] == ""
    assert unquote(response.headers["X-Datev-13b-Privat"]) == f"3,50 € ({priv.belegnr} vom 10.03.2026)"


def test_privatanteil_eingaben():
    assert privatanteil_normalisieren("eingang", Decimal("0")) is None
    assert privatanteil_normalisieren("ausgang", Decimal("50")) is None
    assert privatanteil_normalisieren("Ausgabe", Decimal("33.333")) == Decimal("33.33")
    with pytest.raises(HTTPException):
        privatanteil_normalisieren("eingang", Decimal("100"))


def test_euer_ust_beitrag_nur_fuer_privaten_13b_teil(db):
    r = _rechnung(db)
    betr, priv = _zahlung(db, r)
    assert _euer_ust_beitraege(betr) == []
    assert _euer_ust_beitraege(priv) == [(17, "Umsatzsteuer", Decimal("1.71"))]
