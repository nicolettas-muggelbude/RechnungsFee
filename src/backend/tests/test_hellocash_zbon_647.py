"""Issue #647 Stufe 2 (Migration 241): Z-Bons aus helloCash als Tagesumsatz je Zahlungsart und
Steuersatz buchen. Summen immer aus dem Z-Bon, Aufteilung aus den Bons, nie doppelt, nie geraten."""
import copy
import json
import random
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from api import hellocash as hc_api
from database.connection import Base
from database.models import HelloCashVerknuepfung, Journaleintrag, Kategorie, Konto, Unternehmen
from database.seed import seed_kategorien, seed_nummernkreise
from utils import geheimnisse, hellocash, hellocash_zbon
from utils.hellocash_zbon import aufteilen, gewichte_aus_bons

D = Decimal


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    u = Unternehmen(firmenname="Laden", strasse="Weg", hausnummer="1", plz="12345", ort="Ort")
    s.add(u)
    s.commit()
    seed_nummernkreise(s)
    seed_kategorien(s)
    kasse = Konto(name="Ladenkasse", anbieter="helloCash", kontoart="kasse", aktiv=True)
    sumup = Konto(name="SumUp", anbieter="SumUp", kontoart="zahlungsdienstleister", aktiv=True)
    s.add_all([kasse, sumup])
    s.flush()
    u.hellocash_aktiv = True
    u.hellocash_zbon_ab = date(2027, 1, 1)
    u.hellocash_zuordnung = json.dumps({"Bar": kasse.id, "SumUp": sumup.id, "Rechnung": 0})
    geheimnisse.passwort_setzen(u, "hellocash_token", "geheim")
    s.commit()
    yield s
    s.close()


@pytest.fixture
def kasse(monkeypatch):
    k = {"zbons": {}, "bons": {}, "abfragen": []}

    def fake(token, pfad, parameter=None, **kw):
        k["abfragen"].append(pfad)
        seite = {"has_more": False}
        if pfad == "/reports/daily-reports":
            return {"data": [{"id": z["id"], "number": z["number"], "closed_at": z["closed_at"],
                              "gross_sales": z["totals"]["gross"]} for z in k["zbons"].values()
                             if parameter["from"] <= z["closed_at"][:10] <= parameter["to"]], "pagination": seite}
        if pfad.startswith("/reports/daily-reports/"):
            nr = int(pfad.rsplit("/", 1)[1])
            treffer = [z for z in k["zbons"].values() if z["number"] == nr]
            return {"data": copy.deepcopy(treffer[-1])}
        if pfad == "/invoices":
            return {"data": [{"id": b["id"], "created_at": b["created_at"]} for b in k["bons"].values()
                             if b["status"] == parameter["status"]], "pagination": seite}
        if pfad.startswith("/invoices/"):
            return {"data": copy.deepcopy(k["bons"][int(pfad.rsplit("/", 1)[1])])}
        if pfad == "/cashbook":           # Kassenbuch (test_hellocash_kassenbuch_647.py): hier leer
            return {"data": [], "pagination": seite}
        if pfad == "/cashbook/saldo":
            return {"data": {"saldo": None}}
        raise AssertionError(pfad)

    monkeypatch.setattr(hellocash, "_anfrage", fake)
    monkeypatch.setattr(hellocash_zbon, "_heute", lambda: date(2027, 2, 1))
    return k


def _zbon(k, zid, nummer, tag, zahlungen, saetze, tips=0, steuer="none", von=None):
    gesamt = sum(D(str(v)) for v in zahlungen.values())
    k["zbons"][zid] = {
        "id": zid, "number": nummer, "closed_at": f"{tag}T23:00:00+01:00",
        "from": von or f"{tag}T00:00:00+01:00", "to": f"{tag}T23:00:00+01:00", "tax_benefit_type": steuer,
        "totals": {"gross": float(gesamt)},
        "payments": [{"name": n, "sales": v, "tips": tips if i == 0 else 0} for i, (n, v) in enumerate(zahlungen.items())],
        "vat": [{"rate": r, "gross": v, "net": 0, "tax": 0} for r, v in saetze.items()],
    }


