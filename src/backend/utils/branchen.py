"""Branchenvorlagen (Migration 222, Stufe 1).

Je Branche eine JSON-Datei in `vorlagen/branchen/`. Der Setup-Wizard liest daraus die Auswahl
„Welche Tätigkeit übst du aus?“ (Berufsbezeichnung, Kammer, Steuerbefreiung), beim Übernehmen
werden die Formularfelder der Vorlage in die Tabelle `formularfelder` kopiert. Danach gehören die
Felder dem Nutzer (umbenennen, ausblenden, eigene ergänzen); spätere Änderungen an der Vorlage
wirken nur auf Felder, die es dort noch nicht gibt.

Neue Branche = neue Datei, keine Codeänderung. Format siehe fahrradwerkstatt.json.
"""
from __future__ import annotations

import json
import re
import sys
from functools import lru_cache
from pathlib import Path

BEREICHE = ("kunde", "artikel", "dienstleistung")
FELDTYPEN = ("text", "zahl", "datum", "auswahl")
_SCHLUESSEL_RE = re.compile(r"^[a-z0-9_]{1,60}$")


def _vorlagen_ordner() -> Path:
    # PyInstaller-Bundle: Daten liegen unter sys._MEIPASS (build-sidecar --add-data)
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "vorlagen" / "branchen"  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent / "vorlagen" / "branchen"


class VorlagenFehler(ValueError):
    pass


def pruefe_feld(feld: dict, wo: str) -> dict:
    """Felddefinition prüfen und mit Standardwerten auffüllen (Vorlage und API)."""
    schluessel = feld.get("schluessel")
    if not isinstance(schluessel, str) or not _SCHLUESSEL_RE.match(schluessel):
        raise VorlagenFehler(f"{wo}: ungültiger Schlüssel {schluessel!r} (nur a–z, 0–9, _)")
    bezeichnung = (feld.get("bezeichnung") or "").strip()
    if not bezeichnung or len(bezeichnung) > 100:
        raise VorlagenFehler(f"{wo}: Bezeichnung fehlt oder ist länger als 100 Zeichen")
    typ = feld.get("typ", "text")
    if typ not in FELDTYPEN:
        raise VorlagenFehler(f"{wo}: unbekannter Typ {typ!r}")
    optionen = feld.get("optionen")
    if typ == "auswahl":
        if not isinstance(optionen, list) or not optionen or not all(
                isinstance(o, str) and o.strip() for o in optionen):
            raise VorlagenFehler(f"{wo}: Auswahlfeld braucht eine Liste mit Werten")
        optionen = [o.strip() for o in optionen]
    else:
        optionen = None
    return {
        "schluessel": schluessel,
        "bezeichnung": bezeichnung,
        "typ": typ,
        "optionen": optionen,
        "pflicht": bool(feld.get("pflicht", False)),
        "auf_rechnung": bool(feld.get("auf_rechnung", False)),
    }


def _lade_datei(pfad: Path) -> dict:
    try:
        daten = json.loads(pfad.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise VorlagenFehler(f"{pfad.name}: {e}") from e
    schluessel = daten.get("schluessel")
    if not isinstance(schluessel, str) or not _SCHLUESSEL_RE.match(schluessel) or schluessel != pfad.stem:
        raise VorlagenFehler(f"{pfad.name}: Schlüssel muss dem Dateinamen entsprechen")
    if not (daten.get("name") or "").strip():
        raise VorlagenFehler(f"{pfad.name}: Name fehlt")
    felder = daten.get("felder") or {}
    geprueft: dict[str, list[dict]] = {}
    for bereich in BEREICHE:
        liste = felder.get(bereich) or []
        gesehen: set[str] = set()
        geprueft[bereich] = []
        for i, f in enumerate(liste):
            feld = pruefe_feld(f, f"{pfad.name} {bereich}[{i}]")
            if feld["schluessel"] in gesehen:
                raise VorlagenFehler(f"{pfad.name}: Schlüssel {feld['schluessel']!r} doppelt in {bereich}")
            gesehen.add(feld["schluessel"])
            geprueft[bereich].append(feld)
    unbekannt = set(felder) - set(BEREICHE)
    if unbekannt:
        raise VorlagenFehler(f"{pfad.name}: unbekannte Bereiche {sorted(unbekannt)}")
    return {
        "schluessel": schluessel,
        "name": daten["name"].strip(),
        "symbol": daten.get("symbol") or "",
        "reihenfolge": int(daten.get("reihenfolge", 1000)),
        "berufsbezeichnung": daten.get("berufsbezeichnung") or "",
        "kammer": daten.get("kammer"),
        "gewerbe": bool(daten.get("gewerbe", False)),
        "bezeichnung_des_gewerbes": daten.get("bezeichnung_des_gewerbes") or "",
        "steuerbefreiung_4": daten.get("steuerbefreiung_4"),
        "felder": geprueft,
    }


@lru_cache(maxsize=1)
def lade_branchen() -> tuple[dict, ...]:
    """Alle Vorlagen, sortiert nach `reihenfolge`. Eine fehlerhafte Datei bricht ab (fällt in den
    Tests und im Selbsttest des Sidecar-Builds auf, nicht erst beim Nutzer)."""
    ordner = _vorlagen_ordner()
    if not ordner.is_dir():
        raise VorlagenFehler(f"Vorlagenordner fehlt: {ordner}")
    vorlagen = [_lade_datei(p) for p in sorted(ordner.glob("*.json"))]
    return tuple(sorted(vorlagen, key=lambda v: (v["reihenfolge"], v["name"])))


def branche(schluessel: str | None) -> dict | None:
    if not schluessel:
        return None
    return next((v for v in lade_branchen() if v["schluessel"] == schluessel), None)
