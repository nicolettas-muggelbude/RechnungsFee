"""
Buchungsprüfung vor UStVA und DATEV-Export (Issue #725).

Meldet Buchungen und Eingangsrechnungen eines Zeitraums, bei denen Angaben nicht zusammenpassen.
Liest nur, ändert nichts und sperrt nichts. Sechs Regeln:

1. steuer_fehlt    - Steuersatz über 0 %, aber keine Steuer gebucht; §13b-Buchung mit 0 %
2. rechnung        - Zahlung steuerlich anders gebucht als die Eingangsrechnung (§13b, Vorsteuer)
3. ohne_kennzahl   - Buchung mit USt/Vorsteuer, die in keiner Kennzahl der UStVA ankommt
4. land_kategorie  - Land des Lieferanten passt nicht zur Kategorie (wie der Hinweis im
                     Rechnungsformular, src/frontend/src/utils/landKategorie.ts - gemeinsam ändern!)
5. vorsteuer_fehlt - ohne Vorsteuer gebucht, obwohl die Kategorie den Abzug (inzwischen) erlaubt, z. B.
                     „Reisekosten – ÖPNV“ vor Migration 178 (Issue #724)
6. satz_kategorie  - 7/19 % auf „Wareneinkauf Drittland (ohne USt)“ (Issue #724)

Bewusst nicht gemeldet: stornierte Buchungen und ihre Stornos, Skonto, Verrechnungen, abgespaltene
Teile einer Aufteilung (#617), §25a und Zahlungen mit anderer Kategorie ohne steuerliche Folge - die
wählt man im Zahlungsfenster bewusst, und die finalisierte Rechnung lässt sich nicht mehr ändern.
"""
import json
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy.orm import Session

from database.models import BuchungspruefungGeprueft, Journaleintrag, Kategorie, Lieferant, Rechnung, Unternehmen, VorsteuerAnspruch
from database.seed import EU_LAENDER
from utils.vorsteuer_soll import CUTOVER_DATUM

SONDERFAELLE_EIGENE_STEUER = ("ig_erwerb", "13b_abs1", "13b_abs2")
_OHNE_ZAHLUNG = ("Skonto", "Verrechnung")
_EU = {l["code"] for l in EU_LAENDER} - {"DE"}
_ALLGEMEINER_WARENEINKAUF = ("Wareneinkauf", "Wareneinkauf (7%)", "Wareneinkauf Nicht-EU")
_OHNE_UST_KATEGORIE = "Wareneinkauf Drittland (ohne USt)"
# Nur hier gibt es berechtigte Ausnahmen, die anderen Regeln melden echte Widersprüche (Issue #724)
ABHAKBARE_REGELN = ("land_kategorie",)
_Q = Decimal("0.01")

_TIPP_ZAHLUNG = "Storniere die Buchung und buche sie mit den richtigen Angaben neu."
_TIPP_ZAHLUNG_NEU = "Nimm die Zahlung in der Rechnung zurück (✎, Betrag 0) und buche sie neu."
_TIPP_RECHNUNG = (
    "Prüfe Land und Kategorie. Ist das Land falsch, ändere es beim Lieferanten. Ist die Kategorie "
    "falsch, storniere die Rechnung und wähle „Korrigierte Rechnung erfassen“."
)


# ---------------------------------------------------------------------------
# Land ↔ Kategorie (Gegenstück zu landKategorie.ts)
# ---------------------------------------------------------------------------

def land_gebiet(land: str) -> str:
    if land == "DE":
        return "inland"
    return "eu" if land in _EU else "drittland"


def kategorie_gebiet(kat: Kategorie) -> Optional[str]:
    """Für welches Gebiet eine Kategorie gedacht ist, None = nicht festgelegt."""
    if kat.ust_sonderfall in ("13b_abs1", "ig_erwerb") or kat.name.startswith("Wareneinkauf EU"):
        return "eu"
    # §13b Abs. 2 gilt auch für Bauleistungen im Inland, deshalb nicht am Sonderfall erkennbar
    if kat.name.startswith("Drittland-Dienstleistungen") or kat.konto_skr03 == "3125":
        return "drittland"
    if kat.name.startswith("Wareneinkauf Drittland") or kat.name == "Wareneinkauf Nicht-EU":
        return "drittland"
    return None


