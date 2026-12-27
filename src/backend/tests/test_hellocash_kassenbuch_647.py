"""Issue #647 Stufe 2: Entnahmen/Einlagen aus dem helloCash-Kassenbuch buchen (Ladenkasse ↔ Handkasse,
privat) und den Kassenstand der Ladenkasse gegen helloCash kontrollieren."""
import json
from datetime import date
from decimal import Decimal

import pytest

from database.models import HelloCashVerknuepfung, Journaleintrag, Kategorie, Konto, Unternehmen
from test_hellocash_zbon_647 import _abgleich, _zbon, db, kasse as _kasse_fixture  # noqa: F401

D = Decimal


@pytest.fixture
def kasse(_kasse_fixture, monkeypatch):
    k = _kasse_fixture
    k["kassenbuch"] = []
    k["saldo"] = {}
    from utils import hellocash
    vorher = hellocash._anfrage

    def fake(token, pfad, parameter=None, **kw):
        if pfad == "/cashbook":
            return {"data": [e for e in k["kassenbuch"] if parameter["from"] <= e["created_at"][:10] <= parameter["to"]],
                    "pagination": {"has_more": False}}
        if pfad == "/cashbook/saldo":
            return {"data": {"saldo": k["saldo"].get(parameter.get("end_date")), "currency": "EUR"}}
        return vorher(token, pfad, parameter, **kw)

    monkeypatch.setattr(hellocash, "_anfrage", fake)
    return k


def _eintrag(k, eid, typ, art, betrag, tag="2027-01-10", system=False, storniert=False, tax=0, text=""):
    k["kassenbuch"].append({"id": eid, "number": eid - 700, "type": typ, "business_type": art, "gross": betrag,
                            "net": betrag - tax, "tax": tax, "description": text, "system_entry": system,
                            "cancelled": storniert, "mode": "default", "created_at": f"{tag}T18:00:00+01:00"})


def _buchungen(db):
    return [(e.zahlungsart, e.art, e.brutto_betrag, db.get(Kategorie, e.kategorie_id).name)
            for e in db.query(Journaleintrag).order_by(Journaleintrag.id)]


def _handkasse_auffuellen(db, betrag):
    from api.journal import _felder_aus_data, _naechste_belegnr
    from api.schemas import JournalEintragCreate
    kat = db.query(Kategorie).filter_by(name="Privateinlage").one()
    f = _felder_aus_data(JournalEintragCreate(datum=date(2027, 1, 2), beschreibung="Start", kategorie_id=kat.id,
                                              zahlungsart="Bar", art="Einnahme", brutto_betrag=D(betrag)), db)
    db.add(Journaleintrag(belegnr=_naechste_belegnr(db, date(2027, 1, 2)), immutable=True, **f))
    db.commit()


def test_entnahme_an_handkasse_beide_seiten_geldtransit(db, kasse):
    _eintrag(kasse, 801, "take_out", "business", 200.0, text="Wechselgeld raus")
    _eintrag(kasse, 802, "deposit", "business", 50.0)          # vorher Handkasse auffüllen
    _eintrag(kasse, 803, "take_out", "business", 9.99, system=True)   # automatisch aus Barverkauf: nicht
    _handkasse_auffuellen(db, "100.00")
    erg = _abgleich(db)
    assert [(g.art, g.nummer) for g in erg.gebucht] == [("kassenbuch", "101"), ("kassenbuch", "102")]
    b = _buchungen(db)[1:]   # ohne Startbuchung
    assert b == [("Kasse", "Ausgabe", D("200.00"), "Geldtransit"), ("Bar", "Einnahme", D("200.00"), "Geldtransit"),
                 ("Kasse", "Einnahme", D("50.00"), "Geldtransit"), ("Bar", "Ausgabe", D("50.00"), "Geldtransit")]
    assert db.query(Konto).filter_by(name="Ladenkasse").one().id == db.query(Journaleintrag).filter_by(
        zahlungsart="Kasse").first().konto_id
    assert not _abgleich(db).gebucht     # nie doppelt


def test_privat_entnahme_und_einlage(db, kasse):
    _eintrag(kasse, 811, "take_out", "private", 30.0)
    _eintrag(kasse, 812, "deposit", "private", 20.0)
    _abgleich(db)
    assert _buchungen(db) == [("Kasse", "Ausgabe", D("30.00"), "Privatentnahme"),
                              ("Kasse", "Einnahme", D("20.00"), "Privateinlage")]


