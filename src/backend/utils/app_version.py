"""
Programmversion für das Backend (Issue #662).

Die Version kommt aus dem Git-Tag. `build.yml` schreibt sie vor dem Sidecar-Bau in
`src/backend/_app_version.py` (nicht im Repo, siehe .gitignore); lokal gibt es die Datei nicht.
Gleicher Weg wie in PR #656 (Backup-Metadaten).
"""


def app_version() -> str:
    try:
        from _app_version import APP_VERSION
    except ImportError:
        return "dev"
    return str(APP_VERSION)
