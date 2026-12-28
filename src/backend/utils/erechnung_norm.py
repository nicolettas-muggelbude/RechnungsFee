"""
Issue #663 Stufe 2: eingehende E-Rechnung gegen die offiziellen Regeln prüfen (Schematron).

- EN 16931 (CEN): CII über `FACTUR-X_EN16931.xslt`, UBL über `EN16931-UBL-validation.xslt` – beide
  liegen im Paket factur-x (xsd_and_schematron), das RechnungsFee ohnehin bündelt.
- XRechnung (KoSIT, BR-DE-* und die übernommenen Peppol-Regeln): `vorlagen/xrechnung/`, Version
  2.6.0 für XRechnung 3.0.2 (Apache-2.0, LICENSE daneben), nur wenn die Rechnung sich als XRechnung
  ausweist (BT-24 bzw. CustomizationID enthält „xrechnung“).

Ausgeführt mit saxonche (SaxonC-HE, XSLT 3.0) – eigener Eintrag in requirements.txt, factur-x
bringt es nicht mit. Alles lokal, keine Netzabfrage (die Codeliste von factur-x ist eine Datei daneben).
Die Stylesheets werden einmal je Prozess übersetzt (0,1–0,5 s), danach dauert eine Prüfung Millisekunden.

MINIMUM/BASIC WL prüft Stufe 1 (keine E-Rechnung), EXTENDED wird nicht gegen EN 16931 geprüft
(erlaubt mehr als die Norm). Fehler der Prüfung selbst brechen den Import nie ab.
"""
from __future__ import annotations

import logging
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from lxml import etree

log = logging.getLogger(__name__)

SVRL = {"svrl": "http://purl.oclc.org/dsdl/svrl"}
# PyInstaller-Bundle: Daten unter sys._MEIPASS (build-sidecar --add-data vorlagen), wie utils/branchen.py
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    VORLAGEN = Path(sys._MEIPASS) / "vorlagen" / "xrechnung"  # type: ignore[attr-defined]
else:
    VORLAGEN = Path(__file__).resolve().parent.parent / "vorlagen" / "xrechnung"

# Für den Selbsttest des Sidecars: minimale CII ohne Verkäufer/Käufer/Positionen
SELBSTTEST_CII = (
    b'<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100" '
    b'xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100">'
    b'<rsm:ExchangedDocumentContext><ram:GuidelineSpecifiedDocumentContextParameter>'
    b'<ram:ID>urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0</ram:ID>'
    b'</ram:GuidelineSpecifiedDocumentContextParameter></rsm:ExchangedDocumentContext>'
    b'</rsm:CrossIndustryInvoice>')

# Regeln, die bei uns nicht passen: FX-SCH-A-000556 kennt nur die Factur-X-Profilkennungen und
# meldet deshalb jede XRechnung-Kennung (urn:…:xeinkauf.de:kosit:xrechnung_3.0) als unzulässig
IGNORIERT = {"FX-SCH-A-000556"}

# Deutsche Texte für die häufigsten Regeln, sonst der Originaltext (englisch) mit Regelnummer
TEXTE = {
    "BR-01": "Spezifikationskennung (BT-24) fehlt",
    "BR-02": "Rechnungsnummer (BT-1) fehlt",
    "BR-03": "Rechnungsdatum (BT-2) fehlt",
    "BR-04": "Rechnungsart (BT-3) fehlt",
    "BR-05": "Währung (BT-5) fehlt",
    "BR-06": "Name des Verkäufers (BT-27) fehlt",
    "BR-07": "Name des Käufers (BT-44) fehlt",
    "BR-08": "Anschrift des Verkäufers (BG-5) fehlt",
    "BR-09": "Land des Verkäufers (BT-40) fehlt",
    "BR-10": "Anschrift des Käufers (BG-8) fehlt",
    "BR-11": "Land des Käufers (BT-55) fehlt",
    "BR-12": "Summe der Positionsbeträge (BT-106) fehlt",
    "BR-13": "Gesamtbetrag ohne Umsatzsteuer (BT-109) fehlt",
    "BR-14": "Gesamtbetrag mit Umsatzsteuer (BT-112) fehlt",
    "BR-15": "Zahlbetrag (BT-115) fehlt",
    "BR-16": "die Rechnung enthält keine Position",
    "BR-CO-10": "Summe der Positionsbeträge (BT-106) stimmt nicht mit den Positionen überein",
    "BR-CO-13": "Gesamtbetrag ohne Umsatzsteuer (BT-109) ≠ Positionen − Nachlässe + Zuschläge",
    "BR-CO-14": "Gesamtsteuer (BT-110) ≠ Summe der Steuer je Steuersatz (BT-117)",
    "BR-CO-15": "Gesamtbetrag mit Umsatzsteuer (BT-112) ≠ Gesamtbetrag ohne Umsatzsteuer + Steuer",
    "BR-CO-16": "Zahlbetrag (BT-115) ≠ Gesamtbetrag mit Umsatzsteuer − Vorauszahlung + Rundung",
    "BR-S-08": "Bemessungsgrundlage je Steuersatz stimmt nicht mit den Positionen überein",
    "BR-S-09": "Steuerbetrag je Steuersatz ≠ Bemessungsgrundlage × Steuersatz",
    "BR-DE-1": "Zahlungsanweisungen (BG-16) fehlen",
    "BR-DE-2": "Kontaktdaten des Verkäufers (BG-6) fehlen",
    "BR-DE-15": "Käuferreferenz bzw. Leitweg-ID (BT-10) fehlt",
    "PEPPOL-EN16931-R010": "elektronische Adresse des Käufers (BT-49) fehlt",
    "PEPPOL-EN16931-R020": "elektronische Adresse des Verkäufers (BT-34) fehlt",
}


