"""Issue #647: neue Kunden aus helloCash laufend abgleichen (Hintergrund + „Aus helloCash“ in der
Kundenliste). Ohne möglichen Treffer anlegen, sonst als offenen Fall melden – nie automatisch
zusammenführen. Klären: zuordnen (mehrere helloCash-Kunden → ein Kunde, abweichende Anschrift als
zusätzliche Adresse), eigener Kunde, ignorieren."""
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api import hellocash as hc_api
from database.connection import Base
from database.models import HelloCashVerknuepfung, Kunde, KundeLieferadresse, Unternehmen
from database.seed import seed_nummernkreise
from utils import geheimnisse, hellocash
from utils.hellocash_uebernahme import uebernehmen

KANZLEI_BERG = {"id": 1, "customer_number": 11, "company_name": "Kanzlei Liese", "first_name": "Lotte",
                "last_name": "Liese", "street": "Bergstr.", "house_number": "4", "postal_code": "10115",
                "city": "Berlin", "email": "kanzlei@liese.de"}
KANZLEI_ALLEE = {**KANZLEI_BERG, "id": 2, "customer_number": 12, "street": "Allee", "house_number": "8",
                 "email": "allee@liese.de"}
PRIVAT = {"id": 3, "customer_number": 13, "company_name": None, "first_name": "Lotte", "last_name": "Liese",
          "street": "Bergstr.", "house_number": "4", "postal_code": "10115", "city": "Berlin",
          "email": "lotte@privat.de"}
NEU = {"id": 4, "customer_number": 14, "first_name": "Karl", "last_name": "Kunde", "email": "karl@example.de"}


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
    """helloCash mit änderbarer Kundenliste; keine eigenen Kundenfelder."""
    stand = {"kunden": [KANZLEI_BERG, KANZLEI_ALLEE, PRIVAT, NEU]}
    aufrufe = []

    def fake(token, pfad, parameter=None, **kw):
        aufrufe.append(pfad)
        seite = {"has_more": False}
        if pfad == "/customers" and kw.get("methode", "GET") == "POST":
            neu = {**kw["daten"], "id": 500 + len(stand["kunden"]), "customer_number": 900}
            stand["kunden"].append(neu)
            return {"data": neu}
        if pfad == "/customers":
            if (parameter or {}).get("only_trashed"):
                return {"data": stand.get("geloescht", []), "pagination": seite}
            return {"data": stand["kunden"], "pagination": seite}
        if pfad.startswith("/customers/") and kw.get("methode") == "PUT":
            kid = int(pfad.rsplit("/", 1)[1])
            k = next(k for k in stand["kunden"] if k["id"] == kid)
            k.update(kw["daten"])
            stand.setdefault("puts", []).append((kid, kw["daten"]))
            return None
        if pfad == "/custom-fields":
            return {"data": [], "pagination": seite}
        if pfad.startswith("/customers/"):
            kid = int(pfad.rsplit("/", 1)[1])
            return {"data": next(k for k in stand["kunden"] if k["id"] == kid)}
        raise AssertionError(pfad)

    monkeypatch.setattr(hellocash, "_anfrage", fake)
    stand["aufrufe"] = aufrufe
    return stand


def _klaeren(db, hc_id, aktion, kunde_id=None):
    return hc_api.kunde_klaeren(str(hc_id), hc_api.HelloCashKundeKlaerenAnfrage(aktion=aktion, kunde_id=kunde_id), db=db)


def test_ohne_treffer_angelegt_dubletten_offen(db, kasse):
    erg = hc_api.kunden_abgleich(db=db)
    assert [a.name for a in erg.angelegt] == ["Kanzlei Liese", "Karl Kunde"]
    offen = {f.hellocash_id: f for f in erg.offen}
    assert set(offen) == {"2", "3"}           # Allee (gleiche Firma) und privat (gleicher Name)
    kanzlei = db.query(Kunde).filter_by(firmenname="Kanzlei Liese").one()
    assert [v.kunde_id for v in offen["3"].vorschlaege] == [kanzlei.id]
    assert offen["2"].anschrift == "Allee 8, 10115 Berlin" and offen["2"].person == "Lotte Liese"
    # zweiter Lauf: Angelegte sind verknüpft, offene Fälle bleiben offen, nichts doppelt
    erg2 = hc_api.kunden_abgleich(db=db)
    assert erg2.angelegt == [] and {f.hellocash_id for f in erg2.offen} == {"2", "3"}
    assert db.query(Kunde).count() == 2


