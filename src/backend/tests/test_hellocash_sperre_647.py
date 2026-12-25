"""Issue #647: Artikel- und Kundenabgleich laufen nie parallel (doppelt gebuchte Bons/doppelte Datensätze).
Wer wartet, bekommt das Ergebnis des laufenden Abgleichs statt eines zweiten Laufs."""
import threading
import time

import pytest

from api import hellocash as hc_api


class FakeDb:
    def expire_all(self):
        pass


@pytest.fixture(autouse=True)
def leeren():
    hc_api._ARTIKEL_LETZTER.clear()
    hc_api._KUNDEN_LETZTER.clear()


def _gleichzeitig(monkeypatch, name, endpunkt, kw_liste):
    laeufe, aktiv, max_aktiv = [], [0], [0]

    def langsam(gruendlich, db):
        aktiv[0] += 1
        max_aktiv[0] = max(max_aktiv[0], aktiv[0])
        laeufe.append(gruendlich)
        time.sleep(0.1)
        aktiv[0] -= 1
        return f"lauf{len(laeufe)}"

    monkeypatch.setattr(hc_api, name, langsam)
    ergebnisse = []
    t = []
    for i, kw in enumerate(kw_liste):
        t.append(threading.Thread(target=lambda kw=kw: ergebnisse.append(endpunkt(db=FakeDb(), **kw))))
        t[-1].start()
        time.sleep(0.02)   # erster Aufruf hält die Sperre sicher zuerst
    for x in t:
        x.join()
    return laeufe, max_aktiv[0], ergebnisse


def test_gleichzeitige_artikelabgleiche_ergeben_einen_lauf(monkeypatch):
    laeufe, max_aktiv, erg = _gleichzeitig(monkeypatch, "_artikel_abgleich", hc_api.artikel_abgleich,
                                           [{"details": True}, {"details": False}, {"details": True}])
    assert max_aktiv == 1 and laeufe == [True] and erg == ["lauf1"] * 3


def test_gruendlicherer_wartender_lauf_gleicht_selbst_ab(monkeypatch):
    laeufe, max_aktiv, _ = _gleichzeitig(monkeypatch, "_artikel_abgleich", hc_api.artikel_abgleich,
                                         [{"details": False}, {"details": True}])
    assert max_aktiv == 1 and laeufe == [False, True]


def test_ohne_warten_immer_neuer_lauf(monkeypatch):
    laeufe = []
    monkeypatch.setattr(hc_api, "_artikel_abgleich", lambda d, db: laeufe.append(d) or "x")
    hc_api.artikel_abgleich(details=True, db=FakeDb())
    hc_api.artikel_abgleich(details=False, db=FakeDb())
    assert laeufe == [True, False]


def test_gleichzeitige_kundenabgleiche_ergeben_einen_lauf(monkeypatch):
    laeufe, max_aktiv, _ = _gleichzeitig(monkeypatch, "_kunden_abgleich", hc_api.kunden_abgleich,
                                         [{"zusatzfelder": False}, {"zusatzfelder": False}])
    assert max_aktiv == 1 and laeufe == [False]