def _bon(k, bid, zeit, zahlungen, saetze):
    k["bons"][bid] = {"id": bid, "status": "completed", "created_at": zeit,
                      "gross_total": sum(saetze.values()),
                      "payment_methods": [{"name": n, "total": v} for n, v in zahlungen.items()],
                      "taxes": [{"rate": r, "gross": v} for r, v in saetze.items()]}


def _abgleich(db):
    return hc_api.zbons_abgleich(db=db)


def _buchungen(db):
    return db.query(Journaleintrag).order_by(Journaleintrag.id).all()


# ── Aufteilung ─────────────────────────────────────────────────────────────────────────────────

def test_aufteilung_trifft_beide_summen_auf_den_cent():
    rnd = random.Random(7)
    for _ in range(200):
        arten = [f"Z{i}" for i in range(rnd.randint(2, 4))]
        saetze = [D("19"), D("7"), D("0")][:rnd.randint(2, 3)]
        zellen = {(m, s): D(rnd.randint(0, 50000)) / 100 for m in arten for s in saetze}
        zahl = {m: sum(zellen[(m, s)] for s in saetze) for m in arten}
        st = {s: sum(zellen[(m, s)] for m in arten) for s in saetze}
        gew = {key: float(b) * rnd.uniform(0.999, 1.001) for key, b in zellen.items()}
        t = aufteilen(zahl, st, gew)
        for m in arten:
            if zahl[m]:
                assert sum(b for (mm, _), b in t.items() if mm == m) == zahl[m]
        for s in saetze:
            if st[s]:
                assert sum(b for (_, ss), b in t.items() if ss == s) == st[s]
        # nahe an den echten Zellen (Bons stimmen bis auf Rundung)
        assert all(abs(t.get(key, 0) - b) <= D("1.00") for key, b in zellen.items())


def test_kombizahlung_wird_anteilig_auf_die_steuersaetze_verteilt():
    w = gewichte_aus_bons([{"payment_methods": [{"name": "Bar", "total": 10}, {"name": "SumUp", "total": 30}],
                            "taxes": [{"rate": 19, "gross": 20}, {"rate": 7, "gross": 20}]}])
    assert w[("Bar", D("19"))] == pytest.approx(5.0) and w[("SumUp", D("7"))] == pytest.approx(15.0)


# ── Buchen ─────────────────────────────────────────────────────────────────────────────────────

def test_eine_zahlungsart_je_steuersatz_eine_buchung(db, kasse):
    _zbon(kasse, 501, 12, "2027-01-02", {"Bar": 150.0}, {19: 100.0, 7: 50.0})
    erg = _abgleich(db)
    assert [g.nummer for g in erg.gebucht] == ["12"] and not erg.offen
    b = _buchungen(db)
    assert [(e.zahlungsart, e.ust_satz, e.brutto_betrag) for e in b] == [
        ("Kasse", D("19"), D("100.00")), ("Kasse", D("7"), D("50.00"))]
    assert all(e.immutable and e.signatur and e.art == "Einnahme" and e.datum == date(2027, 1, 2)
               and e.externe_belegnr == "Z-Bon 12" for e in b)
    assert b[0].ust_betrag == D("15.97") and b[0].netto_betrag == D("84.03")
    assert db.get(Kategorie, b[0].kategorie_id).name == "Betriebseinnahmen"
    assert db.get(Kategorie, b[1].kategorie_id).name == "Betriebseinnahmen (7%)"
    assert b[0].konto_id == db.query(Konto).filter_by(name="Ladenkasse").one().id
    from api.schemas import JournalEintragResponse
    assert JournalEintragResponse.from_orm_with_kunde(b[0]).konto_name == "Ladenkasse"   # Anzeige statt „Kasse“
    assert "/invoices" not in kasse["abfragen"]        # eindeutig: keine Bons nötig
    # zweiter Lauf bucht nichts mehr
    assert not _abgleich(db).gebucht and len(_buchungen(db)) == 2


