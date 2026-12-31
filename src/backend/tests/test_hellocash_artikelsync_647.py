"""Issue #647 Stufe 2: Artikel, Dienstleistungen, Warengruppen und Bestand mit helloCash abgleichen.
RechnungsFee führt die Stammdaten; Bestände werden nie überschrieben, nur Mengenänderungen ausgetauscht."""
import json
import copy
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api import hellocash as hc_api
from database.connection import Base
from database.models import Artikel, ArtikelGruppe, HelloCashVerknuepfung, Lagerbewegung, Unternehmen, UstSatz
from database.seed import seed_nummernkreise
from utils import geheimnisse, hellocash
from utils.hellocash_artikelsync import stand_lesen, stand_setzen


def _iso(delta_min=0):
    return (datetime.now(timezone.utc) + timedelta(minutes=delta_min)).isoformat(timespec="seconds")


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    u = Unternehmen(firmenname="Laden", strasse="Weg", hausnummer="1", plz="12345", ort="Ort")
    s.add(u)
    for satz in ("0", "7", "19"):
        s.add(UstSatz(satz=Decimal(satz), bezeichnung=f"{satz} %", ist_aktiv=True))
    s.commit()
    seed_nummernkreise(s)
    u.hellocash_aktiv = True
    u.hellocash_artikel_abgleich = True
    u.lagerführung_aktiv = True
    geheimnisse.passwort_setzen(u, "hellocash_token", "geheim")
    s.commit()
    yield s
    s.close()


@pytest.fixture
def kasse(monkeypatch):
    k = {"artikel": {}, "dienstleistung": {}, "kat": {"artikel": {}, "dienstleistung": {}},
         "bons": {}, "puts": [], "stock": [], "naechste": 100}

    def neue_id():
        k["naechste"] += 1
        return k["naechste"]

    LISTE = ["id", "name", "short_name", "code", "ean_code", "unit", "tax_rate", "net_selling_price",
             "gross_selling_price", "purchase_price", "status"]

    def fake(token, pfad, parameter=None, **kw):
        seite = {"has_more": False}
        methode = kw.get("methode", "GET")
        daten = kw.get("daten")
        for bereich, basis in (("artikel", "/articles"), ("dienstleistung", "/services")):
            if pfad == basis:
                if methode == "POST":
                    neu = {"id": neue_id(), "status": "active", "stocks": 0, "stock_status": 1,
                           "negative_stock": False, "min_stocks": 0, "comment": None, "category_id": None,
                           "code": None, "ean_code": None, "unit": None, "purchase_price": 0, **daten}
                    k[bereich][neu["id"]] = neu
                    return {"data": copy.deepcopy(neu)}
                return {"data": [{f: a.get(f) for f in LISTE} for a in k[bereich].values()], "pagination": seite}
            if pfad.startswith(basis + "/") and pfad.endswith("/change-stock"):
                aid = int(pfad.split("/")[2])
                a = k["artikel"][aid]
                delta = Decimal(str(daten["stock_change"]))
                alt = Decimal(str(a["stocks"]))
                neu = alt + delta
                if neu < 0 and not a.get("negative_stock"):
                    neu = Decimal("0")
                a["stocks"] = float(neu)
                k["stock"].append((aid, delta))
                return {"data": {"change": float(neu - alt)}}
            if pfad.startswith(basis + "/"):
                aid = int(pfad.rsplit("/", 1)[1])
                a = k[bereich][aid]
                if methode == "PUT":
                    k["puts"].append((bereich, aid, daten))
                    a.update(daten)
                    return None
                d = copy.deepcopy(a)
                kat = k["kat"][bereich].get(a.get("category_id"))
                d["category"] = {"id": kat["id"], "name": kat["name"]} if kat else None
                return {"data": d}
        for bereich, basis in (("artikel", "/article-categories"), ("dienstleistung", "/service-categories")):
            if pfad == basis:
                if methode == "POST":
                    neu = {"id": neue_id(), "name": daten["name"], "status": "active"}
                    k["kat"][bereich][neu["id"]] = neu
                    return {"data": dict(neu)}
                return {"data": list(k["kat"][bereich].values()), "pagination": seite}
            if pfad.startswith(basis + "/"):
                kid = int(pfad.rsplit("/", 1)[1])
                k["kat"][bereich][kid].update(daten)
                return None
        if pfad == "/invoices":
            status = parameter["status"]
            return {"data": [{"id": b["id"], "invoice_number": b["invoice_number"], "created_at": b["created_at"]}
                             for b in k["bons"].values() if b["status"] == status], "pagination": seite}
        if pfad.startswith("/invoices/"):
            return {"data": copy.deepcopy(k["bons"][int(pfad.rsplit("/", 1)[1])])}
        raise AssertionError(pfad)

    monkeypatch.setattr(hellocash, "_anfrage", fake)

    def bon(artikel_id, menge, zeit=None, status="completed"):
        b = {"id": neue_id(), "invoice_number": str(len(k["bons"]) + 1), "status": status,
             "created_at": zeit or _iso(1), "items": [{"article_id": artikel_id, "service_id": None, "quantity": menge}]}
        k["bons"][b["id"]] = b
        if status == "completed":
            a = k["artikel"][artikel_id]
            a["stocks"] = float(Decimal(str(a["stocks"])) - Decimal(str(menge)))
        return b

    k["bon"] = bon
    return k