def land_kategorie_hinweis(land: str, kat: Kategorie, ust_satz: Decimal, ust_idnr: Optional[str]) -> Optional[str]:
    """'allgemein' = Lieferant im Ausland, Kategorie ohne Auslandsbezug; 'widerspruch' = Kategorie
    gilt für ein anderes Gebiet. Anders als im Formular nimmt die deutsche USt-IdNr. (Lieferant ist
    hier registriert, deutsche USt ist richtig) auch den allgemeinen Wareneinkauf aus - eine fertige
    Buchung soll nicht bei jeder Voranmeldung wieder gemeldet werden."""
    gebiet = land_gebiet(land)
    deutsch_registriert = ust_satz > 0 and (ust_idnr or "").strip().upper().startswith("DE")
    if gebiet != "inland" and kat.name in _ALLGEMEINER_WARENEINKAUF:
        return None if deutsch_registriert else "allgemein"
    soll = kategorie_gebiet(kat)
    if soll:
        return None if soll == gebiet else "widerspruch"
    if gebiet == "inland" or kat.ust_sonderfall:
        return None
    return "allgemein" if ust_satz > 0 and not deutsch_registriert else None


def _land_text(land: str, kat: Kategorie, art: str) -> str:
    gebiet = {"inland": "in Deutschland", "eu": f"im EU-Ausland ({land})",
              "drittland": f"außerhalb der EU ({land})"}[land_gebiet(land)]
    if art == "widerspruch":
        return f"Der Lieferant sitzt {gebiet}, die Kategorie „{kat.name}“ passt nicht dazu."
    return f"Der Lieferant sitzt {gebiet}, die Kategorie „{kat.name}“ ist aber für Einkäufe im Inland gedacht."


# ---------------------------------------------------------------------------
# Regeln
# ---------------------------------------------------------------------------

def _treffer_journal(e: Journaleintrag, regel: str, text: str, tipp: Optional[str] = None) -> dict:
    # Rechnungszahlungen sind im Journal gesperrt und werden in der Rechnung korrigiert
    tipp = tipp or (_TIPP_ZAHLUNG_NEU if e.rechnung_id else _TIPP_ZAHLUNG)
    return {
        "regel": regel, "text": text, "tipp": tipp,
        "quelle": "journal", "quelle_id": e.id, "datum": e.datum, "referenz": e.belegnr,
        "beschreibung": e.beschreibung, "betrag": e.brutto_betrag,
        "rechnung_id": e.rechnung_id, "rechnungsnummer": e.rechnung.rechnungsnummer if e.rechnung else None,
    }


def _treffer_rechnung(r: Rechnung, regel: str, text: str, tipp: str) -> dict:
    return {
        "regel": regel, "text": text, "tipp": tipp,
        "quelle": "rechnung", "quelle_id": r.id, "datum": r.datum, "referenz": r.rechnungsnummer,
        "beschreibung": (r.lieferant.firmenname if r.lieferant else None) or r.partner_freitext or "Eingangsrechnung",
        "betrag": r.brutto_gesamt, "rechnung_id": r.id, "rechnungsnummer": r.rechnungsnummer,
    }


def _steuer_aus_rechnung(e: Journaleintrag) -> bool:
    """Vorsteuer/§13b kommen bei Eingangsrechnungen ab dem Stichtag aus der Rechnung statt aus der
    Zahlung (Soll-Prinzip, #338) - siehe _ohne_vorsteuer_anspruch()."""
    return e.rechnung is not None and e.rechnung.typ == "eingang" and e.rechnung.datum >= CUTOVER_DATUM


def _steuer_fehlt(e: Journaleintrag) -> Optional[dict]:
    if e.ust_betrag or not e.netto_betrag:
        return None
    if e.marge_25a_brutto is not None or (e.kategorie and "§25a" in e.kategorie.name):
        return None
    if e.ust_sonderfall in ("13b_abs1", "13b_abs2") and not e.ust_satz and not _steuer_aus_rechnung(e):
        return _treffer_journal(
            e, "steuer_fehlt",
            "Die Buchung ist als §13b (Reverse Charge) gekennzeichnet, steht aber auf 0 %. "
            "Die Steuer, die du selbst schuldest, fehlt dadurch.")
    # Centbeträge, bei denen die Steuer auf 0,00 € gerundet wird, sind in Ordnung
    if not e.ust_satz or not (abs(e.netto_betrag) * e.ust_satz / 100).quantize(_Q, ROUND_HALF_UP):
        return None
    return _treffer_journal(
        e, "steuer_fehlt",
        f"Steuersatz {e.ust_satz.normalize():f} %, aber keine Umsatzsteuer gebucht.")


