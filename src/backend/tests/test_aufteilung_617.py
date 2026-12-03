"""
Issue #617 (wonsen): Aufteilung einer Ausgabe auf eine zweite Kategorie, verallgemeinert aus dem
privaten Anteil bei §13b (#503, test_13b_privatanteil_503.py).

- Bewirtungsbeleg mit 7 %, 19 % und steuerfreiem Trinkgeld: 30 % auf „Bewirtungskosten (nicht
  abzugsfähig)“, Steuersätze bleiben, Vorsteuer voll (Kategorie 100 %).
- Telefon 20 % privat: Privatentnahme ohne Vorsteuer, auch im Soll-Prinzip.
- Voreinstellung je Kategorie, Storno/Korrektur gemeinsam, Migration 215.
"""
import sqlite3
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import main
from api.journal import create_eintrag, storno_eintrag
from api.kategorien import delete_kategorie, update_aufteilung
from api.rechnungen import ZahlungKorrigieren, create_rechnung, zahlung_bar_erstellen, zahlung_korrigieren
from api.schemas import JournalEintragCreate, KategorieAufteilungUpdate, StornoRequest
from api.schemas_rechnungen import BarZahlungCreate, RechnungCreate, RechnungspositionCreate
from api.ustva import _berechne_kz
from database.connection import Base
from database.models import Journaleintrag, Kategorie, Lieferant, Rechnung, Unternehmen, VorsteuerAnspruch
from database.seed import STANDARD_KATEGORIEN

BEW = "Bewirtungskosten"
BEW_NA = "Bewirtungskosten (nicht abzugsfähig)"
TEL = "Telefon & Internet"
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
    lieferant = Lieferant(firmenname="Restaurant")
    s.add(lieferant)
    s.commit()
    s.lieferant_id = lieferant.id
    return s


@pytest.fixture
def db():
    s = _db()
    yield s
    s.close()


@pytest.fixture
def db_soll(monkeypatch):
    s = _db(cutover=date(2020, 1, 1), monkeypatch=monkeypatch)
    yield s
    s.close()


def _kat(db, name):
    return db.query(Kategorie).filter(Kategorie.name == name).one()


def _pos(text, netto, satz, kat_id):
    return RechnungspositionCreate(beschreibung=text, menge=Decimal("1"), netto=Decimal(netto),
                                   ust_satz=Decimal(satz), kategorie_id=kat_id)


def _bewirtung(db, prozent="30", ziel=BEW_NA) -> Rechnung:
    k = _kat(db, BEW).id
    resp = create_rechnung(RechnungCreate(
        typ="eingang", dokument_typ="Rechnung", datum=date(2026, 3, 1), ist_entwurf=False,
        lieferant_id=db.lieferant_id, kategorie_id=k, externe_belegnr="Bon 17",
        aufteilung_prozent=Decimal(prozent) if prozent else None,
        aufteilung_kategorie_id=_kat(db, ziel).id if ziel else None,
        # Bon 35,00 €: Essen 21,40 (7 %), Getränke 11,90 (19 %), Trinkgeld 1,70 (steuerfrei)
        positionen=[_pos("Essen", "20.00", "7", k), _pos("Getränke", "10.00", "19", k), _pos("Trinkgeld", "1.70", "0", k)],
    ), db)
    return db.query(Rechnung).filter(Rechnung.id == resp.id).one()


def _zahlen(db, r):
    zahlung_bar_erstellen(r.id, BarZahlungCreate(datum=ZAHLTAG, zahlungsart="Bank"), db)
    return db.query(Journaleintrag).filter(Journaleintrag.rechnung_id == r.id).order_by(Journaleintrag.id).all()


def _summe(eintraege, feld, kat_id=None):
    return sum((getattr(e, feld) for e in eintraege if kat_id is None or e.kategorie_id == kat_id), Decimal("0"))


# ---------------------------------------------------------------------------
# Bewirtung: 30 % nicht abzugsfähig
# ---------------------------------------------------------------------------

