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
    """Artikel wie GET /articles/{id} der helloCash-API v2 ihn liefert."""
    a = {"id": id_, "name": name, "code": "", "ean_code": "", "tax_rate": 19,
         "gross_selling_price": 11.9, "purchase_price": 5, "unit": "Stk.", "stocks": 12, "min_stocks": 2,
         "stock_status": 1, "negative_stock": False, "comment": "", "category_id": None, "category": None}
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
    erg = uebernehmen(db, artikel=[_hc_artikel(10, "Klingel", code="KL-1", category_id=3,
                                               category={"id": 3, "name": "Zubehör"})],
                      dienstleistungen=None, kunden=None)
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
    erg = uebernehmen(db, artikel=[_hc_artikel("11", "Pumpe", stock_status=2)],
                      dienstleistungen=None, kunden=None)
    assert not db.get(Artikel, erg["artikel"][0]["ziel_id"]).lager_aktiv
    db.query(Unternehmen).first().lagerführung_aktiv = False
    erg = uebernehmen(db, artikel=[_hc_artikel("12", "Sattel")], dienstleistungen=None, kunden=None)
    assert not db.get(Artikel, erg["artikel"][0]["ziel_id"]).lager_aktiv
    assert "Lagerführung" in erg["hinweise"][0]


def test_vorhandener_artikel_ueber_ean_verknuepft_mit_bestandskorrektur(db):
    vorhanden = _ein_artikel(db, artikelcode="4006381333931", bestand_aktuell=Decimal("3"))
    erg = uebernehmen(db, artikel=[_hc_artikel("20", "Fahrradschlauch 28", ean_code="4006381333931")],
                      dienstleistungen=None, kunden=None)
    z = erg["artikel"][0]
    assert z["aktion"] == "verknuepfen" and z["ziel_id"] == vorhanden.id
    assert (z["bestand_alt"], z["bestand_neu"]) == ("3", "12")
    assert vorhanden.bezeichnung == "Schlauch"            # Stammdaten bleiben unverändert
    assert vorhanden.lager_aktiv and vorhanden.bestand_aktuell == Decimal("12")
    b = db.query(Lagerbewegung).one()
    assert (b.art, b.menge, b.kommentar) == ("korrektur", Decimal("9"), "Anfangsbestand aus helloCash")
    assert db.query(Artikel).count() == 1


def test_verknuepfter_artikel_uebernimmt_minusbestand_erlaubt(db):
    a = _ein_artikel(db, bezeichnung="Lizenz")
    b = _ein_artikel(db, bezeichnung="Reifen", artikelnummer="ART-9002", mindestbestand=Decimal("4"))
    uebernehmen(db, artikel=[_hc_artikel("21", "Lizenz", stocks=-7, min_stocks=0, negative_stock=True),
                             _hc_artikel("22", "Reifen", stocks=-1)], dienstleistungen=None, kunden=None)
    assert (a.bestand_aktuell, a.minusbestand_erlaubt, a.mindestbestand) == (Decimal("-7"), True, Decimal("0"))
    assert (b.bestand_aktuell, b.minusbestand_erlaubt, b.mindestbestand) == (Decimal("-1"), False, Decimal("4"))


