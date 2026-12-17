"""Gemeinsame Bestandsänderung für Lagerzugänge und -abgänge.

Minusbestand-Prüfung mit Fehlermeldung für den manuellen Abzug im Artikel-Verlauf und für
api/rechnungen.py::_lager_bestand_aendern() (Finalisieren nach #505). Der Altweg
_lager_buchen() für Dokumente ohne lager_erfasst prüft weiterhin selbst.
"""

from decimal import Decimal

from fastapi import HTTPException


def fmt_menge(d: Decimal) -> str:
    if d == d.to_integral_value():
        return str(int(d))
    return str(d).replace(".", ",")


def bestand_aendern(artikel, delta: Decimal, menge_text: Decimal | None = None) -> None:
    """Bestand um delta ändern – positiv = Zugang, negativ = Abgang.

    Ein Abgang, der den Bestand unter 0 drückt, ist nur erlaubt, wenn der Artikel Minusbestand
    zulässt; sonst 409 mit der gewohnten Meldung. menge_text ist die Menge für die Meldung
    (Default: Betrag des Abgangs).
    """
    neuer_bestand = artikel.bestand_aktuell + delta
    if delta < 0 and not artikel.minusbestand_erlaubt and neuer_bestand < 0:
        benötigt = menge_text if menge_text is not None else -delta
        raise HTTPException(
            status_code=409,
            detail=(
                f'Artikel "{artikel.bezeichnung}" hat nicht genug Bestand '
                f"(verfügbar: {fmt_menge(artikel.bestand_aktuell)} {artikel.einheit}, "
                f"benötigt: {fmt_menge(benötigt)} {artikel.einheit}). "
                f"Minusbestand ist für diesen Artikel nicht erlaubt."
            ),
        )
    artikel.bestand_aktuell = neuer_bestand
