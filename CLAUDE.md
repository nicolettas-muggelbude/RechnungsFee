# RechnungsFee – Claude-Projektinstruktionen

## Projekt
Open-Source-Buchhaltungssoftware für Freiberufler & Kleinunternehmer (§19 UStG).
**Stack:** FastAPI + SQLAlchemy 2.0 + SQLite (WAL) | React 19 + Vite + TypeScript + Tailwind v4 | Tauri 2

## Wichtige Konventionen
- UI-Texte immer **Du-Ansprache** (nicht Sie)
- Geldbeträge als `NUMERIC(12,2)` – keine floats
- Commits auf Deutsch, **ohne** `Co-Authored-By`-Zeile und ohne „Generated with Claude Code“ (seit 2026-11-09)
- **Nie `git push`** ohne explizite Nachfrage
- Skripte mit neuer Version: Änderungen nicht einzeln nachfragen

## PDF-Endpunkte – Content-Disposition IMMER `inline`

**Alle** Backend-Endpunkte die PDFs zurückgeben und per `openUrl()` im Frontend aufgerufen werden, müssen `inline` als Content-Disposition verwenden:

```python
# RICHTIG – PDF wird im WebviewWindow angezeigt
headers={"Content-Disposition": f'inline; filename="{dateiname}"'}

# FALSCH – WebviewWindow öffnet schwarzes Fenster (versucht zu downloaden)
headers={"Content-Disposition": f'attachment; filename="{dateiname}"'}
```

`attachment` ist nur korrekt für: CSV, ZIP, JSON, Backup-Dateien – alles was explizit als Datei-Download gedacht ist (nicht angezeigt werden soll).

## Issue-Management

### Automatisches Schließen bei ausbleibender Antwort

Label **`awaiting-response`** auf ein Issue setzen → schließt sich automatisch nach **14 Tagen** ohne Reaktion (täglicher Cron-Job, `.github/workflows/stale.yml`).

**Ablauf:**
1. Issue kommentieren und auf Antwort warten
2. Label `awaiting-response` setzen (GitHub-Seitenleiste)
3. Antwortet jemand → Label entfernen, sonst schließt es sich automatisch

---

## Tastaturkürzel

