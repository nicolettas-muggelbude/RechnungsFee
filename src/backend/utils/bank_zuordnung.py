"""
Issue #686: Verknüpfung Bank-Transaktion ↔ Zahlungsbuchungen bei Storno und Korrektur.

Eine Transaktion zeigt mit `journal_id` auf ihre (erste) Zahlungsbuchung. Bei einer Sammelzahlung
gibt es zusätzlich je Rechnung eine Zeile in `bank_transaktion_rechnungen`. Damit eine Transaktion
nicht ein zweites Mal gebucht werden kann, solange noch eine ihrer Zahlungen gilt, laufen alle
Stellen, die die Verknüpfung lösen oder umhängen, über diese beiden Funktionen.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from database.models import BankTransaktion, BankTransaktionRechnung


def bank_journal_ersetzen(db: Session, alt_ids, neu_id: int) -> None:
    """Korrektur: Verknüpfungen von den alten Buchungen auf die Neubuchung umhängen."""
    alt_ids = list(alt_ids)
    if not alt_ids:
        return
    db.query(BankTransaktion).filter(BankTransaktion.journal_id.in_(alt_ids)).update(
        {"journal_id": neu_id}, synchronize_session=False)
    db.query(BankTransaktionRechnung).filter(BankTransaktionRechnung.journal_id.in_(alt_ids)).update(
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
