"""
Startwerte für die Datenbank:
- Standard-Kategorien (SKR03/SKR04 + EKS-Zuordnung nach offiziellem Formular 04/2025)
- EU-Mitgliedsstaaten
"""

import json
from sqlalchemy.orm import Session
from .models import Kategorie, EuLand, Nummernkreis, BankTemplate, Mahnstufe

DURCHLAUFENDE_POSTEN_BESCHREIBUNG = (
    "Beträge, die nur durch deine Kasse laufen und weder Einnahme noch Ausgabe sind, z. B. eine "
    "versehentlich doppelt erhaltene Zahlung: Eingang und Rückzahlung beide hierauf buchen. "
    "Zählt weder in der EÜR noch in der Umsatzsteuer-Voranmeldung."
)

# Umbuchung zwischen eigenen Konten: Bank ↔ Bank, Bank ↔ PayPal, Bank ↔ Kasse. Konten laut
# DATEV-Kontenrahmen 2026: SKR03 1360 / SKR04 1460 „Geldtransit“.
GELDTRANSIT_NAME = "Geldtransit"
GELDTRANSIT_KONTEN = {"SKR03": "1360", "SKR04": "1460"}
GELDTRANSIT_BESCHREIBUNG = (
    "Geld, das zwischen deinen eigenen Konten wandert, z. B. vom Geschäftskonto aufs Rücklagenkonto, "
    "auf PayPal oder als Abhebung in die Kasse. Beide Seiten hierauf buchen: die Abbuchung als Ausgabe, "
    "den Eingang als Einnahme. Zählt weder in der EÜR noch in der Umsatzsteuer-Voranmeldung."
)

# Guthaben aus Überzahlungen (Kunden- und Lieferantenguthaben, Nebenfund Issue #502): der
# Überschuss liegt bis zur Verrechnung oder Rückzahlung auf diesem Konto. DATEV-Kontenrahmen 2026:
# SKR03 1371 / SKR04 1486 „Verrechnungskonto Gewinnermittlung § 4 Abs. 3 EStG, nicht ergebniswirksam“.
# Reverse Charge im Inland (§ 13b Abs. 2 Nr. 4/8 u. a., Abs. 5 UStG): Erlöskonto laut DATEV-Kontenrahmen 2026
# „Erlöse aus Leistungen, für die der Leistungsempfänger die Steuer nach § 13b UStG schuldet“,
# EÜR Zeile 16, UStVA KZ 60
RC_INLAND_KATEGORIE = {
    "name": "Erlöse § 13b UStG (Kunde schuldet die Steuer)", "kontenart": "Erlös",
    "konto_skr03": "8337", "konto_skr04": "4337", "eks_kategorie": "A1", "euer_zeile": 16,
    "vorsteuer_prozent": 0, "ust_satz_standard": 0,
    "beschreibung": "Bauleistungen, Gebäudereinigung u. a. an Unternehmer, die selbst die Steuer schulden "
                    "(§ 13b UStG) – wird bei Rechnungen mit dem Haken „§ 13b im Inland“ automatisch verwendet.",
}

# Verkauf eines Anlageguts: Erlös in EÜR-Zeile 19 (Kz 102), Konto „Erlöse aus Verkäufen
# Sachanlagevermögen 19 % USt (bei Buchgewinn)“ (DATEV-Kontenrahmen 2026). Den Restbuchwert
# (Zeile 38) setzt die EÜR selbst aus dem Anlagenverzeichnis ein, er wird nicht gebucht.
ANLAGENVERKAUF_KATEGORIE = {
    "name": "Erlöse aus Anlagenverkauf", "kontenart": "Erlös",
    "konto_skr03": "8820", "konto_skr04": "4845", "eks_kategorie": "A3", "euer_zeile": 19,
    "vorsteuer_prozent": 0, "ust_satz_standard": 19,
    "beschreibung": "Verkaufspreis eines Anlageguts (z. B. Kamera, Laptop, Fahrzeug). Verkaufsdatum im "
                    "Anlagenverzeichnis eintragen – den Restbuchwert rechnet die EÜR dann selbst ein.",
}

VERRECHNUNGSKONTO_NAME = "Verrechnungskonto Guthaben"
VERRECHNUNGSKONTO_KONTEN = {"SKR03": "1371", "SKR04": "1486"}
VERRECHNUNGSKONTO_BESCHREIBUNG = (
    "Bucht RechnungsFee selbst: Zahlt jemand mehr als die Rechnung, liegt der Überschuss hier, bis er "
    "mit einer anderen Rechnung verrechnet oder zurückgezahlt wird. Zählt weder in der EÜR noch in der "
    "Umsatzsteuer-Voranmeldung."
)

# Issue #627: hieß „Fahrtkosten Privat-PKW (0,10 €/km)“ - der Betrag galt nur für die EKS
FAHRTKOSTEN_PKW_NAME = "Fahrtkosten Privat-PKW (km-Pauschale)"
FAHRTKOSTEN_PKW_ALTNAMEN = ("Fahrtkosten Privat-PKW (0,10 €/km)", "Fahrtkosten (km-Pauschale)")

# Kennzeichen kategorien.pauschale (Migration 225, Grundlage Pauschalen-Übersicht PR #643): Ausgaben
# ohne Beleg und ohne Zahlungsfluss. Auswertungen finden die Kategorien über das Kennzeichen, nie über
# den Namen (Namen ändern sich, siehe #627). Die Namen hier dienen nur dem einmaligen Backfill.
PAUSCHALE_HOMEOFFICE = "homeoffice"
PAUSCHALE_VERPFLEGUNG = "verpflegung"
PAUSCHALE_KM = "km"
PAUSCHALEN = (PAUSCHALE_HOMEOFFICE, PAUSCHALE_VERPFLEGUNG, PAUSCHALE_KM)
PAUSCHALEN_NAMEN = {
    "Homeoffice-Tagespauschale": PAUSCHALE_HOMEOFFICE,
    "Verpflegungsmehraufwand": PAUSCHALE_VERPFLEGUNG,
    FAHRTKOSTEN_PKW_NAME: PAUSCHALE_KM,
    **{alt: PAUSCHALE_KM for alt in FAHRTKOSTEN_PKW_ALTNAMEN},
}
FAHRTKOSTEN_PKW_ALTBESCHREIBUNG = "z. B. betriebliche Fahrten mit privatem PKW – 0,10 €/km Pauschale (Fahrtenbuch nötig)"
FAHRTKOSTEN_PKW_BESCHREIBUNG = (
    "Betriebliche Fahrten mit dem privaten PKW. Steuerlich 0,30 €/km (EÜR), für die EKS beim Jobcenter "
    "0,10 €/km. Die Kilometer trägst du in der Buchung ein, der Betrag wird berechnet. Fahrtenbuch bzw. "
    "Aufstellung der Fahrten aufbewahren."
)