| Kürzel | Aktion | Implementierung |
|--------|--------|-----------------|
| Strg + F | Suchfeld fokussieren (wenn Seite eine Suche hat) | `AppLayout.tsx` keydown-Handler → `[data-search-input]` fokussieren |
| Strg + Shift + E | Direkt zu Eingangsrechnungen | `AppLayout.tsx` keydown-Handler → `/rechnungen?typ=eingang`; `RechnungenPage` liest `?typ=`-Parameter |
| + | Journal: „Neue Buchung"-Fenster öffnen | `JournalPage.tsx` keydown-Handler → `setShowBuchung(true)`; nur wenn kein Eingabefeld fokussiert und kein anderer Dialog offen ist |
| Strg + B / Strg + I / Strg + K | Fett / Kursiv / Link (Link nur Mail-Signatur) in Einleitungs-/Schlusstext und Signatur | `components/MarkdownTextfeld.tsx` keydown am Textfeld → Markdown-Zeichen um die Auswahl setzen/entfernen (Issue #583) |
| E / A (im Fenster „Neue Buchung") | Art zwischen Einnahme/Ausgabe wechseln | `BuchungForm.tsx` keydown-Handler → `setValue`/`setValueS('art', ...)` je nach Split-Modus; nur wenn kein Eingabefeld fokussiert und keine Modifier-Taste gedrückt ist |

---

## Dev-Start (lokal)

Zwei Terminals:
```bash
# Terminal 1 – Backend
cd src/backend && .venv/bin/uvicorn main:app --port 8002

# Terminal 2 – Tauri-Desktop-App (startet Vite automatisch via beforeDevCommand)
npm run tauri:dev

# Alternativ: nur Browser ohne nativen Wrapper
cd src/frontend && npm run dev   # dann http://localhost:5173
```

**Mit Sitzungstoken (wie im Release, Security-Audit F4 Teil 2):** `scripts/dev-start.sh` bzw. `scripts/dev-start.fish` erzeugen ein Token, starten Backend und Frontend mit demselben `RECHNUNGSFEE_TOKEN` und beenden das Backend bei Strg+C mit. Optionen: ohne = Browser (Vite), `--tauri` = Desktop-Fenster, `--backend` = nur Backend (gibt das Token für curl-Tests aus). Ohne gesetztes `RECHNUNGSFEE_TOKEN` läuft das Dev-Backend weiterhin ohne Token-Prüfung; der gebündelte Sidecar startet ohne Token nicht.

**Bekannte Begleiterscheinungen im Dev-Modus (Stand 2026-10-17):**
- `tauri:dev` startet zusätzlich den Sidecar aus `src-tauri/binaries/` (lokaler PyInstaller-Build vom 2026-08-04). Der ist veraltet und bricht mit `ModuleNotFoundError: No module named '…__mypyc'` (charset_normalizer) ab – **harmlos**, das Frontend nutzt im Dev-Modus ohnehin den Vite-Proxy auf `localhost:8002` (`client.ts::getBaseUrl`). Release-Builds sind nicht betroffen (CI baut den Sidecar frisch; v0.7.2-AppImage geprüft). Bei Bedarf neu bauen: `scripts/build-sidecar.sh`.
- App erscheint in der Windows-Taskleiste, aber kein Fenster sichtbar → WSLg-Anzeigeproblem (nicht die App): Taskleiste Umschalt+Rechtsklick → „Maximieren“, sonst App + Backend beenden und `wsl --shutdown` in PowerShell.

## Ports & Pfade
- Backend: Port **8002**
- Frontend Dev: Port **5173** (Vite) – `cd src/frontend && npm run dev`
- DB: `~/.local/share/RechnungsFee/profile/<Name>/rechnungsfee.db`
- Uploads: `~/.local/share/RechnungsFee/profile/<Name>/uploads/`
- Backups: `~/.local/share/RechnungsFee/profile/<Name>/backups/`

### Profilmanager (`src/backend/database/connection.py`)

Seit v0.6.0 zeigt `APP_DATA_DIR` nicht mehr direkt auf den Basisordner, sondern eine Ebene tiefer auf das jeweils **aktive Profil** (`BASE_DIR/profile/<Name>/`, Zeiger in `BASE_DIR/profile.json`). Ein Profilwechsel erfordert zwingend einen Prozess-Neustart – siehe [Wiki: Profile](https://github.com/nicolettas-muggelbude/RechnungsFee/wiki/Profile).

**Passwort je Profil / Startauswahl (Issue #593):** `utils/profil_zugang.py` – scrypt-Hash in `profile/<Name>/zugang.json` (Zugangssperre, keine Verschlüsselung; vergessen → Datei löschen). Gesperrt antwortet `SicherheitMiddleware` mit 423, offen bleiben nur `GET /api/profile/start`, `POST /api/profile/<name>/anmelden`, Backup beim Schließen, Shutdown. Schalter `auswahl_beim_start` liegt in `profile.json` (Zeiger-Schreibzugriffe nur über `_schreibe_zeiger()`, das weitere Schlüssel erhält). Wechsel mit geprüftem Passwort legt `.freigabe.json` (120 s) ins Zielprofil, der neue Prozess verbraucht sie beim Start. Tests: `conftest.py` setzt den Zustand auf entsperrt.

**Wichtig für neuen Code:** Immer `APP_DATA_DIR` aus `database.connection` importieren, nie einen eigenen Datenpfad hartkodieren (z. B. `Path.home() / ".local/share/RechnungsFee"`) – so ein eigenständiger Pfad umgeht sowohl die Profiltrennung als auch die Windows/macOS-Pfadlogik. Genau dieser Fehler steckte bis v0.6.0 in `api/unternehmen.py` (Logo-Upload) und führte nach der Profilmanager-Migration zu 404 beim Logo-Abruf, weil die Datei woanders lag als der eigene hartkodierte Pfad annahm.

## DB-Schema-Versionierung (`src/backend/main.py`)

`SCHEMA_VERSION = 220` – zentrale Konstante (wird in `main.py` gepflegt).

### Ablauf beim App-Start
```
create_all → _run_migrations() → _migrate_kategorien() → _migrate_signaturen() → _setup_gobd_triggers() → seeds
```

### `_run_migrations()` – Muster
```python
def _run_migrations():
    version = PRAGMA user_version
    if version >= SCHEMA_VERSION:
        return                  # Fast-Path, kein PRAGMA-Overhead

    _backup_datenbank()         # WAL-sicheres Backup vor jeder Migration

    if version < 1:
        # Pro Tabelle 1× PRAGMA table_info, dann Spalten in Loop prüfen
        # Am Ende: PRAGMA user_version = 1 + commit
    if version < 2:
        # PRAGMA user_version = 2 + commit
    # ...
    if version < N:
        # PRAGMA user_version = N + commit
```

### Neue Migration hinzufügen
1. `if version < N:` Block in `_run_migrations()` ergänzen
2. `SCHEMA_VERSION = N` erhöhen
3. Pro Tabelle nur **1×** `PRAGMA table_info` – alle neuen Spalten in einem Loop

### Stammdaten (unternehmen) erweitern – Pflicht-Checkliste

Jedes neue Feld in `unternehmen` muss an **5 Stellen** gleichzeitig ergänzt werden:

| Was | Wo |
|-----|----|
| SQLAlchemy-Feld | `src/backend/database/models.py` → `Unternehmen` |
| Pydantic-Schema | `src/backend/api/schemas.py` → `UnternehmenBase` |
| Migration | `src/backend/main.py` → `if version < N:` + `SCHEMA_VERSION` erhöhen |
| TypeScript-Typ | `src/frontend/src/api/client.ts` → `Unternehmen`-Interface |
| Formular | `src/frontend/src/pages/stammdaten/UnternehmenPage.tsx` |

**Passwörter/Geheimnisse sind die Ausnahme (seit v0.7.12, Audit F6):** nie als normales Feld in `UnternehmenBase`/`client.ts`. Sie liegen im OS-Schlüsselbund (`utils/geheimnisse.py`, Spalte nur Marker `keyring:v1`), werden über `GeheimnisEingabe` nur geschrieben und als `<feld>_gesetzt` gemeldet; Lesen nur serverseitig direkt vor der Verwendung. Details: `docs/sicherheit-passwoerter.md`.

**Fehlt `schemas.py`:** Feld wird vom API-Endpoint ignoriert (silent discard) → kann nicht gespeichert werden.  
**Fehlt `client.ts`:** TypeScript-Fehler oder Feld unsichtbar im Frontend-State.

### Kategorien ändern oder hinzufügen – Pflicht-Checkliste

Jede Änderung an Kategorien muss an **drei Stellen** gleichzeitig erfolgen:

| Was | Wo | Wirkung |
|-----|----|---------|
| Neue Kategorie anlegen | `seed.py` → `STANDARD_KATEGORIEN` | Neuinstallation |
| Neue Kategorie anlegen | `main.py` → `_migrate_kategorien()` → `neue`-Liste | Bestehende DBs |
| Wert korrigieren (z. B. `euer_zeile`) | `seed.py` → `STANDARD_KATEGORIEN` | Neuinstallation |
| Wert korrigieren | `main.py` → neuer `if version < N:` Block in `_run_migrations()` | Bestehende DBs |

**Wichtig:** Die `neue`-Liste in `_migrate_kategorien()` wird bei **jedem Start** geprüft (nicht versioniert) – sie repariert bestehende DBs ohne Migration. `_migrate_signaturen()` läuft danach und kann dort angelegte Kategorien bereits nutzen (Datenfix kategorie_id=NULL).

**Faustregel:** Immer fragen – „Wirkt das auch bei einer leeren Datenbank?" und „Wirkt das auch bei einer DB die seit v0.1.0 lebt?"

### Versionsverlauf (Kurzfassung – Details in main.py)
| Version | Inhalt |
|---------|--------|
| 0→1 | kassenbuch (kunde_id, rechnung_id, externe_belegnr, signatur), rechnungen (bezahlt_betrag, zahlungsstatus, leistungsdatum, ist_entwurf, storniert, ausgegeben), tagesabschluesse (zaehlung_json, signatur), unternehmen (handelsregister_nr/gericht, logo_pfad, mail_*), kategorien.ust_satz_standard, ist_entwurf-Korrektur |
| 1→2 | Formalisierung – bestehende DBs auf Versioning-System heben |
| 2→3 | unternehmen (berufsbezeichnung VARCHAR(100), kammer_mitgliedschaft VARCHAR(200)) |
| 4 | artikel-Tabelle + Seed ART-#### Nummernkreis |
| 5 | UPDATE artikel SET typ='artikel' WHERE typ='eigenleistung' |
| 6 | unternehmen.zahlungshinweis_aktiv |
| 7 | ust_saetze-Tabelle (0%, 7%, 19%) |
| 8 | unternehmen.pdf_vorlage |
| 9 | rechnungen.externe_belegnr |
| 10 | rechnungspositionen.kategorie_id |
| 11 | unternehmen.unterschrift_bild |
| 12 | unternehmen.unterschrift_auf_rechnung |
| 13 | unternehmen.standard_zahlungsziel |
| 14 | unternehmen.qr_zahlung_aktiv |
| 15 | kunden.zugferd_aktiv |
| 16 | kunden.z_hd, lieferanten.z_hd |
| 17 | kassenbuch → journal (Tabellenumbenennung + Trigger-Rename auf protect_journal_*) |
| 18 | nummernkreise: typ='kassenbuch' → 'journal', bezeichnung='Journal' |
| 19 | Unique-Indizes uix_kunden_kundennummer + uix_lieferanten_lieferantennummer (WHERE NOT NULL) |
| 20 | unternehmen (geburtsdatum DATE, bg_nummer VARCHAR(50), jobcenter_name VARCHAR(200)) – Pflichtfelder für Anlage EKS bei Transferleistungen |
| 21 | eks_einstellungen-Tabelle (Singleton id=1): persistente Formularfelder Abschnitt D / F 23–41 / Seite 9 52–58 |
| 22 | konten-Tabelle neu aufgebaut: bank → anbieter, neue Felder kontoart + kennung, IBAN nullable, Partial Unique Index |
| 23 | belege-Tabelle (id, dateiname, original_name, mime_type, dateigroesse, sha256, hochgeladen_am); beleg_id FK in rechnungen + journal |
| 24 | kategorien.aktiv BOOLEAN DEFAULT 1 – Kategorien ein-/ausblenden in Buchungsformularen |
| 25 | Kontonummern SKR03/SKR04 auf DATEV-Kontenrahmen 2026 korrigiert (39 Korrekturen) |
| 26 | EÜR-Zeilennummern auf Anlage EÜR 2025 korrigiert (44 Korrekturen) |
| 27 | kategorien: konto_skr03/04_default + user_modified_skr03/04; journal: konto_skr03/04-Snapshot |
| 28 | journal: konto_ust_skr03/04-Snapshot (USt-Gegenkonto 1776/1771/1575/1570 etc.) |
| 29 | konten: stray `bank`-Spalte bereinigt (Migration 22 ließ sie in manchen DBs zurück, Issue #102) |
| 30 | rechnungen: `leistungsdatum` → `leistung_von` (RENAME COLUMN) + `leistung_bis DATE` neu (Issue #107 Leistungszeitraum) |
| 31 | Skonto: unternehmen (standard_skonto_prozent/tage), kunden (skonto_prozent/tage), rechnungen (skonto_prozent/tage) (Issue #73) |
| 32 | artikel: `kategorie` TEXT → `gruppe` TEXT (RENAME COLUMN) – klarere Bezeichnung als Warengruppe/Servicegruppe |
| 33 | artikel_gruppen-Tabelle (id, typ, name, aktiv); artikel.gruppe TEXT → artikel.gruppe_id FK; bestehende Text-Werte automatisch migriert |
| 34 | rechnungen.storno_grund VARCHAR(500) – Pflichtbegründung beim Storno |
| 35 | kategorien.beschreibung TEXT – ~65 vorbefüllte Verwendungsbeispiele; inline editierbar; Hinweis im Buchungsformular |
| 36 | fehlende Beschreibungen für Kategorien mit abweichendem Namen nachrüsten (z. B. „Betriebseinnahmen", „Fahrtkosten (km-Pauschale)") |
| 37 | rechnungen.dokument_typ VARCHAR(20) DEFAULT 'Rechnung'; rechnungen.gutschrift_zu_rechnung_id FK (Gutschrift-Feature) |
| 38 | artikel.differenzbesteuerung BOOLEAN DEFAULT 0; rechnungspositionen.differenzbesteuerung BOOLEAN DEFAULT 0 (§25a UStG) |
| 39 | kategorien: „Bewirtungskosten (nicht abzugsfähig)" eks_kategorie B14_5 → NULL (kein anerkannter Aufwand beim Jobcenter) |
| 40 | journal.vorsteuer_betrag NUMERIC(12,2) DEFAULT 0 – tatsächlich abziehbarer Vorsteuer-Anteil (berücksichtigt vorsteuer_prozent der Kategorie, z.B. 70% Bewirtungskosten); Storno-Einträge erhalten negativen Wert |
| 41 | kategorien: Privatentnahme euer_zeile → 106, Privateinlage → 107 (Anlage EÜR 2025 Hinweiszeilen); neue Kategorie „KFZ (Kauf)" SKR03 0320/SKR04 0540 (Anlage AVEÜR) |
| 42 | kategorien: „EDV / Software (Sofortabschreibung)" Aufwand→Anlage (SKR03 0650/SKR04 0490), eks_kategorie B10→B8, euer_zeile NULL; BMF 2021 ist Nutzungsdauer-Wahlrecht (§7 Abs. 1 EStG), KEIN GWG |
| 43 | journal.km_anzahl NUMERIC(10,1) – km-Anzahl für Fahrtkosten Privat-PKW; EÜR: km×0,30 in brutto_betrag, EKS B6_5: km×0,10; EKS_FELDER_META 5. Element negativ; B6_4_priv (Abzug privat gefahrene km Betriebs-KFZ) neu |
| 44 | EDV / Software (Sofortabschreibung): SKR03 0650→0490 (Sonstige BGA), SKR04 0490→0650 (Büroeinrichtung) – SKR03 0650 war Verbindlichkeitenkonto (Issue #111) |
| 45 | belege.beleg_pdfa_pfad VARCHAR(500) – rel. Pfad zur PDF/A-3-Version (GoBD-Langzeitarchivierung, Stufe 5) |
| 46 | unternehmen: w_idnr VARCHAR(20) (Wirtschafts-IdNr., seit Nov 2024 vom BZSt zugeteilt), voranmeldungsrhythmus VARCHAR(12) DEFAULT 'quartal' (monat|quartal – für UStVA) |
| 47 | journal.ist_ig_erwerb BOOLEAN DEFAULT 0 – innergemeinschaftlicher Erwerb §1a UStG; USt → KZ 89/93, Vorsteuer → KZ 61 (nicht KZ 66) |
| 48 | journal.ust_sonderfall VARCHAR(20) – ig_erwerb|13b_abs1|13b_abs2|NULL; ersetzt ist_ig_erwerb als primäres Feld; USt additiv (Rechnungsbetrag=Netto); Vorsteuer auto; neue Kategorien EU-DL §13b + Bauleistungen §13b |
| 49 | rechnungspositionen.ek_netto_25a NUMERIC(12,2) – EK-Preis zum Buchungszeitpunkt (§25a); journal.marge_25a_brutto NUMERIC(12,2) – Brutto-Marge (VK_brutto − EK_netto × Menge) für UStVA KZ 81/83; USt-Berechnung auf Marge statt vollem Brutto |
| 50 | rechnungspositionen.ust_satz_25a NUMERIC(5,2) – nominaler USt-Satz (19/7) für §25a-Positionen; pos.ust_satz ist 0 (kein Ausweis auf Rechnung), ust_satz_25a enthält den echten Satz für die Margensteuerberechnung bei Zahlung |
| 51 | kunden_lieferadressen-Tabelle: separate Lieferadressen pro Kunde (bezeichnung, z_hd, Anschrift, land, ist_standard); Voraussetzung für Lieferschein-Feature |
| 52 | unternehmen.lieferschein_aktiv BOOLEAN; rechnungen.lieferschein_zu_rechnung_id FK; Nummernkreis-Seed LS-YY####; dokument_typ = "Lieferschein" (PDF ohne Preise, direkt→Rechnung, Sammelrechnung) |
| 53 | rechnungen.lieferadresse_id FK → kunden_lieferadressen – Lieferadresse auf Lieferschein |
| 54 | dokumentenpakete + dokumentenpaket_belege-Tabellen |
| 55 | unternehmen.angebote_aktiv; rechnungen.angebot_status, gueltig_bis, dokumentenpaket_id, rechnung_zu_angebot_id; Nummernkreis ANG-JJNNNN |
| 56 | rechnungen.lieferschein_zu_angebot_id – Rückverlinkung: Angebot weiß welcher Lieferschein aus ihm erstellt wurde |
| 57 | unternehmen.leistungsbescheid_monat VARCHAR(7) – Beginn des 6-Monats-Abrechnungszeitraums (YYYY-MM); Zufluss-Monitor Toggle Monat/Leistungszeitraum |
| 58 | EÜR-Zeilennummern Anlage EÜR 2025 (Issue #132): 15→17 (Vereinnahmte USt), 16→18 (FA-erstattete USt), 48→60 (Reparatur/Bauleistungen → Sonstige BA); Gewährte Skonti 15→12; hardcoded 15→17 + 48→57 in euer.py |
| 59 | unternehmen.proforma_aktiv; rechnungen.proforma_zu_angebot_id + rechnung_zu_proforma_id; Nummernkreis PRF-JJNNNN; Proforma-Dokument-Typ (eigene Seite, aus Angebot erstellbar, → Rechnung konvertierbar) |
| 60 | unternehmen.auftraege_aktiv; rechnungen.auftrag_status + auftrag_zu_angebot_id + rechnung/lieferschein/proforma_zu_auftrag_id; Nummernkreis AU-JJNNNN; Auftrag-Dokument-Typ (aus Angebot oder standalone, → Rechnung/LS/Proforma) |
| 61 | Datenfix: Auftrag-Status in_bearbeitung → abgeschlossen wenn verknüpfte Rechnung bezahlt (Pfad 1: direkt; Pfad 2: via Proforma) |
| 62 | Datenfix: Auftrag-Status Pfad 3 nachkorrigiert: Auftrag → Lieferschein → Rechnung bezahlt |
| 63 | Datenfix: verwaiste Auftrag-FKs bereinigen (gelöschte Proforma/Rechnung/LS); auftrag_status → offen wenn keine Dokumente mehr verlinkt |
| 64 | Datenfix: verwaiste auftrag_zu_angebot_id auf Angeboten bereinigen (gelöschter Auftrag) |
| 65 | Neuer Auftrag-Status `rechnung_gestellt`: Rechnung gestellt, Zahlung offen (zwischen in_bearbeitung und abgeschlossen) |
| 66 | unternehmen: smtp_aktiv, smtp_host, smtp_port, smtp_ssl, smtp_user, smtp_passwort, smtp_von_adresse + mail_betreff/text_angebot/proforma/auftrag (13 Spalten); neues mail.py-Backend; MailDialog-Frontend |
| 67 | Datenfix Issue #132: kategorien „Betriebseinnahmen (7%)" euer_zeile=12 (fehlte in Migration 26 → 7%-Umsätze unsichtbar in EÜR) |
| 68 | unternehmen.wiederkehrend_aktiv BOOLEAN; neue Tabelle rechnungsvorlagen (Vorlage mit Intervall, Positionen als JSON, Preisabgleich via artikel_id) |
| 69 | Datenfix Issue #132: Kategorie „Betriebseinnahmen (19%)" → „Betriebseinnahmen" umbenennen (ältere Installs); euer_zeile=12 für alle Betriebseinnahmen-Varianten sichern; _migrate_kategorien() und _migrate_signaturen() robuster gemacht |
| 70 | rechnungsvorlagen: auftrag_id FK → rechnungen (Auftrag verknüpfen, Status „laufend"); beleg_id FK → belege (Vertragsdokument); neue Auftrag-Status-Logik: laufend ↔ in_bearbeitung je nach aktiven Vorlagen |
| 71 | rechnungen.vorlage_id FK → rechnungsvorlagen (ON DELETE SET NULL) – verknüpft jede generierte Rechnung mit ihrer Vorlage; Grundlage für Rechnungsliste im Detail-Panel |
| 72 | rechnungsvorlagen.beendet BOOLEAN DEFAULT 0 – 3-Zustands-Lifecycle: aktiv (laufend) / pausiert (aktiv=false) / beendet (aktiv=false, beendet=true → Auftrag abgeschlossen, Datensatz bleibt erhalten) |
| 73 | Datenfix Issue #132: kategorien „Gewährte Skonti" + „Erhaltene Skonti" → euer_zeile=NULL (Zuflussprinzip: Zahlung enthält bereits korrekten Betrag, Skonto-Eintrag darf EÜR nicht zusätzlich mindern) |
| 74 | buchungsvorlagen-Tabelle (Wiederkehrende Buchungen für Fixkosten/Eingangsrechnungen): Modus direkt (Journal) oder beleg (Eingangsrechnung vorausfüllen); journal + rechnungen bekommen buchungsvorlage_id FK; unternehmen.buchungsvorlagen_aktiv |
| 75 | Datenfix Issue #132: kategorien „Betriebseinnahmen (19%)" + „Betriebseinnahmen (7%)" → euer_zeile=12 (ältere DBs wo Umbenennung in Migration 69 nicht griff → Rechnungseinnahmen fehlten in EÜR trotz korrekter UStVA) |
| 76 | unternehmen: backup_extern_pfad_1/2, backup_extern_passwort – externes AES-256-GCM-verschlüsseltes Backup auf NAS/USB |
| 77 | buchungsvorlagen.art TEXT DEFAULT 'Ausgabe' – Buchungsvorlagen können jetzt als Einnahme (z. B. Eigenverbrauch) oder Ausgabe angelegt werden; buche_vorlage() verwendet art-korrekte USt-Konten |
| 78 | anlageverzeichnis-Tabelle (id, bezeichnung, typ kfz/edv/sonstig, kaufdatum, kaufpreis_netto, nutzungsdauer_jahre, afa_methode linear, kennzeichen, privat_anteil_prozent, verkauft_am, notizen, aktiv) – Anlage AVEÜR Abschreibungsplan |
| 79 | unternehmen: datev_beraternummer, datev_mandantennummer, datev_konto_bar/bank/karte/paypal – DATEV EXTF Buchungsstapel-Konfiguration |
| 80 | rechnungspositionen.rabatt_prozent NUMERIC(5,2) + rechnungen.rabatt_prozent NUMERIC(5,2) – Positionsrabatt und Rechnungsrabatt (beide als %); PDF-Vorlage 0+1 zeigen Rabatt-Spalte und Zwischensumme |
| 81 | unternehmen.einleitungstext TEXT + rechnungen.einleitungstext TEXT – Freitext vor Positionstabelle im PDF; global oder pro Rechnung; Markdown **fett** *kursiv* |
| 82 | GWG-Kontonummern korrigiert: SKR03 4855→0480, SKR04 6845→0670 (DATEV Kontenrahmen, Issue #165) |
| 83 | rechnungen.original_pdf_pfad VARCHAR(500) – gespeichertes Original-PDF; Kopien laden das Original + KOPIE-Wasserzeichen |
| 84 | rechnungen.ausgegeben_am DATETIME – Zeitstempel erstes Drucken/Mailen; im Detail-Panel als „Original versandt" sichtbar |
| 85 | rechnungen.rabatt_betrag NUMERIC(12,2) – Festbetrag-Rabatt (€) als Alternative zu rabatt_prozent (%); Toggle im Formular; „Abzug" statt „Rabatt X %" im PDF |
| 86 | Lagerführung-Light (Issue #173): unternehmen.lagerführung_aktiv; artikel: lager_aktiv, bestand_aktuell NUMERIC(10,3), mindestbestand NUMERIC(10,3), minusbestand_erlaubt; Bestandsbuchung bei Finalisierung/Storno/_lager_buchen(); Dashboard-Lagerwarnung-Widget; Bestandswarnung im Rechnungsformular |
| 87 | Datenfix: artikel.minusbestand_erlaubt DEFAULT 0 (war fälschlich 1) |
| 88 | unternehmen: backup_smb_benutzer TEXT + backup_smb_passwort TEXT – SMB-Zugangsdaten für smb://-Backup-Pfade (smbprotocol, kein System-Mount nötig) |
| 89 | rechnungen.storno_datum DATE – Datum des Storno-Vorgangs; Stornorechnung-PDF zeigt Titel „Stornorechnung", Stornodatum, Originaldatum, negative Beträge, keinen Zahlungsblock (Issue #178) |
| 90 | rechnungen.storno_rechnungsnummer VARCHAR(50) – eigene Nummer aus Nummernkreis STORNO-JJNNNN; Nummernkreis-Seed stornorechnung; PDF-Titel und Kopfzeile zeigen Stornorechnung-Nr. statt Original-Nr. |
| 91 | Nummernkreis gutschrift (GS-YY####) – Gutschriften hatten bisher keinen eigenen Nummernkreis-Eintrag; create_gutschrift() nutzt jetzt gutschrift statt rechnung_ausgang |
| 92 | rechnungen.absender_snapshot TEXT – JSON-Snapshot der Unternehmensdaten beim Finalisieren; PDF-Generierung nutzt Snapshot statt aktuelle Stammdaten (GoBD: finalisierte Dokumente unveränderlich) |
| 93 | Backfill absender_snapshot für alle bestehenden finalisierten Dokumente ohne Snapshot (aktueller Stand der Stammdaten wird eingefroren) |
| 94 | unternehmen.bezeichnung_des_gewerbes VARCHAR(200) – eigenes Feld für Anlage G Z.4 „genaue Bezeichnung des Gewerbes" (z.B. Tischlerei); bisher fälschlich berufsbezeichnung verwendet |
| 95 | EÜR-Zeilenzuordnung korrigiert (Issue #185, Anlage EÜR 2025 BMF): Zeile 12=Kleinunternehmer §19, Zeile 15=umsatzsteuerpflichtige BE (7%+19% gemeinsam), Zeile 16=steuerfreie BE §4; Betriebseinnahmen (19%+7%) → Zeile 15, Betriebseinnahmen (0%) → Zeile 12 |
| 96 | Gewerbesteuer SKR03-Kontonummer korrigiert: 7600 → 4320 (Im SKR03 gibt es kein Konto 7600; Issue #186); SKR04 7610 war bereits korrekt (SKR04 7600 = Körperschaftsteuer) |
| 97 | Spenden (betrieblich) SKR-Konten korrigiert: SKR03 4730 (Ausgangsfrachten!) → 1840, SKR04 6580 (Mautgebühren!) → 2250 (je „Zuwendungen, Spenden" Einzelunternehmen; Issue #186) |
| 98 | Einmalkunden-Adressfelder: rechnungen + partner_strasse/hausnummer/plz/ort/land (nullable); Adressblock im PDF; alle Dokumentpropagierungen (Storno, Gutschrift, LS, Auftrag etc.) tragen Felder durch (Issue #188) |
| 99 | kunden_belege-Tabelle: Dokumente im Kundenstamm (Verträge, Bescheinigungen, Zertifikate) – Upload, Inline-Vorschau, Umbenennen, Löschen |
| 100 | kunden_belege.loeschdatum DATE – DSGVO-Löschdatum pro Dokument mit Fristwarnung (rot = überfällig, gelb = ≤ 30 Tage) |
| 101 | kategorien: SKR-Konten Erlöse korrigiert (Issue #195): USt-Erstattung FA 1779→1790/3841, VoSt-Erstattung FA 1570→1790/3841, Zuwendungen von Dritten 8910/4910→2747/4982; EÜR-Zeilen ergänzt: FA-Erstattungen →18, Eigenverbrauch →21; Eigenverbrauch (7%) SKR03 8911→8915, SKR04 4641→4610 |
| 102 | unternehmen: bundesland VARCHAR(2), dauerfristverlaengerung_ust BOOLEAN DEFAULT 0, est_vorauszahlungen_aktiv BOOLEAN DEFAULT 0, gewst_vorauszahlungen_aktiv BOOLEAN DEFAULT 0 – Steuer-Fristenliste (Issue #198) |
| 103 | unternehmen.guv_aktiv BOOLEAN DEFAULT 0 – GuV / §141 AO Buchführungspflicht-Schwellenwert (800.000 € Umsatz oder 80.000 € Gewinn); Dashboard-Warnung ab 80 %; auto-Aktivierung bei Überschreitung für taetigkeitsart gewerbe/gemischt |
| 104 | bank_transaktionen.dedupe_hash TEXT + UNIQUE INDEX uix_bank_tx_hash (konto_id, dedupe_hash) WHERE NOT NULL – Duplikat-Erkennung beim Bank-CSV-Import (SHA-256 aus Datum + Betrag + Partner-IBAN + Verwendungszweck) |
| 105 | unternehmen.bank_import_aktiv BOOLEAN DEFAULT 0 – Bank CSV-Import aktivieren (Nav-Eintrag sichtbar) |
| 106 | bank_transaktionen.journal_id INTEGER REFERENCES journal(id) ON DELETE SET NULL – Halbautomatik: verknüpft Transaktion mit erzeugtem Journaleintrag; „Gebucht"-Badge im Frontend |
| 107 | rechnungen.ueberzahlung_anerkannt BOOLEAN DEFAULT 0 – Überzahlungsprotokoll: „Kein Handlungsbedarf" entfernt Rechnung aus Dashboard-Widget |
| 108 | forderungen-Tabelle – Offene Verrechnungsposten (Fundament Forderungsmanagement): typ/status/betrag/partner_typ/partner_id/rechnung_id/journal_id/ausgleich_journal_id; Eingangsrechnung-Überzahlung → Split-Buchung + Lieferantenguthaben; Dashboard-Widget + Ausbuchen (Forderungsausfall) |
| 109 | unternehmen.bank_import_manuell BOOLEAN DEFAULT 0 – persistenter Halbautomatik/Manuell-Modus; Score-3-Einzeltreffer wird bei Halbautomatik direkt gebucht; Manuell-Toggle in Einstellungen + per-Session-Override im Import |
| 110 | konten.datev_kontonummer VARCHAR(8) – individuelles DATEV-Gegenkonto pro Bankkonto (überschreibt globales datev_konto_bank); journal.konto_id FK → konten – Bank-Import-Buchungen merken welches Konto; DATEV-Export nutzt konto.datev_kontonummer wenn gesetzt |
| 112 | Bewirtungskosten: vorsteuer_prozent 70→100, (nicht abzugsfähig): 0→100 – Vorsteuer ist per §15 UStG zu 100% abzugsfähig; nur der Nettoanteil unterliegt dem 70%-Abzug nach §4 Abs. 5 Nr. 2 EStG (Issue #214) |
| 113 | unternehmen.dashboard_config TEXT – konfigurierbares Dashboard (Widget-Reihenfolge, Sichtbarkeit, Schnellzugriff-Links als JSON) |
| 114 | bank_templates: CAMT_XML-System-Eintrag – FK-Fix: bank_imports.template_id REFERENCES bank_templates(id), CAMT-Imports erzeugten IntegrityError weil 'CAMT_XML' nicht in bank_templates existierte (Issue #209) |
| 115 | kunden.debitor_nr VARCHAR(20) + lieferanten.kreditor_nr VARCHAR(20) – Kontokorrent-Grundlage: Debitor-/Kreditorennummern (DATEV Personenkonten); Nummernkreise debitor (1####→10001…) + kreditor (7####→70001…); Auto-Vergabe beim Anlegen |
| 116 | unternehmen.datenmigration_aktiv BOOLEAN; import_mapping_vorlagen-Tabelle – Datenübernahme per CSV (Kunden/Lieferanten/Artikel) mit manueller Feldzuordnung, Header-Toggle, Duplikatstrategie, gespeicherten Mappings (Issue #245) |
| 117 | Datenfix: bank_templates PayPal-Mapping korrigiert – reale PayPal-Business-CSV (accountStatements) hat Spalte „Beschreibung" statt „Typ"/„Betreff" (die es gar nicht gibt); Import ergab 0 Transaktionen (Issue #248) |
| 118 | bank_templates: Vivid-Template ergänzt (Completed date/Counterparty name/Reference/Payment amount/Payment currency) (Issue #248) |
| 119 | unternehmen.kontenuebersicht_aktiv BOOLEAN – Kategorien-Summenliste mit SKR03/04-Kontonummer (Issue #255) |
| 120 | schnellbuchungen-Tabelle – Journal-Presets für häufige Bar-Buchungen (Issue #256) |
| 121 | Datenfix: Kategorie „Abschreibungen (AfA)" euer_zeile 36→33 (AfA bewegliche WG statt GWG); Anlagenverzeichnis-AfA (`aveur_afa`) in `euer.py` ebenfalls auf Zeile 33 umgeleitet (Issue #265) |
| 122 | journal.gruppe_id (FK → journal.id) – Buchungsgruppen: verknüpft Original+Storno+Neubuchung robust über ID statt Text-Parsing der Beschreibung; Backfill nur für bestehende Original+Storno-Paare (Neubuchungen historisch nicht zuverlässig verknüpfbar) |
| 123 | rechnungen.ersatzrechnung_id + ersatz_fuer_rechnung_id (je FK → rechnungen.id) – Ersatzrechnung nach Storno direkt erstellbar, beidseitige Verknüpfung Original ↔ Ersatz (Issue #304) |
| 124 | Datenfix: Reverse-Charge-Kategorien „Wareneinkauf EU"/„EU-Dienstleistungen (§13b Abs. 1)"/„Bauleistungen / §13b Abs. 2" nutzten normale Wareneingangs-/Vorsteuerkonten (SKR03 3400/3300/3610) statt DATEV-Automatikkonten → 3425/3123/3120 (SKR04 5425/5923/5920), gegengeprüft am DATEV-Kontenrahmen; respektiert user_modified_skr03/04 (Issue #308) |
| 125 | Datenfix: „Umsatzsteuer (vereinnahmt)"/„USt auf Eigenverbrauch"/„Umsatzsteuer-Zahlung FA" trugen im konto_skr04-Feld dieselbe Nummer wie konto_skr03 (1776/1780 liegen in SKR04 im Anlagevermögens-Bereich) → korrigiert auf 3806/3820, gegengeprüft am DATEV-Kontenrahmen SKR04; konto_skr03 unverändert; respektiert user_modified_skr04 (Issue #313) |
| 126 | Datenfix: Kategorie „Innergemeinschaftliche Lieferungen" hatte euer_zeile=NULL seit ihrer Einführung → Buchungen darauf fielen komplett aus der EÜR heraus statt in Zeile 16 (steuerfreie Betriebseinnahmen §4 UStG) zu erscheinen; Schritt 0 von Issue #316 |
| 127 | Datenfix: stray `gelangensbestaetigung_vorhanden`-Spalte in `rechnungen` entfernt (Issue #316: Checkbox-Feature während der Entwicklung wieder verworfen, Spalte kam bei zwischenzeitlichen lokalen Tests per `create_all()` als NOT-NULL-Spalte ohne Default auf die Tabelle) |
| 128 | rechnungen.ist_drittland_leistung BOOLEAN – Drittland-Dienstleistung (§3a Abs. 2 UStG, z.B. Schweiz/GB/USA), analog zu ist_reverse_charge/ist_eu_lieferung aber ohne Zusammenfassende Meldung (Issue #315) |
| 129 | kunden.steuernummer_ausland VARCHAR(50) – Steuer-/Unternehmens-ID für Drittland-Kunden (z.B. Schweizer UID CHE-xxx.xxx.xxx MWST), getrennt von ust_idnr (bleibt EU-USt-IdNr.) (Issue #315) |
| 130 | rechnungen.ist_ausfuhrlieferung BOOLEAN – Ausfuhrlieferung (§4 Nr. 1a i.V.m. §6 UStG), Warenlieferung ins Drittland, analog zu ist_eu_lieferung/ist_drittland_leistung (Issue #323) |
| 131 | Mahnwesen (Abschnitt A–B): 4 neue Tabellen (mahnwesen_einstellungen, mahnstufen, mahnungen, mahnungen_rechnungen) + kunden.mahnung_gesperrt + rechnungen.mahnstufe_aktuell |
| 132 | kunden.mahnsperre_bis + mahnsperre_grund – manuelle, datierte Mahnsperre pro Kunde (unabhängig von der automatischen Kundensperrung) |
| 133 | Kundensperrung zweistufig statt „eine Schwelle + ein Modus": mahnwesen_einstellungen.kundensperrung_warnung_ab_stufe + kundensperrung_sperrung_ab_stufe, kunden.mahnung_warnung; Datenfix übernimmt alte Konfiguration in die passende neue Stufe |
| 134 | mahnungen.mahngebuehr_bezahlt/verzugszinsen_bezahlt – getrennte Verrechnungs-Felder statt Summenfeld, für kategoriengenaue Zahlungsverrechnung |
| 135 | mahnungen.uebertragen_in_mahnung_id (FK, SET NULL) + uebernommene_gebuehr_vorperioden – kundenweite Übernahme offener Gebühr/Zinsen aus Vorperioden in die neueste Mahnung |
| 136 | Datenfix: Mahnstufe „Letzte Mahnung vor Klage" → „Letzte Mahnung vor Inkasso" (Deutschland: vor einer Klage muss erst das gerichtliche Mahnverfahren durchlaufen werden, tatsächliches Praxis-Vorgehen ist Übergabe ans Inkassobüro); nur Standard-Bezeichnung, nicht bereits versendete Mahnung-Snapshots |
| 137 | mahnstufen.anhang_rechnung/anhang_bisherige_mahnungen/anhang_kontokorrent – konfigurierbare Zusatzanhänge je Mahnstufe beim Mail-Versand |
| 138 | mahnstufen.system_stufe BOOLEAN – Löschschutz: die vier Standard-Mahnstufen aus dem Seed sind nie löschbar (nur deaktivierbar), selbst angelegte Stufen bleiben löschbar solange ungenutzt |
| 139 | rechnungen.eingabemodus VARCHAR(10) DEFAULT 'netto' – Issue #332: eine einzige Berechnung pro Dokument statt mehrerer unabhängiger Rundungswege (Formular-Vorschau/Speichern/PDF); gerundet wird auf POSITIONSEBENE (Einzelpreis × Menge, nicht pro Stück – sonst vervielfacht sich der Rundungsfehler mit der Menge, z.B. 30×2,94€ ergab vorher 21,60€ USt statt korrekt 21,55€); Netto-Richtung summiert Netto pro Position und leitet USt daraus ab, Brutto-Richtung summiert Brutto und leitet Netto daraus ab – Netto+USt=Brutto ist dadurch in beiden Richtungen exakt; USt/Netto wird dabei aus der noch ungerundeten Positionssumme abgeleitet statt aus dem bereits gerundeten Anker (Doppelrundung vermieden – sonst konnte eine Netto-Rechnung z.B. bei aus Brutto-Artikelpreisen abgeleiteten Einzelpreisen einen Cent von der rechnerisch gleichwertigen Brutto-Rechnung abweichen); `rechnungspositionen.ust_betrag`/`.brutto` speichern seitdem die Positionssumme (nicht mehr den Stückpreis) – betrifft auch §25a-Marge, Gutschrift-Vorzeichen, Lieferschein-Konvertierung, Artikel-Verkaufshistorie; neuer Endpunkt POST /rechnungen/vorschau nutzt dieselbe Funktion für die Live-Vorschau in Rechnung/Angebot/Auftrag/Proforma |
| 140 | artikel.vk_netto NUMERIC(12,2)→NUMERIC(12,4) – Issue #332 Folgefehler: vk_netto wurde aus vk_brutto abgeleitet und auf den Cent gerundet gespeichert (3,50€ brutto → 2,94€ statt exakt 2,9412€); bei Rechnungen mit diesem Artikel führte das bei größeren Mengen zu spürbaren Abweichungen zwischen Netto- und Brutto-Rechnung (5 statt 1 Cent). Bestehende Artikel werden einmalig aus vk_brutto neu abgeleitet (außer bei Differenzbesteuerung, dort bleibt vk_netto=vk_brutto); Frontend (`fillPositionFromArtikel` in Rechnung/Angebot/Auftrag/Proforma/Wiederkehrend) übernimmt vk_netto jetzt ungerundet in die Position statt `.toFixed(2)` |
| 141 | Datenfix Issue #334: Dienstleistung (eigene Leistung) hatte fälschlich Lieferant/Lieferanten-ArtNr. im Formular (`hatLieferant()` in ArtikelPage.tsx enthielt `dienstleistung` – jetzt nur noch `artikel`/`fremdleistung`, analog zu `hatEK()`); bestehende Dienstleistungen mit versehentlich gesetztem lieferant_id/lieferanten_artikelnr werden bereinigt; Backend (create_artikel/update_artikel) setzt beide Felder jetzt zusätzlich hart auf NULL bei typ='dienstleistung', auch bei reinem Typwechsel ohne lieferant_id im Request |
| 142 | unternehmen.smtp_zertifikat_ignorieren BOOLEAN DEFAULT 0 – Issue #336: Opt-in um bei SMTP-Versand ein selbstsigniertes/nicht vertrauenswürdiges Zertifikat zu akzeptieren (z.B. TLS-Interception durch lokale Security-Software); setzt `ctx.check_hostname=False`/`ctx.verify_mode=ssl.CERT_NONE` (CA-Kettenprüfung entfällt, tatsächliche Absicherung übernimmt Migration 143); zusätzlich `_sende()` (api/mail.py) fängt jetzt `ssl.SSLCertVerificationError`/`ssl.SSLError`/`socket.gaierror`/`TimeoutError`/`ConnectionRefusedError` einzeln ab und übersetzt sie in verständliche Meldungen statt roher OSError-Texte wie „[Error 11001] getaddrinfo failed" |
| 143 | unternehmen.smtp_zertifikat_fingerprint VARCHAR(64) – Issue #336 Folgefix: Trust-on-First-Use statt dauerhaftem CERT_NONE. Bei smtp_zertifikat_ignorieren=1 wird bei der ersten Verbindung der SHA-256-Fingerabdruck des präsentierten Zertifikats gespeichert (`_pruefe_gepinntes_zertifikat()`); jede weitere Verbindung muss exakt dasselbe Zertifikat zeigen, sonst bricht der Versand ab bevor Zugangsdaten gesendet werden – reines CERT_NONE würde jedes beliebige (auch später untergeschobene) Zertifikat unbemerkt akzeptieren. Zurücksetzen über Einstellungen → Unternehmen → SMTP („Zurücksetzen"-Link neben dem angezeigten Fingerabdruck) |
| 144 | artikel.vk_eingabe VARCHAR(10) DEFAULT 'brutto' – merkt sich ob Netto- oder Brutto-Preis die eingegebene Wahrheit ist; bisher wurde vk_netto bei jedem Speichern immer aus vk_brutto neu abgeleitet, auch wenn der Nutzer direkt den Netto-Preis eingetragen hatte (2,94€ netto → 3,50€ brutto → beim nächsten Speichern wieder zurückgerechnet zu 2,9412€ statt der ursprünglich eingegebenen 2,94€). `_berechne_preise()` in api/artikel.py leitet jetzt je nach vk_eingabe nur noch den jeweils anderen Preis ab, der eingegebene bleibt exakt erhalten. Symmetrisch dazu: artikel.vk_brutto NUMERIC(12,2)→NUMERIC(12,4) (kein ALTER nötig, SQLite erzwingt keine Skala) – ist vk_eingabe="netto", ist vk_brutto der abgeleitete Wert und wird ebenfalls nicht auf den Cent gerundet, sonst liefen Netto- und Brutto-Rechnung mit demselben Artikel bei größeren Mengen wieder auseinander (100 Stück: 294,00€/349,86€ vs. fälschlich 350,00€) (Nutzer-Feedback 2026-08-05) |
| 145 | vorsteuer_ansprueche-Tabelle (GoBD-immutable, eigene Trigger) – Issue #338: Vorsteuerabzug nach Soll-Prinzip (§15 UStG), unabhängig von Zahlungsdatum und von der eigenen Ist-/Soll-Versteuerung (§20 UStG betrifft nur die eigene USt-Schuld). Bisher wurde Vorsteuer ausschließlich in journal beim Bezahlen gebucht – eine unbezahlte Eingangsrechnung hatte nirgendwo einen Vorsteuerbetrag. journal.vorsteuer_betrag bleibt unverändert zahlungsdatumsbasiert (korrekt für EÜR/Zuflussprinzip §11 EStG + DATEV), vorsteuer_ansprueche ist die neue, unabhängige Quelle für UStVA KZ 66/61/62/67 ab CUTOVER_DATUM (fest im Code, api/ustva.py – Desktop-App mit einer DB pro Installation, kein gemeinsamer Deploy-Zeitpunkt). Kein Backfill – Rechnungen vor dem Cutover bleiben dauerhaft auf dem alten Zahlungsdatum-Pfad. Siehe docs für den vollständigen Umsetzungsplan (Kategorie-Pflicht bei Finalisierung ab Cutover, Storno-Korrektur am Stornodatum statt rückwirkend) |
| 146 | Datenfix Issue #340: Kategorien „EU-Dienstleistungen (§13b Abs. 1)" + „Drittland-Dienstleistungen (§13b Abs. 1)" euer_zeile 27 (Waren, Rohstoffe, Hilfsstoffe) → 60 (Sonstige Betriebsausgaben) – beide erfassen sonstige Leistungen, keine Waren, analog zu „Bauleistungen / §13b Abs. 2" (stand von Anfang an korrekt auf 60). Guard „WHERE euer_zeile = 27" – kein user_modified-Flag für euer_zeile, manuell abweichend gesetzte Werte bleiben unangetastet |
| 147 | Datenfix Issue #341-Folgefund: sechs „Absetzungen vom Einkommen"-Privatkategorien (ESt-Vorauszahlung, KV/PV/RV, Riester, Sonstige Absetzungen) euer_zeile NULL → 106 (Privatentnahme, Hinweiszeile) – wirtschaftlich Privatentnahmen; ohne gesetzte euer_zeile erschienen sie im Buchungsformular fälschlich sowohl unter „Einnahme" als auch „Ausgabe". Guard „WHERE euer_zeile IS NULL" |
| 148 | unternehmen.backup_extern_pfad_1/2_lokal_ok BOOLEAN – Issue #348: Opt-in pro Backup-Zielpfad, um die Systemlaufwerk-Prüfung (`_ist_systemlaufwerk()`) gezielt zu übergehen, z. B. für einen lokal per Sync-Client (Dropbox/Proton Drive) extern gesicherten Ordner. Default weiterhin sicher (Prüfung greift ohne Bestätigung). Zusätzlich (kein Schema-Change): `database/connection.py` unterschied APP_DATA_DIR bisher nur Windows vs. „alles andere" – macOS lief fälschlich über die Linux-XDG-Konvention (`~/.local/share/`) statt `~/Library/Application Support/`; bestehende macOS-Installationen werden beim ersten Start mit dem Fix einmalig automatisch in den korrekten Ordner verschoben (nur wenn dort noch keine DB liegt) |
| 149 | lieferanten.ust_idnr_validiert BOOLEAN + ust_idnr_validierung_datum DATE (neu, analog zu den bei Kunden bereits vorhandenen, bis dahin aber ungenutzten Feldern); kunden.ust_idnr_validierung_datum DATE (fehlte bislang, `ust_idnr_validiert` gab es schon) – Issue #358: „Über BZSt bestätigt"-Checkbox samt Datum in Kunden-/Lieferantenstammdaten; dazu client-seitiger USt-IdNr-Formatcheck je EU-Land (`utils/laender.ts`, Muster aus `EU_LAENDER`/seed.py übernommen) und Link zur BZSt-eVatR-Abfrage. Beim Kunden nur aktiv wenn `istEuAusland` (Land ≠ DE und EU-Mitglied) – das Feld ist für DE/Drittland weiterhin auch als normale Steuernummer nutzbar (Issue #335), ein Formatcheck dagegen würde dort falsche Warnungen erzeugen |
| 150 | unternehmen.profilmanager_aktiv BOOLEAN DEFAULT 0 – Menüpunkt „Profile" (v0.6.0) ist jetzt standardmäßig ausgeblendet und über Einstellungen → Unternehmen → Funktionen aktivierbar; bleibt unabhängig vom Schalter sichtbar sobald mehr als ein Profil existiert (v0.6.1) |
| 151 | Issue #368: unternehmen.schlusstext + je 2 Spalten (einleitungstext_X/schlusstext_X) für angebot/auftrag/proforma/lieferschein (9 neue Spalten); rechnungen.schlusstext – getrennte Standard-Einleitungs-/Schlusstexte je Dokumenttyp statt eines einzigen globalen Texts für alle; `_standardtext()` (utils/pdf_rechnung_base.py) löst pro Dokumenttyp auf, ohne Cross-Fallback auf den Rechnung-Text bei leerem Feld |
| 152 | Datenfix (Nutzer-Feedback): Nummernkreis-Format für Angebot/Auftrag/Proforma/Stornorechnung war seit Einführung (Migration 55/59/60/90) fälschlich `...-JJNNNN` statt `...-YY####` – `_belegnr_aus_format()` (api/journal.py) kennt nur YYYY/YY/MM/TT/#, wodurch diese vier Dokumenttypen buchstäblich die unveränderte Formatvorlage als „Nummer" bekamen (z. B. „ANG-JJNNNN" statt „ANG-260007"); betrifft nur künftige Nummern, bereits ausgestellte Belegnummern bleiben unverändert (GoBD). Zusatzfund: `nummernkreise.aktiv` ist NOT NULL ohne DB-seitigen Default (nur Python-seitig im Modell) – auf einer brandneuen DB (create_all() legt die Spalte sofort im Vollschema an) schlug die rohe INSERT-Migration für Angebot/Auftrag dadurch still fehl (INSERT OR IGNORE); `database/seed.py` `seed_nummernkreise()` sichert beide jetzt zusätzlich über die ORM ab (korrekter Python-Default) |
| 153 | Issue #375: kategorien.ust_sonderfall TEXT (persistente Sonderfall-Kennung ig_erwerb\|13b_abs1\|13b_abs2\|einfuhr_ust, Quelle der Wahrheit statt reiner Konto-Heuristik – überlebt eine spätere Kontoanpassung per user_modified_skr03/04); Backfill über den Kategorienamen für die fünf bekannten Sonderfall-Kategorien; „Drittland-Dienstleistungen (§13b Abs. 1)" umbenannt in „... (§13b Abs. 2)" (Drittland-Anbieter fallen rechtlich nicht unter Abs. 1, das gilt nur für EU-Lieferanten) + Beschreibung korrigiert (KZ 46/47→84/85); bereits gebuchte journal-/vorsteuer_ansprueche-Altbelege auf dieser Kategorie rückwirkend auf 13b_abs2 korrigiert. Zusatzfund: `protect_vorsteuer_ansprueche_update/_delete`-Trigger fehlten in der Drop-Liste von `_run_migrations()` (nur `protect_journal_*`/`protect_tagesabschluesse_*` standen dort) – jede künftige Migration mit UPDATE auf eine bereits immutable vorsteuer_ansprueche-Zeile wäre auf Bestandsinstallationen mit „GoBD-Verstoß" abgestürzt (identisches Muster wie Issue #268, nur für eine Tabelle die diese Absicherung nie bekommen hatte); jetzt ergänzt |
| 154 | Issue #147: unternehmen.thunderbird_aktiv BOOLEAN DEFAULT 0 – Thunderbird als dritte Mailversand-Option (bisher nur Rechnungen), hat Vorrang vor smtp_aktiv wenn gesetzt |
| 155 | Issue #379: bank_transaktionen.ignoriert BOOLEAN DEFAULT 0 – Transaktion vom Bank-Abgleich ausschließen (z.B. interne Umbuchung zwischen eigenen Konten), getrennt von „Privat" (ist_geschaeftlich=0) da beides bei Mischkonten unabhängig relevant ist |
| 156 | Issue #387: rechnungen.kunden_bestellnummer VARCHAR(100) – Bestellnummer des Kunden (nur Ausgang), analog zu externe_belegnr (Lieferanten-Rechnungsnr., nur Eingang); wandert bei Dokumentkonvertierung (Angebot/Auftrag/Proforma/Lieferschein/Rechnung/Ersatzrechnung/Gutschrift) automatisch mit; ZUGFeRD-Mapping auf BT-13 (BuyerOrderReferencedDocument) |
| 157 | Issue #385: aenderungsprotokoll-Tabelle – GoBD-Nachweis für nachträgliche Software-Eingriffe (Migrationen) auf bereits versiegelte Zeilen; GoBD-geschützt (protect_aenderungsprotokoll_update/_delete); Issue-#132-Reparaturblock in _migrate_signaturen() protokolliert ab jetzt jede geänderte Zeile; Export als aenderungsprotokoll.csv im GoBD-ZIP |
| 158 | Issue #383: rechnung_zugferd_anhaenge-Tabelle (Junction-Pattern wie kunden_belege) + unternehmen.zugferd_anhaenge_aktiv BOOLEAN DEFAULT 0 – rechnungsbegleitende Dokumente (z.B. Stundennachweis, Vertrag) als AdditionalReferencedDocument (TypeCode 916) in die ZUGFeRD-PDF/A-3 eingebettet; Opt-in, nur bei Entwürfen änderbar (eingefroren nach Finalisieren, analog original_pdf_pfad) |
| 159 | Issue #372: Datenfix – journal.ust_sonderfall / vorsteuer_ansprueche.ust_sonderfall bei Alt-Buchungen aus der verknüpften Kategorie nachgetragen, wo NULL (Migration 153 hatte nur bereits fälschlich '13b_abs1' getaggte Zeilen korrigiert, echte NULL-Altbuchungen blieben liegen und fehlten dadurch komplett in der UStVA); nur das Tag, keine Beträge angefasst; jede geänderte Zeile per protokolliere_aenderung() im Änderungsprotokoll dokumentiert |
| 160 | Issue #372 (Folgefund): Datenfix – bei §13b-Alt-Buchungen (13b_abs1/13b_abs2) mit ust_satz=ust_betrag=vorsteuer_betrag=0 werden USt/Vorsteuer additiv aus kategorie.ust_satz_standard (19%) nachberechnet, Zahlbetrag (netto_betrag/brutto_betrag) bleibt unangetastet; bewusst NICHT für ig_erwerb (0% dort legitim, KZ 90) oder einfuhr_ust (manueller Festwert, kein Prozentsatz); von UweKoslowski bestätigt (nur 19%, nur Dienstleistungen); jede Änderung protokolliert |
| 161 | Issue #400-Folgefund: Datenfix – Buchungsvorlagen-Journaleinträge (buchungsvorlage_id gesetzt) bei Kleinunternehmern korrigiert: Ausgabe (z. B. Miete) bekam fälschlich echten Vorsteuerabzug (vorsteuerabzug/vorsteuer_betrag → 0, USt-Satz/-Betrag bleiben real unangetastet), Einnahme zeigte fälschlich USt (ust_satz/ust_betrag → 0, netto_betrag = brutto_betrag); Ursache: buche_vorlage() (api/buchungsvorlagen.py) baute den Journal-Eintrag direkt statt über journal.py::_felder_aus_data() zu laufen, das die §19-Sperre kennt; betrifft EÜR-Zeile 57 (abziehbare Vorsteuer), da journal.vorsteuer_betrag dort direkt einfließt; jede Änderung protokolliert |
| 162 | Issue #399: der bisher fest im Code hinterlegte "RE-"/"ER-"-Präfix vor Ausgangs-/Eingangsrechnungsnummern wandert für Bestandsinstallationen ins Nummernkreis-Format (nur Nummernkreise noch exakt auf "YY####" → "RE-YY####"/"ER-YY####"; bereits individuell angepasste Formate bleiben unangetastet); neuer, standardmäßig inaktiver Nummernkreis-Typ `rechnung_wiederkehrend` für einen optionalen eigenen Zähler wiederkehrender Rechnungen (via seed_nummernkreise()-neue-Liste, nicht versioniert) |
| 163 | Issue #404: unternehmen.wirtschaftsjahr_abweichend_aktiv BOOLEAN DEFAULT 0 – Opt-in-Schalter (Default aus, kein Auftritt im Setup-Wizard) für ein abweichendes Wirtschaftsjahr (z. B. Landwirtschaft: 01.07.–30.06.); geschaeftsjahr_beginn (existierte bereits seit dem allerersten Schema-Commit, wurde nur vom DATEV-Export genutzt) ist die einzige Quelle der Wahrheit für die Zeitraumberechnung, der Schalter steuert nur die UI-Sichtbarkeit (serverseitig erzwungen: schemas.py::erzwinge_kalenderjahr_wenn_inaktiv setzt geschaeftsjahr_beginn auf 1 zurück sobald der Schalter aus ist); EÜR/Anlage S/Anlage G/GuV rechnen jetzt über utils/wirtschaftsjahr.py::wirtschaftsjahr_zeitraum() statt fest 01.01.–31.12.; Jahres-USt und Cockpit bewusst unverändert (Kalenderjahr); AfA-Zuordnung im Anlagenverzeichnis/AVEÜR bleibt bewusst kalenderjahrbasiert (bekannte Einschränkung, s. Kommentar in euer.py) |
| 164 | Issue #419 Phase 1: unternehmen.abschlagsrechnungen_aktiv BOOLEAN DEFAULT 0 – Opt-in-Schalter (Default aus, kein Auftritt im Setup-Wizard) für Abschlagsrechnungen (Anzahlungs-/Teilrechnungen) als eigener dokument_typ, analog zu wiederkehrend_aktiv; vollwertiger Dokumenttyp (Zahlung, Mahnwesen, Storno, Kontokorrent, ZUGFeRD wie eine normale Rechnung), noch ohne Verrechnung in einer Schlussrechnung |
| 165 | Issue #419 Phase 2: rechnungen.verrechnet_in_rechnung_id (sitzt auf der Abschlagsrechnung, zeigt auf die Schlussrechnung – bewusst umgekehrte Richtung zum sonst üblichen `<ziel>_zu_<quelle>`-Muster, da die Quelle hier zeitlich vor dem Ziel entsteht) + rechnungspositionen.abschlag_rechnung_id (markiert automatisch generierte Abzugszeilen, damit der generische Positions-Editor sie nicht unbemerkt löschen/ändern kann) – Verrechnung von Abschlagsrechnungen in der Schlussrechnung: Abzug = tatsächlich gezahlter Betrag (inkl. Über-/Unterzahlung), negative Schlussrechnung bei Überdeckung erlaubt |
| 166 | Datenfix Issue #426: `naechste_nummer()` (api/nummernkreise.py) erkannte einen Jahreswechsel bisher über `letztes_jahr != bezug.year` – griff auch rückwärts, wenn eine ältere Eingangsrechnung erst nachträglich erfasst wurde (Papierbelege werden selten chronologisch nach Rechnungsdatum eingegeben), setzte dadurch naechste_nr fälschlich auf 1 zurück und vergab eine bereits verwendete Nummer doppelt (vier Lieferanten mit „ER-260009", UweKoslowski); Zählerlogik an 10 Fundstellen auf vorwärts-only + Kollisions-Skip (im Kern-Helper) korrigiert. Dieser Migrationsblock disambiguiert bereits entstandene Bestands-Dubletten: pro (typ, rechnungsnummer)-Dublette behält die älteste Zeile (kleinste id) ihre Nummer, alle weiteren bekommen einen angehängten „-2"/„-3"/... Suffix, protokolliert je Zeile im Änderungsprotokoll |
| 167 | Issue #436: unternehmen.zahlungshinweis_text TEXT – eigener Zahlungshinweis-Satz mit Platzhaltern ({rechnungsnummer}, {betrag}, {faellig_am}, {iban}, {bic}, {kunde}, {firmenname}); leer = bisheriger Standardsatz; Ersetzung per str.replace (unbekannte Platzhalter bleiben stehen statt KeyError); im absender_snapshot eingefroren (GoBD); nur Vorlage 0 (Fließtext), Vorlage 1 zeigt Bankdaten tabellarisch |
| 168 | Issue #440: anpassbare Anrede – unternehmen.anrede_text + anrede_fallback TEXT (globaler Satz/Ersatzanrede, im absender_snapshot eingefroren), kunden.anrede VARCHAR(10) (herr\|frau\|divers\|NULL) + kunden.anrede_individuell VARCHAR(200) (überschreibt den globalen Satz); Platzhalter {vorname} {nachname} {firma} {anrede} {sehr_geehrte}, Logik in `utils/pdf_rechnung_base.py::anrede_zeile()`; Standard jetzt „Hallo {vorname} {nachname}," (vorher fest „Hallo {vorname},"); Vorlage 1 immer, Vorlage 0 nur wenn konfiguriert; Snapshots ohne `anrede_text`-Schlüssel (vor #440 finalisiert) behalten die alte Anrede |
| 169 | Issue #442: unternehmen.backup_extern_anzahl INTEGER NOT NULL DEFAULT 5 (1–999) – Rotation externer Backups je Zielordner nach erfolgreichem Schreiben (lokal + SMB), nur Dateien `rechnungsfee_JJJJMMTT_HHMMSS.zip.enc` (`_EXTERN_BACKUP_RE` in main.py); vorher wuchsen externe Ziele unbegrenzt; lokale Snapshots bleiben fest bei 5 |
| 170 | Issue #451 Stufe 1: Rechnungspostfach per IMAP – unternehmen.postfach_aktiv, imap_host/port(993)/ssl(1)/user/passwort/ordner('INBOX')/beim_start, imap_zertifikat_ignorieren + imap_zertifikat_fingerprint (TOFU wie SMTP #336); neue Tabelle postfach_eingang (per create_all, sha256 UNIQUE = Dublettenschutz, status offen\|uebernommen\|verworfen, Datei unter uploads/postfach/). `api/postfach.py`: Abruf legt PDF/XML-Anhänge in die Importliste, verändert das Postfach aber nicht (SELECT readonly, BODY.PEEK). Übernahme bewusst manuell: Frontend lädt die Datei und startet den unveränderten Einzelimport (`ImportDialog startDatei`), danach POST /uebernommen |
| 171 | Issue #451: postfach_eingang.mail_ordner/mail_uidvalidity/mail_uid/mail_message_id + unternehmen.imap_abruf_stand (JSON ordner/uidvalidity/uid). Mail wird erst bei Übernahme nach „RechnungsFee/verarbeitet“ verschoben (sobald kein Anhang derselben Mail mehr offen ist; nur verworfene bleiben im Posteingang) – UID, bei geänderter UIDVALIDITY Suche per Message-ID. Zielordner unter dem NAMESPACE-Präfix (z. B. `INBOX.RechnungsFee.verarbeitet`); Server-Fähigkeiten nach dem Login neu abfragen (Dovecot meldet MOVE/NAMESPACE erst dann). Abruf prüft nur UIDs nach dem Abrufstand und lädt nur Mails, deren BODYSTRUCTURE einen möglichen PDF/XML-Anhang zeigt |
| 172 | Issue #445 (PR #446, Caro/honiglinchen): rechnungen.import_quelle VARCHAR(30) – per CSV-Import (`api/rechnungen_import.py`, Datenübernahme-Tab „Rechnungen & Belege“) übernommene Alt-Rechnungen/-Belege (z. B. „papierkram“); gesetzt ⇒ PDF-/ZUGFeRD-Ausgabe, Mailversand und Mahnung gesperrt (Original liegt im Altsystem, Original-PDF als Beleg anhängbar), offene Posten/Kontokorrent bleiben. Import nur 0/7/19 % (gemischte Sätze abgewiesen), nur Herkunftsort „domestic“, Teilzahlungen abgewiesen. Im PR ursprünglich als 168 nummeriert, beim Merge auf 172 verschoben |
| 173 | Issue #445-Folgefund (PR #446): `CREATE TABLE IF NOT EXISTS import_mapping_vorlagen` – fehlte auf frisch angelegten DBs (Migration 116 griff dort nicht), gespeicherte Feldzuordnungen der Datenübernahme scheiterten bei Neuinstallationen. Im PR ursprünglich 169 |
| 174 | Issue #456-Nebenfund: Datenfix – Zahlungen auf Ausgangsrechnungen mit ist_reverse_charge von vor v0.6.4 trugen fälschlich ust_sonderfall='13b_abs1' (UStVA: §13b-Storno statt KZ 21) → Sonderfall NULL; zusätzlich die von Migration 160 auf genau diesen Zeilen ergänzte 19-%-USt/Vorsteuer (160 prüfte die Buchungsrichtung nicht) auf den protokollierten Altwert zurückgesetzt – sonst wäre sie nach Entfernen des Sonderfalls in EÜR-Zeile 17/57 aufgetaucht; nur wo das Änderungsprotokoll den 160-Eingriff belegt; jede Änderung protokolliert |
| 175 | Issue #470: Kategorie „Reparatur Anlagevermögen“ SKR03 4260 / SKR04 6335 (= Instandhaltung betrieblicher Räume) → 4805 / 6470 (Reparatur andere Anlagen und BGA), gegengeprüft am DATEV-Kontenrahmen 2026 in `vorlagen/kategorien/`; respektiert user_modified_skr03/04. Ohne Migration (über `_migrate_kategorien()` bei jedem Start): Verpflegungsmehraufwand 44 → 64, Mitgliedsbeiträge 60 → 49, Reparatur Anlagevermögen 60 → 48, neue Kategorie „Homeoffice-Tagespauschale“ (4287/6347, Zeile 66). EÜR-Ausgabe je Formularjahr: `euer.py::formular_zeile()` – `kategorien.euer_zeile` bleibt Vordruck 2025 (Basis), ab 2026 Waren 27→29, Zeilen 29–75 und ≥ 100 +1 |
| 176 | Issue #475: unternehmen.pdf_positionsnummern BOOLEAN DEFAULT 0 – optionale Spalte „Pos.“ in der Standard-Vorlage (Vorlage 1 hat sie immer); Schalter unter Einstellungen → Rechnungsvorlagen; im absender_snapshot eingefroren (Snapshots ohne den Schlüssel = aus) |
| 177 | Issue #474: unternehmen.bt22_bemerkung_aktiv BOOLEAN DEFAULT 0 (Opt-in, nur UI-Sichtbarkeit) + rechnungen.bemerkung_erechnung TEXT – eigene BT-22-Bemerkung; gefüllt ⇒ einzige IncludedNote in `zugferd.py`, Notizen nur noch PDF-Fußtext; leer ⇒ bisheriges Verhalten (Notizen → BT-22); im PDF unter dem Einleitungstext (`_render_bemerkung_erechnung()`, Vorlage 0+1); wandert bei allen Umwandlungen mit wie kunden_bestellnummer |
| 178 | Issue #470 (Folgemeldung): Reise-/Fahrtkostenkonten am DATEV-Kontenrahmen 2026 korrigiert (lagen seit Migration 25 auf Arbeitnehmer-/Bewirtungskonten): Übernachtung + Nebenkosten 4676/6680, ÖPNV 4673/6673, Verpflegungsmehraufwand 4674/6674, Fahrtkosten Privat-PKW 4590/6590 (vorher 4560 = Mautgebühren); respektiert user_modified_skr03/04. ÖPNV Vorsteuer 0 → 100 %, USt 0 → 7 % (§ 35 UStDV, nur wo noch 0). Privat-PKW EÜR-Zeile 70 → 71 (nur wo noch 70). Ohne Migration: neue EÜR-Zeile 71 „Nutzungseinlage“ (Kz 147, 2026: 72) in `EUR_ZEILEN_META`, neue Kategorie „Fahrtkosten nicht betriebliche Fahrzeuge (Nutzungseinlage)“; `kategorien.py::_pruefe_euer_zeile()` lässt nur bekannte Zeilen zu (Frontend: `EuerZeileSelect`), `euer.py` meldet Altbestand auf unbekannten Zeilen in `nicht_zugeordnet` (vorher fielen die Beträge still aus der Summe) |
| 179 | Issue #470-Folgeprüfung: alle Systemkategorien gegen DATEV-Kontenrahmen 2026 (`vorlagen/kategorien/`) abgeglichen, 30 eindeutige Fehler korrigiert (Konto mit anderer Bedeutung, nicht existent oder reserviert) – u. a. Privatkonten (Privateinlage SKR04 2100 → 2180, Entnahme-Kategorien SKR03 1890 → 1800/1810/1820), ig. Lieferung SKR04 3125 → 4125, Skonti (8736/4736, 3736/5736), Forderungsausfall 2400/6930, Sonstige Einnahmen 8603/4830, Wareneinkauf Drittland 3200/5200, KFZ-Steuer/-Reparatur SKR04 7685/6540, Personal-, Beitrags- und Anlagekonten; respektiert user_modified_skr03/04. Zusätzlich ohne Migration: `rechnungen.py::_skonto_konto()` (Skonto-Gegenbuchung, lag auf Erlös-/Forderungsverlustkonten) und `utils/konten.py::IG_LIEFERUNG_SKR04` – ZM/UStVA/Journal/BuchungForm erkennen die ig. Lieferung an 4125 **und** 3125 (alte Konto-Snapshots). Ermessensfälle folgen in 180 |
| 180 | Issue #470-Folgeprüfung, Ermessensfälle (abgestimmt): Software & Abonnements 4940/6820 (Fachliteratur) → 4964/6837 (Lizenzen), Zinsen & Darlehenskosten 2140/7330 (zinsähnliche Aufwendungen) → 2120/7320 (Zinsen langfristige Verbindlichkeiten), Wareneinkauf/7 %/EU ohne USt-IdNr/Drittland mit USt/§25a 3000/5000 (RHB) → 3200/5200 (Wareneingang, bewusst keine Automatikkonten); Büroausstattung bleibt 4985/6845; respektiert user_modified_skr03/04 |
| 181 | Issue #480: „Sonstige Einnahmen“/„Mahngebühren“/„Verzugszinsen (Einnahme)“/„Zuwendungen von Dritten“ euer_zeile NULL → 16 (fielen komplett aus der EÜR, Guard IS NULL); Beschreibung „Zuwendungen von Dritten“ (Gründungszuschuss = Privateinlage) und „Betriebseinnahmen (0%)“ angepasst (nur wenn noch Standardtext). Ohne Migration (`_migrate_kategorien()`): „Betriebseinnahmen (0%)“ 12 → 16, neue Kategorie „Betriebseinnahmen (Kleinunternehmer)“ 8192/4184 Zeile 12 – `_erloes_kategorie()` nimmt sie bei Kleinunternehmern. EÜR (`euer.py::_ku_status_je_buchung()`): Status je Buchung über `steuerbefreiung_grund == "§19 UStG"` (Storno erbt vom Original über gruppe_id, Altbuchung ohne Grund und ohne USt → aktueller Stammdaten-Status); Kleinunternehmer: Zeilen 15/16 → 12, Regelbesteuerte: 12 → 16. Zeile 13 (Kz 119) als nachrichtliche Davon-Zeile (`ZEILEN_NACHRICHTLICH`, nicht in `EINNAHMEN_ZEILEN`, keiner Kategorie zuordenbar): Kleinunternehmer-Einnahmen auf Kategorien mit Basiszeile 16; steuerfreie § 4 Nr. 14-Umsätze (Heilberufe) brauchen noch ein Stammdatenfeld |
| 182 | Issue #491/#492: unternehmen.taetigkeit_beginn DATE (Gründungsjahr → Kleinunternehmergrenze 25.000 € ohne Hochrechnung; aus eks_einstellungen.taetigkeitsbeginn übernommen, falls leer), umsatz_extern_jahr/_vorjahr/_startjahr (Umsatz vor RechnungsFee, nur für die Warnung, nicht für die EÜR), steuerbefreiung_4 VARCHAR(20) (NULL \| 4_nr_14 \| 4_nr_21, Schlüssel in `schemas.py::STEUERBEFREIUNGEN_4`); rechnungen.steuerfrei_4 BOOLEAN DEFAULT 0 (steuerfreie Leistung nach § 4 UStG je Rechnung) |
| 183 | Issue #495: rechnungen.empfaenger_adresse_id FK → kunden_lieferadressen – Adresse im Adressfeld (Angebot: Empfänger; Auftrag/Proforma/Rechnung/Abschlag/Gutschrift: Rechnungsadresse). Adressrollen zentral in `utils/dokument_adressen.py` (`adressfeld_adresse`, `lieferzeile_adresse`, `empfaenger_email`): Lieferschein hat die Lieferadresse im Adressfeld, Auftrag/Proforma/Rechnung zusätzlich `lieferadresse_id` als eigene Angabe; Name im Adressfeld immer der Kunde (Leistungsempfänger), darunter die Filiale. Beide Felder wandern bei allen Umwandlungen mit (Rechnungsadresse aus Auftrag, sonst Angebot; in der Rechnung änderbar). Relationships `Rechnung.empfaenger_adresse`/`.lieferadresse` statt der früheren `_lieferadresse`-Hilfsattribute. ZUGFeRD: Käuferanschrift = Rechnungsadresse, ShipTo = Lieferadresse (auch ohne ig. Lieferung); `kaeufer_name` als Text, weil `buyer.name` ein drafthorse-Element liefert (Lieferadresse ohne Firmenname brach vorher ab). Nebenfund: `delete_lieferadresse` trug seit #25 den Return-Block von `anonymisiere_kunde` (NameError beim Löschen, Anonymisierung lieferte null); genutzte Adressen jetzt 409 statt IntegrityError |
| 184 | Issue #495: kunden_lieferadressen.email VARCHAR(200) – eigene Mailadresse je Adresse; `RechnungResponse.kunde_email` liefert die Adresse im Adressfeld (Filiale) vor der des Kunden, dadurch schlagen alle Versandwege (SMTP-Dialog, mailto, Thunderbird) sie ohne Frontend-Änderung vor |
| 185 | Issue #495: kunden_lieferadressen.name VARCHAR(200) – optionaler eigener Name/Firma je Adresse; leer = Name/Firma aus den Kundenstammdaten (`dokument_adressen.py::name_fuer_adresse`); gilt für Adressfeld, Lieferzeile und ZUGFeRD (Käufername bei gewählter Rechnungsadresse, ShipTo-Name) |
| 186 | Issue #534-Folgefund: Datenfix kunden.zugferd_aktiv = 1 wo Firmenname + USt-IdNr./Steuernummer vorhanden (CSV-Import setzte immer 0). Ohne Migration: ZUGFeRD-Automatik jetzt auch im Backend (`kunden.py::zugferd_automatisch()` in create/update_kunde und `datenmigration.py::_kunde_anlegen`, beim Überschreiben nur einschalten); ZUGFeRD-Auslöser in PDF/Mail ist `kunde.zugferd_aktiv` statt Netto-Modus (Regression aus #332), `generate_zugferd_pdf(ist_netto=…)` zeichnet Brutto-Rechnungen korrekt |
| 187 | Issue #530: öffentliche Auftraggeber – unternehmen.oeffentliche_auftraggeber_aktiv (Opt-in, Einstellungen → Funktionen), kunden.oeffentlicher_auftraggeber + leitweg_id VARCHAR(50), rechnungen.original_xml_pfad. Leitweg-ID-Prüfung (Format + Mod 97-10) in `utils/leitweg_id.py` / `utils/leitwegId.ts`; mit Schalter Pflicht: Leitweg-ID + E-Mail beim Kunden (`kunden.py::pruefe_oeffentlicher_auftraggeber`, schaltet ZUGFeRD ein), beim Finalisieren Telefon/E-Mail/IBAN Verkäufer (`zugferd.py::xrechnung_pflicht_fehler`). XML: Leitweg-ID als BT-10 statt Kundennummer. Ausgabe getrennt: XRechnung-XML ist das Original (`GET /rechnungen/{id}/xrechnung`, beim ersten Abruf/Mailversand archiviert und danach unverändert, auch im GoBD-Export), PDF ohne eingebettete XML = Sichtkopie; Mail/Thunderbird/mailto hängen XML + PDF an. Normale ZUGFeRD-Kunden unverändert (eine Hybrid-PDF) |
| 188 | Issue #505: Lagerregel je Dokumenttyp – neue Tabelle `lagerbewegungen` (artikel_id, rechnung_id, menge < 0 = Abgang, art abgang\|storno; per create_all) + rechnungen.lager_erfasst BOOLEAN (nach neuer Regel gebucht). `rechnungen.py::_lager_finalisieren()` an allen Finalisierungswegen: nur Rechnung/Gutschrift/Lieferschein (`LAGER_DOKUMENTTYPEN`), Angebot/Proforma/Auftrag/Abschlagsrechnung nie; Lieferschein ↔ Rechnung (lieferschein_zu_rechnung_id) buchen zusammen genau einmal – jedes nur die Menge, die das Gegenstück nicht schon abgebucht hat, in beiden Reihenfolgen (auch Vorkasse `lieferschein_aus_rechnung`). `_lager_storno()` bucht genau die eigenen Bewegungen zurück. Kein Backfill (Stichtag): Altdokumente ohne lager_erfasst stornieren wie bisher, Alt-Rechnung zählt als abgebucht, Alt-Lieferschein als nicht abgebucht; Fehlbestände nur per Inventur |
| 189 | Issue #497 (PR #521, 5eBeKs): rechnungen.ausfall_datum DATE – `forderungsausfall_buchen` setzt das Datum (heute). Für Rechnungen ab `CUTOVER_DATUM` mit ig. Lieferung/§ 3a-Leistung meldet `utils/zm_meldezeitraum.py::_forderungsausfall()` im Ausfallmonat den offenen Betrag als Minus in ZM und KZ 41/21, eine spätere Zahlung als Plus in ihrem Monat (§ 17 Abs. 2 Nr. 1 Satz 2), höchstens bis zur Forderung; Skonto/Gutschrift nach dem Ausfall zählen nur gegen das Gezahlte. `_aktualisiere_zahlungsstatus()`: Teilzahlung nach dem Ausfall lässt die Rechnung `uneinbringlich` (gilt für alle künftig ausgebuchten, kein zweites Ausbuchen, kein Rückfall ins Mahnwesen). Altbestand ohne Datum unverändert. Im PR als 183 nummeriert, beim Merge auf 189 verschoben |
| 190 | Issue #567 (Folgemeldung): kategorien.steuerfrei_paragraf VARCHAR(10) (NULL \| 3_26 \| 3_26a) – Erlös-Kategorie mit steuerfreien Einnahmen nach § 3 Nr. 26 (Übungsleiter) bzw. 26a (Ehrenamt) EStG, nur bei kontenart Erlös (`kategorien.py::_steuerfrei_paragraf`). `euer.py::_berechne_euer()`: Einnahmen bleiben Betriebseinnahmen, steuerfreier Teil bis `freibetrag_3()` (3.000/840 €, ab 2026 3.300/960 €, je Person und Jahr) wird in der Gewinnermittlung abgezogen (`ZEILE_STEUERFREI_3_26` = 78, 2026: 79) → `gewinn_verlust` ist jetzt der Gewinn nach Abzug, `ueberschuss` der Wert davor; Verteilung auf mehrere Kategorien absteigend nach Höhe. Anlage S Zeile 57 (Kz 191/192) / 58 (Kz 193/194). Nebenfund: `formular_zeile()` verschiebt 2026 auch die Gewinnermittlung (76–99) um eins (Vordruck BMF 01.09.2026: Zeilen 77–98) – betraf bisher keine ausgewertete Zeile. Nicht umgesetzt: § 3 Nr. 26b (gemeinsamer Höchstbetrag mit Nr. 26), Zeile 81 (nicht abziehbare Betriebsausgaben) |
| 191 | Issue #566: buchungsvorlagen.zahlungsart VARCHAR(20) NOT NULL DEFAULT 'Bank' (Bank\|Bar\|Karte\|PayPal, bisher beim Buchen fest „Bank“) + buchungsvorlagen.kunde_id FK → kunden (ON DELETE SET NULL, nur Einnahme-Vorlagen). `buche_vorlage()` übernimmt jetzt Zahlungsart, `konto_id` (fehlte bisher – DATEV-Gegenkonto `konto.datev_kontonummer` griff nie) nur bei unbarer Zahlung und bei Einnahmen den Kunden; Bar-Ausgabe prüft den Kassenbestand wie das Journal (409). Formular: Konto passend zur Zahlungsart (PayPal = Zahlungsdienstleister). Offen: Lieferant bei direkten Ausgaben (Journal hat kein lieferant_id) |
| 192 | Issue #566: journal.lieferant_id INTEGER – Lieferant bei direkt gebuchten Ausgaben (Journal, Split, Buchungsvorlage), nur bei art=Ausgabe gesetzt. **Bewusst ohne REFERENCES/ForeignKey**: versiegelte Zeilen sind unveränderlich, ein FK hätte das Anonymisieren (Löschen) des Lieferanten bei versiegelten Buchungen blockiert bzw. ein ON DELETE SET NULL am GoBD-Trigger scheitern lassen; Relationship `Journaleintrag.lieferant` nur lesend (`foreign()`, viewonly). Signatur (`utils/signatur.py`): `lieferant_id` nur im Hash, wenn gesetzt – Altbestand ohne Lieferant behält exakt seine Signatur. Storno übernimmt den Lieferanten nicht (wie beim Kunden). DSGVO beim Lieferanten: Auskunft listet die Buchungen, Anonymisieren löst nur unversiegelte, versiegelte behalten die Nummer ohne Stammdaten. DATEV-Kreditor als Personenkonto folgt in v0.7.14 (ROADMAP) |
| 193 | Issue #578: anlageverzeichnis.afa_sofort BOOLEAN NOT NULL DEFAULT 0 – voller Abzug im Anschaffungsjahr für EDV/Software mit Nutzungsdauer 1 Jahr (BMF-Schreiben Computerhardware/Software, „wird nicht beanstandet“) statt Monatsprinzip (bisher z. B. Kauf im Mai: 8/12 im Kaufjahr, 4/12 im Folgejahr). Bewusst Opt-in je Anlagegut: bestehende Einträge rechnen unverändert, damit bereits abgegebene EÜR-Jahre stimmen; im Formular bei neuen EDV-Gütern mit ND 1 (linear) vorausgewählt. Validierung (`AnlagegutBase.check_afa_methode`): nur typ=edv, ND 1, linear. `_afa_jahresplan()` liefert dann eine einzige Zeile im Kaufjahr |
| 194 | Issue #561: unternehmen.mail_betreff_mahnung VARCHAR(500) + mail_text_mahnung TEXT – eigene Mailvorlage für Mahnungen (Reiter „Mahnung“ unter Mailvorlagen, eigene Platzhalter {bezeichnung} {stufe} {mahnnummer} {rechnungsnummer} {kunde} {firmenname}); bisher fest eingebauter Text. `MahnungMailDialog.tsx::mahnungMailVorlage()` für SMTP-Dialog und Mailprogramm-Weg: Betreff = `mahnstufen.betreff_vorlage` (Nebenfund: wurde gespeichert, aber nie verwendet) → Mailvorlage → Standard; Text = Mailvorlage → Standard (Standard = bisheriger Text). `mahnstufen.text_vorlage` bleibt der Brieftext im Mahnungs-PDF |
| 195 | Issue #562: unternehmen.pdf_artikelnummer BOOLEAN NOT NULL DEFAULT 0 – Schalter „Artikelnummern anzeigen“ (Einstellungen → Rechnungsvorlagen, beide Vorlagen): Spalte „Art.-Nr.“ bei jeder Position mit Artikel; Inhalt = eigener Eintrag im Feld Artikelcode (DB `artikel.artikelcode`), sonst automatische Nummer ART-#### (DB `artikel.artikelnummer`) – `pdf_rechnung_base.py::art_nr_spalte()/art_nr_anzeige()`. Migration setzt den Schalter auf 1, wenn schon Artikel mit Artikelcode existieren (bisher erschien die Spalte automatisch, Issue #169). Im absender_snapshot eingefroren; Snapshots ohne den Schlüssel behalten das alte Verhalten (Spalte nur bei eigenem Eintrag, kein ART-#### als Rückfall) |
| 196 | Issue #580 (sho94os): importierte/extern erstellte Ausgangsrechnungen sind mahnbar (Sperre aus PR #446 war zu streng – Grund war nur das Erzeugen eines neuen Rechnungs-PDFs). rechnungen.altsystem_mahnstufe INTEGER NOT NULL DEFAULT 0 + altsystem_gemahnt_am DATE: im Altsystem bereits verschickte Stufe, nur bis zur ersten Mahnung in RechnungsFee änderbar (`PUT /mahnwesen/rechnungen/{id}/altsystem`); Untergrenze für mahnstufe_aktuell (auch beim Löschen eines Entwurfs), `_faellige_naechste_stufe()` rechnet ohne versendete Mahnung ab altsystem_gemahnt_am. Anhang „Rechnung“ und Inkasso-Paket nutzen `original_der_importierten_rechnung()` (Beleg, sonst original_pdf_pfad) statt `rechnung_als_pdf()`; ohne Original kein Anhang. PDF-Erzeugung und Mailversand der Rechnung bleiben gesperrt, offene importierte Gutschriften werden weiterhin nicht automatisch verrechnet |
| 197 | Issue #568 Stufe 2: Tabelle `journal_anhaenge` (journal_id, beleg_id, erstellt_am) – mehrere Belege je Journalbuchung; Backfill aus `journal.beleg_id` nur per INSERT (versiegelte Zeilen unverändert), `beleg_id` bleibt Hauptbeleg (erster Anhang) für ältere Leser. Neuer GoBD-Trigger `protect_journal_anhaenge_delete` (Anhang einer immutable Buchung nicht löschbar, auch in der Drop-Liste von `_run_migrations()`). API: `POST /journal/{id}/anhang` hängt an statt zu ersetzen, `DELETE /journal/{id}/anhang/{anhang_id}`, `GET …/anhang?anhang_id=`; Split und Buchungsvorlage nehmen `beleg_ids`; Vorlage hängt Vertrag immer zusätzlich an. Korrektur (Storno + Neubuchung) übernimmt alle Anhänge, GoBD-Export alle einzeln, DATEV fasst mehrere zu einem PDF zusammen (`utils/belege_zusammenfuehren.py`, pymupdf) |
| 198 | Issue #592: unternehmen.imap_intervall_minuten INTEGER NOT NULL DEFAULT 0 (0 = aus, sonst 15/30/60, Validator in `UnternehmenBase`) - Rechnungspostfach im Hintergrund abrufen, solange die App läuft (`AppLayout.tsx` setInterval, Fehler still, sichtbar erst beim Abruf von Hand). Ohne Migration: Dashboard-Widget `postfach` (nicht übernommene Einträge, Klick → `/rechnungen?typ=eingang&postfach=1` öffnet das Postfach-Fenster); `Dashboard.tsx::parseConfig()` sortiert neue Widgets an ihrer Standardposition ein statt ans Ende der gespeicherten Reihenfolge |
| 199 | Issue #594: rechnungspositionen.leistungsdatum DATE (Leistungsdatum je Position, Sammelrechnung) + unternehmen.pdf_positionsdatum BOOLEAN NOT NULL DEFAULT 0 (Schalter unter Einstellungen → Rechnungsvorlagen, im absender_snapshot eingefroren). Die Spalten „Pos.“ und „Datum“ hängen jetzt in **beiden** Vorlagen an den Schaltern (`pdf_rechnung_base.py::pos_datum_spalten()`); „Sandra grün“ (Vorlage 1) zeigte beide bisher immer – Migration schaltet pdf_positionsnummern + pdf_positionsdatum ein, wo pdf_vorlage = 1. Snapshots ohne `pdf_positionsdatum` (vor #594) behalten das alte Bild (Vorlage 1: Pos. + Datum immer, Vorlage 0: Pos. nach Schalter, kein Datum). Spalte „Datum“ = Positionsdatum, sonst leistung_von, sonst datum (`positionsdatum()`). `rechnungen.py::leistungszeitraum_aus_positionen()` setzt beim Anlegen/Ändern leistung_von/bis aus min/max der Positionsdaten, wenn der Zeitraum leer ist. ZUGFeRD: Zeilenzeitraum BT-134/135 (Beginn = Ende). Feld wandert bei allen Positionskopien mit (`_kopiere_positionen`, Gutschrift, Ersatzrechnung, Sammelrechnung aus Lieferscheinen); wiederkehrende Vorlagen bewusst ohne. Keine Uhrzeit |
| 200 | Issue #596: Tabelle `dokument_verlauf` (per create_all; zeitpunkt, rechnung_id FK CASCADE, mahnung_id, kunde_id/lieferant_id als Stand beim Ereignis ohne FK, art, kanal, kopie, empfaenger, betreff) – nur anhängen. Arten: ausgegeben (nur Altbestand), gedruckt, pdf, mail_gesendet (nur SMTP, `api/mail.py` nach erfolgreichem `_sende()`), mail_uebergeben (Thunderbird/mailto, Frontend meldet über `POST /api/verlauf/rechnung/{id}`), mahnung_gesendet/_uebergeben/_gedruckt (je gemahnter Rechnung ein Eintrag, `POST /api/verlauf/mahnung/{id}`). Frontend darf nur gedruckt/pdf/mail_uebergeben melden (`api/verlauf.py::_FRONTEND_ARTEN`), Entwürfe 409. `Rechnung.verlauf` (selectin) + `RechnungResponse.letzter_versand` → Spalte „Versand“ + Filter „Noch nicht versendet“ in der Rechnungsliste, „Verlauf“ in der Detailansicht, Reiter „Verlauf“ bei Kunde/Lieferant (`GET /api/verlauf/kunde oder lieferant/{id}`). Anonymisieren leert empfaenger/betreff/Partnerbezug (`utils/dokument_verlauf.py::anonymisiere`). Migration: nur Backfill je Dokument mit ausgegeben_am („ausgegeben“, Kanal unbekannt) und je versendeter Mahnung × Rechnung, idempotent per NOT EXISTS |
| 201 | Issue #596: unternehmen.gesendet_imap_aktiv BOOLEAN NOT NULL DEFAULT 0, gesendet_imap_host VARCHAR(200), gesendet_imap_port INTEGER NOT NULL DEFAULT 993 – Kopie per SMTP gesendeter Mails per IMAP im Ordner „Gesendet“ ablegen (Opt-in; Benutzer/Passwort vom Mailversand). `api/mail.py::_sende()` ruft nach erfolgreichem Versand `utils/gesendet_ablage.py::lege_gesendet_ab()` (Ordner über \Sent-Kennzeichnung, sonst übliche Namen; APPEND als gelesen) und gibt bei Fehlern nur einen Hinweis zurück (`hinweis` in den Antworten von /mail/senden, /mail/test und Kontokorrent-Mail), der Versand gilt trotzdem. `_build_message()` setzt jetzt selbst Date und Message-ID (vorher vom SMTP-Server ergänzt, die IMAP-Kopie braucht beides). UI heißt bewusst „IMAP“ (Einstellungen → Unternehmen → E-Mail) |
| 202 | Issue #597: rechnungen.abschlag_zu_dokument_id FK → rechnungen – sitzt auf der Abschlagsrechnung und zeigt auf das Angebot/den Auftrag, aus dem sie erstellt wurde (mehrere Abschläge je Dokument). `POST /rechnungen/{id}/abschlag-aus-dokument` (prozent oder betrag brutto, nur mit abschlagsrechnungen_aktiv): Entwurf mit je USt-Satz einer anteiligen Position in der Eingaberichtung des Dokuments, Rechnungsrabatt eingerechnet, höchstens bis zum noch nicht abgerechneten Betrag; Auftragsstatus bleibt offen. `rechnung_aus_angebot`/`rechnung_aus_auftrag` tragen über `_abschlaege_abziehen()` die bezahlten, unverrechneten Abschläge des Projekts (`abschlaege_zu_dokument()`: Auftrag + Angebot, aus dem er entstand) als Abzugszeilen ein wie die Auswahl im Formular (#419), unbezahlte nicht. Angebot/Auftrag mit Abschlägen nicht löschbar. `RechnungResponse.abschlaege` (Angebot/Auftrag) bzw. `abschlag_zu_dokument_nr/_typ` (Abschlagsrechnung); Frontend `components/AbschlagAusDokument.tsx` |
| 203 | Issue #604: konten.kontoinhaber VARCHAR(70) – Name wie bei der Bank (Empfängerüberprüfung/Verification of Payee seit 10/2025), gepflegt unter Einstellungen → Konten statt als weiteres Stammdatenfeld. Gilt für Rechnungen über das Konto mit der Rechnungs-IBAN aus `unternehmen.iban` (Abgleich ohne Leerzeichen, `utils/kontoinhaber.py::kontoinhaber_fuer_iban`/`kontoinhaber_von`); die Unternehmens-dicts (absender_snapshot, Live-dicts in rechnungen.py, `mahnwesen._unt_dict`, `pdf_vorlagen._unt_dict`) tragen `kontoinhaber`. `zahlungsempfaenger()` = Kontoinhaber, sonst Firmenname, sonst Vor-/Nachname (bisheriges Verhalten; Snapshots ohne Schlüssel unverändert) – Empfänger im EPC-QR (Vorlage 0, Vorlage 1 inkl. Zeile „Empfänger“ im Zahlungsblock, Mahnung), E-Rechnung BT-85 `AccountName` nur wenn gepflegt, PDF-Fuß „Kontoinhaber: …“ nur wenn gepflegt und ≠ Firmenname. Leeres Feld beim Bearbeiten setzt auf Standard zurück |
| 204 | Issue #606: Datenfix ohne Schemaänderung – `RechnungenPage.tsx` übernahm beim Laden eines Entwurfs ins Formular `abschlag_rechnung_id` nicht; Speichern/Finalisieren aus dem Formular machte die Abzugszeilen einer Schlussrechnung zu normalen Minuspositionen (PDF ohne Summenblock aus #600, E-Rechnung mit negativer Position) und `_synchronisiere_abschlagsverrechnung()` gab die Abschläge wieder frei (`verrechnet_in_rechnung_id` NULL → doppelt verrechenbar, Überzahlungs-Guthaben wieder offen). `main.py::_repariere_abschlag_verknuepfung_606()` erkennt die Zeilen am Text „Abzgl. Abschlagsrechnung <Nr> vom …“ und verknüpft nur eindeutig: Abschlag desselben Kunden, finalisiert, nicht storniert, gerade frei, nur von einer Schlussrechnung referenziert; schließt offene Kundenguthaben des Abschlags wie die Synchronisierung; jede Änderung protokolliert. Beträge unverändert, archivierte Original-PDFs bleiben |
| 205 | Issue #607: anlageverzeichnis.journal_id INTEGER (FK → journal, ON DELETE SET NULL) – Buchung auf einer Anlage-Kategorie, aus der das Gut eingetragen wurde; beim Bearbeiten ohne `journal_id` im Request bleibt sie erhalten (`aktualisieren` prüft `model_fields_set`). Cockpit ließ Anlage-Buchungen weg und kannte keine AfA → z. B. „EDV / Software (Sofortabschreibung)“ fehlte ganz. `cockpit.py` addiert jetzt `anlageverzeichnis.py::afa_je_monat()` (Summe = `_afa_fuer_jahr()`, Sofortabzug im Kaufmonat, linear auf die AfA-Monate des Jahres) als Kategorie „Abschreibungen (AfA)“. `offene_anschaffungen(db, von, bis)`: Anlage-Ausgaben ohne Eintrag (nicht storniert, je Eingangsrechnung einmal; eingetragen = `journal_id`-Verweis, Altbestand über gleiche Anschaffungskosten ± 120 Tage) – in Cockpit- und EÜR-Antwort, Frontend `components/OffeneAnschaffungenHinweis.tsx` mit „Jetzt eintragen“ → `/anlageverzeichnis?aus_journal=<id>`, Vorschlag über `GET /api/anlageverzeichnis/vorschlag/{journal_id}` (Anschaffungskosten wie `euer.py::_anlage_zugang_beitrag`, EDV: ND 1 + afa_sofort) |
| 206 | Nebenfund Issue #502: Guthaben über ein Verrechnungskonto – neue Tabelle `forderung_buchungen` (per create_all; forderung_id CASCADE, journal_id, art entstehung\|aufloesung\|abschlag, betrag) + Systemkategorie „Verrechnungskonto Guthaben“ (Neutral, SKR03 1371 / SKR04 1486 = „Verrechnungskonto Gewinnermittlung § 4 Abs. 3 EStG, nicht ergebniswirksam“, DATEV-Kontenrahmen 2026; seed.py + `_migrate_kategorien()`). Zentral `utils/verrechnungskonto.py`: `guthaben_anlegen()` an allen sechs Entstehungsstellen (Bank-Import `_buche_pfad_a`, `zahlung_bar_erstellen` normal + Split, Mahnung-Zahlung, kundenweite Mahngebühr-Zahlung) bucht den Überschuss neutral vom Zahlungskonto aufs Verrechnungskonto (nur Bank/Bar/Karte/PayPal). Auflösung: `forderung_verrechnen` verknüpft die Verrechnungsbuchung, `forderung_ausbuchen` bucht mit zahlungsart „Verrechnung“ heute statt erneut von der Bank, Rückerstattung im `auto_buchen` (`_rueckerstattung_buchen`) bucht vom Verrechnungskonto zurück aufs Bankkonto und setzt `tx.journal_id`. DATEV (`datev.py`): zahlungsart „Verrechnung“ mit Verknüpfung (oder deren Storno über gruppe_id) bekommt das Verrechnungskonto als Gegenkonto. Nebenfund Abschlag: Überzahlung einer Abschlagsrechnung fehlte in der EÜR (Schlussrechnung zieht den gezahlten Betrag ab, Guthaben wurde nur geschlossen) – `rechnungen.py::_abschlag_ueberschuss_buchen()` bucht sie an allen drei Finalisierungswegen als Einnahme (USt anteilig nach den Sätzen des Abschlags, ohne rechnung_id), `_abschlag_ueberschuss_stornieren()` beim Storno zurück. Kein Backfill: Guthaben ohne Entstehungsbuchung (`Forderung.ueber_verrechnungskonto` = False) laufen auf dem alten Weg (Ausbuchen privat mit Datum/Konto der Zahlung, Rückerstattung ohne Buchung). Ausnahme Verrechnung: ab dem Umbau gebuchte Verrechnungen alter Guthaben bekommen die Verknüpfung art=„altbestand“ und gehen ebenfalls gegen das Verrechnungskonto in den Export, Header `X-Datev-Verrechnung-Nachbuchen(-Belege)` nennt Betrag + ursprüngliche Zahlung (Steuerbüro bucht Bank an 1371 nach); Verrechnungen von vor dem Umbau (ohne Verknüpfung) bleiben übersprungen und gemeldet, damit erneute Exporte gemeldeter Zeiträume stabil bleiben. `PATCH /forderungen/{id}/ausgleichen` (ohne Oberfläche, verknüpfte nicht) in v0.7.17 entfernt |
| 207 | Issue #503: Reverse Charge (§13b) mit privatem Anteil – rechnungen.privatanteil_prozent NUMERIC(5,2) (nur Eingang, 0 < p < 100, 0/leer = keiner; `utils/privatanteil_13b.py::privatanteil_normalisieren`) + journal.privatanteil_zu_id INTEGER (privater Teil → betrieblicher Teil, bewusst ohne FK wie lieferant_id; in der Signatur nur, wenn gesetzt). Steuer voll (§ 13b Abs. 5 UStG), Vorsteuer anteilig: `_erzeuge_vorsteuer_ansprueche` (Soll-Prinzip) mindert vorsteuer_betrag um den privaten Teil; `privatanteil_abspalten()` teilt jede §13b-Ausgabe vor dem ersten flush in betrieblichen Teil (Kategorie wie bisher, Vorsteuer = eigene Steuer) und privaten Teil (Kategorie „Privatentnahme“, ust_sonderfall bleibt, volle anteilige Steuer, vorsteuer 0, rechnung_id/konto_id/gruppe_id wie der betriebliche Teil) – an `zahlung_bar_erstellen` (normal + Split), `bank_import._buche_pfad_a` und `journal.create_eintrag` (`JournalEintragCreate.privatanteil_prozent`). EÜR (`euer.py::_euer_ust_beitraege`): privater §13b-Teil (`ist_privater_13b_teil`) gibt seine Steuer in Zeile 17 (Storno abzüglich), sonst wäre die ans Finanzamt gezahlte Differenz (Zeile 58) Betriebsausgabe; Ergebnis = Wertabgabe-Weg. Gemeinsam: Rechnungsstorno (beide haben rechnung_id), Journal-Storno (`storno_eintrag` storniert das Gegenstück mit, Logik in `_gegenbuchung()`), `update_eintrag` 409 für aufgeteilte Buchungen, `zahlung_korrigieren` → `_zahlung_korrigieren_paar()` (beide stornieren, Gesamtzahlung im Verhältnis des gewählten Teils neu buchen und neu aufteilen). Nebenfund: `zahlung_korrigieren` rechnete bei Reverse Charge (ig_erwerb/13b) die Steuer aus dem neuen Betrag heraus statt additiv (100 € → 84,03 € netto), einfuhr_ust: netto 0. DATEV (`_bu`): betrieblicher Teil BU 94, privater Teil (Privatentnahme an Bank) BU 95 = § 13b ohne Vorsteuerabzug (DATEV-Kontenrahmen 2026 Fußnote 21, Vorschlag Peter1061) – DATEV bucht die Steuer darauf selbst; bei 7 % kein Schlüssel belegt → ohne BU, Header `X-Datev-13b-Privat` nennt die Steuer. `KategorieResponse.ust_sonderfall` neu (Frontend blendet das Feld nur bei §13b-Kategorien ein) |
| 208 | Issue #613: Datenfix ohne Schemaänderung – `forderungen.py::forderung_verrechnen` (Lieferantenguthaben) und `rechnungen.py::gutschrift_verrechnen` (Gutschrift ↔ Rechnung) bauten ihre Journalbuchung selbst und gewährten den Vorsteuerabzug nur nach dem Steuersatz, auch Kleinunternehmern (EÜR-Zeile 57, DATEV BU 9, Betriebsausgabe um die Vorsteuer zu niedrig). Jetzt wie `_erstelle_eintrag` (#397): bei §19 kein Abzug, steuerbefreiung_grund „§19 UStG“, USt-Satz/-Betrag bleiben real. `main.py::_repariere_verrechnung_ku_613()`: bei aktuellem Kleinunternehmer-Status (wie Migration 161) vorsteuerabzug/vorsteuer_betrag → 0 auf Verrechnungsbuchungen (zahlungsart „Verrechnung“, art Ausgabe, Text „Verrechnung Lieferantenguthaben:“ bzw. „Verrechnung Gutschrift … mit Rechnung …“/„Verrechnung Rechnung … mit Gutschrift …“) samt ihren Stornos (gruppe_id), Beträge unverändert, jede Änderung protokolliert; Signaturen zieht `_migrate_signaturen()` beim Start nach |
| 209 | Issue #626 (Isabel): Datenfix ohne Schemaänderung – `artikel.py::_naechste_artikelnummer()` und der CSV-Import (`datenmigration.py::_naechste_nummer`) ersetzten im Nummernkreis-Format nur die `#`, Datums-Platzhalter blieben wörtlich („ART-YYYY-####“ → „ART-YYYY-0004“, Vorschau zeigte richtig ART-2026-0004); beide nutzen jetzt `utils/belegnummer.py::belegnr_aus_format()`. `main.py::_repariere_artikelnummern_626()`: Artikel, deren Nummer genau dem aktuellen Format mit unersetzten Platzhaltern entspricht, bekommen das Anlagedatum (`erstellt_am`) eingesetzt; bei Kollision bleibt die alte Nummer (Artikel nicht versiegelt, kein Änderungsprotokoll). Ohne Migration: Spalte „Art.-Nr.“ in beiden PDF-Vorlagen 20 → 22 mm, lange Nummern mit kleinerer Schrift bis 7 pt (`RechnungPDFBase._art_nr_zelle`/`_art_nr_groesse`, auch in der Höhenberechnung), erst danach Umbruch |
| 210 | Issue #627 (Isabel): Kategorie „Fahrtkosten Privat-PKW (0,10 €/km)“ → „Fahrtkosten Privat-PKW (km-Pauschale)“ – der Betrag im Namen galt nur für die EKS (B6_5, 0,10 €/km), EÜR/Journal rechnen 0,30 €/km. Name/Texte als Konstanten in `seed.py` (`FAHRTKOSTEN_PKW_*`); Beschreibung nennt beide Sätze und steht jetzt auch in `STANDARD_KATEGORIEN`/`neue`-Liste (frische DBs hatten keine, Migration 35 läuft dort nicht). `main.py::_benenne_fahrtkosten_pkw_627()`: umbenennen nur bei Standardname (auch ganz alter „Fahrtkosten (km-Pauschale)“) und freiem Zielnamen, Beschreibung nur wo leer oder alter Standardtext; Umbenennungsliste in `_migrate_kategorien()` zielt auf den neuen Namen. Buchungen hängen an der Kategorie-ID, Signatur enthält nur die ID |
| 211 | Issue #630 (Isabel): kunden.webseite + lieferanten.webseite VARCHAR(200). `schemas.py::_webseite_normalisieren()` (trim, leer → None); `update_kunde`/`update_lieferant` übernehmen `webseite` auch als None, wenn es im Request steht (`model_fields_set`) – sonst verwarf `exclude_none` das Leeren, Frontend schickt dafür "" mit. Anzeige in der Detailansicht über `components/WebseiteLink.tsx` (`webseiteUrl()`: nur http(s), sonst https:// davor). In DSGVO-Auskunft (JSON/PDF) und `_PERSONENFELDER_KUNDE` (Anonymisieren); Lieferant wird beim Anonymisieren ohnehin gelöscht. Nicht im CSV-Import |
| 212 | Issue #634 (Zaphode): Datenfix ohne Schemaänderung – `wiederkehrend.py::_erstelle_entwurf()` rechnete noch wie vor #332 und speicherte `rechnungspositionen.ust_betrag`/`.brutto` als Stückpreis statt Positionssumme (Rechnungssummen stimmten, weil dort × Menge). Die E-Rechnung (`zugferd.py`: Zeilensumme = brutto − ust_betrag, Einzelpreis = Zeilensumme / Menge) zeigte bei 12 × 1,10 € dadurch 1,10 € Summe und 0,09 € Einzelpreis; betraf auch alle anderen Leser der Positionssumme (Gutschrift, Ersatzrechnung, Verkaufshistorie). Generator nutzt jetzt `rechnungen.py::_neu_berechnen()`. `main.py::_repariere_vorlagen_positionen_634()`: Rechnungen mit vorlage_id, deren Positions-Brutto-Summe nicht zum Rechnungsbetrag passt, Brutto × Menge aber schon (± 1 Cent) → ust_betrag/brutto je Position × Menge; Rechnungssummen unverändert, jede Änderung protokolliert |
| 213 | Issue #635 (Markus): mahnungen.weitere_offene TEXT (JSON: rechnungsnummer, offener_betrag, bezeichnung, gemahnt_am) – beim Anlegen festgehaltener Hinweis im Mahnungs-PDF auf weitere, bereits per versendeter Mahnung angemahnte offene Rechnungen des Kunden (`mahnwesen.py::_weitere_offene()`, nicht in der Summe; Altbestand ohne Wert = kein Hinweis). Ohne Migration: `mahnwesen_einstellungen.konsolidiert_ab_stufe = 0` = „nie zusammenfassen“ (`_einzeln()`/`_zusammenfassen()`): jede Rechnung läuft ihre Stufen einzeln, `kunden_uebersicht` meldet je Rechnung `faellige_stufe` + `zahlungserinnerung_faellig` auch für Stufen > 1, kein `aktionsfaellig` auf Kundenebene; `_berechne_mahnung` ohne Stufe zählt nur die eigene; Gebühren-/Zinsübernahme (`_offene_gebuehr_vorperioden()`) nur aus Mahnungen derselben Rechnung plus Mahnungen, deren Rechnungen alle bezahlt sind; Automatik übergibt die Stufe der Rechnung |
| 214 | Issue #633 (ZeroIchiro): kunden.zahlungsziel_tage INTEGER (NULL = Unternehmens-Standard, 0 = sofort fällig, 0–365). `rechnungen.py::kunden_zahlungsziel()` hat Vorrang vor `standard_zahlungsziel` in `_faelligkeit_vorgabe()` (Sammelrechnung aus Lieferscheinen), Proforma-Anlage, Ersatzrechnung, Abschlag aus Dokument, Rechnung/Proforma aus Angebot, Rechnung aus Auftrag; wiederkehrend: Vorlage → Kunde → Standard. `update_kunde` übernimmt das Feld auch als None (`model_fields_set`). Frontend: Rechnungsformular rechnet die Fälligkeit mit dem Ziel des gewählten Kunden; Kundenformular zeigt Standard-Zahlungsziel/-Skonto als Platzhalter. Nicht: ProformaPage-Formular (setzt die Fälligkeit nur einmal aus dem Standard), CSV-Import |
| 215 | Issue #617 (wonsen): Aufteilung einer Ausgabe auf eine zweite Kategorie, verallgemeinert aus #503 (noch unveröffentlicht). `rechnungen.privatanteil_prozent` → `aufteilung_prozent` (RENAME COLUMN) + `aufteilung_kategorie_id` INTEGER (NULL = Privatentnahme, bewusst ohne ForeignKey – ein zweiter Pfad nach `kategorien` machte `Rechnung.kategorie` mehrdeutig); `kategorien.aufteilung_prozent` + `aufteilung_kategorie_id` = Voreinstellung (`PATCH /kategorien/{id}/aufteilung`, auch Systemkategorien; Frontend füllt sie über `components/AufteilungFeld.tsx::useAufteilungVorgabe` vor). `utils/privatanteil_13b.py` → `utils/aufteilung.py`: `aufteilung_abspalten()` teilt jetzt jede Ausgabe (nicht nur §13b) an allen bisherigen Stellen (Bar/Bank normal + Split, Bank-Import Pfad A, Journal); Teil mit Zielkategorie, gleichem Satz/Sonderfall, Vorsteuer: Privat → 0 (ohne §13b auch kein USt-Konto), sonst `_berechne_vorsteuer` der Zielkategorie; Verknüpfung weiter über `journal.privatanteil_zu_id` (Name bleibt, steht in der Signatur). Soll-Prinzip: `vorsteuer_nach_aufteilung()` in `_erzeuge_vorsteuer_ansprueche`. `_zahlung_korrigieren_paar` bucht normale Ausgaben mit enthaltener Steuer neu (vorher nur additiv/§13b) und behält die Zielkategorie. Zielkategorie nur Aufwand/Anlage/Privat; als Ziel einer Rechnung nicht löschbar, Voreinstellungen anderer Kategorien darauf entfallen beim Löschen. Feld „Aufteilen“ nur bei §13b, Kategorie mit Voreinstellung oder gespeichertem Wert. Buchungsvorlagen (direkt) übernehmen seit v0.7.17 die Voreinstellung der Kategorie in `buche_vorlage()`; Schnellbuchungen/Beleg-Vorlagen laufen übers normale Formular. Nicht: Skonto-Eintrag (bleibt beim Hauptteil) |
| 216 | Issue #617: Voreinstellung ab Werk „Bewirtungskosten“ → 30 % auf „Bewirtungskosten (nicht abzugsfähig)“ (§ 4 Abs. 5 Nr. 2 EStG), nur wo noch keine Voreinstellung steht; Neuinstallation über `seed.py::seed_kategorien()` (nur wenn „Bewirtungskosten“ gerade angelegt wird, sonst käme eine entfernte Voreinstellung bei jedem Start wieder; Namen als Konstanten `BEWIRTUNG_*`). Ohne Migration (Nebenfund): EÜR Zeile 63 hat im Vordruck zwei Felder, „nicht abziehbar“ Kz 165 (nachrichtlich) und „abziehbar“ Kz 175 (in der Summe) – bisher zählte auch „Bewirtungskosten (nicht abzugsfähig)“ in Zeile 63 und minderte den Gewinn. `euer.py::_ist_bewirtung_nicht_abziehbar()` nimmt diese Buchungen aus Zeile 63, Summe und Aufschlüsselung, `bewirtung_nicht_abziehbar` + `zeile_bewirtung` in der Antwort, Anzeige als graue Zeile unter Zeile 63 (Bildschirm und PDF). Wirkt rückwirkend auf alle Jahre. Cockpit/GuV unverändert (dort Aufwand) |
| 217 | Nebenfund Issue #629 (Isabel): kunden.mobil + lieferanten.mobil VARCHAR(50) – zweite Rufnummer neben `telefon` (bleibt unverändert, Bestandsnummern werden nicht verschoben). Leeren wird gespeichert (Validator wie webseite, Update übernimmt `mobil` aus `model_fields_set`, Frontend schickt ""; Nebenfund: gilt jetzt auch für telefon, das sich bisher nicht leeren ließ). Formular: Mobil neben Webseite, Detailansicht als tel:-Link (Kunde) bzw. Text (Lieferant); DSGVO-Auskunft (JSON/PDF), Anonymisieren (`_PERSONENFELDER_KUNDE`), GoBD-Export Kunden/Lieferanten (Spalte „Mobil“ nach „Telefon“). Nicht im CSV-Import |
| 218 | PR #638 (macer-projects): bank_transaktionen.notiz TEXT – freie Notiz je Bank-Transaktion (z. B. was gekauft wurde, bevor die Rechnung da ist). `PATCH /bank-import/transaktion/{id}` übernimmt nur Felder aus `model_fields_set`; nur `notiz` gesendet → Klassifizierung und `user_ueberschrieben` bleiben unberührt, leer = NULL. Frontend: Link „Notiz“ in der Aktionszeile, vorhandene Notiz als graue Zeile unter dem Verwendungszweck (Klick = bearbeiten), Suche findet Notizen. Tabelle bewusst ohne feste Spaltenbreiten (wie vorher). Im PR als 208 bzw. 215 nummeriert, beim Merge auf 218 verschoben |
| 219 | Issue #647 Stufe 1: helloCash-Kasse anbinden – unternehmen.hellocash_aktiv BOOLEAN NOT NULL DEFAULT 0 (Opt-in, Einstellungen → Unternehmen → Funktionen, Abschnitt „Kassensystem“), hellocash_token TEXT (nur Marker, Wert im Schlüsselbund über `utils/geheimnisse.py`, Feld in `FELDER`, `GeheimnisEingabe`, Response `hellocash_token_gesetzt`), hellocash_zuordnung TEXT (JSON {helloCash-Zahlungsart: konto_id}, Validator in `UnternehmenBase`). Ohne Migration: Kontoart `kasse` (Kassensystem neben der Barkasse; kein IBAN, nie Standardkonto, im Bank-Import ausgeblendet, im Kontoformular nur mit Opt-in wählbar), DATEV-Vorschlag „Nebenkasse 1/2“ SKR03 1010/1020, SKR04 1610/1620 (`utils/datev_konten.py::KASSENKONTEN`, auch beim Kontenrahmenwechsel), Zahlungsart `Kasse` im DATEV-Export mit `konto_id` → Kontonummer, sonst 1010/1610. `utils/hellocash.py` (urllib, Bearer-Token, Fehler als `HelloCashFehler`), `POST /api/hellocash/test` (Zahlungsarten + Kassensaldo). Nebenfund: DATEV-Standard für Bar unter SKR04 war 1000 (Roh-, Hilfs- und Betriebsstoffe) statt 1600 |
| 220 | PR #640 (macer-projects): unternehmen.adressvorschlaege_aktiv BOOLEAN NOT NULL DEFAULT 0 – Adressvorschläge beim Tippen (Straße, PLZ, Ort) im Kunden- und Lieferantenformular inkl. Schnellanlegen, Opt-in unter Einstellungen → Unternehmen → Funktionen. Quelle: OpenPLZ API (openplzapi.org, STÜBER SYSTEMS GmbH Berlin; Hosting Hetzner/Strato, CDN Cloudflare), Abfrage direkt aus dem Frontend (`utils/openplz.ts`, `components/PlzOrtAutocomplete.tsx`, CSP `connect-src` um https://openplzapi.org erweitert); übertragen werden nur PLZ, Ort, Straßenteile. Ort-zu-PLZ-Prüfung nur als Hinweis (gelber Rahmen), Speichern bleibt möglich; Straße wird nicht geprüft. Nebenbei: Archivdatei `claude.md` gelöscht (kollidierte unter Windows/macOS mit `CLAUDE.md`). Im PR als 219 nummeriert, beim Merge auf 220 verschoben |

### `_backup_datenbank()`
- `sqlite3.connect().backup()` – WAL-sicher, konsistentes Snapshot
- Ziel: `~/.local/share/RechnungsFee/backups/rechnungsfee_YYYYMMDD_HHMMSS.db`
- Rotation: max. 5 Backups, älteste werden automatisch gelöscht

## App-Versionierung & Release-Prozess

Version kommt aus Git-Tag – **nie manuell** in `package.json` ändern.

### Checkliste vor jedem Release (PFLICHT)

Bevor Tag gesetzt und gepusht wird:

1. **`src/frontend/src/data/changelog.ts`** – neuen Versionsblock ganz oben eintragen  
   (alle `neu` / `verbesserung` / `fix` seit dem letzten Tag)
2. **`docs/ROADMAP.md`** – erledigte Items abhaken, neue Stufen ergänzen
3. **`CLAUDE.md`** – `SCHEMA_VERSION` und Versionstabelle aktuell?
4. Commit dieser Dateien → dann Tag setzen

### Setup-Wizard testen (PFLICHT bei Änderungen an diesen Bereichen)

Wurde in diesem Release etwas an **`konten`**, **`unternehmen`** oder **`kassenbestand`** geändert  
(Schema, API-Endpoint, Pydantic-Schema, Frontend-Formular)?  
→ Setup-Wizard einmal komplett mit **leerer Datenbank** durchlaufen und prüfen, ob Schritt 4 („Einrichtung abschließen") fehlerfrei durchläuft.

Hintergrund: Der Wizard ist der einzige Weg, wie diese drei Tabellen beim Erststart befüllt werden.  
Fehler dort fallen in Tests nicht auf und treffen nur Neu-Installationen (Issue #102).

### Branches: `main` (0.7.x), `release/0.8.0` (Barrierefreiheit/Redesign), `release/0.9.0` (REST-API)

Seit 2026-10-19 gibt es mehrere Entwicklungslinien (seit 2026-11-29 drei):

| Branch | Inhalt | Lokal |
|-------|--------|-------|
| `main` | 0.7.x – Fehlerbehebungen und kleinere Funktionen, normale Releases | `~/projekte/RechnungsFee` |
| `release/0.8.0` | v0.8.0 – Barrierefreiheit & Tastatur (Meilenstein „v0.8.0“, Sammel-Issue #455), dazu das Redesign auf shadcn/ui von cvreyher (#614) | Worktree `~/projekte/RechnungsFee-0.8` |
| `release/0.9.0` | v0.9.0 – öffentliche REST-API (#513), danach MCP-Server (#429) und Konnektoren; von `main` abgezweigt (braucht das Redesign nicht) | Worktree `~/projekte/RechnungsFee-0.9` |

`release/0.9.0`: zuerst nur Backend (neue Dateien unter `api/v1/`, bestehende Endpunkte nicht umbauen), Oberflächen-Teile (Token-Verwaltung, „Entwürfe prüfen“) erst nach dem Merge des Redesigns. Nach jedem 0.7.x-Release `main` auch in `release/0.9.0` mergen; nach dem 0.8.0-Release `main` (mit 0.8) in `release/0.9.0`. Migrationen: `main` vor 0.8 vor 0.9 – 0.9-Migrationen beim Merge hinten anstellen.

- Barrierefreiheits-PRs (auch von Mitwirkenden) gehen gegen `release/0.8.0`, **nicht** gegen `main`.
- Nach jedem 0.7.x-Release `main` in `release/0.8.0` mergen, damit der Zweig aktuell bleibt
  (Migrationsnummern beachten: neue Migrationen auf `main` haben Vorrang, 0.8-Migrationen danach).
- Zu v0.8.0 wird `release/0.8.0` einmal in `main` gemergt, dann normal releast (Tag auf `main`).
- CI (`ci.yml`) läuft für `main` und `release/**`.

### Neues Release erstellen
```bash
git tag v0.x.y
git push origin main   # erst Commits pushen!
git push --tags        # dann Tag → löst GitHub Actions aus
```

**Wichtig:** Tag erst pushen nachdem alle Commits auf `origin/main` sind –
sonst findet GitHub Actions die Workflow-Datei nicht.

### GitHub Actions (`.github/workflows/build.yml`)
- Trigger: `push tags v*`
- Matrix: Ubuntu 22.04 (AppImage) + Windows (NSIS) + macOS arm64 (DMG, unsigned) – nur Apple Silicon, kein Intel-Mac-Build
- Python 3.14 (`setup-python` mit `'3.14'` → jeweils neueste 3.14.x); 3.12 hat für Windows/macOS keine Sicherheits-Builds mehr (blieb dort auf 3.12.10)
- Sidecar: PyInstaller (Linux/macOS: `build-sidecar.sh`, Windows: `build-sidecar.ps1`)
- Signierung: `TAURI_SIGNING_PRIVATE_KEY` + `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` als GitHub Secrets
- macOS: kein Apple-Zertifikat → Gatekeeper-Bypass per Rechtsklick→Öffnen oder `xattr -cr`
- Ergebnis: Release mit `.AppImage`, `_x64-setup.exe`, `.dmg` (arm64), `latest.json`
- Veröffentlichung läuft automatisch (`draft: false`) – der Updater ist direkt nach erfolgreichem Build aktiv, kein manueller Freigabe-Schritt nötig
- Job `deploy-web` (nach `release-notes`) triggert automatisch `website.yml --ref web`, sobald `PAGES_TOKEN`-Secret gesetzt ist – die Website aktualisiert sich also von selbst
- Trotzdem nach jedem Release kurz verifizieren: `gh release view vX.Y.Z` (Status + Notes) und `gh run list --workflow=website.yml` (Website-Deploy erfolgreich?)

### Release-Notes Download-Tabelle – echte Dateinamen (Tauri-Namensschema)
```markdown
| 🪟 **Windows** (x64) | [⬇ RechnungsFee_X.X.X_x64-setup.exe](.../RechnungsFee_X.X.X_x64-setup.exe) |
| 🐧 **Linux** (x86_64, versioniert) | [⬇ RechnungsFee_X.X.X_amd64.AppImage](.../RechnungsFee_X.X.X_amd64.AppImage) |
| 🐧 **Linux** (x86_64, via install.sh) | [⬇ RechnungsFee_amd64.AppImage](.../RechnungsFee_amd64.AppImage) |
| 🐧 **Linux** Installer | [⬇ install-linux.sh](.../install-linux.sh) |
| 🍎 **macOS** (Apple Silicon, versioniert) | [⬇ RechnungsFee_X.X.X_aarch64.dmg](.../RechnungsFee_X.X.X_aarch64.dmg) |
| 🍎 **macOS** (Apple Silicon) | [⬇ RechnungsFee_aarch64.dmg](.../RechnungsFee_aarch64.dmg) |
```
Tauri verwendet Unterstriche und `amd64`/`aarch64` (nicht Bindestriche/`x86_64`). Installer heißt `install-linux.sh`.
macOS: kein Apple-Zertifikat → Hinweis `xattr -cr` in Release-Notes ergänzen.

**Release-Notes Pflicht-Abschnitte nach Download-Tabelle:**
```markdown
> 🪟 **Windows – Smart App Control:** RechnungsFee ist noch nicht mit einem Code-Signing-Zertifikat signiert. Ist auf deinem PC „Smart App Control“ eingeschaltet (häufig bei neu eingerichtetem Windows 11), wird RechnungsFee blockiert. Einzelne Apps lassen sich dort nicht freigeben, derzeit hilft nur, Smart App Control auszuschalten. Mit aktuellen Windows-Updates lässt es sich später in der Windows-Sicherheit wieder einschalten, ohne Windows neu zu installieren (Ausnahme: abgeschaltete optionale Diagnosedaten). Details: [Wiki → Erste Schritte](https://github.com/nicolettas-muggelbude/RechnungsFee/wiki/Erste-Schritte#smart-app-control-blockiert-rechnungsfee)

> 🐧 **Linux:** `install-linux.sh` lädt die App nicht selbst herunter – zusätzlich die AppImage in denselben Ordner legen (empfohlen: die neutrale `RechnungsFee_amd64.AppImage`, bleibt bei Updates gleich benannt). Dann `bash install-linux.sh` ausführen (kein `chmod +x` nötig – weder für das Skript noch die AppImage, das macht `install-linux.sh` selbst).

> 🍎 **macOS:** Nicht signiert – beim ersten Start Rechtsklick → Öffnen, oder:
> `xattr -cr RechnungsFee_X.X.X_aarch64.dmg`

> 🔍 **OCR für gescannte Belege & Kassenbons** (Tesseract OCR):
> - 🪟 Windows: automatisch durch den Installer
> - 🐧 Linux: wird vom `install-linux.sh`-Skript angeboten; manuell: `sudo apt install tesseract-ocr tesseract-ocr-deu`
> - 🍎 macOS: `brew install tesseract tesseract-lang`
>
> Ohne Tesseract zeigt RechnungsFee einen Installationshinweis sobald ein gescannter Beleg importiert wird.
```

### Tauri Updater (`tauri-plugin-updater`)
- Signing-Key lokal: `~/.tauri/rechnungsfee.key` (privat, nie committen!)
- Public Key in `src-tauri/tauri.conf.json` unter `plugins.updater.pubkey`
- Endpoint: GitHub Releases `latest.json`
- Frontend: `useUpdateCheck`-Hook + grünes Banner in `InfoPage`
- Key neu generieren: `npx tauri signer generate -w ~/.tauri/rechnungsfee.key`

## GoBD-Schutz
- `_migrate_kategorien()` und `_migrate_signaturen()` laufen bei **jedem** Start (idempotent)
- `_setup_gobd_triggers()` schützt `immutable=1`-Einträge auf DB-Ebene
- Trigger werden vor `_migrate_signaturen()` temporär entfernt und danach neu gesetzt

### Änderungsprotokoll bei Migrationen auf versiegelte Zeilen (Issue #385)

Ändert eine künftige Migration ein Feld auf einer bereits immutable Zeile (`journal`,
`vorsteuer_ansprueche`, `tagesabschluesse`) – z. B. ein weiterer Datenfix nach dem Muster von
Issue #132 – **immer** `protokolliere_aenderung()` aus `utils/aenderungsprotokoll.py` pro
geänderter Zeile aufrufen (funktioniert mit roher `Connection` und mit ORM-`Session`):

```python
from utils.aenderungsprotokoll import protokolliere_aenderung

protokolliere_aenderung(
    db, tabelle="journal", datensatz_id=e.id, feld="kategorie_id",
    alter_wert=None, neuer_wert=neue_kat_id,
    migration_version=SCHEMA_VERSION,
    grund="Issue #NNN: kurze Begründung des Datenfix",
)
```

Ohne diesen Eintrag lässt sich bei einer Betriebsprüfung nicht mehr nachweisen, dass ein
Eingriff auf eine signierte Zeile ein dokumentierter Software-Fix war und keine nachträgliche
Manipulation. Die Tabelle selbst ist GoBD-geschützt (`protect_aenderungsprotokoll_update/_delete`
in `_setup_gobd_triggers()`) und wird im GoBD-Export als `aenderungsprotokoll.csv` mitgeliefert.
Deckt **nicht** normale Nutzerkorrekturen ab – die laufen über den Storno-Weg.