def test_minus_erlaubnis_bei_schon_uebernommenen_nachtragen(db):
    arten = {"21": (None, True), "22": (None, False), "23": ('{"felder": {"minusbestand": "1"}}', True)}
    artikel = {}
    for i, (stand, _) in arten.items():
        artikel[i] = _ein_artikel(db, bezeichnung=f"A{i}", artikelnummer=f"ART-{i}", lager_aktiv=True, bestand_aktuell=Decimal("-2"))
        db.add(HelloCashVerknuepfung(bereich="artikel", hellocash_id=i, ziel_id=artikel[i].id, abgleich_stand=stand))
    db.flush()
    erg = uebernehmen(db, artikel=[_hc_artikel(i, f"A{i}", stocks=-9, negative_stock=f) for i, (_, f) in arten.items()],
                      dienstleistungen=None, kunden=None)
    # nur erlaubt in helloCash und noch nie abgeglichen; 23 wurde in RechnungsFee bewusst abgeschaltet
    assert [bool(a.minusbestand_erlaubt) for a in artikel.values()] == [True, False, False]
    assert erg["artikel"][0]["grund"] == "ergänzt: Minusbestand erlaubt"
    assert {a.bestand_aktuell for a in artikel.values()} == {Decimal("-2")}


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
    erg = uebernehmen(db, artikel=[_hc_artikel("50", "Import", tax_rate=20)],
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
        {"id": 1, "name": "inspektion", "ean_code": "", "tax_rate": 19, "gross_selling_price": 49,
         "comment": ""},
        {"id": 2, "name": "Schlauch wechseln", "ean_code": "", "tax_rate": 19, "gross_selling_price": 8,
         "comment": "inkl. Montage"},
    ])
    assert erg["dienstleistungen"][0]["ziel_id"] == vorhanden.id
    neu = db.get(Artikel, erg["dienstleistungen"][1]["ziel_id"])
    assert (neu.typ, neu.vk_brutto, neu.beschreibung, neu.lager_aktiv) == ("dienstleistung", Decimal("8.00"), "inkl. Montage", False)
    assert db.query(HelloCashVerknuepfung).filter_by(bereich="dienstleistung").count() == 2


def _hc_dl(i, name, kat):
    return {"id": i, "name": name, "ean_code": "", "tax_rate": 19, "gross_selling_price": 8, "comment": "",
            "category_id": 3 if kat else None, "category": {"id": 3, "name": kat} if kat else None}


def test_servicegruppe_wird_angelegt_und_nachgetragen(db):
    alt = _ein_artikel(db, typ="dienstleistung", bezeichnung="Inspektion")
    leer = _ein_artikel(db, typ="dienstleistung", bezeichnung="Bewusst ohne", artikelnummer="ART-9002")
    db.add_all([HelloCashVerknuepfung(bereich="dienstleistung", hellocash_id="1", ziel_id=alt.id),
                HelloCashVerknuepfung(bereich="dienstleistung", hellocash_id="3", ziel_id=leer.id,
                                      abgleich_stand='{"felder": {"gruppe": "Werkstatt"}}')])
    db.flush()
    erg = uebernehmen(db, artikel=None, kunden=None, dienstleistungen=[
        _hc_dl(1, "Inspektion", "Werkstatt"), _hc_dl(2, "Schlauch wechseln", "Werkstatt"),
        _hc_dl(3, "Bewusst ohne", "Werkstatt"), _hc_dl(4, "Beratung", None)])
    zeilen = erg["dienstleistungen"]
    neu, ohne = (db.get(Artikel, zeilen[i]["ziel_id"]) for i in (1, 3))
    assert (neu.gruppe_obj.typ, neu.gruppe_obj.name) == ("dienstleistung", "Werkstatt")
    assert alt.gruppe_id == neu.gruppe_id and zeilen[0]["grund"] == "ergänzt: Servicegruppe Werkstatt"
    assert leer.gruppe_id is None and ohne.gruppe_id is None


def test_kunden_neu_und_ueber_email_verknuepft(db):
    db.add(Kunde(vorname="Max", nachname="Muster", email="max@example.de", kundennummer="K-1"))
    db.flush()
    erg = uebernehmen(db, artikel=None, dienstleistungen=None, kunden=[
        {"id": 1, "first_name": "Maximilian", "last_name": "Muster", "email": "MAX@example.de"},
        {"id": 2, "salutation": "Frau", "first_name": "Erika", "last_name": "Rad",
         "company_name": None, "street": "Ringweg", "house_number": "4", "postal_code": "10115",
         "city": "Berlin", "country_code": "de", "email": "erika@example.de", "phone_number": "030 1",
         "comment": "Stammkundin"},
        {"id": 3, "first_name": None, "last_name": None, "company_name": None},
    ])
    aktionen = [z["aktion"] for z in erg["kunden"]]
    assert aktionen == ["verknuepfen", "neu", "uebersprungen"]
    k = db.get(Kunde, erg["kunden"][1]["ziel_id"])
    # helloCash-Telefon ist das Handy → Mobil (Festnetz käme aus dem Kundenfeld „Festnetz“)
    assert (k.anrede, k.land, k.ort, k.mobil, k.telefon, k.notizen) == ("frau", "DE", "Berlin", "030 1", None, "Stammkundin")
    assert k.kundennummer and k.kundennummer != "K-1"   # ohne helloCash-Nummer: eigener Nummernkreis


