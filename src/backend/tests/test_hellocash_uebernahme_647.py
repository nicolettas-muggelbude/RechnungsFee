"""Issue #647 Stufe 1: Übernahme von Artikeln, Dienstleistungen, Kunden und Anfangsbeständen aus
helloCash (Abgleich, Verknüpfung, Vorschau ohne Speichern)."""
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api import hellocash as hc_api
from database.connection import Base
from database.models import (
    Artikel, ArtikelGruppe, HelloCashVerknuepfung, Kunde, Lagerbewegung, Unternehmen,
)
from database.seed import seed_nummernkreise, seed_ust_saetze
from utils import geheimnisse, hellocash
from utils.hellocash_uebernahme import uebernehmen


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Laden GmbH", strasse="Weg", hausnummer="1", plz="12345", ort="Ort",
                      lagerführung_aktiv=True))
    s.commit()
    seed_ust_saetze(s)
    seed_nummernkreise(s)
    s.commit()
    yield s
    s.close()


def _hc_artikel(id_, name, **extra):
    a = {"article_id": id_, "article_name": name, "article_code": "", "article_eanCode": "",
         "article_taxRate": "19.00", "article_gross_sellingPrice": "11.90", "article_net_purchasePrice": "5.00",
         "article_unit": "Stk.", "article_stock": "12", "article_minStock": "2", "article_stockStatus": 1,
         "article_negativeStock": False, "article_comment": "", "article_category_id": None}
    a.update(extra)
    return a


def _ein_artikel(db, **kw):
    a = Artikel(artikelnummer=kw.pop("artikelnummer", "ART-9001"), typ=kw.pop("typ", "artikel"),
                bezeichnung=kw.pop("bezeichnung", "Schlauch"), steuersatz=Decimal("19"),
                vk_brutto=Decimal("5"), vk_netto=Decimal("4.2017"), **kw)
    db.add(a)
    db.flush()
    return a


# --- Artikel ----------------------------------------------------------------------------------

def test_neuer_artikel_mit_preis_gruppe_und_anfangsbestand(db):
    erg = uebernehmen(db, artikel=[_hc_artikel("10", "Klingel", article_code="KL-1", article_category_id=3)],
                      dienstleistungen=None, kunden=None, kategorien={"3": "Zubehör"})
    z = erg["artikel"][0]
    assert z["aktion"] == "neu" and z["bestand_neu"] == "12"
    a = db.get(Artikel, z["ziel_id"])
    assert (a.typ, a.einheit, a.artikelcode) == ("artikel", "Stück", "KL-1")
    assert a.vk_brutto == Decimal("11.90") and a.vk_netto == Decimal("10.0000")
    assert a.ek_netto == Decimal("5.00") and a.ek_brutto == Decimal("5.95")
    assert a.lager_aktiv and a.bestand_aktuell == Decimal("12") and a.mindestbestand == Decimal("2")
    assert db.get(ArtikelGruppe, a.gruppe_id).name == "Zubehör"
    v = db.query(HelloCashVerknuepfung).one()
    assert (v.bereich, v.hellocash_id, v.ziel_id) == ("artikel", "10", a.id)


def test_bestand_nicht_gefuehrt_oder_ohne_lagerfuehrung(db):
    erg = uebernehmen(db, artikel=[_hc_artikel("11", "Pumpe", article_stockStatus=2)],
                      dienstleistungen=None, kunden=None)
    assert not db.get(Artikel, erg["artikel"][0]["ziel_id"]).lager_aktiv
    db.query(Unternehmen).first().lagerführung_aktiv = False
    erg = uebernehmen(db, artikel=[_hc_artikel("12", "Sattel")], dienstleistungen=None, kunden=None)
    assert not db.get(Artikel, erg["artikel"][0]["ziel_id"]).lager_aktiv
    assert "Lagerführung" in erg["hinweise"][0]


def test_vorhandener_artikel_ueber_ean_verknuepft_mit_bestandskorrektur(db):
    vorhanden = _ein_artikel(db, artikelcode="4006381333931", bestand_aktuell=Decimal("3"))
    erg = uebernehmen(db, artikel=[_hc_artikel("20", "Fahrradschlauch 28", article_eanCode="4006381333931")],
                      dienstleistungen=None, kunden=None)
    z = erg["artikel"][0]
    assert z["aktion"] == "verknuepfen" and z["ziel_id"] == vorhanden.id
    assert (z["bestand_alt"], z["bestand_neu"]) == ("3", "12")
    assert vorhanden.bezeichnung == "Schlauch"            # Stammdaten bleiben unverändert
    assert vorhanden.lager_aktiv and vorhanden.bestand_aktuell == Decimal("12")
    b = db.query(Lagerbewegung).one()
    assert (b.art, b.menge, b.kommentar) == ("korrektur", Decimal("9"), "Anfangsbestand aus helloCash")
    assert db.query(Artikel).count() == 1


