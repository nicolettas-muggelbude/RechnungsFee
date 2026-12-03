<div align="center">
  <img src="src/frontend/public/logo.svg" alt="RechnungsFee Logo" width="80"/>
  <br/>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme-title-dark.svg"/>
    <img src="assets/readme-title.svg" alt="RechnungsFee" height="36"/>
  </picture>
</div>

# 🤝 Beitragen zu RechnungsFee

Vielen Dank für dein Interesse an RechnungsFee! Wir freuen uns über jeden Beitrag aus der Community.

---

## 📋 Inhaltsverzeichnis

- [Code of Conduct](#code-of-conduct)
- [Was in RechnungsFee passt](#-was-in-rechnungsfee-passt)
- [Wie kann ich beitragen?](#wie-kann-ich-beitragen)
  - [Feedback & Ideen](#-feedback--ideen)
  - [Bugs melden](#-bugs-melden)
  - [Feature Requests](#-feature-requests)
  - [Code beitragen](#-code-beitragen)
  - [Dokumentation verbessern](#-dokumentation-verbessern)
  - [Bank-CSV Format beitragen](#-bank-csv-format-beitragen)
- [Entwicklungsumgebung einrichten](#-entwicklungsumgebung-einrichten)
- [Pull Requests](#pull-requests)
- [Coding Standards](#coding-standards)
- [Design Language](#design-language)
- [Commit-Nachrichten](#commit-nachrichten)
- [Fragen & Support](#fragen--support)

---

## 📜 Code of Conduct

Wir verpflichten uns zu einem offenen und einladenden Umfeld für alle, unabhängig von:
- Erfahrungslevel
- Geschlecht, Geschlechtsidentität und -ausdruck
- Sexueller Orientierung
- Behinderung
- Aussehen, Körpergröße, Ethnizität
- Alter, Religion

### Erwartetes Verhalten

✅ Respektvoll und konstruktiv kommunizieren
✅ Unterschiedliche Meinungen akzeptieren
✅ Konstruktive Kritik geben und annehmen
✅ Fokus auf das Beste für die Community

### Unerwünschtes Verhalten

❌ Belästigung, Diskriminierung oder Beleidigungen
❌ Trolling, beleidigende Kommentare
❌ Persönliche oder politische Angriffe
❌ Veröffentlichung privater Informationen ohne Erlaubnis

---

## 🧭 Was in RechnungsFee passt

RechnungsFee ist unter der Haube recht umfangreich. In der Anwendung soll davon aber möglichst wenig auffallen: Wer eine Funktion braucht, findet sie, alle anderen sehen sie nicht. RechnungsFee will keine „eierlegende Wollmilchsau“ sein, sondern eine übersichtliche Fakturierung und Buchhaltung für Freiberufler, Selbstständige und kleine Unternehmen.

Daran messen wir neue Funktionen:

- **Klarer Zweck:** Eine Funktion löst ein konkretes Problem bei der Fakturierung, der Buchhaltung oder den Meldungen ans Finanzamt. „Wäre auch nett“ reicht nicht.
- **Unauffällig:** Neue Funktionen sind standardmäßig aus und werden unter Einstellungen → Unternehmen → Funktionen eingeschaltet. Erst dann erscheinen Menüpunkte, Felder oder Hinweise.
- **Bestehendes bleibt:** Was heute funktioniert und genutzt wird, ändern wir nicht nebenbei, auch nicht zum Aufräumen von Auswahllisten.
- **Keine Steuerberatung:** RechnungsFee bucht und rechnet nach festen Regeln. Tipps, was man noch absetzen könnte, oder Optimierungsvorschläge gehören nicht hinein. Für deren Richtigkeit könnten wir nicht einstehen.
- **Keine fremden Dienste ohne Zustimmung:** Daten verlassen den Rechner nur, wenn der Nutzer das ausdrücklich eingeschaltet hat.

**Größere Funktionen bitte vorher absprechen.** Öffne zuerst ein Issue und beschreib, für wen die Funktion gedacht ist und wie der Ablauf im Alltag aussieht. So klären wir vorab, ob und in welcher Form sie passt, und deine Arbeit ist nicht umsonst. Fehlerbehebungen und kleine Verbesserungen kannst du jederzeit direkt als Pull Request schicken.

---

## 🚀 Wie kann ich beitragen?

### 💬 Feedback & Ideen

- Öffne eine [Discussion](https://github.com/nicolettas-muggelbude/RechnungsFee/discussions) für neue Ideen
- Kommentiere zu bestehenden Features in Issues
- Teile deine Erfahrungen als Freiberufler/Selbstständiger

### 🐛 Bugs melden

Wenn du einen Bug findest:

1. **Prüfe** ob der Bug bereits gemeldet wurde (Issues durchsuchen)
2. **Öffne** ein neues Issue mit:
   - Beschreibung des Problems
   - Schritte zur Reproduktion
   - Erwartetes vs. tatsächliches Verhalten
   - Screenshots (wenn hilfreich)
   - System-Info: RechnungsFee-Version, Betriebssystem, Installationsart (Installer, AppImage, `install-linux.sh`, DMG)
   - bei Fehlern im Hintergrund gern die Logdatei `logs/backend.log` aus deinem Profilordner (siehe [Datenpfade](#datenpfade))

### ✨ Feature Requests

Feature-Wünsche sind willkommen! Bitte:

1. Prüfe ob das Feature bereits vorgeschlagen wurde
2. Öffne ein Issue mit Label `enhancement`
3. Beschreibe:
   - **Was** soll das Feature tun?
   - **Warum** ist es nützlich?
   - **Wie** könnte es umgesetzt werden? (optional)

### 💻 Code beitragen

0. **Größere Funktion?** Erst ein Issue öffnen und abstimmen (siehe [Was in RechnungsFee passt](#-was-in-rechnungsfee-passt))
1. **Fork** das Repository
2. **Clone** deinen Fork: `git clone https://github.com/DEIN-NAME/RechnungsFee.git`
3. **Branch** vom passenden Basis-Branch erstellen (siehe [Branches](#-branches)), z. B.:
   `git checkout -b feature/dein-feature-name origin/main`
4. **Entwickeln** und testen
5. **Commit** mit aussagekräftiger Nachricht
6. **Push** zu deinem Fork: `git push origin feature/dein-feature-name`
7. **Pull Request** gegen denselben Basis-Branch öffnen

### 🌿 Branches

| Branch | Inhalt | PRs für … |
|--------|--------|-----------|
| `main` | 0.7.x – laufende Version | Fehlerbehebungen, kleinere Funktionen |
| `release/0.8.0` | v0.8.0 | Barrierefreiheit, Tastatursteuerung, neues Design (#455, #614) |
| `release/0.9.0` | v0.9.0 | öffentliche REST-API, MCP-Server, Konnektoren (#513, #429) |

Unsicher, wohin dein Beitrag gehört? Frag einfach im Issue nach.

### 📖 Dokumentation verbessern

Doku-Verbesserungen sind genauso wichtig wie Code!

- Tippfehler korrigieren
- Erklärungen verbessern
- Beispiele hinzufügen
- Übersetzungen (später)

### 🏦 Bank-CSV Format beitragen

Deine Bank wird noch nicht unterstützt? **Du kannst helfen!**

RechnungsFee wird Bank-CSVs verschiedener Banken importieren können. Jede Bank hat ihr eigenes Format - um alle zu unterstützen, brauchen wir anonymisierte Beispiel-CSVs.

#### Schritt 1: CSV exportieren

1. Logge dich in dein **Online-Banking** ein
2. Gehe zu **Kontoumsätze** oder **Transaktionen**
3. Wähle **Export** → **CSV** (oder ähnlich)
4. Wähle einen Zeitraum (z.B. **1 Monat** mit 10-20 Transaktionen)
5. **Speichere** die CSV-Datei

#### Schritt 2: Anonymisieren (WICHTIG!)

**⚠️ Teile NIE echte Bank-Daten!**

Ersetze sensible Informationen:

**❌ NICHT teilen:**
- **Kontonummer / IBAN** → Ersetze durch `DE89370400440532013000`
- **Namen** (Auftraggeber/Empfänger) → Ersetze durch `Max Mustermann`, `Firma GmbH`
- **Sensible Verwendungszwecke** → Ersetze durch allgemeine Beschreibungen
  - `Arztrechnung Dr. Med. XY` → `Arztrechnung`
  - `Miete Musterstraße 123` → `Miete`
  - `Kredit 123456` → `Kredittilgung`
- **BIC** (optional) → Ersetze durch `COBADEFFXXX`

**Optional anonymisieren:**
- **Beträge** → Runde auf runde Zahlen (`1.234,56` → `1.000,00`)

**✅ BEHALTEN (nicht ändern!):**
- **Header-Zeile** (Spaltenköpfe) - Muss original bleiben!
- **Trennzeichen** (Semikolon, Komma, etc.)
- **Anführungszeichen** (`"` oder `'`)
- **Datumsformat** (`DD.MM.YYYY`, `YYYY-MM-DD`, etc.)
- **Dezimaltrennzeichen** (Komma oder Punkt)
- **Währungskürzel** (`EUR`, `USD`, etc.)
- **CSV-Struktur** (Anzahl Spalten, Zeilenumbrüche)

**Beispiel - Vorher (NICHT TEILEN!):**
```csv
Datum;Partner;Verwendungszweck;Betrag
01.12.2025;Schmidt, Peter;Miete Musterstr. 42;-850,00
05.12.2025;Dr. Med. Müller;Arztrechnung 2025-001;-120,00
```

**Beispiel - Nachher (OK zum Teilen):**
```csv
Datum;Partner;Verwendungszweck;Betrag
01.12.2025;Mustermann, Max;Miete;-850,00
05.12.2025;Arztpraxis;Arztrechnung;-120,00
```

#### Schritt 3: Einreichen

1. **Erstelle** ein [GitHub Issue](https://github.com/nicolettas-muggelbude/RechnungsFee/issues/new?template=bank-csv-format.md) (verwende Template "Bank-CSV Format einreichen")
2. **Fülle** die Felder aus:
   - Bankname (z.B. "Sparkasse Musterstadt")
   - CSV-Format-Details (Trennzeichen, Encoding, Datumsformat)
   - Spaltenköpfe (in Reihenfolge)
3. **Hänge** die anonymisierte CSV-Datei an
4. **Fertig!** Wir prüfen und fügen sie zu `vorlagen/bank-csv/` hinzu

**Checkliste vor dem Einreichen:**
- [ ] CSV ist vollständig anonymisiert (keine echten IBANs, Namen, etc.)
- [ ] Header-Zeile ist unverändert (original Spaltenköpfe)
- [ ] CSV-Struktur ist unverändert (Trennzeichen, Format)
- [ ] 10-20 Beispielzeilen vorhanden (nicht zu wenige, nicht zu viele)
- [ ] GitHub Issue mit [Template](https://github.com/nicolettas-muggelbude/RechnungsFee/issues/new?template=bank-csv-format.md) erstellt

**Weitere Infos:**
- [vorlagen/bank-csv/TEMPLATE.md](vorlagen/bank-csv/TEMPLATE.md) - Detaillierte Anonymisierungs-Anleitung
- [vorlagen/bank-csv/README.md](vorlagen/bank-csv/README.md) - Übersicht unterstützter Banken

**🙏 Danke für deinen Beitrag!** Jede Bank-CSV hilft RechnungsFee für alle besser zu machen!

---

## 🛠️ Entwicklungsumgebung einrichten

### Voraussetzungen

- **Python 3.12+** (Releases werden mit 3.14 gebaut)
- **Node.js 22.12+** (Vite 8)
- **Git**
- **Rust + Cargo** und die Tauri-Systempakete – nur für die Desktop-App, nicht für die Entwicklung im Browser. Unter Debian/Ubuntu:
  ```bash
  sudo apt install libwebkit2gtk-4.1-dev build-essential curl wget file libssl-dev \
    libayatana-appindicator3-dev librsvg2-dev
  ```
  Andere Systeme: [Tauri-Docs](https://tauri.app/start/prerequisites/)
- optional: **Tesseract OCR** für gescannte Belege (`sudo apt install tesseract-ocr tesseract-ocr-deu`)

### Einmalig einrichten

```bash
git clone https://github.com/nicolettas-muggelbude/RechnungsFee.git
cd RechnungsFee

# Backend
cd src/backend
python3 -m venv .venv
source .venv/bin/activate             # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt   # enthält requirements.txt + pytest

# Frontend
cd ../frontend
npm install

# Tauri-CLI (Repo-Wurzel, nur für die Desktop-App)
cd ../..
npm install
```

### Starten

**Schnellstart (empfohlen):** `scripts/dev-start.sh` startet Backend und Frontend mit einem Sitzungstoken – genau wie im Release – und beendet das Backend bei Strg+C mit:

```bash
scripts/dev-start.sh             # Backend + Frontend im Browser (http://localhost:5173)
scripts/dev-start.sh --tauri     # Backend + Desktop-Fenster
scripts/dev-start.sh --backend   # nur Backend, gibt das Token für curl-Tests aus
```

Für die fish-Shell gibt es `scripts/dev-start.fish`.

> **WSL (WSLg):** Fehlt im Tauri-Fenster der Mauszeiger oder ist er riesig, das Cursor-Theme mitgeben:
> `XCURSOR_THEME=Adwaita XCURSOR_SIZE=24 scripts/dev-start.sh --tauri`

**Einzeln (zwei Terminals):**

```bash
# Terminal 1 – Backend (ohne Token-Prüfung im Entwicklungsmodus)
cd src/backend && .venv/bin/uvicorn main:app --port 8002 --reload

# Terminal 2 – Frontend im Browser (leitet /api per Vite-Proxy an Port 8002)
cd src/frontend && npm run dev
# … oder die Desktop-App, aus der Repo-Wurzel (startet Vite selbst)
npm run tauri:dev
```

**Desktop-App:** Tauri erwartet beim Kompilieren den Backend-Sidecar unter `src-tauri/binaries/`. Beim ersten Mal also einmal bauen: `bash scripts/build-sidecar.sh` (Windows: `pwsh scripts/build-sidecar.ps1`). Im Entwicklungsmodus nutzt die App trotzdem das separat gestartete Backend auf Port 8002.

### Ports

| Dienst | URL |
|--------|-----|
| Frontend (Vite) | http://localhost:5173 |
| Backend (FastAPI) | http://localhost:8002 |
| API-Docs (Swagger) | http://localhost:8002/docs (nur im Entwicklungsmodus) |

### Datenpfade

Seit v0.6.0 liegen die Daten je Profil in einem eigenen Ordner (Profilmanager):

| System | Profilordner |
|--------|--------------|
| Linux | `~/.local/share/RechnungsFee/profile/<Name>/` |
| macOS | `~/Library/Application Support/RechnungsFee/profile/<Name>/` |
| Windows | `%APPDATA%\RechnungsFee\profile\<Name>\` |

Darin: `rechnungsfee.db` (Datenbank), `uploads/` (Belege), `backups/` (automatische Backups), `logs/backend.log`.

Für die Entwicklung empfiehlt sich ein eigenes Testprofil, damit echte Daten unberührt bleiben.

### Tests

```bash
cd src/backend && .venv/bin/python -m pytest -q   # Backend
cd src/frontend && npx tsc -b                      # Frontend-Typprüfung (wie im Build)
cd src/frontend && npm run lint                    # ESLint (noch mit Altlasten, Aufräumen ist für v0.8.0 geplant)
```

`npx tsc --noEmit` reicht nicht: Die `tsconfig.json` im Frontend enthält nur Verweise, ohne `-b` wird nichts geprüft.

### Desktop-App bauen (optional)

```bash
npm run tauri:build    # aus der Repo-Wurzel, baut vorher den Sidecar
```

---

## ⚖️ Lizenz-Hinweis für Beiträge

By submitting a pull request you agree that your contribution may be used under both the AGPL-3.0 license and a future commercial license by the project maintainer.

---

## 🔀 Pull Requests

### Checkliste vor dem PR

- [ ] Code läuft lokal ohne Fehler
- [ ] `pytest` und `npx tsc -b` laufen durch (siehe [Tests](#tests))
- [ ] Tests geschrieben (falls zutreffend)
- [ ] Dokumentation aktualisiert
- [ ] UI-Änderungen halten sich an die [Design Language](docs/14-design-language.md)
- [ ] Commit-Nachrichten sind aussagekräftig
- [ ] Branch ist aktuell mit dem Ziel-Branch (`main`, `release/0.8.0` oder `release/0.9.0`)
- [ ] Neue Spalte, Tabelle oder Kategorie? Dann Migration nach den Regeln in [CLAUDE.md](CLAUDE.md) („DB-Schema-Versionierung“) – die Nummer passen wir beim Merge an

### PR-Beschreibung

Bitte beschreibe:

- **Was** ändert der PR?
- **Warum** ist die Änderung nötig?
- **Wie** wurde getestet?
- **Verknüpfung** zu Issues (z.B. "Fixes #123")

### Review-Prozess

1. Mindestens ein Maintainer reviewt deinen PR
2. Feedback wird konstruktiv gegeben
3. Du kannst Änderungen vornehmen (push zum selben Branch)
4. Nach Approval wird gemerged

---

## 📏 Coding Standards

### Allgemein

- **Lesbarkeit** vor Cleverness
- **Kommentare** für komplexe Logik
- **Keine Magic Numbers** - nutze Konstanten
- **DRY** (Don't Repeat Yourself)

### Projekt-Regeln (wichtig)

- **Geldbeträge nie als `float`** – im Backend `Decimal`, in der Datenbank `NUMERIC(12,2)`
- **UI-Texte in Du-Ansprache** (nicht Sie)
- **GoBD:** finalisierte Belege und versiegelte Buchungen werden nie geändert, Korrekturen laufen über Storno
- **Datenpfad** immer über `APP_DATA_DIR` aus `database.connection`, nie hartkodiert (Profilmanager)
- **PDF-Endpunkte**, die in der App angezeigt werden: `Content-Disposition: inline`
- Weitere Regeln und Hintergründe stehen in [CLAUDE.md](CLAUDE.md)

### Python (Backend)

```python
from decimal import Decimal

# PEP 8, Type Hints, Docstrings auf Deutsch
def berechne_ust(netto: Decimal, satz: Decimal) -> Decimal:
    """Umsatzsteuer zu einem Nettobetrag, kaufmännisch gerundet."""
    return (netto * satz / 100).quantize(Decimal("0.01"))
```

### TypeScript/React (Frontend)

```typescript
// ESLint, Functional Components + Hooks, TanStack Query für API-Zugriffe
interface RechnungProps {
  id: number
  betrag: string   // Beträge kommen als String vom Backend (Decimal)
}

export function Rechnung({ id, betrag }: RechnungProps) {
  // ...
}
```

### Benennung

- Fachbegriffe auf **Deutsch** wie im übrigen Code (`rechnung`, `kategorie`, `journal`, `buche_vorlage`)
- **Variablen und Funktionen**: `snake_case` (Python), `camelCase` (TypeScript)
- **Klassen und Komponenten**: PascalCase (z. B. `RechnungResponse`, `BuchungForm`)
- **Konstanten**: `UPPER_SNAKE_CASE`

---

## 🎨 Design Language

Alle UI-Beiträge müssen die festgelegte Designsprache einhalten.

➡️ **[docs/14-design-language.md](docs/14-design-language.md)**

Dort sind verbindlich definiert:
- Farben (Primär, Status, Dark Mode)
- Typografie-Hierarchie
- Seiten-Layout-Muster
- Tabellen, Buttons, Formulare, Modals
- Badges, Info-Boxen, Tooltips
- Dos & Don'ts

Neue Komponenten und Seiten dürfen keine eigenen Farben oder Abstände erfinden, sondern nutzen ausschließlich die dort beschriebenen Muster.

> **Hinweis:** Mit v0.8.0 bekommt RechnungsFee ein neues Design auf Basis von shadcn/ui mit Farb-Tokens und Themes (#614). Für größere UI-Beiträge bitte vorher dort abstimmen, damit nichts doppelt gebaut wird.

---

## 📝 Commit-Nachrichten

Wir nutzen **Conventional Commits**:

```
<type>: <subject>

<body (optional)>

<footer (optional)>
```

### Types

- `feat:` Neues Feature
- `fix:` Bug-Fix
- `docs:` Dokumentation
- `style:` Formatierung (kein Code-Change)
- `refactor:` Code-Refactoring
- `test:` Tests hinzufügen/ändern
- `chore:` Build-Prozess, Dependencies

### Beispiele

```bash
feat: Kassenbuch-Modul hinzugefügt

Implementiert Grundfunktionen für Kassenbuch:
- Einnahmen/Ausgaben erfassen
- Privatentnahmen kennzeichnen
- Automatische Verknüpfung mit Rechnungen

Closes #42
```

```bash
fix: OCR erkennt Beträge mit Komma korrekt

Behebt Problem bei Beträgen wie "1.234,56"

Fixes #78
```

```bash
docs: README um Installation erweitert
```

---

## ❓ Fragen & Support

### Vor der Frage

- 📖 Dokumentation lesen (README, [Wiki](https://github.com/nicolettas-muggelbude/RechnungsFee/wiki))
- 🔍 Issues durchsuchen
- 💬 Discussions durchsuchen

### Hilfe bekommen

- **Allgemeine Fragen und Austausch**: [RechnungsFee-Community](https://community.rechnungsfee.app) oder [GitHub Discussions](https://github.com/nicolettas-muggelbude/RechnungsFee/discussions)
- **Bug Reports**: [GitHub Issues](https://github.com/nicolettas-muggelbude/RechnungsFee/issues)
- **Entwickler-Fragen**: Discussions mit Label `question` oder direkt im passenden Issue

---

## 🙏 Danke!

Jeder Beitrag - egal wie klein - hilft RechnungsFee besser zu machen.

**Besonderer Dank an:**
- Alle Contributors
- Beta-Tester
- Issue-Reporter
- Dokumentations-Helfer

Gemeinsam bauen wir die beste Open-Source-Buchhaltung für Selbstständige! 🚀