def _artikel(db, name="Kabel", bestand="6", preis="11.90", **kw):
    from api.artikel import _naechste_artikelnummer
    a = Artikel(artikelnummer=_naechste_artikelnummer(db), typ=kw.pop("typ", "artikel"), bezeichnung=name,
                einheit="Stück", steuersatz=Decimal("19"), vk_brutto=Decimal(preis),
                vk_netto=(Decimal(preis) / Decimal("1.19")).quantize(Decimal("0.0001")), vk_eingabe="brutto",
                lager_aktiv=True, bestand_aktuell=Decimal(bestand), aktiv=True, **kw)
    db.add(a)
    db.commit()
    return a


def _abgleich(db, hintergrund=False):
    return hc_api.artikel_abgleich(hintergrund=hintergrund, db=db)


def _hc_id(db, a):
    return int(db.query(HelloCashVerknuepfung).filter_by(bereich="artikel", ziel_id=a.id).one().hellocash_id)


def test_neuer_artikel_wird_mit_gruppe_und_bestand_angelegt(db, kasse):
    g = ArtikelGruppe(typ="artikel", name="Zubehör", aktiv=True)
    db.add(g)
    db.commit()
    a = _artikel(db, gruppe_id=g.id)
    erg = _abgleich(db)
    assert [e.name for e in erg.angelegt] == [f"{a.artikelnummer} Kabel"]
    hc = kasse["artikel"][_hc_id(db, a)]
    assert hc["name"] == "Kabel" and hc["gross_selling_price"] == 11.9 and hc["tax_rate"] == 19
    assert kasse["kat"]["artikel"][hc["category_id"]]["name"] == "Zubehör"
    assert hc["stocks"] == 6
    # zweiter Lauf: nichts mehr zu tun
    erg = _abgleich(db)
    assert erg.angelegt == [] and erg.geaendert == [] and erg.abweichungen == [] and kasse["stock"] == [(_hc_id(db, a), Decimal("6"))]


def test_nettopreis_wird_aus_brutto_abgeleitet(db, kasse):
    # Altbestand mit unpassendem vk_netto (20 € netto bei 20 € brutto, 19 %) – helloCash lehnt
    # einen Nettopreis ab, der mehr als 1 Cent vom aus Brutto abgeleiteten abweicht
    a = _artikel(db, preis="20.00")
    a.vk_netto = Decimal("20")
    db.commit()
    assert len(_abgleich(db).angelegt) == 1
    assert kasse["artikel"][_hc_id(db, a)]["net_selling_price"] == 16.8067


def test_einzelabfragen_laufen_gleichzeitig(db, kasse, monkeypatch):
    import threading
    import time
    for i in range(6):
        _artikel(db, name=f"Kabel {i}")
    _abgleich(db)
    aktiv, max_aktiv, sperre = [0], [0], threading.Lock()
    original = hellocash.stammdatum

    def langsam(token, bereich, hc_id, nachrangig=False):
        with sperre:
            aktiv[0] += 1
            max_aktiv[0] = max(max_aktiv[0], aktiv[0])
        time.sleep(0.05)
        with sperre:
            aktiv[0] -= 1
        return original(token, bereich, hc_id)

    monkeypatch.setattr(hellocash, "stammdatum", langsam)
    erg = _abgleich(db, hintergrund=True)
    assert max_aktiv[0] > 1 and erg.abweichungen == [] and erg.hinweise == []


