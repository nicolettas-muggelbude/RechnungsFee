# Roadmap – RechnungsFee

> Ziel: GoBD-konformes Buchhaltungsprogramm für Kleinunternehmer, Freiberufler und Vereine.
> Tech-Stack: Tauri + React + FastAPI + SQLite

---

## 📋 Kontokorrent – Kunden & Lieferanten

Laufendes Konto pro Geschäftspartner: alle Vorgänge (Rechnungen, Zahlungen, Gutschriften, Verrechnungen) in chronologischer Reihenfolge mit laufendem Saldo.

- [x] Kontokorrent-Ansicht pro Kunde: alle Ausgangsrechnungen, Zahlungen, Gutschriften als Buchungszeilen mit laufendem Saldo
- [x] Kontokorrent-Ansicht pro Lieferant: alle Eingangsrechnungen, Zahlungen als Buchungszeilen mit laufendem Saldo
- [x] Saldoausweis: offen / ausgeglichen / Guthaben
- [x] PDF-Export des Kontokorrent-Auszugs mit Von/Bis-Filter (Kunden & Lieferanten)
- [x] Kontokorrent-Auszug per Mail versenden (Kunden & Lieferanten)
- [x] Debitor-/Kreditorennummern: automatische Vergabe + manuelle Bearbeitung mit Hinweis auf nächste freie Nummer
- [x] DATEV-Export Spalte 48 (Kreditoren-/Debitorennummer) automatisch befüllt
- [x] Kontokorrent-Übersicht (alle Partner mit offenem Saldo auf einen Blick)
- [x] Guthaben-Verrechnungen im Kontokorrent

---

## 📋 Branchenvorlagen – alles als Vorlage je Branche (Anlass Issue #651)

Grundsatz: Was je Branche verschieden ist, wird als Vorlage gebaut. Die im Setup-Wizard gewählte
Branche konfiguriert vor, nachträglich änderbar unter Einstellungen → Unternehmen → Branche & Felder.
Neue Branche = neue Datei in `src/backend/vorlagen/branchen/`, auch Mitwirkende können welche beisteuern.

- [x] **Stufe 1 (v0.7.17, Migration 222):** Branche gespeichert (`unternehmen.branche`), Wizard-Liste aus
  den Vorlagendateien statt fest im Code; Formularfelder für Kunden, Waren und Dienstleistungen aus der
  Vorlage plus eigene Felder (Text, Zahl, Datum, Auswahl; umbenennen, ausblenden, Pflicht, Reihenfolge);
  Angaben von Waren/Leistungen auf Rechnung und E-Rechnung, beim Finalisieren eingefroren; erste
  Vorlage mit Feldern: Fahrradwerkstatt
- [ ] **Stufe 2 (nach 0.8.0, neues Design):** Vorlage blendet vorhandene Standardfelder aus, die die
  Branche nicht braucht; Formulare werden aus der Vorlage aufgebaut; Kundenfelder auf der Rechnung
