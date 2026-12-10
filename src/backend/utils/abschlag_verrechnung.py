"""Issue #657: offener Rest einer in der Schlussrechnung verrechneten Abschlagsrechnung.

Die Schlussrechnung zieht nur den tatsächlich gezahlten Abschlag ab (#419 Phase 2). Der noch
offene Rest einer teilweise bezahlten Abschlagsrechnung steckt damit im Betrag der
Schlussrechnung. Wer die Abschlagsrechnung weiter mit ihrem vollen Betrag als Forderung führt
(Kontokorrent, Altersgliederung, Summe „Offen“), zählt diesen Rest doppelt.

Gilt erst, wenn die Schlussrechnung finalisiert und nicht storniert ist. Solange sie Entwurf
ist, bleibt die Abschlagsrechnung die offene Forderung.
"""

from decimal import Decimal

from sqlalchemy.orm import Session


def verrechnende_schlussrechnung(db: Session, abschlag):
    """Finalisierte, nicht stornierte Schlussrechnung, in der der Abschlag verrechnet ist."""
    if not abschlag.verrechnet_in_rechnung_id:
        return None
    from database.models import Rechnung
    schluss = db.get(Rechnung, abschlag.verrechnet_in_rechnung_id)
    if not schluss or schluss.ist_entwurf or schluss.storniert:
        return None
    return schluss


def verrechneter_rest(db: Session, abschlag) -> Decimal | None:
    """Betrag, um den die Abschlagsrechnung durch die Verrechnung ausgeglichen wird:
    unbezahlter Rest (Abschlag brutto minus Abzug in der Schlussrechnung), nie negativ - eine
    Überzahlung gleicht das Kontokorrent schon über das geschlossene Kundenguthaben aus (#419
    Phase 2b). None, wenn (noch) nicht verrechnet."""
    schluss = verrechnende_schlussrechnung(db, abschlag)
    if schluss is None:
        return None
    abzug = sum(
        (abs(Decimal(p.brutto or 0)) for p in schluss.positionen if p.abschlag_rechnung_id == abschlag.id),
        Decimal("0"),
    )
    return max(Decimal(abschlag.brutto_gesamt or 0) - abzug, Decimal("0"))
