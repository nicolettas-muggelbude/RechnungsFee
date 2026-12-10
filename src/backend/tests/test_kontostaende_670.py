"""
Issue #670 (Migration 226): Kontostände und Kontoblätter der Zahlungskonten. Anfangsbestand je Konto,
Buchungen ohne konto_id werden nur in der Auswertung über die Zahlungsart zugeordnet.
"""
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.konten import create_konto, get_kontoblatt, get_kontostaende, update_konto
from api.schemas import KontoCreate, KontoUpdate
from database.connection import Base
from database.models import Journaleintrag, Konto


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _buchung(db, datum, art, betrag, zahlungsart="Bank", konto_id=None, nr="J"):
    b = Decimal(betrag)
    db.add(Journaleintrag(
        datum=datum, belegnr=nr, beschreibung=nr, zahlungsart=zahlungsart, art=art,
        netto_betrag=b, ust_satz=Decimal("0"), ust_betrag=Decimal("0"), brutto_betrag=b,
        vorsteuerabzug=False, immutable=True, konto_id=konto_id,
    ))
    db.commit()


def _bank(db, name, iban, standard=False, **kw):
    return create_konto(KontoCreate(name=name, anbieter="Bank", kontoart="bank", iban=iban,
                                    ist_standard=standard, **kw), db)


def test_saldo_ab_stichtag_mit_standard_zuordnung(db):
    giro = _bank(db, "Giro", "DE89370400440532013000", standard=True,
                 anfangsbestand=Decimal("1000.00"), anfangsbestand_datum=date(2026, 1, 1))
    tages = _bank(db, "Tagesgeld", "DE02120300000000202051")
    _buchung(db, date(2025, 12, 31), "Einnahme", "500", nr="vor-stichtag")      # zählt nicht
    _buchung(db, date(2026, 1, 1), "Einnahme", "200", nr="am-stichtag")         # zählt
    _buchung(db, date(2026, 2, 1), "Ausgabe", "50", zahlungsart="Karte", nr="karte")
    _buchung(db, date(2026, 3, 1), "Einnahme", "300", konto_id=tages.id, nr="tagesgeld")
    _buchung(db, date(2026, 3, 2), "Ausgabe", "20", zahlungsart="Bar", nr="bar")  # Barkasse, nicht dabei

    staende = {k["name"]: k for k in get_kontostaende(db)["konten"]}
    assert staende["Giro"]["saldo"] == "1150.00"
    assert staende["Tagesgeld"]["saldo"] is None          # Anfangsbestand fehlt

    blatt = get_kontoblatt(giro.id, None, None, "json", db)
    assert [z["belegnr"] for z in blatt["zeilen"]] == ["am-stichtag", "karte"]
    assert blatt["anfangsstand"] == "1000.00" and blatt["endstand"] == "1150.00"
    assert {z["zugeordnet"] for z in blatt["zeilen"]} == {"standard"}

    # Zeitraum ab Februar: Vortrag aus Januar
    blatt = get_kontoblatt(giro.id, date(2026, 2, 1), None, "json", db)
    assert blatt["anfangsstand"] == "1200.00" and [z["saldo"] for z in blatt["zeilen"]] == ["1150.00"]

    blatt = get_kontoblatt(tages.id, None, None, "json", db)
    assert blatt["anfangsbestand_fehlt"] and blatt["zeilen"][0]["zugeordnet"] == "buchung"
    assert blatt["zeilen"][0]["saldo"] is None


def test_mehrdeutig_wird_nicht_zugeordnet(db):
    for i, k in enumerate(("a@x.de", "b@x.de")):
        create_konto(KontoCreate(name=f"PayPal {i}", anbieter="PayPal", kontoart="zahlungsdienstleister",
                                 kennung=k), db)
    _buchung(db, date(2026, 1, 5), "Einnahme", "10", zahlungsart="PayPal")
    assert get_kontostaende(db)["nicht_zugeordnet"] == 1


def test_anfangsbestand_nur_gemeinsam_und_entfernbar(db):
    giro = _bank(db, "Giro", "DE89370400440532013000")
    with pytest.raises(HTTPException):
        update_konto(giro.id, KontoUpdate(anfangsbestand=Decimal("5")), db)
    db.rollback()
    k = update_konto(giro.id, KontoUpdate(anfangsbestand=Decimal("5"), anfangsbestand_datum=date(2026, 1, 1)), db)
    assert k.anfangsbestand == Decimal("5.00")
    k = update_konto(giro.id, KontoUpdate(name="Giro neu"), db)          # ohne Feld: bleibt
    assert k.anfangsbestand == Decimal("5.00")
    k = update_konto(giro.id, KontoUpdate(anfangsbestand=None, anfangsbestand_datum=None), db)
    assert k.anfangsbestand is None and k.anfangsbestand_datum is None


def test_csv(db):
    giro = _bank(db, "Giro (Haupt)", "DE89370400440532013000", standard=True,
                 anfangsbestand=Decimal("10.00"), anfangsbestand_datum=date(2026, 1, 1))
    _buchung(db, date(2026, 1, 2), "Ausgabe", "2.5")
    r = get_kontoblatt(giro.id, None, None, "csv", db)
    inhalt = r.body.decode("utf-8-sig")
    assert "Anfangsbestand" in inhalt and "7,50" in inhalt
    assert 'Kontoblatt_Giro_Haupt.csv' in r.headers["content-disposition"]


def test_migration_226(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE konten (id INTEGER PRIMARY KEY, name TEXT)"))
        conn.execute(text("CREATE TABLE unternehmen (id INTEGER PRIMARY KEY)"))
        conn.execute(text("INSERT INTO unternehmen (id) VALUES (1)"))
        conn.execute(text("PRAGMA user_version = 225"))
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "_backup_datenbank", lambda: None)
    main._run_migrations()
    with engine.connect() as conn:
        spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(konten)"))}
        assert {"anfangsbestand", "anfangsbestand_datum"} <= spalten
        assert conn.execute(text("SELECT kontostaende_aktiv FROM unternehmen")).scalar() == 0
        assert conn.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
