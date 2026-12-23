"""
Issue #713 (thomaskron): Positionsrabatt auch in € (rechnungspositionen.rabatt_betrag, Migration
235) und im PDF eine eigene Spalte „Rabatt“ mit Betrag nach Rabatt plus „Ersparnis gesamt“.
Finalisierte Dokumente vor #713 (Snapshot ohne Schlüssel rabatt_spalte) behalten die Unterzeile.
"""
import importlib
from datetime import date
from decimal import Decimal

import pymupdf
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.rechnungen import _berechne_rechnung, create_rechnung
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate
from database.connection import Base
from database.models import Kunde, Rechnung, Unternehmen

UNT = {"firmenname": "Firma", "strasse": "Weg", "hausnummer": "1", "plz": "12345", "ort": "Ort"}
VORLAGEN = ["utils.pdf_rechnung", "utils.pdf_rechnung_vorlage1"]


def _p(netto, menge="1", prozent="0", betrag=None, satz="19"):
    return RechnungspositionCreate(
        beschreibung="Leistung", menge=Decimal(menge), netto=Decimal(netto), ust_satz=Decimal(satz),
        rabatt_prozent=Decimal(prozent), rabatt_betrag=Decimal(betrag) if betrag else None,
    )


# ── Berechnung ──────────────────────────────────────────────────────────────

def test_rabatt_in_euro_netto():
    s = _berechne_rechnung([_p("120", betrag="30")], "netto", Decimal("0"), None, False, False)
    assert s.netto_gesamt == Decimal("90.00")
    assert s.ust_gesamt == Decimal("17.10")


def test_rabatt_in_euro_brutto_auf_ganze_position():
    # 3 × 40 € brutto, 30 € Rabatt auf die Position → 90 € brutto
    s = _berechne_rechnung([_p("40", menge="3", betrag="30")], "brutto", Decimal("0"), None, False, False)
    assert s.brutto_gesamt == Decimal("90.00")
    assert s.netto_gesamt + s.ust_gesamt == Decimal("90.00")


def test_euro_hat_vorrang_vor_prozent():
    s = _berechne_rechnung([_p("120", prozent="50", betrag="30")], "netto", Decimal("0"), None, False, False)
    assert s.netto_gesamt == Decimal("90.00")


def test_euro_rabatt_bei_negativer_menge_richtung_null():
    s = _berechne_rechnung([_p("120", menge="-1", betrag="30")], "netto", Decimal("0"), None, False, False)
    assert s.netto_gesamt == Decimal("-90.00")


# ── PDF ─────────────────────────────────────────────────────────────────────

@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(**UNT))
    s.add(Kunde(firmenname="Kunde", strasse="W", hausnummer="7", plz="12345", ort="Ort"))
    s.commit()
    yield s
    s.close()


def _rechnung(db, positionen, modus="netto") -> Rechnung:
    r = create_rechnung(RechnungCreate(
        typ="ausgang", datum=date(2026, 12, 1), ist_entwurf=False, kunde_id=db.query(Kunde).one().id,
        eingabemodus=modus, positionen=positionen,
    ), db)
    return db.get(Rechnung, r.id)


def _text(modul, rechnung, unt) -> str:
    gen = importlib.import_module(modul)
    erzeuge = getattr(gen, "generate_rechnung_pdf", None) or getattr(gen, "generate_rechnung_pdf_vorlage1")
    ist_netto = (rechnung.eingabemodus or "netto") == "netto"  # wie rechnungen.py beim Erzeugen
    doc = pymupdf.open(stream=erzeuge(rechnung, unt, ist_netto=ist_netto), filetype="pdf")
    return "".join(seite.get_text() for seite in doc)


@pytest.mark.parametrize("modul", VORLAGEN)
@pytest.mark.parametrize("modus", ["netto", "brutto"])
def test_rabattspalte_mit_betrag_nach_rabatt(db, modul, modus):
    r = _rechnung(db, [_p("120", betrag="30"), _p("100", prozent="10"), _p("50")], modus)
    t = _text(modul, r, {**UNT, "rabatt_spalte": True})
    assert "Rabatt" in t and "30,00 €" in t and "10 %" in t
    assert "90,00 €" in t          # Betrag nach Rabatt statt 120,00 €
    assert "% Rabatt" not in t     # keine Unterzeile mehr
    assert "Ersparnis gesamt" in t and "40,00 €" in t


@pytest.mark.parametrize("modul", VORLAGEN)
def test_ohne_rabatt_keine_spalte(db, modul):
    r = _rechnung(db, [_p("50")])
    t = _text(modul, r, {**UNT, "rabatt_spalte": True})
    assert "Rabatt" not in t and "Ersparnis" not in t


@pytest.mark.parametrize("modul", VORLAGEN)
def test_alter_snapshot_behaelt_unterzeile(db, modul):
    r = _rechnung(db, [_p("100", prozent="10")])
    t = _text(modul, r, UNT)  # Snapshot ohne Schlüssel rabatt_spalte
    assert "10 % Rabatt" in t
    assert "Ersparnis" not in t


def test_snapshot_hat_schluessel(db):
    import json
    from api.rechnungen import _absender_snapshot
    assert json.loads(_absender_snapshot(db))["rabatt_spalte"] is True


def test_migration_235(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE rechnungspositionen (id INTEGER PRIMARY KEY, rabatt_prozent NUMERIC)"))
        conn.execute(text("INSERT INTO rechnungspositionen (id, rabatt_prozent) VALUES (1, 10)"))
        conn.execute(text("PRAGMA user_version = 234"))
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "_backup_datenbank", lambda: None)
    main._run_migrations()
    main._run_migrations()  # zweiter Lauf ändert nichts
    with engine.connect() as conn:
        assert conn.execute(text("SELECT rabatt_betrag FROM rechnungspositionen")).scalar() is None
        assert conn.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
