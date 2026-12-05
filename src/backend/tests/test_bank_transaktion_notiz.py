"""
Notiz am Bank-Posten (Posten-Liste im Bank-Import).

Die Notiz wird über PATCH /bank-import/transaktion/{id} gesetzt und darf bei einer späteren
Klassifizierung ohne notiz-Feld nicht verloren gehen.
"""
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database.connection import Base, get_db
from database.models import BankImport, BankTemplate, BankTransaktion, Konto
from main import app


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    konto = Konto(name="Giro", anbieter="Bank", kontoart="bank", kontotyp="geschaeftlich")
    db.add(konto)
    db.add(BankTemplate(id="test", name="Test", bank="Bank", format="Standard", column_mapping="{}"))
    db.commit()
    imp = BankImport(konto_id=konto.id, template_id="test", dateiname="export.csv", anzahl_zeilen=1)
    db.add(imp)
    db.commit()
    tx = BankTransaktion(
        konto_id=konto.id, import_id=imp.id, datum=date(2026, 1, 2),
        betrag=Decimal("-12.34"), partner_name="Amazon", ist_geschaeftlich=True,
    )
    db.add(tx)
    db.commit()
    tx_id = tx.id

    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c, db, tx_id
    app.dependency_overrides.clear()
    db.close()


def test_notiz_setzen_und_lesen(client):
    c, db, tx_id = client

    r = c.patch(f"/api/bank-import/transaktion/{tx_id}", json={"notiz": "  Beleg im Ordner 2026  "})
    assert r.status_code == 200, r.text
    assert r.json()["notiz"] == "Beleg im Ordner 2026"

    db.expire_all()
    assert db.get(BankTransaktion, tx_id).notiz == "Beleg im Ordner 2026"

    liste = c.get("/api/bank-import/1").json()["transaktionen"]
    assert liste[0]["notiz"] == "Beleg im Ordner 2026"


def test_notiz_leeren(client):
    c, db, tx_id = client
    c.patch(f"/api/bank-import/transaktion/{tx_id}", json={"notiz": "zwischenstand"})

    r = c.patch(f"/api/bank-import/transaktion/{tx_id}", json={"notiz": ""})

    assert r.status_code == 200
    assert r.json()["notiz"] is None
    db.expire_all()
    assert db.get(BankTransaktion, tx_id).notiz is None


def test_klassifizierung_ohne_notiz_laesst_notiz_stehen(client):
    c, db, tx_id = client
    c.patch(f"/api/bank-import/transaktion/{tx_id}", json={"notiz": "bleibt"})

    r = c.patch(f"/api/bank-import/transaktion/{tx_id}", json={
        "ist_geschaeftlich": False, "ist_privatentnahme": False, "ist_einlage": False,
        "ignoriert": True,
    })

    assert r.status_code == 200
    assert r.json()["notiz"] == "bleibt"
    assert r.json()["ignoriert"] is True


def test_reine_notiz_aendert_klassifizierung_nicht(client):
    """Nur notiz schicken: die Klassifizierung bleibt unangetastet und die Transaktion gilt
    nicht als von Hand überschrieben (sonst würde der Auto-Vorschlag sie nicht mehr anfassen)."""
    c, db, tx_id = client
    tx = db.get(BankTransaktion, tx_id)
    tx.ist_geschaeftlich = False
    tx.ignoriert = True
    tx.user_ueberschrieben = False
    db.commit()

    r = c.patch(f"/api/bank-import/transaktion/{tx_id}", json={"notiz": "nur eine Notiz"})

    assert r.status_code == 200, r.text
    assert r.json()["notiz"] == "nur eine Notiz"
    assert r.json()["ist_geschaeftlich"] is False
    assert r.json()["ignoriert"] is True
    db.expire_all()
    gespeichert = db.get(BankTransaktion, tx_id)
    assert gespeichert.ist_geschaeftlich is False
    assert gespeichert.ignoriert is True
    assert gespeichert.user_ueberschrieben is False


def test_klassifizierung_setzt_user_ueberschrieben(client):
    c, db, tx_id = client
    db.get(BankTransaktion, tx_id).user_ueberschrieben = False
    db.commit()

    r = c.patch(f"/api/bank-import/transaktion/{tx_id}", json={"ignoriert": True})

    assert r.status_code == 200
    db.expire_all()
    assert db.get(BankTransaktion, tx_id).user_ueberschrieben is True