- [ ] **Stufe 3:** Objektlisten beim Kunden (z. B. „Fahrräder des Kunden“ mit denselben Feldern),
  auswählbar an Rechnung und Auftrag, auf dem PDF (Issue #651)
- [ ] **Stufe 4:** Dokumentvorlagen je Branche, z. B. Werkstattauftrag/Annahmeschein
- [ ] Offen: Vorlage schaltet passende Funktionen ein (Lager, Angebote, Aufträge, Differenzbesteuerung)?
  Bisher bewusst nicht – nur Felder
- [ ] Felder im CSV-Import und in der REST-API (0.9)

---

## 📋 v0.5.x – Forderungsmanagement

Vollständige Übersicht und Verwaltung offener Forderungen gegenüber Kunden und Verbindlichkeiten gegenüber Lieferanten – über den bereits vorhandenen Guthaben-Mechanismus hinaus.

### Offene Forderungen (Ausgangsrechnungen)
- [x] Mahnwesen: frei konfigurierbare Mahnstufen mit Mahngebühren und Verzugszinsen (§288 BGB), Kundensperrung, Halb-/Vollautomatik, Inkasso-Paket, Zahlungsverteilung bei konsolidierten Mahnungen (siehe [docs/plan-mahnwesen.md](plan-mahnwesen.md))
- [x] Mahnschreiben als PDF (eigene Vorlage, Mahngebühr + Zinsen ausgewiesen)
- [x] Übersicht „Offene Forderungen" – Mahnwesen-Seite zeigt alle Kunden mit offenen Rechnungen/Mahngebühr, Filter nach Status

### Verbindlichkeiten (Eingangsrechnungen)
- [x] Übersicht „Offene Verbindlichkeiten": alle unbezahlten Eingangsrechnungen mit Fälligkeit und Skonto-Frist
- [x] Zahlungsvorschlag: welche Eingangsrechnungen sind diese Woche fällig?

### Auswertung
- [x] Debitorenliste / Kreditorenliste: Summe offener Posten pro Kunde / Lieferant – in der
  Kontokorrent-Übersicht (Saldo je Partner, seit v0.7.17 mit Debitor-/Kreditornummer), keine eigene Seite
- [x] Forderungsspiegel: Altersgliederung (nicht fällig / 1–30 / 31–60 / 61–90 / > 90 Tage seit
  Fälligkeit) als Schalter „Nach Fälligkeit aufteilen“ in der Kontokorrent-Übersicht (v0.7.17)
- [ ] Offene Posten zum Stichtag (z. B. 31.12.) mit CSV-/PDF-Export – erst bei Bedarf
  (Bilanzierer/Jahresabschluss); Saldo müsste zu beliebigem Datum zurückgerechnet werden

---

## 📋 v0.7.0 – Abschlagsrechnungen (Issue #419)

Vorschlag aus der Community: Abschlags- und Teilrechnungen mit korrekter Anrechnung in der
Schlussrechnung. Nicht vorher geplant, kam während der Entwicklung über Issue #419 hinzu.

- [x] Abschlagsrechnung als eigenständiger, optional aktivierbarer Dokumenttyp (Zahlung,
  Mahnwesen, Storno, Kontokorrent, Bank-Import, ZUGFeRD wie bei einer normalen Rechnung)
- [x] Auswahl-Dialog in der Schlussrechnung: offene Abschlagsrechnungen des Kunden
  (eingeschränkt auf überlappenden Leistungszeitraum), automatischer Abzug des tatsächlich
  gezahlten Betrags (Unter- wie Überzahlung), automatische Übernahme der Original-Leistung
- [x] Negative Schlussrechnung bei Überdeckung (Kunde hat ein Guthaben) statt Blockade
- [x] Verrechnete Abschlagsrechnung: eigener Status, keine weitere Zahlung/Storno/Gutschrift,
  fällt aus Mahnwesen/Fälligkeitslisten heraus, Freigabe bei Storno der Schlussrechnung
- [x] Kontokorrent zeigt bei Überzahlung den tatsächlich gezahlten Betrag statt des gekappten
- [x] ZUGFeRD BT-113 für Abzugszeilen (Issue #600): Positionen = ganze Leistung, Abschläge als
  TotalPrepaidAmount, Aufstellung je Steuersatz in BT-22, bei genau einem Abschlag Verweis BG-3;
  im PDF eigener Abzugsblock unter der Summe
- [x] Bank-Import erkennt eine Rückzahlung auf eine negative Schlussrechnung (v0.7.17, gebucht wie
  eine Kundengutschrift)

---

## 📋 Eingangsrechnungen aus dem Mailpostfach (Issue #451)

Vorschlag aus der Community (Gerti): PDF-/XML-Anhänge aus einem eigenen Rechnungspostfach
automatisch als **Entwurf** einer Eingangsrechnung samt Beleg übernehmen – nie direkt buchen,
jeder Entwurf wird vom Nutzer geprüft. Gerade seit der E-Rechnungs-Empfangspflicht (2025)
kommen Rechnungen überwiegend per Mail. Zwei Zugangswege mit gemeinsamem Kern
(Anhang → bestehende PDF/XML-Analyse → Entwurf + Beleg, SHA-256-Dublettenschutz):

- [x] **Stufe 1 – IMAP direkt** (v0.7.4, `api/postfach.py`; umgesetzt als Importliste statt
  automatischer Entwürfe – „Übernehmen" startet den unveränderten Einzelimport): Postfach in den Einstellungen (Host/Port/SSL/Benutzer/
  Passwort/Ordner), Abruf beim Start und per Knopf „Postfach abrufen“; verarbeitete Mails
  wandern in einen Unterordner „RechnungsFee/verarbeitet“ (sichtbar im Mailprogramm, übersteht
  Neuinstallationen – kein UID-Tracking nötig). Unabhängig vom Mailprogramm (Gerti: Aerion).
  Stdlib `imaplib`, Zertifikats-Pinning wie beim SMTP-Versand (Issue #336) wiederverwenden.
  Nur PDF/XML mit Größenlimit, nur Entwürfe (Postfach ist von außen beschreibbar).
  Einschränkung: Microsoft-Konten (Outlook/M365) verlangen OAuth2 – zunächst nicht unterstützt.
- [ ] **Stufe 2 – Thunderbird-Add-on** (MailExtension): „An RechnungsFee senden“ bzw.
  automatisch für einen Ordner, übergibt Anhänge an das lokale Backend und verschiebt die Mail.
  Thunderbird übernimmt die Anmeldung (auch OAuth bei Microsoft/Google) – deckt damit die
  Lücke aus Stufe 1 ab, RechnungsFee speichert keine Mail-Zugangsdaten. Eigenes Projekt,
  Veröffentlichung über addons.thunderbird.net.
- Bewusst **nicht**: Outlook-Steuerung per COM (nur klassisches Outlook unter Windows, läuft aus),
  direkter Zugriff auf Thunderbird-Profildateien (beschädigt den Index bei laufendem Thunderbird).

---

## 📋 Nach v0.7.4 – vorgemerkt

- [x] **Rechnungsnummer erst beim Finalisieren** (Issue #465, pasarn; erneut gemeldet in #551 von Markus – umgesetzt in v0.7.14: `NUMMER_BEI_FINALISIERUNG` / `_nummer_beim_finalisieren()` in `api/rechnungen.py`; Proforma→Rechnung behält die sofortige Nummer, weil dort direkt die Zahlung gebucht wird) – bisher ziehen Entwürfe von
  Ausgangs-/Eingangs-/Abschlagsrechnungen und Gutschriften ihre Nummer schon beim Anlegen
  (`_create_rechnung()` sowie ~10 Umwandlungswege: Angebot/Auftrag/Lieferschein/Proforma → Rechnung,
  Sammelrechnung, Ersatzrechnung, Gutschrift, wiederkehrende Rechnungen); gelöschte Entwürfe hinterlassen
  Lücken, spät finalisierte Entwürfe brechen die Reihenfolge. Plan: Entwurf ohne Nummer (außer manuell
  eingetragen), Vergabe in `finalisiere_rechnung()` aus dem passenden Kreis (rechnung_ausgang/-eingang,
  abschlagsrechnung, gutschrift, rechnung_wiederkehrend falls aktiv bei `vorlage_id`); direkt finalisiert
  angelegte Rechnungen sofort; Frontend mit fehlender Nummer (Liste, Vorschau-PDF „Entwurf“,
  Mail-Platzhalter, Dateinamen); bestehende Entwürfe behalten ihre Nummer (kein Doppel-Vergeben);
  Angebot/Auftrag/Lieferschein unverändert (Proforma-Entwürfe sind bereits ohne Nummer).
- [x] **Meldezeitraum ZM / KZ 21 / KZ 41** (Issue #497) – in v0.7.8 umgesetzt (PR #498), Forderungsausfall in v0.7.12 (PR #521); siehe Abschnitt ELSTER-Export unten.
- [x] **Lagerführung: einheitliche Regel für den Lagerabgang** (Issue #505, v0.7.12) – Angebot und Proforma
  buchen fälschlich ab, Lieferschein + Rechnung doppelt. Regel: Angebot/Proforma/Auftrag nie,
  Lieferschein beim Finalisieren, Rechnung nur ohne Lieferschein; Bestandsdaten unterscheiden.
- [x] **Adressrollen je Dokument** (Issue #495, Gerti: Betreiber mit ~100 Standorten, v0.7.11) –
  weitere Adressen des Kunden (Filialen/Standorte) als Empfänger (Angebot), Rechnungs- und
  Lieferadresse (Auftrag/Proforma/Rechnung), Lieferadresse im Adressfeld (Lieferschein); eigene
  Mailadresse je Adresse; Weitergabe bei allen Umwandlungen; E-Rechnung Käufer/ShipTo.
- [ ] **Folge #495:** Suche statt Auswahlliste bei vielen Filialen; Filiale in Dokumentlisten
  anzeigen/filtern; Anrede je Adresse (Ansprechpartner der Filiale) – erst bei Rückmeldung
- [x] **E-Rechnung: richtige Steuerkategorie** (Issue #467, erledigt für v0.7.5) – 0-%-Positionen bekommen im ZUGFeRD-XML
  immer „Z“; richtig wären AE (Reverse Charge), K (ig. Lieferung), G (Ausfuhr), O (Drittland) mit
  Befreiungsgrund (BT-120/121).
- [x] **Positionsnummern im PDF** (Issue #475, erledigt für v0.7.5) – optionale Spalte „Pos.“ in der
  Standard-Vorlage, Schalter unter Einstellungen → Rechnungsvorlagen.
- [x] **Eigene Bemerkung für die E-Rechnung (BT-22)** (Issue #474, erledigt für v0.7.5) – Opt-in-Feld unter
  dem Einleitungstext, Vorrang vor den Notizen; BT-13/BT-22-Hinweise an den Formularfeldern.
- [x] **XRechnung für öffentliche Auftraggeber** (Issue #530, v0.7.11) – Opt-in unter Funktionen,
  Kunden-Schalter „Öffentlicher Auftraggeber“ mit Leitweg-ID (Prüfziffer) in BT-10; reine XRechnung-XML
  als archiviertes Original, PDF als Sichtkopie; Pflichtangaben-Prüfung beim Finalisieren.
- [ ] **Folge #530:** Versand über Peppol; Prüfung gegen den KoSIT-Validator in CI; Gutschrift (381)
  an öffentliche Auftraggeber
- [x] **ZUGFeRD-Anhänge auch im PDF-Container** (Issue #527, v0.7.11) – Büroklammer im PDF-Viewer,
  `URIID #ef=` in der XML
- [x] **Datenauskunft per Mail** (Issue #526, v0.7.11) – Art. 15 DSGVO bei Kunden/Lieferanten
- [x] **Dokumentenpakete: Reihenfolge änderbar** (Issue #524, v0.7.11)
- [x] **Lesbare Backend-Fehler statt „Failed to fetch“** (Issue #537, v0.7.11) – Fehler-Middleware
  innerhalb von CORS, Traceback in backend.log
- [ ] **StrEnums für Dokumenttyp/Rechnungstyp** (Issue #528) – nach 1.0 im Refactoring-Durchgang
- [x] **Reverse Charge für Bauleistungen im Inland** (§13b Abs. 2 Nr. 4 / Abs. 5 UStG, Anfrage
  Handwerksbetriebe; v0.7.17, Migration 221 – Opt-in, Kunde mit Bescheinigung USt 1 TG und Ablaufdatum,
  auch Gebäudereinigung u. a., Konto 8337/4337, EÜR Zeile 16, UStVA KZ 60) – Ausgangsrechnung eines Handwerkers an einen deutschen Bauunternehmer ohne USt mit
  Hinweis „Steuerschuldnerschaft des Leistungsempfängers“; bisher nur für EU-Kunden möglich
  (`kundeEuFaehig`). Eigener Haken nur sichtbar, wenn sinnvoll (keine Überfrachtung des Formulars),
  passende Steuerkategorie AE in der E-Rechnung (siehe #467), UStVA-Kennzahl für eigene §13b-Umsätze prüfen.
- [x] **Kleinunternehmer: Dienstleistungen an EU-Unternehmer** (Folge aus Issue #464, v0.7.17 – auch
  Drittland; Reverse-Charge-/Drittland-Hinweis statt § 19-Satz, EÜR Zeile 12 + 13, ZM bleibt gesperrt
  nach § 18a Abs. 4, ig. Lieferung/Ausfuhr bleiben für § 19 ausgeblendet) – das
  Rechnungsformular blendet Reverse Charge/ig. Lieferung/Drittland/Ausfuhr bei §19 komplett aus
  (`kundeEuFaehig` u. a. verlangen `!istKleinunternehmer`). Auch ein Kleinunternehmer erbringt eine
  B2B-Dienstleistung an EU-Unternehmer aber im Empfängerland (§3a Abs. 2 UStG): Hinweis
  „Steuerschuldnerschaft des Leistungsempfängers“ auf der Rechnung, USt-IdNr. nötig, Zusammenfassende
  Meldung (ZM-Menü bisher für §19 gesperrt). Vor Umsetzung fachlich prüfen (u. a. ob eigene USt-IdNr.
  Voraussetzung ist, Zusammenspiel mit §19-Hinweis auf der Rechnung, UStVA bleibt unberührt).

## ✅ v0.7.10 – Sicherheitskorrekturen (Security-Audit von lindesbs)

- [x] Sicherheitskorrekturen am lokalen Hintergrunddienst (Backup-Wiederherstellung, Anzeige fremder
  Inhalte, Herkunftsprüfung, XML-Parser, Dateirechte); Details im Sicherheitshinweis nach dem Release
- [x] `SECURITY.md`: vertrauliche Meldung über GitHub
- [x] Abhängigkeiten aktualisiert (Dependabot)
- [x] Folge-Release v0.7.12: weitere Härtung zwischen Oberfläche und Hintergrunddienst (Sitzungsschlüssel,
  signierte Links, keine Dateipfade über die Schnittstelle, CSP, Passwörter im Schlüsselbund)

## ✅ v0.7.14 – DATEV: Kreditor als Personenkonto bei direkten Ausgaben (Issue #566)

Seit v0.7.13 können direkt gebuchte Ausgaben (Journal, Split, Buchungsvorlage) einen Lieferanten
tragen (`journal.lieferant_id`, Migration 192). Der DATEV-Export nutzt bisher nur bei Einnahmen den
Debitor des Kunden als Personenkonto.

- [x] DATEV-Export: bei Ausgaben mit `lieferant_id` die Kreditornummer (`lieferanten.kreditor_nr`,
  Migration 115) als Personenkonto, analog zum Debitor bei Einnahmen (`datev.py`, `_personenkonto()`)
- [x] Prüfen: Wechselwirkung mit Zahlungen auf Eingangsrechnungen (Partner kommt immer zuerst aus der
  Rechnung, auch bei Erstattungen) und mit Buchungen ohne Lieferant (unverändert leer)
- [x] Debitor bei Zahlungen auf Ausgangsrechnungen über `rechnung.kunde_id`; Storno-Gegenbuchungen
  ohne eigenen Partner bekommen das Personenkonto der Originalbuchung (`gruppe_id`)
- [x] Lieferanten: direkte Ausgaben im neuen Reiter „Ausgaben“ (`GET /journal?lieferant_id=`), im
  Kontokorrent bewusst nicht (sofort bezahlt, keine Verbindlichkeit)

## ✅ v0.7.14 – Mehrere Belege je Buchung (Issue #568, Stufe 2)

Seit v0.7.13 hängt das Buchen aus einer Vorlage den Vertrag als eigene Kopie an (Stufe 1). Eine
Journalbuchung trägt aber weiterhin nur einen Beleg (`journal.beleg_id`) – lädt man beim Buchen eine
Monatsabrechnung hoch, ersetzt sie den Vertrag.

- [x] Neue Tabelle `journal_anhaenge` (Migration 197), `journal.beleg_id` als ersten Anhang übernommen
  (nur INSERT, versiegelte Zeile unverändert); `beleg_id` bleibt Hauptbeleg für ältere Leser
- [x] Buchungsformular, Split, Buchungsvorlage: mehrere Belege; Vorlage hängt Vertrag **und** eigene Belege an
- [x] Buchungsdetail, Beleg-Ansicht, GoBD-Export (alle einzeln), DATEV-Belegexport (zu einem PDF
  zusammengeführt, `utils/belege_zusammenfuehren.py`)
- [x] Anhängen/Entfernen nach dem Festschreiben gesperrt (API + Trigger `protect_journal_anhaenge_delete`)

## 📋 Belegverwaltung / DMS (Issue #575, Community-Wunsch Markus)

Seit v0.7.13 ist der Beleg einer finalisierten Rechnung festgeschrieben (nicht löschbar, nicht
ersetzbar, Prüfsumme und Upload-Zeitpunkt sichtbar) – wie im Journal nach dem Festschreiben.
Ein eigenständiges Dokumentenmanagement fehlt noch:

- [ ] Belegeingang ohne Buchung: Belege zuerst ablegen, später einer Rechnung/Buchung zuordnen
- [ ] Herkunft je Beleg (Upload, Rechnungspostfach mit Absender/Betreff/Datum der Mail, Scan)
- [ ] Änderungshistorie je Beleg (zugeordnet, Zuordnung gelöst, PDF/A erzeugt) – GoBD-geschützt
- [ ] Belegsuche über alle Belege: Dateiname, externe Rechnungsnummer, Lieferant, Betrag, Volltext (OCR)
- [ ] Prüfsumme bei Export/Betriebsprüfung gegen die gespeicherte Datei verifizieren

## ✅ v0.7.14 – Zahlungsart „Privat bezahlt“ (Issue #470, Vorstufe zu #162)

Betriebsausgaben, die privat bezahlt werden (Privatkonto, privates PayPal, bar aus der eigenen
Tasche), sind eine Einlage. Bisher erscheinen sie nicht in EÜR-Zeile 108 (Vordruck 2026; Basis 107,
nur Kategorie „Privateinlage“ zählt), und der DATEV-Export bucht sie gegen das Bankkonto.

- [x] Zahlungsart „Privat bezahlt“ (`zahlungsart="Privat"`, nur Ausgaben) in „Zahlung erfassen“
  (Eingangsrechnung), Buchungsformular und Split-Buchung
- [ ] Bank-/CSV-Import: offen – ein importiertes Konto ist ein Betriebskonto; „Privat bezahlt“ ergibt
  dort nur Sinn, wenn ein Privatkonto importiert wird (eigener Kontotyp) – bei Bedarf nachziehen
- [x] DATEV: Gegenkonto = Privateinlage-Konto (`datev.py::_privateinlage_konto()`, aus der Kategorie
  „Privateinlage“, Rückfall SKR03 1890 / SKR04 2180)
- [x] EÜR Zeile 107 (Basis) / 108 (2026): brutto als Einlage (`euer.py::_privat_bezahlt_beitrag()`),
  auch in der Kategorie-Aufschlüsselung; Betriebsausgabe und Vorsteuer bleiben wie gebucht
- [x] Kassenbestand, Tagesabschluss und Bankabgleich unberührt (kein Bar, keine Bankbuchung)
- [x] Storno/„Zahlung korrigieren“ mit derselben Zahlungsart (Storno übernimmt sie, Korrektur bietet sie bei Ausgaben an)

## ✅ v0.7.16 – Reverse Charge mit privatem Anteil (Issue #503)

Ursprünglich für v0.7.12 geplant, umgesetzt in v0.7.16 zusammen mit dem Verrechnungskonto.

Rechtslage: Bei § 13b wird die USt auch für den privaten Anteil voll geschuldet (§ 13b Abs. 5 UStG) →
KZ 46/47 immer voll, Vorsteuer (KZ 67) nur für den betrieblichen Anteil. Heute: Vorsteuer-Anteil hängt
nur an der Kategorie (`vorsteuer_prozent`) und wird bei Reverse Charge bewusst ignoriert
(`_berechne_vorsteuer`, #339); eine Splitbuchung mit Privat-Kategorie verliert die §13b-Steuer
(Privat erzwingt 0 % in `_felder_aus_data`) → KZ 46/47 zu niedrig.

- [x] Feld **„privater Anteil %“** an der **Eingangsrechnung** (nicht im Zahlungsdialog: ab dem
  Soll-Stichtag 01.10.2026 entstehen KZ 46/47/67 schon beim Finalisieren) und im Journal-
  Buchungsformular, nur bei §13b-Kategorien sichtbar (v0.7.16, Migration 207)
- [x] zwei verknüpfte Einträge (`privatanteil_zu_id`, nicht `gruppe_id` – das ist die Storno-Kette):
  betrieblicher Teil (Vorsteuer voll auf diesen Teil), privater Teil auf „Privatentnahme“ mit
  `ust_sonderfall` und voller §13b-Steuer, ohne Vorsteuer
- [x] EÜR: privater Netto-Teil Privatentnahme, seine Steuer in Zeile 17 (abgestimmt);
  `vorsteuer_ansprueche` anteilig
- [x] Storno und „Zahlung korrigieren“ beider Teile gemeinsam
- [x] DATEV: betrieblicher Teil BU 94, privater Teil BU 95 (§ 13b ohne Vorsteuerabzug, DATEV-
  Kontenrahmen 2026 Fußnote 21; Vorschlag Peter1061). Bei 7 % kein Schlüssel belegt → ohne BU,
  Export meldet die Steuer

## ✅ v0.7.16 – Guthaben über ein Verrechnungskonto (Nebenfund Issue #502)

Guthaben aus Überzahlungen (Lieferanten-/Kundenguthaben, auch aus dem Mahnwesen) stehen nur als
offener Posten in `forderungen`, nicht im Journal. Folgen im DATEV-Export:
1. Überzahlung: Bankkonto weicht bis zur Rückzahlung vom Kontoauszug ab.
2. Verrechnung mit der nächsten Rechnung (`zahlungsart="Verrechnung"`): kein Gegenkonto →
   **übersprungen**, echter Aufwand/Erlös samt Steuer fehlt dauerhaft im Export. Seit v0.7.8
   meldet der Export diese Buchungen einzeln mit Belegnummer (Sofortmaßnahme).
3. Rückerstattung (`ist_rueckerstattung`): schließt den Posten ohne Buchung.

- [x] Überschuss als erfolgsneutrale Buchung Zahlungskonto → „Verrechnungskonto Guthaben“
  (SKR03 1371 / SKR04 1486, DATEV-Kontenrahmen 2026), Verrechnung und Ausbuchen gegen das
  Verrechnungskonto, Rückerstattung Verrechnungskonto → Bank (v0.7.16, Migration 206)
- [x] EÜR/UStVA/Cockpit/Kontokorrent unberührt (Kontenart Neutral)
- [x] Alle Entstehungs- und Auflösungswege: Bank-Import, `auto_buchen` (Rückerstattung),
  Mahnung-Zahlung und kundenweite Mahngebühr-Zahlung, `zahlung_bar_erstellen`, Forderungen
  (verrechnen, ausbuchen)
- [x] Übergang: Guthaben ohne Entstehungsbuchung laufen auf dem alten Weg
- [x] Nebenfund: Überzahlung einer Abschlagsrechnung wird beim Finalisieren der Schlussrechnung
  Einnahme (fehlte vorher in der EÜR), Storno bucht zurück
- [x] `PATCH /forderungen/{id}/ausgleichen` (manuelles Verknüpfen mit einer Journalbuchung, ohne
  Oberfläche) kannte das Verrechnungskonto nicht – in v0.7.17 entfernt; Ausgleich nur über
  Verrechnen, Ausbuchen und Rückzahlung im Bank-Import
- Eigenes Release, da Geldflüsse an vielen Stellen betroffen; Backend-lastig, daher nicht von der
  Oberflächen-Zurückstellung bis v0.8.0 erfasst

### Umbuchung zwischen eigenen Konten (Geldtransit) – Community-Frage Pascal, 2026-11-14

Heute: Umbuchungen (z. B. Geschäftskonto → Rücklagenkonto für die USt) werden im Bank-Import auf
beiden Seiten „Ignoriert“ (#379) – erfolgsneutral, aber ohne Buchung. Folge im DATEV-Export: die
Salden der beiden Bankkonten weichen von den Kontoauszügen ab. Gleiche Bauart wie das
Verrechnungskonto oben, daher gemeinsam angehen.

- [x] Im Bank-Import „Umbuchung“ statt nur „Ignorieren“ (v0.7.15): Kategorie „Geldtransit“ (Neutral,
  SKR03 1360 / SKR04 1460, geprüft am DATEV-Kontenrahmen 2026), jede Seite bucht gegen ihr Konto
  (`konten.datev_kontonummer`)
- [x] Gegenstück auf dem anderen Konto vorschlagen (gleicher Betrag mit umgekehrtem Vorzeichen,
  ± 5 Tage), beide Seiten zusammen buchen; alternativ Gegenseite bar in der Kasse (Abhebung/Einzahlung,
  Kassenbestand geprüft) oder nur diese Seite
- [x] EÜR/UStVA/Cockpit unberührt (Kontenart Neutral); bereits ignorierte Umbuchungen bleiben, lassen
  sich aber nachträglich als Umbuchung buchen
- [x] Jedes neue Konto bekommt beim Anlegen die nächste freie DATEV-Nummer (Bank 1–5), auch im
  Setup-Wizard; PayPal-Konten ohne Nummer bekommen einen Vorschlag zum Übernehmen, der DATEV-Export
  warnt, wenn Zahlungen auf Geldtransit landen (SKR04-PayPal-Standard 1460)
- [x] Gebuchte Umbuchung rückgängig machen, storniert genau die zusammen gebuchten Seiten über
  `gruppe_id` (v0.7.16, PR #624 macer-projects)

## ✅ v0.7.16 – Ausgaben auf eine zweite Kategorie aufteilen (Issue #617)

Verallgemeinerung des privaten Anteils aus #503 (noch vor dessen Release).

- [x] Feld „Aufteilen“ (Prozentsatz + Zielkategorie, Standard Privatentnahme) an Eingangsrechnung und
  Journal, gilt für alle Positionen und Steuersätze (Migration 215)
- [x] Voreinstellung je Kategorie, ab Werk Bewirtungskosten 30 % auf „nicht abzugsfähig“ (Migration 216)
- [x] Nebenfund EÜR Zeile 63: nicht abziehbare Bewirtung (Kz 165) nur nachrichtlich, nicht in der Summe
- [x] Buchungsvorlagen (direkt) übernehmen die Voreinstellung der Kategorie (v0.7.17); Schnellbuchungen
  und Beleg-Vorlagen öffnen das normale Formular und hatten sie schon. Skonto-Eintrag bleibt bewusst
  beim Hauptteil (Betrag klein, kein Mehrwert für Nutzende)
- [ ] Cockpit/GuV zeigen nicht abziehbare Bewirtung weiter als Aufwand

## 📋 v0.7.8 – vorgemerkt

- [x] **Steuerfreie Umsätze nach § 4 UStG in den Unternehmensdaten** (Issue #492, Folge aus #480,
  erledigt für v0.7.8) – Auswahlfeld „keine / § 4 Nr. 14 Heilberufe / § 4 Nr. 21 Unterricht“.
  Entschieden: Kennzeichen **je Rechnung** (`rechnungen.steuerfrei_4`, vorbelegt aus den Stammdaten),
  gemischte Fälle über getrennte Rechnungen. Wirkt auf Positionen 0 %, Pflichthinweis (im
  absender_snapshot eingefroren), E-Rechnung Kategorie E, EÜR Zeile 16 bzw. 12 + 13, UStVA Kz 48,
  Kleinunternehmergrenze. Setup-Wizard mit leerer DB getestet.
- [x] **Kleinunternehmer-Warnung im Dashboard** (Issue #491, erledigt für v0.7.8) – bisher nur
  100.000 € fürs laufende Jahr aus Ausgangsrechnungen (`api/setup.py::kleinunternehmer_umsatz`).
  Neu: Gesamtumsatz nach § 19 Abs. 2 UStG aus der EÜR (Zeile 12 minus Zeile 13, enthält auch
  Journal-Einnahmen, Zahlungsdatum statt Rechnungsdatum), ohne steuerfreie § 4-Umsätze aus #492;
  Gründungsjahr 25.000 € (braucht Feld „Beginn der Tätigkeit“ in `unternehmen` – bisher nur
  `taetigkeitsbeginn` in den EKS-Einstellungen), Vorjahr > 25.000 € → Hinweis, optional
  „Umsatz vor RechnungsFee“ für Umsteiger. Felder gemeinsam mit #492 anlegen (einmal Checkliste +
  Setup-Wizard-Test).

---

## 📋 GbR / Personengesellschaften – Gesellschafter und Gewinnverteilung (Issue #402)

Vorarbeit für die gesonderte und einheitliche Feststellung (§§ 179, 180 AO: ESt 1 B, Anlage FB, Anlage FE 1).
Bedarf von mehreren GbRs gemeldet (derdobbi, melvinionair mit 4 Gesellschaftern), daher aus den Ideen
eingeplant. Version noch offen. Keine ELSTER-Übermittlung – Berechnung und Auswertung reichen.
Rückmeldung melvinionair (2026-11-08): Stufe 1 reicht dort vollständig (kein Vorabgewinn, keine
Sonderbetriebseinnahmen/-ausgaben) → Stufe 1 eigenständig ausliefern, Stufe 2 erst bei konkretem Bedarf.

Ausgangslage: Buchhaltung, Rechnungen und EÜR laufen rechtsformunabhängig, eine GbR kann RechnungsFee
für den Gesamtbetrieb schon nutzen. Es fehlt die Ebene darunter: `unternehmen` ist ein Singleton,
Privatentnahme/-einlage laufen nur über Kategorien ohne Personenbezug.

- [ ] **Stufe 1 – Gesellschafter und Verteilung**
  - Schalter „Gesellschafter“ automatisch an, sobald eine Personengesellschaft als Rechtsform
    gewählt wird – GbR, OHG, KG, PartG (Stammdaten und Setup-Wizard), manuell abwählbar; die
    Automatik greift nur beim Wechsel der Rechtsform, eine Abwahl bleibt bestehen. Bestehende
    Installationen mit diesen Rechtsformen per Migration einschalten. Bei „Sonstige“ manuell
    aktivierbar. OHG, KG und PartG fehlen bisher in der Rechtsform-Auswahl – beim Umsetzen ergänzen
    (UnternehmenPage + StepSteuern)
  - Gesellschafter-Stammdaten: Name, Anschrift, Steuernummer/IdNr. (Anlage FB), Beteiligungsquote und
    Gewinn-/Verlustquote getrennt, Gültigkeit je Wirtschaftsjahr (Ein-/Austritt im Jahr)
  - Privatentnahmen und -einlagen je Gesellschafter: Personenbezug an der Journalbuchung (Auswahlfeld
    bei Privat-Kategorien), Altbuchungen ohne Bezug in der Auswertung als „nicht zugeordnet“
  - Jahresauswertung: EÜR-Gewinn der Gesellschaft, Anteil je Gesellschafter, Entnahmen/Einlagen je
    Gesellschafter, als Vorlage für Anlage FE 1 (PDF/CSV)
- [ ] **Stufe 2 – Vorabgewinn und Sonderbereich** (nur bei konkretem Bedarf, Rückmeldung derdobbi offen)
  - Vorabgewinn/Tätigkeitsvergütung je Gesellschafter vor der Quotenverteilung
  - Sonderbetriebseinnahmen/-ausgaben je Gesellschafter (z. B. eigenes Fahrzeug, Arbeitszimmer,
    Darlehenszinsen) – nicht in der EÜR der Gesellschaft, aber im Ergebnisanteil
  - später denkbar: Sonderbetriebsvermögen, Ergänzungsrechnungen
- Nicht betroffen: Umsatzsteuer und Gewerbesteuer – Steuerschuldner bleibt die Gesellschaft.

---

## 📋 ELSTER-Export: Umsatzsteuer-Voranmeldung und Zusammenfassende Meldung (Issue #360)

Wunsch von Peter1061, Recherche von herrschmidt (Issue #360): Kennzahlen nicht mehr in ELSTER abtippen.

- [x] **Stufe 1 – Datei für den Upload in Mein ELSTER** (keine Registrierung, kein Zertifikat) – umgesetzt von herrschmidt (PR #460), Kennzahlen-Fehler davor behoben (#456 ZM, #457 KZ 43/87, #458 KZ 41, #459 §13b/Kleinunternehmer):
- [ ] **Meldezeitraum ZM / KZ 21 / KZ 41 gesetzeskonform** (Issue #497, v0.7.8 mit PR #498 von 5eBeKs, Forderungsausfall im Folge-PR, Recherche herrschmidt in PR #460, am Gesetzestext geprüft): bisher nach Zahlungsdatum – unbezahlte EU-Lieferungen fehlen ganz. Laut §18a Abs. 8 und §18b UStG gilt, unabhängig von Ist-Versteuerung:
  - **L / KZ 41** (ig. Lieferung): Monat der Rechnungsausstellung, spätestens Monat nach der Lieferung – umgesetzt
  - **S / KZ 21** (sonstige Leistung §3a Abs. 2): Monat der Ausführung (`leistung_bis` → `leistung_von` → Rechnungsdatum) – umgesetzt
  - Quelle wird die Rechnung (Netto), nicht die Zahlung; ZM und UStVA weiter aus derselben Quelle (`utils/zm_meldezeitraum.py`); Abschlagsrechnungen melden 0, die Schlussrechnung die volle Leistung (#419) – umgesetzt
  - Korrekturen nach §17 (§18a Abs. 7, §18b Satz 4) als eigene Minusbeträge im Monat des Ereignisses: Storno, Gutschrift, Skonto, Forderungsausfall (`forderungsausfall_buchen`, #252 – dortige Begründung „nichts zu korrigieren“ gilt dann nicht mehr) – umgesetzt; Forderungsausfall mit `ausfall_datum` (Migration 189, PR #521): minus im Ausfallmonat, spätere Zahlung plus in ihrem Monat (§17 Abs. 2 Nr. 1 Satz 2)
  - Übergang per Stichtag wie beim Vorsteuer-Cutover (#338): Rechnungen ab Stichtag nach neuer Regel, ältere bleiben beim Zahlungsdatum – sonst Doppel- bzw. Fehlmeldungen. Stichtag 01.01.2027 (`CUTOVER_DATUM`); Leistungen vor dem Stichtag mit Rechnung danach melden im ersten Monat ab Stichtag, nicht rückwirkend – umgesetzt
  - Abgestimmt in #497: Forderungsausfall (`ausfall_datum` + Migration, Minus im Ausfallmonat, Plus bei späterer Zahlung nach § 17 Abs. 2 Nr. 1 Satz 2) als eigener PR danach; freie Journal-/Bank-Buchungen auf ig. Lieferung/EU-Dienstleistung ohne Rechnungsbezug zählen weiter nach Buchungsdatum, ab Stichtag nur Hinweis beim Buchen (keine Sperre, keine Zuordnung)
  - nicht betroffen: KZ 43 (Ausfuhr) und KZ 45 (Drittland) – nicht in §18b
  - UStVA als XML: nur der Nutzdatenteil `Anmeldungssteuern` (Namensraum
    `http://finkonsens.de/elster/elsteranmeldung/ustva/v20xx`, passendes `version`-Attribut je
    Jahresversion – häufigste Fehlerursache beim Import), Zeichensatz ISO-8859-15. Reine Ausgabe der
    bereits berechneten Kennzahlen aus `api/ustva.py` (inkl. ELSTER-Rundung, Issue #428).
  - Zusammenfassende Meldung als CSV-Meldeliste (Versionstabelle, Satzarten, Länderkennzeichen) aus `api/zm.py`.
  - Steuernummer ins 13-stellige bundeseinheitliche ELSTER-Format umrechnen (Regeln je Bundesland,
    `unternehmen.bundesland` vorhanden) – größte Fehlerquelle, gegen offizielle Beispiele prüfen.
  - Abgleich von Struktur und Beispielen mit dem ERiC-Dokumentationspaket (Entwicklerzugang vorhanden);
    herrschmidt hat Unterstützung bei der XML-Struktur angeboten.
  - Absenden bleibt beim Nutzer in Mein ELSTER (eigener Zugang, Prüfung vor dem Senden).
- [ ] **Stufe 2 – Direktversand per ERiC** (zurückgestellt): Hersteller-Registrierung, eigene
  Hersteller-ID, Lizenzvertrag, ERiC-Bibliotheken je Plattform bündeln, Zertifikat/PIN je Nutzer,
  jährliche Pflege (ERiC-Mindestversionen, neue Jahresversionen). Mehrwert: auch Jahreserklärung,
  Dauerfristverlängerung/Sondervorauszahlung – die nimmt Mein ELSTER nicht per Datei an.

---

## 📦 Weitere Linux-Paketformate (Debian, Snap) – vor v1.0.0 testen

**Anlass:** Über AppImage/NSIS/DMG hinaus wurden Debian und Snap als mögliche weitere
Paketformate geprüft – beide haben grundlegend unterschiedliche Hürden.

- **Debian:** Größter Brocken vermutlich das npm-Frontend (Debian verbietet minifizierte Bundles
  als „Quellcode", jede transitive npm-Abhängigkeit müsste einzeln als `node-*`-Paket vorliegen)
  und der Rust-/Tauri-Crate-Baum (kein Vendoring erlaubt, jede Crate braucht ein
  `librust-*-dev`-Paket via debcargo) – aber ein etabliertes Debian-Rust-Team mit Tooling
  existiert dafür. `saxonche` (nur für optionale ZUGFeRD-XSD-Validierung) ist MPL-2.0/frei, aber
  nur als Wheel verfügbar – prüfen ob aus Quellcode baubar. PyMuPDF/`fitz`, `ocrmypdf`,
  `tesseract-ocr` sind bereits fertig in Debian gepflegt. Tauri-Updater müsste für einen
  Debian-Build deaktiviert werden (Debian-Policy: Updates ausschließlich über apt).
- **Snap:** Umgekehrtes Problem-Profil – Snapcraft erlaubt Vendoring (kein Debian-Blocker), dafür
  zwei eigene Risiken: (1) Bei Tauri-Apps kann die empfohlene GNOME-Extension-Einbindung von
  webkit2gtk die Paketgröße drastisch aufblähen (dokumentierter Fall: 17 MB App → 3 GB Snap) –
  vor Veröffentlichung unbedingt selbst nachbauen und Größe prüfen. (2) Strict Confinement
  blockiert das externe Backup auf NAS/USB (`backup_extern_pfad_1/2`) ohne manuell verbundenes
  `removable-media`-Interface – wird für Desktop-Apps nicht automatisch gewährt. Würde von uns
  selbst gebaut und im Snap Store veröffentlicht (eigenes CI-Target, kein externer Maintainer).

---

## 🧾 0.7.x – helloCash-Kasse anbinden (Issue #647), Ziel Jahreswechsel 2026/27

helloCash bleibt führend für Bons, Z-Bon, TSE und das Kassenbuch der POS-Kasse; RechnungsFee
übernimmt Tagesumsätze, Kassenbuch-Transfers und führt das Lager. Opt-in. Details im Issue.

- [x] Stufe 1 (bis 01.01.): Token im Schlüsselbund, POS-Kasse als eigenes Konto/Zahlungsart
  (getrennt von der Handkasse), Zuordnung Zahlungsarten → Konten (Bar, SumUp, Mollie),
  Übernahme Artikel/Dienstleistungen/Kunden/Anfangsbestände – Grundlage in v0.7.17 (Migration 219):
  Opt-in, Token im Schlüsselbund, Kontoart Kasse, Verbindungstest; Stammdaten-Übernahme mit Vorschau
  und Verknüpfungstabelle in v0.7.18 (Migration 228)
- [x] Stufe 2 in v0.7.19 (Migrationen 236–244): Z-Bons als Tagesumsatz je Zahlungsart und Steuersatz
  (automatisch, beim Start/im Takt/zur Uhrzeit), Lagerabgang aus Bon-Positionen, Artikel/Dienstleistungen/
  Warengruppen/Bestand abgleichen, Kunden in beide Richtungen abgleichen, geparkte Belege → Rechnungs-Entwurf,
  Gutscheinverkauf als Einzweckgutschein, Mollie-Abrechnungen und SumUp-Auszahlungen per API (Gebühren +
  Geldtransit), Bank-Import erkennt die Auszahlungen als Umbuchung, eigener Reiter „POS“
- [x] Kunden und Artikel aus RechnungsFee nach helloCash: Kundennummer führt RechnungsFee (entschieden
  2026-12-13), steht in helloCash als sonstige Identifikationsnummer; Artikelcode → helloCash-Artikelnummer
- [x] Kassenbuch-Transfers POS ↔ Handkasse als Umbuchung, privat als Privatentnahme/-einlage, Saldo-Kontrolle Ladenkasse gegen helloCash (v0.7.21)
- [ ] Mehrzweckgutscheine (Steuer erst bei Einlösung), Rechnungen an der Kasse (Zahlungsart „Rechnung“)
- [ ] Später: Bons im Kundenverlauf, Geräteliste/Seriennummern beim Kunden

## ♿ v0.8.0 – Barrierefreiheit & Tastatur (Pflicht vor 1.0)

Die App ist bisher **nicht barrierefrei**: Screenreader-Unterstützung fehlt weitgehend, vieles ist
nur per Maus erreichbar. v0.8.0 wird deshalb ein eigenes Release für Barrierefreiheit und
Tastatursteuerung. Bugfixes laufen parallel als 0.7.x weiter; größere neue Funktionen werden bis
0.8.0 zurückgestellt, damit nicht laufend neue Oberfläche ohne diese Standards entsteht.
Planung und Aufgabenverteilung: [Meilenstein „v0.8.0“](https://github.com/nicolettas-muggelbude/RechnungsFee/milestone/8) + Sammel-Issue #455.

**Ziel:** WCAG 2.1 AA für die Kernabläufe; restliche Bereiche schrittweise in 0.8.x.

### 1. Fundament
- [ ] Alle Dialoge auf die gemeinsame Modal-Basis (`components/Modal.tsx`, PR #452: `role="dialog"`,
  `aria-modal`, `aria-labelledby`, Startfokus, Focus-Trap, Esc, Fokus zurück) – ca. 21 Dialoge.
  Neu seit dem Abzweig von `release/0.8.0` (auf `main`, kommen mit dem Merge): `BuchungsHinweisDialog`
  (PR #498, Hinweis bei freier ig. Lieferung) – bisher ohne `role="dialog"`/`aria-modal`/Focus-Trap
- [ ] Esc in offenen Auswahllisten (Land, Stammdaten, Datum) schließt nur die Liste, nicht den Dialog
- [ ] `aria-live="polite"` für Statusmeldungen (Gespeichert, Fehler, Import-Ergebnisse)
- [ ] Landmarken in `AppLayout.tsx`: `<main>`, `<nav>`, `<header>` (cvreyher, PR 1)
- [ ] Dekorative Icons/Emojis mit `aria-hidden="true"`, Icon-Buttons mit `aria-label` (Layout und
  Sidebar: cvreyher, PR 1)

### 2. Formulare
- [ ] `htmlFor` + `id` in allen Formular-Labels
- [ ] Pflichtfelder mit `aria-required`, Fehlermeldungen per `aria-describedby` am Feld
- [ ] Comboboxen (Land, Stammdaten, Artikel, Kategorie) mit `role="combobox"`, `aria-expanded`,
  `aria-activedescendant`; Pfeiltasten + Enter, kein Mausklick nötig
  - [ ] Pfeil-Knopf bzw. Alt+↓ öffnet die vollständige Liste, auch bei leerem Feld (Kunden,
    Lieferanten, Artikel – bisher erst ab 1 bzw. 2 Buchstaben); bei vielen Artikeln nach
    Artikelgruppe gegliedert, mit Suche in der offenen Liste (Issue #557, Markus)
- [ ] Datumsfelder per Tastatur bedienbar
- [ ] Tabellen mit `<thead>`/`<tbody>`/`scope`

### 3. Kernabläufe komplett per Tastatur
- [ ] Navigation: Seitenleiste per Tab, aktiver Punkt per Enter (cvreyher, PR 1)
- [ ] Listen (Rechnungen, Kunden …) per Pfeiltasten, Enter öffnet das Detail-Panel
- [ ] Sortierbare Spaltenköpfe (Issue #555, Markus): gemeinsame Komponente mit `aria-sort`, per
  Tastatur bedienbar, Sortierung je Liste gemerkt; Stammdaten (Kunden, Lieferanten, Artikel) und
  Fakturierungs-Übersichten (Rechnungen, Angebote, Aufträge, Proforma, Lieferscheine, Gutschriften);
  Journal (bisher Einzellösung für Datum/Belegdatum) auf dieselbe Komponente umstellen
- [ ] Rechnung schreiben und finalisieren (inkl. Positionszeilen: Tab durch alle Spalten)
- [ ] Positionen verschieben (Issue #504, thomaskron): ↑/↓-Knöpfe je Zeile + Alt+↑/↓, Positionsnummern
  folgen automatisch; alle Positionstabellen (Rechnung, Angebot, Auftrag, Proforma, Lieferschein,
  Wiederkehrend). Kein Drag-and-drop ohne Tastaturalternative
- [ ] Positionstabellen: Beschreibung breiter bzw. mehrzeilig, mehr Platz für die Eingabe (Issue #557)
- [ ] Zahlung buchen, Journal-Buchung, Eingangsrechnung importieren (inkl. Dropzone und Postfach)
- [ ] Bestätigungsdialoge (Ja/Nein) per Enter/Leertaste, Esc schließt
- [ ] Trennlinien (Liste ↔ Formular `useSplitterBreite`, Liste ↔ Detail `components/DetailTrennlinie.tsx`,
  Issue #599) per Tastatur: fokussierbar, `role="separator"` + `aria-orientation="vertical"` +
  `aria-valuenow/min/max`, Pfeiltasten verschieben (Umschalt = größere Schritte), Pos1/Ende = Min/Max,
  Enter oder Doppelklick setzt zurück

### Redesign & Themes (Issue #614, cvreyher)
- [ ] Neues Design auf shadcn/ui (Radix UI) mit semantischen Farb-Tokens als CSS-Variablen statt fester
  Tailwind-Farben und `dark:`-Varianten (rund 4.500 Stellen)
- [ ] Themes unter Einstellungen → Ansicht, je Theme hell und dunkel, alle nach WCAG AA:
  - [ ] „Klassisch“: heutiges Aussehen samt Layout (Farben leicht angehoben, wo AA heute verfehlt
    wird; Zuordnung im Kommentar in #614)
  - [ ] „Neu“: Design von cvreyher
  - [ ] „Hoher Kontrast“
- [ ] App-Rahmen (Navigation, Kopfzeile, Inhaltsbereich) in zwei Varianten „Neu“ / „Klassisch“;
  Abstände, Rundungen und Schriftgrößen ebenfalls als Tokens, Seiten nur einmal
- [ ] Menü-Akzentfarbe bleibt wählbar
- [ ] PRs gegen `release/0.8.0`, Reihenfolge laut cvreyher (#455): 1. Grundsetup (shadcn, Tokens),
  Layout und Sidebar inkl. Rahmen-Variante „Klassisch“, 2. Formulare und Kalender, 3. Tabellen,
  4. Dialoge – Modal-Basis (`components/Modal.tsx`) behält ihre API und läuft intern auf dem
  Radix-Dialog; mit Simperdy abgestimmt (#455), vor PR 4 festgehalten:
  - [ ] `aria-modal="true"` ausdrücklich an `DialogContent` (Radix setzt es nicht mehr selbst)
  - [ ] Esc bei offener Auswahlliste: `onEscapeKeyDown`-Sperre in der Modal-Basis (`preventDefault()`,
    solange innen ein `[aria-expanded="true"]`-Popup offen ist), sonst schließt Radix den Dialog mit
  - [ ] Tests aus `Modal.test.tsx`: Nutzerverträge bleiben Pflicht (Fokus bleibt im Dialog, kommt
    zurück, Esc-Reihenfolge); 6 von 13 Fällen auf `focusin`/`focusout` bzw. `waitFor` umstellen, Tab-
    Durchlauf zusätzlich im echten Browser prüfen (jsdom beweist ihn nicht)
  - [ ] `klickZumSchliessen={false}` (ImportDialog) über `onPointerDownOutside`/`onInteractOutside`
    mit `preventDefault()`
  - [ ] Titel bleibt `<h3 id>`: `DialogTitle asChild` (sonst `h2`, Padding im ImportDialog bricht);
    `autoFocus` ignoriert Radix, bei Dialogen mit anderem Startfeld `onOpenAutoFocus`
- [ ] Danach eigener Schritt: Auswahllisten (Land, Stammdaten) auf Radix Select/Popover, dann regelt
  das Ebenen-Stapeln die Esc-Reihenfolge von selbst und die Sperre kann entfallen
- [ ] Prüfen in der Tauri-Hülle (WebKitGTK, WebView2, WKWebView), nicht nur im Browser
- Kontraste nachrechnen: `scripts/kontrast_pruefen.py` (Tailwind-Namen oder Hex, Paare aus Datei,
  Rückgabewert 1 bei Verfehlung, `--zaehlen` für die Farbklassen im Code)

### 4. Prüfwerkzeuge & Abnahme
- [ ] `eslint-plugin-jsx-a11y` im Lint
- [ ] ESLint aufräumen (Stand main 2026-11-20: 135 Fehler, keine echten Programmfehler; Großteil aus
  den neuen React-Compiler-Regeln von `eslint-plugin-react-hooks` 7):
  - [ ] Kosmetik ohne Verhaltensänderung: `no-useless-escape` (changelog.ts), `no-unused-vars`,
    Kommentare in leeren `catch`-Blöcken, `no-useless-assignment` (RechnungenPage)
  - [ ] `react-hooks/immutability` beim gewollten Filterspeicher (Journal, Bank-Import …) bewusst
    freigeben wie beim Dashboard
  - [ ] `set-state-in-effect` / `refs` / `purity` vorerst als Warnung, beim Umbau der jeweiligen Seite mitnehmen
  - [ ] `no-explicit-any` (64) schrittweise, spätestens beim Refactoring nach 1.0
  - [ ] Danach ESLint in die CI (`ci.yml`), damit keine neuen Fehler dazukommen
- [ ] axe-Prüfung in den Vitest-Tests der umgestellten Komponenten
- [ ] Kontrast-Check für Hell- und Dunkelmodus (je Theme, `scripts/kontrast_pruefen.py`)
- [ ] Manueller Durchlauf der Kernabläufe mit NVDA (Windows) und Orca (Linux), VoiceOver (macOS)
  wenn möglich – Linux (WebKitGTK) unterstützt Screenreader schwächer, dort nur Bestätigtes zusagen

### Bereits vorhandene Tastaturkürzel

| Kürzel | Aktion | Status |
|--------|--------|--------|
| Strg + F | Suchfeld auf der aktuellen Seite fokussieren | ✅ v0.3.33 |
| Strg + Shift + E | Direkt zu Eingangsrechnungen | ✅ v0.3.26 |
| + / E / A | Journal: neue Buchung, Einnahme/Ausgabe wechseln | ✅ |

### Später (0.8.x, kein Muss für 0.8.0)
- Selten genutzte Bereiche (Anlage EKS, Inventur, DATEV-Details …) schrittweise nachziehen
- Komfort-Kürzel: Strg + N (neues Dokument), Strg + S (speichern), Strg + Enter (finalisieren)

---

## 📋 v0.8.1 – vorgemerkt

- [ ] **Anlagenverzeichnis schon beim Buchen** (Folge aus Issue #607) – wird eine Ausgabe (Journal,
  Split, Zahlung einer Eingangsrechnung) auf einer Anlage-Kategorie gespeichert, direkt fragen
  „Ins Anlagenverzeichnis übernehmen?“ und das Formular mit `GET /anlageverzeichnis/vorschlag/{journal_id}`
  vorausfüllen. Seit v0.7.15 erscheinen fehlende Einträge nur nachträglich als Hinweis in Cockpit und
  EÜR. Neuer Dialog → bewusst auf der barrierefreien Dialog-Basis aus v0.8.0.

- [ ] **Modus „Nur Rechnungsstellung“** (Issue #501, Wunsch aus der Community) – Buchhaltung,
  Auswertungen und Eingangsrechnungen ausblenden, sichtbar bleiben Fakturierung und Stammdaten.
  Feld `unternehmen.ausgeblendete_bereiche` als Liste (vorbereitet für getrennte Schalter, Muster wie
  `dashboard_config`), vorerst ein Schalter für alle drei Bereiche; gemeinsame Prüfung
  `bereichSichtbar()` für Menü, Seiten (auch Direktaufruf), Dashboard-Widgets, Tastenkürzel und das
  Tagesabschluss-Banner. Im Hintergrund wird weiter gebucht (Zahlungsstatus, Mahnwesen), nichts
  gelöscht. Hinweis beim Einschalten, neue Frage im Setup-Wizard („Rechnungen schreiben / Rechnungen
  und Buchhaltung“) → Wizard mit leerer DB testen. Bewusst nach v0.8.0: neue Oberfläche erst auf der
  barrierefreien Basis, v0.8.0 baut `AppLayout.tsx`-Navigation und Dialoge um.
- [ ] **Mehrere Rechner: neueres Backup beim Start erkennen** (Issue #461, lindesbs und TD1; Duplikat
  #500 aus PR #473) – wer RechnungsFee abwechselnd auf zwei Rechnern nutzt und über die externen Backups abgleicht, soll beim Start erfahren, dass ein anderer Rechner ein neueres Backup geschrieben hat. Skizze: Opt-in-Schalter „Ich nutze RechnungsFee auf mehreren Rechnern“ (Standard aus – gleichzeitiges Arbeiten auf beiden Rechnern würde beim Übernehmen Daten überschreiben); Gerätekennung im Backup-Dateinamen (Rotations-Regex `_EXTERN_BACKUP_RE` anpassen); jeder Rechner merkt sich lokal außerhalb der DB (die mitwandert), welches Backup er zuletzt geschrieben/übernommen hat; Startprüfung der Zielordner (lokal/SMB) nur über Dateinamen, ohne Entschlüsseln; Hinweis „Neueres Backup von <Rechner> – übernehmen?“ über die vorhandene Wiederherstellung mit Neustart und gespeichertem Passwort; Konfliktwarnung, wenn auch lokal seit dem letzten Abgleich gearbeitet wurde (vorher automatisch lokal sichern).
  Vor dem Übernehmen immer erst lokal sichern (TD1). Gilt für alle externen Ziele (lokal, SMB, FTPS).
- [ ] **Spalten ein-/ausblenden** (Issue #581, Markus) – Menü „Spalten“ je Liste, auf der
  gemeinsamen, barrierefreien Tabellen-Grundlage aus v0.8.0 (21 Seiten mit eigenen Tabellen, keine
  gemeinsame Komponente); Menü per Tastatur und Screenreader bedienbar; Auswahl in der DB gespeichert
  (wandert mit dem Backup, Muster wie `dashboard_config`); Anfang: Rechnungen, Journal, Kunden,
  Lieferanten; zusätzliche Spalten wie Lieferanten-Rechnungsnr., Kategorie, Fälligkeit.
  Vorab in v0.7.14: Lieferanten-Rechnungsnr. als zweite Zeile in der Eingangsrechnungsliste.
- [ ] **FTPS als externes Backup-Ziel** (Issue #461, TD1) – viele haben über ihre Webseite einen
  FTP-Zugang. FTPS (`ftplib.FTP_TLS`, keine zusätzliche Bibliothek) als Standard; unverschlüsseltes FTP
  nur als bewusst gewählte Option mit Warnung (Zugangsdaten gehen im Klartext übers Netz – die
  Backup-Datei selbst ist AES-256-verschlüsselt). Zugangsdaten wie bei SMB (`backup_smb_*`), Rotation
  über `_EXTERN_BACKUP_RE` wie bei lokal/SMB, Zertifikatsprüfung mit TOFU-Option wie bei SMTP/IMAP.
- [ ] **Unternehmen-Seite neu gliedern** (Anlass Issue #699) – der Reiter „Funktionen“ ist zu lang
  und gemischt. Erst nach dem Merge des Redesigns (#620), sonst weitere Konflikte. Vorschlag:
  - Neuer Reiter **Rechnungen**: Zahlungshinweis, Zahlungsziel, Skonto, Anrede, GiroCode (bisher oben in „Funktionen“)
  - **Funktionen** nur noch Schalter, gegliedert: *Dokumente* (Lieferscheine, Angebote, Proforma,
    Aufträge, wiederkehrende Rechnungen, Abschlagsrechnungen) · *Rechnungen & E-Rechnung* (Reverse
    Charge im Inland, BT-22, ZUGFeRD-Anhänge, öffentliche Auftraggeber) · *Buchhaltung & Bank*
    (Kontostände, wiederkehrende Buchungen, Bank-CSV-Import, Buchungsanzeige) · *Daten & Komfort*
    (Adressvorschläge, Datenübernahme, Profile)
  - Neuer Reiter **Verbindungen**: helloCash (#647), künftige Konnektoren (v0.9.0)
  - Rechnungspostfach (IMAP) bleibt bei E-Mail (gleiche Zugangsdaten wie der Versand)
  - Verweise „Einstellungen → Unternehmen → Funktionen“ in Wiki, Hinweistexten und Changelog prüfen

---

## 🌍 Nach v0.8.0 – Mehrsprachigkeit (Issue #695, Anfrage aus der bulgarischen Community, 2026-12-15)

Bisher ist alles fest auf Deutsch: keine Übersetzungsbibliothek, keine Sprachdatei, Texte direkt in
den 106 `.tsx`-Dateien (mehrere tausend Texte), Fehlermeldungen der API und PDF-Beschriftungen fest im
Backend. Die alte Planung in `docs/12-hilfe-system.md` („Englisch ab 1.1, Framework schon im MVP“)
wurde nie umgesetzt.

**Bewusst nach dem Merge von `release/0.8.0`:** Das Redesign (#614) baut fast alle Seiten um –
Texte vorher herauszuziehen ergäbe Konflikte in praktisch jeder Datei. Nur Schritt 1 ließe sich
vorab allein vorbereiten.

- [ ] **Grundgerüst** – react-i18next, Deutsch als Ausgangsdatei (`de.json`), Sprachauswahl in den
  Einstellungen, fehlende Übersetzung → Deutsch. Datums-/Zahlenformate über `Intl` je Sprache
- [ ] **Texte herausziehen** – Seite für Seite feste Texte durch Schlüssel ersetzen (größter Teil der
  Arbeit); neue Seiten ab dann nur noch mit Schlüsseln
- [ ] **Übersetzungsplattform** – Weblate oder Crowdin (für Open Source kostenlos), damit die Community
  im Browser ohne Git übersetzen kann; erste Zielsprachen Bulgarisch und Englisch
- [ ] **Meldungen des Backends** – Fehlercodes, die das Frontend übersetzt (oder Übersetzung über
  `Accept-Language`)
- [ ] **Fachbegriffe** – Steuerlogik bleibt deutsch; EÜR, UStVA, § 19 usw. in anderen Sprachen erklären
  statt wörtlich übersetzen, Hinweis „gilt nur für deutsches Steuerrecht“
- [ ] **Dokumente (getrennt davon)** – Sprache der PDFs (Rechnung, Angebot, Mahnung) je Kunde, nicht
  nach der Sprache der Oberfläche; Pflichtangaben nach § 14 UStG bleiben vollständig

---

## 📋 v0.9.0 – REST-API, MCP-Server und Konnektoren

Reihenfolge: zuerst die öffentliche REST-API als gemeinsamer Weg, MCP und Konnektoren setzen darauf
auf, statt eigene Zugänge zu bauen.

- [ ] **Öffentliche REST-API** (Issue #513) – das Backend ist intern bereits eine REST-API (FastAPI,
  ~300 Endpunkte), aber unversioniert, nur mit Sitzungsschlüssel (seit v0.7.12) und auf zufälligem
  Port. Für Dritte: stabile, versionierte Schnittstelle `/api/v1/…` mit OpenAPI-Doku (entkoppelt von
  der internen); feste Adresse, standardmäßig nur lokal, optional im Netzwerk; Schreibzugriffe über
  dieselben Wege wie die Oberfläche (GoBD, Nummernkreise, Signaturen), kein Datenbankzugriff.
  Einschränkung Desktop-App: nur erreichbar, solange RechnungsFee läuft.
  - **API-Tokens** mit Recht lesen / schreiben, in den Einstellungen erzeugt, nur einmal angezeigt,
    danach nur als Hash gespeichert, jederzeit sperrbar.
  - **Erster Schritt** (DonKeWu, Belege aus paperless-ngx): Kategorien und Buchungen lesen;
    Eingangsrechnungs-**Entwürfe** mit Beleg und Kategorie je Position anlegen (statt direkter,
    sofort signierter Journalbuchungen); in der App Sammelaktion „Entwürfe prüfen und finalisieren“
    mit Vorschau.
  - Danach: Kunden, Artikel, Ausgangsrechnungs-Entwürfe anlegen, Rechnungen und Angebote lesen inkl. PDF.
- [ ] **MCP-Server** (Issue #429) – Model-Context-Protocol-Server für KI-Assistenten auf Basis der
  REST-API (gleiche Tokens und Rechte, keine eigenen Endpunkte).
- [ ] **Konnektoren** auf Basis der REST-API: Zammad und paperless-ngx (#473), Etsy/Onlineshops (#469),
  hellocash und Kassensysteme (#13, POS). Je Konnektor eigener Umfang, Reihenfolge nach Nachfrage.

---

## 📋 v0.7.18 – Kontostände und Kontoblätter der Zahlungskonten (Issue #670, ma42)

Bisher: Saldo nur für die Barkasse (Kassenbestand), Journalfilter nur bar/unbar. Bank-,
Zahlungsdienstleister- und Kassensystem-Konten haben keinen Anfangsbestand, und `journal.konto_id` setzen
nur Bank-Import und Buchungsvorlagen – normale Buchungen und Rechnungszahlungen speichern nur „Bank“.
Zieht den ersten Punkt von „Konto je Zahlung“ (#162, unten) vor.

**Optional:** Schalter `unternehmen.kontostaende_aktiv` (Einstellungen → Unternehmen → Funktionen,
Standard aus, nicht im Setup-Wizard). Aus = alles wie bisher, keine Kontoauswahl, kein Kontoblatt, kein
Widget. Ein einzelnes Konto je Zahlungsart darf trotzdem immer still in `konto_id` landen (unsichtbar,
macht späteres Einschalten vollständiger).

Stufe 1 – Kontoblatt:
- [x] `konten`: Anfangsbestand + Stichtag (Migration 226; nur mit Schalter sichtbar)
- [x] Beim Einschalten Anfangsbestände erfassen: Dialog mit allen aktiven Zahlungskonten (Bank,
  Zahlungsdienstleister, Kassensystem; Barkasse hat schon ihren Kassenbestand), je Konto Stichtag +
  Stand laut Kontoauszug. Vorschlag Stichtag: Beginn des Wirtschaftsjahres. Bewegungen vor dem
  Stichtag zählen nicht in den Saldo. Später im Kontoformular änderbar (auch beim Anlegen)
- [x] Konto ohne Anfangsbestand: Hinweis „Anfangsbestand fehlt“ statt eines falschen Saldos
- [x] Konto beim Buchen speichern: bei mehreren Konten derselben Art Auswahl in Journal, Split,
  „Zahlung erfassen“ (Schnellbuchungen laufen übers Journalformular). **Bei einem Konto bewusst kein
  stilles `konto_id`**: die Auswertung ordnet ohnehin dem einzigen Konto zu, und ein gesetztes Konto
  mit eigener DATEV-Nummer hätte Vorrang vor der globalen DATEV-Einstellung (Export-Änderung)
- [x] Altbuchungen ohne `konto_id`: dem Standardkonto der Zahlungsart zuordnen – **entschieden
  2026-12-10: nur in der Auswertung**, keine Migration auf versiegelte Zeilen
- [x] Kontoblatt je Konto: Bewegungen mit laufendem Saldo ab Stichtag (Einstellungen → Konten), CSV
- [x] Kontoblatt als PDF (A4 quer wie der Journal-Export)
- Nicht: Kontoblätter für Aufwand/Erlös (doppelte Buchführung; dafür Kontenübersicht + DATEV-Export)

Stufe 2 – Dashboard:
- [x] Widget „Kontostände“ (standardmäßig ausgeblendet, nur mit Schalter), aktueller Saldo je Zahlungskonto
- [x] Abgleich mit dem Kontostand aus dem Bank-CSV (`bank_transaktionen.saldo`, falls geliefert):
  „laut Bank X, laut RechnungsFee Y“ – beide am Tag der letzten Bankzeile; mehrere Zeilen am Tag →
  Endstand über die Saldo-Kette (Dateireihenfolge je Bank verschieden), nicht eindeutig → kein Abgleich
  (`utils/kontostaende.py::bank_saldo`). Nicht für CAMT (liefert keinen Saldo je Zeile)

---

## 📋 Vor v1.0 – Konto je Zahlung (Issue #162)

Zusammen mit der POS-Anbindung (jede POS-Buchung bucht auf eine bestimmte Kasse), nach v0.8.0.
Bereits vorhanden (Migration 110): `journal.konto_id`, `konten.datev_kontonummer`; der Bank-Import setzt
das Konto, der DATEV-Export nutzt dann dessen Nummer als Gegenkonto.

- [ ] Kontowahl bei „Zahlung erfassen“, im Buchungsformular und im CSV-Import statt nur Zahlungsart
- [ ] Jedes unter Einstellungen → Konten angelegte Konto erscheint automatisch als Zahlungsweg in allen
  Formularen (Journal, Split, Zahlung erfassen, Buchungsvorlagen, Schnellbuchungen, Filter), ohne
  Code-Änderung je Anbieter. Grundlage seit v0.7.15: jedes neue Konto bekommt automatisch die nächste
  freie DATEV-Nummer (`utils/datev_konten.py`), der Export nutzt sie bei jeder Buchung mit Konto
- [ ] Kassen als Konten (Kontoart `bar`), Mehrfach-Kasse inkl. Kassenbuch/Tagesabschluss je Kasse
- [ ] weitere Zahlungsdienste (Klarna, Mollie, Stripe) ohne Code-Änderung als Konto anlegbar
- [ ] DATEV-Gegenkonto immer aus dem Konto; globale `unternehmen.datev_konto_*` danach entfernen
- [ ] „Privat bezahlt“ (v0.7.12) als Konto-Variante übernehmen

---

## 📦 Nach 1.0 – Wareneingang und Bestellwesen (Issue #646, PR #644 macer-projects)

Großes Opt-in (Einstellungen → Unternehmen → Funktionen), nur zusammen mit der Lagerführung.
Heute senkt nur das Finalisieren von Ausgangsrechnung/Lieferschein den Bestand (#505), Zugänge
werden beim Artikel von Hand nachgetragen – zeitaufwendig und fehleranfällig bei vielen Positionen.

- [ ] Aus der Eingangsrechnung einen Eingangslieferschein anlegen; fehlende Artikel vorher anlegen
- [ ] Lieferscheinnummer des Lieferanten + eigene Nummer (Nummernkreis)
- [ ] Ankunft ganz oder teilweise erfassen (Datum, Mengen, Zustand/Notiz), Status offen/teilgeliefert/vollständig
- [ ] Jede Ankunft bucht das Lager hoch, Storno mit Begründung bucht zurück
- [ ] Anhang je Lieferung (Foto/Datei, z. B. für Reklamationen)
- [ ] Artikel-Verlauf (laufender Bestand, Filter, CSV) – kann als eigener kleiner PR vorgezogen werden
- [ ] Darauf aufbauend: Bestellwesen

---

## 📦 Nach 1.0 – Vermietung und Verpachtung (Issue #691, st3phan76)

Private Vermietung sind Überschusseinkünfte (Anlage V, Werbungskosten), keine Gewinneinkünfte –
EÜR, Anlage G/S und die Schwelle nach § 141 AO passen dafür nicht. Eigene Tätigkeitsart statt
Auswahlpunkt, der die vorhandenen Auswertungen falsch weiterlaufen ließe. Rechtsform
„Privatperson“ ist seit v0.7.18 wählbar (nur Anzeige/EKS). Zeitpunkt nach 1.0, sinnvoll zusammen
mit GbR/Personengesellschaften (#402), weil Vermietung oft gemeinschaftlich läuft
(Bruchteilsgemeinschaft/GbR, gesonderte und einheitliche Feststellung).

- [ ] Tätigkeitsart „Vermietung / Vermögensverwaltung“: EÜR, Anlage G/S, GuV-Warnung ausblenden
- [ ] Kategorien Einnahmen (Miete, Umlagen) und Werbungskosten nach Anlage V
- [ ] Objekte (Wohnung/Haus) als Zuordnung je Buchung, Auswertung je Objekt
- [ ] Gebäude-AfA (2 % / 3 % / 2,5 %), Aufteilung Grund und Boden
- [ ] Steuerbefreiung § 4 Nr. 12 UStG (Wohnraum), Option nach § 9 UStG bei Gewerbemiete
- [ ] Auswertung Anlage V
- [ ] Branchenvorlage „Vermietung / Verpachtung“

---

## 📋 Erinnerung an Angebote (Issue #701, st3phan76)

- [x] Stufe 1 (v0.7.18): Knopf „Erinnern“ mit eigener Mailvorlage, Frist dabei verlängern, Verlauf beim Angebot, Dashboard-Widget „Angebote laufen ab“ (Vorlauf einstellbar)
- [ ] Stufe 2: halbautomatisch/automatisch erinnern (Vorschlagsliste wie im Mahnwesen, Versand per SMTP), höchstens einmal je Frist
- [ ] Abgelaufene Angebote automatisch auf „Abgelaufen“ setzen (kein Löschen – Geschäftsbrief, Aufbewahrungspflicht)

---

## 📦 Nach 1.0 – Anfragen aus Website-Formularen (Issue #700, st3phan76)

Anfragen kommen heute per Mail aus Kontaktformularen und werden von Hand als Kunde/Angebot
abgetippt. Schwierigkeit: Jedes Formular baut seine Mail anders auf, Name/Firma/Adresse stehen im
freien Text (anders als beim Rechnungspostfach #451, das nur PDF/XML-Anhänge übernimmt) – ohne
Zuordnung je Formular wäre die Erkennung geraten.

- [ ] Weg über die REST-API (#513): Formular legt Kunde bzw. Angebotsentwurf direkt an (zuverlässiger, kein Parsen)
- [ ] Anfragen-Postfach per IMAP (für Formulare, die sich nicht anpassen lassen, z. B. Baukasten-Websites ohne externe Dienste): Filter „An/Von/Betreff enthält“, Feldzuordnung je Formular, Übernahme als Kunde oder Angebot
  - Zuordnung per Schlüsselwort (Vorschlag st3phan76): Mailtext lesen (Text-Teil, sonst HTML ohne Tags), zeilenweise ab Startschlüssel (z. B. „Name:“) bis Zeilenende, getrimmt → Feld; Schlüssel je Formular einmal festlegen
- [ ] Anfrage optional speichern mit Löschfrist (DSGVO, zweckgebunden)

---

## 🌿 Release-Strategie nach 1.0 – Stable/Beta-Trennung

**Anlass:** Nach dem 1.0-Release soll die Weiterentwicklung (Beta/2.x) strikt von der stabilen 1.x-Linie getrennt werden. In der Vergangenheit gab es Testversionen (Branches `testing/backend-shutdown`, `testing/qr-code-debug`), bei denen Änderungen versehentlich im `main` landeten – das darf mit dem 1.x-Stable-Branch nicht mehr passieren, reine Disziplin/Worktree-Trennung reicht nicht (siehe auch die frühere `web`-Branch-Worktree-Verwechslung).

**Entscheidung: Branch-per-Stable-Linie + technische Sperre, nicht nur Konvention.**

- Bei 1.0-Release: `1.x`-Branch am Tag abzweigen. `main` wird der aktive Beta/Next-Pfad, dort läuft die freie Weiterentwicklung ohne Einschränkung.
- **GitHub Branch-Protection auf `1.x`**: direkte Pushes serverseitig sperren, Änderungen nur per Pull Request gegen `1.x`. Das macht es technisch unmöglich, dass ein Fehlgriff (falscher Branch, falscher Worktree, KI-/Mensch-Fehler) unbemerkt in der stabilen Linie landet – im Gegensatz zu reiner Branch-Disziplin, die genau das beim `web`-Branch nicht verhindert hat.
- **Wichtiger Fund (2026-07-21):** `main` hat bereits eine klassische Branch-Protection (Pflicht-Review + Status-Check „test (ubuntu-latest)") – aber `enforce_admins` steht auf `false`. Beim Release v0.4.20 wurde die Regel dadurch beim Push als Repo-Owner stillschweigend umgangen („Bypassed rule violations"). **Für `1.x` muss `enforce_admins: true` gesetzt werden**, sonst greift die geplante Sperre nicht einmal für die eigene Solo-Maintainerin – die ganze Garantie wäre wirkungslos.
- `main` bleibt bewusst ohne diese Sperre.

**Praktischer Ablauf für 1.x-Bugfixes:**
1. Fix-Branch von `1.x` abzweigen (z. B. `hotfix/1.x-issue-123`)
2. Fix committen, pushen, PR gegen `1.x` öffnen (auch als Solo-Maintainerin – die Sperre erzwingt den PR-Umweg)
3. PR mergen → einziger Weg wie etwas auf `1.x` landet
4. Patch-Tag von `1.x` aus setzen (`v1.0.1`, `v1.0.2`, …) – eigenes Tag-Schema getrennt von Beta-Tags (`v2.0.0-beta.N`)
5. Falls relevant für Beta: Commit per Cherry-Pick nach `main` nachziehen

Restrisiko ist nur noch Schritt 5 (vergessener Forward-Port) – harmlose Kategorie (Fix fehlt vorübergehend in Beta, auffällig) statt der vorherigen Gefahr (Test-Code landet unbemerkt in Stable).

**Feature-Übernahme von Beta nach 1.x (umgekehrte Richtung):**
Wenn eine Beta-Funktion sich bei der Testgruppe bewährt hat, wird **nicht der ganze Beta-Branch übernommen**, sondern nur der geprüfte Feature-Commit per Cherry-Pick von `main` (Beta) nach `1.x` gezogen – andere, noch unfertige Beta-Features bleiben außen vor. `1.x` wächst so gezielt um genau das, was sich bewährt hat.

**Schema-Versionsregel (kritisch, verhindert Kollisionen bei der Feature-Übernahme):**
`SCHEMA_VERSION` muss über beide Branches hinweg eine einzige, fortlaufende Kette bleiben. Deshalb: jeder 1.x-Bugfix, der eine Migration braucht, wird **sofort** (nicht irgendwann gesammelt) per Cherry-Pick auch nach Beta vorgezogen – nicht nur "bei Gelegenheit". Nur so bleibt Betas `SCHEMA_VERSION` immer ≥ der von 1.x, und eine spätere Feature-Übernahme aus Beta kollidiert nicht mit einer inzwischen unabhängig auf 1.x vergebenen Versionsnummer.

**Weitere Punkte, die bei Umsetzung zu klären sind:**
- Tauri-Updater: eigene Update-Channels (stable/beta) nutzen, damit Beta-Releases nicht automatisch an 1.x-Nutzer verteilt werden; Beta-Releases auf GitHub als "Pre-release" markieren.
- `build.yml`-Tag-Trigger muss Beta-Tag-Schema (`v2.0.0-beta.N`) von echten Releases unterscheiden können.
- Downloadseite (`web`-Branch) darf Beta nicht über den stabilen Download-Link schreiben; eigener, klar getrennter Download-Bereich für die Testgruppe.

**Einordnung:** Entspricht dem Branchüblichen (Release-Branch pro stabiler Linie, z. B. Node.js LTS, Kubernetes `release-1.XX`, PostgreSQL `REL_XX_STABLE`) – kein Sonderweg. Alternative Modelle (Git Flow, Release-Trains wie Firefox/Chrome, Trunk-based+Feature-Flags) wurden verglichen und als zu schwergewichtig bzw. nicht passend für Solo-/Kleinprojekt mit unregelmäßigem Patch-Rhythmus verworfen. Diskussion 2026-07.

---

## 💡 Ideen (ohne Zeitplan)

- **E-Rechnungen prüfen** – Community-Wunsch Markus (2026-11-23), Umfang abgestimmt:
  - **Eigene Rechnungen – Normprüfung in der Testsuite statt je Rechnung:** Das XML entsteht aus
    Code, ein korrekt erzeugter Fall ist bei jeder Rechnung korrekt. Deshalb jeden Weg durch den
    Code einmal als Test (Kleinunternehmer, Reverse Charge, ig. Lieferung, Drittland, § 25a, mehrere
    Steuersätze, Rabatte, Gutschrift, Abschlag mit Abzug, öffentliche Auftraggeber/XRechnung,
    Einmalkunde) gegen XSD und Schematron (EN 16931, XRechnung KoSIT) prüfen – läuft bei jeder
    Änderung und jedem Bibliotheks-Update mit. Dazu **Rundlauf-Tests** für die Zuordnung (erzeugen →
    mit dem eigenen Import wieder einlesen → Feld für Feld vergleichen), weil ein Validator falsch
    zugeordnete, aber formal gültige Felder nicht findet.
  - **Eigene Rechnungen – je Rechnung nur Vollständigkeit der Daten** vor dem Finalisieren (fehlt
    Kundenadresse, USt-IdNr. bei Reverse Charge, eigene Steuernummer …), ohne Validator; Vorbild
    `zugferd.py::xrechnung_pflicht_fehler()` für öffentliche Auftraggeber.
  - [x] **Eingangsrechnungen** (Issue #663, v0.7.21) – Hinweis auf fehlende Pflichtangaben nach
    § 14 Abs. 4 UStG und, anders als zuerst geplant, auch Normprüfung beim Import (EN 16931,
    XRechnung KoSIT) lokal per Schematron (`utils/erechnung_norm.py`); nur Hinweise, die Übernahme
    bleibt möglich.

- **Kalenderansicht** (Issue #198, Folge-Feature) – Vollständige Monatsansicht mit Buchungen, Steuerfristen und Feiertagen. Setzt Steuer-Fristenliste voraus. Größerer Scope, kein fester Zeitplan.

- **Artikel-Varianten** – Varianten eines Artikels (z. B. Größe, Farbe) mit eigenem Preis und Bestand; Auswahl direkt in der Rechnungsposition (Issue #171)

- **Rich-Text-Editor für Einleitungstext** – WYSIWYG-Editor (z. B. TipTap oder Quill) statt Markdown-Textarea für den Einleitungstext auf Rechnungen; aktuell: Markdown mit `**fett**`-Unterstützung im PDF

- **Thunderbird-Versand auf weitere Dokumenttypen ausweiten** – bisher nur für Rechnungen umgesetzt (Issue #147); Angebote, Proforma, Aufträge, Mahnungen und Belege laufen weiterhin ausschließlich über SMTP/mailto. Gleiches Muster (`sendeUeberThunderbird()` in `utils/thunderbirdVersand.ts`), nur die jeweilige `handleMail()`-Stelle ergänzen.

- **§13b-/Reverse-Charge-Kennzeichen für eigene Kategorien** (Issue #459) – die Sonderfall-Behandlung (§13b Abs. 1/2, ig. Erwerb, Einfuhrumsatzsteuer) hängt an `kategorien.ust_sonderfall`, das bisher nur die mitgelieferten Kategorien tragen; selbst angelegte Kategorien (z. B. „Plattformgebühren Airbnb“) werden nur über das SKR-Konto (3123/5923 usw.) erkannt. Auswahlfeld in der Kategorienverwaltung (Schema/API/Formular), Konto-Heuristik bleibt Fallback.

- **Erweiterbare Kontenpläne** – Built-in-Pakete (SKR03 vollständig) und CSV-Import eigener Kontenpläne
- **LLM-gestützte Felderkennung** – lokales Modell via ollama als Opt-in für bessere OCR-Zuordnung
- **Fahrtenbuch-App (Android/iOS)** – GPS-Erfassung, GoBD-konform, Export an RechnungsFee
- **AQBanking als Option** – Kontoumsätze direkt von der Bank abrufen (FinTS/HBCI über AQBanking) als Alternative zum bestehenden CSV-/CAMT-Import; optional, der Datei-Import bleibt. Kein fester Zeitplan.
- **Kontoumsätze per Bank-API** (Issue #727) – Umsätze bei Banken ohne FinTS (z. B. Finom) über deren eigene Schnittstelle abrufen; freiwillig einschaltbar, nur lesend, Übernahme durch den vorhandenen Bank-Import mit Vorschau, der Datei-Import bleibt. Vorher zu klären: Erlaubnis der Bank für Drittprogramme, vollständige Umsätze mit fester Kennung (Dubletten-Erkennung), Zulassungspflicht nach ZAG. Kein fester Zeitplan.
- **Docker-Version** – containerisiertes Deployment für Selbst-Hoster (Backend + Frontend als Docker-Image), nach 1.0
  - **Ziel 1.1.0, Datenbank in zwei Schritten (entschieden 2026-12-04):** 1.1.0 mit **SQLite** (ein Container, Datenvolume; für Einzelnutzer und kleine Teams, gleicher Code, Backups austauschbar). Danach **Postgres als Option** für größere Teams: Migrationen ab aktuellem Schema dialektneutral (z. B. Alembic), GoBD-Trigger in PL/pgSQL, Backup per `pg_dump`, Umzugswerkzeug SQLite → Postgres. Desktop bleibt SQLite. Bestandsaufnahme SQLite-Spezifika (12/2026): ~476 `PRAGMA`, ~900 rohe SQL-Befehle, 9 GoBD-Trigger, 17 `INSERT OR IGNORE/REPLACE`, ~20 Datumsfunktionen, 9 Dateien mit `sqlite3`. **MySQL/MariaDB bewusst nicht:** DDL nicht transaktional (abgebrochene Migration hinterlässt halb umgebaute DB), keine Teilindizes (RechnungsFee nutzt 4), Standard-Collation ohne Unterschied Groß/Klein und Akzente (Suche, eindeutige Nummern), `INSERT IGNORE` verschluckt Fehler.
  - **Vor 1.1.0 nötig:** echte Benutzeranmeldung (heute nur lokales Sitzungstoken), mehrere gleichzeitige Nutzer (Profile, Backup, Tagesabschluss), Ersatz für Tauri-Funktionen im Browser (PDF-Fenster, Dateidialoge, Thunderbird, Updater), Signaturverkettung mit Zeitstempel (s. u.). Tokens und Rechte kommen mit der REST-API (0.9).
  - **Versionierung (entschieden 2026-12-04):** keine eigene Nummer – Docker-Image und Desktop-App tragen dieselbe Version und dieselbe `SCHEMA_VERSION` (Backups austauschbar). Ein Tag baut Desktop-Pakete und Image; Image-Tags `X.Y.Z`, `X.Y`, `latest` (GitHub Container Registry). Docker-Funktionen (Anmeldung, mehrere Nutzer, Zeitstempel) über den Betriebsmodus, nicht über eigene Versionen; Fehler nur im Image → normale Patch-Version. Folgt der Release-Strategie nach 1.0 (stabil aus `1.x`, Beta aus `main`).
  - **Signaturverkettung + RFC-3161-Zeitstempel** (Diskussion #32, brtkcs; Entwurf PR #269): gemeinsam bauen, Verkettung mit `chain_version` von Anfang an, je Tagesabschluss ein Zeitstempel auf den Kettenkopf. Allein bringt die Kette wenig (SHA-256 ohne Schlüssel, neu berechenbar), erst der externe Zeitstempel macht sie belastbar – vor allem, wenn Serverbetreiber und Steuerpflichtiger verschieden sind. Offline-Fallback Pflicht, bestehende Signaturen bleiben unverändert (Startpunkt statt Neuberechnung), Umgang mit `_migrate_signaturen()` und Datenfix-Migrationen vorher klären. brtkcs bietet Review an.
- **Preiskalkulations-Modul** – Kalkulationsblatt pro Artikel/Leistung: Materialkosten, Stundensatz, Gemeinkosten-Aufschlag, Gewinnmarge → kalkulierter Verkaufspreis; Übernahme direkt in Rechnungsposition
- **Offline-Handbuch** – eingebettetes Handbuch direkt in der App (Tauri-Webview oder lokale HTML-Seiten); kein Internetzugang nötig; synchronisiert mit der installierten Version
- **Eigene PDF-Rechnungsvorlagen hochladen** (Issue #383) – setzt einen Umbau der PDF-Erzeugung von imperativem fpdf2-Zeichnen auf eine echte Template-Engine (z. B. HTML/CSS + Jinja + WeasyPrint) voraus; erst danach ist ein Upload-Feature mit Variablenliste sinnvoll möglich. Bis dahin: Wunschvorlagen werden auf Zuruf einzeln in der bestehenden fpdf2-Struktur nachgebaut.

- **Vollständige BWA: Betriebswirtschaftliche Auswertung** – Erweiterung des Cockpits um Vorjahresvergleich als zweite Spalte (aktueller Monat / Quartal / Jahr vs. Vorjahresperiode), Exportfunktion als PDF im klassischen BWA-Format; für Nutzer die monatlich mit Steuerberater oder Bank kommunizieren (Issue #232, erneut gewünscht in #579 für Bank/Vermieter). Gliederung wie die Kurzfristige Erfolgsrechnung: Gesamtleistung → Rohertrag → Kostenarten (Personal, Raum, Versicherungen/Beiträge, Kfz, Werbung/Reisen, AfA, Instandhaltung, sonstige) → Betriebsergebnis → Zinsen → vorläufiges Ergebnis; Spalten Zeitraum + kumuliert, je mit Vorjahr und % der Gesamtleistung; Basis EÜR-Zuordnung (Ist-Prinzip, ohne Bestände). Community-Umfrage November 2026: 15 % der Stimmen.

- **Konfigurierbarer Speicherort für archivierte Original-PDFs** (Issue #390) – Dateiname nach Rechnungsnummer statt interner DB-ID (z. B. `RE-260103_42.pdf`) ist seit v0.6.12 erledigt. Offen bleibt: selbst wählbarer Speicherort statt fest `uploads/rechnungen/` im Profil-Datenordner. Setzt eine Lösung für bereits archivierte Bestandsdateien voraus (alte Pfade bleiben in `rechnung.original_pdf_pfad` referenziert).

- **Zeiterfassungssystem** (Issue #395) – optional aktivierbares Zeiterfassungs-Modul mit eigenem Dashboard: Start/Stopp-Zeiterfassung, Zuordnung zu Kunde (idealerweise Projekt), Notizen/Tätigkeitsbeschreibung pro Eintrag; am Periodenende unberechnete Zeiten pro Kunde auswerten und direkt in eine Rechnung mit Stunden-/Projekt-Aufschlüsselung überführen. Größerer Scope (eigenes Datenmodell für Zeiteinträge/Projekte, neue Seite, Rechnungs-Workflow-Integration), kein fester Zeitplan.

- **Kostenstellen** (Issue #723, Szenario Ferienhaus mit zwei Wohnungen schon in #678) – abschaltbare
  Funktion: Buchungen einem Bereich, Objekt oder Projekt zuordnen, ohne Kontierung, USt oder EÜR zu
  verändern. Kein fester Zeitplan. Stufen:
  1. Kostenstellen anlegen (Name, eindeutiges Kürzel, Beschreibung) und deaktivieren; höchstens eine je
     Rechnung und Buchung; Zahlung, Storno und Gutschrift übernehmen sie; Journalfilter, Auswertung
     Einnahmen/Ausgaben/Saldo mit Zeile „Ohne Kostenstelle“, CSV, DATEV-Feld KOST1 (Spalte steht schon
     im Export, Feldlänge beim Kürzel beachten)
  2. Zuerst die Zuordnung je Rechnungsposition, danach Vorgabe je Artikel, Kunde oder Lieferant und
     nachträgliche Zuordnung mehrerer Buchungen
  3. Aufteilung auf mehrere Kostenstellen nach Betrag oder Prozent (muss zur Aufteilung auf zwei
     Kategorien aus #617 passen)

  Vor Stufe 1 zu klären: Versiegelte Buchungen sind unveränderlich, die Zuordnung gehört daher
  voraussichtlich in eine eigene Tabelle mit Protokoll statt in die Buchung. Die Liste sollte auch als
  Projektliste der Zeiterfassung (#395) taugen. Entschieden (31.12.2026): Mehrere Objekte auf einer
  Rechnung sind laut st3phan76 selten, die Zuordnung je Position bleibt daher in Stufe 2. Die Tabelle
  erlaubt aber von Anfang an mehrere Kostenstellen mit Betrag je Buchung, damit Stufe 2 und 3 ohne
  Umbau dazukommen. Nicht geplant: Hierarchien, Budgets, KOST2.

- **Sammelposten / Sammelabschreibung (§6 Abs. 2a EStG)** – Wahlrecht für bewegliche Wirtschaftsgüter zwischen 250 € und 1.000 € netto: Pool pro Wirtschaftsjahr, pauschale Auflösung über 5 Jahre à 20 % (Anlage EÜR Zeile 37, Hilfsblatt Zeilen 63–81). Braucht eigene mehrjährige Pool-Verwaltung (ähnlich Anlagenverzeichnis, aber pro Jahrgang statt pro Einzelgut) – deutlich aufwändiger als die übrige EÜR/AVEÜR-Logik. Zurückgestellt bis explizit nachgefragt (Issue #265, Diskussion 2026-07).


- **Bestellwesen (Einkauf)** – Spiegelbild zu Angebot/Auftrag auf der Lieferantenseite, als
  Schalter unter Funktionen: Bestellung an Lieferanten als eigener Dokumenttyp (Nummernkreis z. B.
  `BE-YY####`, PDF, Mailversand), Status offen → teilweise geliefert → geliefert; **Wareneingang**
  erhöht den Lagerbestand (bisher wird er nur beim Verkauf fortgeschrieben, Lagerführung #173);
  Eingangsrechnung aus der Bestellung vorbefüllen inkl. Abgleich Bestellung ↔ Rechnung;
  Bestellvorschlag aus Mindestbestand (Dashboard-Lagerwarnung → direkt Bestellung).
  Offen: nur Händler mit Lager oder auch Materialbestellungen von Dienstleistern für Aufträge?

- **Seriennummernverwaltung** – baut auf dem Bestellwesen (Wareneingang) und der Lagerführung auf:
  Artikel „seriennummernpflichtig“; Erfassen beim Wareneingang oder manuell, Bestand = freie
  Seriennummern; beim Verkauf je Position so viele Seriennummern wie Menge zuordnen, auf PDF und
  optional in der E-Rechnung (ZUGFeRD-Produktinstanz); Rückverfolgung per Suche (Einkauf, an
  welchen Kunden, mit welcher Rechnung – Gewährleistung, Garantie, Rückruf); Storno/Gutschrift
  gibt die Seriennummer wieder frei; passt zu §25a (Gebrauchtwarenhandel).
  Offen: nur Rückverfolgung oder auch Garantiefristen mit Ablauf und Erinnerung?

