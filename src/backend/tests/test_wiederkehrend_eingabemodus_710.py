"""Issue #710 (UnknownJoe): Artikel 285,00 € brutto (239,4958 € netto) ergab aus einer
wiederkehrenden Vorlage einen Entwurf über 285,01 €, weil der Generator den Nettopreis auf den
Cent rundete und die Vorlage den Eingabemodus nicht kannte. Jetzt wie bei Rechnungen (#332):
Eingabemodus an der Vorlage, Einzelpreise mit 4 Nachkommastellen."""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.wiederkehrend import (
    VorlageCreate, VorlageUpdate, aktualisiere_vorlage, entwurf_jetzt, erstelle_vorlage,
    preise_synchronisieren,
)
from database.connection import Base
from database.models import Artikel, Rechnung, Rechnungsvorlage, Unternehmen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Test GmbH", strasse="Teststr.", hausnummer="1", plz="12345", ort="Testort"))
    s.add(Artikel(artikelnummer="ART-0001", typ="dienstleistung", bezeichnung="Wartung",
                  steuersatz=Decimal("19"), vk_brutto=Decimal("285.0000"), vk_netto=Decimal("239.4958")))
    s.commit()
    yield s
    s.close()


def _vorlage(db, modus: str, netto: str, artikel_id=1) -> int:
    return erstelle_vorlage(VorlageCreate(
        bezeichnung="Wartung", intervall="monatlich", naechstes_datum=date.today(), eingabemodus=modus,
        positionen=[{"beschreibung": "Wartung", "menge": "1", "netto": netto, "ust_satz": "19",
                     "artikel_id": artikel_id}],
    ), db).id


def _entwurf(db, vorlage_id: int) -> Rechnung:
    entwurf_jetzt(vorlage_id, db)
    return db.query(Rechnung).filter(Rechnung.vorlage_id == vorlage_id).one()


def test_brutto_vorlage_ergibt_exakten_bruttobetrag(db):
    r = _entwurf(db, _vorlage(db, "brutto", "285"))
    assert r.eingabemodus == "brutto"
    assert r.brutto_gesamt == Decimal("285.00")
    assert r.netto_gesamt + r.ust_gesamt == Decimal("285.00")


def test_netto_vorlage_rechnet_mit_vier_nachkommastellen(db):
    # Fall aus dem Issue: Netto-Vorlage mit dem Artikel → kein Cent Abweichung mehr
    r = _entwurf(db, _vorlage(db, "netto", "239.4958"))
    assert r.eingabemodus == "netto"
    assert r.positionen[0].netto == Decimal("239.4958")
    assert r.brutto_gesamt == Decimal("285.00")


def test_altvorlage_mit_centpreis_nimmt_exakten_artikelpreis(db):
    # Altbestand: Preis auf den Cent gespeichert, ohne Preisänderungs-Hinweis
    v_id = _vorlage(db, "netto", "239.50")
    ergebnis = entwurf_jetzt(v_id, db)
    assert ergebnis.preisaenderungen == []
    r = db.query(Rechnung).filter(Rechnung.vorlage_id == v_id).one()
    assert r.brutto_gesamt == Decimal("285.00")


def test_preisaenderung_im_brutto_modus(db):
    v_id = _vorlage(db, "brutto", "250")
    ergebnis = entwurf_jetzt(v_id, db)
    assert len(ergebnis.preisaenderungen) == 1
    assert Decimal(ergebnis.preisaenderungen[0].preis_aktuell) == Decimal("285")
    assert db.query(Rechnung).filter(Rechnung.vorlage_id == v_id).one().brutto_gesamt == Decimal("285.00")


def test_preise_sync_nach_modus(db):
    v_id = _vorlage(db, "brutto", "250")
    assert Decimal(preise_synchronisieren(v_id, db).positionen[0].netto) == Decimal("285")
    aktualisiere_vorlage(v_id, VorlageUpdate(eingabemodus="netto"), db)
    assert Decimal(preise_synchronisieren(v_id, db).positionen[0].netto) == Decimal("239.4958")


def test_ungueltiger_modus(db):
    with pytest.raises(HTTPException):
        _vorlage(db, "irgendwas", "1")


def test_migration_234(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(eng)
    with eng.connect() as con:
        con.execute(text("ALTER TABLE rechnungsvorlagen DROP COLUMN eingabemodus"))
        con.execute(text(
            "INSERT INTO rechnungsvorlagen (bezeichnung, intervall, naechstes_datum, aktiv, beendet, "
            "positionen_json, erstellte_rechnungen) VALUES ('Alt', 'monatlich', '2026-01-01', 1, 0, :p, 0)"
        ), {"p": json.dumps([])})
        con.execute(text("PRAGMA user_version = 233"))
        con.commit()
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    main._run_migrations()
    main._run_migrations()  # zweiter Lauf ändert nichts
    with eng.connect() as con:
        assert con.execute(text("SELECT eingabemodus FROM rechnungsvorlagen")).scalar() == "netto"
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
    s = sessionmaker(bind=eng)()
    assert s.query(Rechnungsvorlage).one().eingabemodus == "netto"
    s.close()