def test_bewirtung_jede_buchung_wird_30_70_geteilt(db):
    r = _bewirtung(db)
    assert r.brutto_gesamt == Decimal("35.00")
    eintraege = _zahlen(db, r)
    bew, na = _kat(db, BEW).id, _kat(db, BEW_NA).id

    # je Steuersatz ein Hauptteil und ein abgespaltener Teil
    assert len(eintraege) == 6
    assert _summe(eintraege, "brutto_betrag") == Decimal("35.00")
    assert _summe(eintraege, "brutto_betrag", na) == Decimal("10.50")
    assert _summe(eintraege, "brutto_betrag", bew) == Decimal("24.50")
    for teil in (e for e in eintraege if e.kategorie_id == na):
        haupt = next(e for e in eintraege if e.id == teil.privatanteil_zu_id)
        assert teil.ust_satz == haupt.ust_satz
        assert teil.vorsteuerabzug == haupt.vorsteuerabzug
        assert teil.vorsteuer_betrag == teil.ust_betrag        # Bewirtung: Vorsteuer voll
        assert teil.konto_skr03 == "4654"
    # Vorsteuer insgesamt unverändert: 1,40 (7 %) + 1,90 (19 %)
    assert _summe(eintraege, "vorsteuer_betrag") == Decimal("3.30")
    db.refresh(r)
    assert r.zahlungsstatus == "bezahlt"


def test_ohne_aufteilung_unveraendert(db):
    eintraege = _zahlen(db, _bewirtung(db, prozent=None, ziel=None))
    assert len(eintraege) == 3
    assert all(e.kategorie_id == _kat(db, BEW).id for e in eintraege)


# ---------------------------------------------------------------------------
# Telefon: 20 % privat
# ---------------------------------------------------------------------------

def _telefon(db, prozent="20", datum=date(2026, 3, 1)) -> Rechnung:
    k = _kat(db, TEL).id
    resp = create_rechnung(RechnungCreate(
        typ="eingang", dokument_typ="Rechnung", datum=datum, ist_entwurf=False,
        lieferant_id=db.lieferant_id, kategorie_id=k, externe_belegnr="T-3",
        aufteilung_prozent=Decimal(prozent),
        positionen=[RechnungspositionCreate(beschreibung="Mobilfunk", menge=Decimal("1"), netto=Decimal("50.00"),
                                            ust_satz=Decimal("19"), kategorie_id=k)],
    ), db)
    return db.query(Rechnung).filter(Rechnung.id == resp.id).one()


def test_telefon_privatanteil_ohne_vorsteuer(db):
    haupt, privat = _zahlen(db, _telefon(db))
    assert (haupt.brutto_betrag, haupt.ust_betrag, haupt.vorsteuer_betrag) == (
        Decimal("47.60"), Decimal("7.60"), Decimal("7.60"))
    assert privat.kategorie_id == _kat(db, "Privatentnahme").id
    assert (privat.brutto_betrag, privat.netto_betrag, privat.ust_betrag, privat.vorsteuer_betrag) == (
        Decimal("11.90"), Decimal("10.00"), Decimal("1.90"), Decimal("0.00"))
    assert (privat.vorsteuerabzug, privat.konto_ust_skr03, privat.ust_sonderfall) == (False, None, None)
    assert privat.beschreibung.startswith("Privater Anteil 20 %")
    kz, _ = _berechne_kz(date(2026, 3, 1), date(2026, 3, 31), db)
    assert kz["kz_66"] == Decimal("7.60")


def test_telefon_soll_prinzip_mindert_vorsteuer(db_soll):
    r = _telefon(db_soll)
    va = db_soll.query(VorsteuerAnspruch).filter(VorsteuerAnspruch.rechnung_id == r.id).one()
    assert (va.ust_betrag, va.vorsteuer_betrag) == (Decimal("9.50"), Decimal("7.60"))


