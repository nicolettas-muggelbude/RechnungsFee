"""
Issue #670: Kontostände und Kontoblätter der Zahlungskonten (Bank, Zahlungsdienstleister,
Kassensystem). Die Barkasse hat ihren eigenen Kassenbestand (Tagesabschluss) und gehört nicht dazu.

Zuordnung einer Buchung zu einem Konto (nur in der Auswertung, versiegelte Zeilen bleiben
unverändert – entschieden 2026-12-10):
- `journal.konto_id` gesetzt und Zahlungsart passt zu einem Zahlungskonto → dieses Konto
- sonst über die Zahlungsart: Bank/Karte → Standard-Bankkonto (sonst das einzige Bankkonto),
  PayPal → einziger Zahlungsdienstleister, Kasse → einziges Kassensystem
- mehrdeutig (mehrere Konten derselben Art ohne Standard) → nicht zugeordnet, wird gezählt

Saldo = Anfangsbestand (Stand zu Beginn des Stichtags) + Einnahmen − Ausgaben ab dem Stichtag,
dieselbe Rechnung wie der Kassenstand der Barkasse (journal.py::_get_bar_kassenstand).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from database.models import Journaleintrag, Kategorie, Konto
from utils.storno_kette import ist_storno, storno_bezug

# Zahlungsarten, die über ein Zahlungskonto laufen, und die Kontoart dazu
ZAHLUNGSART_KONTOART = {
    "Bank": "bank",
    "Karte": "bank",
    "PayPal": "zahlungsdienstleister",
    "Kasse": "kasse",
}


def zahlungskonto_pruefen(db: Session, zahlungsart: str, konto_id: Optional[int]) -> Optional[int]:
    """Beim Buchen gewähltes Konto: muss aktiv sein und zur Zahlungsart passen (Bank/Karte → Bankkonto,
    PayPal → Zahlungsdienstleister, Kasse → Kassensystem). Andere Zahlungsarten (Bar, Privat, Keine)
    haben kein Konto → None. Falsches Konto → HTTP 422."""
    from fastapi import HTTPException

    art = ZAHLUNGSART_KONTOART.get(zahlungsart or "")
    if konto_id is None or art is None:
        return None
    konto = db.query(Konto).filter(Konto.id == konto_id).first()
    if not konto or not konto.aktiv or konto.kontoart != art:
        raise HTTPException(status_code=422, detail="Das gewählte Konto passt nicht zur Zahlungsart.")
    return konto.id


def standardkonten(db: Session) -> dict[str, Optional[int]]:
    """Konto je Zahlungsart für Buchungen ohne konto_id (None = mehrdeutig oder keins)."""
    konten = db.query(Konto).filter(Konto.aktiv == True).all()  # noqa: E712
    je_art: dict[str, list[Konto]] = {}
    for k in konten:
        je_art.setdefault(k.kontoart, []).append(k)

    def eindeutig(kontoart: str) -> Optional[int]:
        liste = je_art.get(kontoart, [])
        if kontoart == "bank":
            standard = [k for k in liste if k.ist_standard]
            if standard:
                return standard[0].id
        return liste[0].id if len(liste) == 1 else None

    return {za: eindeutig(art) for za, art in ZAHLUNGSART_KONTOART.items()}


def konto_der_buchung(e: Journaleintrag, standard: dict[str, Optional[int]],
                      kontoarten: dict[int, str],
                      originale: Optional[dict[tuple[int, str], Journaleintrag]] = None) -> Optional[int]:
    """Zahlungskonto einer Buchung oder None (keine Kontobewegung bzw. nicht zuordenbar).
    Stornos ohne eigenes Konto (vor dem Fix angelegt) folgen der aufgehobenen Buchung."""
    art = ZAHLUNGSART_KONTOART.get(e.zahlungsart or "")
    if art is None:
        return None
    if e.konto_id and kontoarten.get(e.konto_id) == art:
        return e.konto_id
    if originale is not None and not e.konto_id and ist_storno(e):
        o = originale.get((e.gruppe_id, storno_bezug(e.beschreibung) or ""))
        if o is not None and o is not e and o.zahlungsart == e.zahlungsart:
            return konto_der_buchung(o, standard, kontoarten)
    return standard.get(e.zahlungsart)


def _originale(buchungen: list[Journaleintrag]) -> dict[tuple[int, str], Journaleintrag]:
    """(Wurzel-id, Belegnr.) → Buchung, um ein Storno seiner aufgehobenen Buchung zuzuordnen."""
    return {(e.gruppe_id or e.id, e.belegnr): e for e in buchungen if e.belegnr and not ist_storno(e)}


def _betrag(e: Journaleintrag) -> Decimal:
    b = Decimal(str(e.brutto_betrag or 0))
    return b if e.art == "Einnahme" else -b


def _buchungen(db: Session) -> list[Journaleintrag]:
    return (db.query(Journaleintrag)
            .filter(Journaleintrag.zahlungsart.in_(list(ZAHLUNGSART_KONTOART)))
            .order_by(Journaleintrag.datum.asc(), Journaleintrag.id.asc())
            .all())


def _kontoarten(db: Session) -> dict[int, str]:
    return {k.id: k.kontoart for k in db.query(Konto).all()}


def nicht_zugeordnet(db: Session) -> int:
    """Buchungen auf Zahlungsarten mit mehreren Konten ohne Standard (z. B. zwei PayPal-Konten)."""
    standard = standardkonten(db)
    arten = _kontoarten(db)
    buchungen = _buchungen(db)
    originale = _originale(buchungen)
    return sum(1 for e in buchungen if konto_der_buchung(e, standard, arten, originale) is None)


def bank_saldo(db: Session, konto_id: int) -> Optional[tuple[date, Decimal]]:
    """Letzter Kontostand laut Bank-Import (Spalte „Kontostand“/„Saldo“, nur wenn die CSV ihn liefert):
    Saldo nach der letzten Transaktion des jüngsten Tages. Liegen an dem Tag mehrere Zeilen vor, ist die
    letzte die, auf die keine andere aufbaut (Saldo − Betrag einer anderen Zeile = ihr Saldo) – die
    Reihenfolge in der Datei ist je Bank verschieden. Nicht eindeutig → None."""
    from database.models import BankTransaktion
    letzte = (db.query(BankTransaktion.datum)
              .filter(BankTransaktion.konto_id == konto_id, BankTransaktion.saldo.isnot(None))
              .order_by(BankTransaktion.datum.desc()).first())
    if not letzte:
        return None
    tag = letzte[0]
    zeilen = (db.query(BankTransaktion)
              .filter(BankTransaktion.konto_id == konto_id, BankTransaktion.saldo.isnot(None),
                      BankTransaktion.datum == tag).all())
    vorher = {Decimal(str(t.saldo)) - Decimal(str(t.betrag)) for t in zeilen}
    ende = {Decimal(str(t.saldo)) for t in zeilen if Decimal(str(t.saldo)) not in vorher or len(zeilen) == 1}
    if len(ende) != 1:
        return None
    return tag, ende.pop()


def kontostaende(db: Session, stichtag: Optional[date] = None) -> list[dict]:
    """Stand je aktivem Zahlungskonto am Ende von `stichtag` (Standard: heute).
    Ohne Anfangsbestand: saldo None (Hinweis „Anfangsbestand fehlt“ statt falschem Wert)."""
    bis = stichtag or date.today()
    konten = (db.query(Konto).filter(Konto.aktiv == True)  # noqa: E712
              .order_by(Konto.ist_standard.desc(), Konto.name).all())
    standard = standardkonten(db)
    arten = _kontoarten(db)
    # Bewegungen je Konto ab Stichtag (Datum, Betrag)
    bewegungen: dict[int, list[tuple[date, Decimal]]] = {}
    buchungen = _buchungen(db)
    originale = _originale(buchungen)
    for e in buchungen:
        kid = konto_der_buchung(e, standard, arten, originale)
        k = next((x for x in konten if x.id == kid), None)
        if k is None or k.anfangsbestand_datum is None or e.datum < k.anfangsbestand_datum:
            continue
        bewegungen.setdefault(kid, []).append((e.datum, _betrag(e)))

    def stand(k: Konto, am: date) -> str:
        return str(Decimal(str(k.anfangsbestand))
                   + sum((b for d, b in bewegungen.get(k.id, []) if d <= am), Decimal("0")))

    ergebnis = []
    for k in konten:
        hat_ab = k.anfangsbestand is not None and k.anfangsbestand_datum is not None
        # Abgleich mit dem Kontostand aus dem Bank-Import (Stufe 2): beide am Tag der letzten Bankzeile
        bank = bank_saldo(db, k.id) if k.kontoart != "kasse" else None
        vergleichbar = bank is not None and hat_ab and bank[0] >= k.anfangsbestand_datum
        ergebnis.append({
            "konto_id": k.id,
            "name": k.name,
            "kontoart": k.kontoart,
            "anfangsbestand": str(k.anfangsbestand) if hat_ab else None,
            "anfangsbestand_datum": k.anfangsbestand_datum.isoformat() if hat_ab else None,
            "saldo": stand(k, bis) if hat_ab else None,
            "bank_saldo": str(bank[1]) if bank else None,
            "bank_saldo_datum": bank[0].isoformat() if bank else None,
            "saldo_am_bank_datum": stand(k, bank[0]) if vergleichbar else None,
        })
    return ergebnis


def kontoblatt(db: Session, konto: Konto, von: Optional[date], bis: Optional[date]) -> dict:
    """Bewegungen eines Kontos mit laufendem Saldo. Ohne Anfangsbestand: Bewegungen ohne Saldo."""
    standard = standardkonten(db)
    arten = _kontoarten(db)
    hat_ab = konto.anfangsbestand is not None and konto.anfangsbestand_datum is not None
    ab_datum = konto.anfangsbestand_datum if hat_ab else None
    # Zeitraum beginnt frühestens am Stichtag
    start = max(d for d in (von, ab_datum) if d is not None) if (von or ab_datum) else None
    saldo = Decimal(str(konto.anfangsbestand)) if hat_ab else None
    kat_namen = {k.id: k.name for k in db.query(Kategorie.id, Kategorie.name).all()}

    zeilen = []
    buchungen = _buchungen(db)
    originale = _originale(buchungen)
    for e in buchungen:
        if konto_der_buchung(e, standard, arten, originale) != konto.id:
            continue
        if ab_datum and e.datum < ab_datum:
            continue
        betrag = _betrag(e)
        if start and e.datum < start:
            saldo = saldo + betrag if saldo is not None else None   # Vortrag bis „von“
            continue
        if bis and e.datum > bis:
            break
        if saldo is not None:
            saldo += betrag
        zeilen.append({
            "journal_id": e.id,
            "datum": e.datum.isoformat(),
            "belegnr": e.belegnr or "",
            "beschreibung": e.beschreibung or "",
            "kategorie": kat_namen.get(e.kategorie_id, "") if e.kategorie_id else "",
            "zahlungsart": e.zahlungsart,
            "zugeordnet": "buchung" if e.konto_id == konto.id else "standard",
            "einnahme": str(betrag) if betrag >= 0 else None,
            "ausgabe": str(-betrag) if betrag < 0 else None,
            "saldo": str(saldo) if saldo is not None else None,
        })

    # Anfangsstand des Zeitraums = Saldo vor der ersten angezeigten Zeile
    if saldo is not None:
        bewegung = sum((Decimal(z["einnahme"] or 0) - Decimal(z["ausgabe"] or 0) for z in zeilen), Decimal("0"))
        anfang = saldo - bewegung
    else:
        anfang = None
    return {
        "konto_id": konto.id,
        "name": konto.name,
        "kontoart": konto.kontoart,
        "anfangsbestand_fehlt": not hat_ab,
        "von": start.isoformat() if start else None,
        "bis": bis.isoformat() if bis else None,
        "anfangsstand": str(anfang) if anfang is not None else None,
        "endstand": str(saldo) if saldo is not None else None,
        "zeilen": zeilen,
    }
