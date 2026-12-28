"""
ZUGFeRD 2.3 / FacturX EN 16931 (Comfort) – XML-Generierung und PDF-Einbettung.

Ablauf:
  1. generate_zugferd_xml()  → CII-XML als bytes
  2. generate_zugferd_pdf()  → ruft generate_rechnung_pdf() + bettet XML ein → PDF/A-3

Nur für Ausgangsrechnungen (typ='ausgang'), nicht für Entwürfe oder stornierte Rechnungen.
"""

import base64
from decimal import Decimal
from pathlib import Path
from typing import Optional

from database.connection import APP_DATA_DIR
from utils.dokument_adressen import adressfeld_adresse, empfaenger_email, name_fuer_adresse

# UN/ECE Rec 20 Einheitencodes
_EINHEIT_CODE: dict[str, str] = {
    "Stück": "C62", "Stk": "C62", "stk": "C62",
    "Std": "HUR", "Stunden": "HUR", "h": "HUR",
    "Min": "MIN", "Minuten": "MIN",
    "Tag": "DAY", "Tage": "DAY",
    "Woche": "WEE", "Wochen": "WEE",
    "Monat": "MON", "Monate": "MON",
    "kg": "KGM", "g": "GRM",
    "l": "LTR", "ml": "MLT",
    "m": "MTR", "m²": "MTK", "m2": "MTK",
    "m³": "MTQ", "m3": "MTQ", "km": "KMT",
    "Pauschal": "LS", "pauschal": "LS", "Pauschale": "LS",
}


def gtin_gueltig(ean: str | None) -> bool:
    """GTIN-8/12/13/14 mit korrekter Prüfziffer (Modulo 10, Gewichte 3/1 von rechts). Nur dann
    darf die EAN als GlobalID mit Schema 0160 in die E-Rechnung (eigene Hausnummern nicht)."""
    if not ean or not ean.isdigit() or len(ean) not in (8, 12, 13, 14):
        return False
    summe = sum(int(z) * (3 if i % 2 == 0 else 1) for i, z in enumerate(reversed(ean[:-1])))
    return (10 - summe % 10) % 10 == int(ean[-1])


def _einheit_code(einheit: str) -> str:
    return _EINHEIT_CODE.get(einheit, "C62")


def _d(wert) -> Decimal:
    """Geldbeträge immer als xx.xx – verhindert 1E+2-Notation bei Decimal-Division."""
    return Decimal(str(wert)).quantize(Decimal("0.01"))


def _eur(wert) -> str:
    """Betrag für Freitext (BT-22): 1.234,56 EUR."""
    return f"{_d(wert):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " EUR"


def _ust_satz(satz: Decimal) -> Decimal:
    """19.00 → 19, 7.00 → 7, 5.50 → 5.50 – normalize() ist sicher für kleine Prozentwerte."""
    return Decimal(str(satz)).quantize(Decimal("0.01")).normalize()


def _rabatt_text(rechnung) -> str:
    prozent = getattr(rechnung, "rabatt_prozent", None) or Decimal("0")
    if prozent and not getattr(rechnung, "rabatt_betrag", None):
        return f"Rabatt {format(Decimal(str(prozent)).normalize(), 'f').replace('.', ',')} %"  # 10 statt 1E+1
    return "Rabatt"


def _rabatt_je_satz(rechnung, steuern: dict, abzuege: list[dict]) -> dict[str, tuple[Decimal, Decimal]]:
    """Rechnungsrabatt je Steuersatz als (Netto, USt) – Differenz zwischen den Positionssummen und
    den gespeicherten Summen der Rechnung, anteilig nach Netto verteilt, Rest auf den größten Satz.
    So stimmt die XML auf den Cent mit PDF und Buchhaltung überein. Leer ohne Rabatt."""
    if not (getattr(rechnung, "rabatt_prozent", None) or getattr(rechnung, "rabatt_betrag", None)):
        return {}
    if not steuern:
        return {}
    abz_netto = sum((Decimal(str(a["netto"])) for a in abzuege), Decimal("0"))
    abz_ust = sum((Decimal(str(a["ust"])) for a in abzuege), Decimal("0"))
    ziel_netto = Decimal(str(rechnung.netto_gesamt or 0)) + abz_netto
    ziel_ust = Decimal(str(rechnung.ust_gesamt or 0)) + abz_ust
    summe_netto = sum((e["basis"] for e in steuern.values()), Decimal("0"))
    summe_ust = sum((e["betrag"] for e in steuern.values()), Decimal("0"))
    rabatt_netto = _d(summe_netto - ziel_netto)
    rabatt_ust = _d(summe_ust - ziel_ust)
    if not rabatt_netto and not rabatt_ust:
        return {}
    keys = sorted(steuern, key=lambda k: abs(steuern[k]["basis"]), reverse=True)
    ergebnis: dict[str, tuple[Decimal, Decimal]] = {}
    for k in keys[1:]:
        anteil = steuern[k]["basis"] / summe_netto if summe_netto else Decimal("0")
        ust_anteil = steuern[k]["betrag"] / summe_ust if summe_ust else Decimal("0")
        ergebnis[k] = (_d(rabatt_netto * anteil), _d(rabatt_ust * ust_anteil))
    ergebnis[keys[0]] = (
        rabatt_netto - sum((n for n, _ in ergebnis.values()), Decimal("0")),
        rabatt_ust - sum((u for _, u in ergebnis.values()), Decimal("0")),
    )
    return {k: v for k, v in ergebnis.items() if v[0] or v[1]}