def test_inaktive_werden_nicht_angelegt(db, kasse):
    a = _artikel(db, name="Alt")
    a.aktiv = False
    db.commit()
    assert _abgleich(db).angelegt == []


def _dl_hc_id(db, a):
    return int(db.query(HelloCashVerknuepfung).filter_by(bereich="dienstleistung", ziel_id=a.id).one().hellocash_id)


def test_fremdleistung_als_dienstleistung_mit_gruppe_als_kategorie(db, kasse):
    g = ArtikelGruppe(typ="fremdleistung", name="Subunternehmer", aktiv=True)
    db.add(g)
    db.commit()
    mit = _artikel(db, name="Montage extern", typ="fremdleistung", gruppe_id=g.id)
    ohne = _artikel(db, name="Kurier", typ="fremdleistung")
    erg = _abgleich(db)
    assert len(erg.angelegt) == 2 and erg.hinweise == []
    kat = {k["name"]: k["id"] for k in kasse["kat"]["dienstleistung"].values()}
    assert set(kat) == {"Subunternehmer", "Fremdleistung"}
    assert kasse["dienstleistung"][_dl_hc_id(db, mit)]["category_id"] == kat["Subunternehmer"]
    assert kasse["dienstleistung"][_dl_hc_id(db, ohne)]["category_id"] == kat["Fremdleistung"]
    # vollständig geprüft: keine Abweichung, Gruppe bleibt (ohne Gruppe = Kategorie „Fremdleistung“)
    erg = _abgleich(db, hintergrund=True)
    assert erg.abweichungen == [] and erg.geaendert == []
    assert db.get(Artikel, ohne.id).gruppe_id is None


def test_fremdleistung_kategorie_in_hellocash_geaendert(db, kasse):
    g = ArtikelGruppe(typ="fremdleistung", name="Subunternehmer", aktiv=True)
    db.add(g)
    db.commit()
    a = _artikel(db, name="Kurier", typ="fremdleistung")
    _abgleich(db)
    hc_id = _dl_hc_id(db, a)
    sub = next(k["id"] for k in kasse["kat"]["dienstleistung"].values() if k["name"] == "Fremdleistung")
    kasse["dienstleistung"][hc_id]["category_id"] = sub + 1000   # unbekannt → erst einmal anlegen
    kasse["kat"]["dienstleistung"][sub + 1000] = {"id": sub + 1000, "name": "Subunternehmer", "status": "active"}
    erg = _abgleich(db, hintergrund=True)
    assert [f.feld for f in erg.abweichungen[0].felder] == ["gruppe"]
    hc_api.artikel_abweichung_klaeren("dienstleistung", str(hc_id), hc_api.HelloCashAbweichungAnfrage(auswahl={"gruppe": "hc"}), db=db)
    assert db.get(Artikel, a.id).gruppe_id == g.id         # Fremdleistungsgruppe, keine Servicegruppe


def test_aenderung_in_rechnungsfee_geht_nach_hellocash(db, kasse):
    a = _artikel(db)
    _abgleich(db)
    a.vk_brutto = Decimal("12.50")
    a.bezeichnung = "Kabel 2 m"
    db.commit()
    erg = _abgleich(db)
    hc = kasse["artikel"][_hc_id(db, a)]
    assert (hc["name"], hc["gross_selling_price"]) == ("Kabel 2 m", 12.5)
    assert erg.geaendert[0].nach_hellocash == ["Bezeichnung", "Preis brutto"] and erg.abweichungen == []


def test_aenderung_in_hellocash_wird_abweichung(db, kasse):
    a = _artikel(db)
    _abgleich(db)
    hc_id = _hc_id(db, a)
    kasse["artikel"][hc_id]["gross_selling_price"] = 13.0
    erg = _abgleich(db)
    assert [f.feld for f in erg.abweichungen[0].felder] == ["preis"]
    assert erg.abweichungen[0].felder[0].hellocash == "13,00 €"
    assert Decimal(db.get(Artikel, a.id).vk_brutto) == Decimal("11.90")
    hc_api.artikel_abweichung_klaeren("artikel", str(hc_id), hc_api.HelloCashAbweichungAnfrage(auswahl={"preis": "hc"}), db=db)
    a = db.get(Artikel, a.id)
    assert Decimal(a.vk_brutto) == Decimal("13.00") and Decimal(a.vk_netto) == Decimal("10.9244")
    assert _abgleich(db).abweichungen == []


