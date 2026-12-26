"""Formularfelder aus Branchenvorlagen und eigene Felder (Migration 222, Stufe 1).

Definition: Tabelle `formularfelder` (je Bereich kunde/artikel/dienstleistung).
Werte: `kunden.zusatzfelder` / `artikel.zusatzfelder` als {schluessel: wert} – Text, Zahl als
Zeichenkette mit Punkt, Datum ISO, Auswahl als gewählter Wert. Leere Werte werden nicht gespeichert.

Auf der Rechnung: Felder mit `auf_rechnung` erscheinen unter der Positionsbezeichnung. Beim
Finalisieren friert `_vor_flush` sie in `rechnungspositionen.zusatzfelder` ein (GoBD) – danach
ändert eine Bearbeitung des Artikels das Dokument nicht mehr. Positionen von Entwürfen zeigen den
aktuellen Stand des Artikels, finalisierte Altdokumente (NULL) zeigen nichts.
"""
from __future__ import annotations

import re
from datetime import date

from fastapi import HTTPException
from sqlalchemy import event, func
from sqlalchemy.orm import Session, attributes

MAX_TEXT = 2000  # mehrzeilige Textfelder (z. B. Gerätelisten), vorher 500


def bereich_fuer_artikel(typ: str | None) -> str:
    """Waren haben den Bereich artikel, eigene und Fremdleistungen den Bereich dienstleistung."""
    return "artikel" if (typ or "artikel") == "artikel" else "dienstleistung"


def felder(db: Session, bereich: str, nur_sichtbar: bool = False) -> list:
    from database.models import Formularfeld
    q = db.query(Formularfeld).filter(Formularfeld.bereich == bereich)
    if nur_sichtbar:
        q = q.filter(Formularfeld.ausgeblendet == False)  # noqa: E712
    return q.order_by(Formularfeld.sortierung, Formularfeld.id).all()


def _normalisiere(feld, wert) -> str | None:
    if wert is None:
        return None
    if isinstance(wert, bool):
        raise ValueError("ungültiger Wert")
    text = str(wert).strip()
    if not text:
        return None
    if feld.typ == "zahl":
        roh = text.replace(" ", "")
        if "," in roh:
            roh = roh.replace(".", "").replace(",", ".")
        if not re.fullmatch(r"-?\d+(\.\d+)?", roh):
            raise ValueError("keine Zahl")
        return roh
    if feld.typ == "datum":
        try:
            return date.fromisoformat(text[:10]).isoformat()
        except ValueError as e:
            raise ValueError("kein Datum") from e
    if feld.typ == "auswahl":
        if text not in (feld.optionen or []):
            raise ValueError("kein erlaubter Wert")
        return text
    if len(text) > MAX_TEXT:
        raise ValueError(f"länger als {MAX_TEXT} Zeichen")
    return text


def bereinige_werte(db: Session, bereich: str, neu: dict | None, alt: dict | None = None) -> dict | None:
    """Werte aus einem Formular prüfen. Ausgeblendete Felder erscheinen nicht im Formular – ihre
    gespeicherten Werte bleiben erhalten, statt beim Speichern verloren zu gehen. Ein unveränderter
    Altwert bleibt auch dann gültig, wenn er nicht mehr zur Definition passt (z. B. Auswahlwert
    inzwischen entfernt). Unbekannte Schlüssel → 422."""
    definitionen = {f.schluessel: f for f in felder(db, bereich)}
    alt = dict(alt or {})
    ergebnis: dict[str, str] = {
        k: v for k, v in alt.items()
        if k in definitionen and definitionen[k].ausgeblendet and v not in (None, "")
    }
    for schluessel, wert in (neu or {}).items():
        feld = definitionen.get(schluessel)
        if feld is None:
            raise HTTPException(status_code=422, detail=f"Unbekanntes Formularfeld „{schluessel}“.")
        if feld.ausgeblendet:
            continue
        if wert is not None and alt.get(schluessel) == wert:
            ergebnis[schluessel] = wert
            continue
        try:
            normal = _normalisiere(feld, wert)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=f"{feld.bezeichnung}: {e}.") from e
        if normal is not None:
            ergebnis[schluessel] = normal
    return ergebnis or None


def anzeige_wert(feld_typ: str, wert: str) -> str:
    if feld_typ == "zahl":
        return wert.replace(".", ",")
    if feld_typ == "datum":
        try:
            return date.fromisoformat(wert).strftime("%d.%m.%Y")
        except ValueError:
            return wert
    return wert


