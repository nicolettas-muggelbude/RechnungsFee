"""Issue #630 (Isabel): Feld „Webseite“ bei Kunden und Lieferanten - speichern, leeren, Migration 211,
DSGVO-Auskunft und Anonymisierung."""
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.kunden import _leere_kundendaten, create_kunde, update_kunde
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


def test_lieferant_speichern_und_leeren(db):
    l = create_lieferant(LieferantCreate(firmenname="Papier GmbH", webseite="  www.papier.de "), db=db)
    assert l.webseite == "www.papier.de"
    # Bearbeiten ohne das Feld lässt es stehen
    assert update_lieferant(l.id, LieferantUpdate(telefon="123"), db=db).webseite == "www.papier.de"
    # Formular schickt "" → geleert
    assert update_lieferant(l.id, LieferantUpdate(webseite=""), db=db).webseite is None


def test_kunde_speichern_leeren_anonymisieren(db):
    k = create_kunde(KundeCreate(firmenname="Kunde AG", webseite="https://kunde.example"), db=db)
    assert k.webseite == "https://kunde.example"
    assert update_kunde(k.id, KundeUpdate(firmenname="Kunde AG", webseite=""), db=db).webseite is None
    k = db.get(Kunde, k.id)
    k.webseite = "www.kunde.example"
    _leere_kundendaten(k)
    assert k.webseite is None


def test_migration_211(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    with eng.connect() as con:
        con.execute(text("CREATE TABLE kunden (id INTEGER PRIMARY KEY, firmenname TEXT)"))
        con.execute(text("CREATE TABLE lieferanten (id INTEGER PRIMARY KEY, firmenname TEXT)"))
        con.execute(text("PRAGMA user_version = 210"))
        con.commit()
    main._run_migrations()
    main._run_migrations()  # zweiter Lauf ändert nichts
    with eng.connect() as con:
        for tabelle in ("kunden", "lieferanten"):
            assert "webseite" in {r[1] for r in con.execute(text(f"PRAGMA table_info({tabelle})"))}
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
