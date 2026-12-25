"""Issue #647: geänderte Kundendaten zwischen RechnungsFee und helloCash abgleichen (beide Richtungen,
Feld für Feld gegen den zuletzt abgeglichenen Stand; Widersprüche entscheidet man selbst)."""
import copy
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api import hellocash as hc_api
from database.connection import Base
from database.models import Formularfeld, HelloCashVerknuepfung, Kunde, Unternehmen
from database.seed import seed_nummernkreise
from utils import geheimnisse, hellocash

ERIKA = {"id": 1, "customer_number": 11, "salutation": "Frau", "first_name": "Erika", "last_name": "Rad",
         "company_name": None, "email": "erika@example.de", "phone_number": "+49 171 1234",
         "street": "Ringweg", "house_number": "4", "postal_code": "10115", "city": "Berlin",
         "country_code": "de", "uid_number": None, "tax_number": None, "comment": "Stammkundin",
         "custom_fields": {"Geräte": "Lenovo T14"}}


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    u = Unternehmen(firmenname="Laden", strasse="Weg", hausnummer="1", plz="12345", ort="Ort")
    s.add(u)
    s.commit()
    seed_nummernkreise(s)
    u.hellocash_aktiv = True
    geheimnisse.passwort_setzen(u, "hellocash_token", "geheim")
    s.commit()
    yield s
    s.close()


@pytest.fixture
def kasse(monkeypatch):
    stand = {"kunden": [copy.deepcopy(ERIKA)], "geloescht": [], "puts": []}

    def ohne_felder(k):
        return {x: y for x, y in k.items() if x != "custom_fields"}

    def fake(token, pfad, parameter=None, **kw):
        seite = {"has_more": False}
        methode = kw.get("methode", "GET")
        if pfad == "/customers":
            if (parameter or {}).get("only_trashed"):
                return {"data": stand["geloescht"], "pagination": seite}
            return {"data": [ohne_felder(k) for k in stand["kunden"]], "pagination": seite}
        if pfad == "/custom-fields":
            return {"data": [{"id": 1, "label": "Geräte"}], "pagination": seite}
        if pfad.startswith("/customers/"):
            kid = int(pfad.rsplit("/", 1)[1])
            k = next(k for k in stand["kunden"] if k["id"] == kid)
            if methode == "PUT":
                stand["puts"].append((kid, kw["daten"]))
                k.update(kw["daten"])
                return None
            return {"data": copy.deepcopy(k)}
        raise AssertionError(pfad)

    monkeypatch.setattr(hellocash, "_anfrage", fake)
    return stand


def _abgleich(db, zusatzfelder=False):
    return hc_api.kunden_abgleich(zusatzfelder=zusatzfelder, db=db)


def _erika(db):
    return db.query(Kunde).filter_by(vorname="Erika").one()


def test_aenderung_in_hellocash_kommt_nach_rechnungsfee(db, kasse):
    _abgleich(db)
    kasse["kunden"][0].update(street="Neuer Weg", house_number="7", phone_number="+49 171 9999")
    erg = _abgleich(db)
    k = _erika(db)
    assert (k.strasse, k.hausnummer, k.mobil) == ("Neuer Weg", "7", "+49 171 9999")
    assert erg.geaendert[0].aus_hellocash == ["Straße", "Hausnummer", "Mobil/Telefon"]
    assert kasse["puts"] == [] and erg.abweichungen == []


def test_aenderung_in_rechnungsfee_geht_nach_hellocash(db, kasse):
    _abgleich(db)
    k = _erika(db)
    k.email = "neu@example.de"
    k.ust_idnr = "12/345/67890"
    db.commit()
    erg = _abgleich(db)
    (kid, daten), = kasse["puts"]
    assert kid == 1 and daten["email"] == "neu@example.de" and daten["tax_number"] == "12/345/67890"
    # vollständiger Datensatz, unveränderte Felder bleiben (Kommentar wird nicht angefasst)
    assert daten["street"] == "Ringweg" and daten["comment"] == "Stammkundin" and daten["country_code"] == "de"
    assert erg.geaendert[0].nach_hellocash == ["E-Mail", "USt-IdNr./Steuernummer"]
    assert _abgleich(db).geaendert == [] and len(kasse["puts"]) == 1   # danach gleich, nichts mehr zu tun


def test_beide_seiten_unterschiedlich_geaendert_abweichung(db, kasse):
    _abgleich(db)
    k = _erika(db)
    k.ort = "Potsdam"
    db.commit()
    kasse["kunden"][0]["city"] = "Hamburg"
    erg = _abgleich(db)
    (abw,) = erg.abweichungen
    assert [(f.feld, f.rechnungsfee, f.hellocash) for f in abw.felder] == [("ort", "Potsdam", "Hamburg")]
    assert kasse["puts"] == [] and _erika(db).ort == "Potsdam"
    assert len(_abgleich(db).abweichungen) == 1                       # bleibt bis zur Entscheidung

    hc_api.kunde_abweichung_klaeren("1", hc_api.HelloCashAbweichungAnfrage(auswahl={"ort": "hc"}), db=db)
    assert _erika(db).ort == "Hamburg" and _abgleich(db).abweichungen == []


def test_abweichung_rechnungsfee_gilt_schreibt_nach_hellocash(db, kasse):
    _abgleich(db)
    _erika(db).ort = "Potsdam"
    db.commit()
    kasse["kunden"][0]["city"] = "Hamburg"
    _abgleich(db)
    hc_api.kunde_abweichung_klaeren("1", hc_api.HelloCashAbweichungAnfrage(auswahl={"ort": "rf"}), db=db)
    assert kasse["kunden"][0]["city"] == "Potsdam"
    assert _abgleich(db).abweichungen == []


