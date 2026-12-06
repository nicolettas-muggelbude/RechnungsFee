# Prüfanleitung: Sendungsverfolgung (`feature/PaketVerfolgung`)

Für den Maintainer-Review. Kurz, in welcher Reihenfolge man den Branch liest, was wo liegt
und wie man es in fünf Minuten nachvollzieht.

## Was der Branch macht

Die Sendungsnummer wird ein eigenes Feld am **Lieferschein**. Sie erscheint auf Wunsch im PDF
und in der Mail und verlinkt auf die Sendungsverfolgung des Versanddienstleisters. Der Link
wird lokal aus Anbieter und Nummer gebaut – keine Anbieter-API, keine Zugangsdaten, kein
Online-Zwang.

## Commits in Prüfreihenfolge

| # | Commit | Inhalt | Zeilen |
|---|---|---|---|
| 1 | `Sendungsverfolgung am Lieferschein (Migration 226)` | Feld, Helfer, PDF, Mail, Detailansicht, Tests | +1033 / −4 |
| 2 | `Versand-Schalter als Standard merken (Migration 227)` | Voreinstellung am Unternehmen, Rückfrage beim Speichern | +184 / −8 |
| 3 | `Suche findet Sendungsnummern` | Listenfilter und `GET /api/rechnungen?suche=` | +44 / −3 |
| 4 | `Lieferschein-Filter "Hat Sendungsnummer"` | zwei Einträge im Status-Dropdown | +8 / −2 |

Die Commits bauen aufeinander auf und sind einzeln lauffähig. Wer nur das Kernfeature prüfen
will, liest Commit 1 und ignoriert 2–4.

## Wo man nachsieht

| Thema | Datei | Worauf achten |
|---|---|---|
| Migrationen | `src/backend/main.py` | `_migration_226_*` und `_migration_227_*` laufen **vor** dem Fast-Path, sind idempotent und prüfen `PRAGMA table_info` |
| Linkmuster | `src/backend/utils/sendungsverfolgung.py` | `link_fuer()`, `link_anzeige_zeilen()`, `qr_png_bytes()` – reine Funktionen, kein Netzwerk |
| Geltungsbereich | `src/backend/api/rechnungen.py` | Nummer wird nur bei `typ == "ausgang" and dokument_typ == "Lieferschein"` gespeichert |
| Endpunkt | `src/backend/api/rechnungen.py` | `PATCH /{id}/sendungsverfolgung` greift auch am finalisierten Beleg, antwortet nach `ausgegeben` mit 409 |
| PDF | `src/backend/utils/pdf_rechnung_base.py` | gemeinsamer `_meta`-Block, beide Vorlagen erben ihn |
| Mail | `src/frontend/src/components/MailDialog.tsx` | Platzhalter `{sendungsnummer}` / `{sendungsverfolgung}` |
| UI | `src/frontend/src/pages/rechnungen/RechnungenPage.tsx` | Abschnitt „Versand" in der Detailansicht, nicht im Formular |

## Bewusste Entscheidungen (die im Review sonst als Fehler gelesen werden)

1. **Nur Lieferschein.** Die Rechnung zeigt die Nummer des verknüpften Lieferscheins nur lesend
   (`sendungsnummer_lieferschein`). Eine gespeicherte Wahrheit statt zwei.
2. **Kein Bearbeiten im Formular.** Ein Lieferschein wird vor dem Versand finalisiert, die Nummer
   entsteht danach. Deshalb ein eigener Endpunkt statt `update_rechnung()`.
3. **Sperre nach Ausgabe.** `rechnung_als_pdf()` archiviert das PDF und setzt `ausgegeben`. Ab dann
   409, damit Papier und Datenbank nicht auseinanderlaufen.
4. **Keine Formatprüfung der Nummer.** Bewusst entfernt: DHL Paket ist auch 12-stellig, DHL Express
   beginnt mit `JJD`, Hermes vergibt `H`-Präfixe. Eine Warnung, die bei korrekten Nummern erscheint,
   ist schlechter als keine.
5. **Migration 226/227 statt 219–225.** Die Nummern sind im Branch `feature/DHL-CSV` belegt. Wird
   der vorher gemergt, wandern diese Migrationen auf 228+.

## In fünf Minuten prüfen

```bash
# 1. Tests des Features
cd src/backend && python -m pytest tests/test_sendungsverfolgung.py -q     # 46 passed

# 2. Migration gegen eine Kopie der echten DB (idempotent?)
python -c "
import main
from sqlalchemy import create_engine, text
eng = create_engine('sqlite:///kopie.db')
with eng.connect() as c:
    print(main._migration_226_sendungsverfolgung(c))
    print(main._migration_227_sendung_standards(c))
    print(main._migration_227_sendung_standards(c))  # zweiter Lauf: False
"

# 3. Frontend
cd src/frontend && npx tsc -b && npm run build
```

## Bekannte Fehlschläge, die nichts mit dem Branch zu tun haben

Beide treten identisch auf `7ba4eb15` (Basis vor dem Branch) auf, geprüft in einem separaten
Worktree:

- `tests/test_geheimnisse_f6.py::test_ohne_schluesselbund_verschluesselte_datei` – Windows kann
  keine POSIX-Rechte setzen (`st_mode 33206` statt `0o600`).
- `tests/test_mail_tls.py::test_invalid_certificates_are_rejected_before_authentication[...]` –
  Windows-Socket liefert `ConnectionResetError(10054)` statt `ssl.SSLError`.

## Nicht enthalten

- Automatische Statusabfrage („unterwegs", „zugestellt")
- Mehrere Pakete je Lieferschein
- Ersatzlieferung als eigenes Dokument
- Alles aus `feature/DHL-CSV` (POP-CSV, Packanweisung, `versandlabels`)
