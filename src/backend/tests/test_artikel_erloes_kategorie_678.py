"""Issue #678 (Markus, st3phan76): Artikel und Dienstleistungen optional einer Erlös-Kategorie
zuordnen. Das Formular belegt die Rechnungsposition damit vor; bei Umwandlungen (Angebot, Auftrag,
wiederkehrende Rechnung) übernimmt das Backend sie für Positionen ohne eigene Kategorie."""
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.artikel import create_artikel, suche_artikel, update_artikel
from api.kategorien import delete_kategorie
from api.rechnungen import artikel_kategorie_vorgabe, create_rechnung, rechnung_aus_angebot
from api.schemas_artikel import ArtikelCreate, ArtikelUpdate
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate
from database.connection import Base
from database.models import Artikel, Kategorie, Kunde, Rechnung, Rechnungsposition, Unternehmen
from database.seed import seed_kategorien, seed_nummernkreise, seed_ust_saetze

D = Decimal


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Ferienhaus", strasse="Weg", hausnummer="1", plz="12345", ort="Ort",
                      ist_kleinunternehmer=False, angebote_aktiv=True))
    s.commit()
    seed_kategorien(s)
    seed_nummernkreise(s)
    seed_ust_saetze(s)
    s.add(Kategorie(name="Übernachtung EG (7%)", kontenart="Erlös", euer_zeile=15, konto_skr03="8300",
                    konto_skr04="4300", ust_satz_standard=7, ist_system=False))
    s.add(Kunde(firmenname="Gast GmbH", strasse="Str", hausnummer="2", plz="12345", ort="Ort", kundennummer="K-1"))
    s.commit()
    yield s
    s.close()


def _kat(db, name) -> Kategorie:
    return db.query(Kategorie).filter(Kategorie.name == name).one()


def _artikel(db, kategorie_id=None, **extra):
    return create_artikel(ArtikelCreate(typ="dienstleistung", bezeichnung="Übernachtung EG", einheit="Tag",
                                        steuersatz=D("7"), vk_brutto=D("107"), erloes_kategorie_id=kategorie_id,
                                        **extra), db)


def test_artikel_speichert_und_liefert_kategorie(db):
    kat = _kat(db, "Übernachtung EG (7%)")
    a = _artikel(db, kat.id)
    assert a.erloes_kategorie_id == kat.id
    assert suche_artikel(q="Übernachtung", db=db)[0].erloes_kategorie_id == kat.id
    # explizit leeren = automatisch
    assert update_artikel(a.id, ArtikelUpdate(erloes_kategorie_id=None), db).erloes_kategorie_id is None
    # weggelassen = unverändert
    update_artikel(a.id, ArtikelUpdate(erloes_kategorie_id=kat.id), db)
    assert update_artikel(a.id, ArtikelUpdate(bezeichnung="Übernachtung EG, 2 Pers."), db).erloes_kategorie_id == kat.id


@pytest.mark.parametrize("name", ["Büromaterial", "Betriebseinnahmen", "Differenzbesteuerung (§25a)"])
def test_nur_waehlbare_erloes_kategorien(db, name):
    with pytest.raises(HTTPException) as e:
        _artikel(db, _kat(db, name).id)
    assert e.value.status_code == 422
    a = _artikel(db)
    with pytest.raises(HTTPException):
        update_artikel(a.id, ArtikelUpdate(erloes_kategorie_id=_kat(db, name).id), db)


def _angebot(db, artikel_id, kategorie_id=None):
    return create_rechnung(RechnungCreate(
        typ="ausgang", dokument_typ="Angebot", datum=date(2026, 12, 1), ist_entwurf=False,
        kunde_id=db.query(Kunde).one().id,
        positionen=[RechnungspositionCreate(beschreibung="Übernachtung EG", menge=D("5"), netto=D("100"),
                                            ust_satz=D("7"), artikel_id=artikel_id, kategorie_id=kategorie_id)],
    ), db)


def test_umwandlung_uebernimmt_artikelkategorie(db):
    kat = _kat(db, "Übernachtung EG (7%)")
    a = _artikel(db, kat.id)
    r = rechnung_aus_angebot(_angebot(db, a.id).id, db)
    pos = db.query(Rechnungsposition).filter(Rechnungsposition.rechnung_id == r.id).one()
    assert pos.kategorie_id == kat.id


def test_umwandlung_behaelt_gewaehlte_kategorie(db):
    eigene = Kategorie(name="Übernachtung OG (7%)", kontenart="Erlös", euer_zeile=15, ust_satz_standard=7, ist_system=False)
    db.add(eigene)
    db.commit()
    a = _artikel(db, _kat(db, "Übernachtung EG (7%)").id)
    r = rechnung_aus_angebot(_angebot(db, a.id, eigene.id).id, db)
    assert db.query(Rechnungsposition).filter(Rechnungsposition.rechnung_id == r.id).one().kategorie_id == eigene.id


def test_ohne_artikelkategorie_bleibt_automatisch(db):
    a = _artikel(db)
    r = rechnung_aus_angebot(_angebot(db, a.id).id, db)
    assert db.query(Rechnungsposition).filter(Rechnungsposition.rechnung_id == r.id).one().kategorie_id is None


def test_sonderfall_legt_kategorie_selbst_fest(db):
    a = _artikel(db, _kat(db, "Übernachtung EG (7%)").id)
    ziel = Rechnung(typ="ausgang", ist_eu_lieferung=True)
    assert artikel_kategorie_vorgabe(db, ziel, Rechnungsposition(artikel_id=a.id)) is None
    assert artikel_kategorie_vorgabe(db, Rechnung(typ="ausgang"),
                                     Rechnungsposition(artikel_id=a.id, differenzbesteuerung=True)) is None
    assert artikel_kategorie_vorgabe(db, Rechnung(typ="eingang"), Rechnungsposition(artikel_id=a.id)) is None


def test_kategorie_loeschen_setzt_artikel_auf_automatisch(db):
    kat = _kat(db, "Übernachtung EG (7%)")
    a = _artikel(db, kat.id)
    delete_kategorie(kat.id, db)
    assert db.get(Artikel, a.id).erloes_kategorie_id is None


def test_migration_231(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    with eng.connect() as con:
        con.execute(text("CREATE TABLE artikel (id INTEGER PRIMARY KEY, bezeichnung TEXT)"))
        con.execute(text("PRAGMA user_version = 230"))
        con.commit()
    main._run_migrations()
    main._run_migrations()
    with eng.connect() as con:
        spalten = {r[1] for r in con.execute(text("PRAGMA table_info(artikel)"))}
        assert "erloes_kategorie_id" in spalten
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
