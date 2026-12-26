"""Migration 242: Mollie-Abrechnungen (Settlements) buchen – Gebühren als Ausgabe, Auszahlung als
Geldtransit vom Mollie-Konto, jede Abrechnung höchstens einmal, Unstimmiges bleibt offen."""
import copy
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from api import mollie as mollie_api
from database.connection import Base
from database.models import Journaleintrag, Kategorie, Konto, Unternehmen, ZahlungsdienstleisterAbrechnung
from database.seed import seed_kategorien, seed_nummernkreise
from utils import geheimnisse, mollie, mollie_abrechnung
from utils.kontostaende import ZAHLUNGSART_KONTOART  # noqa: F401  (Zahlungsart PayPal → Zahlungsdienstleister)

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
    k = Konto(name="Mollie", anbieter="Mollie", kontoart="zahlungsdienstleister", kennung="x", aktiv=True)
    s.add(k)
    s.flush()
    u.mollie_aktiv = True
    u.mollie_konto_id = k.id
    u.mollie_ab = date(2027, 1, 1)
    geheimnisse.passwort_setzen(u, "mollie_token", "access_geheim")
    s.commit()
    yield s
    s.close()


def _geld(v):
    return {"currency": "EUR", "value": f"{v:.4f}"}


def _abrechnung(sid, ref, tag, umsatz, kosten, auszahlung=None, status="paidout", vat=0.0):
    return {"resource": "settlement", "id": sid, "reference": ref, "status": status,
            "createdAt": f"{tag}T09:00:00+00:00", "settledAt": f"{tag}T10:00:00+00:00",
            "amount": {"currency": "EUR", "value": f"{(umsatz - kosten) if auszahlung is None else auszahlung:.2f}"},
            "periods": {tag[:4]: {tag[5:7]: {
                "revenue": [{"description": "Kartenzahlungen", "method": "creditcard", "count": 3,
                             "amountNet": _geld(umsatz), "amountVat": None, "amountGross": _geld(umsatz)}],
                "costs": [{"description": "Gebühren Karte", "method": "creditcard", "count": 3,
                           "rate": {"fixed": None, "percentage": "1.8"},
                           "amountNet": _geld(kosten - vat), "amountVat": _geld(vat) if vat else None,
                           "amountGross": _geld(kosten)}]}}}}


@pytest.fixture
def konto_mollie(monkeypatch):
    m = {"liste": []}

    def fake(token, url):
        mollie._token_pruefen(token)
        if url.startswith("/settlements?"):
            return {"count": len(m["liste"]), "_embedded": {"settlements": copy.deepcopy(m["liste"])}, "_links": {}}
        if url.startswith("/settlements/"):
            return copy.deepcopy(next(s for s in m["liste"] if s["id"] == url.rsplit("/", 1)[1]))
        raise AssertionError(url)

    monkeypatch.setattr(mollie, "_anfrage", fake)
    return m


def _buchungen(db):
    return db.query(Journaleintrag).order_by(Journaleintrag.id).all()


def test_gebuehr_und_auszahlung_vom_mollie_konto(db, konto_mollie):
    konto_mollie["liste"] = [_abrechnung("stl_1", "1234567.2701.01", "2027-01-05", 100.00, 1.39)]
    erg = mollie_api.abgleich(db=db)
    assert [g.referenz for g in erg.gebucht] == ["1234567.2701.01"] and not erg.offen
    g, a = _buchungen(db)
    assert (g.art, g.brutto_betrag, g.ust_betrag, g.vorsteuer_betrag) == ("Ausgabe", D("1.39"), D("0.00"), D("0.00"))
    assert db.get(Kategorie, g.kategorie_id).name == "Bankgebühren"
    assert (a.art, a.brutto_betrag) == ("Ausgabe", D("98.61"))
    assert db.get(Kategorie, a.kategorie_id).name == "Geldtransit"
    konto = db.query(Konto).one()
    assert all(e.konto_id == konto.id and e.zahlungsart == "PayPal" and e.immutable and e.signatur
               and e.datum == date(2027, 1, 5) and e.externe_belegnr == "1234567.2701.01" for e in (g, a))
    # nie doppelt
    assert not mollie_api.abgleich(db=db).gebucht and len(_buchungen(db)) == 2
    assert db.query(ZahlungsdienstleisterAbrechnung).one().gebuehren == D("1.39")


