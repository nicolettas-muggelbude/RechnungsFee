"""
Issue #663 Stufe 1: Pflichtangaben einer eingehenden E-Rechnung prüfen (§ 14 Abs. 4 UStG).

Der Vorsteuerabzug setzt eine ordnungsgemäße Rechnung voraus, maßgeblich ist der XML-Teil.
Geprüft wird nur, was der Empfänger für den Abzug braucht – keine vollständige Validierung
gegen EN 16931/XRechnung (das wäre Stufe 2, KoSIT-Schematron).

- Ohne ausgewiesene Steuer wird nicht geprüft: kein Vorsteuerabzug aus der Rechnung
  (Kleinunternehmer, steuerfrei; bei § 13b hängt der Abzug nicht an der Rechnung).
- Kleinbetragsrechnung bis 250 € brutto (§ 33 UStDV): nur Lieferant mit Anschrift, Datum,
  Leistung, Steuersatz.

Ergebnis: Liste von Hinweistexten (leer = nichts zu beanstanden).
"""
from decimal import Decimal, InvalidOperation
from typing import Optional

KLEINBETRAG = Decimal("250")
TOLERANZ = Decimal("0.02")

NS_CII = {
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
}
NS_UBL = {
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
}


def _text(elem, xpath: str, ns: dict) -> Optional[str]:
    treffer = elem.xpath(xpath, namespaces=ns)
    for t in treffer:
        wert = (t if isinstance(t, str) else (t.text or "")).strip()
        if wert:
            return wert
    return None


def _zahl(elem, xpath: str, ns: dict) -> Optional[Decimal]:
    wert = _text(elem, xpath, ns)
    try:
        return Decimal(wert) if wert is not None else None
    except InvalidOperation:
        return None


def _zahl_erste(elem, xpaths: tuple[str, ...], ns: dict) -> Optional[Decimal]:
    for xp in xpaths:
        w = _zahl(elem, xp, ns)
        if w is not None:
            return w
    return None


def _summe(elem, xpath: str, ns: dict) -> Decimal:
    s = Decimal("0")
    for t in elem.xpath(xpath, namespaces=ns):
        try:
            s += Decimal((t.text or "0").strip())
        except InvalidOperation:
            pass
    return s


def _daten_cii(root) -> dict:
    ns = NS_CII
    seller = "//ram:ApplicableHeaderTradeAgreement/ram:SellerTradeParty"
    buyer = "//ram:ApplicableHeaderTradeAgreement/ram:BuyerTradeParty"
    summen = "//ram:SpecifiedTradeSettlementHeaderMonetarySummation"
    steuern = []
    for t in root.xpath("//ram:ApplicableHeaderTradeSettlement/ram:ApplicableTradeTax", namespaces=ns):
        steuern.append((_zahl(t, "ram:BasisAmount", ns), _zahl(t, "ram:RateApplicablePercent", ns),
                        _zahl(t, "ram:CalculatedAmount", ns), _text(t, "ram:CategoryCode", ns)))
    zeilen = root.xpath("//ram:IncludedSupplyChainTradeLineItem", namespaces=ns)
    kopf_leistung = (
        _text(root, "//ram:ApplicableHeaderTradeDelivery/ram:ActualDeliverySupplyChainEvent"
                    "/ram:OccurrenceDateTime/udt:DateTimeString", ns)
        or _text(root, "/*/rsm:SupplyChainTradeTransaction/ram:ApplicableHeaderTradeSettlement"
                       "/ram:BillingSpecifiedPeriod/ram:StartDateTime/udt:DateTimeString", ns)
        or _text(root, "/*/rsm:SupplyChainTradeTransaction/ram:ApplicableHeaderTradeSettlement"
                       "/ram:BillingSpecifiedPeriod/ram:EndDateTime/udt:DateTimeString", ns)
    )
    zeilen_perioden = [
        _text(z, "ram:SpecifiedLineTradeSettlement/ram:BillingSpecifiedPeriod"
                 "/ram:StartDateTime/udt:DateTimeString", ns)
        or _text(z, "ram:SpecifiedLineTradeSettlement/ram:BillingSpecifiedPeriod"
                    "/ram:EndDateTime/udt:DateTimeString", ns)
        for z in zeilen
    ]
    pos_leistung = zeilen_perioden[0] if zeilen_perioden and all(zeilen_perioden) else None
    return {
        "lieferant_name": _text(root, f"{seller}/ram:Name", ns),
        "lieferant_strasse": _text(root, f"{seller}/ram:PostalTradeAddress/ram:LineOne", ns),
        "lieferant_ort": _text(root, f"{seller}/ram:PostalTradeAddress/ram:CityName", ns),
        "lieferant_steuer": _text(root, f"{seller}/ram:SpecifiedTaxRegistration/ram:ID", ns),
        "empfaenger_name": _text(root, f"{buyer}/ram:Name", ns),
        "empfaenger_strasse": _text(root, f"{buyer}/ram:PostalTradeAddress/ram:LineOne", ns),
        "empfaenger_ort": _text(root, f"{buyer}/ram:PostalTradeAddress/ram:CityName", ns),
        "profil": _text(root, "//ram:GuidelineSpecifiedDocumentContextParameter/ram:ID", ns),
        "art": _text(root, "//rsm:ExchangedDocument/ram:TypeCode", ns),
        "nummer": _text(root, "//rsm:ExchangedDocument/ram:ID", ns),
        "datum": _text(root, "//rsm:ExchangedDocument/ram:IssueDateTime/udt:DateTimeString", ns),
        "leistungsdatum": kopf_leistung or pos_leistung,
        "zeilen_anzahl": len(zeilen),
        "zeilen_ohne_bezeichnung": sum(1 for z in zeilen if not _text(z, "ram:SpecifiedTradeProduct/ram:Name", ns)),
        "zeilen_ohne_menge": sum(1 for z in zeilen if _zahl(z, "ram:SpecifiedLineTradeDelivery/ram:BilledQuantity", ns) is None),
        "zeilen_summe": _summe(root, "//ram:IncludedSupplyChainTradeLineItem/ram:SpecifiedLineTradeSettlement"
                                     "/ram:SpecifiedTradeSettlementLineMonetarySummation/ram:LineTotalAmount", ns),
        "positionssumme": _zahl(root, f"{summen}/ram:LineTotalAmount", ns),
        "netto": _zahl(root, f"{summen}/ram:TaxBasisTotalAmount", ns),
        "ust": _zahl_erste(root, (
            f"{summen}/ram:TaxTotalAmount[@currencyID=/*/rsm:SupplyChainTradeTransaction"
            "/ram:ApplicableHeaderTradeSettlement/ram:InvoiceCurrencyCode]",
            f"{summen}/ram:TaxTotalAmount",
        ), ns),
        "brutto": _zahl(root, f"{summen}/ram:GrandTotalAmount", ns),
        "steuern": steuern,
    }