def test_zweiter_lauf_aendert_nichts(db):
    hc = [_hc_artikel("30", "Kette")]
    uebernehmen(db, artikel=hc, dienstleistungen=None, kunden=None)
    a = db.query(Artikel).one()
    a.bestand_aktuell = Decimal("5")                       # inzwischen in RechnungsFee verkauft
    erg = uebernehmen(db, artikel=hc, dienstleistungen=None, kunden=None)
    assert erg["artikel"][0]["aktion"] == "verknuepft"
    assert db.query(Artikel).count() == 1 and a.bestand_aktuell == Decimal("5")


def test_mehrdeutig_und_schon_vergeben_werden_uebersprungen(db):
    _ein_artikel(db, artikelnummer="ART-1", bezeichnung="Licht")
    _ein_artikel(db, artikelnummer="ART-2", bezeichnung="Licht")
    erg = uebernehmen(db, artikel=[_hc_artikel("40", "Licht")], dienstleistungen=None, kunden=None)
    assert erg["artikel"][0]["aktion"] == "uebersprungen" and "mehrere" in erg["artikel"][0]["grund"]

    _ein_artikel(db, artikelnummer="ART-3", bezeichnung="Reifen")
    erg = uebernehmen(db, artikel=[_hc_artikel("41", "Reifen"), _hc_artikel("42", "Reifen")],
                      dienstleistungen=None, kunden=None)
    assert [z["aktion"] for z in erg["artikel"]] == ["verknuepfen", "uebersprungen"]


def test_unbekannter_steuersatz_wird_uebersprungen(db):
    erg = uebernehmen(db, artikel=[_hc_artikel("50", "Import", article_taxRate="20.00")],
                      dienstleistungen=None, kunden=None)
    assert erg["artikel"][0]["aktion"] == "uebersprungen" and "20 %" in erg["artikel"][0]["grund"]
    assert db.query(Artikel).count() == 0


def test_geloeschtes_ziel_gilt_als_nicht_verknuepft(db):
    uebernehmen(db, artikel=[_hc_artikel("60", "Bremse")], dienstleistungen=None, kunden=None)
    db.delete(db.query(Artikel).one())
    db.flush()
    erg = uebernehmen(db, artikel=[_hc_artikel("60", "Bremse")], dienstleistungen=None, kunden=None)
    assert erg["artikel"][0]["aktion"] == "neu"
    assert db.query(HelloCashVerknuepfung).count() == 1


# --- Dienstleistungen und Kunden --------------------------------------------------------------

def test_dienstleistung_neu_und_ueber_namen_verknuepft(db):
    vorhanden = _ein_artikel(db, typ="dienstleistung", bezeichnung="Inspektion")
    erg = uebernehmen(db, artikel=None, kunden=None, dienstleistungen=[
        {"service_id": "1", "service_name": "inspektion", "service_eanCode": "", "service_taxRate": "19.00",
         "service_gross_sellingPrice": "49.00", "service_comment": ""},
        {"service_id": "2", "service_name": "Schlauch wechseln", "service_eanCode": "", "service_taxRate": "19.00",
         "service_gross_sellingPrice": "8.00", "service_comment": "inkl. Montage"},
    ])
    assert erg["dienstleistungen"][0]["ziel_id"] == vorhanden.id
    neu = db.get(Artikel, erg["dienstleistungen"][1]["ziel_id"])
    assert (neu.typ, neu.vk_brutto, neu.beschreibung, neu.lager_aktiv) == ("dienstleistung", Decimal("8.00"), "inkl. Montage", False)
    assert db.query(HelloCashVerknuepfung).filter_by(bereich="dienstleistung").count() == 2


def test_kunden_neu_und_ueber_email_verknuepft(db):
    db.add(Kunde(vorname="Max", nachname="Muster", email="max@example.de", kundennummer="K-1"))
    db.flush()
    erg = uebernehmen(db, artikel=None, dienstleistungen=None, kunden=[
        {"user_id": 1, "user_firstname": "Maximilian", "user_surname": "Muster", "user_email": "MAX@example.de"},
        {"user_id": 2, "user_salutation": "Frau", "user_firstname": "Erika", "user_surname": "Rad",
         "user_company": None, "user_street": "Ringweg", "user_houseNumber": "4", "user_postalCode": "10115",
         "user_city": "Berlin", "user_country": "de", "user_email": "erika@example.de", "user_phoneNumber": "030 1"},
        {"user_id": 3, "user_firstname": None, "user_surname": None, "user_company": None},
    ])
    aktionen = [z["aktion"] for z in erg["kunden"]]
    assert aktionen == ["verknuepfen", "neu", "uebersprungen"]
    k = db.get(Kunde, erg["kunden"][1]["ziel_id"])
    assert (k.anrede, k.land, k.ort, k.telefon) == ("frau", "DE", "Berlin", "030 1")
    assert k.kundennummer and k.kundennummer != "K-1"   # ohne helloCash-Nummer: eigener Nummernkreis


