"""Migration 243: SumUp-Zugang (Stufe 1) – Händlernummer ermitteln, Auszahlungen lesen, nur GET."""
from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from api import sumup as sumup_api
from database.connection import Base
from database.models import Unternehmen
from utils import geheimnisse, sumup


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    u = Unternehmen(firmenname="Laden", strasse="Weg", hausnummer="1", plz="12345", ort="Ort")
    s.add(u)
    u.sumup_aktiv = True
    geheimnisse.passwort_setzen(u, "sumup_token", "sup_sk_geheim")
    s.commit()
    yield s
    s.close()


def test_verbindungstest_merkt_haendlernummer(db, monkeypatch):
    aufrufe = []

    def fake(token, pfad, parameter=None):
        aufrufe.append(pfad)
        if pfad == "/v0.1/me":
            return {"merchant_profile": {"merchant_code": "MH4H92C7"}}
        if pfad == "/v1.0/merchants/MH4H92C7/payouts":
            return [{"id": 1, "type": "PAYOUT", "amount": 98.61, "fee": 1.39, "date": str(date.today()),
                     "currency": "EUR", "status": "SUCCESSFUL", "reference": "x", "transaction_code": "T"}]
        raise AssertionError(pfad)

    monkeypatch.setattr(sumup, "_anfrage", fake)
    erg = sumup_api.verbindung_testen(db=db)
    assert (erg.haendler, erg.auszahlungen) == ("MH4H92C7", 1)
    assert db.query(Unternehmen).first().sumup_haendler == "MH4H92C7"


def test_haendlernummer_aus_mitgliedschaften(monkeypatch):
    def fake(token, pfad, parameter=None):
        if pfad == "/v0.1/me":
            return {}
        return {"items": [{"resource": {"id": "M2DDT39A", "type": "merchant"}}]}
    monkeypatch.setattr(sumup, "_anfrage", fake)
    assert sumup.haendlernummer("x") == "M2DDT39A"


def test_nur_mit_eingeschalteter_anbindung(db):
    db.query(Unternehmen).first().sumup_aktiv = False
    db.commit()
    with pytest.raises(HTTPException) as e:
        sumup_api.verbindung_testen(db=db)
    assert e.value.status_code == 409


def test_migration_243(tmp_path, monkeypatch):
    import main
    db_path = tmp_path / "alt.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    Base.metadata.create_all(bind=engine)
    with engine.connect() as conn:
        for sp in ("sumup_aktiv", "sumup_token", "sumup_konto_id", "sumup_ab", "sumup_haendler"):
            conn.execute(text(f"ALTER TABLE unternehmen DROP COLUMN {sp}"))
        conn.execute(text("PRAGMA user_version = 242"))
        conn.commit()
    main._run_migrations()
    main._run_migrations()
    with engine.connect() as conn:
        sp = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)"))}
        assert {"sumup_aktiv", "sumup_token", "sumup_konto_id", "sumup_ab", "sumup_haendler"} <= sp
        assert conn.execute(text("PRAGMA user_version")).scalar() >= 243


# ── Buchen (Aufbau wie die echten Daten Dezember 2026: je Kartenzahlung ein Eintrag, amount netto) ─

from decimal import Decimal  # noqa: E402

from database.models import Journaleintrag, Kategorie, Konto, ZahlungsdienstleisterAbrechnung  # noqa: E402
from database.seed import seed_kategorien, seed_nummernkreise  # noqa: E402
from utils import sumup_abrechnung  # noqa: E402

D = Decimal


def _eintrag(i, ref, tag, amount, fee, typ="PAYOUT", status="SUCCESSFUL"):
    return {"id": i, "type": typ, "amount": amount, "fee": fee, "date": tag, "currency": "EUR",
            "status": status, "reference": ref, "transaction_code": f"T{i}"}


