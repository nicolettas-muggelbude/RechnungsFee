"""
Migration 222: Branchenvorlagen Stufe 1 – Branche am Unternehmen, Formularfelder für Kunden,
Waren und Dienstleistungen (aus der Vorlage oder selbst angelegt), Angaben des Artikels auf der
Rechnung, beim Finalisieren eingefroren (GoBD).
"""
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from fastapi import HTTPException
from pypdf import PdfReader
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api.artikel import create_artikel, update_artikel
from api.formularfelder import (
    FormularfeldCreate, FormularfeldUpdate, branche_uebernehmen, branchen_liste, formularfeld_aendern,
    formularfeld_anlegen, formularfeld_loeschen, formularfelder_liste,
)
from api.kunden import _leere_kundendaten, create_kunde, update_kunde
from api.rechnungen import _absender_snapshot, create_rechnung, finalisiere_rechnung
from api.schemas import KundeCreate, KundeUpdate, UnternehmenCreate
from api.schemas_artikel import ArtikelCreate, ArtikelUpdate
from api.schemas_rechnungen import RechnungCreate, RechnungspositionCreate
from api.unternehmen import create_unternehmen
from database.connection import Base
from database.models import Artikel, Formularfeld, Kunde, Nummernkreis, Rechnung, Unternehmen, UstSatz
from utils.branchen import lade_branchen
from utils.pdf_rechnung import generate_rechnung_pdf
from utils.pdf_rechnung_vorlage1 import generate_rechnung_pdf_vorlage1
from utils.zugferd import generate_zugferd_xml
from utils.zusatzfelder import positionstext


def _session(mit_unternehmen=True):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    if mit_unternehmen:
        session.add(Unternehmen(firmenname="Radwerk", strasse="Weg", hausnummer="1", plz="12345", ort="Ort",
                                steuernummer="12/345/67890", email="info@example.org"))
    for typ, fmt in [("rechnung_ausgang", "RE-YY####"), ("artikel", "ART-####"), ("kunde", "K-####"),
                     ("debitor", "1####")]:
        session.add(Nummernkreis(bezeichnung=typ, typ=typ, format=fmt, naechste_nr=1, reset_jaehrlich=False, aktiv=True))
    session.add(UstSatz(satz=Decimal("19"), ist_aktiv=True, ist_standard=True))
    session.commit()
    return session


@pytest.fixture
def db():
    s = _session()
    yield s
    s.close()


@pytest.fixture
def fahrrad(db):
    branche_uebernehmen(db, "fahrradwerkstatt")
    db.commit()
    return db


def _rad(db, **werte) -> Artikel:
    a = create_artikel(ArtikelCreate(
        typ="artikel", bezeichnung="Cube Kathmandu", vk_brutto=Decimal("1999"), hersteller="Cube",
        zusatzfelder={"modell": "Kathmandu Hybrid", "rahmennummer": "WCU12345", "farbe": "Grau", **werte},
    ), db)
    return db.get(Artikel, a.id)


# --- Vorlagen ---------------------------------------------------------------

def test_alle_vorlagen_gueltig():
    vorlagen = lade_branchen()
    schluessel = [v["schluessel"] for v in vorlagen]
    assert len(schluessel) == len(set(schluessel))
    assert {"it", "arzt", "handwerk", "fahrradwerkstatt"} <= set(schluessel)
    arzt = next(v for v in vorlagen if v["schluessel"] == "arzt")
    assert arzt["steuerbefreiung_4"] == "4_nr_14"
    rad = next(v for v in vorlagen if v["schluessel"] == "fahrradwerkstatt")
    assert [f["schluessel"] for f in rad["felder"]["artikel"]][:1] == ["modell"]
    assert len(branchen_liste()) == len(vorlagen)


def test_uebernehmen_legt_felder_an_und_ist_idempotent(db):
    vorschau = branche_uebernehmen(db, "fahrradwerkstatt", vorschau=True)
    assert len(vorschau.neue_felder) == 7
    assert db.query(Formularfeld).count() == 0  # Vorschau legt nichts an
    branche_uebernehmen(db, "fahrradwerkstatt")
    db.commit()
    assert db.query(Formularfeld).count() == 7
    assert db.query(Unternehmen).one().branche == "fahrradwerkstatt"
    # eigene Anpassung bleibt beim erneuten Übernehmen erhalten, nichts doppelt
    feld = db.query(Formularfeld).filter_by(schluessel="farbe").one()
    formularfeld_aendern(feld.id, FormularfeldUpdate(bezeichnung="Lackierung", ausgeblendet=True), db)
    assert branche_uebernehmen(db, "fahrradwerkstatt").neue_felder == []
    db.commit()
    assert db.query(Formularfeld).count() == 7
    feld = db.query(Formularfeld).filter_by(schluessel="farbe").one()
    assert (feld.bezeichnung, feld.ausgeblendet) == ("Lackierung", True)


