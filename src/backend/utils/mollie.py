"""
Migration 242: Zugriff auf die Mollie-API (https://api.mollie.com/v2), nur lesend.

Abrechnungen (Settlements) gibt es nur mit einem erweiterten Zugriffstoken (`access_…`) mit der
Berechtigung settlements.read – normale API-Schlüssel (`live_…`/`test_…`) reichen nicht. Das Token
liegt im Schlüsselbund (utils/geheimnisse.py, Feld mollie_token). Kein Entwicklervertrag nötig.
"""
from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

BASIS_URL = "https://api.mollie.com/v2"
TIMEOUT_SEKUNDEN = 20
SEITENGROESSE = 250


class MollieFehler(Exception):
    """Verständliche Fehlermeldung für die Oberfläche."""


def _token_pruefen(token: str) -> str:
    token = (token or "").strip()
    if not token:
        raise MollieFehler("Für Mollie ist noch kein Zugriffstoken hinterlegt.")
    if token.startswith(("live_", "test_")):
        raise MollieFehler(
            "Das ist ein API-Schlüssel für Zahlungen. Für die Abrechnungen braucht RechnungsFee ein "
            "erweitertes Zugriffstoken (beginnt mit „access_“, Mollie: Entwickler → API-Schlüssel) mit der "
            "Berechtigung Settlements API (lesen).")
    if any(z.isspace() for z in token) or not token.isascii():
        raise MollieFehler("Das Mollie-Token enthält Leerzeichen oder Sonderzeichen. Bitte nur das Token eintragen.")
    return token


def _anfrage(token: str, url: str) -> Any:
    token = _token_pruefen(token)
    if not url.startswith("http"):
        url = BASIS_URL + url
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": "RechnungsFee"})
    for versuch in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_SEKUNDEN) as antwort:
                roh = antwort.read().decode("utf-8")
                return json.loads(roh) if roh.strip() else None
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise MollieFehler("Mollie hat das Token abgelehnt. Prüfe, ob es vollständig eingetragen und noch gültig ist.") from e
            if e.code == 403:
                raise MollieFehler("Mollie verweigert den Zugriff. Das Token braucht die Berechtigung „Settlements API“ "
                                   "(lesen) und darf nicht auf ein einzelnes Profil beschränkt sein.") from e
            if e.code == 429 and versuch == 1:
                time.sleep(2)
                continue
            raise MollieFehler(f"Mollie antwortet mit Fehler {e.code}. Bitte später noch einmal versuchen.") from e
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
            if versuch == 1:
                time.sleep(1)
                continue
            grund = getattr(e, "reason", e)
            if isinstance(grund, socket.gaierror):
                raise MollieFehler("Mollie ist nicht erreichbar. Besteht eine Internetverbindung?") from e
            raise MollieFehler(f"Verbindung zu Mollie abgebrochen ({grund}).") from e
        except json.JSONDecodeError as e:
            raise MollieFehler("Mollie hat keine lesbare Antwort geliefert.") from e
    raise MollieFehler("Mollie antwortet nicht.")


def abrechnungen(token: str, bis_erstellt: str | None = None) -> list[dict]:
    """Abrechnungen, neueste zuerst. Blättert, bis `bis_erstellt` (ISO-Datum) unterschritten ist."""
    ergebnis: list[dict] = []
    url: str | None = f"/settlements?limit={SEITENGROESSE}"
    for _ in range(200):
        if not url:
            break
        antwort = _anfrage(token, url) or {}
        teil = (antwort.get("_embedded") or {}).get("settlements") or []
        ergebnis.extend(s for s in teil if isinstance(s, dict))
        if bis_erstellt and teil and str(teil[-1].get("createdAt") or "")[:10] < bis_erstellt:
            break
        url = ((antwort.get("_links") or {}).get("next") or {}).get("href")
    return ergebnis


def abrechnung(token: str, abrechnung_id: str) -> dict:
    daten = _anfrage(token, f"/settlements/{urllib.parse.quote(abrechnung_id)}")
    if not isinstance(daten, dict):
        raise MollieFehler("Mollie hat die Abrechnung nicht geliefert.")
    return daten