def test_abweichung_zeigt_wo_geaendert(db, kasse):
    a = _artikel(db)
    _abgleich(db)
    hc_id = _hc_id(db, a)
    kasse["artikel"][hc_id]["gross_selling_price"] = 13.0
    kasse["artikel"][hc_id]["name"] = "Kabel HC"
    kasse["artikel"][hc_id]["updated_at"] = "2026-12-25T10:00:00+01:00"
    a.bezeichnung = "Kabel RF"
    db.commit()
    abw = _abgleich(db).abweichungen[0]
    assert {f.feld: f.geaendert for f in abw.felder} == {"name": "beide", "preis": "hellocash"}
    assert abw.zeit_hc == "2026-12-25T10:00:00+01:00" and abw.zeit_rf


def test_abweichung_ohne_stand_ist_neu(db, kasse):
    a, hc_id = _verknuepft_ohne_stand(db, kasse)
    kasse["artikel"][hc_id]["name"] = "Anders"
    abw = _abgleich(db).abweichungen[0]
    assert {f.geaendert for f in abw.felder} == {"neu"}


def test_abweichung_rechnungsfee_gilt(db, kasse):
    a = _artikel(db)
    _abgleich(db)
    hc_id = _hc_id(db, a)
    kasse["artikel"][hc_id]["name"] = "Kabelchen"
    hc_api.artikel_abweichung_klaeren("artikel", str(hc_id), hc_api.HelloCashAbweichungAnfrage(auswahl={"name": "rf"}), db=db)
    assert kasse["artikel"][hc_id]["name"] == "Kabel"
    assert _abgleich(db).abweichungen == []


def test_gruppe_umbenannt_benennt_kategorie_um(db, kasse):
    g = ArtikelGruppe(typ="artikel", name="Zubehör", aktiv=True)
    db.add(g)
    db.commit()
    a = _artikel(db, gruppe_id=g.id)
    _abgleich(db)
    g.name = "Zubehör & Kabel"
    db.commit()
    erg = _abgleich(db, hintergrund=True)
    kat_id = kasse["artikel"][_hc_id(db, a)]["category_id"]
    assert kasse["kat"]["artikel"][kat_id]["name"] == "Zubehör & Kabel"
    assert erg.abweichungen == []


def _verknuepft_ohne_stand(db, kasse, bestand_rf="2", bestand_hc=6):
    a = _artikel(db, bestand=bestand_rf)
    hc_id = 900 + a.id
    kasse["artikel"][hc_id] = {"id": hc_id, "name": "Kabel", "code": None, "ean_code": None, "unit": "Stück",
                               "tax_rate": 19, "gross_selling_price": 11.9, "net_selling_price": 10.0,
                               "purchase_price": 0, "status": "active", "stocks": bestand_hc, "stock_status": 1,
                               "negative_stock": False, "min_stocks": 0, "comment": None, "category_id": None}
    db.add(HelloCashVerknuepfung(bereich="artikel", hellocash_id=str(hc_id), ziel_id=a.id))
    db.commit()
    return a, hc_id


def _einzelabfragen(kasse, monkeypatch):
    """Zählt Einzelabfragen von Artikeln (GET /articles/<id>)."""
    gezaehlt = []
    original = hellocash.stammdatum

    def zaehlen(token, bereich, hc_id, nachrangig=False):
        gezaehlt.append(str(hc_id))
        return original(token, bereich, hc_id)

    monkeypatch.setattr(hellocash, "stammdatum", zaehlen)
    return gezaehlt


