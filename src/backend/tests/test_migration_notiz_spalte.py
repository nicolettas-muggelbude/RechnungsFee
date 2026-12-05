"""
Migration 218: notiz-Spalte an bank_transaktionen.

Eine Bestandsdatenbank kann bereits auf einer höheren Version stehen (z. B. aus anderen Branches). Die Migration muss die Spalte trotzdem ergänzen und darf sie bei einem zweiten
Lauf nicht erneut anlegen.
"""
import sqlite3

from sqlalchemy import create_engine, text

import main
from database.connection import Base


def _db_ohne_notiz(pfad: str) -> None:
    engine = create_engine(f"sqlite:///{pfad}")
    Base.metadata.create_all(engine)
    engine.dispose()
    con = sqlite3.connect(pfad)
    con.execute("ALTER TABLE bank_transaktionen DROP COLUMN notiz")
    con.execute("PRAGMA user_version = 217")
    con.commit()
    con.close()


def _spalten(pfad: str) -> set[str]:
    con = sqlite3.connect(pfad)
    try:
        return {r[1] for r in con.execute("PRAGMA table_info(bank_transaktionen)")}
    finally:
        con.close()


def _version(pfad: str) -> int:
    con = sqlite3.connect(pfad)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def test_migration_218_ergaenzt_notiz_bei_hoeherer_version(tmp_path, monkeypatch):
    pfad = str(tmp_path / "bestand.db")
    _db_ohne_notiz(pfad)
    assert "notiz" not in _spalten(pfad)

    monkeypatch.setattr(main, "engine", create_engine(f"sqlite:///{pfad}"))
    main._run_migrations()

    assert "notiz" in _spalten(pfad)
    assert _version(pfad) == main.SCHEMA_VERSION


def test_migration_218_ist_wiederholbar(tmp_path, monkeypatch):
    pfad = str(tmp_path / "bestand.db")
    _db_ohne_notiz(pfad)
    monkeypatch.setattr(main, "engine", create_engine(f"sqlite:///{pfad}"))

    main._run_migrations()
    main._run_migrations()

    assert "notiz" in _spalten(pfad)
    assert _version(pfad) == main.SCHEMA_VERSION
