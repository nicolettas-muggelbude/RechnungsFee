"""Issue #647 Stufe 1: helloCash-Anbindung – Opt-in, Token im Schlüsselbund, Kontoart „kasse“
(POS-Kasse neben der Barkasse) mit DATEV-Nebenkasse, Verbindungstest."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import main
from api import hellocash as hc_api
from api.datev import _gegenkonto
from api.konten import create_konto
from api.schemas import KontoCreate
from database.connection import Base
from database.models import Konto, Unternehmen
from utils import geheimnisse, hellocash
from utils.datev_konten import finanzkonten_umstellen, naechste_freie_kontonummer


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add(Unternehmen(firmenname="Laden GmbH", strasse="Weg", hausnummer="1", plz="12345",
                      ort="Ort", kontenrahmen="SKR04"))
    s.commit()
    yield s
    s.close()


def _kasse(db, name="Ladenkasse"):
    return create_konto(KontoCreate(name=name, anbieter="helloCash", kontoart="kasse"), db=db)


# --- Kontoart „kasse“ -------------------------------------------------------------------------

def test_kasse_ohne_iban_nie_standard_mit_nebenkasse(db):
    k = _kasse(db)
    assert k.kontoart == "kasse"
    assert k.iban is None
    assert k.ist_standard is False          # auch als erstes Konto
    assert k.datev_kontonummer == "1610"    # SKR04 Nebenkasse 1
    assert _kasse(db, "Zweite Kasse").datev_kontonummer == "1620"
    assert naechste_freie_kontonummer(db, "kasse") is None


def test_kasse_skr03_und_kontenrahmenwechsel(db):
    db.query(Unternehmen).first().kontenrahmen = "SKR03"
    db.commit()
    k = _kasse(db)
    assert k.datev_kontonummer == "1010"
    assert finanzkonten_umstellen(db, "SKR03", "SKR04") == 1
    assert db.get(Konto, k.id).datev_kontonummer == "1610"


def test_kontoart_unbekannt_abgelehnt():
    with pytest.raises(ValueError):
        KontoCreate(name="X", anbieter="Y", kontoart="tresor")


# --- DATEV ------------------------------------------------------------------------------------

def test_datev_zahlungsart_kasse(db):
    k = _kasse(db)
    unt = db.query(Unternehmen).first()
    j = SimpleNamespace(zahlungsart="Kasse", konto_id=k.id, rechnung_id=None)
    assert _gegenkonto(j, unt, db) == "1610"
    k_db = db.get(Konto, k.id)
    k_db.datev_kontonummer = "1615"
    db.commit()
    assert _gegenkonto(j, unt, db) == "1615"
    # ohne Konto: Standard-Nebenkasse
    assert _gegenkonto(SimpleNamespace(zahlungsart="Kasse", konto_id=None, rechnung_id=None), unt, db) == "1610"


# --- Token und Verbindungstest ---------------------------------------------------------------

def _aktivieren(db, token="geheim"):
    u = db.query(Unternehmen).first()
    u.hellocash_aktiv = True
    geheimnisse.passwort_setzen(u, "hellocash_token", token)
    db.commit()
    return u


def test_token_nur_als_marker(db):
    u = _aktivieren(db)
    assert u.hellocash_token != "geheim"
    assert u.hellocash_token_gesetzt
    assert hc_api.hellocash_token(db) == "geheim"


def test_test_ohne_aktivierung_oder_token(db):
    with pytest.raises(HTTPException) as e:
        hc_api.verbindung_testen(db=db)
    assert e.value.status_code == 409
    db.query(Unternehmen).first().hellocash_aktiv = True
    db.commit()
    with pytest.raises(HTTPException) as e:
        hc_api.verbindung_testen(db=db)
    assert e.value.status_code == 409


def test_verbindungstest_liefert_zahlungsarten(db, monkeypatch):
    _aktivieren(db)
    aufrufe = []

    def fake(token, pfad, parameter=None, **_):
        aufrufe.append((token, pfad))
        if pfad == "/payment-methods":
            assert parameter["status"] == "active"
            # helloCash lieferte trotzdem abgeschaltete mit → selbst herausfiltern
            return {"data": [{"id": 1, "name": "Bar", "type": "cash", "status": "active"},
                             {"id": 2, "name": "SumUp", "type": "card", "status": "active"},
                             {"id": 3, "name": "Kreditkarte", "type": "credit_card", "status": "inactive"}],
                    "pagination": {"total": 3, "limit": 250, "offset": 0, "has_more": False}}
        assert pfad == "/cashbook/saldo" and parameter == {"mode": "default"}  # sonst 422 bei Demo-Kassen
        return {"data": {"saldo": 312.4, "currency": "EUR", "mode": "default"}}

    monkeypatch.setattr(hellocash, "_anfrage", fake)
    erg = hc_api.verbindung_testen(db=db)
    assert [(z.id, z.name) for z in erg.zahlungsarten] == [("1", "Bar"), ("2", "SumUp")]
    assert erg.kassensaldo == "312.40"
    assert all(t == "geheim" for t, _ in aufrufe)


def test_verbindungsfehler_wird_502(db, monkeypatch):
    _aktivieren(db)

    def fehler(*a, **k):
        raise hellocash.HelloCashFehler("helloCash hat den Zugang abgelehnt.")

    monkeypatch.setattr(hellocash, "_anfrage", fehler)
    with pytest.raises(HTTPException) as e:
        hc_api.verbindung_testen(db=db)
    assert e.value.status_code == 502
    assert "abgelehnt" in e.value.detail


def test_alle_seiten(monkeypatch):
    """v2: offset = Anzahl übersprungener Einträge (Vielfaches von limit), Ende über has_more."""
    offsets = []

    def fake(t, p, par=None, **_):
        assert p == "/customers" and par["limit"] == 250 and par["offset"] % 250 == 0
        offsets.append(par["offset"])
        anzahl = 250 if par["offset"] < 500 else 1
        return {"data": [{"id": par["offset"] + i} for i in range(anzahl)],
                "pagination": {"total": 501, "limit": 250, "offset": par["offset"], "has_more": par["offset"] < 500}}

    monkeypatch.setattr(hellocash, "_anfrage", fake)
    assert len(hellocash.kunden("t")) == 501
    assert offsets == [0, 250, 500]


def test_artikel_mit_einzelabfrage(monkeypatch):
    def fake(t, p, par=None, **_):
        if p == "/articles":
            return {"data": [{"id": 5, "name": "Kette"}], "pagination": {"has_more": False}}
        assert p == "/articles/5"
        return {"data": {"id": 5, "name": "Kette", "stocks": 3, "category": {"id": 1, "name": "Teile"}}}

    monkeypatch.setattr(hellocash, "_anfrage", fake)
    assert hellocash.artikel("t") == [{"id": 5, "name": "Kette", "stocks": 3, "category": {"id": 1, "name": "Teile"}}]


class _Antwort:
    def __init__(self, inhalt: bytes):
        self.inhalt = inhalt

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.inhalt


def _http_fehler(code, headers=None, body=b"{}"):
    import io
    import urllib.error
    from email.message import Message
    m = Message()
    for k, v in (headers or {}).items():
        m[k] = v
    return urllib.error.HTTPError("https://myhellocash.com/api/v2/x", code, "x", m, io.BytesIO(body))


def test_anfrage_v2_adresse_und_wiederholung_bei_429(monkeypatch):
    import urllib.request
    from utils.hellocash_drossel import Drossel
    urls, pausen = [], []
    antworten = [_http_fehler(429, {"Retry-After": "2"}), _Antwort(b'{"data": []}')]

    def urlopen(req, timeout=None):
        urls.append((req.full_url, req.get_header("Authorization")))
        a = antworten.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    uhr = [100.0]

    def schlafen(s):
        pausen.append(s)
        uhr[0] += s

    monkeypatch.setattr(hellocash, "_DROSSEL", Drossel(lambda: uhr[0]))
    monkeypatch.setattr(hellocash, "_schlafen", schlafen)
    assert hellocash._anfrage("tok", "/customers", {"limit": 250, "offset": 0}) == {"data": []}
    assert urls[0] == ("https://myhellocash.com/api/v2/customers?limit=250&offset=0", "Bearer tok")
    assert len(urls) == 2 and pausen == [2]


def test_verbindungsfehler_get_wird_wiederholt_post_nicht(monkeypatch):
    import socket
    import urllib.error
    import urllib.request
    monkeypatch.setattr(hellocash, "_schlafen", lambda s: None)
    aufrufe = []
    antworten = [ConnectionResetError(104, "reset"), _Antwort(b'{"data": []}')]

    def urlopen(req, timeout=None):
        aufrufe.append(req.get_method())
        a = antworten.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert hellocash._anfrage("tok", "/articles") == {"data": []}
    assert aufrufe == ["GET"] * 2

    # höchstens eine Wiederholung (eine hängende Abfrage kostet je Versuch 20 s)
    aufrufe.clear()
    antworten[:] = [urllib.error.URLError(socket.timeout("timed out"))] * 2
    with pytest.raises(hellocash.HelloCashFehler) as e:
        hellocash._anfrage("tok", "/articles/5")
    assert aufrufe == ["GET"] * 2 and "nicht rechtzeitig (GET /articles/5)" in str(e.value)

    aufrufe.clear()
    antworten[:] = [urllib.error.URLError(socket.timeout("timed out"))]
    with pytest.raises(hellocash.HelloCashFehler) as e:
        hellocash._anfrage("tok", "/articles", methode="POST", daten={"name": "x"})
    assert aufrufe == ["POST"] and "nicht rechtzeitig (POST /articles)" in str(e.value)

    antworten[:] = [urllib.error.URLError(socket.gaierror(-2, "Name or service not known"))]
    with pytest.raises(hellocash.HelloCashFehler) as e:
        hellocash._anfrage("tok", "/articles", methode="POST", daten={})
    assert "Internetverbindung" in str(e.value)


def test_token_mit_fremden_zeichen_verstaendlicher_fehler(monkeypatch):
    import urllib.request
    gesendet = []

    def urlopen(req, timeout=None):
        gesendet.append(req.get_header("Authorization"))
        return _Antwort(b'{"data": []}')

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    for falsch in ("abc→def", "abc def", "Kasse ä", ""):
        with pytest.raises(hellocash.HelloCashFehler) as e:
            hellocash._anfrage(falsch, "/customers")
        assert "Token" in str(e.value)
    assert gesendet == []
    # Rand-Leerzeichen und vorangestelltes „Bearer“ werden toleriert
    hellocash._anfrage("  Bearer eyJ.abc-_  \n", "/customers")
    assert gesendet == ["Bearer eyJ.abc-_"]


def test_anfrage_fehlertexte(monkeypatch):
    import urllib.request
    for code, fcode, teil in [(401, "", "Token abgelehnt"), (403, "", "Berechtigungen"),
                              (422, "offset_must_be_multiple_of_limit", "Fehler 422 (offset_must_be_multiple_of_limit)"),
                              (422, "demo_mode_not_supported", "Demo-Modus")]:
        fehler = _http_fehler(code, body=b'{"error": {"code": "%s", "message": "x"}}' % fcode.encode())

        def urlopen(req, timeout=None, f=fehler):
            raise f

        monkeypatch.setattr(urllib.request, "urlopen", urlopen)
        with pytest.raises(hellocash.HelloCashFehler) as e:
            hellocash._anfrage("tok", "/customers")
        assert teil in str(e.value)


def test_zuordnung_validiert():
    from api.schemas import UnternehmenUpdate
    assert UnternehmenUpdate(hellocash_zuordnung='{"Bar": 3}').hellocash_zuordnung == '{"Bar": 3}'
    assert UnternehmenUpdate(hellocash_zuordnung="").hellocash_zuordnung is None
    for falsch in ('[1]', '{"Bar": "drei"}', "kein json"):
        with pytest.raises(ValueError):
            UnternehmenUpdate(hellocash_zuordnung=falsch)


# --- Migration --------------------------------------------------------------------------------

def test_migration_219(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "alt.db"
    eng = create_engine(f"sqlite:///{db_path}")
    monkeypatch.setattr(main, "engine", eng)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    with eng.connect() as con:
        con.execute(text("CREATE TABLE unternehmen (id INTEGER PRIMARY KEY, firmenname TEXT)"))
        con.execute(text("PRAGMA user_version = 218"))
        con.commit()
    main._run_migrations()
    main._run_migrations()
    with eng.connect() as con:
        spalten = {r[1] for r in con.execute(text("PRAGMA table_info(unternehmen)"))}
        assert {"hellocash_aktiv", "hellocash_token", "hellocash_zuordnung"} <= spalten
        assert con.execute(text("PRAGMA user_version")).scalar() == main.SCHEMA_VERSION
