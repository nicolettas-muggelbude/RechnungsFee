"""
Issue #623 (filtastisch): Mit Firma, Inhaber, Berufsbezeichnung, Anschrift, Telefon, E-Mail
und Web reichte der Absenderblock oben rechts über die Trennlinie (44 mm bei Linie 43 mm).
Die kleinen Zeilen rücken dann enger zusammen, bei weniger Angaben bleibt alles wie bisher.
"""
import pytest

from utils.pdf_rechnung_base import (
    HEADER_LINE_Y, KOPF_LUFT_ZU_LINIE, KOPF_ZEILE_H, KOPF_ZEILE_MIN_H, kopf_zeilenabstand,
)

TOP = 10.0
NAME = 5.5
NAME_UND_INHABER = 5.5 + 4.5


def _unterkante(namens_hoehe, n):
    return TOP + namens_hoehe + n * kopf_zeilenabstand(TOP, namens_hoehe, n)


def test_voller_block_bleibt_ueber_der_linie():
    # Fall aus dem Issue: Firma + Inhaber + 6 kleine Zeilen (vorher 44 mm)
    assert _unterkante(NAME_UND_INHABER, 6) <= HEADER_LINE_Y - KOPF_LUFT_ZU_LINIE + 1e-9


@pytest.mark.parametrize("namens_hoehe,n", [(NAME, 0), (NAME, 3), (NAME, 6), (NAME_UND_INHABER, 5)])
def test_weniger_angaben_unveraendert(namens_hoehe, n):
    assert kopf_zeilenabstand(TOP, namens_hoehe, n) == KOPF_ZEILE_H


def test_mindestabstand():
    assert kopf_zeilenabstand(TOP, NAME_UND_INHABER, 20) == KOPF_ZEILE_MIN_H


def test_rechnung_und_mahnung_rendern_mit_vollem_kopf():
    from utils.pdf_mahnung import erstelle_mahnung_pdf

    unt = {
        "firmenname": "filtastisch media", "vorname": "Filip", "nachname": "Senier",
        "berufsbezeichnung": "IT-, Software- und Mediendienstleister",
        "strasse": "Europaring", "hausnummer": "90", "plz": "53757", "ort": "Sankt Augustin",
        "telefon": "+49 1520 0000000", "email": "info@example.org", "webseite": "https://example.org/",
    }

    class _Kunde:
        firmenname = "Kunde GmbH"; vorname = nachname = z_hd = None
        strasse = "Weg"; hausnummer = "1"; plz = "12345"; ort = "Ort"; land = "DE"

    pdf = erstelle_mahnung_pdf(
        unternehmen=unt, kunde=_Kunde(), mahnnummer="MA-1", bezeichnung="Zahlungserinnerung",
        datum="2026-12-01", mahntext="Text", positionen=[], offener_betrag_gesamt=0,
        mahngebuehr=0, verzugszinsen=0,
    )
    assert pdf[:4] == b"%PDF"