def test_unbekannte_branche(db):
    with pytest.raises(HTTPException) as e:
        branche_uebernehmen(db, "gibtsnicht")
    assert e.value.status_code == 404


def test_wizard_legt_felder_der_branche_an():
    s = _session(mit_unternehmen=False)
    create_unternehmen(UnternehmenCreate(firmenname="Radwerk", strasse="Weg", hausnummer="1", plz="12345",
                                         ort="Ort", branche="fahrradwerkstatt"), s)
    assert s.query(Unternehmen).one().branche == "fahrradwerkstatt"
    assert s.query(Formularfeld).filter_by(bereich="artikel").count() == 7
    with pytest.raises(ValueError):
        UnternehmenCreate(firmenname="X", strasse="W", hausnummer="1", plz="1", ort="O", branche="quatsch")


# --- Werte ------------------------------------------------------------------

def test_werte_werden_geprueft_und_normalisiert(fahrrad):
    a = _rad(fahrrad, gewicht_kg="15,4", rahmenform="Trapez", ausstattung="  ")
    assert a.zusatzfelder["gewicht_kg"] == "15.4"
    assert a.zusatzfelder["rahmenform"] == "Trapez"
    assert "ausstattung" not in a.zusatzfelder  # leer wird nicht gespeichert
    for falsch in ({"gewicht_kg": "schwer"}, {"rahmenform": "Dreieck"}, {"unbekannt": "x"}):
        with pytest.raises(HTTPException) as e:
            update_artikel(a.id, ArtikelUpdate(zusatzfelder=falsch), fahrrad)
        assert e.value.status_code == 422


def test_ausgeblendete_werte_bleiben_beim_speichern(fahrrad):
    a = _rad(fahrrad)
    feld = fahrrad.query(Formularfeld).filter_by(schluessel="farbe").one()
    formularfeld_aendern(feld.id, FormularfeldUpdate(ausgeblendet=True), fahrrad)
    # Formular schickt nur sichtbare Felder
    update_artikel(a.id, ArtikelUpdate(zusatzfelder={"modell": "Neu"}), fahrrad)
    a = fahrrad.get(Artikel, a.id)
    assert a.zusatzfelder == {"modell": "Neu", "farbe": "Grau"}


def test_typwechsel_behaelt_nur_passende_felder(fahrrad):
    formularfeld_anlegen(FormularfeldCreate(bereich="dienstleistung", bezeichnung="Modell"), fahrrad)
    a = _rad(fahrrad)
    update_artikel(a.id, ArtikelUpdate(typ="dienstleistung"), fahrrad)
    assert fahrrad.get(Artikel, a.id).zusatzfelder == {"modell": "Kathmandu Hybrid"}


def test_kunde_eigene_felder_auskunft_und_anonymisieren(db):
    formularfeld_anlegen(FormularfeldCreate(bereich="kunde", bezeichnung="Lieblingsfarbe", auf_rechnung=True), db)
    feld = db.query(Formularfeld).one()
    assert feld.schluessel == "lieblingsfarbe" and feld.auf_rechnung is False  # Kunde: Stufe 1 nicht auf Rechnung
    k = create_kunde(KundeCreate(nachname="Muster", zusatzfelder={"lieblingsfarbe": "Rot"}), db)
    kunde = db.get(Kunde, k.id)
    assert kunde.zusatzfelder == {"lieblingsfarbe": "Rot"}
    update_kunde(k.id, KundeUpdate(nachname="Muster", ort="Neu"), db)  # ohne zusatzfelder: unverändert
    assert db.get(Kunde, k.id).zusatzfelder == {"lieblingsfarbe": "Rot"}
    update_kunde(k.id, KundeUpdate(nachname="Muster", zusatzfelder={}), db)  # Leeren
    assert db.get(Kunde, k.id).zusatzfelder is None
    update_kunde(k.id, KundeUpdate(nachname="Muster", zusatzfelder={"lieblingsfarbe": "Blau"}), db)
    kunde = db.get(Kunde, k.id)
    _leere_kundendaten(kunde)
    assert kunde.zusatzfelder is None


