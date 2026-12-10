"""Issue #647 Stufe 1: helloCash-Anbindung – Opt-in, Token im Schlüsselbund, Kontoart „kasse“
(POS-Kasse neben der Barkasse) mit DATEV-Nebenkasse, Verbindungstest."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api import hellocash as hc_api
from api.datev import _gegenkonto
from api.konten import create_konto
from api.schemas import KontoCreate
from database.connection import Base
from database.models import Konto, Unternehmen
from utils import geheimnisse, hellocash
from utils.datev_konten import finanzkonten_umstellen, naechste_freie_kontonummer


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Laden GmbH", strasse="Weg", hausnummer="1", plz="12345",
                      ort="Ort", kontenrahmen="SKR04"))
    s.commit()
    yield s
    s.close()


def _kasse(db, name="Ladenkasse"):
    return create_konto(KontoCreate(name=name, anbieter="helloCash", kontoart="kasse"), db=db)


# --- Kontoart „kasse“ -------------------------------------------------------------------------

def test_kasse_ohne_iban_nie_standard_mit_nebenkasse(db):
    k = _kasse(db)
    assert k.kontoart == "kasse"
    assert k.iban is None
    assert k.ist_standard is False          # auch als erstes Konto
    assert k.datev_kontonummer == "1610"    # SKR04 Nebenkasse 1
    assert _kasse(db, "Zweite Kasse").datev_kontonummer == "1620"
    assert naechste_freie_kontonummer(db, "kasse") is None


def test_kasse_skr03_und_kontenrahmenwechsel(db):
    db.query(Unternehmen).first().kontenrahmen = "SKR03"
    db.commit()
    k = _kasse(db)
    assert k.datev_kontonummer == "1010"
    assert finanzkonten_umstellen(db, "SKR03", "SKR04") == 1
    assert db.get(Konto, k.id).datev_kontonummer == "1610"


def test_kontoart_unbekannt_abgelehnt():
    with pytest.raises(ValueError):
        KontoCreate(name="X", anbieter="Y", kontoart="tresor")


# --- DATEV ------------------------------------------------------------------------------------

def test_datev_zahlungsart_kasse(db):
    k = _kasse(db)
    unt = db.query(Unternehmen).first()
    j = SimpleNamespace(zahlungsart="Kasse", konto_id=k.id, rechnung_id=None)
    assert _gegenkonto(j, unt, db) == "1610"
    k_db = db.get(Konto, k.id)
    k_db.datev_kontonummer = "1615"
    db.commit()
    assert _gegenkonto(j, unt, db) == "1615"
    # ohne Konto: Standard-Nebenkasse
    assert _gegenkonto(SimpleNamespace(zahlungsart="Kasse", konto_id=None, rechnung_id=None), unt, db) == "1610"


# --- Token und Verbindungstest ---------------------------------------------------------------

def _aktivieren(db, token="geheim"):
    u = db.query(Unternehmen).first()
    u.hellocash_aktiv = True
    geheimnisse.passwort_setzen(u, "hellocash_token", token)
    db.commit()
    return u


def test_token_nur_als_marker(db):
    u = _aktivieren(db)
    assert u.hellocash_token != "geheim"
    assert u.hellocash_token_gesetzt
    assert hc_api.hellocash_token(db) == "geheim"


def test_test_ohne_aktivierung_oder_token(db):
    with pytest.raises(HTTPException) as e:
        hc_api.verbindung_testen(db=db)
    assert e.value.status_code == 409
    db.query(Unternehmen).first().hellocash_aktiv = True
    db.commit()
    with pytest.raises(HTTPException) as e:
        hc_api.verbindung_testen(db=db)
    assert e.value.status_code == 409


def test_verbindungstest_liefert_zahlungsarten(db, monkeypatch):
    _aktivieren(db)
    aufrufe = []

    def fake(token, pfad, parameter=None):
        aufrufe.append((token, pfad))
        if pfad == "/paymentMethods":
            return [{"paymentMethod_id": "1", "paymentMethod_name": "Bar", "paymentMethod_text": ""},
                    {"paymentMethod_id": "2", "paymentMethod_name": "SumUp", "paymentMethod_text": ""}]
        return {"cashBook_saldo": "312.40"}

    monkeypatch.setattr(hellocash, "_anfrage", fake)
    erg = hc_api.verbindung_testen(db=db)
    assert [z.name for z in erg.zahlungsarten] == ["Bar", "SumUp"]
    assert erg.kassensaldo == "312.40"
    assert all(t == "geheim" for t, _ in aufrufe)


def test_verbindungsfehler_wird_502(db, monkeypatch):
    _aktivieren(db)

    def fehler(*a, **k):
        raise hellocash.HelloCashFehler("helloCash hat den Zugang abgelehnt.")

    monkeypatch.setattr(hellocash, "_anfrage", fehler)
    with pytest.raises(HTTPException) as e:
        hc_api.verbindung_testen(db=db)
    assert e.value.status_code == 502
    assert "abgelehnt" in e.value.detail


def test_alle_seiten(monkeypatch):
    seiten = {1: [{"user_id": i} for i in range(1000)], 2: [{"user_id": 1000}]}
    monkeypatch.setattr(hellocash, "_anfrage", lambda t, p, par=None: {"users": seiten.get(par["offset"], [])})
    assert len(hellocash.kunden("t")) == 1001


def test_zuordnung_validiert():
    from api.schemas import UnternehmenUpdate
    assert UnternehmenUpdate(hellocash_zuordnung='{"Bar": 3}').hellocash_zuordnung == '{"Bar": 3}'
    assert UnternehmenUpdate(hellocash_zuordnung="").hellocash_zuordnung is None
    for falsch in ('[1]', '{"Bar": "drei"}', "kein json"):
        with pytest.raises(ValueError):
            UnternehmenUpdate(hellocash_zuordnung=falsch)


# --- Migration --------------------------------------------------------------------------------

def test_migration_219(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    with eng.connect() as con:
        con.execute(text("CREATE TABLE unternehmen (id INTEGER PRIMARY KEY, firmenname TEXT)"))
        con.execute(text("PRAGMA user_version = 218"))
        con.commit()
    main._run_migrations()
    main._run_migrations()
    with eng.connect() as con:
        spalten = {r[1] for r in con.execute(text("PRAGMA table_info(unternehmen)"))}
        assert {"hellocash_aktiv", "hellocash_token", "hellocash_zuordnung"} <= spalten
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
