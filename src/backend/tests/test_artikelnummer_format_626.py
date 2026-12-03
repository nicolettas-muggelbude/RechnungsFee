"""Issue #626 (Isabel): Nummernkreis „ART-YYYY-####“ - die Vorschau zeigte ART-2026-0004, angelegt
wurde ART-YYYY-0004, weil die Artikelanlage nur die # ersetzte. Dazu: Migration 209 korrigiert
bestehende Nummern, lange Artikelnummern bekommen im PDF eine kleinere Schrift (min. 7 pt)."""
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from database.connection import Base
from database.models import Artikel, Nummernkreis


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Nummernkreis(typ="artikel", bezeichnung="Artikel", format="ART-YYYY-####", naechste_nr=4))
    session.commit()
    yield session
    session.close()


def test_artikelanlage_setzt_jahr_ein(db):
    from api.artikel import _naechste_artikelnummer
    assert _naechste_artikelnummer(db) == f"ART-{date.today().year}-0004"


def test_csv_import_setzt_jahr_ein(db):
    from api.datenmigration import _naechste_nummer
    assert _naechste_nummer(db, "artikel") == f"ART-{date.today().year}-0004"


def _artikel(db, nr, erstellt):
    db.add(Artikel(artikelnummer=nr, typ="artikel", bezeichnung=nr, einheit="Stück",
                   vk_brutto=1, vk_netto=1, steuersatz=19, aktiv=True, erstellt_am=erstellt))


def test_migration_korrigiert_nummern(db):
    from main import _repariere_artikelnummern_626
    _artikel(db, "ART-YYYY-0004", datetime(2025, 12, 30, 10, 0))
    _artikel(db, "ART-YYYY-0005", datetime(2026, 1, 2, 10, 0))
    _artikel(db, "ART-0003", datetime(2025, 1, 1))           # altes Format, passt nicht → bleibt
    _artikel(db, "ART-2026-0006", datetime(2026, 3, 1))       # schon richtig
    _artikel(db, "ART-YYYY-0006", datetime(2026, 3, 2))       # Ziel ART-2026-0006 belegt → bleibt
    db.commit()
    conn = db.connection()
    assert _repariere_artikelnummern_626(conn) == 2
    nummern = {r[0] for r in conn.execute(text("SELECT artikelnummer FROM artikel"))}
    assert nummern == {"ART-2025-0004", "ART-2026-0005", "ART-0003", "ART-2026-0006", "ART-YYYY-0006"}
    assert _repariere_artikelnummern_626(conn) == 0  # zweiter Lauf ändert nichts


def test_migration_ohne_datumsplatzhalter_nichts(db):
    from main import _repariere_artikelnummern_626
    db.query(Nummernkreis).filter_by(typ="artikel").update({"format": "ART-####"})
    _artikel(db, "ART-0001", datetime(2026, 1, 1))
    db.commit()
    assert _repariere_artikelnummern_626(db.connection()) == 0


def test_pdf_lange_artikelnummer_kleinere_schrift():
    from fpdf import FPDF
    from utils import pdf_rechnung_base as b

    class _P(FPDF):
        ART_NR_MIN_PT = b.RechnungPDFBase.ART_NR_MIN_PT
        _art_nr_groesse = b.RechnungPDFBase._art_nr_groesse

    p = _P()
    p.add_page()
    p.add_font("DejaVu", style="", fname=str(b._find_dejavu_dir() / "DejaVuSans.ttf"))
    p.set_font("DejaVu", "", 8.5)
    assert p._art_nr_groesse("ART-0023", 22) == 8.5                 # passt → unverändert
    g = p._art_nr_groesse("ART-2026-0023", 22)
    assert 7 <= g < 8.5
    p.set_font_size(g)
    assert p.get_string_width("ART-2026-0023") <= 22 - 2 * p.c_margin
    p.set_font_size(8.5)
    assert p._art_nr_groesse("ART-2026-0023-LANGERCODE", 22) == 7.0  # nie kleiner als 7 pt
