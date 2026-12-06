# Backup-Metadaten – Stand der Umsetzung (feature/backup-metadaten)

Branch `feature/backup-metadaten`, ein Commit `e63a2f09` direkt auf `main` (`7ba4eb15`).
Der frühere Branch `feature/backup-metadaten-alt` ist gelöscht; es gibt keine Abhängigkeit
zu anderen Branches (auch nicht zu `feature/sql-datenbanktreiber`).

## Ziel

Vor dem Einspielen zeigen, woher ein Backup stammt, und Backups ablehnen, die beschädigt
sind oder aus einer neueren Version kommen. Backups ohne Metadaten (ältere Versionen)
bleiben einspielbar. RechnungsFee soll dabei schlank bleiben.

## Umgesetzt

### Backend

- `src/backend/utils/backup_metadata.py` (neu, ohne DB-/API-Zugriff; Überblick im Docstring)
  - `manifest.json` als letzter Eintrag im Backup-ZIP: `manifest_version`, `backup_id`,
    `app_version`, `schema_version`, `profile_id`, `profile_name`, `backup_type`
    (`manual`/`exit`/`pre_migration`/`pre_restore`), `created_at`, `completed_at`
    (ISO-8601 mit Zeitzone), `contents`, `integrity` (SHA-256 der Datenbank).
    **Ohne** Rechnername/Benutzer/System – Profil und Zeitpunkt reichen zum Zuordnen.
  - `backups/backup-verlauf.jsonl`: hält jedes Backup fest (lokal, extern, Download),
    max. 500 Einträge, kaputte Zeilen werden übersprungen.
  - `profil_id.txt` im Profilordner als stabile Profilkennung; ZIP-Restore übernimmt sie.
  - `pruefe_archiv()`: Blockaden `hash_abweichung`, `schema_zu_neu`, `manifest_zu_neu`,
    `keine_datenbank`. Warnungen (`manifest_fehlt`, `manifest_defekt`, `schema_unbekannt`,
    `anderes_profil`, `nur_datenbank`) und Info `schema_aelter` sind nur Hinweise.
- `src/backend/utils/backup_zip.py` (neu): gemeinsame ZIP-Erstellung für `main.py` und
  `api/backup.py`, Verlaufseinträge, App-Version aus `_app_version.py` (sonst `dev`).
- `src/backend/main.py`
  - `_backup_datenbank(backup_type)` trägt Snapshots in den Verlauf ein;
    `_run_migrations()` nutzt `"pre_migration"`, Restore `"pre_restore"`.
  - `_pruefe_backup()` = `pruefe_archiv()` + bestehende Security-Audit-F1-Prüfungen
    (`_pruefe_backup_eintraege` für Pfade/ZIP-Bombe, `_pruefe_backup_datenbank` für
    `PRAGMA integrity_check`). Keine eigene zweite Pfadprüfung.
  - `POST /api/backup/inspect` (neu): prüft ohne zu schreiben.
  - `POST /api/backup/wiederherstellen`: 400 bei Blockaden.
  - `_prüfe_wiederherstellung()`: prüft das Archiv vor dem ersten Schreibzugriff,
    übernimmt `profile_id`.
- `src/backend/api/backup.py`
  - `GET /api/backup/liste`: nur lokale Snapshots, ergänzt um `backup_type` und
    `app_version` aus dem Verlauf. Externe Backups/Downloads nur im Verlauf, nicht in der Liste.
  - `POST /api/backup/wiederherstellen-lokal`: prüft zusätzlich Hash (aus dem Verlauf)
    und Schema; strenger Dateinamen-Abgleich aus `main` (Security-Audit F8) bleibt.

### Frontend

- `src/frontend/src/api/client.ts`: `pruefeBackup()` über `apiFetch` (Sitzungstoken, F4),
  Typ `BackupPruefung`, `BackupEintrag` um `backup_type`/`app_version` erweitert.
- `src/frontend/src/components/BackupZipWiederherstellen.tsx`: Datei wählen → prüfen →
  Metadaten (Erstellt, Art, Profil, Version), Blockaden, Hinweise → einspielen.
  Kein Bestätigungshaken.
- `src/frontend/src/pages/backup/BackupPage.tsx`: Liste zeigt zusätzlich Art und Version.
  Keine Markierung „Neueste Vollsicherung“.
- `src/frontend/src/utils/backupLabels.ts`: `backupTypLabel()`.

### Build

- `.github/workflows/build.yml`: schreibt `src/backend/_app_version.py` vor dem Sidecar-Bau.
- `.gitignore`: `src/backend/_app_version.py`.

### Tests

- `src/backend/tests/test_backup_metadata.py`, `test_backup_metadaten_anbindung.py` (neu).
- `test_security_backup_zipslip.py`: Mock an `_backup_datenbank(backup_type)` angepasst.
- Lauf: `cd src/backend && HOME=$(mktemp -d) .venv/bin/python -m pytest tests -q`
  → 1939 passed, 2 skipped. Frontend: `npx tsc --noEmit` sauber.

## Bewusst weggelassen (nach Review)

- Design-Spec unter `docs/superpowers/specs/` (Inhalt steht im Modul-Docstring).
- Rechnername, Benutzer, System und IP im Manifest.
- Eigene Pfadprüfung `unsicherer_pfad` (macht `_pruefe_backup_eintraege`).
- Bestätigungshaken für Warnungen.
- Externe Backups/Downloads als Listeneinträge, Umfang/Ort in der Liste.
- Markierung „Neueste Vollsicherung“, Warnung `neueres_backup_bekannt`.
- Unterstützung portabler Backups (`database/manifest.json`, gehörte zu
  `feature/sql-datenbanktreiber`).

## Offen

- Commit ist noch nicht gepusht (`origin` zeigt auf HTTPS ohne Zugangsdaten → SSH nutzen).
- Oberfläche noch nicht in App/Browser getestet.
- Laufwerksbuchstaben im ZIP (`uploads/C:/…`) lehnt `_pruefe_backup_eintraege` nur unter
  Windows ab; unter POSIX ist `C:` ein normaler Ordnername (unkritisch).
