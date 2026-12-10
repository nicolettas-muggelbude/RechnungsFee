"""
Issue #667 (Markus3089): optionale Falz- und Lochmarken nach DIN 5008 am linken Rand der ersten
Seite (Schalter unternehmen.pdf_falzmarken, Migration 224; Snapshots ohne Schlüssel = aus).
"""
import importlib
from datetime import date
from decimal import Decimal

import pymupdf
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.rechnungen import create_rechnung
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate
from database.connection import Base
from database.models import Kunde, Rechnung, Unternehmen
from utils.pdf_mahnung import erstelle_mahnung_pdf

MM = 72 / 25.4
UNT = {"firmenname": "Firma", "strasse": "Weg", "hausnummer": "1", "plz": "12345", "ort": "Ort"}


def _randstriche(pdf_bytes: bytes, seite: int = 0) -> list[float]:
    """y-Positionen (mm) waagrechter Striche im linken Rand (x < 15 mm)."""
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    ys = []
    for d in doc[seite].get_drawings():
        for item in d["items"]:
            if item[0] == "l":
                p1, p2 = item[1], item[2]
                if p2.x / MM < 15 and abs(p1.y - p2.y) < 0.01:
                    ys.append(round(p1.y / MM, 1))
    return sorted(ys)


@pytest.fixture
def rechnung():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(**UNT))
    k = Kunde(firmenname="Kunde", strasse="W", hausnummer="7", plz="12345", ort="Ort")
    s.add(k)
    s.commit()
    r = create_rechnung(RechnungCreate(
        typ="ausgang", datum=date(2026, 12, 1), ist_entwurf=False, kunde_id=k.id,
        positionen=[RechnungspositionCreate(beschreibung=f"Position {i}", menge=Decimal("1"),
                                            netto=Decimal("10"), ust_satz=Decimal("19"))
                    for i in range(40)]), s)
    yield s.get(Rechnung, r.id)
    s.close()


@pytest.mark.parametrize("modul", ["utils.pdf_rechnung", "utils.pdf_rechnung_vorlage1"])
def test_falzmarken_nur_mit_schalter_und_nur_seite_1(rechnung, modul):
    gen = importlib.import_module(modul)
    erzeuge = getattr(gen, "generate_rechnung_pdf", None) or getattr(gen, "generate_rechnung_pdf_vorlage1")
    assert _randstriche(erzeuge(rechnung, UNT)) == []
    pdf = erzeuge(rechnung, {**UNT, "pdf_falzmarken": True})
    assert _randstriche(pdf) == [105.0, 148.5, 210.0]
    assert pymupdf.open(stream=pdf, filetype="pdf").page_count > 1
    assert _randstriche(pdf, seite=1) == []


def test_falzmarken_auf_mahnung():
    class _Kunde:
        firmenname = "Kunde GmbH"; vorname = nachname = z_hd = None
        strasse = "Weg"; hausnummer = "1"; plz = "12345"; ort = "Ort"; land = "DE"

    pdf = erstelle_mahnung_pdf(
        unternehmen={**UNT, "pdf_falzmarken": True}, kunde=_Kunde(), mahnnummer="MA-1",
        bezeichnung="Zahlungserinnerung", datum="2026-12-01", mahntext="Text", positionen=[],
        offener_betrag_gesamt=0, mahngebuehr=0, verzugszinsen=0,
    )
    assert _randstriche(pdf) == [105.0, 148.5, 210.0]


def test_migration_224_legt_spalte_an(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE unternehmen (id INTEGER PRIMARY KEY, firmenname TEXT)"))
        conn.execute(text("INSERT INTO unternehmen (id, firmenname) VALUES (1, 'X')"))
        conn.execute(text("PRAGMA user_version = 223"))
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "_backup_datenbank", lambda: None)
    main._run_migrations()
    main._run_migrations()  # zweiter Lauf ändert nichts
    with engine.connect() as conn:
        assert conn.execute(text("SELECT pdf_falzmarken FROM unternehmen")).scalar() == 0
        assert conn.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