def _kunde_name(kunde) -> str:
    if kunde.firmenname:
        return kunde.firmenname
    teile = [t for t in [kunde.vorname, kunde.nachname] if t]
    return " ".join(teile) if teile else "Unbekannt"


# Issue #467: Steuerkategorie (UNTDID 5305) und Befreiungsgrund (BT-120/121) je Sonderfall der
# Rechnung. Vorher bekam jede 0-%-Position "Z" (Nullsatz) - formal gültig, inhaltlich falsch.
_SONDERFALL_KATEGORIE = {
    "ist_reverse_charge":     ("AE", "VATEX-EU-AE", "Steuerschuldnerschaft des Leistungsempfängers"),
    "ist_rc_inland":          ("AE", "VATEX-EU-AE", "Steuerschuldnerschaft des Leistungsempfängers"),  # Migration 221
    "ist_eu_lieferung":       ("K",  "VATEX-EU-IC", "Steuerfreie innergemeinschaftliche Lieferung"),
    "ist_ausfuhrlieferung":   ("G",  "VATEX-EU-G",  "Steuerfreie Ausfuhrlieferung"),
    "ist_drittland_leistung": ("O",  "VATEX-EU-O",  "Nicht im Inland steuerbare Leistung"),
}


def _sonderfall(rechnung, unternehmen: dict | None = None) -> tuple[str, str | None, str] | None:
    """(Kategorie, Befreiungsgrund-Code, Befreiungsgrund-Text) des Rechnungs-Sonderfalls oder None.
    Die Flags schließen sich im Formular gegenseitig aus."""
    for flag, werte in _SONDERFALL_KATEGORIE.items():
        if getattr(rechnung, flag, False):
            return werte
    # Issue #492: steuerfreie Leistung nach § 4 UStG → Kategorie E mit Befreiungsgrund als Text
    # (BT-120); ein BT-121-Code ist bei E nicht Pflicht und für § 4 Nr. 14/21 nicht eindeutig
    if getattr(rechnung, "steuerfrei_4", False):
        from utils.pdf_rechnung_base import steuerfrei_4_hinweis
        text = steuerfrei_4_hinweis((unternehmen or {}).get("steuerbefreiung_4")).rstrip(".")
        return ("E", None, text)
    return None


def _steuerkategorie(ust_satz: Decimal, ist_kleinunternehmer: bool, sonderfall=None) -> str:
    if ust_satz > 0:
        return "S"
    if sonderfall:
        return sonderfall[0]
    return "E" if ist_kleinunternehmer else "Z"


def ist_oeffentlicher_auftraggeber(rechnung) -> bool:
    """Issue #530: Rechnung an einen öffentlichen Auftraggeber – dann ist die XRechnung-XML das
    Original und die PDF nur Sichtkopie."""
    kunde = getattr(rechnung, "kunde", None)
    return bool(kunde is not None and getattr(kunde, "oeffentlicher_auftraggeber", False))


def xrechnung_pflicht_fehler(rechnung, unternehmen: dict) -> list[str]:
    """Issue #530: Angaben, ohne die ein Rechnungsportal öffentlicher Auftraggeber die XRechnung
    ablehnt (BR-DE-1 Zahlungsanweisung, BR-DE-6/7 Kontakt Verkäufer, BT-10 Leitweg-ID,
    BT-49 elektronische Adresse des Käufers). Leer = alles da; nur für öffentliche Auftraggeber."""
    if not ist_oeffentlicher_auftraggeber(rechnung):
        return []
    from utils.leitweg_id import leitweg_id_fehler
    fehlend = []
    if not (unternehmen.get("telefon") or "").strip():
        fehlend.append("Telefon in den Unternehmensdaten")
    if not (unternehmen.get("email") or "").strip():
        fehlend.append("E-Mail in den Unternehmensdaten")
    if not (unternehmen.get("iban") or "").strip():
        fehlend.append("IBAN in den Unternehmensdaten")
    if leitweg_id_fehler(rechnung.kunde.leitweg_id):
        fehlend.append("gültige Leitweg-ID beim Kunden")
    if not empfaenger_email(rechnung):
        fehlend.append("E-Mail-Adresse beim Kunden")
    return fehlend


_RESERVIERTE_XML_NAMEN ={"xrechnung.xml", "factur-x.xml", "zugferd-invoice.xml", "order-x.xml"}


def _zugferd_anhang_dateien(rechnung) -> list[tuple]:
    """Vorhandene ZUGFeRD-Anhänge als (anhang, pfad, dateiname) – Dateinamen eindeutig, damit
    XML-Verweis (#ef=) und eingebettete PDF-Datei zusammenpassen (Issue #527)."""
    ergebnis = []
    vergeben: set[str] = set()
    for anhang in getattr(rechnung, "zugferd_anhaenge", []):
        beleg = anhang.beleg
        pfad = APP_DATA_DIR / "uploads" / beleg.dateiname
        if not pfad.exists():
            continue
        name = Path(beleg.original_name or beleg.dateiname).name or "anhang"
        stamm, endung = Path(name).stem, Path(name).suffix
        n = 1
        # Namen der Rechnungs-XML selbst sind reserviert (facturx würde den Anhang sonst verwerfen)
        while name.lower() in vergeben or name.lower() in _RESERVIERTE_XML_NAMEN:
            n += 1
            name = f"{stamm}-{n}{endung}"
        vergeben.add(name.lower())
        ergebnis.append((anhang, pfad, name))
    return ergebnis


