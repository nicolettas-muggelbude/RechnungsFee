"""
Issue #609 (Migration 227): eigene Standardtexte und Mailvorlage für Abschlagsrechnungen.
Leer bzw. Snapshot von vorher ohne Schlüssel = Text der Rechnung (Bestandsverhalten).
"""
from types import SimpleNamespace

from sqlalchemy import create_engine, text

import main
from utils.pdf_rechnung_base import dokument_text


def _dok(dokument_typ, **kw):
    return SimpleNamespace(dokument_typ=dokument_typ, typ="ausgang", einleitungstext=None,
                           schlusstext=None, **kw)


def test_abschlag_eigener_text_sonst_rechnung():
    unt = {"einleitungstext": "Text Rechnung", "schlusstext": "Schluss Rechnung",
           "einleitungstext_abschlag": "Text Abschlag", "schlusstext_abschlag": ""}
    a = _dok("Abschlagsrechnung")
    assert dokument_text(a, unt, "einleitungstext") == "Text Abschlag"
    assert dokument_text(a, unt, "schlusstext") == "Schluss Rechnung"        # leer → Rechnung
    # Snapshot von vor #609 (ohne Schlüssel) behält den Rechnungstext
    alt = {"einleitungstext": "Text Rechnung"}
    assert dokument_text(a, alt, "einleitungstext") == "Text Rechnung"
    # Rechnung selbst unverändert, eigener Text am Dokument hat Vorrang
    assert dokument_text(_dok("Rechnung"), unt, "einleitungstext") == "Text Rechnung"
    eigen = _dok("Abschlagsrechnung")
    eigen.einleitungstext = "Nur hier"
    assert dokument_text(eigen, unt, "einleitungstext") == "Nur hier"
    # Angebot weiterhin ohne Rückfall (#368)
    assert dokument_text(_dok("Angebot"), unt, "einleitungstext") == ""


def test_snapshot_enthaelt_abschlag_texte():
    import inspect
    from api import rechnungen
    quelle = inspect.getsource(rechnungen)
    assert quelle.count('"einleitungstext_abschlag"') == 3 and quelle.count('"schlusstext_abschlag"') == 3


def test_migration_227(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE unternehmen (id INTEGER PRIMARY KEY)"))
        conn.execute(text("PRAGMA user_version = 226"))
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "_backup_datenbank", lambda: None)
    main._run_migrations()
    main._run_migrations()                                   # zweiter Lauf ändert nichts
    with engine.connect() as conn:
        spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)"))}
        assert {"einleitungstext_abschlag", "schlusstext_abschlag",
                "mail_betreff_abschlag", "mail_text_abschlag"} <= spalten
        assert conn.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