def test_feld_loeschen_und_typ_nur_solange_ungenutzt(fahrrad):
    a = _rad(fahrrad)
    farbe = fahrrad.query(Formularfeld).filter_by(schluessel="farbe").one()
    ausstattung = fahrrad.query(Formularfeld).filter_by(schluessel="ausstattung").one()
    with pytest.raises(HTTPException) as e:
        formularfeld_loeschen(farbe.id, fahrrad)
    assert e.value.status_code == 409
    with pytest.raises(HTTPException) as e:
        formularfeld_aendern(farbe.id, FormularfeldUpdate(typ="zahl"), fahrrad)
    assert e.value.status_code == 409
    formularfeld_aendern(ausstattung.id, FormularfeldUpdate(typ="datum"), fahrrad)  # ungenutzt: geht
    formularfeld_loeschen(ausstattung.id, fahrrad)
    liste = {f.schluessel: f for f in formularfelder_liste("artikel", fahrrad)}
    assert "ausstattung" not in liste and liste["farbe"].genutzt is True
    assert a.id


def test_auswahlfeld_braucht_werte(db):
    with pytest.raises(HTTPException) as e:
        formularfeld_anlegen(FormularfeldCreate(bereich="artikel", bezeichnung="Größe", typ="auswahl"), db)
    assert e.value.status_code == 422
    f = formularfeld_anlegen(FormularfeldCreate(bereich="artikel", bezeichnung="Größe", typ="auswahl",
                                                optionen=["S", " M "]), db)
    assert f.optionen == ["S", "M"] and f.schluessel == "groesse"


# --- Rechnung ---------------------------------------------------------------

def _rechnung(db, artikel: Artikel) -> Rechnung:
    r = create_rechnung(RechnungCreate(
        typ="ausgang", datum=date.today(), partner_freitext="Kundin",
        positionen=[RechnungspositionCreate(beschreibung=artikel.bezeichnung, artikel_id=artikel.id,
                                            netto=Decimal("1679.83"), ust_satz=Decimal("19"))],
    ), db)
    return db.get(Rechnung, r.id)


def test_angaben_auf_rechnung_und_einfrieren(fahrrad):
    a = _rad(fahrrad)
    r = _rechnung(fahrrad, a)
    pos = r.positionen[0]
    assert r.ist_entwurf and pos.zusatzfelder is None
    # Entwurf: aktueller Stand, nur Felder mit „auf Rechnung“ (Modell, Rahmennummer), nicht Farbe
    assert positionstext(pos, r) == "Cube Kathmandu\nModell: Kathmandu Hybrid · Rahmennummer: WCU12345"

    finalisiere_rechnung(r.id, fahrrad)
    fahrrad.refresh(pos)
    assert pos.zusatzfelder == [{"bezeichnung": "Modell", "wert": "Kathmandu Hybrid"},
                                {"bezeichnung": "Rahmennummer", "wert": "WCU12345"}]
    # spätere Änderung am Artikel ändert das finalisierte Dokument nicht
    update_artikel(a.id, ArtikelUpdate(zusatzfelder={"modell": "Anders", "rahmennummer": "XYZ"}), fahrrad)
    fahrrad.refresh(pos)
    assert "WCU12345" in positionstext(pos, r)

    unt = {c.name: getattr(fahrrad.query(Unternehmen).one(), c.name)
           for c in Unternehmen.__table__.columns}
    r.absender_snapshot = _absender_snapshot(fahrrad)
    for erzeuge in (generate_rechnung_pdf, generate_rechnung_pdf_vorlage1):
        text_pdf = "".join(p.extract_text() for p in PdfReader(BytesIO(erzeuge(r, unt))).pages)
        einzeilig = " ".join(text_pdf.split())  # schmale Spalte bricht die Zusatzzeile um
        assert "Rahmennummer: WCU12345" in einzeilig and "Grau" not in einzeilig
    assert b"WCU12345" in generate_zugferd_xml(r, unt)