def test_kundennummer_aus_eigenem_nummernkreis_hellocash_nr_am_kunden(db):
    db.add(Kunde(firmenname="Alt GmbH", email="alt@example.de", kundennummer="KD-0099"))
    db.flush()
    liste = [
        {"id": 1, "customer_number": 12, "company_name": "Neu KG"},
        {"id": 2, "customer_number": 13, "company_name": "Alt GmbH", "email": "alt@example.de"},
    ]
    erg = uebernehmen(db, artikel=None, dienstleistungen=None, kunden=liste)
    neu, alt = erg["kunden"]
    k_neu, k_alt = db.get(Kunde, neu["ziel_id"]), db.get(Kunde, alt["ziel_id"])
    assert k_neu.kundennummer == "KD-0001"           # Nummernkreis, nicht die helloCash-Nummer
    assert k_alt.kundennummer == "KD-0099"           # vorhandene Nummer bleibt
    db.expire_all()
    assert (k_neu.hellocash_nr, k_alt.hellocash_nr) == ("12", "13")

    # Nummer in helloCash geändert: wird beim nächsten Lauf nachgezogen
    liste[0]["customer_number"] = 120
    uebernehmen(db, artikel=None, dienstleistungen=None, kunden=liste)
    db.expire_all()
    assert db.get(Kunde, neu["ziel_id"]).hellocash_nr == "120"


def test_kunde_response_liefert_hellocash_nr(db):
    from api.schemas import KundeResponse
    erg = uebernehmen(db, artikel=None, dienstleistungen=None,
                      kunden=[{"id": 1, "customer_number": 7, "company_name": "Neu KG"}])
    db.commit()
    db.expire_all()
    k = db.get(Kunde, erg["kunden"][0]["ziel_id"])
    assert KundeResponse.model_validate(k).hellocash_nr == "7"


# --- Kunden: Telefon, Zusatzfelder ------------------------------------------------------------

def _hc_kunde(**extra):
    k = {"id": 31, "customer_number": 7, "company_name": "Büro Meyer", "email": "meyer@example.org",
         "phone_number": "0171 1234567",
         "custom_fields": {"Festnetz": "040 998877", "Geräte": "Lenovo T14, HP LaserJet", "OS": "Windows 11"}}
    k.update(extra)
    return k


def test_neuer_kunde_handy_festnetz_und_zusatzfelder(db):
    from database.models import Formularfeld
    erg = uebernehmen(db, artikel=None, dienstleistungen=None, kunden=[_hc_kunde()])
    k = db.query(Kunde).one()
    assert (k.mobil, k.telefon) == ("0171 1234567", "040 998877")
    felder = {f.bezeichnung: f for f in db.query(Formularfeld).filter_by(bereich="kunde")}
    assert set(felder) == {"Geräte", "OS"} and all(f.typ == "text" for f in felder.values())
    assert k.zusatzfelder == {felder["Geräte"].schluessel: "Lenovo T14, HP LaserJet", felder["OS"].schluessel: "Windows 11"}
    assert any("Geräte, OS" in h for h in erg["hinweise"])


def test_vorhandenes_feld_und_vorhandene_werte_bleiben(db):
    from database.models import Formularfeld
    db.add(Formularfeld(bereich="kunde", schluessel="os", bezeichnung="OS", typ="text"))
    kunde = Kunde(firmenname="Büro Meyer", email="meyer@example.org", telefon="0171 1234567",
                  zusatzfelder={"os": "macOS"})
    db.add(kunde)
    db.commit()
    erg = uebernehmen(db, artikel=None, dienstleistungen=None, kunden=[_hc_kunde()])
    z = erg["kunden"][0]
    assert z["aktion"] == "verknuepfen" and "ergänzt" in z["grund"]
    db.commit()
    # Handy stand aus einer früheren Übernahme unter Telefon → wandert nach Mobil, Festnetz rückt nach
    assert (kunde.mobil, kunde.telefon) == ("0171 1234567", "040 998877")
    assert kunde.zusatzfelder["os"] == "macOS"   # schon ausgefüllt → unverändert
    assert db.query(Formularfeld).filter_by(bereich="kunde", bezeichnung="OS").count() == 1
    # zweiter Lauf (schon verknüpft) ändert nichts mehr
    erg2 = uebernehmen(db, artikel=None, dienstleistungen=None, kunden=[_hc_kunde()])
    assert erg2["kunden"][0]["aktion"] == "verknuepft" and erg2["kunden"][0]["grund"] == ""