def zugferd_pflicht_fehlend(unternehmen: dict) -> list[str]:
    """Pflichtangaben des Verkäufers, ohne die keine E-Rechnung entsteht (Issue #669:
    auch für die Statusanzeige in der Detailansicht)."""
    fehlend = []
    seller_name = (unternehmen.get("firmenname") or "").strip() or " ".join(filter(None, [
        (unternehmen.get("vorname") or "").strip(), (unternehmen.get("nachname") or "").strip()]))
    if not seller_name:
        fehlend.append("Firmenname oder Vor-/Nachname")
    for label, feld in (("Straße", "strasse"), ("PLZ", "plz"), ("Ort", "ort")):
        if not str(unternehmen.get(feld) or "").strip():
            fehlend.append(label)
    if not str(unternehmen.get("steuernummer") or "").strip() and not str(unternehmen.get("ust_idnr") or "").strip():
        fehlend.append("Steuernummer oder USt-IdNr.")
    return fehlend


def generate_zugferd_xml(rechnung, unternehmen: dict) -> bytes:
    """Erzeugt das ZUGFeRD 2.3 / FacturX EN 16931 (Comfort) XML als UTF-8-bytes."""
    # Pflichtfelder früh prüfen – gibt sprechenden Fehler statt kryptischem drafthorse-Crash
    _fehlend = zugferd_pflicht_fehlend(unternehmen)
    if _fehlend:
        raise ValueError(f"ZUGFeRD-Pflichtfelder in Unternehmensdaten fehlen: {', '.join(_fehlend)}")
    _seller_name = (unternehmen.get("firmenname") or "").strip() or " ".join(filter(None, [
        (unternehmen.get("vorname") or "").strip(), (unternehmen.get("nachname") or "").strip()]))

    from drafthorse.models.document import Document
    from drafthorse.models.accounting import ApplicableTradeTax, CategoryTradeTax, TradeAllowanceCharge
    from drafthorse.models.note import IncludedNote
    from drafthorse.models.trade import LineItem
    from drafthorse.models.party import TaxRegistration
    from drafthorse.models.payment import PaymentMeans, PaymentTerms
    from drafthorse.models.references import AdditionalReferencedDocument

    ist_ku = unternehmen.get("ist_kleinunternehmer", False)
    sonderfall = _sonderfall(rechnung, unternehmen)
    # Kategorie O (nicht steuerbar): die Rechnung darf keine USt-IdNr. von Verkäufer oder Käufer
    # enthalten (BR-O-02) und die Positionen keinen Steuersatz (BR-O-05)
    ist_nicht_steuerbar = bool(sonderfall and sonderfall[0] == "O")

    doc = Document()
    doc.context.business_parameter.id = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"
    # BT-24: XRechnung-Kennung nur für Rechnungen an öffentliche Auftraggeber (Issue #663-Nebenfund) –
    # dort sind die XRechnung-Pflichtangaben (u. a. E-Mail des Kunden BT-49, Leitweg-ID) abgesichert.
    # Sonst EN 16931 (ZUGFeRD COMFORT): eine XRechnung-Kennung ohne Käufer-E-Mail verstößt gegen
    # PEPPOL-EN16931-R010. Seit 3bd5c9fb (April 2026) stand die XRechnung-Kennung in jeder Rechnung.
    doc.context.guideline_parameter.id = (
        "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
        if ist_oeffentlicher_auftraggeber(rechnung) else "urn:cen.eu:en16931:2017")
    doc.header.id._text = rechnung.rechnungsnummer or str(rechnung.id)
    # UNTDID 1001: Abschlagsrechnung = Teilrechnung (326), Gutschrift = Gutschriftsanzeige (381),
    # sonst Rechnung (380); alle in XRechnung zugelassen (BR-DE-17).
    # Gutschriften sind intern negativ gespeichert (negative Mengen). Eine 381 trägt dagegen
    # positive Beträge - die Art kehrt die Richtung schon um. Deshalb wird beim Schreiben jeder
    # Betrag und jede Menge mit vz = -1 multipliziert; gerechnet wird intern wie bisher.
    dokument_typ = getattr(rechnung, "dokument_typ", None)
    ist_gutschrift = dokument_typ == "Gutschrift"
    vz = Decimal("-1") if ist_gutschrift else Decimal("1")

    def _vz(wert) -> Decimal:
        # ohne "-0.00" (scheitert z. B. an BR-CO-11/BR-E-09)
        v = _d(vz * _d(wert))
        return v if v != 0 else abs(v)

    doc.header.type_code._text = {"Abschlagsrechnung": "326", "Gutschrift": "381"}.get(dokument_typ, "380")
    doc.header.issue_date_time._value = rechnung.datum

    # Issue #474: eigene BT-22-Bemerkung hat Vorrang - dann bleiben die Notizen reiner
    # PDF-Fußtext; ohne sie gehen wie bisher die Notizen in BT-22
    bemerkung = (getattr(rechnung, "bemerkung_erechnung", None) or "").strip() or rechnung.notizen
    if bemerkung:
        note = IncludedNote()
        note.subject_code._text = "AAI"
        note.content._text = bemerkung
        doc.header.notes.add(note)

    # ── Verkäufer ─────────────────────────────────────────────────────────────
    seller = doc.trade.agreement.seller
    seller.name = _seller_name
    seller.address.line_one = f"{unternehmen['strasse']} {unternehmen.get('hausnummer') or ''}".strip()
    seller.address.postcode = unternehmen["plz"]
    seller.address.city_name = unternehmen["ort"]
    seller.address.country_id = unternehmen.get("land", "DE")

    mit_ust_idnr = bool(unternehmen.get("ust_idnr")) and not ist_nicht_steuerbar
    if mit_ust_idnr:
        reg = TaxRegistration()
        reg.id = ("VA", unternehmen["ust_idnr"])
        seller.tax_registrations.add(reg)
    elif unternehmen.get("steuernummer"):
        reg = TaxRegistration()
        reg.id = ("FC", unternehmen["steuernummer"])
        seller.tax_registrations.add(reg)

    # BR-CO-26: ohne USt-IdNr. (bei Kategorie O verboten, bei Kleinunternehmern oft nicht
    # vorhanden) braucht es eine Verkäuferkennung - Handelsregisternummer (BT-30), sonst die
    # Steuernummer als Verkäuferkennung (BT-29) (Issue #467, Kleinunternehmer: Meldung Markus)
    if not mit_ust_idnr:
        if unternehmen.get("handelsregister_nr"):
            seller.legal_organization.id = unternehmen["handelsregister_nr"]
        elif unternehmen.get("steuernummer"):
            seller.id = unternehmen["steuernummer"]

    # BT-34: Elektronische Adresse des Verkäufers (XRechnung-Pflichtfeld)
    if unternehmen.get("email"):
        seller.electronic_address.uri_ID = ("EM", unternehmen["email"])

    # BR-DE-2 / BR-DE-5: SELLER CONTACT (BG-6) mit BT-41 (DepartmentName) ist XRechnung-Pflicht
    seller.contact.department_name._text = _seller_name
    if unternehmen.get("telefon"):
        seller.contact.telephone.number = unternehmen["telefon"]
    if unternehmen.get("email"):
        seller.contact.email.address = unternehmen["email"]

    # ── Käufer ────────────────────────────────────────────────────────────────
    buyer = doc.trade.agreement.buyer
    if rechnung.kunde:
        k = rechnung.kunde
        # Issue #495: gewählte Rechnungsadresse (Filiale) statt Stammanschrift; Name wie im PDF –
        # eigener Name/Firma der Adresse, sonst der Kunde
        anschrift = adressfeld_adresse(rechnung) or k
        kaeufer_name = name_fuer_adresse(anschrift, k) if anschrift is not k else _kunde_name(k)
        buyer.name = kaeufer_name
        if anschrift.strasse:
            buyer.address.line_one = f"{anschrift.strasse} {anschrift.hausnummer or ''}".strip()
        if anschrift is not k and (anschrift.bezeichnung or "").strip():
            buyer.address.line_two = anschrift.bezeichnung.strip()
        elif anschrift is k and (getattr(k, "adresszusatz", None) or "").strip():
            buyer.address.line_two = k.adresszusatz.strip()  # Issue #720 (BT-51)
        if anschrift.plz:
            buyer.address.postcode = anschrift.plz
        if anschrift.ort:
            buyer.address.city_name = anschrift.ort
        buyer.address.country_id = anschrift.land or "DE"
        # BT-49: Elektronische Adresse des Käufers (empfohlen)
        mail = empfaenger_email(rechnung)
        if mail:
            buyer.electronic_address.uri_ID = ("EM", mail)
        # BT-48: USt-IdNr. des Käufers - Pflicht bei Reverse Charge und ig. Lieferung (BR-AE-02,
        # BR-IC-02), bei Kategorie O dagegen verboten (BR-O-02) (Issue #467)
        if getattr(k, "ust_idnr", None) and k.ust_idnr.strip() and not ist_nicht_steuerbar:
            reg = TaxRegistration()
            reg.id = ("VA", k.ust_idnr.strip().replace(" ", ""))
            buyer.tax_registrations.add(reg)
    else:
        kaeufer_name = rechnung.partner_freitext or "Kunde"
        buyer.name = kaeufer_name

    # BT-80: Lieferland - Pflicht bei ig. Lieferung (BR-IC-12); XRechnung verlangt dann die
    # vollständige Lieferanschrift (BR-DE-10/11: Ort, PLZ). Lieferadresse vor Kundenadresse.
    # Issue #495: abweichende Lieferadresse auch ohne ig. Lieferung als Lieferanschrift (BG-15)
    lieferadresse = getattr(rechnung, "lieferadresse", None) if rechnung.kunde else None
    if (sonderfall and sonderfall[0] == "K") or lieferadresse is not None:
        quelle = lieferadresse or rechnung.kunde
        ship_to = doc.trade.delivery.ship_to
        if quelle is not None:
            # Als Text – buyer.name liefert ein drafthorse-Element, das sich nicht erneut zuweisen lässt
            ship_to.name = (getattr(quelle, "firmenname", None) or (getattr(quelle, "name", None) or "").strip()
                            or kaeufer_name)
            if quelle.strasse:
                ship_to.address.line_one = f"{quelle.strasse} {quelle.hausnummer or ''}".strip()
            if quelle.plz:
                ship_to.address.postcode = quelle.plz
            if quelle.ort:
                ship_to.address.city_name = quelle.ort
            ship_to.address.country_id = quelle.land or "DE"
        elif rechnung.partner_land:
            ship_to.name = kaeufer_name
            if rechnung.partner_plz:
                ship_to.address.postcode = rechnung.partner_plz
            if rechnung.partner_ort:
                ship_to.address.city_name = rechnung.partner_ort
            ship_to.address.country_id = rechnung.partner_land

    # BuyerReference (XRechnung-Pflichtfeld: Kundennummer oder Rechnungsnummer) – bei öffentlichen
    # Auftraggebern die Leitweg-ID, über die das Rechnungsportal die Rechnung zustellt (Issue #530)
    if ist_oeffentlicher_auftraggeber(rechnung) and rechnung.kunde.leitweg_id:
        doc.trade.agreement.buyer_reference = rechnung.kunde.leitweg_id
    elif rechnung.kunde and rechnung.kunde.kundennummer:
        doc.trade.agreement.buyer_reference = rechnung.kunde.kundennummer
    else:
        doc.trade.agreement.buyer_reference = rechnung.rechnungsnummer or str(rechnung.id)

    # BT-13: Bestellnummer des Kunden - Feld bewusst nur bei tatsächlich vorhandenem Wert
    # setzen, kein Platzhalter wie "keine Referenz" (führt bei Validatoren zu Fehlern, Issue #387).
    if rechnung.kunden_bestellnummer:
        doc.trade.agreement.buyer_order.issuer_assigned_id = rechnung.kunden_bestellnummer

    # ── Lieferdatum (XRechnung BR-13: Pflicht – Fallback auf Rechnungsdatum) ───
    doc.trade.delivery.event.occurrence._value = rechnung.leistung_von or rechnung.datum

    # ── Leistungszeitraum (BT-73/BT-74: Rechnungsperiode Beginn/Ende) ──────────
    # Nur bei echtem Zeitraum (beide Felder gesetzt) - ein einzelnes Leistungsdatum
    # ohne leistung_bis ist bereits oben als Lieferdatum (BT-72) abgebildet, siehe
    # identische Unterscheidung in pdf_rechnung_base.py.
    if rechnung.leistung_von and rechnung.leistung_bis:
        doc.trade.settlement.period.start._value = rechnung.leistung_von
        doc.trade.settlement.period.end._value = rechnung.leistung_bis

    # ── Rechnungsbegleitende Dokumente (Stundennachweis, Vertrag u.ä.) ─────────
    # Werden als AdditionalReferencedDocument mit eingebettetem Base64-Anhang in die
    # PDF/A-3 aufgenommen (Issue #383) - TypeCode 916 ("Referenced document") ist die in
    # ZUGFeRD/Factur-X übliche Kennung für generische Anhänge ohne eigenen Beleg-Typ.
    # Issue #527: zusätzlich als eigene Datei im PDF-Container (Büroklammer im PDF-Viewer) –
    # URIID "#ef=<Dateiname>" verweist nach Factur-X-Konvention auf diese eingebettete Datei.
    # Die Base64-Kopie bleibt, weil viele Empfänger (XRechnung/ERP) nur die XML auslesen.
    for anhang, pfad, dateiname in _zugferd_anhang_dateien(rechnung):
        beleg = anhang.beleg
        ref_doc = AdditionalReferencedDocument()
        ref_doc.issuer_assigned_id = str(anhang.id)
        ref_doc.uri_id = f"#ef={dateiname}"
        ref_doc.type_code._text = "916"
        ref_doc.name = anhang.bezeichnung or beleg.original_name
        inhalt_b64 = base64.b64encode(pfad.read_bytes()).decode("ascii")
        ref_doc.attached_object = (
            beleg.mime_type or "application/octet-stream",
            dateiname,
            inhalt_b64,
        )
        doc.trade.agreement.additional_references.add(ref_doc)

    # ── Fälligkeitsdatum + Zahlungshinweis ───────────────────────────────────
    iban = unternehmen.get("iban") or ""
    bic  = unternehmen.get("bic") or ""
    if rechnung.faellig_am or iban:
        pt = PaymentTerms()
        faellig_str = rechnung.faellig_am.strftime("%d.%m.%Y") if rechnung.faellig_am else "sofort"
        offen = _d(rechnung.brutto_gesamt or 0) - _d(rechnung.bezahlt_betrag or 0)
        betrag_str = f"{offen:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " \u20ac"
        if ist_gutschrift:
            # kein Zahlungsaufruf an den Kunden ("Bitte überweisen Sie -50,00 €")
            betrag_abs = f"{abs(offen):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"
            hinweis = f"Gutschrift über {betrag_abs}."
        elif iban and rechnung.typ == "ausgang":
            hinweis = (
                f"Bitte \u00fcberweisen Sie {betrag_str} bis {faellig_str} "
                f"unter Angabe der Rechnungsnummer {rechnung.rechnungsnummer or ''} "
                f"auf IBAN {iban}"
            )
            if bic:
                hinweis += f"  \u00b7  BIC {bic}"
            hinweis += "."
        else:
            hinweis = f"Zahlbar bis {faellig_str}."
        pt.description._text = hinweis
        if rechnung.faellig_am:
            pt.due._value = rechnung.faellig_am
        doc.trade.settlement.terms.add(pt)

    # ── Zahlungsweise (SEPA-Überweisung) ──────────────────────────────────────
    if unternehmen.get("iban"):
        pm = PaymentMeans()
        pm.type_code._text = "58"
        pm.payee_account.iban = unternehmen["iban"]
        # Issue #604: Kontoinhaber (BT-85) nur, wenn unter Einstellungen → Konten gepflegt
        if (unternehmen.get("kontoinhaber") or "").strip():
            pm.payee_account.account_name = unternehmen["kontoinhaber"].strip()
        if unternehmen.get("bic"):
            pm.payee_institution.bic = unternehmen["bic"]
        doc.trade.settlement.payment_means.add(pm)

    # ── Verwendungszweck ──────────────────────────────────────────────────────
    doc.trade.settlement.payment_reference = rechnung.rechnungsnummer or str(rechnung.id)

    # ── Währung ───────────────────────────────────────────────────────────────
    doc.trade.settlement.currency_code = "EUR"

    # ── Positionen ────────────────────────────────────────────────────────────
    # rechnungspositionen.netto ist seit Migration 139 (Issue #332) der reine
    # Nettoeinzelpreis (Stückpreis, VOR Menge und Rabatt) - .brutto/.ust_betrag sind
    # dagegen bereits fertige Positionssummen (Menge x Einzelpreis, NACH Rabatt).
    # brutto - ust_betrag ergibt daher die korrekte Netto-Positionssumme, unabhängig
    # vom eingabemodus (netto/brutto) - direkt pos.netto als Zeilensumme zu verwenden
    # ignorierte Menge und Rabatt komplett (Issue #389).
    # Issue #600: Schlussrechnung - die Positionen bilden die GESAMTE Leistung ab, die verrechneten
    # Abschlagsrechnungen gehen als Vorauszahlung in BT-113 (brutto) statt als negative Zeile.
    # BT-113 kann die darin enthaltene Steuer nicht aufschlüsseln; § 14 Abs. 5 Satz 2 UStG verlangt
    # aber Entgelt und Steuerbetrag je Abschlag - deshalb zusätzlich die Aufstellung als
    # Bemerkung (BT-22) und, bei genau einem Abschlag, der Verweis auf ihn (BG-3, in CII nur 0..1).
    from utils.pdf_rechnung_base import abschlag_abzuege, ist_abschlag_abzug
    abzuege = abschlag_abzuege(rechnung.positionen)
    leistung_positionen = [p for p in rechnung.positionen if not ist_abschlag_abzug(p)]
    if abzuege:
        note = IncludedNote()
        note.subject_code._text = "AAI"
        note.content._text = "Abzüglich bereits gezahlter Abschlagsrechnungen: " + "; ".join(
            f"{a['bezeichnung']}: netto {_eur(a['netto'])}"
            + "".join(f", USt {str(_ust_satz(s)).replace('.', ',')} % {_eur(u)}" for s, u in a["ust_je_satz"])
            + f", brutto {_eur(a['brutto'])}"
            for a in abzuege
        )
        doc.header.notes.add(note)
        if len(abzuege) == 1 and abzuege[0]["nummer"] and abzuege[0]["datum"] and not ist_gutschrift:
            ref = doc.trade.settlement.invoice_referenced_document
            ref.issuer_assigned_id = abzuege[0]["nummer"]
            ref.issue_date_time = abzuege[0]["datum"]

    # BT-25/BT-26: Gutschrift verweist auf die Rechnung, die sie korrigiert
    if ist_gutschrift and rechnung.gutschrift_zu_rechnung_id:
        from sqlalchemy.orm import object_session
        from database.models import Rechnung as _Rechnung
        _sess = object_session(rechnung)
        original = _sess.get(_Rechnung, rechnung.gutschrift_zu_rechnung_id) if _sess else None
        if original is not None and original.rechnungsnummer:
            ref = doc.trade.settlement.invoice_referenced_document
            ref.issuer_assigned_id = original.rechnungsnummer
            ref.issue_date_time = original.datum

    for pos in sorted(leistung_positionen, key=lambda p: p.position_nr):
        li = LineItem()
        li.document.line_id._text = str(pos.position_nr)
        li.product.name = pos.beschreibung or "-"
        # Migration 222: Formularfelder des Artikels (wie auf dem PDF) als Artikelbeschreibung BT-154
        from utils.zusatzfelder import positionszeile
        _angaben = positionszeile(pos, rechnung)
        if _angaben:
            li.product.description = _angaben
        # Migration 239: EAN des Artikels als Artikelkennung BT-157 (Schema 0160 = GTIN), nur gültige GTIN
        _ean = getattr(getattr(pos, "artikel", None), "ean", None)
        if gtin_gueltig(_ean):
            li.product.global_id = ("0160", _ean)

        netto_gesamt = _d(pos.brutto or 0) - _d(pos.ust_betrag or 0)

        # Nettopreis pro Einheit (nach Rabatt) - BT-146
        einheit_code = _einheit_code(pos.einheit)
        netto_pro_einheit = _d(netto_gesamt / pos.menge) if pos.menge else netto_gesamt
        li.agreement.net.amount = netto_pro_einheit
        li.agreement.net.basis_quantity = (Decimal("1"), einheit_code)

        # Menge
        li.delivery.billed_quantity = (_vz(pos.menge), einheit_code)

        # Steuer auf Position – nur Kategorie+Satz, kein Betrag (EN16931-Regel)
        li.settlement.trade_tax.type_code = "VAT"
        li.settlement.trade_tax.category_code = _steuerkategorie(pos.ust_satz, ist_ku, sonderfall)
        if not ist_nicht_steuerbar:  # BR-O-05: bei O kein Steuersatz
            li.settlement.trade_tax.rate_applicable_percent = _ust_satz(pos.ust_satz)

        # Issue #594: Leistungsdatum der Position als Leistungszeitraum der Zeile (BT-134/BT-135,
        # Beginn = Ende) - nur wenn die Position ein eigenes Datum hat
        if getattr(pos, "leistungsdatum", None):
            li.settlement.period.start._value = pos.leistungsdatum
            li.settlement.period.end._value = pos.leistungsdatum

        # Zeilensumme (BT-131) – Menge x Einzelpreis, nach Rabatt
        li.settlement.monetary_summation.total_amount = _vz(netto_gesamt)

        doc.trade.items.add(li)

    # ── Steuer-Zusammenfassung (pro USt-Satz) ─────────────────────────────────
    steuern: dict[str, dict] = {}
    for pos in leistung_positionen:
        key = str(pos.ust_satz)
        if key not in steuern:
            steuern[key] = {"satz": pos.ust_satz, "basis": Decimal("0"), "betrag": Decimal("0")}
        steuern[key]["basis"] += _d(pos.brutto or 0) - _d(pos.ust_betrag or 0)
        steuern[key]["betrag"] += _d(pos.ust_betrag or 0)

    # ── Rechnungsrabatt als Abschlag auf Belegebene (BG-20) ────────────────────
    # Bisher fehlte der Rabatt in der XML ganz: Positionen und Summen ohne Rabatt, die E-Rechnung
    # wich vom PDF und vom gespeicherten Betrag ab. Je Steuersatz ein Abschlag; Höhe so, dass die
    # Summen exakt den gespeicherten Werten der Rechnung entsprechen (Leistung nach Rabatt =
    # gespeicherte Summe + verrechnete Abschläge, die vom Rabatt ausgenommen sind).
    rabatt_je_satz = _rabatt_je_satz(rechnung, steuern, abzuege)
    for key, (r_netto, r_ust) in rabatt_je_satz.items():
        steuern[key]["basis"] -= r_netto
        steuern[key]["betrag"] -= r_ust
        ac = TradeAllowanceCharge()
        ac.indicator = False
        ac.actual_amount = _vz(r_netto)
        ac.reason_code = "95"  # UNTDID 5189: Discount
        ac.reason = _rabatt_text(rechnung)
        kategorie = _steuerkategorie(steuern[key]["satz"], ist_ku, sonderfall)
        cat = CategoryTradeTax()
        cat.type_code = "VAT"
        cat.category_code = kategorie
        if kategorie != "O":  # BR-O-06: Abschlag „nicht steuerbar“ ohne Steuersatz
            cat.rate_applicable_percent = _ust_satz(steuern[key]["satz"])
        ac.trade_tax.add(cat)
        doc.trade.settlement.allowance_charge.add(ac)

    for eintrag in steuern.values():
        tax = ApplicableTradeTax()
        tax.type_code = "VAT"
        kategorie = _steuerkategorie(eintrag["satz"], ist_ku, sonderfall)
        tax.category_code = kategorie
        # Kopf-Ebene immer mit Satz (XRechnung BR-DE-14, bei O: 0) - nur die Positionen von
        # Kategorie O tragen keinen Satz (BR-O-05)
        tax.rate_applicable_percent = _ust_satz(eintrag["satz"])
        tax.basis_amount = _vz(eintrag["basis"])
        tax.calculated_amount = _vz(eintrag["betrag"])
        if sonderfall and kategorie == sonderfall[0]:
            if sonderfall[1]:
                tax.exemption_reason_code = sonderfall[1]
            tax.exemption_reason = sonderfall[2]
        elif ist_ku and eintrag["satz"] == 0:
            tax.exemption_reason = "Umsatzsteuerbefreiung gemäß §19 UStG"
        doc.trade.settlement.trade_tax.add(tax)

    # ── Gesamtsummen ──────────────────────────────────────────────────────────
    # BR-CO-10/BR-CO-14: aus Positionen berechnen, nicht DB-Summen verwenden
    allowance_total = sum((n for n, _ in rabatt_je_satz.values()), Decimal("0"))
    tax_basis_total = sum(e["basis"]  for e in steuern.values())  # nach Rabatt
    line_total = tax_basis_total + allowance_total                  # Summe der Positionen
    tax_total  = sum(e["betrag"] for e in steuern.values())
    grand_total = tax_basis_total + tax_total
    # bereits auf diese Rechnung gezahlt + verrechnete Abschlagsrechnungen (Issue #600)
    prepaid     = (rechnung.bezahlt_betrag or Decimal("0")) + sum((a["brutto"] for a in abzuege), Decimal("0"))

    ms = doc.trade.settlement.monetary_summation
    ms.line_total      = _vz(line_total)
    ms.charge_total    = Decimal("0.00")
    ms.allowance_total = _vz(allowance_total)
    ms.tax_basis_total = _vz(tax_basis_total)
    ms.tax_total       = (_vz(tax_total), "EUR")
    ms.grand_total     = _vz(grand_total)
    ms.prepaid_total   = _vz(prepaid)
    ms.due_amount      = _vz((grand_total - prepaid))

    # EXTENDED-Schema nötig damit DefinedTradeContact (BR-DE-2) serialisiert wird
    xml = doc.serialize(schema="FACTUR-X_EXTENDED")

    # XML-Deklaration: einfache Anführungszeichen → doppelte, utf-8 → UTF-8
    xml = xml.replace(b"<?xml version='1.0' encoding='utf-8'?>",
                      b'<?xml version="1.0" encoding="UTF-8"?>')

    # xmlns:xsi entfernen (unused, stört manche XSLT-Renderer wie hellocash)
    xml = xml.replace(b' xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"', b'')

    # Namespace-Reihenfolge im Root-Element korrigieren: rsm, ram, qdt, udt, xs
    # (hellocash zeigt sonst nur rohen XML-Baum statt formatierter eRechnung)
    import re as _re
    _m = _re.search(rb'<rsm:CrossIndustryInvoice([^>]*)>', xml)
    if _m:
        _ns_map: dict[str, str] = {}
        for _nm in _re.finditer(rb'xmlns:(\w+)="([^"]*)"', _m.group(1)):
            _ns_map[_nm.group(1).decode()] = _nm.group(2).decode()
        _order = ["rsm", "ram", "qdt", "udt", "xs"]
        _attrs = [f'xmlns:{p}="{_ns_map[p]}"' for p in _order if p in _ns_map]
        _attrs += [f'xmlns:{p}="{u}"' for p, u in _ns_map.items() if p not in _order]
        _new_tag = ('<rsm:CrossIndustryInvoice ' + ' '.join(_attrs) + '>').encode()
        xml = xml[:_m.start()] + _new_tag + xml[_m.end():]

    return xml