def _abzug_verpasst(kat: Optional[Kategorie], ust: Decimal, vorsteuer: Decimal) -> bool:
    """Steuer gebucht, Vorsteuer 0, die Kategorie ergäbe heute aber einen Abzug von mindestens 1 Cent."""
    if kat is None or kat.kontenart == "Privat" or vorsteuer:
        return False
    return (abs(ust) * (kat.vorsteuer_prozent or 0) / 100).quantize(_Q, ROUND_HALF_UP) > 0


def _vorsteuer_text(kat: Kategorie) -> str:
    return f"Es ist keine Vorsteuer gebucht, die Kategorie „{kat.name}“ erlaubt den Abzug inzwischen aber."


def _vorsteuer_fehlt(e: Journaleintrag) -> Optional[dict]:
    # vorsteuerabzug=False: Abzug beim Buchen bewusst abgewählt oder damals Kleinunternehmer
    if e.art != "Ausgabe" or not e.vorsteuerabzug or e.privatanteil_zu_id or e.zahlungsart in _OHNE_ZAHLUNG:
        return None
    if _steuer_aus_rechnung(e) or not _abzug_verpasst(e.kategorie, e.ust_betrag, e.vorsteuer_betrag):
        return None
    return _treffer_journal(e, "vorsteuer_fehlt", _vorsteuer_text(e.kategorie))


def _vorsteuer_fehlt_rechnung(r: Rechnung) -> Optional[dict]:
    """Wie _vorsteuer_fehlt(), für Eingangsrechnungen nach Soll-Prinzip (#338)."""
    # Ohne Abzug finalisiert, weil damals Kleinunternehmer - steht nur in den eingefrorenen Stammdaten
    try:
        if json.loads(r.absender_snapshot or "{}").get("ist_kleinunternehmer") is not False:
            return None
    except ValueError:
        return None
    for a in r.vorsteuer_ansprueche:
        if a.typ == "anspruch" and _abzug_verpasst(a.kategorie, a.ust_betrag, a.vorsteuer_betrag):
            return _treffer_rechnung(
                r, "vorsteuer_fehlt", _vorsteuer_text(a.kategorie),
                "Storniere die Rechnung und wähle „Korrigierte Rechnung erfassen“.")
    return None


def _satz_text(satz: Decimal) -> str:
    return (f"Die Kategorie „{_OHNE_UST_KATEGORIE}“ ist für Einkäufe ohne Umsatzsteuer gedacht, "
            f"gebucht sind aber {satz.normalize():f} %. Vorsteuer wird dabei nicht abgezogen.")


_TIPP_SATZ = (
    "Für Dienstleistungen (z. B. Software) nimm „Drittland-Dienstleistungen“, für Waren mit Umsatzsteuer auf der "
    "Rechnung „Wareneinkauf Drittland (USt bereits in Rechnung)“. "
)


def _satz_rechnung(r: Rechnung, kats: dict) -> Optional[dict]:
    for p in r.positionen:
        kat = kats.get(p.kategorie_id or r.kategorie_id)
        if kat and kat.name == _OHNE_UST_KATEGORIE and p.ust_satz:
            return _treffer_rechnung(
                r, "satz_kategorie", _satz_text(p.ust_satz),
                _TIPP_SATZ + "Storniere dazu die Rechnung und wähle „Korrigierte Rechnung erfassen“.")
    return None


def _satz_journal(e: Journaleintrag, kats: dict) -> Optional[dict]:
    if e.art != "Ausgabe" or not e.ust_satz or e.zahlungsart in _OHNE_ZAHLUNG or e.privatanteil_zu_id:
        return None
    if e.kategorie is None or e.kategorie.name != _OHNE_UST_KATEGORIE:
        return None
    # Steht es schon so in der Rechnung, wird sie gemeldet und nicht die Zahlung
    if e.rechnung is not None and _satz_rechnung(e.rechnung, kats):
        return None
    return _treffer_journal(
        e, "satz_kategorie", _satz_text(e.ust_satz),
        _TIPP_SATZ + (_TIPP_ZAHLUNG_NEU if e.rechnung_id else _TIPP_ZAHLUNG))