def test_kunden_mit_zusatzfeldern_einzelabfrage_nur_bei_feldern(monkeypatch):
    seite = {"total": 1, "limit": 250, "offset": 0, "has_more": False}
    aufrufe = []

    def fake(token, pfad, parameter=None, **_):
        aufrufe.append(pfad)
        return {
            "/customers": {"data": [{"id": 31, "company_name": "Büro Meyer"}], "pagination": seite},
            "/custom-fields": {"data": [{"id": 1, "label": "OS"}], "pagination": seite},
            "/customers/31": {"data": _hc_kunde()},
        }[pfad]
    monkeypatch.setattr(hellocash, "_anfrage", fake)
    assert hellocash.kunden_mit_zusatzfeldern("t")[0]["custom_fields"]["OS"] == "Windows 11"
    assert aufrufe == ["/customers", "/custom-fields", "/customers/31"]


# --- Endpunkt ---------------------------------------------------------------------------------

def _fake_api(monkeypatch):
    """Antworten wie die helloCash-API v2: Listen ohne Bestand, Details je Artikel."""
    seite = {"total": 1, "limit": 250, "offset": 0, "has_more": False}
    detail = _hc_artikel(70, "Lenkerband", category={"id": 1, "name": "Zubehör"})
    liste = {k: v for k, v in detail.items() if k not in ("stocks", "min_stocks", "stock_status", "category")}
    aufrufe = []

    def fake(token, pfad, parameter=None, **_):
        aufrufe.append(pfad)
        return {
            "/articles": {"data": [liste], "pagination": seite},
            "/articles/70": {"data": detail},
            "/services": {"data": [], "pagination": {**seite, "total": 0}},
            "/customers": {"data": [{"id": 9, "customer_number": 4, "company_name": "Radclub e. V."}],
                           "pagination": seite},
            "/custom-fields": {"data": [], "pagination": {**seite, "total": 0}},
        }[pfad]
    monkeypatch.setattr(hellocash, "_anfrage", fake)
    return aufrufe


def test_endpunkt_vorschau_speichert_nichts(db, monkeypatch):
    import time
    from utils import hellocash_laden
    u = db.query(Unternehmen).first()
    u.hellocash_aktiv = True
    geheimnisse.passwort_setzen(u, "hellocash_token", "geheim")
    db.commit()
    _fake_api(monkeypatch)
    anfrage = hc_api.HelloCashUebernahmeAnfrage()
    hellocash_laden.verwerfen()
    hc_api.stammdaten_laden(anfrage, db=db)
    for _i in range(200):
        if not hellocash_laden.laeuft():
            break
        time.sleep(0.02)
    assert hc_api.stammdaten_ladestand()["fertig"]
    erg = hc_api.stammdaten_uebernehmen(anfrage, vorschau=True, db=db)
    assert erg.vorschau and [z.aktion for z in erg.artikel] == ["neu"] and erg.kunden[0].aktion == "neu"
    assert db.query(Artikel).count() == 0 and db.query(Kunde).count() == 0
    assert db.query(HelloCashVerknuepfung).count() == 0

    erg = hc_api.stammdaten_uebernehmen(hc_api.HelloCashUebernahmeAnfrage(kunden=False), vorschau=False, db=db)
    assert erg.kunden == [] and db.query(Artikel).count() == 1 and db.query(Kunde).count() == 0
    a = db.query(Artikel).one()   # Bestand und Warengruppe aus der Einzelabfrage
    assert a.bestand_aktuell == Decimal("12") and db.get(ArtikelGruppe, a.gruppe_id).name == "Zubehör"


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
