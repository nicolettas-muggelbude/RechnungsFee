<div align="center">
  <img src="src/frontend/public/logo.svg?v=2" alt="RechnungsFee Logo" width="120"/>
  <br/>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme-title-dark.svg"/>
    <img src="assets/readme-title.svg" alt="RechnungsFee" height="48"/>
  </picture>

  **Open-Source Buchhaltungssoftware für Freiberufler, Selbstständige und Kleinunternehmer**

  [![Release](https://img.shields.io/github/v/release/nicolettas-muggelbude/RechnungsFee)](https://github.com/nicolettas-muggelbude/RechnungsFee/releases/latest)
  [![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)
  [![GitHub stars](https://img.shields.io/github/stars/nicolettas-muggelbude/RechnungsFee?style=social)](https://github.com/nicolettas-muggelbude/RechnungsFee/stargazers)
  [![GitHub issues](https://img.shields.io/github/issues/nicolettas-muggelbude/RechnungsFee)](https://github.com/nicolettas-muggelbude/RechnungsFee/issues)
  [![GitHub discussions](https://img.shields.io/github/discussions/nicolettas-muggelbude/RechnungsFee)](https://github.com/nicolettas-muggelbude/RechnungsFee/discussions)

</div>

---

## ⬇️ Download

| Betriebssystem | Download | Hinweis |
|---|---|---|
| **Windows 10/11** | [→ Releases-Seite](https://github.com/nicolettas-muggelbude/RechnungsFee/releases/latest) → `…x64-setup.exe` | NSIS-Installer, einfach ausführen |
| **Linux (x86_64)** | [→ Releases-Seite](https://github.com/nicolettas-muggelbude/RechnungsFee/releases/latest) → `install-linux.sh` **und** `RechnungsFee_amd64.AppImage` | Beide Dateien nötig, siehe unten |

### 🐧 Linux-Installation

`install-linux.sh` lädt die App **nicht selbst herunter** – zwei Dateien aus den [Releases](https://github.com/nicolettas-muggelbude/RechnungsFee/releases/latest) nötig:
- `install-linux.sh`
- `RechnungsFee_amd64.AppImage` (neutraler Dateiname, empfohlen – bleibt bei Updates gleich benannt)

Beide Dateien in denselben Ordner legen, dann:

```bash
bash install-linux.sh
```

`install-linux.sh` findet die AppImage automatisch (im selben Ordner, im Skript-Verzeichnis oder in `~/Downloads`), prüft alle Abhängigkeiten (webkit2gtk, libfuse2) und legt einen Desktop-Starter an. Kein `curl` oder `wget` nötig.

> **Ubuntu 22.04–26.04**: Falls das AppImage ohne `install-linux.sh` nicht startet, fehlt `libfuse2`:
> ```bash
> sudo apt install libfuse2t64   # Ubuntu 22.04 / 24.04
> sudo apt install libfuse2to64  # Ubuntu 26.04
> ```

Installierte Apps aktualisieren sich automatisch – beim nächsten Start erscheint ein Update-Banner.

---

## ✨ Was kann RechnungsFee?

### 📒 Kassenbuch (GoBD-konform)
- Einnahmen & Ausgaben erfassen – Bar, Karte, Bank, PayPal
- **Unveränderliche Einträge** nach §146 AO – Storno erzeugt Gegenbuchung, kein Löschen
- **SHA-256-Signaturen** für jeden Eintrag und Tagesabschluss
- Split-Buchungen für gemischte Zahlungen
- **Automatische USt-Aufteilung** – Netto und Umsatz-/Vorsteuer werden als separate Zeilen angezeigt und auf die richtigen Konten gebucht (SKR03/SKR04)
- Automatische **Belegnummern** (Nummernkreise frei konfigurierbar)

### 🧾 Rechnungen
- Ausgangsrechnungen & Eingangsrechnungen
- **PDF nach DIN 5008** – mit Logo, Unternehmensblock, Fensterumschlag-Adressfeld
- Zahlungsverfolgung mit Teilzahlungen und Fortschrittsbalken
- Bar-, Karte-, PayPal- und Banküberweisungserfassung
- Entwurfsmodus & Finalisierung, Storno mit automatischer Kassenbuchgegenbuchung
- Suche nach Rechnungsnummer und Partnername, kombinierbar mit Status-Filter
- **E-Rechnungs-Import** – ZUGFeRD & XRechnung automatisch erkennen und Formular vorausfüllen
- Plain PDF: öffnet sich automatisch zum Abschreiben, wird als Beleganhang gespeichert

### 📦 Artikel
- Artikel, Dienstleistungen und Fremdleistungen verwalten
- VK und EK – Eingabe wahlweise als Netto oder Brutto, automatische Gegenrechnung
- Verknüpfung mit Lieferanten, Rechnungshistorie je Artikel
- Autocomplete beim Erstellen von Rechnungspositionen

### 📋 Tagesabschlüsse
- Soll/Ist-Vergleich mit Differenzprotokoll
- Unveränderlicher Abschluss mit **SHA-256-Integritätsprüfung**
- PDF-Export für die Buchhaltungsablage

### 👥 Kunden & Lieferanten
- Vollständige Stammdatenverwaltung
- **DSGVO-konform**: Auskunft Art. 15 (JSON-Export) · Löschung Art. 17 (Anonymisierung)

### 📦 GoBD-Export
- Export für Betriebsprüfungen nach **Z3-Datenträgerüberlassung**
- 8 CSV-Dateien + PDF-Prüfbericht als ZIP

### 🏢 Unternehmensstammdaten
- Logo-Upload, Steuernummer, USt-IdNr., IBAN, Rechtsform
- Mail-Vorlagen mit Platzhaltern für Rechnungsversand
- **Kleinunternehmer §19 UStG** vollständig unterstützt (USt automatisch 0 %)
- **Umsatzwarnung** – Dashboard-Hinweis wenn die Jahresumsatzgrenze (100.000 €) in Sicht ist oder überschritten wurde

### 🔧 Weitere Funktionen
- **Setup-Assistent** für den ersten Start
- **Manuelles Backup** als Download + automatisches Backup vor DB-Updates
- **Kontext-Hilfe** mit ℹ-Tooltips für GoBD-Konzepte, Steuerfelder und Rechnungslogik
- **Auto-Updater** – neue Versionen werden direkt in der App angeboten
- **Offline-first** – alle Daten bleiben lokal auf deinem Rechner

---

## 🗺️ Roadmap

Die aktuelle Roadmap mit allen abgeschlossenen und geplanten Features findest du in [docs/ROADMAP.md](docs/ROADMAP.md).

---

## 🛠️ Tech Stack

| Bereich | Technologie |
|---------|-------------|
| Desktop-Shell | [Tauri 2](https://tauri.app) (Rust) |
| Frontend | React 19, Vite, TypeScript, Tailwind CSS v4 |
| State / Forms | TanStack Query, React Hook Form + Zod |
| Backend | FastAPI, Python 3.12 |
| Datenbank | SQLite (WAL-Modus), SQLAlchemy 2.0 |
| PDF | fpdf2 (DIN 5008) |
| Pakete | AppImage (Linux), NSIS-Installer (Windows) |

---

## 🚀 Lokale Entwicklung

### Voraussetzungen

- Python 3.12+ (Releases werden mit 3.14 gebaut)
- Node.js 22.12+ (Vite 8)
- Rust + Cargo (nur für die Desktop-App)
- Linux, für die Desktop-App zusätzlich die Tauri-Systempakete, z. B. unter Debian/Ubuntu:
  ```bash
  sudo apt install libwebkit2gtk-4.1-dev build-essential curl wget file libssl-dev \
    libayatana-appindicator3-dev librsvg2-dev
  ```
- optional: Tesseract OCR für gescannte Belege (`sudo apt install tesseract-ocr tesseract-ocr-deu`)

### Einmalig einrichten

```bash
# Backend
cd src/backend
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt   # enthält requirements.txt + pytest

# Frontend
cd ../frontend
npm install

# Tauri-CLI (Repo-Wurzel, nur für die Desktop-App)
cd ../..
npm install
```

### Schnellstart (empfohlen)

`scripts/dev-start.sh` startet Backend und Frontend mit einem Sitzungstoken – genau wie im Release – und beendet das Backend bei Strg+C mit:

```bash
scripts/dev-start.sh             # Backend + Frontend im Browser (http://localhost:5173)
scripts/dev-start.sh --tauri     # Backend + Desktop-Fenster
scripts/dev-start.sh --backend   # nur Backend, gibt das Token für curl-Tests aus
```

Für die fish-Shell gibt es `scripts/dev-start.fish`.

> **WSL (WSLg):** Fehlt im Tauri-Fenster der Mauszeiger oder ist er riesig, das Cursor-Theme mitgeben:
> `XCURSOR_THEME=Adwaita XCURSOR_SIZE=24 scripts/dev-start.sh --tauri`

### Einzeln starten

```bash
# Backend (Port 8002, ohne Token-Prüfung im Entwicklungsmodus)
cd src/backend && .venv/bin/uvicorn main:app --port 8002 --reload

# Frontend im Browser (zweites Terminal) – leitet /api per Vite-Proxy an Port 8002
cd src/frontend && npm run dev

# oder Desktop-App (zweites Terminal, aus der Repo-Wurzel) – startet Vite selbst
npm run tauri:dev
```

API: `http://localhost:8002` · Swagger-Docs: `http://localhost:8002/docs` (nur im Entwicklungsmodus)

**Hinweis zur Desktop-App:** Tauri erwartet beim Kompilieren den Backend-Sidecar unter `src-tauri/binaries/`. Beim ersten Mal also einmal bauen (`bash scripts/build-sidecar.sh`, Windows: `pwsh scripts/build-sidecar.ps1`). Im Entwicklungsmodus nutzt die App trotzdem das separat gestartete Backend auf Port 8002 – ein veralteter Sidecar stört nicht.

### Tests

```bash
cd src/backend && .venv/bin/python -m pytest -q   # Backend
cd src/frontend && npx tsc -b                      # Frontend-Typprüfung (wie im Build)
```

`npx tsc --noEmit` reicht nicht: Die `tsconfig.json` im Frontend enthält nur Verweise, ohne `-b` wird nichts geprüft.

### Branches

| Branch | Inhalt |
|--------|--------|
| `main` | 0.7.x – Fehlerbehebungen und kleinere Funktionen |
| `release/0.8.0` | Barrierefreiheit, Tastatursteuerung und neues Design |
| `release/0.9.0` | öffentliche REST-API, MCP-Server, Konnektoren |

Pull Requests bitte gegen den passenden Branch richten.

---

## 🤝 Mitmachen

Dieses Projekt wird offen entwickelt – die Community soll von Anfang an dabei sein!

- 💬 **Feedback & Ideen** → [GitHub Discussions](https://github.com/nicolettas-muggelbude/RechnungsFee/discussions)
- 🐛 **Bugs melden** → [GitHub Issues](https://github.com/nicolettas-muggelbude/RechnungsFee/issues)
- 💻 **Code beitragen** → Pull Requests sind willkommen
- ⭐ **Stern geben** → Hilft anderen, das Projekt zu finden
- 💙 **Spenden** → [Via PayPal unterstützen](https://www.paypal.com/ncp/payment/UYJ73YNEZ3KHL) · [Weitere Wege](https://rechnungsfee.app/spenden)

---

## 🌟 Mitwirkende

Danke an alle, die RechnungsFee besser machen – durch Code, Tests, Ideen, Design und Feedback!

<!-- ALL-CONTRIBUTORS-LIST:START - Do not remove or modify this section -->
<!-- prettier-ignore-start -->
<!-- markdownlint-disable -->
<table>
  <tbody>
    <tr>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/Adler-real"><img src="https://avatars.githubusercontent.com/u/166315348?v=4?s=100" width="100px;" alt="Adlerreal"/><br /><sub><b>Adlerreal</b></sub></a><br /><a href="#design-Adler-real" title="Design">🎨</a> <a href="#ideas-Adler-real" title="Ideen">🤔</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/Peter1061"><img src="https://avatars.githubusercontent.com/u/267404634?v=4?s=100" width="100px;" alt="Peter1061"/><br /><sub><b>Peter1061</b></sub></a><br /><a href="#userTesting-Peter1061" title="User Testing">📓</a> <a href="https://github.com/nicolettas-muggelbude/RechnungsFee/issues?q=author%3APeter1061" title="Bug reports">🐛</a> <a href="#ideas-Peter1061" title="Ideen">🤔</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/pengu1981"><img src="https://avatars.githubusercontent.com/pengu1981?s=100" width="100px;" alt="pengu1981"/><br /><sub><b>pengu1981</b></sub></a><br /><a href="#userTesting-pengu1981" title="User Testing">📓</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/Fafnir0398"><img src="https://avatars.githubusercontent.com/Fafnir0398?s=100" width="100px;" alt="Fafnir0398"/><br /><sub><b>Fafnir0398</b></sub></a><br /><a href="#userTesting-Fafnir0398" title="User Testing">📓</a> <a href="https://github.com/nicolettas-muggelbude/RechnungsFee/issues?q=author%3AFafnir0398" title="Bug reports">🐛</a> <a href="#ideas-Fafnir0398" title="Ideen">🤔</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/flole"><img src="https://avatars.githubusercontent.com/u/6204853?v=4?s=100" width="100px;" alt="flole"/><br /><sub><b>flole</b></sub></a><br /><a href="https://github.com/nicolettas-muggelbude/RechnungsFee/issues?q=author%3Aflole" title="Bug reports">🐛</a> <a href="#userTesting-flole" title="User Testing">📓</a> <a href="#ideas-flole" title="Ideen">🤔</a></td>
    </tr>
  </tbody>
</table>

<!-- markdownlint-restore -->
<!-- prettier-ignore-end -->

<!-- ALL-CONTRIBUTORS-LIST:END -->

🎨 Design &nbsp;·&nbsp; 💻 Code &nbsp;·&nbsp; 📓 Testen &nbsp;·&nbsp; 🐛 Bugs gemeldet &nbsp;·&nbsp; 🤔 Ideen &nbsp;·&nbsp; 📖 Dokumentation

---

## 📄 Lizenz

Lizenziert unter der **GNU Affero General Public License v3.0 (AGPL-3.0)**.

- ✅ Frei nutzbar (privat & kommerziell)
- ✅ Quellcode einsehbar und anpassbar
- ⚠️ Änderungen müssen ebenfalls unter AGPL-3.0 veröffentlicht werden

Siehe [LICENSE](LICENSE) für Details.

---

## ⚠️ Haftungsausschluss

RechnungsFee ist ein Software-Tool und ersetzt keine professionelle Steuerberatung. Bei steuerlichen Fragen wende dich an einen Steuerberater oder das Finanzamt. Die Software wird ohne Gewährleistung für Korrektheit oder Vollständigkeit bereitgestellt.

---

<div align="center">
  <strong>Entwickelt mit ❤️ für die Freiberufler- und Selbstständigen-Community</strong>
  <br/><br/>
  <a href="https://rechnungsfee.app/impressum">Impressum</a> &nbsp;·&nbsp;
  <a href="https://rechnungsfee.app/datenschutz">Datenschutz</a> &nbsp;·&nbsp;
  <a href="https://rechnungsfee.app/spenden">Spenden</a>
</div>
