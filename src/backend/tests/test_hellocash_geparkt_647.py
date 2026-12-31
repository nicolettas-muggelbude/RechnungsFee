"""Issue #647: geparkte helloCash-Belege als Rechnungs-Entwurf übernehmen und danach in helloCash
verwerfen (einziger Schreibzugriff)."""
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api import hellocash as hc_api
from database.connection import Base
from database.models import Artikel, HelloCashVerknuepfung, Rechnung, Unternehmen
from utils import geheimnisse, hellocash

D = Decimal

BELEG = {
    "id": 20070569, "name": "Entwurf für Kunde X", "reference": False, "discount_percent": 0,
    "positions_count": 3, "total_gross": 47.5, "updated_at": "2026-12-24T21:29:39+01:00",
    "items": [
        {"type": "article", "article_id": 111, "service_id": None, "name": "Schlauch", "quantity": 2,
         "price": 7.5, "tax_rate": 19, "discount_unit": None, "discount_value": 0, "note": "28 Zoll",
         "gross_total": 15},
        {"type": "service", "article_id": None, "service_id": 222, "name": "Montage", "quantity": 1,
         "price": 30, "tax_rate": 19, "discount_unit": "absolute", "discount_value": 5, "note": None,
         "gross_total": 25},
        {"type": None, "article_id": None, "service_id": None, "name": "Kleinteile", "quantity": 1,
         "price": 10, "tax_rate": 19, "discount_unit": "percent", "discount_value": 25, "note": None,
         "gross_total": 7.5},
    ],
}


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    u = Unternehmen(firmenname="Laden", strasse="Weg", hausnummer="1", plz="12345", ort="Ort")
    s.add(u)
    s.commit()
    u.hellocash_aktiv = True
    geheimnisse.passwort_setzen(u, "hellocash_token", "geheim")
    schlauch = Artikel(artikelnummer="ART-0001", bezeichnung="Schlauch", typ="artikel", einheit="Stück",
                       vk_netto=D("6.3025"), vk_brutto=D("7.50"))
    montage = Artikel(artikelnummer="ART-0002", bezeichnung="Montage", typ="dienstleistung", einheit="Std.",
                      vk_netto=D("25.2101"), vk_brutto=D("30.00"))
    s.add_all([schlauch, montage])
    s.flush()
    s.add_all([HelloCashVerknuepfung(bereich="artikel", hellocash_id="111", ziel_id=schlauch.id),
               HelloCashVerknuepfung(bereich="dienstleistung", hellocash_id="222", ziel_id=montage.id)])
    s.commit()
    yield s
    s.close()


@pytest.fixture
def api(monkeypatch):
    aufrufe = []

    def fake(token, pfad, parameter=None, *, methode="GET", daten=None, **_):
        aufrufe.append((methode, pfad, daten))
        if pfad == "/parked-invoices":
            liste = {k: v for k, v in BELEG.items() if k != "items"}
            return {"data": [liste], "pagination": {"total": 1, "limit": 250, "offset": 0, "has_more": False}}
        if pfad == "/parked-invoices/20070569":
            return {"data": BELEG}
        if pfad == "/employees":
            return {"data": [{"id": 7, "name": "Nicole"}], "pagination": {"has_more": False}}
        if pfad.endswith("/discard"):
            return None
        raise AssertionError(pfad)

    monkeypatch.setattr(hellocash, "_anfrage", fake)
    return aufrufe


def test_liste_mit_mitarbeitern(db, api):
    erg = hc_api.geparkte_belege(db=db)
    assert [(b.id, b.name, b.positionen, b.brutto, b.rechnung_id) for b in erg.belege] == [
        ("20070569", "Entwurf für Kunde X", 3, D("47.50"), None)]
    assert [(m.id, m.name) for m in erg.mitarbeiter] == [("7", "Nicole")]
    assert erg.mitarbeiter_fehler is None


def test_uebernahme_legt_entwurf_an_und_verwirft(db, api):
    erg = hc_api.geparkten_beleg_uebernehmen("20070569", hc_api.HelloCashGeparktAnfrage(mitarbeiter_id=7), db=db)

    assert erg.verworfen is True and erg.name == "Entwurf für Kunde X"
    r = db.get(Rechnung, erg.rechnung_id)
    assert (r.typ, r.dokument_typ, r.ist_entwurf, r.kunde_id, r.eingabemodus) == ("ausgang", "Rechnung", True, None, "brutto")
    assert r.brutto_gesamt == D("47.50")
    assert r.partner_freitext == "Entwurf für Kunde X" and r.rechnungsnummer is None
    p1, p2, p3 = sorted(r.positionen, key=lambda p: p.position_nr)
    assert p1.artikel_id is not None and p1.beschreibung == "Schlauch\n28 Zoll" and p1.menge == 2
    assert p2.artikel_id is not None and p2.einheit == "Std." and p2.rabatt_betrag == D("5.00")
    assert p3.artikel_id is None and p3.rabatt_prozent == D("25")
    discard = [a for a in api if a[1].endswith("/discard")]
    assert discard == [("POST", "/parked-invoices/20070569/discard",
                        {"employee_id": 7, "reason": hc_api.GEPARKT_GRUND})]
    assert hc_api.geparkte_belege(db=db).belege[0].rechnung_id == r.id


def test_verwerfen_scheitert_entwurf_bleibt_und_wird_nicht_doppelt_angelegt(db, api, monkeypatch):
    original = hellocash._anfrage

    def ohne_schreibrecht(token, pfad, parameter=None, **kw):
        if pfad.endswith("/discard"):
            raise hellocash.HelloCashFehler("helloCash verweigert den Zugriff.")
        return original(token, pfad, parameter, **kw)

    monkeypatch.setattr(hellocash, "_anfrage", ohne_schreibrecht)
    anfrage = hc_api.HelloCashGeparktAnfrage(mitarbeiter_id=7)
    erg = hc_api.geparkten_beleg_uebernehmen("20070569", anfrage, db=db)
    assert erg.verworfen is False and "verweigert" in erg.hinweis

    monkeypatch.setattr(hellocash, "_anfrage", original)
    erneut = hc_api.geparkten_beleg_uebernehmen("20070569", anfrage, db=db)
    assert erneut.verworfen is True and erneut.rechnung_id == erg.rechnung_id
    assert db.query(Rechnung).count() == 1


def test_ohne_mitarbeiterrecht_hinweis(db, api, monkeypatch):
    original = hellocash._anfrage

    def ohne_mitarbeiter(token, pfad, parameter=None, **kw):
        if pfad == "/employees":
            raise hellocash.HelloCashFehler("verweigert")
        return original(token, pfad, parameter, **kw)

    monkeypatch.setattr(hellocash, "_anfrage", ohne_mitarbeiter)
    erg = hc_api.geparkte_belege(db=db)
    assert erg.mitarbeiter == [] and "Mitarbeiter" in erg.mitarbeiter_fehler
