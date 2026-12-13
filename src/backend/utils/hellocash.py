"""
Issue #647: Zugriff auf die helloCash-API (v1, https://api.hellocash.business/api/v1).

Nur lesend. Anmeldung per Bearer-Token (helloCash: Kasse → Einstellungen → Allgemein →
helloCash API), verfügbar in den Tarifen DEMO, PREMIUM und GASTRO. Doku: API-Blueprint
`hellocash.apib` (liegt nicht im Repo).

Bewusst ohne zusätzliche Abhängigkeit (urllib aus der Standardbibliothek).
"""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

BASIS_URL = "https://api.hellocash.business/api/v1"
TIMEOUT_SEKUNDEN = 20
SEITENGROESSE = 1000  # Maximum der API für /invoices und /cashBook


class HelloCashFehler(Exception):
    """Verständliche Fehlermeldung für die Oberfläche."""


def _anfrage(token: str, pfad: str, parameter: dict[str, Any] | None = None) -> Any:
    url = f"{BASIS_URL}{pfad}"
    if parameter:
        url += "?" + urllib.parse.urlencode({k: v for k, v in parameter.items() if v is not None})
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "RechnungsFee",
    })
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEKUNDEN) as antwort:
            return json.loads(antwort.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise HelloCashFehler(
                "helloCash hat den Zugang abgelehnt. Prüfe das Token (helloCash: Kasse → Einstellungen → "
                "Allgemein → helloCash API). Die Schnittstelle gibt es nur in den Tarifen Premium und Gastro."
            ) from e
        if e.code == 404:
            raise HelloCashFehler(f"helloCash kennt die Abfrage nicht ({pfad}).") from e
        raise HelloCashFehler(f"helloCash antwortet mit Fehler {e.code}. Bitte später noch einmal versuchen.") from e
    except (urllib.error.URLError, socket.timeout, TimeoutError) as e:
        raise HelloCashFehler("helloCash ist nicht erreichbar. Besteht eine Internetverbindung?") from e
    except json.JSONDecodeError as e:
        raise HelloCashFehler("helloCash hat keine lesbare Antwort geliefert.") from e


def zahlungsarten(token: str) -> list[dict[str, str]]:
    """Zahlungsarten der Kasse: [{"id": …, "name": …}]."""
    daten = _anfrage(token, "/paymentMethods")
    eintraege = daten.get("paymentMethods", daten) if isinstance(daten, dict) else daten
    return [{"id": str(z.get("paymentMethod_id", "")), "name": str(z.get("paymentMethod_name", ""))}
            for z in (eintraege or []) if isinstance(z, dict)]


def kassensaldo(token: str) -> str | None:
    """Aktueller Saldo des helloCash-Kassenbuchs."""
    daten = _anfrage(token, "/cashBook/saldo")
    return daten.get("cashBook_saldo") if isinstance(daten, dict) else None


def _alle_seiten(token: str, pfad: str, schluessel: str, parameter: dict[str, Any]) -> list[dict]:
    """Holt alle Seiten (limit 1000, offset = Seitennummer ab 1)."""
    ergebnis: list[dict] = []
    seite = 1
    while True:
        daten = _anfrage(token, pfad, {**parameter, "limit": SEITENGROESSE, "offset": seite})
        teil = daten.get(schluessel, []) if isinstance(daten, dict) else []
        ergebnis.extend(teil)
        if len(teil) < SEITENGROESSE:
            return ergebnis
        seite += 1
        if seite > 100:  # Schutz gegen Endlosschleife (100.000 Einträge)
            return ergebnis


def artikel(token: str) -> list[dict]:
    return _alle_seiten(token, "/articles", "articles", {})


def artikel_kategorien(token: str) -> dict[str, str]:
    """Kategorien der Artikel: {category_id: name} (für die Warengruppe beim Übernehmen)."""
    daten = _anfrage(token, "/articles/categories")
    eintraege = daten.get("categories", []) if isinstance(daten, dict) else []
    return {str(k.get("article_category_id")): str(k.get("article_category_name") or "")
            for k in eintraege if isinstance(k, dict)}


def dienstleistungen(token: str) -> list[dict]:
    return _alle_seiten(token, "/services", "services", {})


def kunden(token: str) -> list[dict]:
    return _alle_seiten(token, "/users", "users", {})