def _daten_ubl(root) -> dict:
    ns = NS_UBL
    seller = "/*/cac:AccountingSupplierParty/cac:Party"
    buyer = "/*/cac:AccountingCustomerParty/cac:Party"
    steuern = []
    for t in root.xpath("/*/cac:TaxTotal/cac:TaxSubtotal", namespaces=ns):
        steuern.append((_zahl(t, "cbc:TaxableAmount", ns), _zahl(t, "cac:TaxCategory/cbc:Percent", ns),
                        _zahl(t, "cbc:TaxAmount", ns), _text(t, "cac:TaxCategory/cbc:ID", ns)))
    zeilen = root.xpath("/*/cac:InvoiceLine | /*/cac:CreditNoteLine", namespaces=ns)
    kopf_leistung = (
        _text(root, "/*/cac:Delivery/cbc:ActualDeliveryDate", ns)
        or _text(root, "/*/cac:InvoicePeriod/cbc:StartDate", ns)
        or _text(root, "/*/cac:InvoicePeriod/cbc:EndDate", ns)
    )
    zeilen_perioden = [
        _text(z, "cac:InvoicePeriod/cbc:StartDate", ns)
        or _text(z, "cac:InvoicePeriod/cbc:EndDate", ns)
        for z in zeilen
    ]
    pos_leistung = zeilen_perioden[0] if zeilen_perioden and all(zeilen_perioden) else None
    return {
        "lieferant_name": _text(root, f"{seller}/cac:PartyName/cbc:Name", ns)
                          or _text(root, f"{seller}/cac:PartyLegalEntity/cbc:RegistrationName", ns),
        "lieferant_strasse": _text(root, f"{seller}/cac:PostalAddress/cbc:StreetName", ns),
        "lieferant_ort": _text(root, f"{seller}/cac:PostalAddress/cbc:CityName", ns),
        "lieferant_steuer": _text(root, f"{seller}/cac:PartyTaxScheme/cbc:CompanyID", ns),
        "empfaenger_name": _text(root, f"{buyer}/cac:PartyName/cbc:Name", ns)
                           or _text(root, f"{buyer}/cac:PartyLegalEntity/cbc:RegistrationName", ns),
        "empfaenger_strasse": _text(root, f"{buyer}/cac:PostalAddress/cbc:StreetName", ns),
        "empfaenger_ort": _text(root, f"{buyer}/cac:PostalAddress/cbc:CityName", ns),
        "profil": _text(root, "/*/cbc:CustomizationID", ns),
        "art": _text(root, "/*/cbc:InvoiceTypeCode | /*/cbc:CreditNoteTypeCode", ns)
               or ("381" if "CreditNote" in (root.tag or "") else None),
        "nummer": _text(root, "/*/cbc:ID", ns),
        "datum": _text(root, "/*/cbc:IssueDate", ns),
        "leistungsdatum": kopf_leistung or pos_leistung,
        "zeilen_anzahl": len(zeilen),
        "zeilen_ohne_bezeichnung": sum(1 for z in zeilen if not _text(z, "cac:Item/cbc:Name", ns)),
        "zeilen_ohne_menge": sum(1 for z in zeilen if _zahl(z, "cbc:InvoicedQuantity | cbc:CreditedQuantity", ns) is None),
        "zeilen_summe": _summe(root, "/*/cac:InvoiceLine/cbc:LineExtensionAmount | /*/cac:CreditNoteLine/cbc:LineExtensionAmount", ns),
        "positionssumme": _zahl(root, "/*/cac:LegalMonetaryTotal/cbc:LineExtensionAmount", ns),
        "netto": _zahl(root, "/*/cac:LegalMonetaryTotal/cbc:TaxExclusiveAmount", ns),
        "ust": _zahl_erste(root, (
            "/*/cac:TaxTotal[cac:TaxSubtotal]/cbc:TaxAmount",
            "/*/cac:TaxTotal/cbc:TaxAmount[@currencyID=/*/cbc:DocumentCurrencyCode]",
            "/*/cac:TaxTotal/cbc:TaxAmount",
        ), ns),
        "brutto": _zahl(root, "/*/cac:LegalMonetaryTotal/cbc:TaxInclusiveAmount", ns),
        "steuern": steuern,
    }


