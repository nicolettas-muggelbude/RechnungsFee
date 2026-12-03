"""DATEV-Export: Standard-Gegenkonto für Barbuchungen ohne eigene Einstellung.

SKR04 hatte 1000 (= Roh-, Hilfs- und Betriebsstoffe, Bestand) statt 1600 (Kasse), geprüft am
DATEV-Kontenrahmen 2026 in vorlagen/kategorien/.
"""
from types import SimpleNamespace

import pytest

from api.datev import _gegenkonto


@pytest.mark.parametrize("skr,erwartet", [("SKR03", "1000"), ("SKR04", "1600")])
def test_bar_standardkonto(skr, erwartet):
    j = SimpleNamespace(zahlungsart="Bar", konto_id=None, rechnung_id=None)
    unt = SimpleNamespace(kontenrahmen=skr, datev_konto_bar=None, datev_konto_bank=None,
                          datev_konto_karte=None, datev_konto_paypal=None)
    assert _gegenkonto(j, unt) == erwartet


def test_eigene_einstellung_hat_vorrang():
    j = SimpleNamespace(zahlungsart="Bar", konto_id=None, rechnung_id=None)
    unt = SimpleNamespace(kontenrahmen="SKR04", datev_konto_bar="1610", datev_konto_bank=None,
                          datev_konto_karte=None, datev_konto_paypal=None)
    assert _gegenkonto(j, unt) == "1610"