def test_von_hand_nur_wenige_erstpruefungen_rest_in_etappen(db, kasse, monkeypatch):
    from utils import hellocash_artikelsync as sync
    monkeypatch.setattr(sync, "ETAPPE_HAND", 2)
    monkeypatch.setattr(sync, "ETAPPE_HINTERGRUND", 3)
    ids = [_verknuepft_ohne_stand(db, kasse)[1] for _ in range(7)]
    gezaehlt = _einzelabfragen(kasse, monkeypatch)
    erg = _abgleich(db)                                   # von Hand: 2 Erstprüfungen
    assert len(gezaehlt) == 2 and any("5 verknüpfte Einträge sind noch nicht" in h for h in erg.hinweise)
    gezaehlt.clear()
    erg = _abgleich(db, hintergrund=True)                 # Hintergrund: Etappe von 3
    assert len(gezaehlt) == 3 and any("2 verknüpfte Einträge" in h for h in erg.hinweise)
    gezaehlt.clear()
    erg = _abgleich(db, hintergrund=True)                 # Rest, danach die am längsten nicht geprüften
    assert not any("Erster Abgleich" in h for h in erg.hinweise)
    # Einzelabfragen laufen gleichzeitig – die Reihenfolge, in der sie mitgezählt werden, ist zufällig
    assert {str(i) for i in ids[5:]} <= set(gezaehlt) and len(gezaehlt) == 3
    gezaehlt.clear()
    _abgleich(db)                                         # von Hand danach ohne Einzelabfragen
    assert gezaehlt == []
    for i in ids:                                         # jeder hat seinen Startbestand
        assert "ab" in stand_lesen(db.query(HelloCashVerknuepfung).filter_by(hellocash_id=str(i)).one())


def test_hintergrund_prueft_am_laengsten_nicht_gepruefte(db, kasse, monkeypatch):
    from utils import hellocash_artikelsync as sync
    monkeypatch.setattr(sync, "ETAPPE_HINTERGRUND", 1)
    a1, a2 = _artikel(db, name="A"), _artikel(db, name="B")
    _abgleich(db)                                         # beide neu angelegt, Stand ohne „geprueft“
    for a, zeit in ((a1, "2026-12-01T00:00:00+00:00"), (a2, "2026-11-01T00:00:00+00:00")):
        v = db.query(HelloCashVerknuepfung).filter_by(bereich="artikel", ziel_id=a.id).one()
        s = stand_lesen(v)
        s["geprueft"] = zeit
        stand_setzen(v, s)
    db.commit()
    gezaehlt = _einzelabfragen(kasse, monkeypatch)
    _abgleich(db, hintergrund=True)
    assert gezaehlt == [str(_hc_id(db, a2))]


def test_vorab_geholtes_detail_nur_bei_unveraendertem_stand(db, kasse, monkeypatch):
    from utils import hellocash_artikelsync as sync
    a = _artikel(db)
    _abgleich(db)
    hc_id = _hc_id(db, a)
    vorab = sync.details_vorholen(db, "tok")
    kasse["artikel"][hc_id]["comment"] = "veraltet?"       # nach dem Vorabholen in helloCash geändert
    # dazwischen ändert ein Lauf den Stand (z. B. Preis von Hand übertragen)
    a.vk_brutto = Decimal("12.50")
    db.commit()
    _abgleich(db)
    erg = sync.artikel_abgleichen(db, "tok", hintergrund=True, vorab=vorab)
    # das vorab geholte (veraltete) Detail wird verworfen, der Lauf fragt selbst nicht nach (Etappe vorab)
    assert erg["abweichungen"] == []
    v = db.query(HelloCashVerknuepfung).filter_by(bereich="artikel", ziel_id=a.id).one()
    assert (stand_lesen(v)["felder"].get("beschreibung") or "") == ""


def test_verknuepft_ohne_startpunkt_uebernimmt_hellocash_bestand(db, kasse):
    a, hc_id = _verknuepft_ohne_stand(db, kasse)
    erg = _abgleich(db)
    a = db.get(Artikel, a.id)
    assert a.bestand_aktuell == Decimal("6")
    bew = db.query(Lagerbewegung).filter_by(artikel_id=a.id).one()
    assert (bew.art, bew.menge, bew.kommentar) == ("korrektur", Decimal("4"), "Bestand aus helloCash übernommen")
    assert kasse["stock"] == [] and erg.abweichungen == []


