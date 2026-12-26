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


RUECK_METHODEN = ("refund", "chargeback")   # Minderung der Einnahme, nicht automatisch buchbar


def summen(abrechnung: dict) -> dict:
    """Umsatz, Abzüge, Gebühren (brutto), ausgewiesene USt und Auszahlung einer Abrechnung.

    Minusposten im Umsatz heißen im Dashboard „Abzüge“. Darunter sind „Application Fees“ – Gebühren,
    die eine über Mollie angeschlossene App einbehält (z. B. helloCash, 0,89 % je Kartenzahlung) – und
    Rückerstattungen/Rückbuchungen (method refund/chargeback). Die eigentlichen Mollie-Gebühren
    stehen unter costs."""
    umsatz = abzuege = app = rueck = gebuehren = ust = Decimal("0")
    for monate in (abrechnung.get("periods") or {}).values():
        for periode in (monate or {}).values():
            for r in (periode or {}).get("revenue") or []:
                b = _betrag(r.get("amountGross"))
                if b >= 0:
                    umsatz += b
                    continue
                abzuege -= b
                if str(r.get("method") or "") in RUECK_METHODEN:
                    rueck -= b
                else:
                    app -= b
                    ust += _betrag(r.get("amountVat"))
            for c in (periode or {}).get("costs") or []:
                gebuehren += _betrag(c.get("amountGross"))
                ust += _betrag(c.get("amountVat"))
    q = lambda b: b.quantize(CENT, ROUND_HALF_UP)  # noqa: E731
    return {"umsatz": q(umsatz), "abzuege": q(abzuege), "app_gebuehren": q(app), "rueckerstattungen": q(rueck),
            "gebuehren": q(gebuehren), "ust": q(ust), "auszahlung": _betrag(abrechnung.get("amount")).quantize(CENT)}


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
    if z["app_gebuehren"] > 0:
        # z. B. helloCash: Transaktionsgebühr je Kartenzahlung, von Mollie einbehalten
        buchungen.append(_buchen(db, datum, f"Mollie Abrechnung {ref}: Application Fees (Gebühr der Kassen-App)",
                                 z["app_gebuehren"], _kategorie(db, "Bankgebühren"), konto, ref))
    if z["ust"] > 0:
        hinweise.append(f"Mollie weist {_euro(z['ust'])} Umsatzsteuer auf den Gebühren aus. Gebucht ohne "
                        f"Vorsteuer – bitte mit dem Steuerbüro klären.")
    if z["rueckerstattungen"] > 0:
        hinweise.append(f"{_euro(z['rueckerstattungen'])} Rückerstattungen/Rückbuchungen nicht gebucht. Wurden sie nicht "
                        f"schon an der Kasse storniert, bitte als Minderung der Einnahme von Hand buchen.")
    if z["auszahlung"] > 0:
        buchungen.append(_buchen(db, datum, f"Mollie Abrechnung {ref}: Auszahlung an Bank", z["auszahlung"],
                                 _kategorie(db, GELDTRANSIT_NAME), konto, ref))
    return buchungen, hinweise, {**z, "datum": datum, "referenz": ref}


# ── Bankseite: Zahlungseingang der Auszahlung erkennen ─────────────────────────────────────────

BANK_TAGE = 10   # Auszahlung kommt meist 1–3 Bankarbeitstage nach der Abrechnung


def _norm(s: str) -> str:
    return "".join(z for z in (s or "").upper() if z.isalnum())


STICHWORT = {"mollie": "MOLLIE", "sumup": "SUMUP"}   # Name des Anbieters im Kontoauszug


def abrechnung_zur_bank_tx(db: Session, tx) -> ZahlungsdienstleisterAbrechnung | None:
    """Gebuchte Abrechnung (Mollie, SumUp), zu der dieser Zahlungseingang gehört: gleicher Betrag,
    höchstens BANK_TAGE entfernt und entweder die Referenz der Abrechnung im Verwendungszweck (ohne
    Punkte/Leerzeichen verglichen) oder der Name des Anbieters bei genau einer passenden Abrechnung."""
    if tx is None or tx.betrag is None or tx.betrag <= 0 or tx.datum is None:
        return None
    text = _norm(" ".join(t for t in (tx.verwendungszweck, tx.buchungstext, tx.partner_name) if t))
    if not text:
        return None
    kandidaten = (db.query(ZahlungsdienstleisterAbrechnung)
                  .filter(ZahlungsdienstleisterAbrechnung.betrag == tx.betrag,
                          ZahlungsdienstleisterAbrechnung.datum >= tx.datum - timedelta(days=BANK_TAGE),
                          ZahlungsdienstleisterAbrechnung.datum <= tx.datum + timedelta(days=BANK_TAGE))
                  .all())
    treffer = [a for a in kandidaten if a.referenz and len(_norm(a.referenz)) >= 6 and _norm(a.referenz) in text]
    if len(treffer) == 1:
        return treffer[0]
    if treffer:
        return None
    nach_name = [a for a in kandidaten if STICHWORT.get(a.anbieter, "\0") in text]
    return nach_name[0] if len(nach_name) == 1 else None


def bank_tx_vorbelegen(db: Session, tx) -> bool:
    """Noch nicht gebuchten Zahlungseingang einer Auszahlung als Umbuchung (Geldtransit) vorbelegen.
    Eine von Hand gewählte Kategorie bleibt unangetastet."""
    from database.seed import GELDTRANSIT_NAME
    if tx.journal_id or tx.kategorie_id or getattr(tx, "user_ueberschrieben", False):
        return False
    if abrechnung_zur_bank_tx(db, tx) is None:
        return False
    kat = db.query(Kategorie).filter(Kategorie.name == GELDTRANSIT_NAME, Kategorie.kontenart == "Neutral").first()
    if kat is None:
        return False
    tx.kategorie_id = kat.id
    tx.ist_geschaeftlich = True
    tx.ignoriert = False
    return True


def _offene_bank_tx_vorbelegen(db: Session, a: ZahlungsdienstleisterAbrechnung) -> None:
    from database.models import BankTransaktion
    for tx in (db.query(BankTransaktion)
               .filter(BankTransaktion.journal_id.is_(None), BankTransaktion.betrag == a.betrag,
                       BankTransaktion.datum >= a.datum - timedelta(days=BANK_TAGE),
                       BankTransaktion.datum <= a.datum + timedelta(days=BANK_TAGE))
               .all()):
        bank_tx_vorbelegen(db, tx)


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
        erg["hinweise"].append("Wähle unter Einstellungen → Unternehmen → POS → Mollie das Konto des Zahlungsdienstleisters.")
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
                eintrag_db = ZahlungsdienstleisterAbrechnung(
                    anbieter=ANBIETER, abrechnung_id=s["id"], referenz=z["referenz"][:60], datum=z["datum"],
                    betrag=z["auszahlung"], gebuehren=z["gebuehren"] + z["app_gebuehren"],
                    journal_ids=json.dumps([e.id for e in buchungen]),
                    hinweise=json.dumps(hinweise, ensure_ascii=False) if hinweise else None)
                db.add(eintrag_db)
                db.flush()
                # schon importierter Zahlungseingang auf der Bank → als Umbuchung vorbelegen
                _offene_bank_tx_vorbelegen(db, eintrag_db)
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