def test_bewirtung_soll_prinzip_vorsteuer_voll(db_soll):
    r = _bewirtung(db_soll)
    va = db_soll.query(VorsteuerAnspruch).filter(VorsteuerAnspruch.rechnung_id == r.id).all()
    assert sum((v.vorsteuer_betrag for v in va), Decimal("0")) == Decimal("3.30")


def test_zahlung_korrigieren_normale_ausgabe_steuer_im_betrag(db):
    r = _telefon(db)
    haupt, _ = _zahlen(db, r)
    zahlung_korrigieren(r.id, haupt.id, ZahlungKorrigieren(neues_datum=date(2026, 4, 2)), db)
    neue = (db.query(Journaleintrag).filter(Journaleintrag.datum == date(2026, 4, 2))
            .order_by(Journaleintrag.id).all())
    assert len(neue) == 2
    assert (neue[0].brutto_betrag, neue[0].netto_betrag, neue[0].ust_betrag) == (
        Decimal("47.60"), Decimal("40.00"), Decimal("7.60"))
    assert (neue[1].brutto_betrag, neue[1].kategorie_id) == (Decimal("11.90"), _kat(db, "Privatentnahme").id)
    db.refresh(r)
    assert r.zahlungsstatus == "bezahlt"


def test_telefon_euer_nur_betrieblicher_teil(db):
    from api.euer import euer_berechnen
    _zahlen(db, _telefon(db))
    erg = euer_berechnen(jahr=2026, db=db)

    def zeile(nr):
        return sum((z.betrag for z in erg.zeilen if z.zeile == nr), Decimal("0"))
    # Vordruck 2026: Telefon Basiszeile 43 → 44, abziehbare Vorsteuer 57 → 58
    assert zeile(44) == Decimal("40.00")
    assert zeile(58) == Decimal("7.60")


def test_euer_bewirtung_nicht_abziehbar_nicht_in_der_summe(db):
    """Vordruck Zeile 63: Kz 165 (nicht abziehbar) nachrichtlich, nur Kz 175 in der Summe."""
    from api.euer import euer_berechnen
    _zahlen(db, _bewirtung(db))
    erg = euer_berechnen(jahr=2026, db=db)
    z64 = sum((z.betrag for z in erg.zeilen if z.zeile == 64), Decimal("0"))   # 2026: 63 → 64
    # Netto 31,70 € (Vorsteuer voll abziehbar), davon 30 % je Buchung: 6,00 + 3,00 + 0,51
    assert z64 == Decimal("22.19")
    assert erg.bewirtung_nicht_abziehbar == Decimal("9.51")
    assert erg.zeile_bewirtung == 64
    assert erg.summe_ausgaben == Decimal("22.19") + sum(
        (z.betrag for z in erg.zeilen if z.zeile == 58), Decimal("0"))   # + Vorsteuer Zeile 57 → 58


def test_bewirtung_voreinstellung_ab_werk(db):
    """Neuinstallation: seed_kategorien setzt die Voreinstellung, erneuter Start nicht wieder."""
    from database.seed import seed_kategorien
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    seed_kategorien(s)
    bew = s.query(Kategorie).filter(Kategorie.name == BEW).one()
    assert (bew.aufteilung_prozent, bew.aufteilung_kategorie_id) == (Decimal("30.00"), _kat(s, BEW_NA).id)
    bew.aufteilung_prozent, bew.aufteilung_kategorie_id = None, None   # bewusst entfernt
    s.commit()
    seed_kategorien(s)
    s.refresh(bew)
    assert bew.aufteilung_prozent is None
    s.close()