def test_mit_steuer_trinkgeld_und_storniert_nur_hinweis(db, kasse):
    _eintrag(kasse, 821, "take_out", "business", 11.90, tax=1.90)
    _eintrag(kasse, 822, "take_out", "tip_employee", 5.0)
    _eintrag(kasse, 823, "take_out", "business", 40.0, storniert=True)
    erg = _abgleich(db)
    assert not erg.gebucht and not _buchungen(db)
    text = " ".join(erg.hinweise)
    assert "Umsatzsteuer" in text and "Trinkgeld" in text and "123" not in text
    assert db.query(HelloCashVerknuepfung).filter_by(bereich="kassenbuch").count() == 3
    assert not _abgleich(db).hinweise    # Hinweis nur einmal


def test_handkasse_reicht_nicht_bleibt_offen(db, kasse):
    _eintrag(kasse, 831, "deposit", "business", 500.0)
    erg = _abgleich(db)
    assert "Handkasse reicht" in erg.offen[0].grund and erg.offen[0].art == "kassenbuch"
    _handkasse_auffuellen(db, "600.00")
    assert _abgleich(db).gebucht[0].nummer == "131"


def test_spaeter_storniert_meldet_einmal(db, kasse):
    _eintrag(kasse, 841, "take_out", "private", 30.0)
    _abgleich(db)
    kasse["kassenbuch"][0]["cancelled"] = True
    erg = _abgleich(db)
    assert any("storniert" in h and "Journal stornieren" in h for h in erg.hinweise)
    assert not any("storniert" in h for h in _abgleich(db).hinweise)


def test_ladenkasse_nicht_eindeutig(db, kasse):
    u = db.query(Unternehmen).first()
    zu = json.loads(u.hellocash_zuordnung)
    zu["Bar"] = db.query(Konto).filter_by(name="SumUp").one().id   # keine Kasse zugeordnet
    u.hellocash_zuordnung = json.dumps(zu)
    db.commit()
    _eintrag(kasse, 851, "take_out", "private", 30.0)
    erg = _abgleich(db)
    assert any("Ladenkasse ist nicht eindeutig" in h for h in erg.hinweise) and not _buchungen(db)


# ── Saldo-Kontrolle ───────────────────────────────────────────────────────────────────────────

def test_saldo_ohne_anfangsbestand_schlaegt_wert_vor(db, kasse):
    _zbon(kasse, 601, 40, "2027-01-02", {"Bar": 100.0}, {19: 100.0})
    kasse["saldo"] = {"2026-12-31": 150.0, "2027-01-02": 250.0}
    erg = _abgleich(db)
    assert any("Anfangsbestand der Ladenkasse" in h and "150,00 €" in h and "Kontostände der Bank- und Zahlungskonten" in h
               for h in erg.hinweise)
    # mit eingeschalteten Kontoständen: direkt auf das Konto verweisen
    db.query(Unternehmen).first().kontostaende_aktiv = True
    db.commit()
    _zbon(kasse, 604, 43, "2027-01-03", {"Bar": 10.0}, {19: 10.0})
    kasse["saldo"]["2027-01-03"] = 260.0
    assert any("Einstellungen → Konten → „Ladenkasse“" in h for h in _abgleich(db).hinweise)


def test_saldo_passt_und_weicht_ab(db, kasse):
    k = db.query(Konto).filter_by(name="Ladenkasse").one()
    k.anfangsbestand, k.anfangsbestand_datum = D("150.00"), date(2027, 1, 1)
    db.commit()
    _zbon(kasse, 602, 41, "2027-01-02", {"Bar": 100.0}, {19: 100.0})
    kasse["saldo"] = {"2027-01-02": 250.0}
    assert not any("Kassenstand" in h for h in _abgleich(db).hinweise)    # 150 + 100 = 250
    _zbon(kasse, 603, 42, "2027-01-03", {"Bar": 80.0}, {19: 80.0})
    kasse["saldo"]["2027-01-03"] = 300.0                                    # RF: 330
    erg = _abgleich(db)
    assert any("laut helloCash 300,00 €" in h and "laut RechnungsFee 330,00 €" in h for h in erg.hinweise)
