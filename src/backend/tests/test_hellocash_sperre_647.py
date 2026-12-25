"""Issue #647: Artikel- und Kundenabgleich laufen nie parallel (doppelt gebuchte Bons/doppelte Datensätze).
Wer wartet, bekommt das Ergebnis des laufenden Abgleichs statt eines zweiten Laufs. Die Etappe des
Hintergrund-Laufs wird vor der Sperre geholt, damit ein Abgleich von Hand nicht darauf wartet."""
import threading
import time

import pytest

from api import hellocash as hc_api
from utils import hellocash_artikelsync, hellocash_kundensync


class FakeDb:
    def expire_all(self):
        pass


@pytest.fixture(autouse=True)
def leeren(monkeypatch):
    hc_api._ARTIKEL_LETZTER.clear()
    hc_api._KUNDEN_LETZTER.clear()
    monkeypatch.setattr(hc_api, "_artikel_abgleich_token", lambda db: "tok")
    monkeypatch.setattr(hc_api, "hellocash_token", lambda db: "tok")
    monkeypatch.setattr(hellocash_artikelsync, "details_vorholen", lambda db, token: {})
    monkeypatch.setattr(hellocash_kundensync, "zusatzfelder_vorholen", lambda db, token: {})


def _gleichzeitig(monkeypatch, name, endpunkt, kw_liste, gruendlich):
    laeufe, aktiv, max_aktiv = [], [0], [0]

    def langsam(*args):
        aktiv[0] += 1
        max_aktiv[0] = max(max_aktiv[0], aktiv[0])
        laeufe.append(gruendlich(args))
        time.sleep(0.1)
        aktiv[0] -= 1
        return f"lauf{len(laeufe)}"

    monkeypatch.setattr(hc_api, name, langsam)
    ergebnisse = []
    t = []
    for kw in kw_liste:
        t.append(threading.Thread(target=lambda kw=kw: ergebnisse.append(endpunkt(db=FakeDb(), **kw))))
        t[-1].start()
        time.sleep(0.02)   # erster Aufruf hält die Sperre sicher zuerst
    for x in t:
        x.join()
    return laeufe, max_aktiv[0], ergebnisse


def _artikel(monkeypatch, kw_liste):
    # _artikel_abgleich(hintergrund, db, vorab)
    return _gleichzeitig(monkeypatch, "_artikel_abgleich", hc_api.artikel_abgleich, kw_liste, lambda a: a[0])


def test_gleichzeitige_artikelabgleiche_ergeben_einen_lauf(monkeypatch):
    laeufe, max_aktiv, erg = _artikel(monkeypatch, [{"hintergrund": True}, {"hintergrund": False}, {"hintergrund": True}])
    assert max_aktiv == 1 and laeufe == [True] and erg == ["lauf1"] * 3


def test_gruendlicherer_wartender_lauf_gleicht_selbst_ab(monkeypatch):
    laeufe, max_aktiv, _ = _artikel(monkeypatch, [{"hintergrund": False}, {"hintergrund": True}])
    assert max_aktiv == 1 and laeufe == [False, True]


def test_ohne_warten_immer_neuer_lauf(monkeypatch):
    laeufe = []
    monkeypatch.setattr(hc_api, "_artikel_abgleich", lambda h, db, vorab: laeufe.append((h, vorab)) or "x")
    hc_api.artikel_abgleich(hintergrund=True, db=FakeDb())
    hc_api.artikel_abgleich(hintergrund=False, db=FakeDb())
    assert laeufe == [(True, {}), (False, None)]   # nur der Hintergrund holt vorab eine Etappe


def test_hand_wartet_nicht_auf_vorabholen(monkeypatch):
    # Hintergrund holt 0,3 s lang seine Etappe (ohne Sperre) – der Abgleich von Hand läuft sofort
    monkeypatch.setattr(hellocash_artikelsync, "details_vorholen", lambda db, token: time.sleep(0.3) or {})
    zeiten = {}

    def lauf(h, db, vorab):
        zeiten.setdefault(h, time.monotonic())
        return h

    monkeypatch.setattr(hc_api, "_artikel_abgleich", lauf)
    start = time.monotonic()
    t = threading.Thread(target=lambda: hc_api.artikel_abgleich(hintergrund=True, db=FakeDb()))
    t.start()
    time.sleep(0.05)
    hc_api.artikel_abgleich(hintergrund=False, db=FakeDb())
    t.join()
    assert zeiten[False] - start < 0.2 < zeiten[True] - start


def test_gleichzeitige_kundenabgleiche_ergeben_einen_lauf(monkeypatch):
    # _kunden_abgleich(db, zf_vorab)
    laeufe, max_aktiv, _ = _gleichzeitig(monkeypatch, "_kunden_abgleich", hc_api.kunden_abgleich,
                                         [{"hintergrund": False}, {"hintergrund": False}], lambda a: a[1])
    assert max_aktiv == 1 and laeufe == [None]
