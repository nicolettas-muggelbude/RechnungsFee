"""Issue #686 (pstirnberg): eine Bank-Zahlung auf mehrere offene Rechnungen buchen, mit Erkennung
von Skonto je Rechnung (alle, keine oder einige), Verteilung nach Rechnungsdatum und Storno, das die
Transaktion erst freigibt, wenn keine ihrer Zahlungen mehr gilt."""
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.bank_import import (
    SammelRequest, _sammel_verteilung, abgleich_transaktion, buche_sammel, get_transaktionen, sammel_vorschau,
)
from api.rechnungen import ZahlungKorrigieren, create_rechnung, finalisiere_rechnung, zahlung_korrigieren
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate
from database.connection import Base
from database.models import (
    BankImport, BankTemplate, BankTransaktion, BankTransaktionRechnung, Journaleintrag, Konto, Kunde, Rechnung,
    Unternehmen,
)
from database.seed import seed_kategorien, seed_nummernkreise, seed_ust_saetze

D = Decimal


# --- Verteilung (ohne Datenbank) --------------------------------------------------------------

def _r(id_, brutto, datum=date(2026, 3, 1), skonto=None, bezahlt="0"):
    return Rechnung(id=id_, rechnungsnummer=f"RE-{id_}", datum=datum, brutto_gesamt=D(brutto),
                    bezahlt_betrag=D(bezahlt), dokument_typ="Rechnung",
                    skonto_prozent=D(skonto) if skonto else None, skonto_tage=10 if skonto else None)


TAG = date(2026, 3, 5)


def _betraege(v):
    return [(p.rechnungsnummer, p.betrag, p.skonto) for p in v.positionen]


def test_voll_ohne_skonto():
    v = _sammel_verteilung([_r(2, "200"), _r(1, "100")], D("300"), TAG)
    assert v.fall == "voll" and _betraege(v) == [("RE-1", D("100"), False), ("RE-2", D("200"), False)]


def test_alle_mit_skonto():
    v = _sammel_verteilung([_r(1, "100", skonto="2"), _r(2, "200", skonto="2")], D("294"), TAG)
    assert v.fall == "skonto" and _betraege(v) == [("RE-1", D("98.00"), True), ("RE-2", D("196.00"), True)]


def test_skonto_nur_bei_einer():
    v = _sammel_verteilung([_r(1, "100", skonto="2"), _r(2, "200", skonto="2")], D("298"), TAG)
    assert v.fall == "teilweise_skonto"
    assert _betraege(v) == [("RE-1", D("98.00"), True), ("RE-2", D("200"), False)]
    assert "nur bei RE-1" in v.text


def test_volle_summe_trotz_skonto_moeglich():
    v = _sammel_verteilung([_r(1, "100", skonto="2"), _r(2, "200")], D("300"), TAG)
    assert v.fall == "voll" and not any(p.skonto for p in v.positionen)


def test_skontofrist_abgelaufen():
    v = _sammel_verteilung([_r(1, "100", skonto="2"), _r(2, "200", skonto="2")], D("294"), date(2026, 4, 1))
    assert v.fall == "verteilt" and not any(p.skonto for p in v.positionen)


def test_mehrdeutig_ohne_skonto_verteilt():
    v = _sammel_verteilung([_r(1, "100", skonto="2"), _r(2, "100", skonto="2", datum=date(2026, 3, 2))],
                           D("198"), TAG)
    assert v.fall == "verteilt" and "mehrere Kombinationen" in v.text
    assert _betraege(v) == [("RE-1", D("100"), False), ("RE-2", D("98"), False)]


def test_unterzahlung_juengste_bleibt_offen():
    v = _sammel_verteilung([_r(1, "100"), _r(2, "200", datum=date(2026, 3, 2)), _r(3, "50", datum=date(2026, 3, 3))],
                           D("250"), TAG)
    assert _betraege(v) == [("RE-1", D("100"), False), ("RE-2", D("150"), False), ("RE-3", D("0"), False)]
    assert "RE-2 (50,00 €)" in v.text and "RE-3 (50,00 €)" in v.text


def test_ueberzahlung_rest():
    v = _sammel_verteilung([_r(1, "100"), _r(2, "200")], D("350"), TAG)
    assert v.ueberschuss == D("50") and "50,00 €" in v.text


def test_angezahlte_rechnung_ohne_skonto():
    v = _sammel_verteilung([_r(1, "100", skonto="2", bezahlt="50"), _r(2, "200")], D("250"), TAG)
    assert v.fall == "voll"


# --- Buchen und Storno ------------------------------------------------------------------------

@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Test GmbH", strasse="Weg", hausnummer="1", plz="12345", ort="Ort",
                      ist_kleinunternehmer=False))
    s.commit()
    seed_kategorien(s)
    seed_nummernkreise(s)
    seed_ust_saetze(s)
    konto = Konto(name="Giro", anbieter="Bank")
    s.add(konto)
    s.add(Kunde(firmenname="Kunde AG", strasse="Str", hausnummer="2", plz="12345", ort="Ort", kundennummer="K-1"))
    s.add(BankTemplate(id="t", name="Test", bank="Bank", format="Standard", column_mapping="{}"))
    s.flush()
    imp = BankImport(konto_id=konto.id, template_id="t", dateiname="test.csv")
    s.add(imp)
    s.commit()
    s.konto_id, s.import_id = konto.id, imp.id
    yield s
    s.close()