def test_offene_und_alte_abrechnungen_werden_nicht_gebucht(db, konto_mollie):
    konto_mollie["liste"] = [
        _abrechnung("stl_2", "R2", "2027-01-10", 50.0, 1.0, status="open"),
        _abrechnung("stl_3", "R3", "2026-12-20", 50.0, 1.0),
    ]
    erg = mollie_api.abgleich(db=db)
    assert not erg.gebucht and not erg.offen and not _buchungen(db)


def test_unstimmige_abrechnung_bleibt_offen(db, konto_mollie):
    konto_mollie["liste"] = [_abrechnung("stl_4", "R4", "2027-01-06", 100.0, 1.39, auszahlung=90.00)]
    erg = mollie_api.abgleich(db=db)
    assert "passt nicht zusammen" in erg.offen[0].grund and not _buchungen(db)
    assert not db.query(ZahlungsdienstleisterAbrechnung).all()


def test_umsatzsteuer_auf_gebuehren_wird_gemeldet(db, konto_mollie):
    konto_mollie["liste"] = [_abrechnung("stl_5", "R5", "2027-01-07", 100.0, 1.19, vat=0.19)]
    erg = mollie_api.abgleich(db=db)
    assert "0,19 € Umsatzsteuer" in erg.gebucht[0].hinweise[0]
    assert _buchungen(db)[0].vorsteuer_betrag == D("0.00")


def test_ohne_konto_nur_hinweis(db, konto_mollie):
    db.query(Unternehmen).first().mollie_konto_id = None
    db.commit()
    konto_mollie["liste"] = [_abrechnung("stl_6", "R6", "2027-01-08", 10.0, 0.5)]
    erg = mollie_api.abgleich(db=db)
    assert erg.hinweise and not erg.gebucht and not _buchungen(db)


def test_zahlungs_api_schluessel_wird_abgelehnt():
    with pytest.raises(mollie.MollieFehler) as e:
        mollie._token_pruefen("live_abc")
    assert "erweitertes Zugriffstoken" in str(e.value)


def test_nur_mit_eingeschalteter_anbindung(db, konto_mollie):
    db.query(Unternehmen).first().mollie_aktiv = False
    db.commit()
    with pytest.raises(HTTPException) as e:
        mollie_api.abgleich(db=db)
    assert e.value.status_code == 409


def test_summen_mit_vier_nachkommastellen():
    s = _abrechnung("x", "x", "2027-01-05", 100.0, 1.3949)
    s["amount"]["value"] = "98.61"
    z = mollie_abrechnung.summen(s)
    assert z["gebuehren"] == D("1.39") and z["auszahlung"] == D("98.61")


def test_migration_242(tmp_path, monkeypatch):
    import main
    db_path = tmp_path / "alt.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    Base.metadata.create_all(bind=engine)
    with engine.connect() as conn:
        for spalte in ("mollie_aktiv", "mollie_token", "mollie_konto_id", "mollie_ab"):
            conn.execute(text(f"ALTER TABLE unternehmen DROP COLUMN {spalte}"))
        conn.execute(text("DROP TABLE zahlungsdienstleister_abrechnungen"))
        conn.execute(text("PRAGMA user_version = 241"))
        conn.commit()
    main._run_migrations()
    main._run_migrations()
    with engine.connect() as conn:
        spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)"))}
        assert {"mollie_aktiv", "mollie_token", "mollie_konto_id", "mollie_ab"} <= spalten
        assert conn.execute(text("SELECT count(*) FROM zahlungsdienstleister_abrechnungen")).scalar() == 0
        assert conn.execute(text("PRAGMA user_version")).scalar() >= 242