@pytest.fixture
def buchbar(db, monkeypatch):
    seed_nummernkreise(db)
    seed_kategorien(db)
    k = Konto(name="SumUp", anbieter="SumUp", kontoart="zahlungsdienstleister", kennung="x", aktiv=True)
    db.add(k)
    db.flush()
    u = db.query(Unternehmen).first()
    u.sumup_konto_id = k.id
    u.sumup_ab = date(2026, 12, 1)
    u.sumup_haendler = "MH4H92C7"
    db.commit()
    daten = {"liste": []}

    def fake(token, pfad, parameter=None):
        assert pfad == "/v1.0/merchants/MH4H92C7/payouts"
        return [e for e in daten["liste"] if parameter["start_date"] <= e["date"] <= parameter["end_date"]]

    monkeypatch.setattr(sumup, "_anfrage", fake)
    monkeypatch.setattr(sumup_abrechnung, "_heute", lambda: date(2026, 12, 26))
    return daten


def _woche_2212():
    return [_eintrag(1, "P-2212", "2026-12-22", 335.95, 3.05), _eintrag(2, "P-2212", "2026-12-22", 853.25, 7.75),
            _eintrag(3, "P-2212", "2026-12-22", 14.57, 0.13), _eintrag(4, "P-2212", "2026-12-22", 772.98, 7.02)]


def test_auszahlung_gebuehren_und_geldtransit(db, buchbar):
    buchbar["liste"] = _woche_2212()
    erg = sumup_api.abgleich(db=db)
    g = erg.gebucht[0]
    assert (g.umsatz, g.gebuehren, g.betrag, g.abzuege) == (D("1994.70"), D("17.95"), D("1976.75"), D("0.00"))
    geb, aus = db.query(Journaleintrag).order_by(Journaleintrag.id).all()
    assert (geb.brutto_betrag, db.get(Kategorie, geb.kategorie_id).name) == (D("17.95"), "Bankgebühren")
    assert (aus.brutto_betrag, db.get(Kategorie, aus.kategorie_id).name) == (D("1976.75"), "Geldtransit")
    assert all(e.datum == date(2026, 12, 22) and e.art == "Ausgabe" and e.immutable for e in (geb, aus))
    assert not sumup_api.abgleich(db=db).gebucht   # nie doppelt
    assert db.query(ZahlungsdienstleisterAbrechnung).one().abrechnung_id == "P-2212"


def test_mehrere_auszahlungen_und_startdatum(db, buchbar):
    buchbar["liste"] = [_eintrag(9, "P-2411", "2026-11-24", 50.0, 0.45)] + _woche_2212() + [
        _eintrag(5, "P-1512", "2026-12-15", 218.91, 1.99)]
    erg = sumup_api.abgleich(db=db)
    assert [g.referenz for g in erg.gebucht] == ["P-1512", "P-2212"]   # November vor dem Startdatum


def test_abzug_mindert_auszahlung_mit_hinweis(db, buchbar):
    buchbar["liste"] = _woche_2212() + [_eintrag(6, "P-2212", "2026-12-22", -20.0, 0.0, typ="REFUND_DEDUCTION")]
    g = sumup_api.abgleich(db=db).gebucht[0]
    assert g.betrag == D("1956.75") and g.abzuege == D("20.00") and "20,00 € Abzüge" in g.hinweise[0]


def test_fehlgeschlagene_auszahlung_wird_nicht_gebucht(db, buchbar):
    buchbar["liste"] = [_eintrag(7, "P-0812", "2026-12-08", 100.0, 0.9, status="FAILED")]
    erg = sumup_api.abgleich(db=db)
    assert not erg.gebucht and not db.query(Journaleintrag).all()


def test_bankeingang_ohne_referenz_ueber_anbietername(db, buchbar):
    from api.bank_import import auto_buchen
    from database.models import BankImport, BankTransaktion
    buchbar["liste"] = _woche_2212()
    sumup_api.abgleich(db=db)
    bank = Konto(name="Giro", anbieter="Bank", kontoart="bank", iban="DE02120300000000202051", aktiv=True)
    db.add(bank)
    db.flush()
    imp = BankImport(konto_id=bank.id, template_id="X", dateiname="x.csv")
    db.add(imp)
    db.flush()
    tx = BankTransaktion(konto_id=bank.id, import_id=imp.id, datum=date(2026, 12, 23), betrag=D("1976.75"),
                         verwendungszweck="Auszahlung", partner_name="SumUp Payments Limited")
    db.add(tx)
    db.commit()
    assert auto_buchen(bank.id, db=db).gebucht == 1
    db.refresh(tx)
    assert db.get(Kategorie, db.get(Journaleintrag, tx.journal_id).kategorie_id).name == "Geldtransit"