def test_migration_216_setzt_bewirtung_nur_ohne_eigene_voreinstellung(tmp_path, monkeypatch):
    pfad = str(tmp_path / "bestand.db")
    engine = create_engine(f"sqlite:///{pfad}")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    for k in STANDARD_KATEGORIEN:
        s.add(Kategorie(**k))
    s.add(Kategorie(name="Eigene Bewirtung", kontenart="Aufwand", ist_system=False,
                    vorsteuer_prozent=100, ust_satz_standard=19))
    s.commit()
    s.close()
    engine.dispose()
    con = sqlite3.connect(pfad)
    con.execute("PRAGMA user_version = 215")
    con.commit()
    con.close()

    monkeypatch.setattr(main, "engine", create_engine(f"sqlite:///{pfad}"))
    main._run_migrations()
    con = sqlite3.connect(pfad)
    p, ziel = con.execute("SELECT aufteilung_prozent, aufteilung_kategorie_id FROM kategorien WHERE name = ?",
                          (BEW,)).fetchone()
    na_id = con.execute("SELECT id FROM kategorien WHERE name = ?", (BEW_NA,)).fetchone()[0]
    con.close()
    assert (Decimal(str(p)), ziel) == (Decimal("30"), na_id)

    # eigene Voreinstellung bleibt: erneut auf 215 und mit anderem Wert
    con = sqlite3.connect(pfad)
    con.execute("UPDATE kategorien SET aufteilung_prozent = 50 WHERE name = ?", (BEW,))
    con.execute("PRAGMA user_version = 215")
    con.commit()
    con.close()
    main._run_migrations()
    con = sqlite3.connect(pfad)
    assert con.execute("SELECT aufteilung_prozent FROM kategorien WHERE name = ?", (BEW,)).fetchone()[0] == 50
    con.close()


def test_datev_steuerschluessel_der_teile(db):
    import asyncio
    from api.datev import datev_buchungsstapel
    _zahlen(db, _telefon(db))
    _zahlen(db, _bewirtung(db))
    response = datev_buchungsstapel(von=date(2026, 1, 1), bis=date(2026, 12, 31), mit_belegen=False, db=db)

    async def _lesen():
        return [t async for t in response.body_iterator]

    zeilen = [z.split(";") for z in b"".join(asyncio.run(_lesen())).decode("utf-8-sig").split("\r\n")[2:] if z]
    teile = db.query(Journaleintrag).filter(Journaleintrag.privatanteil_zu_id.isnot(None)).all()
    for teil in teile:
        z = next(z for z in zeilen if z[10] == teil.belegnr)
        if teil.kategorie.kontenart == "Privat":
            assert (z[6], z[8]) == ("1800", "")          # Privatentnahme brutto, ohne Vorsteuer
        else:
            assert z[6] == "4654"
            assert z[8] == {7: "8", 19: "9", 0: ""}[int(teil.ust_satz)]


# ---------------------------------------------------------------------------
# Journal
# ---------------------------------------------------------------------------

def test_journal_aufteilung_und_storno(db):
    e = create_eintrag(JournalEintragCreate(
        datum=ZAHLTAG, beschreibung="Geschäftsessen", kategorie_id=_kat(db, BEW).id, zahlungsart="Bank",
        art="Ausgabe", brutto_betrag=Decimal("119.00"), ust_satz=Decimal("19"), vorsteuerabzug=True,
        aufteilung_prozent=Decimal("30"), aufteilung_kategorie_id=_kat(db, BEW_NA).id,
    ), db)
    teil = db.query(Journaleintrag).filter(Journaleintrag.privatanteil_zu_id == e.id).one()
    assert (e.brutto_betrag, teil.brutto_betrag) == (Decimal("83.30"), Decimal("35.70"))
    assert (teil.kategorie_id, teil.vorsteuer_betrag) == (_kat(db, BEW_NA).id, Decimal("5.70"))

    storno_eintrag(e.id, StornoRequest(grund="Fehler"), db)
    alle = db.query(Journaleintrag).all()
    assert len(alle) == 4   # beide Teile storniert
    saldo = sum(((e.brutto_betrag if e.art == "Ausgabe" else -e.brutto_betrag) for e in alle), Decimal("0"))
    assert saldo == Decimal("0")