STANDARD_KATEGORIEN = [
    # ── Tabelle A: Betriebseinnahmen ──────────────────────────────────────
    {"name": "Betriebseinnahmen",              "kontenart": "Erlös",   "konto_skr03": "8400", "konto_skr04": "4400", "eks_kategorie": "A1",    "euer_zeile": 15,   "vorsteuer_prozent": 0,   "ust_satz_standard": 19},
    {"name": "Betriebseinnahmen (7%)",         "kontenart": "Erlös",   "konto_skr03": "8300", "konto_skr04": "4300", "eks_kategorie": "A1",    "euer_zeile": 15,   "vorsteuer_prozent": 0,   "ust_satz_standard": 7},
    # Issue #480: 0-%-Einnahmen Regelbesteuerter → Zeile 16; Kleinunternehmer haben eine eigene
    # Kategorie (DATEV 8192/4184). Die EÜR schlüsselt zusätzlich je Buchung nach §19-Status um.
    {"name": "Betriebseinnahmen (0%)",         "kontenart": "Erlös",   "konto_skr03": "8100", "konto_skr04": "4100", "eks_kategorie": "A1",    "euer_zeile": 16,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0,
     "beschreibung": "Umsatzsteuerfreie (§ 4 UStG) oder nicht steuerbare Umsätze, 0 % nach § 12 Abs. 3 UStG (z. B. Photovoltaik), Reverse Charge. Als Kleinunternehmer „Betriebseinnahmen (Kleinunternehmer)“ verwenden."},
    {"name": "Betriebseinnahmen (Kleinunternehmer)", "kontenart": "Erlös", "konto_skr03": "8192", "konto_skr04": "4184", "eks_kategorie": "A1",  "euer_zeile": 12,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0,
     "beschreibung": "Einnahmen als Kleinunternehmer (§ 19 Abs. 1 UStG) – wird bei Rechnungen automatisch verwendet."},
    RC_INLAND_KATEGORIE,
    {"name": "Privatentnahme",                 "kontenart": "Privat",  "konto_skr03": "1800", "konto_skr04": "2100", "eks_kategorie": None,    "euer_zeile": 106,  "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Eigenverbrauch von Waren (19%)", "kontenart": "Erlös",   "konto_skr03": "8910", "konto_skr04": "4620", "eks_kategorie": "A2",    "euer_zeile": 21,   "vorsteuer_prozent": 0,   "ust_satz_standard": 19},
    {"name": "Eigenverbrauch von Waren (7%)",  "kontenart": "Erlös",   "konto_skr03": "8915", "konto_skr04": "4610", "eks_kategorie": "A2",    "euer_zeile": 21,   "vorsteuer_prozent": 0,   "ust_satz_standard": 7},
    {"name": "USt auf Eigenverbrauch",         "kontenart": "Aufwand", "konto_skr03": "1776", "konto_skr04": "3806", "eks_kategorie": "A5_2",  "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Sonstige Einnahmen",             "kontenart": "Erlös",   "konto_skr03": "8603", "konto_skr04": "4830", "eks_kategorie": "A3",    "euer_zeile": 16,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    ANLAGENVERKAUF_KATEGORIE,
    # Mahnwesen (docs/plan-mahnwesen.md): Mahngebühren gelten steuerlich als Schadensersatz
    # (§288 BGB), Verzugszinsen als Zinsertrag - beides nicht umsatzsteuerbar, daher getrennt
    # von den umsatzsteuerpflichtigen Betriebseinnahmen. euer_zeile noch offen (TODO im Plan).
    {"name": "Mahngebühren",                   "kontenart": "Erlös",   "konto_skr03": "2742", "konto_skr04": "4970", "eks_kategorie": "A3",    "euer_zeile": 16,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Verzugszinsen (Einnahme)",       "kontenart": "Erlös",   "konto_skr03": "2650", "konto_skr04": "7100", "eks_kategorie": "A3",    "euer_zeile": 16,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Zuwendungen von Dritten",        "kontenart": "Erlös",   "konto_skr03": "2747", "konto_skr04": "4982", "eks_kategorie": "A4",    "euer_zeile": 16,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0,
     "beschreibung": "z. B. Fördermittel, betriebliche Zuschüsse. Steuerfreie Zuschüsse wie der Gründungszuschuss (§ 93 SGB III) sind keine Betriebseinnahme – als Privateinlage buchen."},
    # Privateinlage ist kein EKS-Feld (nicht im offiziellen Formular)
    {"name": "Privateinlage",                  "kontenart": "Privat",  "konto_skr03": "1890", "konto_skr04": "2180", "eks_kategorie": None,    "euer_zeile": 107,  "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Umsatzsteuer (vereinnahmt)",     "kontenart": "Aufwand", "konto_skr03": "1776", "konto_skr04": "3806", "eks_kategorie": "A5_1",  "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    # A5_3: Erstattungen vom Finanzamt sind Einnahmen (EÜR Z.18); Konto 1790/3841 = Umsatzsteuerverbindlichkeiten Vorjahr
    {"name": "Umsatzsteuer-Erstattung FA",     "kontenart": "Erlös",   "konto_skr03": "1790", "konto_skr04": "3841", "eks_kategorie": "A5_3",  "euer_zeile": 18,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Vorsteuererstattung FA",         "kontenart": "Erlös",   "konto_skr03": "1790", "konto_skr04": "3841", "eks_kategorie": "A5_3",  "euer_zeile": 18,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    # ── Tabelle B Teil 1: Betriebsausgaben ───────────────────────────────
    {"name": "Wareneinkauf",                   "kontenart": "Aufwand", "konto_skr03": "3200", "konto_skr04": "5200", "eks_kategorie": "B1",    "euer_zeile": 27,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Wareneinkauf (7%)",              "kontenart": "Aufwand", "konto_skr03": "3200", "konto_skr04": "5200", "eks_kategorie": "B1",    "euer_zeile": 27,   "vorsteuer_prozent": 100, "ust_satz_standard": 7},
    {"name": "Wareneinkauf EU",                "kontenart": "Aufwand", "konto_skr03": "3425", "konto_skr04": "5425", "eks_kategorie": "B1",    "euer_zeile": 27,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    # Issue #325: ig. Erwerb (§1a UStG, obige "Wareneinkauf EU") setzt eine gültige USt-IdNr
    # beim Verkäufer voraus. Ohne USt-IdNr (EU-Kleinunternehmer-Äquivalent, Privatperson)
    # stellt der Verkäufer brutto mit ausländischer USt - die ist in Deutschland nicht
    # abziehbar. Bewusst NICHT Konto 3425 (das triggert die ig_erwerb-Sonderbehandlung).
    {"name": "Wareneinkauf EU (ohne USt-IdNr)", "kontenart": "Aufwand", "konto_skr03": "3200", "konto_skr04": "5200", "eks_kategorie": "B1", "euer_zeile": 27, "vorsteuer_prozent": 0, "ust_satz_standard": 0,
     "beschreibung": "EU-Lieferant ohne USt-IdNr (z. B. EU-Kleinunternehmer-Äquivalent, Privatperson) – Rechnung enthält ausländische USt, die in Deutschland nicht als Vorsteuer abziehbar ist. Kein innergemeinschaftlicher Erwerb (§1a UStG setzt gültige USt-IdNr beim Verkäufer voraus)."},
    {"name": "Wareneinkauf Nicht-EU",          "kontenart": "Aufwand", "konto_skr03": "3200", "konto_skr04": "5200", "eks_kategorie": "B1",    "euer_zeile": 27,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    # Drittland-Warenkäufe (Alibaba/Amazon/Ebay etc., Issue #315-Folgethema): zwei Fälle je
    # nachdem ob die USt beim Kauf schon im Preis steckte (Marktplatz als "deemed supplier",
    # IOSS-Verfahren bei Bestellwert ≤150 €) oder nicht (Direktimport, DHL kassiert ggf. nach).
    {"name": "Wareneinkauf Drittland (USt bereits in Rechnung)", "kontenart": "Aufwand", "konto_skr03": "3200", "konto_skr04": "5200", "eks_kategorie": "B1", "euer_zeile": 27, "vorsteuer_prozent": 100, "ust_satz_standard": 19,
     "beschreibung": "z. B. Amazon/Ebay-Bestellungen aus Drittländern (China etc.) – USt steht schon auf der Rechnung/Bestellbestätigung (IOSS), ganz normal als Vorsteuer abziehbar."},
    {"name": "Wareneinkauf Drittland (ohne USt)", "kontenart": "Aufwand", "konto_skr03": "3200", "konto_skr04": "5200", "eks_kategorie": "B1", "euer_zeile": 27, "vorsteuer_prozent": 0, "ust_satz_standard": 0,
     "beschreibung": "z. B. Alibaba-Direktkauf beim Hersteller – keine USt auf der Rechnung. Kommt später eine DHL-Nachforderung, diese getrennt über 'Zoll / Einfuhrabgaben' bzw. 'Einfuhrumsatzsteuer' buchen."},
    {"name": "Zoll / Einfuhrabgaben", "kontenart": "Aufwand", "konto_skr03": "3850", "konto_skr04": "5840", "eks_kategorie": "B1", "euer_zeile": 27, "vorsteuer_prozent": 0, "ust_satz_standard": 0,
     "beschreibung": "Zollanteil einer DHL-Nachforderung – nicht als Vorsteuer abziehbar, reine Wareneinkaufs-Nebenkosten. Bei Kleinsendungen bis 150 € meist 0 €."},
    {"name": "Einfuhrumsatzsteuer (Zoll/DHL)", "kontenart": "Aufwand", "konto_skr03": "1588", "konto_skr04": "1433", "eks_kategorie": None, "euer_zeile": None, "vorsteuer_prozent": 100, "ust_satz_standard": 0,
     "beschreibung": "EUSt-Anteil einer DHL-Nachforderung – zu 100 % als Vorsteuer abziehbar (§15 Abs. 1 Nr. 2 UStG, KZ 62). Vollen von DHL verlangten EUSt-Betrag eintragen, keine Aufteilung nötig."},
    {"name": "Wareneinkauf §25a (privat)",     "kontenart": "Aufwand", "konto_skr03": "3200", "konto_skr04": "5200", "eks_kategorie": "B1",    "euer_zeile": 27,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    # §25a Differenzbesteuerung Erlösseite – DATEV-Automatikkonto (Issue #303).
    # Schritt 1: nur Kategorie anlegen, noch nicht mit der Buchungslogik verdrahtet.
    {"name": "Differenzbesteuerung (§25a)",    "kontenart": "Erlös",   "konto_skr03": "8199", "konto_skr04": "4134", "eks_kategorie": "A1",    "euer_zeile": 15,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Löhne & Gehälter",              "kontenart": "Aufwand", "konto_skr03": "4120", "konto_skr04": "6020", "eks_kategorie": "B2_1",  "euer_zeile": 30,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Löhne & Gehälter Teilzeit",    "kontenart": "Aufwand", "konto_skr03": "4120", "konto_skr04": "6020", "eks_kategorie": "B2_2",  "euer_zeile": 30,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "AG-Anteil Sozialversicherung", "kontenart": "Aufwand", "konto_skr03": "4130", "konto_skr04": "6110", "eks_kategorie": "B2_1",  "euer_zeile": 30,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Minijob / geringfügige Beschäftigung", "kontenart": "Aufwand", "konto_skr03": "4195", "konto_skr04": "6035", "eks_kategorie": "B2_3", "euer_zeile": 30, "vorsteuer_prozent": 0, "ust_satz_standard": 0},
    {"name": "Personalkosten Familienangehörige",  "kontenart": "Aufwand", "konto_skr03": "4125", "konto_skr04": "6050", "eks_kategorie": "B2_4",  "euer_zeile": 30,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Fremdleistungen",               "kontenart": "Aufwand", "konto_skr03": "3100", "konto_skr04": "5900", "eks_kategorie": "B14_5", "euer_zeile": 29,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Miete Büro (19%)",              "kontenart": "Aufwand", "konto_skr03": "4210", "konto_skr04": "6310", "eks_kategorie": "B3",    "euer_zeile": 39,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Miete Büro (0%)",               "kontenart": "Aufwand", "konto_skr03": "4210", "konto_skr04": "6310", "eks_kategorie": "B3",    "euer_zeile": 39,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Nebenkosten Büro",              "kontenart": "Aufwand", "konto_skr03": "4228", "konto_skr04": "6318", "eks_kategorie": "B3",    "euer_zeile": 41,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Arbeitszimmer (anteilig)",      "kontenart": "Aufwand", "konto_skr03": "4288", "konto_skr04": "6348", "eks_kategorie": "B3",    "euer_zeile": 65,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    # Issue #470: eigene EÜR-Zeile 66 (2026: 67), Konten laut DATEV-Kontenrahmen 2026
    {"name": "Homeoffice-Tagespauschale",         "kontenart": "Aufwand", "konto_skr03": "4287", "konto_skr04": "6347", "eks_kategorie": "B3",    "euer_zeile": 66,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0, "pauschale": PAUSCHALE_HOMEOFFICE, "beschreibung":"Tagespauschale für die Tätigkeit in der häuslichen Wohnung: 6 € je Tag, höchstens 1.260 € im Jahr – auch ohne eigenes Arbeitszimmer. Kein Zahlungsfluss, als Buchung ohne Beleg erfassen."},
    {"name": "Betriebsversicherungen",        "kontenart": "Aufwand", "konto_skr03": "4360", "konto_skr04": "6400", "eks_kategorie": "B4",    "euer_zeile": 49,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Berufsgenossenschaft",          "kontenart": "Aufwand", "konto_skr03": "4138", "konto_skr04": "6120", "eks_kategorie": "B4",    "euer_zeile": 49,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Werbung & Marketing",           "kontenart": "Aufwand", "konto_skr03": "4600", "konto_skr04": "6600", "eks_kategorie": "B5",    "euer_zeile": 54,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    # ── Tabelle B Teil 2 ─────────────────────────────────────────────────
    {"name": "KFZ-Steuer",                    "kontenart": "Aufwand", "konto_skr03": "4510", "konto_skr04": "7685", "eks_kategorie": "B6_1",  "euer_zeile": 69,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "KFZ-Versicherung",              "kontenart": "Aufwand", "konto_skr03": "4520", "konto_skr04": "6520", "eks_kategorie": "B6_2",  "euer_zeile": 69,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "KFZ-Kosten",                    "kontenart": "Aufwand", "konto_skr03": "4530", "konto_skr04": "6530", "eks_kategorie": "B6_3",  "euer_zeile": 70,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "KFZ-Leasing",                   "kontenart": "Aufwand", "konto_skr03": "4570", "konto_skr04": "6560", "eks_kategorie": "B6_3",  "euer_zeile": 68,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "KFZ-Reparatur",                 "kontenart": "Aufwand", "konto_skr03": "4540", "konto_skr04": "6540", "eks_kategorie": "B6_4",  "euer_zeile": 70,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Reparatur Anlagevermögen",      "kontenart": "Aufwand", "konto_skr03": "4805", "konto_skr04": "6470", "eks_kategorie": "B14_1", "euer_zeile": 48,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Miete Einrichtung",             "kontenart": "Aufwand", "konto_skr03": "4960", "konto_skr04": "6835", "eks_kategorie": "B14_2", "euer_zeile": 47,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Betriebliche Abfallbeseitigung","kontenart": "Aufwand", "konto_skr03": "4969", "konto_skr04": "6859", "eks_kategorie": "B14_4", "euer_zeile": 52,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    # Issue #470: Konten "Reisekosten Unternehmer" (DATEV 2026), ÖPNV mit Vorsteuer (§ 35 UStDV)
    {"name": "Reisekosten – Übernachtung",    "kontenart": "Aufwand", "konto_skr03": "4676", "konto_skr04": "6680", "eks_kategorie": "B7_1",  "euer_zeile": 44,   "vorsteuer_prozent": 100, "ust_satz_standard": 7},
    {"name": "Reisekosten – Nebenkosten",     "kontenart": "Aufwand", "konto_skr03": "4676", "konto_skr04": "6680", "eks_kategorie": "B7_2",  "euer_zeile": 44,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Reisekosten – ÖPNV",           "kontenart": "Aufwand", "konto_skr03": "4673", "konto_skr04": "6673", "eks_kategorie": "B7_3",  "euer_zeile": 70,   "vorsteuer_prozent": 100, "ust_satz_standard": 7},
    {"name": "Anlagevermögen (Kauf)",         "kontenart": "Anlage",  "konto_skr03": "0400", "konto_skr04": "0630", "eks_kategorie": "B8",    "euer_zeile": None, "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "KFZ (Kauf)",                    "kontenart": "Anlage",  "konto_skr03": "0320", "konto_skr04": "0520", "eks_kategorie": "B8",    "euer_zeile": None, "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Investition aus Zuwendung Dritter", "kontenart": "Anlage", "konto_skr03": "0400", "konto_skr04": "0630", "eks_kategorie": "B9",   "euer_zeile": None, "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Büromaterial",                  "kontenart": "Aufwand", "konto_skr03": "4930", "konto_skr04": "6815", "eks_kategorie": "B10",   "euer_zeile": 51,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Büroausstattung",               "kontenart": "Aufwand", "konto_skr03": "4985", "konto_skr04": "6845", "eks_kategorie": "B10",   "euer_zeile": 51,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Porto & Versand",               "kontenart": "Aufwand", "konto_skr03": "4910", "konto_skr04": "6800", "eks_kategorie": "B10",   "euer_zeile": 51,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Geringwertige Wirtschaftsgüter (GWG)", "kontenart": "Aufwand", "konto_skr03": "0480", "konto_skr04": "0670", "eks_kategorie": "B10",   "euer_zeile": 36, "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "EDV / Software (Sofortabschreibung)", "kontenart": "Anlage",  "konto_skr03": "0490", "konto_skr04": "0650", "eks_kategorie": "B8",    "euer_zeile": None, "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    # ── Tabelle B Teil 3 ─────────────────────────────────────────────────
    {"name": "Telefon & Internet",            "kontenart": "Aufwand", "konto_skr03": "4920", "konto_skr04": "6805", "eks_kategorie": "B11",   "euer_zeile": 43,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Steuerberatung",                "kontenart": "Aufwand", "konto_skr03": "4950", "konto_skr04": "6825", "eks_kategorie": "B12",   "euer_zeile": 46,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Rechts- & Beratungskosten",    "kontenart": "Aufwand", "konto_skr03": "4950", "konto_skr04": "6825", "eks_kategorie": "B12",   "euer_zeile": 46,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Buchführungskosten",            "kontenart": "Aufwand", "konto_skr03": "4955", "konto_skr04": "6830", "eks_kategorie": "B12",   "euer_zeile": 46,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Fortbildung & Fachliteratur",   "kontenart": "Aufwand", "konto_skr03": "4945", "konto_skr04": "6821", "eks_kategorie": "B13",   "euer_zeile": 45,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Bankgebühren",                  "kontenart": "Aufwand", "konto_skr03": "4970", "konto_skr04": "6855", "eks_kategorie": "B14_3", "euer_zeile": 60,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Software & Abonnements",        "kontenart": "Aufwand", "konto_skr03": "4964", "konto_skr04": "6837", "eks_kategorie": "B14_5", "euer_zeile": 50,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Bewirtungskosten",              "kontenart": "Aufwand", "konto_skr03": "4650", "konto_skr04": "6640", "eks_kategorie": "B14_5", "euer_zeile": 63,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Bewirtungskosten (nicht abzugsfähig)", "kontenart": "Aufwand", "konto_skr03": "4654", "konto_skr04": "6644", "eks_kategorie": None,    "euer_zeile": 63, "vorsteuer_prozent": 100, "ust_satz_standard": 0},
    {"name": "Sonstige Betriebsausgaben",     "kontenart": "Aufwand", "konto_skr03": "4980", "konto_skr04": "6850", "eks_kategorie": "B14_5", "euer_zeile": 60,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    {"name": "Zinsen & Darlehenskosten",      "kontenart": "Aufwand", "konto_skr03": "2120", "konto_skr04": "7320", "eks_kategorie": "B15",   "euer_zeile": 56,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Kredittilgung",                 "kontenart": "Aufwand", "konto_skr03": "0630", "konto_skr04": "3150", "eks_kategorie": "B16",   "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Instandhaltungsrücklage (WEG)",          "kontenart": "Aufwand", "konto_skr03": "1500", "konto_skr04": "1300", "eks_kategorie": None,    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0, "beschreibung": "Rücklagen-Anteil des Hausgelds einer Wohnungseigentümergemeinschaft – Vermögen bei der WEG, beim Bezahlen keine Betriebsausgabe. Den laut Jahresabrechnung verwendeten Betrag als Ausgabe ohne Geldbewegung buchen (Issue #507)."},
    # Issue #564: erfolgsneutral, bei Einnahme und Ausgabe wählbar, weder EÜR noch UStVA
    {"name": "Durchlaufende Posten",          "kontenart": "Neutral", "konto_skr03": "1590", "konto_skr04": "1370", "eks_kategorie": None,    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0, "beschreibung": DURCHLAUFENDE_POSTEN_BESCHREIBUNG},
    # Umbuchung zwischen eigenen Konten (Community-Frage Pascal), erfolgsneutral wie Durchlaufende Posten
    {"name": GELDTRANSIT_NAME,                "kontenart": "Neutral", "konto_skr03": "1360", "konto_skr04": "1460", "eks_kategorie": None,    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0, "beschreibung": GELDTRANSIT_BESCHREIBUNG},
    {"name": VERRECHNUNGSKONTO_NAME,          "kontenart": "Neutral", "konto_skr03": "1371", "konto_skr04": "1486", "eks_kategorie": None,    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0, "beschreibung": VERRECHNUNGSKONTO_BESCHREIBUNG},
    {"name": "Umsatzsteuer-Zahlung FA",      "kontenart": "Aufwand", "konto_skr03": "1780", "konto_skr04": "3820", "eks_kategorie": "B18",   "euer_zeile": 58,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    # ── Tabelle B Ergänzungen ─────────────────────────────────────────────
    {"name": "Forderungsausfall",                "kontenart": "Aufwand", "konto_skr03": "2400", "konto_skr04": "6930", "eks_kategorie": None,    "euer_zeile": 60,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Abschreibungen (AfA)",             "kontenart": "Aufwand", "konto_skr03": "4830", "konto_skr04": "6220", "eks_kategorie": None,    "euer_zeile": 33,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    # Issue #470: Privat-PKW gehört nicht zum Betriebsvermögen → Zeile 71 (Kz 147 Nutzungseinlage)
    # Issue #627: Name ohne Betrag - EÜR rechnet 0,30 €/km, nur die EKS 0,10 €/km
    {"name": FAHRTKOSTEN_PKW_NAME, "kontenart": "Aufwand", "konto_skr03": "4590", "konto_skr04": "6590", "eks_kategorie": "B6_5",  "euer_zeile": 71,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0, "pauschale": PAUSCHALE_KM, "beschreibung": FAHRTKOSTEN_PKW_BESCHREIBUNG},
    {"name": "Fahrtkosten nicht betriebliche Fahrzeuge (Nutzungseinlage)", "kontenart": "Aufwand", "konto_skr03": "4590", "konto_skr04": "6590", "eks_kategorie": None, "euer_zeile": 71, "vorsteuer_prozent": 0, "ust_satz_standard": 0, "beschreibung": "Betrieblicher Anteil an den tatsächlichen Kosten eines privaten Fahrzeugs, z. B. Reparatur des privaten Fahrrads oder Autos. Für gefahrene Kilometer mit dem privaten PKW gibt es die Kategorie „Fahrtkosten Privat-PKW“."},
    {"name": "Verpflegungsmehraufwand",          "kontenart": "Aufwand", "konto_skr03": "4674", "konto_skr04": "6674", "eks_kategorie": "B7_2",  "euer_zeile": 64,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0, "pauschale": PAUSCHALE_VERPFLEGUNG},
    {"name": "Mitgliedsbeiträge",               "kontenart": "Aufwand", "konto_skr03": "4380", "konto_skr04": "6420", "eks_kategorie": "B14_5", "euer_zeile": 49,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Spenden (betrieblich)",            "kontenart": "Aufwand", "konto_skr03": "1840", "konto_skr04": "2250", "eks_kategorie": "B14_5", "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    # Skonti – Erlösschmälerung (Ausgang) / Aufwandsminderung (Eingang)
    {"name": "Gewährte Skonti",                  "kontenart": "Erlös",   "konto_skr03": "8736", "konto_skr04": "4736", "eks_kategorie": "A1",    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 19},
    {"name": "Erhaltene Skonti",                 "kontenart": "Aufwand", "konto_skr03": "3736", "konto_skr04": "5736", "eks_kategorie": "B1",    "euer_zeile": None, "vorsteuer_prozent": 100, "ust_satz_standard": 19},
    # ── Tabelle C: Absetzungen vom Einkommen ─────────────────────────────
    # euer_zeile=106 (Privatentnahme, Hinweiszeile) - wirtschaftlich verlassen alle sechs
    # Positionen den Betrieb fuer private Zwecke; ohne gesetzte euer_zeile erschienen sie im
    # Buchungsformular sowohl unter "Einnahme" als auch "Ausgabe" (Issue #341-Folgefund).
    {"name": "Einkommensteuer-Vorauszahlung", "kontenart": "Privat",  "konto_skr03": "1810", "konto_skr04": "2150", "eks_kategorie": "C1",    "euer_zeile": 106, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Gewerbesteuer",                 "kontenart": "Aufwand", "konto_skr03": "4320", "konto_skr04": "7610", "eks_kategorie": "C1",    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Krankenversicherung (Pflicht)", "kontenart": "Privat",  "konto_skr03": "1820", "konto_skr04": "2200", "eks_kategorie": "C2",    "euer_zeile": 106, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    # Pflegeversicherung fließt in C2 (offizielles Formular fasst KV/PV/RV-Pflicht zusammen)
    {"name": "Pflegeversicherung (Pflicht)",  "kontenart": "Privat",  "konto_skr03": "1820", "konto_skr04": "2200", "eks_kategorie": "C2",    "euer_zeile": 106, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Rentenversicherung (freiwillig)","kontenart": "Privat", "konto_skr03": "1820", "konto_skr04": "2200", "eks_kategorie": "C4",    "euer_zeile": 106, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Riester-Beiträge",              "kontenart": "Privat",  "konto_skr03": "1820", "konto_skr04": "2200", "eks_kategorie": "C9",    "euer_zeile": 106, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
    {"name": "Sonstige Absetzungen",          "kontenart": "Privat",  "konto_skr03": "1800", "konto_skr04": "2100", "eks_kategorie": "C10",   "euer_zeile": 106, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
]

EU_LAENDER = [
    {"code": "AT", "name": "Österreich",       "mwst_satz_standard": 20, "mwst_satz_reduziert": 10,  "ust_idnr_format": "ATU[0-9]{8}"},
    {"code": "BE", "name": "Belgien",           "mwst_satz_standard": 21, "mwst_satz_reduziert": 6,   "ust_idnr_format": "BE[0-9]{10}"},
    {"code": "BG", "name": "Bulgarien",         "mwst_satz_standard": 20, "mwst_satz_reduziert": 9,   "ust_idnr_format": "BG[0-9]{9,10}"},
    {"code": "CY", "name": "Zypern",            "mwst_satz_standard": 19, "mwst_satz_reduziert": 5,   "ust_idnr_format": "CY[0-9]{8}[A-Z]"},
    {"code": "CZ", "name": "Tschechien",        "mwst_satz_standard": 21, "mwst_satz_reduziert": 12,  "ust_idnr_format": "CZ[0-9]{8,10}"},
    {"code": "DE", "name": "Deutschland",       "mwst_satz_standard": 19, "mwst_satz_reduziert": 7,   "ust_idnr_format": "DE[0-9]{9}"},
    {"code": "DK", "name": "Dänemark",          "mwst_satz_standard": 25, "mwst_satz_reduziert": None,"ust_idnr_format": "DK[0-9]{8}"},
    {"code": "EE", "name": "Estland",           "mwst_satz_standard": 22, "mwst_satz_reduziert": 9,   "ust_idnr_format": "EE[0-9]{9}"},
    {"code": "ES", "name": "Spanien",           "mwst_satz_standard": 21, "mwst_satz_reduziert": 10,  "ust_idnr_format": "ES[A-Z0-9][0-9]{7}[A-Z0-9]"},
    {"code": "FI", "name": "Finnland",          "mwst_satz_standard": 25, "mwst_satz_reduziert": 10,  "ust_idnr_format": "FI[0-9]{8}"},
    {"code": "FR", "name": "Frankreich",        "mwst_satz_standard": 20, "mwst_satz_reduziert": 5,   "ust_idnr_format": "FR[A-Z0-9]{2}[0-9]{9}"},
    {"code": "GR", "name": "Griechenland",      "mwst_satz_standard": 24, "mwst_satz_reduziert": 13,  "ust_idnr_format": "EL[0-9]{9}"},
    {"code": "HR", "name": "Kroatien",          "mwst_satz_standard": 25, "mwst_satz_reduziert": 13,  "ust_idnr_format": "HR[0-9]{11}"},
    {"code": "HU", "name": "Ungarn",            "mwst_satz_standard": 27, "mwst_satz_reduziert": 18,  "ust_idnr_format": "HU[0-9]{8}"},
    {"code": "IE", "name": "Irland",            "mwst_satz_standard": 23, "mwst_satz_reduziert": 9,   "ust_idnr_format": "IE[0-9]{7}[A-Z]{1,2}"},
    {"code": "IT", "name": "Italien",           "mwst_satz_standard": 22, "mwst_satz_reduziert": 10,  "ust_idnr_format": "IT[0-9]{11}"},
    {"code": "LT", "name": "Litauen",           "mwst_satz_standard": 21, "mwst_satz_reduziert": 9,   "ust_idnr_format": "LT([0-9]{9}|[0-9]{12})"},
    {"code": "LU", "name": "Luxemburg",         "mwst_satz_standard": 17, "mwst_satz_reduziert": 8,   "ust_idnr_format": "LU[0-9]{8}"},
    {"code": "LV", "name": "Lettland",          "mwst_satz_standard": 21, "mwst_satz_reduziert": 12,  "ust_idnr_format": "LV[0-9]{11}"},
    {"code": "MT", "name": "Malta",             "mwst_satz_standard": 18, "mwst_satz_reduziert": 5,   "ust_idnr_format": "MT[0-9]{8}"},
    {"code": "NL", "name": "Niederlande",       "mwst_satz_standard": 21, "mwst_satz_reduziert": 9,   "ust_idnr_format": "NL[0-9]{9}B[0-9]{2}"},
    {"code": "PL", "name": "Polen",             "mwst_satz_standard": 23, "mwst_satz_reduziert": 8,   "ust_idnr_format": "PL[0-9]{10}"},
    {"code": "PT", "name": "Portugal",          "mwst_satz_standard": 23, "mwst_satz_reduziert": 13,  "ust_idnr_format": "PT[0-9]{9}"},
    {"code": "RO", "name": "Rumänien",          "mwst_satz_standard": 19, "mwst_satz_reduziert": 9,   "ust_idnr_format": "RO[0-9]{2,10}"},
    {"code": "SE", "name": "Schweden",          "mwst_satz_standard": 25, "mwst_satz_reduziert": 12,  "ust_idnr_format": "SE[0-9]{12}"},
    {"code": "SI", "name": "Slowenien",         "mwst_satz_standard": 22, "mwst_satz_reduziert": 9,   "ust_idnr_format": "SI[0-9]{8}"},
    {"code": "SK", "name": "Slowakei",          "mwst_satz_standard": 20, "mwst_satz_reduziert": 10,  "ust_idnr_format": "SK[0-9]{10}"},
]


# Issue #617: geschäftliche Bewirtung ist zu 70 % abziehbar (§ 4 Abs. 5 Nr. 2 EStG) - ab Werk
# Voreinstellung 30 % auf die nicht abzugsfähige Kategorie (EÜR Zeile 63, Kz 165)
BEWIRTUNG_NAME = "Bewirtungskosten"
BEWIRTUNG_NICHT_ABZIEHBAR_NAME = "Bewirtungskosten (nicht abzugsfähig)"
BEWIRTUNG_NICHT_ABZIEHBAR_PROZENT = 30


def seed_kategorien(db: Session) -> None:
    neu_bewirtung = False
    for data in STANDARD_KATEGORIEN:
        if not db.query(Kategorie).filter(Kategorie.name == data["name"]).first():
            db.add(Kategorie(**data))
            neu_bewirtung = neu_bewirtung or data["name"] == BEWIRTUNG_NAME
    db.commit()
    # Voreinstellung nur, wenn „Bewirtungskosten“ gerade erst angelegt wurde - sonst käme eine
    # bewusst entfernte Voreinstellung bei jedem Start wieder (Bestand: Migration 216)
    if neu_bewirtung:
        bew = db.query(Kategorie).filter(Kategorie.name == BEWIRTUNG_NAME).first()
        ziel = db.query(Kategorie).filter(Kategorie.name == BEWIRTUNG_NICHT_ABZIEHBAR_NAME).first()
        if bew and ziel and bew.aufteilung_prozent is None:
            bew.aufteilung_prozent = BEWIRTUNG_NICHT_ABZIEHBAR_PROZENT
            bew.aufteilung_kategorie_id = ziel.id
            db.commit()


def seed_eu_laender(db: Session) -> None:
    if db.query(EuLand).count() > 0:
        return
    for data in EU_LAENDER:
        db.add(EuLand(**data))
    db.commit()


def seed_nummernkreise(db: Session) -> None:
    typen = {nk.typ for nk in db.query(Nummernkreis).all()}
    neue = []
    if "journal" not in typen and "kassenbuch" not in typen:
        neue.append(Nummernkreis(bezeichnung="Journal", typ="journal", format="YY####", naechste_nr=1, reset_jaehrlich=True))
    if "rechnung_ausgang" not in typen:
        # Issue #399: der "RE-"-Praefix stand bis dahin fest im Code (nicht im Format) - hier
        # direkt mitgeseedet, damit eine Neuinstallation optisch dasselbe Ergebnis wie bisher
        # liefert (RE-260001), das Format aber ab sofort die alleinige, frei editierbare Quelle
        # der Wahrheit ist. Bestandsinstallationen bekommen dasselbe per Migration (main.py).
        neue.append(Nummernkreis(bezeichnung="Ausgangsrechnungen", typ="rechnung_ausgang", format="RE-YY####", naechste_nr=1, reset_jaehrlich=True))
    if "rechnung_eingang" not in typen:
        neue.append(Nummernkreis(bezeichnung="Eingangsrechnungen", typ="rechnung_eingang", format="ER-YY####", naechste_nr=1, reset_jaehrlich=True))
    if "rechnung_wiederkehrend" not in typen:
        # Issue #399 Wunsch 2: eigener, standardmaessig inaktiver Nummernkreis fuer aus
        # Wiederkehrenden Vorlagen erzeugte Ausgangsrechnungen - solange "aktiv" aus ist,
        # zaehlen diese Rechnungen weiterhin im normalen rechnung_ausgang-Kreis mit (siehe
        # api/wiederkehrend.py::_naechste_rechnungsnr()).
        neue.append(Nummernkreis(bezeichnung="Wiederkehrende Rechnungen", typ="rechnung_wiederkehrend", format="DA-YY####", naechste_nr=1, reset_jaehrlich=True, aktiv=False))
    if "kunde" not in typen:
        neue.append(Nummernkreis(bezeichnung="Kundennummern", typ="kunde", format="KD-####", naechste_nr=1, reset_jaehrlich=False))
    if "lieferant" not in typen:
        neue.append(Nummernkreis(bezeichnung="Lieferantennummern", typ="lieferant", format="LI-####", naechste_nr=1, reset_jaehrlich=False))
    if "artikel" not in typen:
        neue.append(Nummernkreis(bezeichnung="Artikelnummern", typ="artikel", format="ART-####", naechste_nr=1, reset_jaehrlich=False))
    if "lieferschein" not in typen:
        neue.append(Nummernkreis(bezeichnung="Lieferscheine", typ="lieferschein", format="LS-YY####", naechste_nr=1, reset_jaehrlich=True))
    if "angebot" not in typen:
        # Sicherheitsnetz fuer Neuinstallationen: create_all() legt nummernkreise.aktiv von
        # Anfang an als NOT NULL ohne DB-seitigen Default an (nur Python-seitiger
        # SQLAlchemy-default, siehe database/models.py) - die rohe INSERT-Migration in
        # main.py (Version < 55) laesst "aktiv" weg und schlaegt dadurch bei einer
        # brandneuen DB still fehl (INSERT OR IGNORE). Ueber die ORM (hier) wird der
        # Python-Default korrekt angewendet.
        neue.append(Nummernkreis(bezeichnung="Angebote", typ="angebot", format="ANG-YY####", naechste_nr=1, reset_jaehrlich=True))
    if "auftrag" not in typen:
        neue.append(Nummernkreis(bezeichnung="Aufträge", typ="auftrag", format="AU-YY####", naechste_nr=1, reset_jaehrlich=True))
    if "proforma" not in typen:
        neue.append(Nummernkreis(bezeichnung="Proforma-Rechnungen", typ="proforma", format="PRF-YY####", naechste_nr=1, reset_jaehrlich=True))
    if "gutschrift" not in typen:
        neue.append(Nummernkreis(bezeichnung="Gutschriften", typ="gutschrift", format="GS-YY####", naechste_nr=1, reset_jaehrlich=True))
    if "abschlagsrechnung" not in typen:
        # Issue #419: eigener Dokumenttyp fuer Abschlags-/Teilrechnungen, gating ausschliesslich
        # ueber unternehmen.abschlagsrechnungen_aktiv (analog Angebot/Auftrag/Proforma).
        neue.append(Nummernkreis(bezeichnung="Abschlagsrechnungen", typ="abschlagsrechnung", format="AR-YY####", naechste_nr=1, reset_jaehrlich=True))
    if "stornorechnung" not in typen:
        neue.append(Nummernkreis(bezeichnung="Stornorechnungen", typ="stornorechnung", format="STORNO-YY####", naechste_nr=1, reset_jaehrlich=True))
    if "mahnung" not in typen:
        neue.append(Nummernkreis(bezeichnung="Mahnungen", typ="mahnung", format="MHN-YY####", naechste_nr=1, reset_jaehrlich=True))
    if neue:
        for nk in neue:
            db.add(nk)
        db.commit()


def seed_ust_saetze(db: Session) -> None:
    from database.models import UstSatz
    standard = [
        ("0.00",  "Steuerfrei", False),
        ("7.00",  "Ermäßigt",   False),
        ("19.00", "Standard",   True),
    ]
    for satz_str, bezeichnung, ist_default in standard:
        from decimal import Decimal
        satz = Decimal(satz_str)
        if not db.query(UstSatz).filter(UstSatz.satz == satz).first():
            db.add(UstSatz(satz=satz, bezeichnung=bezeichnung,
                           ist_aktiv=True, ist_default=ist_default, ist_standard=True))
    db.commit()


SYSTEM_BANK_TEMPLATES = [
    {
        "id": "sparkasse-mt940",
        "name": "Sparkasse / LZO – MT940",
        "bank": "Sparkasse",
        "format": "MT940",
        "delimiter": ";",
        "encoding": "ISO-8859-1",
        "decimal_separator": ",",
        "date_format": "%d.%m.%y",
        "skip_rows": 0,
        "column_mapping": {
            "Buchungstag":                      "datum",
            "Valutadatum":                      "valuta",
            "Buchungstext":                     "buchungstext",
            "Verwendungszweck":                 "verwendungszweck",
            "Beguenstigter/Zahlungspflichtiger":"partner_name",
            "Kontonummer/IBAN":                 "partner_iban",
            "BLZ/BIC":                          "partner_bic",
            "Betrag":                           "betrag",
            "Gläubiger ID":                     "glaeubiger_id",
            "Mandatsreferenz":                  "mandatsreferenz",
            "Kundenreferenz":                   "kundenreferenz",
        },
        "erkennungs_spalten": ["Auftragskonto", "Buchungstag", "Valutadatum", "Buchungstext", "Verwendungszweck", "Betrag"],
    },
    {
        "id": "sparkasse-camt",
        "name": "Sparkasse / LZO – CAMT",
        "bank": "Sparkasse",
        "format": "CAMT",
        "delimiter": ";",
        "encoding": "UTF-8",
        "decimal_separator": ",",
        "date_format": "%d.%m.%y",
        "skip_rows": 0,
        "column_mapping": {
            "Buchungstag":    "datum",
            "Wertstellung":   "valuta",
            "Buchungstext":   "buchungstext",
            "Verwendungszweck": "verwendungszweck",
            "Beguenstigter/Zahlungspflichtiger": "partner_name",
            "Kontonummer/IBAN": "partner_iban",
            "BIC":            "partner_bic",
            "Betrag":         "betrag",
            "Glaeubiger ID":  "glaeubiger_id",
            "Mandatsreferenz":"mandatsreferenz",
        },
        "erkennungs_spalten": ["Auftragskonto", "Buchungstag", "Wertstellung", "Verwendungszweck", "Betrag"],
    },
    {
        "id": "dkb",
        "name": "DKB – Girokonto",
        "bank": "DKB",
        "format": "Standard",
        "delimiter": ";",
        "encoding": "UTF-8",
        "decimal_separator": ",",
        "date_format": "%d.%m.%Y",
        "skip_rows": 0,
        "column_mapping": {
            "Buchungsdatum":   "datum",
            "Wertstellung":    "valuta",
            "Status":          "buchungstext",
            "Zahlungspflichtige*r": "partner_name",
            "Zahlungsempfänger*in": "partner_name_alt",
            "Verwendungszweck":"verwendungszweck",
            "Glaeubiger-ID":   "glaeubiger_id",
            "Mandatsreferenz": "mandatsreferenz",
            "Gläubiger-ID":    "glaeubiger_id",
            "Betrag (€)":      "betrag",
            "Gläubiger-ID":    "glaeubiger_id",
            "IBAN":            "partner_iban",
        },
        "erkennungs_spalten": ["Buchungsdatum", "Wertstellung", "Verwendungszweck", "Betrag (€)"],
    },
    {
        "id": "ing",
        "name": "ING – Girokonto",
        "bank": "ING",
        "format": "Standard",
        "delimiter": ";",
        "encoding": "ISO-8859-1",
        "decimal_separator": ",",
        "date_format": "%d.%m.%Y",
        "skip_rows": 13,
        "column_mapping": {
            "Buchung":        "datum",
            "Valuta":         "valuta",
            "Auftraggeber/Empfänger": "partner_name",
            "Buchungstext":   "buchungstext",
            "Verwendungszweck": "verwendungszweck",
            "Betrag":         "betrag",
            "Glaeubiger ID":  "glaeubiger_id",
            "Mandats ID":     "mandatsreferenz",
            "IBAN":           "partner_iban",
        },
        "erkennungs_spalten": ["Buchung", "Valuta", "Auftraggeber/Empfänger", "Buchungstext", "Betrag"],
    },
    {
        "id": "volksbank",
        "name": "Volksbank / Raiffeisenbank",
        "bank": "Volksbank",
        "format": "Standard",
        "delimiter": ";",
        "encoding": "ISO-8859-1",
        "decimal_separator": ",",
        "date_format": "%d.%m.%Y",
        "skip_rows": 0,
        "column_mapping": {
            "Buchungstag":    "datum",
            "Valuta":         "valuta",
            "Auftraggeber/Beguenstigter": "partner_name",
            "Verwendungszweck": "verwendungszweck",
            "IBAN":           "partner_iban",
            "BIC":            "partner_bic",
            "Betrag":         "betrag",
            "Glaeubiger-ID":  "glaeubiger_id",
            "Mandatsreferenz":"mandatsreferenz",
            "Kundenreferenz": "kundenreferenz",
        },
        "erkennungs_spalten": ["Buchungstag", "Valuta", "Auftraggeber/Beguenstigter", "Verwendungszweck", "Betrag"],
    },
    {
        "id": "commerzbank",
        "name": "Commerzbank",
        "bank": "Commerzbank",
        "format": "Standard",
        "delimiter": ";",
        "encoding": "UTF-8",
        "decimal_separator": ",",
        "date_format": "%d.%m.%Y",
        "skip_rows": 0,
        "column_mapping": {
            "Buchungstag":    "datum",
            "Wertstellung":   "valuta",
            "Buchungstext":   "buchungstext",
            "Auftraggeber / Begünstigter": "partner_name",
            "IBAN":           "partner_iban",
            "BIC":            "partner_bic",
            "Betrag":         "betrag",
            "Währung":        "waehrung",
            "Verwendungszweck": "verwendungszweck",
        },
        "erkennungs_spalten": ["Buchungstag", "Wertstellung", "Auftraggeber / Begünstigter", "Betrag", "Währung"],
    },
    {
        "id": "genossenschaftsbank",
        "name": "VR-Bank / Sparda-Bank / GLS (Genossenschaftsformat)",
        "bank": "Volksbank/Sparda/GLS",
        "format": "Standard",
        "delimiter": ";",
        "encoding": "UTF-8",
        "decimal_separator": ",",
        "date_format": "%d.%m.%Y",
        "skip_rows": 0,
        "column_mapping": {
            "Buchungstag":                              "datum",
            "Valutadatum":                              "valuta",
            "Name Zahlungsbeteiligter":                 "partner_name",
            "IBAN Zahlungsbeteiligter":                 "partner_iban",
            "BIC (SWIFT-Code) Zahlungsbeteiligter":    "partner_bic",
            "Buchungstext":                             "buchungstext",
            "Verwendungszweck":                         "verwendungszweck",
            "Betrag":                                   "betrag",
            "Waehrung":                                 "waehrung",
            "Glaeubiger ID":                            "glaeubiger_id",
            "Mandatsreferenz":                          "mandatsreferenz",
        },
        "erkennungs_spalten": ["Bezeichnung Auftragskonto", "IBAN Auftragskonto", "Buchungstag", "Valutadatum", "Name Zahlungsbeteiligter", "Verwendungszweck", "Betrag"],
    },
    {
        "id": "postbank",
        "name": "Postbank",
        "bank": "Postbank",
        "format": "Standard",
        "delimiter": ";",
        "encoding": "UTF-8",
        "decimal_separator": ",",
        "date_format": "%d.%m.%Y",
        "skip_rows": 7,
        "column_mapping": {
            "Buchungstag":                      "datum",
            "Wert":                             "valuta",
            "Umsatzart":                        "buchungstext",
            "Begünstigter / Auftraggeber":      "partner_name",
            "Verwendungszweck":                 "verwendungszweck",
            "IBAN / Kontonummer":               "partner_iban",
            "BIC":                              "partner_bic",
            "Betrag":                           "betrag",
            "Währung":                          "waehrung",
            "Mandatsreferenz":                  "mandatsreferenz",
            "Gläubiger ID":                     "glaeubiger_id",
            "Kundenreferenz":                   "kundenreferenz",
        },
        "erkennungs_spalten": ["Buchungstag", "Wert", "Umsatzart", "Begünstigter / Auftraggeber", "Verwendungszweck", "Betrag", "Währung"],
    },
    {
        "id": "deutsche_bank",
        "name": "Deutsche Bank",
        "bank": "Deutsche Bank",
        "format": "Standard",
        "delimiter": ";",
        "encoding": "UTF-8",
        "decimal_separator": ",",
        "date_format": "%d.%m.%Y",
        "skip_rows": 7,
        "column_mapping": {
            "Buchungstag":                  "datum",
            "Wert":                         "valuta",
            "Umsatzart":                    "buchungstext",
            "Begünstigter / Auftraggeber":  "partner_name",
            "Verwendungszweck":             "verwendungszweck",
            "IBAN / Kontonummer":           "partner_iban",
            "BIC":                          "partner_bic",
            "Betrag":                       "betrag",
            "Währung":                      "waehrung",
            "Mandatsreferenz":              "mandatsreferenz",
            "Gläubiger ID":                 "glaeubiger_id",
            "Kundenreferenz":               "kundenreferenz",
        },
        "erkennungs_spalten": ["Buchungstag", "Wert", "Umsatzart", "Begünstigter / Auftraggeber", "Betrag", "Soll", "Haben", "Fremde Gebühren"],
    },
    {
        "id": "paypal",
        "name": "PayPal",
        "bank": "PayPal",
        "format": "Standard",
        "delimiter": ",",
        "encoding": "UTF-8",
        "decimal_separator": ",",
        "date_format": "%d.%m.%Y",
        "skip_rows": 0,
        "column_mapping": {
            "Datum":          "datum",
            "Uhrzeit":        "uhrzeit",
            "Beschreibung":   "buchungstext",
            "Name":           "partner_name",
            "Brutto":         "betrag",
            "Währung":        "waehrung",
            "Transaktionscode": "referenz",
        },
        "erkennungs_spalten": ["Datum", "Uhrzeit", "Beschreibung", "Brutto", "Währung", "Transaktionscode"],
    },
    {
        "id": "vivid",
        "name": "Vivid",
        "bank": "Vivid",
        "format": "Standard",
        "delimiter": ",",
        "encoding": "UTF-8",
        "decimal_separator": ".",
        "date_format": "%d.%m.%Y",
        "skip_rows": 0,
        "column_mapping": {
            "Completed date":     "datum",
            "Counterparty name":  "partner_name",
            "Reference":          "verwendungszweck",
            "Payment amount":     "betrag",
            "Payment currency":   "waehrung",
        },
        "erkennungs_spalten": ["Completed date", "Counterparty name", "Reference", "Payment amount", "Payment currency"],
    },
    {
        "id": "n26",
        "name": "N26",
        "bank": "N26",
        "format": "Standard",
        "delimiter": ",",
        "encoding": "UTF-8",
        "decimal_separator": ".",
        "date_format": "%Y-%m-%d",
        "skip_rows": 0,
        # Maßgeblich ist der gebuchte EUR-Betrag, nicht der Fremdwährungsbetrag.
        # Account Name bezeichnet das eigene Konto und bleibt ungemappt.
        "column_mapping": {
            "Booking Date":      "datum",
            "Value Date":        "valuta",
            "Partner Name":      "partner_name",
            "Partner Iban":      "partner_iban",
            "Type":              "buchungstext",
            "Payment Reference": "verwendungszweck",
            "Amount (EUR)":       "betrag",
        },
        "erkennungs_spalten": [
            "Booking Date", "Value Date", "Partner Name", "Partner Iban", "Type",
            "Payment Reference", "Account Name", "Amount (EUR)", "Original Amount",
            "Original Currency", "Exchange Rate",
        ],
    },
    {
        # bunq (Issue #466): CSV-Export "Umsätze". MT940 bietet bunq ebenfalls an, dafür gibt es
        # (wie bei Finom) keinen SWIFT-Tag-Parser. Die Spalte "Description" schreibt bunq doppelt
        # gequotet (""Text"") - wird vor dem Einlesen in utils/bank_csv_parser.py repariert.
        # "Account" ist die eigene IBAN (pro Zeile) und bleibt bewusst ungemappt.
        "id": "bunq",
        "name": "bunq",
        "bank": "bunq",
        "format": "Standard",
        "delimiter": ",",
        "encoding": "UTF-8",
        "decimal_separator": ",",
        "date_format": "%Y-%m-%d",
        "skip_rows": 0,
        "column_mapping": {
            "Date":          "datum",
            "Interest Date": "valuta",
            "Amount":        "betrag",
            "Counterparty":  "partner_iban",
            "Name":          "partner_name",
            "Description":   "verwendungszweck",
        },
        "erkennungs_spalten": ["Date", "Interest Date", "Amount", "Account", "Counterparty", "Name", "Description"],
    },
    {
        # Finom (PNL Fintech B.V.) - Issue #342. Nur der CSV-Export wird unterstützt; Finom
        # bietet denselben Kontoauszug wahlweise auch als MT940 (.txt) an, dafür gibt es in
        # RechnungsFee aktuell keinen SWIFT-Tag-Parser (das "MT940" bei anderen Templates ist
        # nur ein Label für eine bereits CSV-konvertierte Bank-Datei, kein echter :61:/:86:-
        # Parser). Wallet-IBAN (eigenes Konto) und Wallet-Saldo werden bewusst nicht auf
        # partner_iban gemappt. "N/A" statt leerer Felder (Verwendungszweck/Tags bei Karten-
        # zahlungen) wird generisch in bank_csv_parser.parse_csv() als leer behandelt.
        "id": "finom",
        "name": "Finom",
        "bank": "Finom",
        "format": "Standard",
        "delimiter": ",",
        "encoding": "UTF-8",
        "decimal_separator": ".",
        "date_format": "%d.%m.%Y",
        "skip_rows": 0,
        "column_mapping": {
            "Buchungsdatum":               "datum",
            "Transaktionsart":             "buchungstext",
            "Auftraggeber/Empfänger":      "partner_name",
            "Counterparty BIC":            "partner_bic",
            "Counterparty IBAN":           "partner_iban",
            "Verwendungszweck":            "verwendungszweck",
            "Zahlungswährung":             "waehrung",
            "Zahlungsbetrag":              "betrag",
            "Wallet-Saldo nach Transaktion": "saldo",
            "Transaktions-ID":             "referenz",
        },
        "erkennungs_spalten": ["Buchungsdatum", "Zahlungsbetrag", "Zahlungswährung", "Wallet-Saldo nach Transaktion", "Wallet-IBAN", "Zahlungsfreigeber"],
    },
    {
        # Finanzguru-Export (XLSX oder CSV): eine Zeile je Buchung über alle Konten,
        # "Referenzkonto" trägt IBAN/E-Mail/Konto-ID des Herkunftskontos, "Name Referenzkonto"
        # dessen Anzeigenamen, "Kontostand" den Saldo danach.
        # Das Datum steht in der XLSX als Excel-Serienwert und wird beim Import in
        # dd.mm.yyyy umgewandelt (utils/bank_csv_parser.xlsx_zu_csv_text).
        "id": "multi-konto-export",
        "name": "Finanzguru-Export (Excel/CSV)",
        "bank": "Finanzguru",
        "format": "XLSX",
        "delimiter": ";",
        "encoding": "UTF-8",
        "decimal_separator": ",",
        "date_format": "%d.%m.%Y",
        "skip_rows": 0,
        "column_mapping": {
            "Buchungstag":                    "datum",
            "Referenzkonto":                  "quell_konto",
            "Name Referenzkonto":             "quell_konto_name",
            "Betrag":                         "betrag",
            "Kontostand":                     "saldo",
            "Waehrung":                       "waehrung",
            "Beguenstigter/Auftraggeber":     "partner_name",
            "IBAN Beguenstigter/Auftraggeber": "partner_iban",
            "Verwendungszweck":               "verwendungszweck",
            "E-Ref":                          "referenz",
        },
        "erkennungs_spalten": ["Buchungstag", "Name Referenzkonto", "Betrag", "Kontostand", "Waehrung", "Verwendungszweck"],
    },
    {
        # Finom-Kontoauszug als CSV ("Finom_statement_….csv"): nur vier Spalten, Datum mit
        # Uhrzeit, Dezimalpunkt, "N/A" bei leerem Verwendungszweck
        "id": "finom-kontoauszug",
        "name": "Finom (Kontoauszug)",
        "bank": "Finom",
        "format": "Kontoauszug",
        "delimiter": ",",
        "encoding": "UTF-8",
        "decimal_separator": ".",
        "date_format": "%d.%m.%Y %H:%M:%S",
        "skip_rows": 0,
        "column_mapping": {
            "Buchungsdatum":          "datum",
            "Auftraggeber/Empfänger": "partner_name",
            "Verwendungszweck":       "verwendungszweck",
            "Betrag":                 "betrag",
        },
        "erkennungs_spalten": ["Buchungsdatum", "Auftraggeber/Empfänger", "Verwendungszweck", "Betrag"],
    },
    {
        # Kontist (Solaris) - Issue #705: tabulatorgetrennt, alle Felder in Anführungszeichen,
        # Datum ISO, Dezimalkomma. "Kategorie" (Kontist-eigene Steuerkategorie), "Buchungsstatus"
        # und "Persönliche Notiz" bleiben bewusst ungemappt. Zeilen mit Buchungsstatus
        # "Vorgemerkt" lässt utils/bank_csv_parser.py beim Import aus.
        "id": "kontist",
        "name": "Kontist",
        "bank": "Kontist",
        "format": "Standard",
        "delimiter": "\t",
        "encoding": "UTF-8",
        "decimal_separator": ",",
        "date_format": "%Y-%m-%d",
        "skip_rows": 0,
        "column_mapping": {
            "Buchungsdatum":      "datum",
            "Wertstellungsdatum": "valuta",
            "Transaktionstyp":    "buchungstext",
            "Empfänger":          "partner_name",
            "Betrag":             "betrag",
            "IBAN":               "partner_iban",
            "Verwendungszweck":   "verwendungszweck",
            "end_to_end_id":      "referenz",
        },
        "erkennungs_spalten": [
            "Buchungsdatum", "Wertstellungsdatum", "Transaktionstyp", "Empfänger", "Betrag",
            "end_to_end_id", "Buchungsstatus",
        ],
    },
]


def seed_bank_templates(db: Session) -> None:
    vorhandene = {t.id for t in db.query(BankTemplate.id).all()}
    for tpl in SYSTEM_BANK_TEMPLATES:
        if tpl["id"] in vorhandene:
            continue
        tpl_copy = dict(tpl)
        mapping = tpl_copy.pop("column_mapping")
        erkennungs = tpl_copy.pop("erkennungs_spalten", [])
        # erkennungs_spalten wird als Sonderkey im mapping-JSON gespeichert
        mapping_mit_erkennungs = {"__erkennungs__": erkennungs, **mapping}
        db.add(BankTemplate(
            **tpl_copy,
            column_mapping=json.dumps(mapping_mit_erkennungs, ensure_ascii=False),
            ist_system=True,
        ))
    db.commit()


def seed_mahnstufen(db: Session) -> None:
    """Standard-Mahnstufen (docs/plan-mahnwesen.md) – nur anlegen falls noch keine existieren,
    damit individuelle Anpassungen der Nutzerin bei einem Neustart nicht überschrieben werden."""
    if db.query(Mahnstufe).count() > 0:
        return
    standard = [
        {"stufe": 1, "bezeichnung": "Zahlungserinnerung", "tage_nach_faelligkeit": 7, "tage_nach_vorheriger": 14,
         "mahngebuehr_aktiv": False, "mahngebuehr_privat": "0.00", "mahngebuehr_gewerblich": "0.00", "system_stufe": True},
        {"stufe": 2, "bezeichnung": "1. Mahnung", "tage_nach_faelligkeit": 7, "tage_nach_vorheriger": 14,
         "mahngebuehr_aktiv": True, "mahngebuehr_privat": "5.00", "mahngebuehr_gewerblich": "40.00", "system_stufe": True},
        {"stufe": 3, "bezeichnung": "2. Mahnung", "tage_nach_faelligkeit": 7, "tage_nach_vorheriger": 14,
         "mahngebuehr_aktiv": True, "mahngebuehr_privat": "5.00", "mahngebuehr_gewerblich": "40.00", "system_stufe": True},
        {"stufe": 4, "bezeichnung": "Letzte Mahnung vor Inkasso", "tage_nach_faelligkeit": 7, "tage_nach_vorheriger": 10,
         "mahngebuehr_aktiv": True, "mahngebuehr_privat": "5.00", "mahngebuehr_gewerblich": "40.00", "system_stufe": True},
    ]
    for data in standard:
        db.add(Mahnstufe(**data))
    db.commit()


def run_all_seeds(db: Session) -> None:
    seed_kategorien(db)
    seed_eu_laender(db)
    seed_nummernkreise(db)
    seed_ust_saetze(db)
    seed_bank_templates(db)
    seed_mahnstufen(db)