def test_zuordnen_mit_zusaetzlicher_adresse_und_privat_eigener_kunde(db, kasse):
    hc_api.kunden_abgleich(db=db)
    kanzlei = db.query(Kunde).filter_by(firmenname="Kanzlei Liese").one()

    erg = _klaeren(db, 2, "zuordnen", kanzlei.id)
    assert erg.adresse_ergaenzt is True
    adresse = db.query(KundeLieferadresse).filter_by(kunde_id=kanzlei.id).one()
    assert (adresse.strasse, adresse.hausnummer, adresse.bezeichnung) == ("Allee", "8", "aus helloCash")
    assert adresse.name is None and adresse.email == "allee@liese.de"
    assert {v.hellocash_id for v in db.query(HelloCashVerknuepfung).filter_by(bereich="kunde", ziel_id=kanzlei.id)} == {"1", "2"}

    privat = _klaeren(db, 3, "anlegen")
    k = db.get(Kunde, privat.kunde_id)
    assert k.id != kanzlei.id and k.firmenname is None and (k.vorname, k.nachname) == ("Lotte", "Liese")

    assert hc_api.kunden_abgleich(db=db).offen == []
    with pytest.raises(HTTPException) as e:   # schon geklärt
        _klaeren(db, 2, "zuordnen", kanzlei.id)
    assert e.value.status_code == 409


def test_gleiche_anschrift_keine_zusaetzliche_adresse(db, kasse):
    hc_api.kunden_abgleich(db=db)
    kanzlei = db.query(Kunde).filter_by(firmenname="Kanzlei Liese").one()
    assert _klaeren(db, 3, "zuordnen", kanzlei.id).adresse_ergaenzt is False
    assert db.query(KundeLieferadresse).count() == 0


def test_ignorieren_auch_bei_voller_uebernahme(db, kasse):
    hc_api.kunden_abgleich(db=db)
    _klaeren(db, 3, "ignorieren")
    assert {f.hellocash_id for f in hc_api.kunden_abgleich(db=db).offen} == {"2"}
    erg = uebernehmen(db, artikel=None, dienstleistungen=None, kunden=[PRIVAT])
    assert erg["kunden"][0]["aktion"] == "uebersprungen" and "ignoriert" in erg["kunden"][0]["grund"]


def test_einzelabfrage_nur_fuer_unbekannte(db, kasse, monkeypatch):
    original = hellocash._anfrage

    def mit_feldern(token, pfad, parameter=None, **kw):
        if pfad == "/custom-fields":
            return {"data": [{"id": 1, "label": "OS"}], "pagination": {"has_more": False}}
        return original(token, pfad, parameter, **kw)

    monkeypatch.setattr(hellocash, "_anfrage", mit_feldern)
    hc_api.kunden_abgleich(db=db)
    kasse["aufrufe"].clear()
    hc_api.kunden_abgleich(db=db)
    # verknüpfte (1, 4) werden nicht mehr einzeln abgefragt, nur die offenen Fälle
    assert sorted(p for p in kasse["aufrufe"] if p.startswith("/customers/")) == ["/customers/2", "/customers/3"]


def test_intervall_nur_erlaubte_werte():
    from api.schemas import UnternehmenUpdate
    assert UnternehmenUpdate(hellocash_kunden_intervall=30).hellocash_kunden_intervall == 30
    with pytest.raises(ValueError):
        UnternehmenUpdate(hellocash_kunden_intervall=5)