def test_beispiel_rechnung_und_bon_ergeben_drei(db, kasse):
    """6 auf Lager, 2× per Rechnung in RechnungsFee, 1× per Bon an der Kasse → beide Seiten 3."""
    a, hc_id = _verknuepft_ohne_stand(db, kasse, bestand_rf="6", bestand_hc=6)
    _abgleich(db)
    a = db.get(Artikel, a.id)
    a.bestand_aktuell = Decimal("4")          # Rechnung über 2 Stück
    db.add(Lagerbewegung(artikel_id=a.id, menge=Decimal("-2"), art="abgang"))
    db.commit()
    kasse["bon"](hc_id, 1)                    # helloCash: 5
    erg = _abgleich(db)
    assert db.get(Artikel, a.id).bestand_aktuell == Decimal("3")
    assert kasse["artikel"][hc_id]["stocks"] == 3
    assert kasse["stock"] == [(hc_id, Decimal("-2"))]
    kasse_bew = db.query(Lagerbewegung).filter_by(artikel_id=a.id, art="kasse").one()
    assert kasse_bew.menge == Decimal("-1") and kasse_bew.kommentar.startswith("helloCash-Bon")
    assert erg.hinweise == []
    # erneuter Lauf: nichts doppelt
    _abgleich(db)
    assert db.get(Artikel, a.id).bestand_aktuell == Decimal("3") and kasse["artikel"][hc_id]["stocks"] == 3


def test_bon_vor_startpunkt_zaehlt_nicht(db, kasse):
    a, hc_id = _verknuepft_ohne_stand(db, kasse, bestand_rf="6", bestand_hc=6)
    _abgleich(db)
    b = kasse["bon"](hc_id, 1, zeit=_iso(-60))
    kasse["artikel"][hc_id]["stocks"] = 6     # Bon vor dem Startpunkt steckt schon im übernommenen Bestand
    _abgleich(db)
    assert db.get(Artikel, a.id).bestand_aktuell == Decimal("6")
    assert db.query(HelloCashVerknuepfung).filter_by(bereich="bon", hellocash_id=str(b["id"])).count() == 1


def test_stornierter_bon_bucht_zurueck(db, kasse):
    a, hc_id = _verknuepft_ohne_stand(db, kasse, bestand_rf="6", bestand_hc=6)
    _abgleich(db)
    b = kasse["bon"](hc_id, 2)
    _abgleich(db)
    assert db.get(Artikel, a.id).bestand_aktuell == Decimal("4")
    b["status"] = "cancelled"
    kasse["artikel"][hc_id]["stocks"] = 6
    _abgleich(db)
    _abgleich(db)
    assert db.get(Artikel, a.id).bestand_aktuell == Decimal("6")
    assert db.query(Lagerbewegung).filter_by(artikel_id=a.id, art="kasse_storno").one().menge == Decimal("2")
    assert kasse["stock"] == []


def test_vor_dem_lesen_stornierter_bon_bucht_nichts(db, kasse):
    a, hc_id = _verknuepft_ohne_stand(db, kasse, bestand_rf="6", bestand_hc=6)
    _abgleich(db)
    kasse["bon"](hc_id, 2, status="cancelled")
    _abgleich(db)
    assert db.get(Artikel, a.id).bestand_aktuell == Decimal("6")
    assert db.query(Lagerbewegung).filter(Lagerbewegung.art.in_(["kasse", "kasse_storno"])).count() == 0


def test_hellocash_schneidet_bei_null_ab_gibt_hinweis(db, kasse):
    a, hc_id = _verknuepft_ohne_stand(db, kasse, bestand_rf="1", bestand_hc=1)
    _abgleich(db)
    a = db.get(Artikel, a.id)
    a.bestand_aktuell = Decimal("-2")         # Minusbestand in RechnungsFee erlaubt, in helloCash nicht
    db.commit()
    erg = _abgleich(db)
    assert any("nur -1 statt -3" in h for h in erg.hinweise)
    assert kasse["artikel"][hc_id]["stocks"] == 0


def test_ohne_schalter_409(db, kasse):
    db.query(Unternehmen).first().hellocash_artikel_abgleich = False
    db.commit()
    with pytest.raises(HTTPException) as e:
        _abgleich(db)
    assert e.value.status_code == 409


def test_unverknuepfte_hellocash_artikel_als_hinweis(db, kasse):
    kasse["artikel"][500] = {"id": 500, "name": "Nur Kasse", "status": "active", "tax_rate": 19,
                             "gross_selling_price": 1, "net_selling_price": 1}
    erg = _abgleich(db)
    assert any("1 Artikel in helloCash ist mit nichts" in h for h in erg.hinweise)


