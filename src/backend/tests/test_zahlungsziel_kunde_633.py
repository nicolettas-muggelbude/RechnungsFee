"""Issue #633 (ZeroIchiro): Zahlungsziel je Kunde überschreibt das Standard-Zahlungsziel - leer =
Standard, 0 = sofort fällig. Gilt auch für Rechnungen aus Angebot/Auftrag und wiederkehrende."""
import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.kunden import create_kunde, update_kunde
from api.rechnungen import _faelligkeit_vorgabe, kunden_zahlungsziel
from api.schemas import KundeCreate, KundeUpdate
from api.wiederkehrend import entwurf_jetzt
from database.connection import Base
from database.models import Rechnung, Rechnungsvorlage, Unternehmen

HEUTE = date.today()


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Verlag", strasse="S", hausnummer="1", plz="12345", ort="O",
                      standard_zahlungsziel=14))
    s.commit()
    yield s
    s.close()


def test_kunde_ueberschreibt_standard(db):
    firma = create_kunde(KundeCreate(firmenname="Buchhandel GmbH", zahlungsziel_tage=90), db=db)
    privat = create_kunde(KundeCreate(vorname="Eva", nachname="Leser"), db=db)
    sofort = create_kunde(KundeCreate(vorname="Max", nachname="Bar", zahlungsziel_tage=0), db=db)

    assert _faelligkeit_vorgabe(db, HEUTE, firma.id) == HEUTE + timedelta(days=90)
    assert _faelligkeit_vorgabe(db, HEUTE, privat.id) == HEUTE + timedelta(days=14)
    assert _faelligkeit_vorgabe(db, HEUTE, sofort.id) == HEUTE
    assert _faelligkeit_vorgabe(db, HEUTE) == HEUTE + timedelta(days=14)


def test_leeren_setzt_auf_standard(db):
    k = create_kunde(KundeCreate(firmenname="Buchhandel GmbH", zahlungsziel_tage=90), db=db)
    assert update_kunde(k.id, KundeUpdate(firmenname="Buchhandel GmbH"), db=db).zahlungsziel_tage == 90
    assert update_kunde(k.id, KundeUpdate(firmenname="Buchhandel GmbH", zahlungsziel_tage=None), db=db).zahlungsziel_tage is None
    assert kunden_zahlungsziel(db, k.id) is None


def test_wiederkehrende_rechnung_nimmt_kundenziel(db):
    k = create_kunde(KundeCreate(firmenname="Buchhandel GmbH", zahlungsziel_tage=90), db=db)
    v = Rechnungsvorlage(bezeichnung="Abo", intervall="monatlich", naechstes_datum=HEUTE, kunde_id=k.id,
                         positionen_json=json.dumps([{"beschreibung": "Zeitschrift", "menge": "1", "netto": "10", "ust_satz": "7"}]))
    db.add(v)
    db.commit()
    entwurf_jetzt(v.id, db)
    r = db.query(Rechnung).filter(Rechnung.vorlage_id == v.id).one()
    assert r.faellig_am == r.datum + timedelta(days=90)


def test_migration_214(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    with eng.connect() as con:
        con.execute(text("CREATE TABLE kunden (id INTEGER PRIMARY KEY, firmenname TEXT)"))
        con.execute(text("PRAGMA user_version = 213"))
        con.commit()
    main._run_migrations()
    main._run_migrations()
    with eng.connect() as con:
        assert "zahlungsziel_tage" in {r[1] for r in con.execute(text("PRAGMA table_info(kunden)"))}
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
