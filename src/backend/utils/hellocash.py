"""
Issue #647: Zugriff auf die helloCash-API v2 (https://myhellocash.com/api/v2).

v1 (api.hellocash.business/api/v1) ist seit v2 (Ende Oktober 2026) abgekündigt. Schreibend nur:
geparkte Belege nach der Übernahme verwerfen (parked_invoices:write), Kunden (customers:write),
Artikel/Dienstleistungen/Kategorien und Bestand beim Artikelabgleich (articles:write, services:write).
Anmeldung per Bearer-Token (JWT). Benötigte Berechtigungen (Scopes): payment_methods:read,
cashbook:read, articles:read, services:read, customers:read. Doku: OpenAPI-Spezifikation
`hellocash-v2-openapi.json` (liegt nicht im Repo, Quelle https://myhellocash.com/docs/api).

Listen liefern `{"data": [...], "pagination": {"total", "limit", "offset", "has_more"}}`,
Einzelabfragen `{"data": {...}}`, Fehler `{"error": {"code", "message"}}`.
Bestand, Kategorie und Kommentar stehen nur in der Einzelabfrage (GET /articles/{id}).

Bewusst ohne zusätzliche Abhängigkeit (urllib aus der Standardbibliothek).
"""
from __future__ import annotations

import json
import logging
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal
from typing import Any

from utils.hellocash_drossel import Drossel

BASIS_URL = "https://myhellocash.com/api/v2"
TIMEOUT_SEKUNDEN = 20
SEITENGROESSE = 250       # Maximum der API für alle Listen
MAX_WARTEN_SEKUNDEN = 90  # verlangt helloCash (429) eine längere Pause, wird abgebrochen
MAX_VERSUCHE = 6
LANGSAM_SEKUNDEN = 3      # langsamere Antworten landen im Protokoll (backend.log)

# Pause zwischen den Wiederholungen; im Test austauschbar
_schlafen = time.sleep

# gemeinsam für alle Abfragen: bleibt unter dem Minutenlimit von helloCash
_DROSSEL = Drossel()


class HelloCashFehler(Exception):
    """Verständliche Fehlermeldung für die Oberfläche."""


def _fehlercode(e: urllib.error.HTTPError) -> str:
    try:
        return str(json.loads(e.read().decode("utf-8")).get("error", {}).get("code") or "")
    except Exception:
        return ""