def _fmt(betrag: Decimal) -> str:
    return f"{betrag:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


def daten_aus_xml(root) -> Optional[dict]:
    tag = root.tag or ""
    if "CrossIndustryInvoice" in tag:
        return _daten_cii(root)
    if "Invoice" in tag or "CreditNote" in tag:
        return _daten_ubl(root)
    return None


# ZUGFeRD-/Factur-X-Profile, die EN 16931 nicht erfüllen (keine Positionen, Steuer nur teilweise)
PROFILE_KEINE_ERECHNUNG = {"minimum": "MINIMUM", "basicwl": "BASIC WL"}
GUTSCHRIFT_ARTEN = {"381", "261", "262", "296", "308", "396", "420", "458", "532"}


def _profil_ohne_erechnung(profil: Optional[str]) -> Optional[str]:
    """MINIMUM bzw. BASIC WL (z. B. urn:factur-x.eu:1p0:minimum, urn:zugferd.de:2p0:basicwl)."""
    letzter = (profil or "").strip().lower().rsplit(":", 1)[-1]
    return PROFILE_KEINE_ERECHNUNG.get(letzter)


def pruefe_pflichtangaben(d: dict) -> list[str]:
    """Hinweise zu fehlenden Pflichtangaben und Rechenfehlern (leer = alles da)."""
    kleinbetrag = d["brutto"] is not None and abs(d["brutto"]) <= KLEINBETRAG
    # Issue #663 (Hinweis zsqo): Profil zuerst – MINIMUM/BASIC WL haben normgemäß keine Positionen,
    # sonst kämen nur verwirrende Meldungen zu fehlender Leistung und Menge
    profil = _profil_ohne_erechnung(d.get("profil"))
    if profil and not kleinbetrag:
        return [f"Die Datei hat das ZUGFeRD-Profil {profil}. Es enthält keine Rechnungspositionen und gilt nicht als "
                "E-Rechnung nach § 14 UStG, sondern als sonstige Rechnung. Das ist nur noch in der Übergangszeit "
                "zulässig. Bitte den Lieferanten um eine E-Rechnung im Profil EN 16931 (COMFORT) oder als XRechnung."]
    return gutschrift_vorzeichen(d) + _pflichtangaben(d, kleinbetrag)


def gutschrift_vorzeichen(d: dict) -> list[str]:
    """Gutschrift (381 u. a.) mit negativen Beträgen: nach EN 16931 sind die Beträge positiv, die Richtung
    ergibt sich aus der Art – sonst kehrt sich das Vorzeichen beim Anlegen der Gutschrift doppelt um."""
    if str(d.get("art") or "").strip() in GUTSCHRIFT_ARTEN and any(
            b is not None and b < 0 for b in (d["brutto"], d["netto"], d["positionssumme"])):
        return ["Die Gutschrift enthält negative Beträge. Nach EN 16931 sind die Beträge einer Gutschrift "
                "positiv, die Richtung ergibt sich aus der Art der Rechnung. Prüfe die Beträge, bevor du die "
                "Gutschrift anlegst, damit das Vorzeichen nicht doppelt umgekehrt wird."]
    return []