def test_migration_236(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    with eng.connect() as con:
        con.execute(text("CREATE TABLE unternehmen (id INTEGER PRIMARY KEY, firmenname TEXT)"))
        con.execute(text("INSERT INTO unternehmen (id, firmenname) VALUES (1, 'X')"))
        con.execute(text("PRAGMA user_version = 235"))
        con.commit()
    main._run_migrations()
    main._run_migrations()
    with eng.connect() as con:
        assert con.execute(text("SELECT hellocash_kunden_intervall FROM unternehmen")).scalar() == 0
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION


def test_zuordnung_loesen_fall_kommt_wieder(db, kasse):
    hc_api.kunden_abgleich(db=db)
    privat = _klaeren(db, 3, "anlegen")
    _klaeren(db, 2, "zuordnen", privat.kunde_id)          # versehentlich zum privaten Kunden
    verkn = hc_api.kunden_verknuepfungen(kunde_id=privat.kunde_id, db=db)
    assert [v.hellocash_id for v in verkn] == ["3", "2"] and verkn[1].hellocash_nummer == "12"

    hc_api.kunden_verknuepfung_loesen(verkn[1].id, db=db)
    assert [v.hellocash_id for v in hc_api.kunden_verknuepfungen(kunde_id=privat.kunde_id, db=db)] == ["3"]
    kanzlei = db.query(Kunde).filter_by(firmenname="Kanzlei Liese").one()
    fall = next(f for f in hc_api.kunden_abgleich(db=db).offen if f.hellocash_id == "2")
    assert kanzlei.id in [v.kunde_id for v in fall.vorschlaege]
    assert _klaeren(db, 2, "zuordnen", kanzlei.id).adresse_ergaenzt is True
    with pytest.raises(HTTPException) as e:
        hc_api.kunden_verknuepfung_loesen(999, db=db)
    assert e.value.status_code == 404


def test_kunde_loeschen_nimmt_zuordnung_mit(db, kasse):
    from api.kunden import delete_kunde
    hc_api.kunden_abgleich(db=db)
    karl = db.query(Kunde).filter_by(nachname="Kunde").one()
    delete_kunde(karl.id, db=db)
    assert db.query(HelloCashVerknuepfung).filter_by(bereich="kunde", hellocash_id="4").count() == 0
    # nächster Abgleich legt ihn wieder an (er steht ja noch in helloCash) – ohne falsche Altzuordnung
    erg = hc_api.kunden_abgleich(db=db)
    assert [a.name for a in erg.angelegt] == ["Karl Kunde"]


def test_altbestand_zuordnung_auf_geloeschten_kunden_wird_aufgeraeumt(db, kasse):
    hc_api.kunden_abgleich(db=db)
    karl = db.query(Kunde).filter_by(nachname="Kunde").one()
    db.delete(karl)          # wie vor dem Fix: Kunde weg, Zuordnung bleibt
    db.commit()
    assert db.query(HelloCashVerknuepfung).filter_by(bereich="kunde", hellocash_id="4").count() == 1
    erg = hc_api.kunden_abgleich(db=db)
    assert [a.name for a in erg.angelegt] == ["Karl Kunde"]


def test_anonymisieren_ignoriert_den_hellocash_kunden(db, kasse):
    from api.kunden import anonymisiere_kunde
    hc_api.kunden_abgleich(db=db)
    karl = db.query(Kunde).filter_by(nachname="Kunde").one()
    anonymisiere_kunde(karl.id, db=db)
    v = db.query(HelloCashVerknuepfung).filter_by(hellocash_id="4").one()
    assert (v.bereich, v.ziel_id, v.hellocash_nummer) == ("kunde_ignoriert", 0, None)
    assert hc_api.kunden_abgleich(db=db).angelegt == []


def test_artikel_loeschen_nimmt_zuordnung_mit(db):
    from decimal import Decimal
    from api.artikel import delete_artikel
    from database.models import Artikel
    a = Artikel(artikelnummer="ART-1", bezeichnung="Schlauch", typ="artikel", vk_netto=Decimal("1"), vk_brutto=Decimal("1.19"))
    db.add(a)
    db.flush()
    db.add(HelloCashVerknuepfung(bereich="artikel", hellocash_id="77", ziel_id=a.id))
    db.commit()
    delete_artikel(a.id, db=db)
    assert db.query(HelloCashVerknuepfung).count() == 0


# --- Übertragen RechnungsFee → helloCash -----------------------------------------------------

def test_kunde_uebertragen_legt_an_und_verknuepft(db, monkeypatch):
    gesendet = {}

    def fake(token, pfad, parameter=None, *, methode="GET", daten=None, **_):
        assert (pfad, methode) == ("/customers", "POST")
        gesendet.update(daten)
        return {"data": {"id": 99, "customer_number": 42}}

    monkeypatch.setattr(hellocash, "_anfrage", fake)
    k = Kunde(kundennummer="KD-0030", anrede="frau", vorname="Erika", nachname="Rad", strasse="Ringweg",
              hausnummer="4", plz="10115", ort="Berlin", land="DE", email="erika@example.de",
              telefon="030 1", mobil="0171 2", notizen="Stammkundin")
    db.add(k)
    db.commit()
    v = hc_api.kunde_uebertragen(k.id, db=db)
    assert (v.hellocash_id, v.hellocash_nummer) == ("99", "42")
    assert gesendet["phone_number"] == "+49 171 2" and gesendet["salutation"] == "Frau"
    assert gesendet["other_identification_number"] == "KD-0030"
    assert gesendet["comment"] == "Stammkundin\nFestnetz: +49 30 1" and gesendet["country_code"] == "de"
    # verknüpft → Abgleich kennt ihn, zweites Übertragen abgelehnt
    from utils.hellocash_uebernahme import bekannte_kunden_ids
    assert "99" in bekannte_kunden_ids(db)
    with pytest.raises(HTTPException) as e:
        hc_api.kunde_uebertragen(k.id, db=db)
    assert e.value.status_code == 409


def test_kunde_uebertragen_nur_bei_eingeschalteter_anbindung(db):
    db.query(Unternehmen).first().hellocash_aktiv = False
    k = Kunde(kundennummer="KD-0031", nachname="Muster")
    db.add(k)
    db.commit()
    with pytest.raises(HTTPException) as e:
        hc_api.kunde_uebertragen(k.id, db=db)
    assert e.value.status_code == 409
    for aufruf in (lambda: hc_api.kunden_abgleich(db=db), lambda: hc_api.geparkte_belege(db=db)):
        with pytest.raises(HTTPException) as e:
            aufruf()
        assert e.value.status_code == 409


def test_uebertragen_steuernummer_getrennt_und_zusatzfelder_im_kommentar(db):
    from api.hellocash import hellocash_daten_aus_kunde, ist_ust_idnr, telefon_international
    from database.models import Formularfeld
    assert ist_ust_idnr("DE 123 456 789") and ist_ust_idnr("ATU12345678") and not ist_ust_idnr("12/345/67890")
    assert telefon_international("0664 1234567", "at") == "+43 664 1234567"
    assert telefon_international("0049 171 1", "de") == "+49 171 1"
    assert telefon_international("+41 79 1", "de") == "+41 79 1"
    assert telefon_international("4321", "de") == "+49 4321"              # ohne führende 0
    assert telefon_international("+49017898765", "de") == "+49 17898765"  # 0 hinter Ländervorwahl
    assert telefon_international("+49 0171 2", "de") == "+49 171 2"
    db.add(Formularfeld(bereich="kunde", schluessel="geraete", bezeichnung="Geräte", typ="text"))
    firma = Kunde(firmenname="Büro Meyer", ust_idnr="12/345/67890", land="AT", telefon="01 234",
                  zusatzfelder={"geraete": "Lenovo T14\nHP LaserJet"})
    eu = Kunde(firmenname="EU GmbH", ust_idnr="DE123456789", land="IT")
    db.add_all([firma, eu])
    db.commit()
    d = hellocash_daten_aus_kunde(db, firma)
    assert (d["uid_number"], d["tax_number"], d["country_code"]) == (None, "12/345/67890", "at")
    assert d["phone_number"] == "+43 1 234"           # ohne Mobil: Telefon, kein Festnetz im Kommentar
    assert d["comment"] == "Geräte: Lenovo T14\nHP LaserJet"
    d = hellocash_daten_aus_kunde(db, eu)
    # IT kennt helloCash nicht → Pflichtfeld Land fällt auf de zurück
    assert (d["uid_number"], d["tax_number"], d["country_code"]) == ("DE123456789", None, "de")


def test_uebernahme_steuernummer_ohne_ustidnr(db, kasse):
    kasse["kunden"] = [{**NEU, "id": 8, "first_name": "Sara", "uid_number": None, "tax_number": "12/345/67890"}]
    hc_api.kunden_abgleich(db=db)
    assert db.query(Kunde).filter_by(vorname="Sara").one().ust_idnr == "12/345/67890"
