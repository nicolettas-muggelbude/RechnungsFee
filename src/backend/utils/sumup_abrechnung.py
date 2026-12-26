"""
Migration 243: SumUp-Auszahlungen buchen.

SumUp liefert je Kartenzahlung einen Eintrag (type PAYOUT): amount = ausgezahlter Betrag (netto,
schon ohne Gebühr), fee = Gebühr; die Einträge einer Auszahlung haben dieselbe reference (geprüft an
echten Daten Dezember 2026: amount + fee = runder Verkaufsbetrag, ca. 0,9 %, wöchentliche Auszahlung).

Je Auszahlung (reference) vom SumUp-Konto: Σ fee als Ausgabe „Bankgebühren“ (ohne Vorsteuer), Σ amount
als „Geldtransit“. Umsatz = Σ (amount + fee) ist schon über den Z-Bon gebucht. Abzüge
(REFUND_/CHARGE_BACK_/DD_RETURN_/BALANCE_DEDUCTION) mindern die Auszahlung, werden aber nicht als
Einnahmeminderung gebucht (Steuersatz unbekannt) – Hinweis. Nur Auszahlungen, deren Einträge alle
SUCCESSFUL sind. Jede Auszahlung höchstens einmal (zahlungsdienstleister_abrechnungen, anbieter sumup).
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from database.models import Konto, Unternehmen, ZahlungsdienstleisterAbrechnung
from utils.mollie_abrechnung import (CENT, Offen, _buchen, _euro, _heute, _kategorie,
                                      _offene_bank_tx_vorbelegen)

ANBIETER = "sumup"
VORLAUF_TAGE = 14   # Abruf ab der letzten gebuchten Auszahlung minus Vorlauf (spät gemeldete Einträge)


def _geld(wert) -> Decimal:
    try:
        return Decimal(str(wert if wert is not None else 0)).quantize(CENT, ROUND_HALF_UP)
    except ArithmeticError:
        return Decimal("0.00")


def gruppieren(eintraege: list[dict]) -> list[dict]:
    """Einträge je Auszahlung (reference, sonst Datum) mit Summen."""
    gruppen: dict[str, list[dict]] = defaultdict(list)
    for e in eintraege:
        gruppen[str(e.get("reference") or f"datum:{e.get('date')}")].append(e)
    ergebnis = []
    for ref, es in gruppen.items():
        umsatz = gebuehren = abzuege = Decimal("0.00")
        for e in es:
            betrag, fee = _geld(e.get("amount")), _geld(e.get("fee"))
            gebuehren += fee
            if str(e.get("type") or "PAYOUT") == "PAYOUT":
                umsatz += betrag + fee
            else:
                abzuege += abs(betrag)
        auszahlung = sum((_geld(e.get("amount")) if str(e.get("type") or "PAYOUT") == "PAYOUT"
                          else -abs(_geld(e.get("amount"))) for e in es), Decimal("0.00"))
        ergebnis.append({
            "referenz": ref, "eintraege": es,
            "datum": max(date.fromisoformat(str(e.get("date"))[:10]) for e in es),
            "erfolgreich": all(str(e.get("status") or "") == "SUCCESSFUL" for e in es),
            "umsatz": umsatz, "gebuehren": gebuehren, "abzuege": abzuege, "auszahlung": auszahlung,
            "waehrung": {str(e.get("currency") or "EUR") for e in es},
        })
    return sorted(ergebnis, key=lambda g: g["datum"])


def auszahlung_buchen(db: Session, konto: Konto, g: dict) -> tuple[list, list[str]]:
    from database.seed import GELDTRANSIT_NAME

    if g["waehrung"] != {"EUR"}:
        raise Offen("Auszahlung nicht in Euro – bitte von Hand buchen.")
    if g["auszahlung"] <= 0:
        raise Offen("Abzüge übersteigen die Auszahlung – bitte von Hand buchen.")
    ref = g["referenz"] if not g["referenz"].startswith("datum:") else ""
    text = f"SumUp Auszahlung {ref or g['datum'].strftime('%d.%m.%Y')}"
    buchungen, hinweise = [], []
    if g["gebuehren"] > 0:
        buchungen.append(_buchen(db, g["datum"], f"{text}: Gebühren", g["gebuehren"],
                                 _kategorie(db, "Bankgebühren"), konto, ref))
    buchungen.append(_buchen(db, g["datum"], f"{text}: Auszahlung an Bank", g["auszahlung"],
                             _kategorie(db, GELDTRANSIT_NAME), konto, ref))
    if g["abzuege"] > 0:
        hinweise.append(f"{_euro(g['abzuege'])} Abzüge (Rückerstattung/Rückbuchung) nicht gebucht. Wurden sie nicht "
                        f"schon an der Kasse storniert, bitte als Minderung der Einnahme von Hand buchen.")
    return buchungen, hinweise


def auszahlungen_buchen(db: Session, token: str) -> dict:
    """Neue SumUp-Auszahlungen ab `unternehmen.sumup_ab` buchen. Commit beim Aufrufer."""
    from utils import sumup

    unt = db.query(Unternehmen).first()
    erg: dict = {"gebucht": [], "offen": [], "hinweise": []}
    ab = unt.sumup_ab
    if ab is None:
        return erg
    konto = db.get(Konto, unt.sumup_konto_id) if unt.sumup_konto_id else None
    if konto is None or not konto.aktiv or konto.kontoart != "zahlungsdienstleister":
        erg["hinweise"].append("Wähle unter Einstellungen → Unternehmen → POS → SumUp das Konto des Zahlungsdienstleisters.")
        return erg
    if not unt.sumup_haendler:
        unt.sumup_haendler = sumup.haendlernummer(token)[:20]
    vorhanden = db.query(ZahlungsdienstleisterAbrechnung).filter_by(anbieter=ANBIETER).all()
    erledigt = {a.abrechnung_id for a in vorhanden}
    von = ab
    if vorhanden:
        von = max(ab, max(a.datum for a in vorhanden) - timedelta(days=VORLAUF_TAGE))
    heute = _heute()
    if von > heute:
        return erg
    for g in gruppieren(sumup.auszahlungen(token, unt.sumup_haendler, von.isoformat(), heute.isoformat())):
        if g["referenz"] in erledigt or g["datum"] < ab:
            continue
        eintrag = {"referenz": g["referenz"] if not g["referenz"].startswith("datum:") else g["datum"].isoformat(),
                   "datum": g["datum"].isoformat(), "betrag": str(g["auszahlung"])}
        if not g["erfolgreich"]:
            continue   # fehlgeschlagene Auszahlung: SumUp zahlt erneut aus
        try:
            with db.begin_nested():
                buchungen, hinweise = auszahlung_buchen(db, konto, g)
                a = ZahlungsdienstleisterAbrechnung(
                    anbieter=ANBIETER, abrechnung_id=g["referenz"][:60],
                    referenz=(g["referenz"] if not g["referenz"].startswith("datum:") else None),
                    datum=g["datum"], betrag=g["auszahlung"], gebuehren=g["gebuehren"],
                    journal_ids=json.dumps([e.id for e in buchungen]),
                    hinweise=json.dumps(hinweise, ensure_ascii=False) if hinweise else None)
                db.add(a)
                db.flush()
                _offene_bank_tx_vorbelegen(db, a)
        except Offen as e:
            erg["offen"].append({**eintrag, "grund": str(e)})
            continue
        erg["gebucht"].append({**eintrag, "umsatz": str(g["umsatz"]), "abzuege": str(g["abzuege"]),
                               "gebuehren": str(g["gebuehren"]), "buchungen": len(buchungen), "hinweise": hinweise})
    return erg
