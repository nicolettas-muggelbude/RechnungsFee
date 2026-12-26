"""
Migration 242: Mollie-Abrechnungen (Settlements) buchen.

Die Umsätze selbst sind schon gebucht (Z-Bon aus helloCash bzw. Rechnungszahlung) und liegen auf dem
Konto des Zahlungsdienstleisters. Je ausgezahlter Abrechnung bucht RechnungsFee vom Mollie-Konto:

- Gebühren: Ausgabe „Bankgebühren“ (Summe der costs[].amountGross aller Perioden), ohne Vorsteuer.
  Weist Mollie Umsatzsteuer aus, gibt es einen Hinweis (Abzug mit dem Steuerbüro klären).
- Auszahlung: Ausgabe „Geldtransit“ über den ausgezahlten Betrag. Die Gegenseite entsteht im
  Bank-Abgleich, wenn der Zahlungseingang von Mollie als Umbuchung gebucht wird.

Danach steht das Mollie-Konto für diese Abrechnung auf null. Jede Abrechnung höchstens einmal
(zahlungsdienstleister_abrechnungen). Passt die Abrechnung nicht zusammen (Umsatz − Gebühren ≠
Auszahlung), bleibt sie offen – nie raten.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy.orm import Session

from database.models import Journaleintrag, Kategorie, Konto, Unternehmen, ZahlungsdienstleisterAbrechnung

CENT = Decimal("0.01")
ANBIETER = "mollie"
TOLERANZ = Decimal("0.02")   # Mollie rechnet Perioden mit 4 Nachkommastellen


class Offen(Exception):
    pass


def _heute() -> date:
    return date.today()


def _betrag(obj: Any) -> Decimal:
    if not isinstance(obj, dict):
        return Decimal("0")
    try:
        return Decimal(str(obj.get("value") or "0"))
    except ArithmeticError:
        return Decimal("0")


def _tag(wert: Any) -> date | None:
    try:
        return datetime.fromisoformat(str(wert).replace("Z", "+00:00")).astimezone().date()
    except (TypeError, ValueError):
        return None


def _euro(b: Decimal) -> str:
    return f"{b:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


def summen(abrechnung: dict) -> dict:
    """Umsatz, Gebühren (brutto), davon ausgewiesene USt und Auszahlung einer Abrechnung."""
    umsatz = abzuege = gebuehren = ust = Decimal("0")
    for monate in (abrechnung.get("periods") or {}).values():
        for periode in (monate or {}).values():
            for r in (periode or {}).get("revenue") or []:
                # Rückerstattungen/Rückbuchungen stehen als Minusbeträge im Umsatz – im Dashboard „Abzüge“
                b = _betrag(r.get("amountGross"))
                if b < 0:
                    abzuege -= b
                else:
                    umsatz += b
            for c in (periode or {}).get("costs") or []:
                gebuehren += _betrag(c.get("amountGross"))
                ust += _betrag(c.get("amountVat"))
    return {"umsatz": umsatz.quantize(CENT, ROUND_HALF_UP), "abzuege": abzuege.quantize(CENT, ROUND_HALF_UP),
            "gebuehren": gebuehren.quantize(CENT, ROUND_HALF_UP),
            "ust": ust.quantize(CENT, ROUND_HALF_UP), "auszahlung": _betrag(abrechnung.get("amount")).quantize(CENT)}


def _kategorie(db: Session, name: str) -> Kategorie:
    kat = db.query(Kategorie).filter(Kategorie.name == name, Kategorie.aktiv == True).first()  # noqa: E712
    if kat is None:
        raise Offen(f"Kategorie „{name}“ fehlt oder ist ausgeblendet.")
    return kat


def _buchen(db: Session, datum: date, text: str, betrag: Decimal, kat: Kategorie, konto: Konto,
            referenz: str) -> Journaleintrag:
    from api.journal import _felder_aus_data, _naechste_belegnr
    from api.schemas import JournalEintragCreate
    from utils.signatur import signatur_journaleintrag

    daten = JournalEintragCreate.model_construct(
        datum=datum, beschreibung=text, kategorie_id=kat.id, kunde_id=None, lieferant_id=None,
        zahlungsart="PayPal", konto_id=konto.id, art="Ausgabe", brutto_betrag=betrag, ust_satz=Decimal("0"),
        vorsteuerabzug=False, externe_belegnr=referenz[:50] or None, km_anzahl=None, ist_ig_erwerb=False,
        ust_sonderfall=None,
    )
    e = Journaleintrag(belegnr=_naechste_belegnr(db, datum), immutable=True, **_felder_aus_data(daten, db))
    e.signatur = signatur_journaleintrag(e)
    db.add(e)
    db.flush()
    return e


def abrechnung_buchen(db: Session, konto: Konto, s: dict) -> tuple[list[Journaleintrag], list[str], dict]:
    from database.seed import GELDTRANSIT_NAME

    if str(s.get("status")) != "paidout":
        raise Offen("Die Abrechnung ist noch nicht ausgezahlt.")
    if (s.get("amount") or {}).get("currency", "EUR") != "EUR":
        raise Offen("Abrechnung nicht in Euro – bitte von Hand buchen.")
    z = summen(s)
    if abs(z["umsatz"] - z["abzuege"] - z["gebuehren"] - z["auszahlung"]) > TOLERANZ:
        raise Offen(f"Die Abrechnung passt nicht zusammen (Umsatz {_euro(z['umsatz'])}, Abzüge "
                    f"{_euro(z['abzuege'])}, Gebühren "
                    f"{_euro(z['gebuehren'])}, Auszahlung {_euro(z['auszahlung'])}). Bitte von Hand buchen.")
    if z["auszahlung"] < 0 or z["gebuehren"] < 0:
        raise Offen("Negative Auszahlung oder Gebühren (z. B. Rückbuchungen) – bitte von Hand buchen.")
    datum = _tag(s.get("settledAt") or s.get("createdAt")) or _heute()
    ref = str(s.get("reference") or s.get("id") or "")
    hinweise = []
    buchungen = []
    if z["gebuehren"] > 0:
        buchungen.append(_buchen(db, datum, f"Mollie Abrechnung {ref}: Gebühren", z["gebuehren"],
                                 _kategorie(db, "Bankgebühren"), konto, ref))
        if z["ust"] > 0:
            hinweise.append(f"Mollie weist {_euro(z['ust'])} Umsatzsteuer auf den Gebühren aus. Gebucht ohne "
                            f"Vorsteuer – bitte mit dem Steuerbüro klären.")
    if z["auszahlung"] > 0:
        buchungen.append(_buchen(db, datum, f"Mollie Abrechnung {ref}: Auszahlung an Bank", z["auszahlung"],
                                 _kategorie(db, GELDTRANSIT_NAME), konto, ref))
    return buchungen, hinweise, {**z, "datum": datum, "referenz": ref}


def abrechnungen_buchen(db: Session, token: str) -> dict:
    """Neue ausgezahlte Abrechnungen ab `unternehmen.mollie_ab` buchen. Commit beim Aufrufer."""
    from utils import mollie

    unt = db.query(Unternehmen).first()
    erg: dict = {"gebucht": [], "offen": [], "hinweise": []}
    ab = unt.mollie_ab
    if ab is None:
        return erg
    konto = db.get(Konto, unt.mollie_konto_id) if unt.mollie_konto_id else None
    if konto is None or not konto.aktiv or konto.kontoart != "zahlungsdienstleister":
        erg["hinweise"].append("Wähle unter Kassensystem → Mollie das Konto des Zahlungsdienstleisters.")
        return erg
    erledigt = {a.abrechnung_id for a in db.query(ZahlungsdienstleisterAbrechnung).filter_by(anbieter=ANBIETER)}
    liste = mollie.abrechnungen(token, bis_erstellt=(ab - timedelta(days=31)).isoformat())
    neue = [s for s in liste if s.get("id") and s["id"] not in erledigt and str(s.get("status")) == "paidout"
            and (_tag(s.get("settledAt") or s.get("createdAt")) or _heute()) >= ab]
    neue.sort(key=lambda s: str(s.get("settledAt") or s.get("createdAt") or ""))
    for kurz in neue:
        eintrag = {"referenz": str(kurz.get("reference") or kurz["id"]),
                   "datum": (_tag(kurz.get("settledAt") or kurz.get("createdAt")) or _heute()).isoformat(),
                   "betrag": str(_betrag(kurz.get("amount")).quantize(CENT))}
        try:
            s = kurz if kurz.get("periods") else mollie.abrechnung(token, kurz["id"])
            with db.begin_nested():
                buchungen, hinweise, z = abrechnung_buchen(db, konto, s)
                db.add(ZahlungsdienstleisterAbrechnung(
                    anbieter=ANBIETER, abrechnung_id=s["id"], referenz=z["referenz"][:60], datum=z["datum"],
                    betrag=z["auszahlung"], gebuehren=z["gebuehren"],
                    journal_ids=json.dumps([e.id for e in buchungen]),
                    hinweise=json.dumps(hinweise, ensure_ascii=False) if hinweise else None))
                db.flush()
        except Offen as e:
            erg["offen"].append({**eintrag, "grund": str(e)})
            continue
        except mollie.MollieFehler as e:
            erg["offen"].append({**eintrag, "grund": f"Mollie nicht lesbar ({e}). Neuer Versuch beim nächsten Abruf."})
            continue
        erg["gebucht"].append({**eintrag, "datum": z["datum"].isoformat(), "umsatz": str(z["umsatz"]), "abzuege": str(z["abzuege"]),
                               "gebuehren": str(z["gebuehren"]), "betrag": str(z["auszahlung"]),
                               "buchungen": len(buchungen), "hinweise": hinweise})
    return erg
