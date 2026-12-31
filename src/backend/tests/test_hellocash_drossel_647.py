"""Issue #647: helloCash-Abfragen bleiben unter dem Minutenlimit; Stammdaten werden im Hintergrund
geladen, Vorschau und Übernahme holen nichts doppelt, nach einem Fehler geht es weiter."""
import io
import json
import threading
import urllib.error
import urllib.request
from email.message import Message

import pytest

from utils import hellocash, hellocash_laden
from utils.hellocash_drossel import Drossel


class Uhr:
    """Uhr, die nur durch Schlafen weiterläuft."""
    def __init__(self):
        self.t = 1000.0
        self.sperre = threading.Lock()

    def __call__(self):
        return self.t

    def schlafen(self, s):
        with self.sperre:
            self.t += s


class Antwort:
    def __init__(self, daten, kopf):
        self.roh, self.headers = json.dumps(daten).encode(), kopf

    def read(self):
        return self.roh

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _kopf(**werte):
    m = Message()
    for k, v in werte.items():
        m[k.replace("_", "-")] = str(v)
    return m


class HelloCash:
    """Nachgebautes helloCash mit festem Minutenfenster wie bei Laravel."""
    def __init__(self, uhr, limit, artikel=0, kunden=0, nennt_limit=True):
        self.uhr, self.limit, self.nennt_limit = uhr, limit, nennt_limit
        self.listen = {"/articles": artikel, "/customers": kunden, "/services": 0, "/custom-fields": 1}
        self.fenster, self.zahl, self.gebremst, self.hoechste = None, 0, 0, 0
        self.abrufe: list[str] = []
        self.kaputt_ab: int | None = None
        self.aussetzer: set[int] = set()   # n-te Abfrage scheitert einmalig
        self.sperre = threading.Lock()

    def urlopen(self, req, timeout=None):
        with self.sperre:
            if self.fenster is None or self.uhr() - self.fenster >= 60:
                self.fenster, self.zahl = self.uhr(), 0
            self.zahl += 1
            self.hoechste = max(self.hoechste, self.zahl)
            if self.zahl > self.limit:
                self.gebremst += 1
                k = {"Retry_After": int(60 - (self.uhr() - self.fenster)) + 1}
                if self.nennt_limit:
                    k["X_RateLimit_Limit"] = self.limit
                raise urllib.error.HTTPError(req.full_url, 429, "x", _kopf(**k), io.BytesIO(b"{}"))
            kopf = _kopf(X_RateLimit_Limit=self.limit, X_RateLimit_Remaining=self.limit - self.zahl) \
                if self.nennt_limit else _kopf()
            pfad, _, frage = req.full_url.removeprefix(hellocash.BASIS_URL).partition("?")
            self.abrufe.append(pfad)
            if len(self.abrufe) in self.aussetzer or (self.kaputt_ab is not None and len(self.abrufe) > self.kaputt_ab):
                raise urllib.error.HTTPError(req.full_url, 500, "x", _kopf(), io.BytesIO(b"{}"))
        if pfad in self.listen:
            p = dict(x.split("=") for x in frage.split("&"))
            von, n = int(p["offset"]), int(p["limit"])
            ids = range(von + 1, min(von + n, self.listen[pfad]) + 1)
            return Antwort({"data": [{"id": i, "name": f"E{i}", "last_name": f"K{i}"} for i in ids],
                            "pagination": {"has_more": von + n < self.listen[pfad]}}, kopf)
        i = int(pfad.rsplit("/", 1)[1])
        return Antwort({"data": {"id": i, "stocks": "3", "custom_fields": {}}}, kopf)


@pytest.fixture
def umgebung(monkeypatch):
    uhr = Uhr()
    monkeypatch.setattr(hellocash, "_schlafen", uhr.schlafen)
    monkeypatch.setattr(hellocash, "_DROSSEL", Drossel(uhr))
    monkeypatch.setattr(hellocash_laden, "_uhr", uhr)
    hellocash_laden.verwerfen()

    def bauen(**kw):
        hc = HelloCash(uhr, **kw)
        monkeypatch.setattr(urllib.request, "urlopen", hc.urlopen)
        return hc

    yield uhr, bauen
    hellocash_laden.verwerfen()


