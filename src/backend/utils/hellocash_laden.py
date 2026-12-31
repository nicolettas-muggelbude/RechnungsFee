"""
Issue #647: Stammdaten für die Übernahme aus helloCash im Hintergrund laden.

Bestand, Kategorie, Kommentar und Zusatzfelder liefert helloCash nur je Einzelabfrage. Bei tausend
Artikeln und tausend Kunden dauert das unter dem Minutenlimit (`hellocash_drossel.py`) Minuten, zu
lange für eine einzelne Anfrage aus der Oberfläche. Der Lauf arbeitet deshalb in einem eigenen Thread,
die Oberfläche fragt den Stand ab. Vorschau und Übernahme verwenden dieselben geladenen Daten.

Bereits geholte Einzelabfragen bleiben HALTBAR_SEKUNDEN im Arbeitsspeicher: Nach Abbruch, Fehler oder
geänderter Auswahl geht es dort weiter, statt von vorn zu beginnen.
"""
from __future__ import annotations

import logging
import threading
import time

from utils import hellocash

HALTBAR_SEKUNDEN = 4 * 60 * 60   # tausend Artikel + tausend Kunden brauchen allein rund 40 Minuten
VERSUCHE = 4             # je Einzelabfrage: ein Aussetzer von helloCash soll den langen Lauf nicht beenden
PAUSE_SEKUNDEN = 20
PFADE = {"artikel": "/articles", "dienstleistungen": "/services", "kunden": "/customers"}

_uhr = time.monotonic
_SPERRE = threading.Lock()
_DETAILS: dict[tuple[str, str], tuple[float, dict]] = {}   # (pfad, id) → (geholt um, Detail)
_details_token: str | None = None
_lauf: "Ladelauf | None" = None


class Abgebrochen(Exception):
    pass


class Ladelauf:
    def __init__(self, token: str, bereiche: list[str], verknuepft: dict[str, set[str]]):
        self.token = token
        self.bereiche = bereiche
        self.verknuepft = verknuepft
        self.bereich: str | None = None
        self.geholt = 0
        self.gesamt = 0
        self.fehler: str | None = None
        self.daten: dict[str, list[dict]] = {}
        self.fertig_um: float | None = None
        self.laeuft = True
        self.abbruch = threading.Event()
        self._zaehler = threading.Lock()

    def stand(self) -> dict:
        return {"laeuft": self.laeuft, "fertig": self.fertig_um is not None, "bereich": self.bereich,
                "bereiche": self.bereiche, "geholt": self.geholt, "gesamt": self.gesamt, "fehler": self.fehler,
                "rest_minuten": -(-(self.gesamt - self.geholt) // hellocash.massenabrufe_pro_minute())}

    def _abfragen(self, pfad: str, eintrag_id) -> dict:
        for versuch in range(1, VERSUCHE + 1):
            if self.abbruch.is_set():
                raise Abgebrochen
            try:
                return hellocash.einzeln(self.token, pfad, eintrag_id)
            except hellocash.HelloCashFehler as e:
                if versuch == VERSUCHE:
                    raise
                logging.getLogger(__name__).warning("helloCash laden, Versuch %s: %s", versuch, e)
                hellocash._schlafen(PAUSE_SEKUNDEN)
        raise AssertionError  # pragma: no cover

    def _detail(self, pfad: str, eintrag: dict) -> dict:
        if self.abbruch.is_set():
            raise Abgebrochen
        schluessel = (pfad, str(eintrag["id"]))
        gemerkt = _DETAILS.get(schluessel)
        if gemerkt is None or _uhr() - gemerkt[0] > HALTBAR_SEKUNDEN:
            gemerkt = (_uhr(), self._abfragen(pfad, eintrag["id"]))
            if not self.abbruch.is_set():
                _DETAILS[schluessel] = gemerkt
        with self._zaehler:
            self.geholt += 1
        return {**eintrag, **gemerkt[1]}

    def _laden(self) -> None:
        from concurrent.futures import ThreadPoolExecutor

        listen: dict[str, list[dict]] = {}
        einzeln: dict[str, set[str]] = {}
        for b in self.bereiche:
            if self.abbruch.is_set():
                raise Abgebrochen
            self.bereich = b
            listen[b] = hellocash.liste(self.token, PFADE[b])
            if b == "kunden" and not (listen[b] and hellocash.hat_kundenfelder(self.token)):
                einzeln[b] = set()   # ohne eigene Kundenfelder steht alles schon in der Liste
            else:
                # schon Verknüpftes ändert die Übernahme nicht, dafür braucht es keine Einzelabfrage
                einzeln[b] = {str(e["id"]) for e in listen[b] if e.get("id") is not None} - self.verknuepft.get(b, set())
        self.gesamt = sum(len(ids) for ids in einzeln.values())
        for b in self.bereiche:
            self.bereich = b

            def holen(e: dict, bereich: str = b) -> dict:
                return self._detail(PFADE[bereich], e) if str(e.get("id")) in einzeln[bereich] else e

            with ThreadPoolExecutor(max_workers=5) as pool:
                self.daten[b] = list(pool.map(holen, listen[b]))

    def ausfuehren(self) -> None:
        try:
            self._laden()
            self.fertig_um = _uhr()
        except Abgebrochen:
            pass
        except hellocash.HelloCashFehler as e:
            self.fehler = str(e)
        except Exception:
            logging.getLogger(__name__).exception("helloCash-Stammdaten laden fehlgeschlagen")
            self.fehler = "Beim Laden aus helloCash ist ein unerwarteter Fehler aufgetreten (Details im Protokoll)."
        finally:
            self.laeuft = False


def starten(token: str, bereiche: list[str], verknuepft: dict[str, set[str]]) -> dict:
    """Neuen Lauf starten; ein noch laufender wird beendet, sein Zwischenstand weiterverwendet."""
    global _lauf, _details_token
    with _SPERRE:
        if _lauf is not None:
            _lauf.abbruch.set()
        if _details_token != token:   # anderer helloCash-Zugang: IDs bedeuten etwas anderes
            _DETAILS.clear()
            _details_token = token
        _lauf = Ladelauf(token, bereiche, verknuepft)
        threading.Thread(target=_lauf.ausfuehren, name="hellocash-laden", daemon=True).start()
        return _lauf.stand()


def stand() -> dict | None:
    lauf = _lauf
    return lauf.stand() if lauf and not lauf.abbruch.is_set() else None


def laeuft() -> bool:
    lauf = _lauf
    return lauf is not None and lauf.laeuft and not lauf.abbruch.is_set()


def abbrechen() -> None:
    lauf = _lauf
    if lauf is not None:
        lauf.abbruch.set()


def geladen(token: str, bereiche: list[str]) -> dict[str, list[dict]] | None:
    """Fertig geladene Daten zu genau diesem Zugang, None wenn (noch) nicht vorhanden oder zu alt."""
    lauf = _lauf
    if (lauf is None or lauf.fertig_um is None or lauf.token != token or set(bereiche) - set(lauf.daten)
            or _uhr() - lauf.fertig_um > HALTBAR_SEKUNDEN):
        return None
    return {b: lauf.daten[b] for b in bereiche}


def verwerfen() -> None:
    """Nach der Übernahme: Zwischenspeicher leeren, der nächste Lauf holt frische Daten."""
    global _lauf
    with _SPERRE:
        if _lauf is not None:
            _lauf.abbruch.set()
        _lauf = None
        _DETAILS.clear()