@dataclass
class Befund:
    regel: str
    schwer: bool          # fatal bzw. ohne Angabe = Fehler; warning/information = Hinweis
    text: str


_SPERRE = threading.Lock()
_PROZESSOR = None
_STYLESHEETS: dict[str, object] = {}


def _regeldatei(syntax: str, art: str) -> Optional[Path]:
    if art == "xrechnung":
        return VORLAGEN / ("XRechnung-CII-validation.xsl" if syntax == "cii" else "XRechnung-UBL-validation.xsl")
    import facturx
    basis = Path(facturx.__file__).resolve().parent / "xsd_and_schematron"
    return basis / ("facturx-en16931/FACTUR-X_EN16931.xslt" if syntax == "cii" else "ubl-2.1/EN16931-UBL-validation.xslt")


def _ausfuehrbar(datei: Path):
    global _PROZESSOR
    from saxonche import PySaxonProcessor
    if _PROZESSOR is None:
        _PROZESSOR = PySaxonProcessor(license=False)
    schluessel = str(datei)
    if schluessel not in _STYLESHEETS:
        _STYLESHEETS[schluessel] = _PROZESSOR.new_xslt30_processor().compile_stylesheet(stylesheet_file=schluessel)
    return _STYLESHEETS[schluessel]


def _syntax_und_profil(root) -> tuple[Optional[str], str]:
    tag = root.tag or ""
    if "CrossIndustryInvoice" in tag:
        profil = root.xpath("string(//*[local-name()='GuidelineSpecifiedDocumentContextParameter']/*[local-name()='ID'])")
        return "cii", str(profil or "").strip().lower()
    if tag.endswith("}Invoice") or tag.endswith("}CreditNote"):
        profil = root.xpath("string(/*/*[local-name()='CustomizationID'])")
        return "ubl", str(profil or "").strip().lower()
    return None, ""


def regelwerke(root) -> list[tuple[str, str]]:
    """(syntax, art) der anzuwendenden Regelwerke: EN 16931 und ggf. XRechnung."""
    syntax, profil = _syntax_und_profil(root)
    if syntax is None:
        return []
    letzter = profil.rsplit(":", 1)[-1]
    if letzter in ("minimum", "basicwl") or "extended" in profil:
        return []
    if "en16931" not in profil:
        return []   # Kennung ohne Bezug auf EN 16931 (z. B. ZUGFeRD 1.0) – nicht gegen die Norm prüfen
    arten = [(syntax, "en16931")]
    if "xrechnung" in profil:
        arten.append((syntax, "xrechnung"))
    return arten


def pruefen(xml_bytes: bytes) -> list[Befund]:
    """Befunde der Schematron-Prüfung (leer = konform oder nicht prüfbar). Wirft nie."""
    try:
        from utils.rechnungs_parser import _xml_parser
        root = etree.fromstring(xml_bytes, parser=_xml_parser())
        arten = regelwerke(root)
        if not arten:
            return []
        text = etree.tostring(root, encoding="unicode")   # ohne DOCTYPE/Entitäten (sicherer Parser)
        befunde: list[Befund] = []
        gesehen: set[str] = set()
        with _SPERRE:
            for syntax, art in arten:
                datei = _regeldatei(syntax, art)
                if datei is None or not datei.exists():
                    continue
                exe = _ausfuehrbar(datei)
                doc = _PROZESSOR.parse_xml(xml_text=text)
                svrl = etree.fromstring(exe.transform_to_string(xdm_node=doc).encode("utf-8"))
                for f in svrl.xpath("//svrl:failed-assert | //svrl:successful-report", namespaces=SVRL):
                    regel = (f.get("id") or "").strip()
                    if not regel or regel in IGNORIERT or regel in gesehen:
                        continue
                    gesehen.add(regel)
                    original = " ".join(f.xpath("string(svrl:text)", namespaces=SVRL).split())
                    flag = (f.get("flag") or "fatal").lower()
                    befunde.append(Befund(regel=regel, schwer=flag not in ("warning", "information"),
                                          text=TEXTE.get(regel) or original))
        return befunde
    except Exception:   # noqa: BLE001 – Prüfung ist eine Zugabe, der Import läuft immer weiter
        log.warning("Normprüfung der E-Rechnung fehlgeschlagen", exc_info=True)
        return []


def hinweise(befunde: list[Befund]) -> list[str]:
    """Befunde als Hinweistexte für den Import-Dialog."""
    if not befunde:
        return []
    fehler = [b for b in befunde if b.schwer]
    warnungen = [b for b in befunde if not b.schwer]
    ergebnis = []
    if fehler:
        ergebnis.append("Die E-Rechnung entspricht nicht der Norm (EN 16931 bzw. XRechnung): "
                        + "; ".join(f"[{b.regel}] {b.text}" for b in fehler)
                        + ". Die Rechnung lässt sich trotzdem übernehmen. Bitte den Lieferanten um eine berichtigte E-Rechnung.")
    if warnungen:
        ergebnis.append("Hinweise der Normprüfung: " + "; ".join(f"[{b.regel}] {b.text}" for b in warnungen) + ".")
    return ergebnis