def _token_pruefen(token: str) -> str:
    """Token für die Kopfzeile: ohne Rand-Leerzeichen, nur ASCII ohne Leerraum (JWT).
    Sonst bricht urllib mit UnicodeEncodeError ab (z. B. mitkopierter Text aus helloCash)."""
    token = (token or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token or not token.isascii() or any(z.isspace() for z in token):
        raise HelloCashFehler(
            "Das helloCash-Token enthält Zeichen, die in keinem Token vorkommen (z. B. Leerzeichen, Umlaute "
            "oder Pfeile). Vermutlich wurde beim Kopieren Text mit eingefügt. Bitte unter Einstellungen nur "
            "das Token selbst neu eintragen."
        )
    return token


def _anfrage(token: str, pfad: str, parameter: dict[str, Any] | None = None, *,
             methode: str = "GET", daten: dict[str, Any] | None = None, nachrangig: bool = False) -> Any:
    token = _token_pruefen(token)
    url = f"{BASIS_URL}{pfad}"
    if parameter:
        url += "?" + urllib.parse.urlencode({k: v for k, v in parameter.items() if v is not None})
    kopf = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "RechnungsFee",
    }
    inhalt = None
    if daten is not None:
        inhalt = json.dumps(daten).encode("utf-8")
        kopf["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=inhalt, headers=kopf, method=methode)
    for versuch in range(1, MAX_VERSUCHE + 1):
        _DROSSEL.warten(_schlafen, nachrangig)
        try:
            beginn = time.monotonic()
            with urllib.request.urlopen(req, timeout=TIMEOUT_SEKUNDEN) as antwort:
                roh = antwort.read().decode("utf-8")
                _DROSSEL.antwort(getattr(antwort, "headers", None))
                dauer = time.monotonic() - beginn
                if dauer > LANGSAM_SEKUNDEN:
                    logging.getLogger(__name__).warning("helloCash langsam: %s %s %.1f s", methode, pfad, dauer)
                return json.loads(roh) if roh.strip() else None  # 204 ohne Inhalt
        except urllib.error.HTTPError as e:
            if e.code == 429:
                try:
                    warten = max(int(e.headers.get("Retry-After") or 1), 1)
                except ValueError:
                    warten = 1
                # hält alle Abfragen an, nicht nur diese; gewartet wird vor dem nächsten Versuch
                _DROSSEL.gebremst(e.headers, min(warten, MAX_WARTEN_SEKUNDEN))
                logging.getLogger(__name__).warning(
                    "helloCash bremst: %s %s, Pause %s s, danach höchstens %s Abfragen je Minute",
                    methode, pfad, warten, _DROSSEL.erlaubt())
                if versuch < MAX_VERSUCHE and warten <= MAX_WARTEN_SEKUNDEN:
                    continue
            if e.code == 401:
                raise HelloCashFehler(
                    "helloCash hat das Token abgelehnt. Prüfe, ob es vollständig eingetragen und noch gültig ist."
                ) from e
            if e.code == 403:
                raise HelloCashFehler(
                    "helloCash verweigert den Zugriff. Das Token braucht die Berechtigungen für Zahlungsarten, "
                    "Kassenbuch, Artikel, Dienstleistungen, Kunden, Rechnungen, Berichte und Mitarbeiter (jeweils "
                    "lesen), für geparkte Belege zusätzlich schreiben, zum Übertragen von Kunden „Kunden "
                    "schreiben“, für den Artikelabgleich „Artikel schreiben“ und „Dienstleistungen schreiben“, und die API muss für deinen helloCash-Tarif freigeschaltet sein."
                ) from e
            if e.code == 404:
                raise HelloCashFehler(f"helloCash kennt die Abfrage nicht ({pfad}).") from e
            if e.code == 429:
                raise HelloCashFehler("helloCash bremst gerade zu viele Abfragen. Bitte in einer Minute noch einmal versuchen.") from e
            code = _fehlercode(e)
            if code == "demo_mode_not_supported":
                raise HelloCashFehler(
                    "Die Kasse steht in helloCash im Demo-Modus. Diese Abfrage liefert helloCash nur für Kassen "
                    "im Echtbetrieb."
                ) from e
            raise HelloCashFehler(
                f"helloCash antwortet mit Fehler {e.code}{f' ({code})' if code else ''}. Bitte später noch einmal versuchen."
            ) from e
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
            # Einzelne Abfrage hängt oder Verbindung bricht ab (bei vielen Einzelabfragen im Abgleich
            # kommt das vor): lesende und PUT-Anfragen wiederholen, POST nicht (Anlegen und
            # Bestandsänderung würden sonst doppelt gebucht, wenn helloCash sie schon erhalten hat)
            # nur einmal: eine hängende Abfrage kostet je Versuch TIMEOUT_SEKUNDEN
            if methode in ("GET", "PUT") and versuch < 2:
                _schlafen(1)
                continue
            grund = getattr(e, "reason", e)
            if isinstance(grund, (socket.timeout, TimeoutError)) or isinstance(e, (socket.timeout, TimeoutError)):
                raise HelloCashFehler(
                    f"helloCash antwortet nicht rechtzeitig ({methode} {pfad}). Bitte später noch einmal versuchen."
                ) from e
            if isinstance(grund, socket.gaierror):
                raise HelloCashFehler("helloCash ist nicht erreichbar. Besteht eine Internetverbindung?") from e
            raise HelloCashFehler(f"Verbindung zu helloCash abgebrochen ({methode} {pfad}: {grund}).") from e
        except json.JSONDecodeError as e:
            raise HelloCashFehler("helloCash hat keine lesbare Antwort geliefert.") from e
    raise HelloCashFehler("helloCash antwortet nicht.")  # pragma: no cover


def _daten(antwort: Any) -> Any:
    return antwort.get("data") if isinstance(antwort, dict) else None


def _alle_seiten(token: str, pfad: str, parameter: dict[str, Any] | None = None) -> list[dict]:
    """Holt alle Seiten einer Liste (offset = Anzahl übersprungener Einträge, Vielfaches von limit)."""
    ergebnis: list[dict] = []
    offset = 0
    for _ in range(400):  # Schutz gegen Endlosschleife (100.000 Einträge)
        antwort = _anfrage(token, pfad, {**(parameter or {}), "limit": SEITENGROESSE, "offset": offset})
        teil = [e for e in (_daten(antwort) or []) if isinstance(e, dict)]
        ergebnis.extend(teil)
        seiten = antwort.get("pagination") if isinstance(antwort, dict) else None
        weiter = seiten.get("has_more") if isinstance(seiten, dict) else None
        if not teil or weiter is False or (weiter is None and len(teil) < SEITENGROESSE):
            break
        offset += SEITENGROESSE
    return ergebnis


def liste(token: str, pfad: str) -> list[dict]:
    """Alle Einträge einer Liste ohne Einzelabfragen."""
    return _alle_seiten(token, pfad)


def einzeln(token: str, pfad: str, eintrag_id: int | str) -> dict:
    """Einzelabfrage eines Eintrags für Massenabrufe (nachrangig), {} wenn helloCash nichts liefert."""
    detail = _daten(_anfrage(token, f"{pfad}/{eintrag_id}", nachrangig=True))
    return detail if isinstance(detail, dict) else {}


def _mit_details(token: str, pfad: str, liste: list[dict]) -> list[dict]:
    """Einzelabfrage je Eintrag (Bestand/Kategorie/Kommentar fehlen in der Liste), fünf gleichzeitig,
    Reihenfolge bleibt. Ein Fehler bricht wie bisher das Ganze ab."""
    from concurrent.futures import ThreadPoolExecutor

    def holen(eintrag: dict) -> dict:
        if eintrag.get("id") is None:
            return eintrag
        detail = _daten(_anfrage(token, f"{pfad}/{eintrag['id']}"))
        return {**eintrag, **detail} if isinstance(detail, dict) else eintrag

    with ThreadPoolExecutor(max_workers=5) as pool:
        return list(pool.map(holen, liste))


def zahlungsarten(token: str) -> list[dict[str, str]]:
    """Aktive Zahlungsarten der Kasse: [{"id": …, "name": …}]. status=active ausdrücklich, und
    zusätzlich selbst gefiltert: helloCash lieferte auch abgeschaltete (z. B. Kreditkarte)."""
    return [{"id": str(z.get("id", "")), "name": str(z.get("name", ""))}
            for z in _alle_seiten(token, "/payment-methods", {"status": "active"})
            if z.get("status", "active") == "active"]


def geparkte_belege(token: str) -> list[dict]:
    """Geparkte Belege der Kasse (Liste ohne Positionen)."""
    return _alle_seiten(token, "/parked-invoices")


def geparkter_beleg(token: str, beleg_id: int | str) -> dict:
    """Ein geparkter Beleg mit Positionen (items)."""
    daten = _daten(_anfrage(token, f"/parked-invoices/{beleg_id}"))
    if not isinstance(daten, dict):
        raise HelloCashFehler("helloCash hat den geparkten Beleg nicht geliefert.")
    return daten


def geparkten_beleg_verwerfen(token: str, beleg_id: int | str, mitarbeiter_id: int, grund: str) -> None:
    """Einziger Schreibzugriff: geparkten Beleg in helloCash verwerfen. helloCash löscht nichts,
    sondern schließt ihn und protokolliert das Verwerfen (mit Mitarbeiter und Grund)."""
    _anfrage(token, f"/parked-invoices/{beleg_id}/discard", methode="POST",
             daten={"employee_id": int(mitarbeiter_id), "reason": grund[:255]})


def mitarbeiter(token: str) -> list[dict[str, str]]:
    """Mitarbeiter der Kasse (fürs Verwerfen geparkter Belege): [{"id": …, "name": …}]."""
    return [{"id": str(m.get("id", "")), "name": str(m.get("name", ""))}
            for m in _alle_seiten(token, "/employees")]


def kassenbuch(token: str, von: str, bis: str) -> list[dict]:
    """Einträge des helloCash-Kassenbuchs von–bis (ISO-Datum): type deposit|take_out, business_type
    business|private|tip_employee, gross/net/tax, system_entry (automatisch aus Barverkäufen), cancelled."""
    return _alle_seiten(token, "/cashbook", {"mode": "default", "from": von, "to": bis})


def kassensaldo(token: str, stichtag: str | None = None) -> str | None:
    """Saldo des helloCash-Kassenbuchs (als Text mit zwei Nachkommastellen), mit stichtag am Ende
    dieses Tages (ISO-Datum), sonst aktuell."""
    # mode ausdrücklich angeben: ohne mode lehnt v2 Kassen im Demo-Modus mit 422
    # demo_mode_not_supported ab; "default" = Echtbetrieb (nicht die Testbuchungen)
    parameter = {"mode": "default", **({"end_date": stichtag} if stichtag else {})}
    daten = _daten(_anfrage(token, "/cashbook/saldo", parameter))
    saldo = daten.get("saldo") if isinstance(daten, dict) else None
    if saldo is None:
        return None
    return str(Decimal(str(saldo)).quantize(Decimal("0.01")))


def artikel(token: str) -> list[dict]:
    """Aktive Artikel inkl. Bestand, Mindestbestand und Kategorie (eine Einzelabfrage je Artikel)."""
    return _mit_details(token, "/articles", _alle_seiten(token, "/articles"))


def dienstleistungen(token: str) -> list[dict]:
    """Aktive Dienstleistungen inkl. Kommentar (eine Einzelabfrage je Dienstleistung)."""
    return _mit_details(token, "/services", _alle_seiten(token, "/services"))


def kunden(token: str) -> list[dict]:
    """Kunden (ohne gelöschte)."""
    return _alle_seiten(token, "/customers")


def kunden_mit_zusatzfeldern(token: str, liste: list[dict] | None = None) -> list[dict]:
    """Kunden (oder die übergebene Auswahl); hat die Firma eigene Kundenfelder, je Kunde mit
    Einzelabfrage, denn nur die liefert custom_fields ({Bezeichnung: Wert}, leere fehlen)."""
    liste = kunden(token) if liste is None else liste
    if liste and hat_kundenfelder(token):
        return _mit_details(token, "/customers", liste)
    return liste


def hat_kundenfelder(token: str) -> bool:
    """Hat die Firma in helloCash eigene Kundenfelder angelegt?"""
    return bool(_alle_seiten(token, "/custom-fields"))


def kunde_anlegen(token: str, daten: dict) -> dict:
    """Kunden in helloCash anlegen (Scope customers:write). Zusatzfelder nimmt die API dabei nicht an."""
    neu = _daten(_anfrage(token, "/customers", methode="POST", daten=daten))
    if not isinstance(neu, dict) or neu.get("id") is None:
        raise HelloCashFehler("helloCash hat den Kunden nicht angelegt.")
    return neu


def kunde_aendern(token: str, kunden_id: int | str, daten: dict) -> None:
    """Kunden in helloCash ändern (Scope customers:write). Immer der vollständige Datensatz."""
    _anfrage(token, f"/customers/{kunden_id}", methode="PUT", daten=daten)


def geloeschte_kunden_ids(token: str) -> set[str]:
    """IDs der in helloCash gelöschten Kunden."""
    return {str(k.get("id")) for k in _alle_seiten(token, "/customers", {"only_trashed": "true"})}


def kunde(token: str, kunden_id: int | str, nachrangig: bool = False) -> dict:
    """Ein Kunde mit Zusatzfeldern."""
    daten = _daten(_anfrage(token, f"/customers/{kunden_id}", nachrangig=nachrangig))
    if not isinstance(daten, dict):
        raise HelloCashFehler("helloCash hat den Kunden nicht geliefert.")
    return daten


def massenabrufe_pro_minute() -> int:
    return _DROSSEL.erlaubt(nachrangig=True)


# ── Artikel/Dienstleistungen/Kategorien schreiben, Bestand, Bons (Stufe 2, Scope articles:write,
#    services:write, invoices:read) ─────────────────────────────────────────────────────────────

PFAD = {"artikel": "/articles", "dienstleistung": "/services"}
KATEGORIE_PFAD = {"artikel": "/article-categories", "dienstleistung": "/service-categories"}


def stammdaten_liste(token: str, bereich: str) -> list[dict]:
    """Artikel bzw. Dienstleistungen inkl. inaktiver, ohne Einzelabfrage (kein Bestand, keine Kategorie)."""
    return _alle_seiten(token, PFAD[bereich], {"status": "all"})


def stammdatum(token: str, bereich: str, hc_id: int | str, nachrangig: bool = False) -> dict:
    """Ein Artikel bzw. eine Dienstleistung mit Bestand, Kategorie und Kommentar."""
    daten = _daten(_anfrage(token, f"{PFAD[bereich]}/{hc_id}", nachrangig=nachrangig))
    if not isinstance(daten, dict):
        raise HelloCashFehler("helloCash hat den Artikel nicht geliefert.")
    return daten


def stammdatum_anlegen(token: str, bereich: str, daten: dict) -> dict:
    neu = _daten(_anfrage(token, PFAD[bereich], methode="POST", daten=daten))
    if not isinstance(neu, dict) or neu.get("id") is None:
        raise HelloCashFehler("helloCash hat den Artikel nicht angelegt.")
    return neu


def stammdatum_aendern(token: str, bereich: str, hc_id: int | str, daten: dict) -> None:
    """Teiländerung: PUT nimmt nur die gesendeten Felder."""
    _anfrage(token, f"{PFAD[bereich]}/{hc_id}", methode="PUT", daten=daten)


def kategorien(token: str, bereich: str) -> list[dict]:
    return _alle_seiten(token, KATEGORIE_PFAD[bereich], {"status": "all"})


def kategorie_anlegen(token: str, bereich: str, name: str) -> dict:
    neu = _daten(_anfrage(token, KATEGORIE_PFAD[bereich], methode="POST", daten={"name": name}))
    if not isinstance(neu, dict) or neu.get("id") is None:
        raise HelloCashFehler("helloCash hat die Kategorie nicht angelegt.")
    return neu


def kategorie_aendern(token: str, bereich: str, hc_id: int | str, daten: dict) -> None:
    _anfrage(token, f"{KATEGORIE_PFAD[bereich]}/{hc_id}", methode="PUT", daten=daten)


def bestand_aendern(token: str, artikel_id: int | str, delta: Decimal, beschreibung: str,
                    belegnummer: str | None = None) -> Decimal:
    """Bestand um delta ändern (kein Zielwert). Liefert die tatsächlich gebuchte Änderung: ohne
    erlaubten Minusbestand bucht helloCash einen Abgang höchstens bis 0."""
    daten: dict[str, Any] = {"stock_change": float(delta), "description": beschreibung[:255]}
    if belegnummer:
        daten["invoice_number"] = belegnummer[:30]
    try:
        antwort = _daten(_anfrage(token, f"/articles/{artikel_id}/change-stock", methode="POST", daten=daten))
    except HelloCashFehler as e:
        if "stock_change_zero" in str(e):
            return Decimal("0")   # Bestand schon 0 und kein Minusbestand erlaubt: nichts gebucht
        raise
    if isinstance(antwort, dict) and antwort.get("change") is not None:
        return Decimal(str(antwort["change"])).quantize(Decimal("0.001"))
    return delta


def bons(token: str, von: str, bis: str, status: str) -> list[dict]:
    """Bons (ohne Positionen) von–bis (ganze Tage, ISO-Datum); status completed | cancelled."""
    return _alle_seiten(token, "/invoices", {"from": von, "to": bis, "status": status})


def bon(token: str, bon_id: int | str) -> dict:
    """Ein Bon mit Positionen (items: article_id, service_id, quantity …)."""
    daten = _daten(_anfrage(token, f"/invoices/{bon_id}"))
    if not isinstance(daten, dict):
        raise HelloCashFehler("helloCash hat den Bon nicht geliefert.")
    return daten


def bons_mit_details(token: str, liste: list[dict]) -> list[dict]:
    """Einzelabfrage je Bon (Zahlungsarten und Steuersätze fehlen in der Liste), fünf gleichzeitig."""
    return _mit_details(token, "/invoices", liste)


# ── Tagesabschlüsse (Z-Bon, Migration 241, Scope reports:read) ──────────────────────────────────

def tagesabschluesse(token: str, von: str, bis: str) -> list[dict]:
    """Z-Bons (id, number, closed_at, gross_sales) von–bis (ISO-Datum, ganze Tage)."""
    return _alle_seiten(token, "/reports/daily-reports", {"from": von, "to": bis})


def tagesabschluss(token: str, nummer: int | str) -> dict:
    """Ein Z-Bon mit Summen je Steuersatz (vat) und je Zahlungsart (payments). Die Nummer ist nach
    einem Zurücksetzen des Nummernkreises nicht eindeutig – helloCash liefert dann den neuesten."""
    daten = _daten(_anfrage(token, f"/reports/daily-reports/{nummer}"))
    if not isinstance(daten, dict):
        raise HelloCashFehler("helloCash hat den Tagesabschluss nicht geliefert.")
    return daten