def test_altbestand_ohne_eingefrorene_angaben_bleibt_unveraendert(fahrrad):
    a = _rad(fahrrad)
    r = _rechnung(fahrrad, a)
    # simuliert eine vor Migration 222 finalisierte Rechnung: final, aber nichts eingefroren
    fahrrad.execute(text("UPDATE rechnungen SET ist_entwurf = 0 WHERE id = :i"), {"i": r.id})
    fahrrad.commit()
    fahrrad.expire_all()
    r = fahrrad.get(Rechnung, r.id)
    assert positionstext(r.positionen[0], r) == "Cube Kathmandu"


def test_ohne_felder_bleibt_alles_wie_bisher(db):
    a = create_artikel(ArtikelCreate(typ="artikel", bezeichnung="Schlauch", vk_brutto=Decimal("5")), db)
    r = _rechnung(db, db.get(Artikel, a.id))
    finalisiere_rechnung(r.id, db)
    pos = db.get(Rechnung, r.id).positionen[0]
    assert pos.zusatzfelder == [] and positionstext(pos) == "Schlauch"


# --- Migration --------------------------------------------------------------

def test_migration_222_bestehende_db(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    Base.metadata.create_all(bind=eng)
    with eng.connect() as con:
        con.execute(text("ALTER TABLE unternehmen DROP COLUMN branche"))
        for t in ("kunden", "artikel", "rechnungspositionen"):
            con.execute(text(f"ALTER TABLE {t} DROP COLUMN zusatzfelder"))
        con.execute(text("PRAGMA user_version = 221"))
        con.commit()

    main._run_migrations()
    main._run_migrations()  # zweiter Lauf ändert nichts

    with eng.connect() as con:
        spalten = {
            t: {r[1] for r in con.execute(text(f"PRAGMA table_info({t})")).fetchall()}
            for t in ("unternehmen", "kunden", "artikel", "rechnungspositionen")
        }
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
    assert "branche" in spalten["unternehmen"]
    for t in ("kunden", "artikel", "rechnungspositionen"):
        assert "zusatzfelder" in spalten[t]


def test_mehrzeiliger_text_bis_2000_zeichen_und_einzeilig_auf_rechnung(fahrrad):
    """Textfelder wachsen mit (mehrzeilig): Umbrüche bleiben gespeichert, auf der Rechnung
    stehen sie in einer Zeile."""
    a = _rad(fahrrad, modell="Kathmandu\nHybrid 625")
    assert a.zusatzfelder["modell"] == "Kathmandu\nHybrid 625"
    update_artikel(a.id, ArtikelUpdate(zusatzfelder={"modell": "x" * 2000}), fahrrad)
    with pytest.raises(HTTPException):
        update_artikel(a.id, ArtikelUpdate(zusatzfelder={"modell": "x" * 2001}), fahrrad)
    update_artikel(a.id, ArtikelUpdate(zusatzfelder={"modell": "Kathmandu\nHybrid 625", "rahmennummer": "WCU1"}), fahrrad)
    r = _rechnung(fahrrad, fahrrad.get(Artikel, a.id))
    assert positionstext(r.positionen[0], r).endswith("Modell: Kathmandu, Hybrid 625 · Rahmennummer: WCU1")


# --- Migration 239: EAN als GlobalID (BT-157) in der E-Rechnung -------------

def test_ean_als_gtin_in_der_erechnung(db):
    from utils.zugferd import gtin_gueltig
    assert gtin_gueltig("4006381333931") and gtin_gueltig("96385074")
    assert not gtin_gueltig("4006381333932") and not gtin_gueltig("12345") and not gtin_gueltig(None)
    unt = {c.name: getattr(db.query(Unternehmen).one(), c.name) for c in Unternehmen.__table__.columns}
    a = db.get(Artikel, create_artikel(ArtikelCreate(typ="artikel", bezeichnung="Maus", vk_brutto=Decimal("20"),
                                                     ean="4006381333931"), db).id)
    xml = generate_zugferd_xml(_rechnung(db, a), unt)
    assert b'<ram:GlobalID schemeID="0160">4006381333931</ram:GlobalID>' in xml
    b = db.get(Artikel, create_artikel(ArtikelCreate(typ="artikel", bezeichnung="Kabel", vk_brutto=Decimal("5"),
                                                     ean="4711"), db).id)   # Hausnummer, keine GTIN
    assert b"GlobalID" not in generate_zugferd_xml(_rechnung(db, b), unt)
