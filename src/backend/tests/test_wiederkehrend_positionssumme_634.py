"""Issue #634 (Zaphode): Rechnungen aus wiederkehrenden Vorlagen speicherten ust_betrag/brutto der
Position als Stückpreis statt als Positionssumme (#332). Die E-Rechnung zeigte dadurch bei
12 Monaten à 1,10 € eine Zeilensumme von 1,10 € und einen Einzelpreis von 0,09 €."""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.wiederkehrend import entwurf_jetzt
from database.connection import Base
from database.models import Rechnung, Rechnungsposition, Rechnungsvorlage, Unternehmen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Test GmbH", strasse="Teststr.", hausnummer="1", plz="12345", ort="Testort"))
    s.commit()
    yield s
    s.close()


def _entwurf(db, positionen) -> Rechnung:
    v = Rechnungsvorlage(bezeichnung="Domain", intervall="jaehrlich", naechstes_datum=date(2026, 1, 1),
                         positionen_json=json.dumps(positionen))
    db.add(v)
    db.commit()
    entwurf_jetzt(v.id, db)
    return db.query(Rechnung).filter(Rechnung.vorlage_id == v.id).one()


def test_positionssumme_statt_stueckpreis(db):
    r = _entwurf(db, [
        {"beschreibung": "DE Domain 1 Jahr", "menge": "12", "einheit": "Monat", "netto": "1.10", "ust_satz": "0"},
    ])
    pos = r.positionen[0]
    assert pos.brutto == Decimal("13.20")
    assert pos.ust_betrag == Decimal("0.00")
    assert r.brutto_gesamt == Decimal("13.20")


def test_mit_ust_summen_passen_zu_positionen(db):
    r = _entwurf(db, [
        {"beschreibung": "Hosting", "menge": "12", "einheit": "Monat", "netto": "2.94", "ust_satz": "19"},
        {"beschreibung": "Pflege", "menge": "1", "netto": "10.00", "ust_satz": "19"},
    ])
    assert sum(p.brutto for p in r.positionen) == r.brutto_gesamt
    assert sum(p.ust_betrag for p in r.positionen) == r.ust_gesamt
    assert r.netto_gesamt == Decimal("45.28")


def test_migration_212_repariert_altbestand(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(eng)
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    s = sessionmaker(bind=eng)()
    v = Rechnungsvorlage(bezeichnung="Abo", intervall="monatlich", naechstes_datum=date(2026, 1, 1),
                         positionen_json="[]")
    s.add(v)
    s.flush()
    D = Decimal
    # Rechnung 1: alter Generator (Stückpreis); Rechnung 2: im Formular bearbeitet (schon korrekt)
    for nr, (netto_g, ust_g, brutto_g, pos) in enumerate([
        (D("27.72"), D("5.28"), D("33.00"), (D("12"), D("2.31"), D("19"), D("0.44"), D("2.75"))),
        (D("13.20"), D("0"), D("13.20"), (D("12"), D("1.10"), D("0"), D("0"), D("13.20"))),
    ], start=1):
        r = Rechnung(typ="ausgang", rechnungsnummer=f"RE-{nr}", datum=date(2026, 12, 1), netto_gesamt=netto_g,
                     ust_gesamt=ust_g, brutto_gesamt=brutto_g, vorlage_id=v.id, ist_entwurf=False)
        s.add(r)
        s.flush()
        s.add(Rechnungsposition(rechnung_id=r.id, position_nr=1, beschreibung="Pos", menge=pos[0], netto=pos[1],
                                ust_satz=pos[2], ust_betrag=pos[3], brutto=pos[4]))
    s.commit()
    s.close()
    with eng.connect() as con:
        con.execute(text("PRAGMA user_version = 211"))
        con.commit()
    main._run_migrations()
    main._run_migrations()  # zweiter Lauf ändert nichts
    with eng.connect() as con:
        assert tuple(con.execute(text(
            "SELECT ust_betrag, brutto FROM rechnungspositionen WHERE rechnung_id = 1")).one()) == (5.28, 33.0)
        assert con.execute(text("SELECT brutto FROM rechnungspositionen WHERE rechnung_id = 2")).scalar() == 13.2
        assert con.execute(text("SELECT brutto_gesamt FROM rechnungen WHERE id = 1")).scalar() == 33.0
        assert con.execute(text("SELECT COUNT(*) FROM aenderungsprotokoll")).scalar() == 2
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
