"""
Migration 225: kategorien.pauschale (homeoffice | verpflegung | km) – Pauschalen ohne Beleg werden über
ein Kennzeichen gefunden statt über den Kategorienamen (Grundlage der Pauschalen-Übersicht, PR #643).
"""
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.kategorien import create_kategorie, update_kategorie
from api.schemas import KategorieCreate
from database.connection import Base
from database.models import Kategorie
from database.seed import FAHRTKOSTEN_PKW_NAME, seed_kategorien


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _kennzeichen(db) -> dict:
    return {k.name: k.pauschale for k in db.query(Kategorie).filter(Kategorie.pauschale.isnot(None))}


def test_frische_db_hat_kennzeichen(db):
    seed_kategorien(db)
    assert _kennzeichen(db) == {
        "Homeoffice-Tagespauschale": "homeoffice",
        "Verpflegungsmehraufwand": "verpflegung",
        FAHRTKOSTEN_PKW_NAME: "km",
    }


def test_migration_225_backfill_auch_alter_name_und_guard(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE kategorien (id INTEGER PRIMARY KEY, name TEXT, kontenart TEXT)"))
        conn.execute(text("""INSERT INTO kategorien (id, name, kontenart) VALUES
            (1, 'Homeoffice-Tagespauschale', 'Aufwand'),
            (2, 'Fahrtkosten Privat-PKW (0,10 €/km)', 'Aufwand'),
            (3, 'Verpflegungsmehraufwand', 'Aufwand'),
            (4, 'Büromaterial', 'Aufwand')"""))
        conn.execute(text("PRAGMA user_version = 224"))
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "_backup_datenbank", lambda: None)
    main._run_migrations()
    with engine.begin() as conn:
        # von Hand anders gesetzter Wert bleibt beim nächsten Lauf erhalten
        conn.execute(text("UPDATE kategorien SET pauschale = 'km' WHERE id = 3"))
        conn.execute(text("PRAGMA user_version = 224"))
    main._run_migrations()
    with engine.connect() as conn:
        werte = dict(conn.execute(text("SELECT id, pauschale FROM kategorien")).fetchall())
        assert werte == {1: "homeoffice", 2: "km", 3: "km", 4: None}
        assert conn.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION


def test_eigene_kategorie_kennzeichnen_und_pruefen(db):
    k = create_kategorie(KategorieCreate(name="Fahrtkosten Fahrrad", kontenart="Aufwand", pauschale="km"), db)
    assert k.pauschale == "km"
    # Bearbeiten ohne das Feld (ältere Formulare) lässt das Kennzeichen stehen
    k = update_kategorie(k.id, KategorieCreate(name="Fahrtkosten Rad", kontenart="Aufwand"), db)
    assert k.pauschale == "km"
    k = update_kategorie(k.id, KategorieCreate(name="Fahrtkosten Rad", kontenart="Aufwand", pauschale=None), db)
    assert k.pauschale is None
    with pytest.raises(HTTPException):
        create_kategorie(KategorieCreate(name="X", kontenart="Aufwand", pauschale="telefon"), db)
    with pytest.raises(HTTPException):
        create_kategorie(KategorieCreate(name="Y", kontenart="Erlös", pauschale="km"), db)