def test_mehrere_zahlungsarten_und_saetze_aus_den_bons(db, kasse):
    _zbon(kasse, 502, 13, "2027-01-03", {"Bar": 30.0, "SumUp": 70.0}, {19: 60.0, 7: 40.0})
    _bon(kasse, 1, "2027-01-03T10:00:00+01:00", {"Bar": 30.0}, {19: 30.0})
    _bon(kasse, 2, "2027-01-03T11:00:00+01:00", {"SumUp": 70.0}, {19: 30.0, 7: 40.0})
    _bon(kasse, 3, "2027-01-02T11:00:00+01:00", {"Bar": 99.0}, {7: 99.0})   # Vortag: zählt nicht
    _abgleich(db)
    zellen = {(e.zahlungsart, e.ust_satz): e.brutto_betrag for e in _buchungen(db)}
    assert zellen == {("Kasse", D("19")): D("30.00"), ("PayPal", D("19")): D("30.00"),
                      ("PayPal", D("7")): D("40.00")}
    assert sum(zellen.values()) == D("100.00")


def test_zahlungsart_ohne_konto_bleibt_offen_bis_zugeordnet(db, kasse):
    _zbon(kasse, 503, 14, "2027-01-04", {"Bar": 10.0, "Gutschein": 5.0}, {19: 15.0})
    erg = _abgleich(db)
    assert not erg.gebucht and "„Gutschein“" in erg.offen[0].grund and not _buchungen(db)
    u = db.query(Unternehmen).first()
    zu = json.loads(u.hellocash_zuordnung)
    zu["Gutschein"] = 0          # bewusst nicht buchen
    u.hellocash_zuordnung = json.dumps(zu)
    db.commit()
    erg = _abgleich(db)
    assert erg.gebucht[0].buchungen == 1 and "5,00 €" in erg.gebucht[0].hinweise[0]
    assert [e.brutto_betrag for e in _buchungen(db)] == [D("10.00")]


def test_trinkgeld_und_null_prozent_werden_gemeldet_nicht_gebucht(db, kasse):
    _zbon(kasse, 504, 15, "2027-01-05", {"Bar": 50.0}, {19: 30.0, 0: 20.0}, tips=3.5)
    erg = _abgleich(db)
    texte = " ".join(erg.gebucht[0].hinweise)
    assert "20,00 € zu 0 %" in texte and "Trinkgeld 3,50 €" in texte
    assert [e.brutto_betrag for e in _buchungen(db)] == [D("30.00")]
    v = db.query(HelloCashVerknuepfung).filter_by(bereich="zbon").one()
    assert v.hellocash_id == "504" and json.loads(v.abgleich_stand)["hinweise"]


def test_widerspruechliche_summen_werden_nicht_gebucht(db, kasse):
    _zbon(kasse, 505, 16, "2027-01-06", {"Bar": 50.0}, {19: 49.0})
    erg = _abgleich(db)
    assert "passen nicht zusammen" in erg.offen[0].grund and not _buchungen(db)
    assert not db.query(HelloCashVerknuepfung).filter_by(bereich="zbon").all()


def test_vor_dem_startdatum_und_ohne_startdatum_nichts(db, kasse):
    _zbon(kasse, 506, 3, "2026-12-31", {"Bar": 50.0}, {19: 50.0})
    assert not _abgleich(db).gebucht
    u = db.query(Unternehmen).first()
    u.hellocash_zbon_ab = None
    db.commit()
    _zbon(kasse, 507, 4, "2027-01-07", {"Bar": 50.0}, {19: 50.0})
    assert not _abgleich(db).gebucht and not _buchungen(db)


def test_zurueckgesetzte_nummer_wird_nicht_verwechselt(db, kasse):
    _zbon(kasse, 508, 1, "2027-01-08", {"Bar": 10.0}, {19: 10.0})
    _zbon(kasse, 509, 1, "2027-01-09", {"Bar": 20.0}, {19: 20.0})   # neuer Nummernkreis, gleiche Nr.
    erg = _abgleich(db)
    assert [g.datum for g in erg.gebucht] == [date(2027, 1, 9)]
    assert "mehrfach vergeben" in erg.offen[0].grund


def test_kleinunternehmer_je_zahlungsart_ohne_steuer(db, kasse):
    u = db.query(Unternehmen).first()
    u.ist_kleinunternehmer = True
    db.commit()
    _zbon(kasse, 510, 20, "2027-01-10", {"Bar": 30.0, "SumUp": 20.0}, {19: 50.0}, steuer="small_business")
    _abgleich(db)
    b = _buchungen(db)
    assert [(e.zahlungsart, e.brutto_betrag, e.ust_betrag) for e in b] == [
        ("Kasse", D("30.00"), D("0.00")), ("PayPal", D("20.00"), D("0.00"))]
    assert db.get(Kategorie, b[0].kategorie_id).name == "Betriebseinnahmen (Kleinunternehmer)"


