"""Migration 217: Feld „Mobil“ neben „Telefon“ bei Kunden und Lieferanten - speichern, leeren,
Migration, DSGVO-Auskunft und Anonymisierung (Nebenfund aus Issue #629)."""
import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.kunden import _leere_kundendaten, create_kunde, dsgvo_export, update_kunde
from api.lieferanten import create_lieferant, update_lieferant
from api.schemas import KundeCreate, KundeUpdate, LieferantCreate, LieferantUpdate
from database.connection import Base
from database.models import Kunde


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def test_lieferant_mobil_speichern_und_leeren(db):
    l = create_lieferant(LieferantCreate(firmenname="Papier GmbH", telefon="030 123", mobil=" 0171 4711 "), db=db)
    assert l.mobil == "0171 4711"
    assert l.telefon == "030 123"
    # Bearbeiten ohne das Feld lässt es stehen
    assert update_lieferant(l.id, LieferantUpdate(firmenname="Papier GmbH"), db=db).mobil == "0171 4711"
    # Formular schickt "" → geleert
    assert update_lieferant(l.id, LieferantUpdate(mobil=""), db=db).mobil is None


def test_kunde_mobil_speichern_leeren_dsgvo_anonymisieren(db):
    k = create_kunde(KundeCreate(firmenname="Kunde AG", telefon="040 99", mobil="0160 1"), db=db)
    assert (k.telefon, k.mobil) == ("040 99", "0160 1")
    assert json.loads(dsgvo_export(k.id, db=db).body)["kundendaten"]["mobil"] == "0160 1"
    assert update_kunde(k.id, KundeUpdate(firmenname="Kunde AG", mobil=""), db=db).mobil is None
    k = db.get(Kunde, k.id)
    k.mobil = "0160 2"
    _leere_kundendaten(k)
    assert k.mobil is None


def test_migration_217(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    with eng.connect() as con:
        con.execute(text("CREATE TABLE kunden (id INTEGER PRIMARY KEY, firmenname TEXT, telefon TEXT)"))
        con.execute(text("CREATE TABLE lieferanten (id INTEGER PRIMARY KEY, firmenname TEXT, telefon TEXT)"))
        con.execute(text("PRAGMA user_version = 216"))
        con.commit()
    main._run_migrations()
    main._run_migrations()  # zweiter Lauf ändert nichts
    with eng.connect() as con:
        for tabelle in ("kunden", "lieferanten"):
            assert "mobil" in {r[1] for r in con.execute(text(f"PRAGMA table_info({tabelle})"))}
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION


def test_telefon_leeren(db):
    """Nebenfund: ein geleertes Telefon-Feld blieb beim Speichern stehen."""
    l = create_lieferant(LieferantCreate(firmenname="Papier GmbH", telefon="030 123"), db=db)
    assert update_lieferant(l.id, LieferantUpdate(firmenname="Papier GmbH"), db=db).telefon == "030 123"
    assert update_lieferant(l.id, LieferantUpdate(telefon=""), db=db).telefon is None
    k = create_kunde(KundeCreate(firmenname="Kunde AG", telefon="040 99"), db=db)
    assert update_kunde(k.id, KundeUpdate(firmenname="Kunde AG", telefon=""), db=db).telefon is None