def _pflichtangaben(d: dict, kleinbetrag: bool) -> list[str]:
    ust_gesamt = d["ust"] if d["ust"] is not None else sum((s[2] or Decimal("0")) for s in d["steuern"])
    if not ust_gesamt or ust_gesamt <= 0:
        return []

    fehlt: list[str] = []
    if not d["lieferant_name"]:
        fehlt.append("Name des Lieferanten")
    if not (d["lieferant_strasse"] and d["lieferant_ort"]):
        fehlt.append("Anschrift des Lieferanten")
    if not kleinbetrag:
        if not d["empfaenger_name"]:
            fehlt.append("dein Name als Empfänger")
        if not (d["empfaenger_strasse"] and d["empfaenger_ort"]):
            fehlt.append("deine Anschrift als Empfänger")
        if not d["lieferant_steuer"]:
            fehlt.append("Steuernummer oder USt-IdNr. des Lieferanten")
        if not d["nummer"]:
            fehlt.append("Rechnungsnummer")
    if not d["datum"]:
        fehlt.append("Rechnungsdatum")
    if not kleinbetrag and not d["leistungsdatum"]:
        fehlt.append("Leistungsdatum oder Leistungszeitraum")
    if not d["zeilen_anzahl"] or d["zeilen_ohne_bezeichnung"]:
        fehlt.append("Bezeichnung der Leistung")
    if d["zeilen_ohne_menge"] and not kleinbetrag:
        fehlt.append("Menge")
    if not d["steuern"] or any(s[1] is None for s in d["steuern"]):
        fehlt.append("Steuersatz")
    if not kleinbetrag and any(s[0] is None or s[2] is None for s in d["steuern"]):
        fehlt.append("Entgelt und Steuerbetrag je Steuersatz")

    hinweise: list[str] = []
    if fehlt:
        hinweise.append(
            "Für den Vorsteuerabzug fehlen in der E-Rechnung Pflichtangaben (§ 14 Abs. 4 UStG): "
            + ", ".join(fehlt) + ". Bitte den Lieferanten um eine berichtigte Rechnung.")

    rechenfehler: list[str] = []
    for basis, satz, steuer, _kat in d["steuern"]:
        if basis is not None and satz is not None and steuer is not None:
            soll = (basis * satz / 100).quantize(Decimal("0.01"))
            if abs(soll - steuer) > TOLERANZ:
                rechenfehler.append(f"{satz.normalize():f} % auf {_fmt(basis)} ergibt {_fmt(soll)}, "
                                    f"ausgewiesen sind {_fmt(steuer)}")
    if d["steuern"] and d["ust"] is not None and all(s[2] is not None for s in d["steuern"]):
        summe = sum(s[2] for s in d["steuern"])
        if abs(summe - d["ust"]) > TOLERANZ:
            rechenfehler.append(f"Steuer je Satz zusammen {_fmt(summe)}, als Gesamtsteuer ausgewiesen {_fmt(d['ust'])}")
    if d["positionssumme"] is not None and d["zeilen_anzahl"] and abs(d["zeilen_summe"] - d["positionssumme"]) > TOLERANZ:
        rechenfehler.append(f"Positionen zusammen {_fmt(d['zeilen_summe'])}, als Summe ausgewiesen {_fmt(d['positionssumme'])}")
    if d["netto"] is not None and d["ust"] is not None and d["brutto"] is not None \
            and abs(d["netto"] + d["ust"] - d["brutto"]) > TOLERANZ:
        rechenfehler.append(f"Netto {_fmt(d['netto'])} plus Steuer {_fmt(d['ust'])} ergibt nicht "
                            f"den Gesamtbetrag {_fmt(d['brutto'])}")
    if rechenfehler:
        hinweise.append("Die Beträge in der E-Rechnung passen nicht zusammen: " + "; ".join(rechenfehler) + ".")
    return hinweise


def empfaenger_passt(empfaenger_name: Optional[str], unternehmen) -> bool:
    """Empfänger der Rechnung gegen die eigenen Stammdaten (Firmenname oder Nachname)."""
    if not empfaenger_name or unternehmen is None:
        return True
    name = empfaenger_name.casefold()
    kandidaten = [getattr(unternehmen, "firmenname", None), getattr(unternehmen, "nachname", None)]
    kandidaten = [k.strip().casefold() for k in kandidaten if k and k.strip()]
    if not kandidaten:
        return True
    return any(k in name or name in k for k in kandidaten)