def generate_zugferd_pdf(rechnung, unternehmen: dict, ist_netto: bool = True,
                         vorlage: Optional[int] = None) -> bytes:
    """Erzeugt ein ZUGFeRD PDF/A-3 – normales PDF + eingebettetes XRechnung-XML.

    vorlage: PDF-Vorlage für das sichtbare PDF; None = unternehmen["pdf_vorlage"]. Bis
    Issue #556 war hier fest die Standard-Vorlage verdrahtet – mit ZUGFeRD wechselte eine
    Rechnung in der Vorlage „Sandra grün“ beim Finalisieren ins Standardlayout.

    ist_netto: Erfassungsmodus der Rechnung (rechnung.eingabemodus, Issue #332) - bestimmt nur,
    wie das sichtbare PDF den gespeicherten Einzelpreis liest. Bisher fest Netto, deshalb hing
    die ZUGFeRD-Auslösung versehentlich am Netto-Modus (Issue #534). Die XML ist unabhängig
    vom Modus (Positionssummen aus brutto - ust_betrag, Issue #389)."""
    # saxonche ist Top-Level-Import in facturx aber wird nur für XSD/Schematron-Validierung
    # gebraucht – wir nutzen check_xsd=False, check_schematron=False. Falls saxonche im
    # PyInstaller-Build nicht korrekt gebündelt ist, Stub eintragen damit der Import nicht fehlschlägt.
    import sys, types
    if "saxonche" not in sys.modules:
        try:
            import saxonche  # noqa: F401
        except (ImportError, OSError):
            sys.modules["saxonche"] = types.ModuleType("saxonche")

    import facturx
    import facturx.facturx as _fx
    from utils.pdf_rechnung import generate_rechnung_pdf
    from utils.pdf_rechnung_vorlage1 import generate_rechnung_pdf_vorlage1

    if vorlage is None:
        vorlage = int(unternehmen.get("pdf_vorlage") or 0)
    # sRGB-OutputIntent für PDF/A-3-Konformität
    erzeuge = generate_rechnung_pdf_vorlage1 if vorlage == 1 else generate_rechnung_pdf
    pdf_bytes = erzeuge(rechnung, unternehmen, ist_kopie=False, ist_entwurf=False,
                        mit_output_intent=True, ist_netto=ist_netto)
    xml_bytes = generate_zugferd_xml(rechnung, unternehmen)

    # XRechnung-Profil in facturx registrieren (einmalig; idempotent)
    if "xrechnung" not in _fx.FACTURX_LEVEL2xsd:
        _fx.FACTURX_LEVEL2xsd["xrechnung"] = _fx.FACTURX_LEVEL2xsd["en16931"]
    if "xrechnung" not in _fx.FACTURX_LEVEL2xmp:
        _fx.FACTURX_LEVEL2xmp["xrechnung"] = "XRECHNUNG"

    # Pflicht-Dateiname für XRechnung laut ZUGFeRD 2.3.2 §6.2
    _orig_fname = _fx.FACTURX_FILENAME
    _fx.FACTURX_FILENAME = "xrechnung.xml"

    # generate_from_binary nutzt NamedTemporaryFile ohne delete=False – auf Windows
    # kann die Temp-Datei nicht von einem zweiten Handle geöffnet werden (PermissionError).
    # Workaround: Temp-Datei selbst anlegen, generate_from_file aufrufen, dann einlesen.
    import tempfile, os
    tmp = tempfile.NamedTemporaryFile(prefix="facturx-", suffix=".pdf", delete=False)
    try:
        tmp.write(pdf_bytes)
        tmp.flush()
        tmp.close()  # explizit schließen damit generate_from_file es öffnen kann (Windows)
        _fx.generate_from_file(
            tmp.name,
            xml_bytes,
            flavor="factur-x",
            level="xrechnung",
            check_xsd=False,
            check_schematron=False,
            xmp_compression=False,
            afrelationship="alternative",
            # Issue #527: rechnungsbegleitende Dokumente auch als eigene Dateien im Container
            attachments={
                dateiname: {
                    "filedata": pfad.read_bytes(),
                    "description": anhang.bezeichnung or anhang.beleg.original_name or dateiname,
                    "afrelationship": "supplement",
                }
                for anhang, pfad, dateiname in _zugferd_anhang_dateien(rechnung)
            } or None,
        )
        with open(tmp.name, "rb") as f:
            result = f.read()
    finally:
        _fx.FACTURX_FILENAME = _orig_fname
        try:
            os.unlink(tmp.name)
        except OSError:
            pass

    return result
