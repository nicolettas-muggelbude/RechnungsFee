"""
Migration 206: Wareneingang (Eingangslieferschein mit Teillieferungen).

Prüft den Schemawechsel allein – ohne API-Verhalten: neue Tabellen, neue Spalten,
Nummernkreis und der Rebuild von lagerbewegungen (rechnung_id wird nullable, die
Herkunft „Anlieferungsposition" kommt dazu), ohne bestehende Bewegungen zu verlieren.
"""
from decimal import Decimal

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from database.connection import Base
from database.models import Artikel, Unternehmen
from database.seed import seed_nummernkreise

WAREINGANG_TABELLEN = (
    "wareneingang_lieferscheine",
    "wareneingang_positionen",
    "wareneingang_anlieferungen",
    "wareneingang_anlieferung_positionen",
)


def _tabellen(conn) -> set[str]:
    return {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}


def _spalten(conn, tabelle: str) -> set[str]:
    return {r[1] for r in conn.execute(text(f"PRAGMA table_info({tabelle})"))}


def _alte_db(tmp_path, monkeypatch):
    """Stand 205: Wareneingang-Tabellen und neue Spalten entfernt, lagerbewegungen im alten
    Zuschnitt (rechnung_id NOT NULL) mit zwei bestehenden Bewegungen."""
    engine = create_engine(f"sqlite:///{tmp_path / 'alt.db'}")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as session:
        session.add(Unternehmen(firmenname="T", strasse="S", hausnummer="1", plz="12345", ort="O"))
        session.add(Artikel(
            artikelnummer="ART-0001", typ="artikel", bezeichnung="Schraube",
            vk_brutto=Decimal("11.90"), vk_netto=Decimal("10.00"),
            lager_aktiv=True, bestand_aktuell=Decimal("5"),
        ))
        session.commit()
    with engine.begin() as conn:
        for tabelle in reversed(WAREINGANG_TABELLEN):
            conn.execute(text(f"DROP TABLE {tabelle}"))
        conn.execute(text("ALTER TABLE unternehmen DROP COLUMN wareneingang_aktiv"))
        conn.execute(text("DELETE FROM nummernkreise WHERE typ = 'wareneingang'"))
        conn.execute(text("DROP TABLE lagerbewegungen"))
        conn.execute(text("""
            CREATE TABLE lagerbewegungen (
                id INTEGER NOT NULL PRIMARY KEY,
                artikel_id INTEGER NOT NULL REFERENCES artikel(id) ON DELETE CASCADE,
                rechnung_id INTEGER NOT NULL REFERENCES rechnungen(id) ON DELETE CASCADE,
                menge NUMERIC(10, 3) NOT NULL,
                art VARCHAR(20) NOT NULL,
                erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.execute(text("""
            INSERT INTO lagerbewegungen (id, artikel_id, rechnung_id, menge, art)
            VALUES (1, 1, 7, -3, 'abgang'), (2, 1, 7, 3, 'storno')
        """))
        conn.execute(text("PRAGMA user_version = 205"))
    monkeypatch.setattr(main, "engine", engine)
    return engine


def test_migration_206_frische_db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'neu.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    main._run_migrations()
    with engine.connect() as conn:
        version = conn.execute(text("PRAGMA user_version")).scalar()
        tabellen = _tabellen(conn)
        artikel_spalten = _spalten(conn, "artikel")
        unternehmen_spalten = _spalten(conn, "unternehmen")
    assert version == main.SCHEMA_VERSION == 208
    assert set(WAREINGANG_TABELLEN) <= tabellen
    assert "charge_pflicht" not in artikel_spalten
    assert "wareneingang_aktiv" in unternehmen_spalten


def test_migration_206_nummernkreis_wird_geseedet(tmp_path, monkeypatch):
    """Frische DBs laufen über den Fast-Path; den Nummernkreis legt seed_nummernkreise() an."""
    engine = create_engine(f"sqlite:///{tmp_path / 'neu.db'}")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as session:
        seed_nummernkreise(session)
        seed_nummernkreise(session)
        kreis = session.execute(text(
            "SELECT format, reset_jaehrlich, aktiv FROM nummernkreise WHERE typ = 'wareneingang'"
        )).fetchone()
    assert kreis == ("WE-YY####", 1, 1)


def test_migration_206_rebuild_erhaelt_bewegungen(tmp_path, monkeypatch):
    engine = _alte_db(tmp_path, monkeypatch)
    main._run_migrations()
    with engine.connect() as conn:
        spalten = _spalten(conn, "lagerbewegungen")
        zeilen = conn.execute(text(
            "SELECT id, artikel_id, rechnung_id, wareneingang_anlieferung_position_id, menge, art "
            "FROM lagerbewegungen ORDER BY id"
        )).fetchall()
        version = conn.execute(text("PRAGMA user_version")).scalar()
    assert version == 208
    assert {"rechnung_id", "wareneingang_anlieferung_position_id"} <= spalten
    assert zeilen == [
        (1, 1, 7, None, -3, "abgang"),
        (2, 1, 7, None, 3, "storno"),
    ]


def test_migration_206_zugang_ohne_rechnung(tmp_path, monkeypatch):
    """Ein Lagerzugang aus einer Anlieferung braucht keine Rechnung – rechnung_id bleibt leer."""
    engine = _alte_db(tmp_path, monkeypatch)
    main._run_migrations()
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO wareneingang_lieferscheine (id, lieferscheinnummer, lieferant_id, datum) "
            "VALUES (1, 'LS-77', 1, '2026-12-01')"
        ))
        conn.execute(text(
            "INSERT INTO wareneingang_positionen (id, lieferschein_id, position_nr, beschreibung, menge_soll) "
            "VALUES (1, 1, 1, 'Schraube', 10)"
        ))
        conn.execute(text(
            "INSERT INTO wareneingang_anlieferungen (id, lieferschein_id, ankunftsdatum) "
            "VALUES (1, 1, '2026-12-02')"
        ))
        conn.execute(text(
            "INSERT INTO wareneingang_anlieferung_positionen (id, anlieferung_id, wareneingang_position_id, menge) "
            "VALUES (1, 1, 1, 4)"
        ))
        conn.execute(text(
            "INSERT INTO lagerbewegungen (artikel_id, rechnung_id, wareneingang_anlieferung_position_id, menge, art) "
            "VALUES (1, NULL, 1, 4, 'zugang')"
        ))
        zeile = conn.execute(text(
            "SELECT rechnung_id, wareneingang_anlieferung_position_id, menge, art "
            "FROM lagerbewegungen WHERE art = 'zugang'"
        )).fetchone()
    assert zeile == (None, 1, 4, "zugang")


def test_migration_206_genau_eine_herkunft(tmp_path, monkeypatch):
    """Seit 208 darf eine Bewegung ohne Herkunft existieren (manueller Abzug), zwei Herkünfte
    bleiben aber verboten."""
    engine = _alte_db(tmp_path, monkeypatch)
    main._run_migrations()
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO lagerbewegungen (artikel_id, rechnung_id, menge, art, kommentar) "
            "VALUES (1, NULL, -1, 'abzug_manuell', 'Schwund')"
        ))
        anzahl = conn.execute(text(
            "SELECT COUNT(*) FROM lagerbewegungen WHERE art = 'abzug_manuell'"
        )).scalar()
    assert anzahl == 1

    with engine.begin() as conn:
        try:
            conn.execute(text(
                "INSERT INTO lagerbewegungen "
                "(artikel_id, rechnung_id, wareneingang_anlieferung_position_id, menge, art) "
                "VALUES (1, 7, 1, 1, 'zugang')"
            ))
        except Exception as fehler:  # noqa: BLE001 - SQLite meldet IntegrityError
            assert "ck_lagerbewegungen_eine_herkunft" in str(fehler) or "CHECK" in str(fehler).upper()
        else:
            raise AssertionError("Bewegung mit zwei Herkünften wurde angenommen")


def test_migration_206_repariert_db_mit_hoeherer_version(tmp_path, monkeypatch):
    """Regression: Eine DB aus einem neueren Release trägt user_version 215 und kennt die
    Wareneingang-Spalten nicht. Der Fast-Path darf die Reparatur nicht überspringen –
    sonst scheitert /api/setup/status mit "no such column: unternehmen.wareneingang_aktiv"."""
    engine = _alte_db(tmp_path, monkeypatch)
    with engine.begin() as conn:
        conn.execute(text("PRAGMA user_version = 215"))

    main._run_migrations()

    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA user_version")).scalar() == 215  # nicht heruntergesetzt
        assert "wareneingang_aktiv" in _spalten(conn, "unternehmen")
        assert "charge_pflicht" not in _spalten(conn, "artikel")
        assert "wareneingang_anlieferung_position_id" in _spalten(conn, "lagerbewegungen")
        assert set(WAREINGANG_TABELLEN) <= _tabellen(conn)


def test_migration_206_repariert_setup_status(tmp_path, monkeypatch):
    """Der gemeldete 500er: get_setup_status() muss nach der Reparatur wieder laufen."""
    from api.setup import get_setup_status

    engine = _alte_db(tmp_path, monkeypatch)
    with engine.begin() as conn:
        conn.execute(text("PRAGMA user_version = 215"))
    main._run_migrations()

    with sessionmaker(bind=engine)() as session:
        status = get_setup_status(db=session)
    assert status.hat_unternehmen is True


def test_migration_206_nummernkreis_nur_einmal(tmp_path, monkeypatch):
    engine = _alte_db(tmp_path, monkeypatch)
    main._run_migrations()
    main._run_migrations()
    with engine.connect() as conn:
        anzahl = conn.execute(text(
            "SELECT COUNT(*) FROM nummernkreise WHERE typ = 'wareneingang'"
        )).scalar()
    assert anzahl == 1