def lesbare_werte(db: Session, bereich: str, werte: dict | None) -> dict[str, str]:
    """{Bezeichnung: Anzeigewert} aller gefüllten Felder (auch ausgeblendeter) – für DSGVO-Auskunft
    und Exporte. Werte ohne Definition erscheinen unter ihrem Schlüssel."""
    if not werte:
        return {}
    definitionen = {f.schluessel: f for f in felder(db, bereich)}
    ergebnis: dict[str, str] = {}
    for f in definitionen.values():
        if werte.get(f.schluessel) not in (None, ""):
            ergebnis[f.bezeichnung] = anzeige_wert(f.typ, str(werte[f.schluessel]))
    for k, v in werte.items():
        if k not in definitionen and v not in (None, ""):
            ergebnis[k] = str(v)
    return ergebnis


def rechnungsangaben(db: Session, artikel) -> list[dict]:
    """Felder des Artikels, die auf die Rechnung gehören, als [{bezeichnung, wert}]."""
    werte = getattr(artikel, "zusatzfelder", None) or {}
    if not werte:
        return []
    return [
        {"bezeichnung": f.bezeichnung, "wert": anzeige_wert(f.typ, str(werte[f.schluessel]))}
        for f in felder(db, bereich_fuer_artikel(artikel.typ), nur_sichtbar=True)
        if f.auf_rechnung and werte.get(f.schluessel) not in (None, "")
    ]


def _angaben_der_position(pos, rechnung=None) -> list[dict]:
    if pos.zusatzfelder is not None:
        return pos.zusatzfelder
    rechnung = rechnung if rechnung is not None else getattr(pos, "rechnung", None)
    artikel = getattr(pos, "artikel", None)
    if rechnung is None or not rechnung.ist_entwurf or artikel is None:
        return []  # finalisierter Altbestand ohne eingefrorene Angaben bleibt unverändert
    db = Session.object_session(pos)
    return rechnungsangaben(db, artikel) if db is not None else []


def positionszeile(pos, rechnung=None) -> str:
    """Zusatzzeile unter der Positionsbezeichnung, z. B. „Modell: Kathmandu · Rahmennummer: WCU1“."""
    try:
        angaben = _angaben_der_position(pos, rechnung)
    except Exception:
        return ""
    # mehrzeilige Werte auf der Rechnung in einer Zeile (Umbrüche → Komma)
    return " · ".join(f"{a['bezeichnung']}: {', '.join(t.strip() for t in str(a['wert']).splitlines() if t.strip())}"
                      for a in angaben if a.get("wert"))


def positionstext(pos, rechnung=None) -> str:
    """Positionsbezeichnung für das PDF, mit Zusatzzeile, wenn vorhanden."""
    text = pos.beschreibung or ""
    zeile = positionszeile(pos, rechnung)
    return f"{text}\n{zeile}" if zeile else text


def ist_genutzt(db: Session, bereich: str, schluessel: str) -> bool:
    """Hat irgendein Kunde/Artikel des Bereichs einen Wert in diesem Feld?"""
    from database.models import Artikel, Kunde
    pfad = f'$."{schluessel}"'
    if bereich == "kunde":
        q = db.query(Kunde.id).filter(func.json_extract(Kunde.zusatzfelder, pfad).isnot(None))
    else:
        typen = ["artikel"] if bereich == "artikel" else ["dienstleistung", "fremdleistung"]
        q = db.query(Artikel.id).filter(
            Artikel.typ.in_(typen), func.json_extract(Artikel.zusatzfelder, pfad).isnot(None))
    return db.query(q.exists()).scalar()


# ---------------------------------------------------------------------------
# Einfrieren beim Finalisieren
# ---------------------------------------------------------------------------

def _einfrieren(db: Session, pos, rechnung) -> None:
    if pos.zusatzfelder is not None or not pos.artikel_id or rechnung.typ != "ausgang":
        return
    from database.models import Artikel
    artikel = pos.artikel if pos.artikel is not None else db.get(Artikel, pos.artikel_id)
    if artikel is not None:
        pos.zusatzfelder = rechnungsangaben(db, artikel)


def _vor_flush(session: Session, _ctx, _instanzen) -> None:
    from database.models import Rechnung, Rechnungsposition
    with session.no_autoflush:
        for obj in list(session.new) + list(session.dirty):
            if isinstance(obj, Rechnung):
                if obj.ist_entwurf:
                    continue
                if obj in session.new:
                    finalisiert_jetzt = True
                else:
                    hist = attributes.get_history(obj, "ist_entwurf")
                    finalisiert_jetzt = bool(hist.deleted) and hist.deleted[0] is True
                if finalisiert_jetzt:
                    for pos in obj.positionen:
                        _einfrieren(session, pos, obj)
            elif isinstance(obj, Rechnungsposition) and obj in session.new:
                # Position, die direkt an einem finalisierten Dokument entsteht (z. B. Gutschrift)
                rechnung = obj.rechnung if obj.rechnung is not None else (
                    session.get(Rechnung, obj.rechnung_id) if obj.rechnung_id else None)
                if rechnung is not None and not rechnung.ist_entwurf:
                    _einfrieren(session, obj, rechnung)


event.listen(Session, "before_flush", _vor_flush)