def _passt_nicht_zur_rechnung(e: Journaleintrag, kats: dict, sonderfall_von, ist_ku: bool) -> Optional[dict]:
    r = e.rechnung
    if r is None or r.typ != "eingang" or e.zahlungsart in _OHNE_ZAHLUNG or e.privatanteil_zu_id:
        return None
    # Nur wenn jede Position eine Kategorie hat - sonst wird sie erst beim Bezahlen gewählt
    if not r.positionen or any(p.kategorie_id not in kats for p in r.positionen):
        return None
    kategorien = {p.kategorie_id: kats[p.kategorie_id] for p in r.positionen}

    if e.kategorie_id in kategorien:
        kat = kategorien[e.kategorie_id]
        soll = sonderfall_von(kat)
        if soll in SONDERFAELLE_EIGENE_STEUER and e.ust_sonderfall != soll:
            return _treffer_journal(
                e, "rechnung",
                f"Die Kategorie „{kat.name}“ steht für Reverse Charge, die Zahlung ist aber nicht so "
                "gekennzeichnet. Die Steuer, die du selbst schuldest, fehlt dadurch.", _TIPP_ZAHLUNG_NEU)
        return None

    mit_steuer = any(p.ust_satz for p in r.positionen)
    abzug = {k.vorsteuer_prozent for k in kategorien.values()}
    gleicher_abzug = ist_ku or not mit_steuer or (e.kategorie is not None and e.kategorie.vorsteuer_prozent in abzug)
    if e.ust_sonderfall in {sonderfall_von(k) for k in kategorien.values()} and gleicher_abzug:
        return None
    namen = " / ".join(f"„{k.name}“" for k in kategorien.values())
    gebucht = f"„{e.kategorie.name}“" if e.kategorie else "keine Kategorie"
    return _treffer_journal(
        e, "rechnung",
        f"Die Zahlung ist auf {gebucht} gebucht, die Rechnung {r.rechnungsnummer} auf {namen}. "
        "Die Umsatzsteuer wird dadurch unterschiedlich behandelt.",
        f"Stimmt die Rechnung: {_TIPP_ZAHLUNG_NEU} Stimmt die Zahlung: Storniere die Rechnung und wähle "
        "„Korrigierte Rechnung erfassen“.")


def _ohne_kennzahl(e: Journaleintrag, gemeldet: set[int]) -> Optional[dict]:
    if e.zahlungsart == "Skonto" or e.id in gemeldet or e.ust_sonderfall or _steuer_aus_rechnung(e):
        return None
    if (e.art == "Einnahme" and e.ust_betrag) or (e.art == "Ausgabe" and e.vorsteuer_betrag):
        was = "Umsatzsteuer" if e.art == "Einnahme" else "Vorsteuer"
        return _treffer_journal(
            e, "ohne_kennzahl",
            f"{was} ({e.ust_satz.normalize():f} %) ist gebucht, landet aber in keiner Kennzahl der UStVA.")
    return None


def _ohne_vorsteuer_anspruch(r: Rechnung, mit_anspruch: set[int]) -> Optional[dict]:
    """Eingangsrechnung nach Soll-Prinzip (#338) ohne Vorsteuer-Zeile, z. B. importiert oder mit
    einer älteren Version finalisiert - ihre Steuer fehlt komplett in der UStVA."""
    if r.datum < CUTOVER_DATUM or r.id in mit_anspruch or not any(p.ust_betrag for p in r.positionen):
        return None
    return _treffer_rechnung(
        r, "ohne_kennzahl",
        "Die Umsatzsteuer dieser Eingangsrechnung fehlt in der UStVA, weil sie beim Finalisieren nicht erfasst wurde.",
        "Storniere die Rechnung und wähle „Korrigierte Rechnung erfassen“.")


def _land_rechnung(r: Rechnung, kats: dict) -> Optional[dict]:
    land = ((r.lieferant.land if r.lieferant else r.partner_land) or "").strip().upper()
    if not land:
        return None
    ust_idnr = r.lieferant.ust_idnr if r.lieferant else None
    for p in r.positionen:
        kat = kats.get(p.kategorie_id or r.kategorie_id)
        art = land_kategorie_hinweis(land, kat, p.ust_satz or Decimal("0"), ust_idnr) if kat else None
        if art:
            return _treffer_rechnung(r, "land_kategorie", _land_text(land, kat, art), _TIPP_RECHNUNG)
    return None


def _vorsteuer_datum(db: Session, r: Rechnung) -> date:
    if r.datum >= CUTOVER_DATUM:
        return r.datum
    from api.journal import _storno_infos
    infos = _storno_infos(db, r.journaleintraege)
    zahlungen = [e.datum for e in r.journaleintraege
                 if not infos[e.id]["storniert"] and not infos[e.id]["ist_storno"]]
    return min(zahlungen, default=r.datum)