def test_zuordnen_ohne_stand_meldet_unterschiede_statt_zu_raten(db, kasse):
    k = Kunde(vorname="Erika", nachname="Rad", email="erika@example.de", strasse="Altweg", hausnummer="1",
              plz="10115", ort="Berlin", anrede="frau", mobil="0171 1234", land="DE")
    db.add(k)
    db.commit()
    erg = _abgleich(db)               # gleiche E-Mail/Name → offener Fall
    assert [f.hellocash_id for f in erg.offen] == ["1"]
    hc_api.kunde_klaeren("1", hc_api.HelloCashKundeKlaerenAnfrage(aktion="zuordnen", kunde_id=k.id), db=db)
    erg = _abgleich(db)
    (abw,) = erg.abweichungen         # nur die Anschrift unterscheidet sich (Telefon gleich trotz Schreibweise)
    assert [f.feld for f in abw.felder] == ["strasse", "hausnummer"]
    assert kasse["puts"] == [] and db.get(Kunde, k.id).strasse == "Altweg"


def test_weitere_zuordnung_derselben_person_wird_nicht_abgeglichen(db, kasse):
    _abgleich(db)
    zweite = {**copy.deepcopy(ERIKA), "id": 2, "customer_number": 12, "street": "Allee", "house_number": "8"}
    kasse["kunden"].append(zweite)
    erg = _abgleich(db)
    assert [f.hellocash_id for f in erg.offen] == ["2"]
    hc_api.kunde_klaeren("2", hc_api.HelloCashKundeKlaerenAnfrage(aktion="zuordnen", kunde_id=_erika(db).id), db=db)
    _erika(db).email = "neu@example.de"
    db.commit()
    _abgleich(db)
    assert [kid for kid, _ in kasse["puts"]] == [1]      # nur die erste Verknüpfung
    assert kasse["kunden"][1]["street"] == "Allee"


def test_in_hellocash_geloescht_zuordnung_geloest_kunde_bleibt(db, kasse):
    _abgleich(db)
    kasse["geloescht"] = [kasse["kunden"].pop(0)]
    erg = _abgleich(db)
    assert any("gelöscht" in h for h in erg.hinweise)
    assert db.query(HelloCashVerknuepfung).filter_by(bereich="kunde").count() == 0
    assert db.query(Kunde).filter_by(vorname="Erika").count() == 1


def test_zusatzfelder_nur_aus_hellocash_und_nur_mit_einzelabfrage(db, kasse):
    _abgleich(db)
    feld = db.query(Formularfeld).filter_by(bezeichnung="Geräte").one()
    assert _erika(db).zusatzfelder == {feld.schluessel: "Lenovo T14"}
    kasse["kunden"][0]["custom_fields"] = {"Geräte": "Lenovo T14, Dell XPS"}
    _abgleich(db)                                         # Hintergrund ohne Einzelabfrage: unverändert
    assert _erika(db).zusatzfelder[feld.schluessel] == "Lenovo T14"
    erg = _abgleich(db, zusatzfelder=True)
    assert _erika(db).zusatzfelder[feld.schluessel] == "Lenovo T14, Dell XPS"
    assert "Geräte" in erg.geaendert[0].aus_hellocash
    # in RechnungsFee geändert, in helloCash nicht → RechnungsFee-Wert bleibt
    k = _erika(db)
    k.zusatzfelder = {feld.schluessel: "nur in RechnungsFee"}
    db.commit()
    _abgleich(db, zusatzfelder=True)
    assert _erika(db).zusatzfelder[feld.schluessel] == "nur in RechnungsFee"


def test_uebertragen_setzt_stand_kein_rueckschreiben(db, kasse):
    k = Kunde(kundennummer="KD-1", vorname="Karl", nachname="Neu", mobil="0170 5", land="DE")
    db.add(k)
    db.commit()
    kasse["kunden"].clear()

    original = hellocash._anfrage

    def mit_anlage(token, pfad, parameter=None, **kw):
        if pfad == "/customers" and kw.get("methode") == "POST":
            neu = {**kw["daten"], "id": 7, "customer_number": 70}
            kasse["kunden"].append(neu)
            return {"data": neu}
        return original(token, pfad, parameter, **kw)

    hellocash._anfrage = mit_anlage
    try:
        hc_api.kunde_uebertragen(k.id, db=db)
        erg = _abgleich(db)
    finally:
        hellocash._anfrage = original
    assert erg.geaendert == [] and erg.abweichungen == [] and kasse["puts"] == []


def test_migration_237(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    with eng.connect() as con:
        con.execute(text("CREATE TABLE unternehmen (id INTEGER PRIMARY KEY, firmenname TEXT, "
                         "hellocash_kunden_intervall INTEGER NOT NULL DEFAULT 0)"))
        con.execute(text("CREATE TABLE hellocash_verknuepfungen (id INTEGER PRIMARY KEY, bereich VARCHAR(20) NOT NULL, "
                         "hellocash_id VARCHAR(40) NOT NULL, ziel_id INTEGER NOT NULL, hellocash_nummer VARCHAR(40))"))
        con.execute(text("PRAGMA user_version = 236"))
        con.commit()
    main._run_migrations()
    main._run_migrations()
    with eng.connect() as con:
        spalten = {r[1] for r in con.execute(text("PRAGMA table_info(hellocash_verknuepfungen)"))}
        assert "abgleich_stand" in spalten
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
