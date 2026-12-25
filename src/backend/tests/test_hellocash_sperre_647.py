"""Issue #647: Artikel- und Kundenabgleich laufen nie parallel (doppelt gebuchte Bons/doppelte Datensätze)."""
import threading
import time

from api import hellocash as hc_api


def test_artikelabgleich_wartet_auf_laufenden(monkeypatch):
    aktiv, max_aktiv = [0], [0]

    def langsam(details, db):
        aktiv[0] += 1
        max_aktiv[0] = max(max_aktiv[0], aktiv[0])
        time.sleep(0.05)
        aktiv[0] -= 1
        return "ok"

    class FakeDb:
        def expire_all(self):
            pass

    monkeypatch.setattr(hc_api, "_artikel_abgleich", langsam)
    t = [threading.Thread(target=hc_api.artikel_abgleich, kwargs={"details": False, "db": FakeDb()}) for _ in range(3)]
    for x in t:
        x.start()
    for x in t:
        x.join()
    assert max_aktiv[0] == 1


def test_kundenabgleich_wartet_auf_laufenden(monkeypatch):
    aktiv, max_aktiv = [0], [0]

    def langsam(zusatzfelder, db):
        aktiv[0] += 1
        max_aktiv[0] = max(max_aktiv[0], aktiv[0])
        time.sleep(0.05)
        aktiv[0] -= 1

    class FakeDb:
        def expire_all(self):
            pass

    monkeypatch.setattr(hc_api, "_kunden_abgleich", langsam)
    t = [threading.Thread(target=hc_api.kunden_abgleich, kwargs={"zusatzfelder": False, "db": FakeDb()}) for _ in range(3)]
    for x in t:
        x.start()
    for x in t:
        x.join()
    assert max_aktiv[0] == 1