def _laden(bereiche, verknuepft=None):
    hellocash_laden.starten("tok", bereiche, verknuepft or {})
    for t in threading.enumerate():
        if t.name == "hellocash-laden":
            t.join(60)
    return hellocash_laden.stand()


@pytest.mark.parametrize("limit", [60, 120, 1200])
def test_grosser_bestand_ohne_ueberschreitung(umgebung, limit):
    uhr, bauen = umgebung
    hc = bauen(limit=limit, artikel=1100, kunden=1100)
    s = _laden(["artikel", "kunden"])
    assert s["fertig"] and s["fehler"] is None and (s["geholt"], s["gesamt"]) == (2200, 2200)
    assert hc.gebremst == 0
    assert hc.hoechste <= 54   # nie mehr, auch wenn helloCash ein höheres Limit meldet
    assert (uhr() - 1000) / 60 < 50
    daten = hellocash_laden.geladen("tok", ["artikel", "kunden"])
    assert [a["id"] for a in daten["artikel"]] == list(range(1, 1101)) and daten["artikel"][7]["stocks"] == "3"
    assert len(daten["kunden"]) == 1100


def test_kleines_ungenanntes_limit_bricht_nicht_ab(umgebung):
    uhr, bauen = umgebung
    hc = bauen(limit=30, artikel=300, nennt_limit=False)
    s = _laden(["artikel"])
    assert s["fertig"] and s["fehler"] is None
    assert 0 < hc.gebremst <= 10   # höchstens die gerade gleichzeitig laufenden, danach langsamer


def test_nach_fehler_geht_es_weiter_und_nichts_doppelt(umgebung):
    uhr, bauen = umgebung
    hc = bauen(limit=1200, artikel=200)
    hc.kaputt_ab = 100
    s = _laden(["artikel"])
    assert not s["fertig"] and "500" in s["fehler"]
    assert hellocash_laden.geladen("tok", ["artikel"]) is None
    hc.kaputt_ab = None
    vorher = len(hc.abrufe)
    assert _laden(["artikel"])["fertig"]
    assert len(hc.abrufe) - vorher <= 1 + 200 - 90   # Liste + nur noch Fehlendes


def test_einzelne_aussetzer_brechen_nicht_ab(umgebung):
    uhr, bauen = umgebung
    hc = bauen(limit=60, artikel=100)
    hc.aussetzer = {5, 40, 41, 80}
    s = _laden(["artikel"])
    assert s["fertig"] and s["fehler"] is None and s["geholt"] == 100


def test_uebernahme_grosser_bestand(umgebung):
    """1.200 Artikel und 1.200 Kunden: Vorschau und Übernahme vollständig und zügig."""
    import time
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from database.models import Artikel, Base, Kunde, Unternehmen, UstSatz
    from utils.hellocash_uebernahme import uebernehmen

    uhr, bauen = umgebung
    bauen(limit=60, artikel=1200, kunden=1200)
    assert _laden(["artikel", "kunden"])["fertig"]
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    db = sessionmaker(eng)()
    db.add_all([Unternehmen(firmenname="T", strasse="S", hausnummer="1", plz="1", ort="O"),
                UstSatz(satz=19, bezeichnung="19", ist_aktiv=True)])
    db.commit()
    for speichern in (False, True):
        daten = hellocash_laden.geladen("tok", ["artikel", "kunden"])
        beginn = time.monotonic()
        erg = uebernehmen(db, artikel=daten["artikel"], dienstleistungen=None, kunden=daten["kunden"], bestaende=False)
        dauer = time.monotonic() - beginn
        print("Dauer", round(dauer, 1))
        assert dauer < 120
        assert {z["aktion"] for z in erg["artikel"] + erg["kunden"]} == {"neu"}
        db.commit() if speichern else db.rollback()
        assert db.query(Artikel).count() == db.query(Kunde).count() == (1200 if speichern else 0)


