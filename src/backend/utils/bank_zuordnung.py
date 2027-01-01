"""
Issue #686: Verknüpfung Bank-Transaktion ↔ Zahlungsbuchungen bei Storno und Korrektur.

Eine Transaktion zeigt mit `journal_id` auf ihre (erste) Zahlungsbuchung. Bei einer Sammelzahlung
gibt es zusätzlich je Rechnung eine Zeile in `bank_transaktion_rechnungen`. Damit eine Transaktion
nicht ein zweites Mal gebucht werden kann, solange noch eine ihrer Zahlungen gilt, laufen alle
Stellen, die die Verknüpfung lösen oder umhängen, über diese beiden Funktionen.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from database.models import BankTransaktion, BankTransaktionRechnung, Forderung, Journaleintrag, Kategorie, Rechnung


def bank_journal_ersetzen(db: Session, alt_ids, neu_id: int) -> None:
    """Korrektur: Verknüpfungen von den alten Buchungen auf die Neubuchung umhängen."""
    alt_ids = list(alt_ids)
    if not alt_ids:
        return
    db.query(BankTransaktion).filter(BankTransaktion.journal_id.in_(alt_ids)).update(
        {"journal_id": neu_id}, synchronize_session=False)
    db.query(BankTransaktionRechnung).filter(BankTransaktionRechnung.journal_id.in_(alt_ids)).update(
        {"journal_id": neu_id}, synchronize_session=False)
    # Issue #724: ein Guthaben hängt an der Zahlung, aus der es entstand
    db.query(Forderung).filter(Forderung.journal_id.in_(alt_ids)).update(
        {"journal_id": neu_id}, synchronize_session=False)


def bank_journal_freigeben(db: Session, journal_ids) -> None:
    """Zahlung zurückgenommen: Verknüpfung lösen. Hat die Transaktion noch weitere gültige
    Rechnungen (Sammelzahlung), bleibt sie gebucht und zeigt auf die nächste."""
    journal_ids = list(journal_ids)
    if not journal_ids:
        return
    betroffen = {t.id for t in db.query(BankTransaktion).filter(BankTransaktion.journal_id.in_(journal_ids))}
    zeilen = db.query(BankTransaktionRechnung).filter(BankTransaktionRechnung.journal_id.in_(journal_ids)).all()
    betroffen |= {z.transaktion_id for z in zeilen}
    for z in zeilen:
        db.delete(z)
    db.flush()
    for tx_id in betroffen:
        tx = db.get(BankTransaktion, tx_id)
        rest = (
            db.query(BankTransaktionRechnung)
            .filter(BankTransaktionRechnung.transaktion_id == tx_id, BankTransaktionRechnung.journal_id.isnot(None))
            .order_by(BankTransaktionRechnung.id)
            .all()
        )
        if rest:
            tx.journal_id = rest[0].journal_id
            tx.rechnung_id = rest[0].rechnung_id
        else:
            # letzte gültige Zahlung weg → Transaktion wieder offen; übrige Zeilen ohne Buchung aufräumen
            db.query(BankTransaktionRechnung).filter(BankTransaktionRechnung.transaktion_id == tx_id).delete(
                synchronize_session=False)
            tx.journal_id = None
    db.flush()


def _privatanteile(db: Session, rechnung: Rechnung, zahlungen) -> list[Journaleintrag]:
    """Privatentnahmen aus derselben Abbuchung (Issue #502) - sie tragen bewusst keine rechnung_id."""
    orte = {(e.datum, e.konto_id) for e in zahlungen}
    kandidaten = db.query(Journaleintrag).filter(
        Journaleintrag.beschreibung.like(f"Privatanteil zu Zahlung {rechnung.rechnungsnummer}: %"),
        Journaleintrag.zahlungsart == "Bank",
    ).all()
    return [e for e in kandidaten if (e.datum, e.konto_id) in orte]


def _mahngebuehr_aus_zahlung(db: Session, rechnung: Rechnung, zahlungen) -> bool:
    """Wurde mit derselben Zahlung eine Mahngebühr bezahlt? Die bleibt gebucht."""
    if not rechnung.kunde_id:
        return False
    from utils.storno_kette import storno_zu
    orte = {(e.datum, e.konto_id) for e in zahlungen}
    gebuehren = db.query(Journaleintrag).join(Kategorie, Kategorie.id == Journaleintrag.kategorie_id).filter(
        Journaleintrag.kunde_id == rechnung.kunde_id,
        Kategorie.name.in_(("Mahngebühren", "Verzugszinsen (Einnahme)")),
    ).all()
    return any((e.datum, e.konto_id) in orte and storno_zu(db, e) is None for e in gebuehren)


def zahlung_ruecknehmen(db: Session, rechnung: Rechnung, journal_ids) -> None:
    """Issue #724: eine Zahlung wurde zurückgenommen - alles auflösen, was aus derselben
    Bank-Transaktion entstand, und sie wieder freigeben. Vor dem Aufruf prüft
    pruefe_guthaben_ungenutzt(), ob ein Guthaben daraus schon verwendet ist."""
    from utils.verrechnungskonto import guthaben_stornieren, storno_buchung, verrechnung_zuruecknehmen

    journal_ids = list(journal_ids)
    verrechnung_zuruecknehmen(db, journal_ids)
    for f in db.query(Forderung).filter(Forderung.journal_id.in_(journal_ids)).all():
        guthaben_stornieren(db, f, "Zahlung zurückgenommen")
    if db.query(BankTransaktion).filter(BankTransaktion.journal_id.in_(journal_ids)).first():
        for e in _privatanteile(db, rechnung, _eintraege(db, journal_ids)):
            storno_buchung(db, e, "Zahlung zurückgenommen")
    bank_journal_freigeben(db, journal_ids)


def pruefe_guthaben_ungenutzt(db: Session, journal_ids) -> None:
    from fastapi import HTTPException
    from utils.verrechnungskonto import ist_genutzt

    if any(ist_genutzt(db, f) for f in db.query(Forderung).filter(Forderung.journal_id.in_(list(journal_ids)))):
        raise HTTPException(
            status_code=409,
            detail="Aus dieser Zahlung ist ein Guthaben entstanden, das schon verrechnet, zurückgezahlt oder "
                   "ausgebucht ist. Nimm zuerst die Verrechnung bei der anderen Rechnung zurück oder storniere "
                   "diese Rechnung.",
        )


def rechnung_storniert(db: Session, rechnung: Rechnung, journal_ids) -> None:
    """Issue #724: Rechnung storniert, ihre Zahlungen (journal_ids) sind zurückgebucht. Ungenutzte
    Guthaben daraus werden aufgelöst und die Bank-Transaktionen wieder frei.

    Eine Transaktion bleibt gebucht, wenn ein Teil von ihr weiter gilt (Guthaben schon verwendet,
    Mahngebühr) oder wenn sie nicht dieser Rechnung zugeordnet ist (Zahlung auf eine Mahnung mit
    mehreren Rechnungen) - sonst ließe sich dieser Teil ein zweites Mal buchen."""
    from utils.verrechnungskonto import guthaben_stornieren, ist_genutzt, storno_buchung, verrechnung_zuruecknehmen

    journal_ids = list(journal_ids)
    if not journal_ids:
        return
    verrechnung_zuruecknehmen(db, journal_ids)
    gesperrt: set[int] = set()
    for f in db.query(Forderung).filter(
        Forderung.rechnung_id == rechnung.id, Forderung.typ.in_(("kundenguthaben", "lieferantenguthaben")),
    ).all():
        if ist_genutzt(db, f):
            gesperrt.add(f.journal_id)
        else:
            guthaben_stornieren(db, f, f"{rechnung.rechnungsnummer} storniert")

    frei: list[int] = []
    for e in _eintraege(db, journal_ids):
        txs = db.query(BankTransaktion).filter(BankTransaktion.journal_id == e.id).all()
        zeile = db.query(BankTransaktionRechnung).filter(BankTransaktionRechnung.journal_id == e.id).first()
        if e.id in gesperrt or not (zeile or any(t.rechnung_id == rechnung.id for t in txs)):
            continue
        if _mahngebuehr_aus_zahlung(db, rechnung, [e]):
            continue
        for p in _privatanteile(db, rechnung, [e]):
            storno_buchung(db, p, f"{rechnung.rechnungsnummer} storniert")
        frei.append(e.id)
    bank_journal_freigeben(db, frei)
    # Transaktion soll nicht mehr auf die stornierte Rechnung zeigen
    db.query(BankTransaktion).filter(
        BankTransaktion.rechnung_id == rechnung.id, BankTransaktion.journal_id.is_(None),
    ).update({"rechnung_id": None}, synchronize_session=False)


def _eintraege(db: Session, journal_ids) -> list[Journaleintrag]:
    return db.query(Journaleintrag).filter(Journaleintrag.id.in_(list(journal_ids))).all()
