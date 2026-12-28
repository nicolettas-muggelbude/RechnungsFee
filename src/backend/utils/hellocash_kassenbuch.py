"""
Issue #647 Stufe 2: Einträge aus dem helloCash-Kassenbuch buchen und den Kassenstand kontrollieren.

helloCash führt das Kassenbuch der Ladenkasse. Barverkäufe stehen dort als automatische Einträge
(system_entry) – die kommen schon über den Z-Bon und werden hier übersprungen. Gebucht werden die
selbst erfassten Einträge ab „Z-Bons buchen ab“:

- geschäftlich (business): Bargeld zwischen Ladenkasse und Handkasse. Beide Seiten als Geldtransit:
  Entnahme = Ausgabe von der Ladenkasse + Einnahme in der Handkasse (Bar), Einlage umgekehrt.
- privat (private): Entnahme = Privatentnahme, Einlage = Privateinlage, nur die Ladenkasse.
- nicht gebucht, nur Hinweis: Einträge mit Steuer (Ausgabe direkt aus der Kasse – Kategorie unbekannt),
  Trinkgeld der Mitarbeiter, unbekannte Art. Storniert, bevor RechnungsFee sie gesehen hat → nichts.
  Wird ein schon gebuchter Eintrag später in helloCash storniert, erscheint ein Hinweis (Storno von Hand).

Jeder Eintrag höchstens einmal (hellocash_verknuepfungen bereich „kassenbuch“, hellocash_id = id).
Saldo-Kontrolle: Stand der Ladenkasse in RechnungsFee (Konten → Anfangsbestand) gegen den Saldo des
helloCash-Kassenbuchs am Tag des letzten gebuchten Z-Bons.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from database.models import HelloCashVerknuepfung, Journaleintrag, Kategorie, Konto
from utils.hellocash_zbon import CENT, Offen, _euro, _geld, _t, _tag, zuordnung_lesen

BEREICH = "kassenbuch"


def ladenkasse(db: Session, unt) -> Konto:
    """Das Konto der Ladenkasse: das eine Konto der Kontoart „kasse“ in der Zuordnung der Zahlungsarten."""
    ids = set(zuordnung_lesen(unt).values()) - {0}
    kassen = [k for k in db.query(Konto).filter(Konto.id.in_(ids)).all() if k.aktiv and k.kontoart == "kasse"] if ids else []
    if len(kassen) != 1:
        raise Offen("Die Ladenkasse ist nicht eindeutig: Ordne unter POS → Kassensystem die Zahlungsart „Bar“ "
                    "genau einem Konto der Kontoart „Kasse“ zu.")
    return kassen[0]


def _kategorie(db: Session, name: str) -> Kategorie:
    kat = db.query(Kategorie).filter(Kategorie.name == name).first()
    if kat is None:
        raise Offen(f"Kategorie „{name}“ fehlt.")
    return kat


def _buchen(db: Session, datum: date, text: str, art: str, betrag: Decimal, kat: Kategorie,
            zahlungsart: str, konto_id: int | None, gruppe_id: int | None = None) -> Journaleintrag:
    from api.journal import _felder_aus_data, _naechste_belegnr
    from api.schemas import JournalEintragCreate
    from utils.signatur import signatur_journaleintrag

    daten = JournalEintragCreate.model_construct(
        datum=datum, beschreibung=text[:255], kategorie_id=kat.id, kunde_id=None, lieferant_id=None,
        zahlungsart=zahlungsart, konto_id=konto_id, art=art, brutto_betrag=betrag, ust_satz=Decimal("0"),
        vorsteuerabzug=False, externe_belegnr=None, km_anzahl=None, ist_ig_erwerb=False, ust_sonderfall=None)
    e = Journaleintrag(belegnr=_naechste_belegnr(db, datum), immutable=True, gruppe_id=gruppe_id,
                       **_felder_aus_data(daten, db))
    e.signatur = signatur_journaleintrag(e)
    db.add(e)
    db.flush()
    return e


def eintrag_buchen(db: Session, kasse: Konto, k: dict) -> tuple[list[Journaleintrag], str | None]:
    """Buchungen zu einem Kassenbuch-Eintrag; (leer, Grund) = bewusst nicht gebucht."""
    from api.journal import _get_bar_kassenstand
    from database.seed import GELDTRANSIT_NAME

    typ, art = _t(k.get("type")), _t(k.get("business_type"))
    betrag = abs(_geld(k.get("gross")))
    datum = _tag(k.get("created_at")) or date.today()
    text = _t(k.get("description"))
    nummer = _t(k.get("number"))
    if betrag == 0:
        return [], "Betrag 0"
    if typ not in ("deposit", "take_out"):
        return [], f"unbekannte Art „{typ}“"
    if abs(_geld(k.get("tax"))) > 0:
        return [], ("Entnahme mit Umsatzsteuer – vermutlich eine Ausgabe direkt aus der Kasse. Bitte im Journal "
                    "mit der passenden Kategorie von der Ladenkasse buchen")
    titel = f"helloCash Kassenbuch {nummer}" + (f": {text}" if text else "")
    if art == "business":
        gt = _kategorie(db, GELDTRANSIT_NAME)
        if typ == "take_out":   # Ladenkasse → Handkasse
            a = _buchen(db, datum, f"{titel} (an Handkasse)", "Ausgabe", betrag, gt, "Kasse", kasse.id)
            b = _buchen(db, datum, f"{titel} (aus Ladenkasse)", "Einnahme", betrag, gt, "Bar", None, a.id)
        else:                   # Handkasse → Ladenkasse (z. B. Wechselgeld)
            if betrag > _get_bar_kassenstand(db):
                raise Offen(f"Die Handkasse reicht für die Einlage von {_euro(betrag)} in die Ladenkasse nicht aus. "
                            "Prüfe den Kassenstand der Handkasse.")
            a = _buchen(db, datum, f"{titel} (aus Handkasse)", "Einnahme", betrag, gt, "Kasse", kasse.id)
            b = _buchen(db, datum, f"{titel} (an Ladenkasse)", "Ausgabe", betrag, gt, "Bar", None, a.id)
        return [a, b], None
    if art == "private":
        if typ == "take_out":
            return [_buchen(db, datum, titel, "Ausgabe", betrag, _kategorie(db, "Privatentnahme"), "Kasse", kasse.id)], None
        return [_buchen(db, datum, titel, "Einnahme", betrag, _kategorie(db, "Privateinlage"), "Kasse", kasse.id)], None
    if art == "tip_employee":
        return [], "Trinkgeld der Mitarbeiter – bitte von Hand buchen"
    return [], f"unbekannte Art „{art or 'ohne Angabe'}“ – bitte von Hand buchen"


def kassenbuch_buchen(db: Session, token: str, unt, ab: date, heute: date) -> dict:
    """Selbst erfasste Kassenbuch-Einträge ab `ab` buchen. Ergebnis wie beim Z-Bon (art „kassenbuch“)."""
    from utils import hellocash

    erg: dict = {"gebucht": [], "offen": [], "hinweise": []}
    vorhanden = {v.hellocash_id: v for v in db.query(HelloCashVerknuepfung).filter_by(bereich=BEREICH)}
    eintraege = [k for k in hellocash.kassenbuch(token, ab.isoformat(), heute.isoformat())
                 if not k.get("system_entry") and _t(k.get("mode") or "default") == "default"]
    if not eintraege:
        return erg
    try:
        kasse = ladenkasse(db, unt)
    except Offen as e:
        erg["hinweise"].append(str(e))
        return erg
    for k in sorted(eintraege, key=lambda x: (_t(x.get("created_at")), _t(x.get("id")))):
        kid = _t(k.get("id"))
        datum = _tag(k.get("created_at")) or heute
        if not kid or datum < ab:
            continue
        nummer = _t(k.get("number"))
        eintrag = {"art": "kassenbuch", "nummer": nummer, "datum": datum.isoformat(),
                   "betrag": str(abs(_geld(k.get("gross"))))}
        v = vorhanden.get(kid)
        if v is not None:
            stand = json.loads(v.abgleich_stand or "{}")
            if k.get("cancelled") and stand.get("buchungen") and not stand.get("storno_gemeldet"):
                belege = ", ".join(e.belegnr for e in db.query(Journaleintrag).filter(
                    Journaleintrag.id.in_(stand["buchungen"])))
                erg["hinweise"].append(f"Kassenbuch-Eintrag {nummer} vom {datum.strftime('%d.%m.%Y')} wurde in helloCash "
                                       f"storniert. Bitte die Buchungen {belege} im Journal stornieren.")
                stand["storno_gemeldet"] = True
                v.abgleich_stand = json.dumps(stand)
            continue
        if k.get("cancelled"):
            buchungen, grund = [], None   # vor dem ersten Lesen storniert: nichts zu buchen
        else:
            try:
                with db.begin_nested():
                    buchungen, grund = eintrag_buchen(db, kasse, k)
            except Offen as e:
                erg["offen"].append({**eintrag, "grund": str(e)})
                continue
        v = HelloCashVerknuepfung(bereich=BEREICH, hellocash_id=kid, ziel_id=buchungen[0].id if buchungen else 0,
                                  hellocash_nummer=nummer[:40] or None)
        v.abgleich_stand = json.dumps({"datum": datum.isoformat(), "buchungen": [e.id for e in buchungen],
                                       "nicht_gebucht": grund, "storniert": bool(k.get("cancelled"))}, ensure_ascii=False)
        db.add(v)
        db.flush()
        if buchungen:
            erg["gebucht"].append({**eintrag, "buchungen": len(buchungen), "hinweise": []})
        elif grund:
            erg["hinweise"].append(f"Kassenbuch-Eintrag {nummer} vom {datum.strftime('%d.%m.%Y')} "
                                   f"({_euro(abs(_geld(k.get('gross'))))}) nicht gebucht: {grund}.")
    return erg


def saldo_kontrolle(db: Session, token: str, unt, ab: date) -> str | None:
    """Hinweis, wenn der Stand der Ladenkasse in RechnungsFee vom helloCash-Kassensaldo abweicht.
    Verglichen wird am Tag des letzten gebuchten Z-Bons (danach fehlen in RechnungsFee noch Umsätze)."""
    from utils import hellocash
    from utils.kontostaende import kontostaende

    tage = [json.loads(v.abgleich_stand or "{}").get("datum")
            for v in db.query(HelloCashVerknuepfung).filter_by(bereich="zbon")]
    tage = [date.fromisoformat(t) for t in tage if t]
    if not tage:
        return None
    try:
        kasse = ladenkasse(db, unt)
    except Offen:
        return None
    stichtag = max(tage)
    hc = hellocash.kassensaldo(token, stichtag.isoformat())
    if hc is None:
        return None
    stand = next((s for s in kontostaende(db, stichtag) if s["konto_id"] == kasse.id), None)
    if stand is None or stand["saldo"] is None:
        vortag = ab - timedelta(days=1)
        try:
            vorschlag = hellocash.kassensaldo(token, vortag.isoformat())
        except hellocash.HelloCashFehler:
            vorschlag = None
        # Das Feld für den Anfangsbestand gibt es erst mit eingeschalteten Kontoständen (Migration 226)
        wo = (f"Einstellungen → Konten → „{kasse.name}“" if getattr(unt, "kontostaende_aktiv", False) else
              f"schalte dafür unter Einstellungen → Unternehmen → Funktionen „Kontostände der Bank- und "
              f"Zahlungskonten“ ein und trag ihn bei „{kasse.name}“ ein")
        return (f"Für die Kontrolle des Kassenstands fehlt der Anfangsbestand der Ladenkasse ({wo})."
                + (f" Laut helloCash lag er am {vortag.strftime('%d.%m.%Y')} bei {_euro(Decimal(vorschlag))}, "
                   f"Stichtag {ab.strftime('%d.%m.%Y')}." if vorschlag is not None else ""))
    rf, hc_d = Decimal(stand["saldo"]).quantize(CENT), Decimal(hc)
    if abs(rf - hc_d) <= CENT / 2:
        return None
    return (f"Kassenstand der Ladenkasse am {stichtag.strftime('%d.%m.%Y')}: laut helloCash {_euro(hc_d)}, laut "
            f"RechnungsFee {_euro(rf)} (Differenz {_euro(rf - hc_d)}). Prüfe offene Z-Bons, Kassenbuch-Einträge und den "
            f"Anfangsbestand der Ladenkasse.")