def _rechnung(db, netto, tag=10, skonto=None) -> Rechnung:
    r = create_rechnung(RechnungCreate(
        typ="ausgang", datum=date(2026, 3, tag), kunde_id=db.query(Kunde).one().id,
        positionen=[RechnungspositionCreate(beschreibung="Leistung", netto=D(netto), ust_satz=D("19"))],
        skonto_prozent=D(skonto) if skonto else None, skonto_tage=14 if skonto else None,
    ), db)
    finalisiere_rechnung(r.id, db)
    return db.query(Rechnung).filter(Rechnung.id == r.id).one()


def _tx(db, betrag) -> BankTransaktion:
    tx = BankTransaktion(konto_id=db.konto_id, import_id=db.import_id, datum=date(2026, 3, 20),
                         betrag=D(betrag), partner_name="Kunde AG", verwendungszweck="Sammelzahlung")
    db.add(tx)
    db.commit()
    return tx


def test_sammelzahlung_mit_skonto_buchen_und_stornieren(db):
    a = _rechnung(db, "100", tag=10, skonto="2")    # 119,00 → mit Skonto 116,62
    b = _rechnung(db, "200", tag=12)                # 238,00
    tx = _tx(db, "354.62")

    vorschlaege = {v.rechnung_id: v for v in abgleich_transaktion(tx.id, db)}
    assert vorschlaege[a.id].skonto_betrag == D("116.62") and vorschlaege[a.id].sammel_moeglich
    assert vorschlaege[b.id].skonto_betrag is None

    vorschau = sammel_vorschau(tx.id, SammelRequest(rechnung_ids=[b.id, a.id]), db)
    assert vorschau.fall == "skonto"
    assert db.query(Journaleintrag).count() == 0          # Vorschau bucht nichts

    resp = buche_sammel(tx.id, SammelRequest(rechnung_ids=[b.id, a.id]), db)
    db.refresh(a)
    db.refresh(b)
    assert a.zahlungsstatus == "bezahlt" and b.zahlungsstatus == "bezahlt"
    assert resp.rechnung_info.rechnungsnummer == a.rechnungsnummer   # älteste zuerst
    assert resp.weitere_rechnungen == [b.rechnungsnummer]
    zeilen = db.query(BankTransaktionRechnung).order_by(BankTransaktionRechnung.id).all()
    assert [(z.rechnung_id, z.betrag, z.skonto) for z in zeilen] == [(a.id, D("116.62"), True), (b.id, D("238.00"), False)]
    db.refresh(tx)
    assert tx.journal_id == zeilen[0].journal_id and tx.rechnung_id == a.id

    liste = get_transaktionen(db.konto_id, db=db).transaktionen
    assert liste[0].weitere_rechnungen == [b.rechnungsnummer]

    # Zahlung von A zurücknehmen: Transaktion bleibt gebucht, zeigt auf B
    zahlung_korrigieren(a.id, zeilen[0].journal_id, ZahlungKorrigieren(neues_datum=date(2026, 3, 20),
                                                                      neuer_betrag=D("0")), db)
    db.refresh(tx)
    assert tx.journal_id == zeilen[1].journal_id and tx.rechnung_id == b.id
    with pytest.raises(HTTPException) as e:
        buche_sammel(tx.id, SammelRequest(rechnung_ids=[a.id, b.id]), db)
    assert e.value.detail == "bereits_gebucht"

    # auch B zurücknehmen: Transaktion wieder offen, Zuordnungen weg
    zahlung_korrigieren(b.id, zeilen[1].journal_id, ZahlungKorrigieren(neues_datum=date(2026, 3, 20),
                                                                      neuer_betrag=D("0")), db)
    db.refresh(tx)
    assert tx.journal_id is None
    assert db.query(BankTransaktionRechnung).count() == 0


def test_korrektur_haengt_zuordnung_um(db):
    a = _rechnung(db, "100", tag=10)
    b = _rechnung(db, "100", tag=11)
    tx = _tx(db, "238.00")
    buche_sammel(tx.id, SammelRequest(rechnung_ids=[a.id, b.id]), db)
    z_b = db.query(BankTransaktionRechnung).filter_by(rechnung_id=b.id).one()
    alt = z_b.journal_id
    zahlung_korrigieren(b.id, alt, ZahlungKorrigieren(neues_datum=date(2026, 3, 21)), db)
    db.refresh(z_b)
    assert z_b.journal_id not in (None, alt)


def test_ueberzahlung_wird_kundenguthaben(db):
    a = _rechnung(db, "100", tag=10)
    b = _rechnung(db, "100", tag=11)
    tx = _tx(db, "250.00")
    resp = buche_sammel(tx.id, SammelRequest(rechnung_ids=[a.id, b.id]), db)
    assert resp.forderung_id is not None


def test_ungueltige_auswahl(db):
    a = _rechnung(db, "100")
    tx = _tx(db, "119.00")
    with pytest.raises(HTTPException) as e:
        buche_sammel(tx.id, SammelRequest(rechnung_ids=[a.id]), db)
    assert e.value.status_code == 422
    with pytest.raises(HTTPException) as e:
        buche_sammel(tx.id, SammelRequest(rechnung_ids=[a.id, 9999]), db)
    assert e.value.status_code == 409


# --- Migration --------------------------------------------------------------------------------

def test_migration_230(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    with eng.connect() as con:
        con.execute(text("CREATE TABLE unternehmen (id INTEGER PRIMARY KEY, firmenname TEXT)"))
        con.execute(text("PRAGMA user_version = 229"))
        con.commit()
    main._run_migrations()
    main._run_migrations()
    with eng.connect() as con:
        spalten = {r[1] for r in con.execute(text("PRAGMA table_info(bank_transaktion_rechnungen)"))}
        assert {"transaktion_id", "rechnung_id", "journal_id", "betrag", "skonto"} <= spalten
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