def test_abweichender_steuerstatus_bleibt_offen(db, kasse):
    _zbon(kasse, 511, 21, "2027-01-11", {"Bar": 30.0}, {19: 30.0}, steuer="small_business")
    assert "Steuerstatus" in _abgleich(db).offen[0].grund


def test_nur_mit_eingeschalteter_anbindung(db, kasse):
    db.query(Unternehmen).first().hellocash_aktiv = False
    db.commit()
    with pytest.raises(HTTPException) as e:
        _abgleich(db)
    assert e.value.status_code == 409


def test_zuordnung_null_erlaubt_negative_nicht():
    from api.schemas import UnternehmenUpdate
    assert UnternehmenUpdate(hellocash_zuordnung='{"Rechnung": 0}').hellocash_zuordnung == '{"Rechnung": 0}'
    with pytest.raises(ValueError):
        UnternehmenUpdate(hellocash_zuordnung='{"Rechnung": -1}')
    with pytest.raises(ValueError):
        UnternehmenUpdate(hellocash_zbon_uhrzeit="24:00")
    with pytest.raises(ValueError):
        UnternehmenUpdate(hellocash_zbon_abruf="stuendlich")


def test_migration_241_fuegt_spalten_hinzu(tmp_path, monkeypatch):
    import main
    db_path = tmp_path / "alt.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    Base.metadata.create_all(bind=engine)
    with engine.connect() as conn:
        for spalte in ("hellocash_zbon_ab", "hellocash_zbon_abruf", "hellocash_zbon_uhrzeit"):
            conn.execute(text(f"ALTER TABLE unternehmen DROP COLUMN {spalte}"))
        conn.execute(text("PRAGMA user_version = 240"))
        conn.commit()
    main._run_migrations()
    main._run_migrations()   # zweiter Lauf ändert nichts
    with engine.connect() as conn:
        spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)"))}
        assert {"hellocash_zbon_ab", "hellocash_zbon_abruf", "hellocash_zbon_uhrzeit"} <= spalten
        assert conn.execute(text("PRAGMA user_version")).scalar() >= 241


def test_gutscheinverkauf_als_einzweckgutschein(db, kasse):
    db.query(Unternehmen).first().hellocash_gutschein_satz = 19
    db.commit()
    # Verkauf 50 € Dienstleistung + Gutschein 40 € (0 %, Gutscheinfunktion), bar und mit Karte
    _zbon(kasse, 520, 30, "2027-01-20", {"Bar": 70.0, "SumUp": 20.0}, {19: 50.0, 0: 40.0})
    _bon(kasse, 11, "2027-01-20T10:00:00+01:00", {"Bar": 50.0}, {19: 50.0})
    _bon(kasse, 12, "2027-01-20T11:00:00+01:00", {"Bar": 20.0, "SumUp": 20.0}, {0: 40.0})
    erg = _abgleich(db)
    texte = {e.beschreibung: (e.zahlungsart, e.ust_satz, e.brutto_betrag) for e in _buchungen(db)}
    assert texte["helloCash Z-Bon 30: Gutscheinverkauf Bar 19 %"] == ("Kasse", D("19"), D("20.00"))
    assert texte["helloCash Z-Bon 30: Gutscheinverkauf SumUp 19 %"] == ("PayPal", D("19"), D("20.00"))
    assert texte["helloCash Z-Bon 30: Bar 19 %"] == ("Kasse", D("19"), D("50.00"))
    assert "40,00 € zu 0 % als Gutscheinverkauf mit 19 % gebucht" in erg.gebucht[0].hinweise[0]
    assert sum(v[2] for v in texte.values()) == D("90.00")


def test_gutschein_satz_nur_7_oder_19():
    from api.schemas import UnternehmenUpdate
    assert UnternehmenUpdate(hellocash_gutschein_satz=19).hellocash_gutschein_satz == 19
    with pytest.raises(ValueError):
        UnternehmenUpdate(hellocash_gutschein_satz=16)