def test_kundennummer_aus_eigenem_nummernkreis_hellocash_nr_am_kunden(db):
    db.add(Kunde(firmenname="Alt GmbH", email="alt@example.de", kundennummer="KD-0099"))
    db.flush()
    liste = [
        {"user_id": 1, "user_number": 12, "user_company": "Neu KG"},
        {"user_id": 2, "user_number": 13, "user_company": "Alt GmbH", "user_email": "alt@example.de"},
    ]
    erg = uebernehmen(db, artikel=None, dienstleistungen=None, kunden=liste)
    neu, alt = erg["kunden"]
    k_neu, k_alt = db.get(Kunde, neu["ziel_id"]), db.get(Kunde, alt["ziel_id"])
    assert k_neu.kundennummer == "KD-0001"           # Nummernkreis, nicht die helloCash-Nummer
    assert k_alt.kundennummer == "KD-0099"           # vorhandene Nummer bleibt
    db.expire_all()
    assert (k_neu.hellocash_nr, k_alt.hellocash_nr) == ("12", "13")

    # Nummer in helloCash geändert: wird beim nächsten Lauf nachgezogen
    liste[0]["user_number"] = 120
    uebernehmen(db, artikel=None, dienstleistungen=None, kunden=liste)
    db.expire_all()
    assert db.get(Kunde, neu["ziel_id"]).hellocash_nr == "120"


def test_kunde_response_liefert_hellocash_nr(db):
    from api.schemas import KundeResponse
    erg = uebernehmen(db, artikel=None, dienstleistungen=None,
                      kunden=[{"user_id": 1, "user_number": 7, "user_company": "Neu KG"}])
    db.commit()
    db.expire_all()
    k = db.get(Kunde, erg["kunden"][0]["ziel_id"])
    assert KundeResponse.model_validate(k).hellocash_nr == "7"


# --- Endpunkt ---------------------------------------------------------------------------------

def _fake_api(monkeypatch):
    def fake(token, pfad, parameter=None):
        return {
            "/articles": {"articles": [_hc_artikel("70", "Lenkerband")]},
            "/articles/categories": {"categories": []},
            "/services": {"services": []},
            "/users": {"users": [{"user_id": 9, "user_company": "Radclub e. V."}]},
        }[pfad]
    monkeypatch.setattr(hellocash, "_anfrage", fake)


def test_endpunkt_vorschau_speichert_nichts(db, monkeypatch):
    u = db.query(Unternehmen).first()
    u.hellocash_aktiv = True
    geheimnisse.passwort_setzen(u, "hellocash_token", "geheim")
    db.commit()
    _fake_api(monkeypatch)
    anfrage = hc_api.HelloCashUebernahmeAnfrage()
    erg = hc_api.stammdaten_uebernehmen(anfrage, vorschau=True, db=db)
    assert erg.vorschau and [z.aktion for z in erg.artikel] == ["neu"] and erg.kunden[0].aktion == "neu"
    assert db.query(Artikel).count() == 0 and db.query(Kunde).count() == 0
    assert db.query(HelloCashVerknuepfung).count() == 0

    erg = hc_api.stammdaten_uebernehmen(hc_api.HelloCashUebernahmeAnfrage(kunden=False), vorschau=False, db=db)
    assert erg.kunden == [] and db.query(Artikel).count() == 1 and db.query(Kunde).count() == 0


# --- Migration --------------------------------------------------------------------------------

def test_migration_228_229(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    with eng.connect() as con:
        con.execute(text("CREATE TABLE unternehmen (id INTEGER PRIMARY KEY, firmenname TEXT)"))
        con.execute(text("PRAGMA user_version = 227"))
        con.commit()
    main._run_migrations()
    main._run_migrations()
    with eng.connect() as con:
        spalten = {r[1] for r in con.execute(text("PRAGMA table_info(hellocash_verknuepfungen)"))}
        assert {"bereich", "hellocash_id", "ziel_id", "hellocash_nummer"} <= spalten
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
