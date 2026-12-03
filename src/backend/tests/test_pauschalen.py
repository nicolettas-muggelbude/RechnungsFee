"""
Pauschalen-Auswertung: genutzte und mögliche Absetzungen je Wirtschaftsjahr.

Prüft, dass „genutzt" exakt der EÜR-Logik folgt (Storno spiegelt, nicht abziehbare USt
zählt mit) und dass die Obergrenzen (Homeoffice 1.260 €, Telefon 20 %/20 € pro Monat,
Bewirtung 70 %, Fahrtkosten 0,30 €/km) korrekt gerechnet werden.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.journal import create_eintrag
from api.pauschalen import _berechne
from api.schemas import JournalEintragCreate
from database.connection import Base
from database.models import Kategorie, Unternehmen
from database.seed import STANDARD_KATEGORIEN


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="Test", strasse="X", hausnummer="1", plz="12345", ort="Y",
                            ist_kleinunternehmer=True))
    for k in STANDARD_KATEGORIEN:
        session.add(Kategorie(**k))
    session.commit()
    yield session
    session.close()


def _kat(db, name: str) -> Kategorie:
    return db.query(Kategorie).filter(Kategorie.name == name).one()


def _buche(db, name: str, betrag: str, *, art: str = "Ausgabe", ust: str = "0",
           km: str | None = None, monat: int = 3):
    create_eintrag(JournalEintragCreate(
        datum=date(2026, monat, 1), beschreibung="Test",
        kategorie_id=_kat(db, name).id, art=art,
        brutto_betrag=Decimal(betrag), ust_satz=Decimal(ust),
        vorsteuerabzug=Decimal(ust) > 0, zahlungsart="Bank",
        km_anzahl=Decimal(km) if km else None,
    ), db=db)


def _pos(ergebnis: dict, pid: str) -> dict:
    return next(p for p in ergebnis["positionen"] if p["id"] == pid)


def test_leeres_jahr_zeigt_potenzial(db):
    e = _berechne(2026, db)
    home = _pos(e, "homeoffice")
    assert home["genutzt"] == "0.00"
    assert home["moeglich"] == "1260.00"
    assert home["potenzial"] == "1260.00"
    assert home["status"] == "ungenutzt"
    assert _pos(e, "fahrtkosten")["moeglich"] is None


def test_homeoffice_tage_und_deckel(db):
    _buche(db, "Homeoffice-Tagespauschale", "600.00")
    home = _pos(_berechne(2026, db), "homeoffice")
    assert home["genutzt"] == "600.00"
    assert home["menge"] == "100.00"
    assert home["potenzial"] == "660.00"
    assert home["status"] == "teilweise"


def test_homeoffice_ueber_deckel(db):
    _buche(db, "Homeoffice-Tagespauschale", "1300.00")
    home = _pos(_berechne(2026, db), "homeoffice")
    assert home["status"] == "ueber"
    assert home["potenzial"] == "0.00"


def test_fahrtkosten_km_pauschale(db):
    _buche(db, "Fahrtkosten Privat-PKW (0,10 €/km)", "30.00", km="100")
    f = _pos(_berechne(2026, db), "fahrtkosten")
    assert f["genutzt"] == "30.00"
    assert f["menge"] == "100.00"
    assert f["moeglich"] == "30.00"
    assert f["status"] == "ausgeschoepft"


def test_telefon_anteil_und_monatsdeckel(db):
    # 200 € in einem Monat: 20 % = 40 €, gedeckelt auf 20 €
    _buche(db, "Telefon & Internet", "200.00", ust="19", monat=3)
    t = _pos(_berechne(2026, db), "telefon")
    assert t["genutzt"] == "200.00"
    assert t["moeglich"] == "20.00"
    assert t["potenzial"] == "0.00"


def test_bewirtung_siebzig_prozent(db):
    _buche(db, "Bewirtungskosten", "100.00", ust="19")
    b = _pos(_berechne(2026, db), "bewirtung")
    assert b["genutzt"] == "100.00"
    assert b["moeglich"] == "70.00"
    assert b["potenzial"] == "0.00"


def test_storno_hebt_genutzt_auf(db):
    _buche(db, "Homeoffice-Tagespauschale", "600.00")
    # Storno-Gegenbuchung: gleiche Kategorie, Art gedreht
    _buche(db, "Homeoffice-Tagespauschale", "600.00", art="Einnahme")
    home = _pos(_berechne(2026, db), "homeoffice")
    assert home["genutzt"] == "0.00"
    assert home["status"] == "ungenutzt"


def test_nicht_abziehbare_ust_zaehlt_mit(db):
    # Kleinunternehmer: Vorsteuer nicht abziehbar -> Brutto ist der Betriebsausgaben-Anteil
    _buche(db, "Telefon & Internet", "119.00", ust="19")
    t = _pos(_berechne(2026, db), "telefon")
    assert t["genutzt"] == "119.00"


def test_summen_und_export_csv(db):
    from fastapi.testclient import TestClient
    from main import app

    _buche(db, "Homeoffice-Tagespauschale", "600.00")
    e = _berechne(2026, db)
    assert Decimal(e["summen"]["genutzt"]) == Decimal("600.00")
    assert Decimal(e["summen"]["potenzial"]) == Decimal("660.00")

    client = TestClient(app, base_url="http://localhost:8002")
    r = client.get("/api/pauschalen/export", params={"jahr": 2026, "format": "csv"})
    assert r.status_code == 200
    assert "Homeoffice-Tagespauschale" in r.text
    assert "attachment" in r.headers["content-disposition"]
