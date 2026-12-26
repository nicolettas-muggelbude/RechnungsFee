"""
Migration 243: Zugriff auf die SumUp-API (https://api.sumup.com), nur lesend genutzt.

Ein SumUp-API-Schlüssel (me.sumup.com → Einstellungen → Für Entwickler → Toolkit → API-Schlüssel) hat
laut SumUp immer vollen Zugriff auf das Konto – Leserechte allein gibt es nur über eine registrierte
OAuth-App. RechnungsFee ruft ausschließlich GET-Endpunkte auf. Der Schlüssel liegt im Schlüsselbund.
"""
from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

BASIS_URL = "https://api.sumup.com"
TIMEOUT_SEKUNDEN = 20


class SumUpFehler(Exception):
    """Verständliche Fehlermeldung für die Oberfläche."""


def _anfrage(token: str, pfad: str, parameter: dict[str, Any] | None = None) -> Any:
    token = (token or "").strip()
    if not token:
        raise SumUpFehler("Für SumUp ist noch kein API-Schlüssel hinterlegt.")
    if any(z.isspace() for z in token) or not token.isascii():
        raise SumUpFehler("Der SumUp-Schlüssel enthält Leerzeichen oder Sonderzeichen. Bitte nur den Schlüssel eintragen.")
    url = BASIS_URL + pfad
    if parameter:
        url += "?" + urllib.parse.urlencode({k: v for k, v in parameter.items() if v is not None})
    req = urllib.request.Request(url, method="GET", headers={
        "Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": "RechnungsFee"})
    for versuch in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_SEKUNDEN) as antwort:
                roh = antwort.read().decode("utf-8")
                return json.loads(roh) if roh.strip() else None
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise SumUpFehler("SumUp hat den API-Schlüssel abgelehnt. Prüfe, ob er vollständig eingetragen und "
                                  "noch gültig ist.") from e
            if e.code == 403:
                raise SumUpFehler("SumUp verweigert den Zugriff auf diese Daten.") from e
            if e.code == 404:
                raise SumUpFehler(f"SumUp kennt die Abfrage nicht ({pfad}).") from e
            if e.code == 429 and versuch == 1:
                time.sleep(2)
                continue
            raise SumUpFehler(f"SumUp antwortet mit Fehler {e.code}. Bitte später noch einmal versuchen.") from e
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
            if versuch == 1:
                time.sleep(1)
                continue
            grund = getattr(e, "reason", e)
            if isinstance(grund, socket.gaierror):
                raise SumUpFehler("SumUp ist nicht erreichbar. Besteht eine Internetverbindung?") from e
            raise SumUpFehler(f"Verbindung zu SumUp abgebrochen ({grund}).") from e
        except json.JSONDecodeError as e:
            raise SumUpFehler("SumUp hat keine lesbare Antwort geliefert.") from e
    raise SumUpFehler("SumUp antwortet nicht.")


def haendlernummer(token: str) -> str:
    """Eigene Händlernummer (merchant_code): aus /v0.1/me, sonst aus den Mitgliedschaften."""
    try:
        ich = _anfrage(token, "/v0.1/me") or {}
        code = ((ich.get("merchant_profile") or {}).get("merchant_code")
                or ich.get("merchant_code"))
        if code:
            return str(code)
    except SumUpFehler as e:
        if "abgelehnt" in str(e):
            raise
    daten = _anfrage(token, "/v0.1/memberships") or {}
    eintraege = daten.get("items") if isinstance(daten, dict) else daten
    haendler = [m for m in eintraege or [] if isinstance(m, dict)
                and ((m.get("resource") or {}).get("type") == "merchant" or m.get("type") == "merchant")]
    if len(haendler) == 1:
        return str((haendler[0].get("resource") or {}).get("id") or haendler[0].get("resource_id"))
    if not haendler:
        raise SumUpFehler("SumUp hat keine Händlernummer geliefert.")
    raise SumUpFehler("Der Schlüssel gehört zu mehreren SumUp-Händlerkonten. Das unterstützt RechnungsFee noch nicht.")


def auszahlungen(token: str, haendler: str, von: str, bis: str) -> list[dict]:
    """Auszahlungen und Abzüge von–bis (ISO-Datum, einschließlich), älteste zuerst."""
    daten = _anfrage(token, f"/v1.0/merchants/{urllib.parse.quote(haendler)}/payouts",
                     {"start_date": von, "end_date": bis, "format": "json", "order": "asc", "limit": 9999})
    return [p for p in (daten or []) if isinstance(p, dict)] if isinstance(daten, list) else []