def test_dienstleistung_ohne_lager(db, kasse):
    d = _artikel(db, name="Einrichtung", bestand="0", typ="dienstleistung", preis="59.50")
    erg = _abgleich(db)
    assert len(erg.angelegt) == 1
    v = db.query(HelloCashVerknuepfung).filter_by(bereich="dienstleistung", ziel_id=d.id).one()
    hc = kasse["dienstleistung"][int(v.hellocash_id)]
    assert hc["gross_selling_price"] == 59.5 and hc["name"] == "Einrichtung"
    assert "ab" not in stand_lesen(v)
    assert _abgleich(db).abweichungen == []


def test_stand_setzen_hilfsfunktion():
    v = HelloCashVerknuepfung(bereich="artikel", hellocash_id="1", ziel_id=1)
    stand_setzen(v, {"a": 1})
    assert stand_lesen(v) == {"a": 1}


# ── Migration 239: EAN-Feld ──────────────────────────────────────────────────────────────────

def test_ean_geht_getrennt_vom_artikelcode_nach_hellocash(db, kasse):
    a = _artikel(db, artikelcode="KAB-2", ean="4006381333931")
    _abgleich(db)
    hc = kasse["artikel"][_hc_id(db, a)]
    assert (hc["code"], hc["ean_code"]) == ("KAB-2", "4006381333931")
    a.ean = "4006381333948"
    db.commit()
    erg = _abgleich(db)
    assert kasse["artikel"][_hc_id(db, a)]["ean_code"] == "4006381333948"
    assert erg.geaendert[0].nach_hellocash == ["EAN"]


def test_altbestand_ean_im_artikelcode_wird_umgezogen(db, kasse):
    """Vor Migration 239 kam die EAN bei der Übernahme in den Artikelcode."""
    a, hc_id = _verknuepft_ohne_stand(db, kasse, bestand_rf="6", bestand_hc=6)
    kasse["artikel"][hc_id]["ean_code"] = "4006381333931"
    a = db.get(Artikel, a.id)
    a.artikelcode = "4006381333931"
    v = db.query(HelloCashVerknuepfung).filter_by(bereich="artikel", ziel_id=a.id).one()
    stand_setzen(v, {"felder": {"name": "Kabel", "code": "4006381333931", "preis": "11.90", "steuersatz": "19.00",
                                "einheit": "Stück", "ek": "", "aktiv": "1"}})
    db.commit()
    erg = _abgleich(db)
    a = db.get(Artikel, a.id)
    assert (a.artikelcode, a.ean) == (None, "4006381333931")
    assert erg.abweichungen == [] and kasse["puts"] == []
    # danach normale Änderungen in RechnungsFee
    a.ean = "4006381333948"
    db.commit()
    _abgleich(db)
    assert kasse["artikel"][hc_id]["ean_code"] == "4006381333948"


def test_neue_ean_in_rechnungsfee_nach_update_ist_keine_abweichung(db, kasse):
    a = _artikel(db)
    _abgleich(db)
    v = db.query(HelloCashVerknuepfung).filter_by(bereich="artikel", ziel_id=a.id).one()
    s = stand_lesen(v)
    del s["felder"]["ean"]                 # Stand von vor Migration 239
    stand_setzen(v, s)
    a.ean = "12345670"
    db.commit()
    erg = _abgleich(db)
    assert erg.abweichungen == [] and kasse["artikel"][_hc_id(db, a)]["ean_code"] == "12345670"


def test_ean_doppelt_oder_ungueltig(db):
    from pydantic import ValidationError

    from api import artikel as artikel_api
    from api.schemas_artikel import ArtikelCreate, ArtikelUpdate
    neu = dict(typ="artikel", bezeichnung="A", vk_brutto=Decimal("1"), ean=" 4006381 333931 ")
    a = artikel_api.create_artikel(ArtikelCreate(**neu), db=db)
    assert a.ean == "4006381333931"
    with pytest.raises(HTTPException) as e:
        artikel_api.create_artikel(ArtikelCreate(**{**neu, "bezeichnung": "B"}), db=db)
    assert e.value.status_code == 409
    with pytest.raises(ValidationError):
        ArtikelCreate(**{**neu, "ean": "ABC123"})
    b = artikel_api.create_artikel(ArtikelCreate(**{**neu, "bezeichnung": "B", "ean": None}), db=db)
    assert artikel_api.update_artikel(a.id, ArtikelUpdate(ean=""), db=db).ean is None
    assert artikel_api.update_artikel(b.id, ArtikelUpdate(ean="4006381333931"), db=db).ean == "4006381333931"