def test_abzuege_wie_im_dashboard_getrennt():
    # Dashboard: Umsatz 771,84, Abzüge 6,88, Gebühren 0,00, ausgezahlt 764,96
    s = _abrechnung("y", "y", "2026-11-25", 771.84, 0.0, auszahlung=764.96)
    s["periods"]["2026"]["11"]["revenue"].append(
        {"description": "Rückerstattungen", "method": "refund", "count": 1,
         "amountNet": _geld(-6.88), "amountVat": None, "amountGross": _geld(-6.88)})
    s["periods"]["2026"]["11"]["costs"] = []
    z = mollie_abrechnung.summen(s)
    assert (z["umsatz"], z["abzuege"], z["gebuehren"], z["auszahlung"]) == (
        D("771.84"), D("6.88"), D("0.00"), D("764.96"))


# ── Bankseite: Zahlungseingang der Auszahlung als Umbuchung ────────────────────────────────────

def _bank_tx(db, betrag, text_, tag=date(2027, 1, 7)):
    from database.models import BankImport, BankTransaktion
    bank = db.query(Konto).filter_by(name="Girokonto").first()
    if bank is None:
        bank = Konto(name="Girokonto", anbieter="Bank", kontoart="bank", iban="DE02120300000000202051", aktiv=True)
        db.add(bank)
        db.flush()
    imp = BankImport(konto_id=bank.id, template_id="TEST", dateiname="x.csv")
    db.add(imp)
    db.flush()
    tx = BankTransaktion(konto_id=bank.id, import_id=imp.id, datum=tag, betrag=D(str(betrag)),
                         verwendungszweck=text_, partner_name="Stichting Mollie Payments")
    db.add(tx)
    db.flush()
    return bank, tx


def _geldtransit_saldo(db):
    kat = db.query(Kategorie).filter_by(name="Geldtransit").one()
    s = D("0")
    for e in db.query(Journaleintrag).filter_by(kategorie_id=kat.id):
        s += e.brutto_betrag if e.art == "Einnahme" else -e.brutto_betrag
    return s


def test_bankeingang_wird_als_umbuchung_gebucht(db, konto_mollie):
    from api.bank_import import auto_buchen
    from utils.mollie_abrechnung import bank_tx_vorbelegen
    konto_mollie["liste"] = [_abrechnung("stl_1", "1234567.2701.01", "2027-01-05", 100.00, 1.39)]
    mollie_api.abgleich(db=db)
    bank, tx = _bank_tx(db, 98.61, "Auszahlung 1234567 2701 01 Mollie")
    assert bank_tx_vorbelegen(db, tx)          # wie beim Import
    db.commit()
    erg = auto_buchen(bank.id, db=db)
    assert erg.gebucht == 1
    db.refresh(tx)
    e = db.get(Journaleintrag, tx.journal_id)
    assert (e.art, e.brutto_betrag, e.konto_id, db.get(Kategorie, e.kategorie_id).name) == (
        "Einnahme", D("98.61"), bank.id, "Geldtransit")
    assert _geldtransit_saldo(db) == D("0.00")   # Mollie-Seite − Bankseite gleicht sich aus


def test_abrechnung_nach_dem_bankimport_belegt_vor(db, konto_mollie):
    _, tx = _bank_tx(db, 98.61, "MOLLIE 1234567.2701.01")
    db.commit()
    konto_mollie["liste"] = [_abrechnung("stl_1", "1234567.2701.01", "2027-01-05", 100.00, 1.39)]
    mollie_api.abgleich(db=db)
    db.refresh(tx)
    assert tx.kategorie_id == db.query(Kategorie).filter_by(name="Geldtransit").one().id and tx.journal_id is None