def pruefe_buchungen(db: Session, von: date, bis: date) -> list[dict]:
    """Alle Treffer im Zeitraum, nach Datum sortiert; höchstens einer je Buchung bzw. Rechnung."""
    from api.journal import _storno_infos
    from api.rechnungen import _klassifiziere_sonderfall
    from api.ustva import _berechne_kz

    unt = db.query(Unternehmen).first()
    ist_ku = bool(unt and unt.ist_kleinunternehmer)

    alle = db.query(Journaleintrag).filter(Journaleintrag.datum >= von, Journaleintrag.datum <= bis).all()
    storno = _storno_infos(db, alle)
    eintraege = [e for e in alle if not storno[e.id]["storniert"] and not storno[e.id]["ist_storno"]]

    # In der UStVA angekommene Buchungen - aus derselben Berechnung wie die Voranmeldung selbst
    gemeldet: set[int] = set()
    if not ist_ku:
        _, posten = _berechne_kz(von, bis, db)
        gemeldet = {p["quelle_id"] for liste in posten.values() for p in liste if p["quelle"] == "journal"}
    mit_anspruch = {r[0] for r in db.query(VorsteuerAnspruch.rechnung_id).distinct().all()}

    kats = {k.id: k for k in db.query(Kategorie)}

    def sonderfall_von(kat):
        return _klassifiziere_sonderfall(kat, False, Decimal("0"), None, None)[0] if kat else None

    treffer: list[dict] = []
    for e in eintraege:
        t = (_steuer_fehlt(e) or _passt_nicht_zur_rechnung(e, kats, sonderfall_von, ist_ku)
             or _satz_journal(e, kats))
        if t is None and not ist_ku:
            t = _ohne_kennzahl(e, gemeldet) or _vorsteuer_fehlt(e)
        if t is None and e.art == "Ausgabe" and not e.privatanteil_zu_id and e.zahlungsart not in _OHNE_ZAHLUNG:
            t = _land_journal(db, e)
        if t:
            treffer.append(t)

    # Eingangsrechnungen, deren Vorsteuer in den Zeitraum gehört: ab dem Stichtag (#338) nach
    # Rechnungsdatum, davor nach der ersten Zahlung - so erscheint jede nur einmal (Issue #724)
    schon = {t["rechnung_id"] for t in treffer if t["rechnung_id"]}
    bezahlt = {e.rechnung_id for e in eintraege if e.rechnung_id}
    rechnungen = db.query(Rechnung).filter(
        Rechnung.typ == "eingang", Rechnung.ist_entwurf == False, Rechnung.storniert == False,  # noqa: E712
        ((Rechnung.datum >= von) & (Rechnung.datum <= bis)) | Rechnung.id.in_(bezahlt),
    )
    for r in rechnungen:
        if r.id not in schon and von <= _vorsteuer_datum(db, r) <= bis:
            t = ((None if ist_ku else _ohne_vorsteuer_anspruch(r, mit_anspruch) or _vorsteuer_fehlt_rechnung(r))
                 or _satz_rechnung(r, kats) or _land_rechnung(r, kats))
            if t:
                treffer.append(t)
    geprueft = {(g.quelle, g.quelle_id, g.regel) for g in db.query(BuchungspruefungGeprueft)}
    treffer = [t for t in treffer if (t["quelle"], t["quelle_id"], t["regel"]) not in geprueft]
    return sorted(treffer, key=lambda t: (t["datum"], t["referenz"] or ""))


def _land_journal(db: Session, e: Journaleintrag) -> Optional[dict]:
    """Direkt gebuchte Ausgabe mit Lieferant bzw. Rechnung, deren Kategorie erst beim Bezahlen
    gewählt wurde. Hat die Rechnung selbst Kategorien, prüft _land_rechnung()."""
    if e.kategorie is None:
        return None
    r = e.rechnung
    if r is not None:
        if r.typ != "eingang" or r.kategorie_id or any(p.kategorie_id for p in r.positionen):
            return None
        lieferant, land = r.lieferant, r.lieferant.land if r.lieferant else r.partner_land
    else:
        lieferant = db.get(Lieferant, e.lieferant_id) if e.lieferant_id else None
        land = lieferant.land if lieferant else None
    land = (land or "").strip().upper()
    if not land:
        return None
    art = land_kategorie_hinweis(land, e.kategorie, e.ust_satz or Decimal("0"), lieferant.ust_idnr if lieferant else None)
    if not art:
        return None
    return _treffer_journal(
        e, "land_kategorie", _land_text(land, e.kategorie, art),
        "Prüfe Land und Kategorie. Ist das Land falsch, ändere es beim Lieferanten. Ist die Kategorie "
        "falsch, storniere die Buchung und buche sie neu.")