def test_journal_ziel_muss_ausgabekategorie_sein(db):
    with pytest.raises(HTTPException) as exc:
        create_eintrag(JournalEintragCreate(
            datum=ZAHLTAG, beschreibung="x", kategorie_id=_kat(db, BEW).id, zahlungsart="Bank",
            art="Ausgabe", brutto_betrag=Decimal("10"), ust_satz=Decimal("19"), vorsteuerabzug=True,
            aufteilung_prozent=Decimal("30"), aufteilung_kategorie_id=_kat(db, "Betriebseinnahmen").id,
        ), db)
    assert exc.value.status_code == 422


# ---------------------------------------------------------------------------
# Voreinstellung je Kategorie
# ---------------------------------------------------------------------------

def test_voreinstellung_auch_fuer_systemkategorie(db):
    bew, na = _kat(db, BEW), _kat(db, BEW_NA)
    k = update_aufteilung(bew.id, KategorieAufteilungUpdate(aufteilung_prozent=Decimal("30"),
                                                            aufteilung_kategorie_id=na.id), db)
    assert (k.aufteilung_prozent, k.aufteilung_kategorie_id) == (Decimal("30.00"), na.id)
    k = update_aufteilung(bew.id, KategorieAufteilungUpdate(aufteilung_prozent=Decimal("0")), db)
    assert (k.aufteilung_prozent, k.aufteilung_kategorie_id) == (None, None)


def test_voreinstellung_pruefungen(db):
    bew = _kat(db, BEW)
    with pytest.raises(HTTPException):   # nicht auf sich selbst
        update_aufteilung(bew.id, KategorieAufteilungUpdate(aufteilung_prozent=Decimal("30"),
                                                            aufteilung_kategorie_id=bew.id), db)
    with pytest.raises(HTTPException):   # nur Ausgabekategorien
        update_aufteilung(_kat(db, "Betriebseinnahmen").id, KategorieAufteilungUpdate(
            aufteilung_prozent=Decimal("30")), db)


def test_geloeschte_zielkategorie_raeumt_voreinstellung_ab(db):
    ziel = Kategorie(name="Eigene", kontenart="Aufwand", ist_system=False, vorsteuer_prozent=100, ust_satz_standard=19)
    db.add(ziel)
    db.commit()
    bew = _kat(db, BEW)
    update_aufteilung(bew.id, KategorieAufteilungUpdate(aufteilung_prozent=Decimal("10"),
                                                        aufteilung_kategorie_id=ziel.id), db)
    delete_kategorie(ziel.id, db)
    db.refresh(bew)
    assert (bew.aufteilung_prozent, bew.aufteilung_kategorie_id) == (None, None)


# ---------------------------------------------------------------------------
# Migration 215
# ---------------------------------------------------------------------------

def test_migration_215_benennt_privatanteil_um(tmp_path, monkeypatch):
    pfad = str(tmp_path / "bestand.db")
    engine = create_engine(f"sqlite:///{pfad}")
    Base.metadata.create_all(engine)
    engine.dispose()
    con = sqlite3.connect(pfad)
    con.execute("ALTER TABLE rechnungen DROP COLUMN aufteilung_kategorie_id")
    con.execute("ALTER TABLE rechnungen RENAME COLUMN aufteilung_prozent TO privatanteil_prozent")
    con.execute("ALTER TABLE kategorien DROP COLUMN aufteilung_prozent")
    con.execute("ALTER TABLE kategorien DROP COLUMN aufteilung_kategorie_id")
    con.execute("PRAGMA user_version = 214")
    con.commit()
    con.close()

    monkeypatch.setattr(main, "engine", create_engine(f"sqlite:///{pfad}"))
    main._run_migrations()
    main._run_migrations()

    con = sqlite3.connect(pfad)
    r = {z[1] for z in con.execute("PRAGMA table_info(rechnungen)")}
    k = {z[1] for z in con.execute("PRAGMA table_info(kategorien)")}
    version = con.execute("PRAGMA user_version").fetchone()[0]
    con.close()
    assert {"aufteilung_prozent", "aufteilung_kategorie_id"} <= r and "privatanteil_prozent" not in r
    assert {"aufteilung_prozent", "aufteilung_kategorie_id"} <= k
    assert version == main.SCHEMA_VERSION