def test_verknuepfte_artikel_ohne_einzelabfrage(umgebung):
    uhr, bauen = umgebung
    hc = bauen(limit=1200, artikel=10)
    s = _laden(["artikel"], {"artikel": {str(i) for i in range(1, 9)}})
    assert s["gesamt"] == 2 and sorted(p for p in hc.abrufe if p != "/articles") == ["/articles/10", "/articles/9"]


def test_geladen_nur_passend_und_aktuell(umgebung):
    uhr, bauen = umgebung
    bauen(limit=1200, artikel=3)
    _laden(["artikel"])
    assert hellocash_laden.geladen("tok", ["artikel"])
    assert hellocash_laden.geladen("anderes", ["artikel"]) is None
    assert hellocash_laden.geladen("tok", ["artikel", "kunden"]) is None
    uhr.schlafen(hellocash_laden.HALTBAR_SEKUNDEN + 1)
    assert hellocash_laden.geladen("tok", ["artikel"]) is None


def test_zu_lange_pause_wird_gemeldet(umgebung, monkeypatch):
    def urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 429, "x", _kopf(Retry_After=3600), io.BytesIO(b"{}"))

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    with pytest.raises(hellocash.HelloCashFehler, match="bremst"):
        hellocash._anfrage("tok", "/articles")


def test_andere_verbraucher_restmenge_knapp(umgebung):
    uhr, _ = umgebung
    d = Drossel(uhr)
    d.antwort(_kopf(X_RateLimit_Limit=100, X_RateLimit_Remaining=3))
    vorher = uhr()
    d.warten(uhr.schlafen)
    assert uhr() - vorher == 15


def test_abfrage_von_hand_hat_vorrang(umgebung):
    uhr, _ = umgebung
    d = Drossel(uhr)
    for _i in range(48):
        d.warten(uhr.schlafen, nachrangig=True)
    vorher = uhr()
    d.warten(uhr.schlafen)
    assert uhr() == vorher
    d.warten(uhr.schlafen, nachrangig=True)
    assert uhr() - vorher == 60


def test_abbrechen_beendet_und_stand_leer(umgebung):
    uhr, bauen = umgebung
    bauen(limit=60, artikel=50)
    hellocash_laden.starten("tok", ["artikel"], {})
    hellocash_laden.abbrechen()
    assert hellocash_laden.stand() is None and not hellocash_laden.laeuft()


def test_endpunkte_laden_vorschau_uebernahme(umgebung):
    from fastapi import HTTPException
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from api import hellocash as api
    from database.models import Artikel, Base, Unternehmen, UstSatz

    uhr, bauen = umgebung
    hc = bauen(limit=1200, artikel=3)
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    db = sessionmaker(eng)()
    db.add_all([Unternehmen(firmenname="T", strasse="S", hausnummer="1", plz="1", ort="O", hellocash_aktiv=True),
                UstSatz(satz=19, bezeichnung="19", ist_aktiv=True)])
    db.commit()
    mp = pytest.MonkeyPatch()
    mp.setattr(api, "hellocash_token", lambda db: "tok")
    try:
        data = api.HelloCashUebernahmeAnfrage(dienstleistungen=False, kunden=False)
        with pytest.raises(HTTPException) as e:
            api.stammdaten_uebernehmen(data, vorschau=True, db=db)
        assert e.value.status_code == 409
        api.stammdaten_laden(data, db=db)
        for t in threading.enumerate():
            if t.name == "hellocash-laden":
                t.join(10)
        n = len(hc.abrufe)
        assert len(api.stammdaten_uebernehmen(data, vorschau=True, db=db).artikel) == 3
        assert db.query(Artikel).count() == 0
        erg = api.stammdaten_uebernehmen(data, vorschau=False, db=db)
        assert [z.aktion for z in erg.artikel] == ["neu"] * 3 and db.query(Artikel).count() == 3
        assert len(hc.abrufe) == n   # Übernahme fragt helloCash nicht noch einmal
        assert hellocash_laden.stand() is None
    finally:
        mp.undo()
