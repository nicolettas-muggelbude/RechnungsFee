"""Migration 243: SumUp-Zugang (Stufe 1) – Händlernummer ermitteln, Auszahlungen lesen, nur GET."""
from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from api import sumup as sumup_api
from database.connection import Base
from database.models import Unternehmen
from utils import geheimnisse, sumup


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    u = Unternehmen(firmenname="Laden", strasse="Weg", hausnummer="1", plz="12345", ort="Ort")
    s.add(u)
    u.sumup_aktiv = True
    geheimnisse.passwort_setzen(u, "sumup_token", "sup_sk_geheim")
    s.commit()
    yield s
    s.close()


def test_verbindungstest_merkt_haendlernummer(db, monkeypatch):
    aufrufe = []

    def fake(token, pfad, parameter=None):
        aufrufe.append(pfad)
        if pfad == "/v0.1/me":
            return {"merchant_profile": {"merchant_code": "MH4H92C7"}}
        if pfad == "/v1.0/merchants/MH4H92C7/payouts":
            return [{"id": 1, "type": "PAYOUT", "amount": 98.61, "fee": 1.39, "date": str(date.today()),
                     "currency": "EUR", "status": "SUCCESSFUL", "reference": "x", "transaction_code": "T"}]
        raise AssertionError(pfad)

    monkeypatch.setattr(sumup, "_anfrage", fake)
    erg = sumup_api.verbindung_testen(db=db)
    assert (erg.haendler, erg.auszahlungen) == ("MH4H92C7", 1)
    assert db.query(Unternehmen).first().sumup_haendler == "MH4H92C7"


def test_haendlernummer_aus_mitgliedschaften(monkeypatch):
    def fake(token, pfad, parameter=None):
        if pfad == "/v0.1/me":
            return {}
        return {"items": [{"resource": {"id": "M2DDT39A", "type": "merchant"}}]}
    monkeypatch.setattr(sumup, "_anfrage", fake)
    assert sumup.haendlernummer("x") == "M2DDT39A"


def test_nur_mit_eingeschalteter_anbindung(db):
    db.query(Unternehmen).first().sumup_aktiv = False
    db.commit()
    with pytest.raises(HTTPException) as e:
        sumup_api.verbindung_testen(db=db)
    assert e.value.status_code == 409


def test_migration_243(tmp_path, monkeypatch):
    import main
    db_path = tmp_path / "alt.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    Base.metadata.create_all(bind=engine)
    with engine.connect() as conn:
        for sp in ("sumup_aktiv", "sumup_token", "sumup_konto_id", "sumup_ab", "sumup_haendler"):
            conn.execute(text(f"ALTER TABLE unternehmen DROP COLUMN {sp}"))
        conn.execute(text("PRAGMA user_version = 242"))
        conn.commit()
    main._run_migrations()
    main._run_migrations()
    with engine.connect() as conn:
        sp = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)"))}
        assert {"sumup_aktiv", "sumup_token", "sumup_konto_id", "sumup_ab", "sumup_haendler"} <= sp
        assert conn.execute(text("PRAGMA user_version")).scalar() >= 243