def test_uebernahme_trennt_code_und_ean(db, kasse):
    from utils.hellocash_uebernahme import uebernehmen
    hc = {"id": 77, "name": "Maus", "code": "M-1", "ean_code": "4006381333931", "tax_rate": 19,
          "gross_selling_price": 20, "purchase_price": 0, "unit": "piece", "stock_status": 2}
    uebernehmen(db, artikel=[hc], dienstleistungen=[], kunden=None, bestaende=False)
    a = db.query(Artikel).filter_by(bezeichnung="Maus").one()
    assert (a.artikelcode, a.ean) == ("M-1", "4006381333931")


def test_servicegruppe_aus_alter_uebernahme_wird_nachgetragen(db, kasse):
    d = _artikel(db, name="Einrichtung", bestand="0", typ="dienstleistung", preis="59.50")
    hc_api.artikel_abgleich(db=db)
    v = db.query(HelloCashVerknuepfung).filter_by(bereich="dienstleistung", ziel_id=d.id).one()
    kasse["kat"]["dienstleistung"][77] = {"id": 77, "name": "Werkstatt", "status": "active"}
    kasse["dienstleistung"][int(v.hellocash_id)]["category_id"] = 77
    v.abgleich_stand = None   # wie nach der Übernahme: verknüpft, noch nie abgeglichen
    db.commit()
    erg = hc_api.artikel_abgleich(db=db)
    db.refresh(d)
    assert d.gruppe_obj.name == "Werkstatt" and erg.abweichungen == []
    kasse["puts"].clear()
    # danach bewusst geleert: normale Änderung in RechnungsFee, geht nach helloCash
    d.gruppe_id = None
    db.commit()
    erg = hc_api.artikel_abgleich(db=db)
    db.refresh(d)
    assert d.gruppe_id is None and erg.abweichungen == []
    assert kasse["puts"] == [("dienstleistung", int(v.hellocash_id), {"category_id": None})]


def test_uebernommener_minusbestand_bringt_erlaubnis_mit(db, kasse):
    a = _artikel(db, name="Lizenz", bestand="0")
    hc_api.artikel_abgleich(db=db)
    v = db.query(HelloCashVerknuepfung).filter_by(bereich="artikel", ziel_id=a.id).one()
    kasse["artikel"][int(v.hellocash_id)].update(stocks=-3, negative_stock=True)
    v.abgleich_stand = None   # verknüpft, noch kein Startbestand
    db.commit()
    erg = hc_api.artikel_abgleich(db=db)
    db.refresh(a)
    assert a.bestand_aktuell == Decimal("-3") and a.minusbestand_erlaubt is True and erg.abweichungen == []
    assert hc_api.artikel_abgleich(db=db).abweichungen == []


def test_minus_erlaubnis_bei_schon_uebernommenem_artikel_nachtragen(db, kasse):
    a = _artikel(db, name="Lizenz", bestand="0")
    hc_api.artikel_abgleich(db=db)
    v = db.query(HelloCashVerknuepfung).filter_by(bereich="artikel", ziel_id=a.id).one()
    kasse["artikel"][int(v.hellocash_id)].update(stocks=-3, negative_stock=True)
    # Stand wie in v0.7.22: Bestand schon übernommen, Erlaubnis nur als offene Abweichung
    stand = json.loads(v.abgleich_stand)
    del stand["felder"]["minusbestand"]
    stand["bestand"] = "-3"
    v.abgleich_stand = json.dumps(stand)
    a.bestand_aktuell = Decimal("-3")
    db.commit()
    kasse["puts"].clear()
    erg = hc_api.artikel_abgleich(db=db)
    db.refresh(a)
    assert a.minusbestand_erlaubt is True and a.bestand_aktuell == Decimal("-3")
    assert erg.abweichungen == [] and kasse["puts"] == []
