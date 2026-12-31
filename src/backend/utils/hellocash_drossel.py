"""
Issue #647: Drosselung aller helloCash-Abfragen unterhalb des Minutenlimits.

helloCash erlaubt 60 Abfragen je Minute (nicht in der Doku genannt). Mehr stellt RechnungsFee nie, auch
wenn eine Antwort ein höheres Limit meldet; ein niedrigeres (X-RateLimit-Limit) wird übernommen. Genutzt
wird nur ein Teil (ANTEIL). Massenabrufe (nachrangig: Stammdaten laden, Etappen der Hintergrundabgleiche)
bekommen weniger (ANTEIL_NACHRANGIG), damit Abfragen von Hand nicht hinter ihnen warten. Gilt gemeinsam
für alle Abläufe und Threads.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Callable

FENSTER_SEKUNDEN = 60.0
LIMIT = 60
ANTEIL = 0.9
ANTEIL_NACHRANGIG = 0.8
MINDEST_LIMIT = 30        # bremst helloCash wegen anderer Abfragender, nicht dauerhaft langsamer werden
PAUSE_KNAPP = 15.0        # Restmenge fast aufgebraucht (andere fragen mit ab): kurz warten


def _zahl(kopf: Any, name: str) -> int | None:
    try:
        return int(kopf.get(name))
    except (AttributeError, TypeError, ValueError):
        return None


class Drossel:
    def __init__(self, uhr: Callable[[], float] = time.monotonic):
        self.uhr = uhr
        self._sperre = threading.Lock()
        self._zeiten: deque[float] = deque()
        self._limit = LIMIT
        self._deckel = LIMIT   # sinkt, wenn helloCash trotzdem bremst (429)
        self._pause_bis = 0.0

    def erlaubt(self, nachrangig: bool = False) -> int:
        """Abfragen je Minute, die RechnungsFee höchstens stellt."""
        return max(int(min(self._limit, self._deckel) * (ANTEIL_NACHRANGIG if nachrangig else ANTEIL)), 1)

    def _wartezeit(self, nachrangig: bool) -> float:
        """0 = Platz belegt, Abfrage darf raus; sonst Sekunden bis zum nächsten Versuch."""
        with self._sperre:
            jetzt = self.uhr()
            while self._zeiten and jetzt - self._zeiten[0] >= FENSTER_SEKUNDEN:
                self._zeiten.popleft()
            if jetzt < self._pause_bis:
                return self._pause_bis - jetzt
            erlaubt = self.erlaubt(nachrangig)
            if len(self._zeiten) >= erlaubt:
                # so viele älteste müssen herausfallen, bis wieder Platz ist
                return self._zeiten[len(self._zeiten) - erlaubt] + FENSTER_SEKUNDEN - jetzt
            self._zeiten.append(jetzt)
            return 0.0

    def warten(self, schlafen: Callable[[float], None], nachrangig: bool = False) -> None:
        while (sekunden := self._wartezeit(nachrangig)) > 0:
            schlafen(sekunden)

    def antwort(self, kopf: Any) -> None:
        """Limit und Restmenge aus einer erfolgreichen Antwort übernehmen."""
        limit, rest = _zahl(kopf, "X-RateLimit-Limit"), _zahl(kopf, "X-RateLimit-Remaining")
        with self._sperre:
            if limit and limit > 0:
                self._limit = limit
                if rest is not None and rest <= limit * (1 - ANTEIL) / 2:   # mehr als RechnungsFee allein verbraucht
                    self._pause_bis = max(self._pause_bis, self.uhr() + PAUSE_KNAPP)

    def gebremst(self, kopf: Any, sekunden: float) -> None:
        """429: alle Abfragen so lange anhalten, wie helloCash verlangt, danach langsamer."""
        limit = _zahl(kopf, "X-RateLimit-Limit")
        with self._sperre:
            if not limit or limit <= 0:
                limit = max(int(len(self._zeiten) * ANTEIL), MINDEST_LIMIT)
            self._deckel = min(self._deckel, limit)
            self._pause_bis = max(self._pause_bis, self.uhr() + sekunden)