def test_anderer_betrag_oder_ohne_referenz_wird_nicht_erkannt(db, konto_mollie):
    from utils.mollie_abrechnung import abrechnung_zur_bank_tx
    konto_mollie["liste"] = [_abrechnung("stl_1", "1234567.2701.01", "2027-01-05", 100.00, 1.39)]
    mollie_api.abgleich(db=db)
    _, falscher_betrag = _bank_tx(db, 98.60, "1234567.2701.01")
    _, zu_spaet = _bank_tx(db, 98.61, "1234567.2701.01", tag=date(2027, 2, 5))
    _, fremd = _bank_tx(db, 98.61, "Gutschrift")
    fremd.partner_name = "Max Muster"   # weder Referenz noch Anbietername
    assert all(abrechnung_zur_bank_tx(db, t) is None for t in (falscher_betrag, zu_spaet, fremd))
    # ohne Referenz, aber „Mollie“ im Namen und genau eine passende Auszahlung → erkannt
    _, ohne_ref = _bank_tx(db, 98.61, "Auszahlung")
    assert abrechnung_zur_bank_tx(db, ohne_ref) is not None


def _echte_abrechnung_2611():
    # Aufbau wie die echte Antwort vom 25.11.2026: Gebühr der Kassen-App als Minusposten im Umsatz
    return {"resource": "settlement", "id": "stl_app", "reference": "1111111.2611.01", "status": "paidout",
            "createdAt": "2026-11-25T05:00:00+00:00", "settledAt": "2026-11-25T06:00:00+00:00",
            "amount": {"currency": "EUR", "value": "764.96"},
            "periods": {"2026": {"11": {"revenue": [
                {"description": "Application Fees", "method": None, "count": 9,
                 "amountNet": _geld(-6.88), "amountVat": _geld(0), "amountGross": _geld(-6.88)},
                {"description": "Point of sale", "method": "pointofsale", "count": 9,
                 "amountNet": _geld(771.84), "amountVat": None, "amountGross": _geld(771.84)}]}}}}


def test_application_fees_werden_als_gebuehr_gebucht(db, konto_mollie):
    db.query(Unternehmen).first().mollie_ab = date(2026, 11, 1)
    db.commit()
    konto_mollie["liste"] = [_echte_abrechnung_2611()]
    erg = mollie_api.abgleich(db=db)
    g = erg.gebucht[0]
    assert (g.umsatz, g.abzuege, g.gebuehren, g.betrag) == (D("771.84"), D("6.88"), D("0.00"), D("764.96"))
    assert not g.hinweise
    app, aus = _buchungen(db)
    assert "Application Fees" in app.beschreibung and app.brutto_betrag == D("6.88") and app.vorsteuer_betrag == 0
    assert db.get(Kategorie, app.kategorie_id).name == "Bankgebühren"
    assert aus.brutto_betrag == D("764.96")
    # Mollie-Konto nach Z-Bon (+771,84) ausgeglichen: 771,84 − 6,88 − 764,96 = 0
    assert D("771.84") - app.brutto_betrag - aus.brutto_betrag == 0
    assert db.query(ZahlungsdienstleisterAbrechnung).one().gebuehren == D("6.88")


def test_rueckerstattung_nur_als_hinweis(db, konto_mollie):
    s = _abrechnung("stl_r", "R9", "2027-01-05", 100.0, 0.0, auszahlung=90.00)
    s["periods"]["2027"]["01"]["costs"] = []
    s["periods"]["2027"]["01"]["revenue"].append(
        {"description": "Refunds", "method": "refund", "count": 1, "amountNet": _geld(-10),
         "amountVat": None, "amountGross": _geld(-10)})
    konto_mollie["liste"] = [s]
    erg = mollie_api.abgleich(db=db)
    assert "10,00 € Rückerstattungen" in erg.gebucht[0].hinweise[0]
    assert [e.brutto_betrag for e in _buchungen(db)] == [D("90.00")]
