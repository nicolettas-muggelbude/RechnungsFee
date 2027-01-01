import logging
import logging.handlers
import os
import re
import sqlite3
import sys
import threading
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from database.connection import Base, engine, SessionLocal, DB_PATH, APP_DATA_DIR
from utils import geheimnisse

# ── Backend-Datei-Logging ─────────────────────────────────────────────────────
# Logs landen neben der DB unter APP_DATA_DIR/logs/backend.log (max. 5 MB × 3)
# so dass sie auch im gebündelten PyInstaller-Build auf Windows auffindbar sind.
_log_dir = APP_DATA_DIR / "logs"
_log_dir.mkdir(parents=True, exist_ok=True)
_log_handler = logging.handlers.RotatingFileHandler(
    _log_dir / "backend.log",
    maxBytes=5 * 1024 * 1024,
    backupCount=3,
    encoding="utf-8",
)
_log_handler.setFormatter(logging.Formatter(
    "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
))
logging.root.setLevel(logging.INFO)
logging.root.addHandler(_log_handler)
# ─────────────────────────────────────────────────────────────────────────────
from database.seed import (
    run_all_seeds, DURCHLAUFENDE_POSTEN_BESCHREIBUNG, GELDTRANSIT_NAME, GELDTRANSIT_BESCHREIBUNG,
    VERRECHNUNGSKONTO_NAME, VERRECHNUNGSKONTO_BESCHREIBUNG, RC_INLAND_KATEGORIE,
    ANLAGENVERKAUF_KATEGORIE, FAHRTKOSTEN_PKW_NAME, FAHRTKOSTEN_PKW_ALTNAMEN, FAHRTKOSTEN_PKW_ALTBESCHREIBUNG,
    FAHRTKOSTEN_PKW_BESCHREIBUNG,
    PAUSCHALEN_NAMEN, PAUSCHALE_HOMEOFFICE, PAUSCHALE_VERPFLEGUNG, PAUSCHALE_KM,
)
from api import unternehmen, konten, kategorien, setup, journal, kunden, lieferanten, tagesabschluss, nummernkreise, export, rechnungen, backup, artikel, artikel_gruppen, ust_saetze, pdf_vorlagen, eks, system, ustva, zm, euer, dokumentenpakete, mail, wiederkehrend, buchungsvorlagen, anlageverzeichnis, datev, anlage_s, anlage_g, fristen_api, guv, bank_templates, bank_import, auto_filter, forderungen, cockpit, datenmigration, kontenuebersicht, schnellbuchungen, mahnwesen, profile, kontokorrent, inventurliste, postfach, rechnungen_import, verlauf, hellocash, mollie, sumup, formularfelder

SCHEMA_VERSION = 247

# Security-Audit F10: API-Dokumentation (komplette Endpunktliste) nur im Entwicklungsmodus,
# nicht im ausgelieferten PyInstaller-Sidecar (sys.frozen).
_IST_RELEASE = getattr(sys, "frozen", False)
app = FastAPI(
    title="RechnungsFee API", version="0.1.0",
    docs_url=None if _IST_RELEASE else "/docs",
    redoc_url=None if _IST_RELEASE else "/redoc",
    openapi_url=None if _IST_RELEASE else "/openapi.json",
)

# Issue #537: vor CORS registriert = innere Schicht → auch Fehlerantworten tragen CORS-Header,
# Traceback landet in backend.log (statt „Failed to fetch“ ohne jede Spur)
from utils.fehler_middleware import FehlerMiddleware  # noqa: E402
app.add_middleware(FehlerMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "tauri://localhost", "http://tauri.localhost"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "Content-Disposition",
        "X-Datev-Eintraege",
        "X-Datev-Uebersprungen",
        # fehlten bis Issue #502: in der installierten App (anderer Origin als das Backend)
        # waren sie für das Frontend unlesbar - „ohne Sachkonto“ zeigte immer 0
        "X-Datev-LeerKonto",
        "X-Datev-Belege",
        "X-Datev-Verrechnung",
        "X-Datev-Verrechnung-Belege",
        "X-Datev-Geldtransit-Kollision",
        "X-Datev-Verrechnung-Nachbuchen",
        "X-Datev-Verrechnung-Nachbuchen-Belege",
        "X-Datev-13b-Privat",
        "X-Buchhalter-Eintraege",
        "X-GoBD-Buchungen",
        "X-GoBD-Belege",
    ],
)

# Issue #476: angehängten Dateinamen ("/_datei/<name>") vor dem Routing entfernen
from utils.pdf_dateiname_pfad import PdfDateinameMiddleware  # noqa: E402
app.add_middleware(PdfDateinameMiddleware)

# Security-Audit F2/F4/F7: Host- und Origin-Prüfung, nosniff + CSP für Datei-Antworten.
# Zuletzt hinzugefügt = äußerste Schicht → fremde Requests werden vor allem anderen abgewiesen.
from utils.sicherheit_middleware import SicherheitMiddleware  # noqa: E402
app.add_middleware(SicherheitMiddleware)

# Security-Audit F4 Teil 2: Sitzungstoken. Dev-Modus (uvicorn main:app) liest es optional aus
# RECHNUNGSFEE_TOKEN; der Sidecar bekommt es von Tauri über stdin (siehe __main__ unten).
from utils import sitzungstoken  # noqa: E402
sitzungstoken.aus_umgebung()

app.include_router(setup.router)
app.include_router(unternehmen.router)
app.include_router(konten.router)
app.include_router(kategorien.router)
app.include_router(journal.router)
app.include_router(kunden.router)
app.include_router(lieferanten.router)
app.include_router(tagesabschluss.router)
app.include_router(nummernkreise.router)
app.include_router(export.router)
app.include_router(rechnungen.router)
app.include_router(backup.router)
app.include_router(profile.router)
app.include_router(kontokorrent.router)
app.include_router(artikel.router)
app.include_router(artikel_gruppen.router)
app.include_router(ust_saetze.router)
app.include_router(pdf_vorlagen.router)
app.include_router(eks.router)
app.include_router(ustva.router)
app.include_router(zm.router)
app.include_router(euer.router)
app.include_router(system.router)
app.include_router(dokumentenpakete.router)
app.include_router(mail.router)
app.include_router(postfach.router)
app.include_router(wiederkehrend.router)
app.include_router(buchungsvorlagen.router)
app.include_router(anlageverzeichnis.router)
app.include_router(datev.router)
app.include_router(anlage_s.router)
app.include_router(anlage_g.router)
app.include_router(fristen_api.router)
app.include_router(guv.router)
app.include_router(kontenuebersicht.router)
app.include_router(inventurliste.router)
app.include_router(schnellbuchungen.router)
app.include_router(bank_templates.router)
app.include_router(bank_import.router)
app.include_router(auto_filter.router)
app.include_router(forderungen.router)
app.include_router(cockpit.router)
app.include_router(datenmigration.router)
app.include_router(mahnwesen.router)
app.include_router(rechnungen_import.router)
app.include_router(verlauf.router)
app.include_router(hellocash.router)
app.include_router(mollie.router)
app.include_router(sumup.router)
app.include_router(formularfelder.router)


@app.post("/api/shutdown")
def shutdown():
    """Graceful Shutdown – Tauri ruft diesen Endpoint vor dem Update-Installer auf."""
    def _exit():
        import time
        time.sleep(0.15)   # Antwort zuerst senden, dann beenden
        os._exit(0)
    threading.Thread(target=_exit, daemon=True).start()
    return {"ok": True}


class SignierteUrlRequest(BaseModel):
    url: str


@app.post("/api/signierte-url")
def signierte_url(data: SignierteUrlRequest):
    """Security-Audit F4 Teil 2: Kurzzeit-Link für Fenster/iframe/<img>, die keinen
    Authorization-Header senden können (siehe utils/sitzungstoken.py). Der Aufruf selbst
    braucht das Sitzungstoken."""
    from urllib.parse import urlsplit, unquote
    try:
        teile = urlsplit(data.url)
    except ValueError:
        raise HTTPException(status_code=422, detail="Ungültige Adresse.")
    pfad = unquote(teile.path)
    if teile.netloc and teile.hostname not in ("127.0.0.1", "localhost"):
        raise HTTPException(status_code=422, detail="Nur Adressen des lokalen Backends.")
    if not pfad.startswith("/api/") or ".." in pfad.split("/") or pfad == "/api/signierte-url":
        raise HTTPException(status_code=422, detail="Nur API-Adressen können signiert werden.")
    signiert = sitzungstoken.signiere(pfad, teile.query)
    # Schema/Host/Port und den kodierten Pfad der Eingabe beibehalten, nur die Query ersetzen
    basis = data.url.split("?", 1)[0].split("#", 1)[0]
    return {"url": basis + signiert[len(pfad):]}


def _decrypt_bytes(data: bytes, passwort: str) -> bytes:
    """Entschlüsselt AES-256-GCM. Format: salt(16)+nonce(12)+ciphertext+tag."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes

    salt  = data[:16]
    nonce = data[16:28]
    ct    = data[28:]
    kdf   = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=100_000)
    key   = kdf.derive(passwort.encode())
    return AESGCM(key).decrypt(nonce, ct, None)


def _encrypt_bytes(data: bytes, passwort: str) -> bytes:
    """AES-256-GCM mit PBKDF2-SHA256 (100k Iterationen). Rückgabe: salt(16)+nonce(12)+ciphertext+tag."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes
    import os as _os

    salt  = _os.urandom(16)
    nonce = _os.urandom(12)
    kdf   = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=100_000)
    key   = kdf.derive(passwort.encode())
    return salt + nonce + AESGCM(key).encrypt(nonce, data, None)


def _erstelle_vollbackup_zip() -> bytes:
    """ZIP mit WAL-sicherem DB-Snapshot + Uploads-Ordner (Belege, PDFs)."""
    import io
    import zipfile
    import tempfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        # DB: WAL-sicherer Snapshot über sqlite3.backup()
        fd, tmp = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            src = sqlite3.connect(str(DB_PATH))
            dst = sqlite3.connect(tmp)
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
            zf.write(tmp, "rechnungsfee.db")
        finally:
            os.unlink(tmp)

        # Uploads: Belege, PDFs, OCR-Dateien
        uploads_dir = APP_DATA_DIR / "uploads"
        if uploads_dir.exists():
            for f in sorted(uploads_dir.rglob("*")):
                if f.is_file():
                    zf.write(f, f"uploads/{f.relative_to(uploads_dir).as_posix()}")

    return buf.getvalue()


# Issue #442: nur von RechnungsFee selbst geschriebene externe Backups rotieren - fremde Dateien
# im selben Zielordner (z.B. ein NAS-Sammelordner) bleiben unangetastet
_EXTERN_BACKUP_RE = re.compile(r"^rechnungsfee_\d{8}_\d{6}\.zip\.enc$")


def _zu_loeschende_backups(namen: list[str], behalten: int) -> list[str]:
    """Älteste eigene Backup-Dateinamen jenseits der neuesten `behalten` (Zeitstempel im Namen
    sortiert chronologisch)."""
    eigene = sorted(n for n in namen if _EXTERN_BACKUP_RE.match(n))
    return eigene[:-behalten] if behalten > 0 else []


def _backup_smb(smb_url: str, dateiname: str, daten: bytes,
                benutzer: str | None, passwort: str | None, behalten: int = 0) -> None:
    """Schreibt Backup-Bytes direkt per SMB-Protokoll auf eine Netzwerkfreigabe.

    smb_url-Format: smb://server/share/optionaler/pfad
    Erfordert smbprotocol (pip install smbprotocol).
    """
    try:
        import smbclient  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "smbprotocol ist nicht installiert. "
            "Bitte 'pip install smbprotocol' ausführen."
        ) from exc

    # smb://server/share/pfad → server, share, pfad
    ohne_schema = smb_url[6:]  # entfernt "smb://"
    teile = ohne_schema.split("/", 2)
    server = teile[0]
    share  = teile[1] if len(teile) > 1 else ""
    unterordner = teile[2] if len(teile) > 2 else ""

    if not server or not share:
        raise ValueError(f"Ungültige SMB-URL: {smb_url!r} – Format: smb://server/share/pfad")

    smbclient.register_session(server, username=benutzer or "", password=passwort or "")

    # Zielordner sicherstellen (rekursiv)
    unc_basis = f"\\\\{server}\\{share}"
    if unterordner:
        teile_ordner = unterordner.strip("/").split("/")
        aktuell = unc_basis
        for teil in teile_ordner:
            aktuell = f"{aktuell}\\{teil}"
            try:
                smbclient.mkdir(aktuell)
            except Exception:
                pass  # existiert bereits

    unc_ziel = f"{unc_basis}\\{unterordner.replace('/', '\\')}\\{dateiname}".replace("\\\\", "\\").replace("\\", "\\")
    # saubereres UNC aufbauen
    pfad_teile = [p for p in [unterordner.strip("/").replace("/", "\\"), dateiname] if p]
    unc_datei = f"\\\\{server}\\{share}\\" + "\\".join(pfad_teile)

    with smbclient.open_file(unc_datei, mode="wb") as f:
        f.write(daten)

    # Rotation erst nach erfolgreichem Schreiben (Issue #442)
    unc_ordner = f"\\\\{server}\\{share}" + (
        "\\" + unterordner.strip("/").replace("/", "\\") if unterordner.strip("/") else ""
    )
    for alt in _zu_loeschende_backups(list(smbclient.listdir(unc_ordner)), behalten):
        smbclient.remove(f"{unc_ordner}\\{alt}")
        print(f"[Backup] Altes externes Backup gelöscht: {smb_url}/{alt}")


@app.post("/api/backup/erstellen")
def backup_erstellen():
    """Backup bei App-Ende – WAL-sicher lokal (max. 5), optional AES-256-GCM auf externen Pfaden."""
    try:
        _backup_datenbank()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    backup_dir = DB_PATH.parent / "backups"
    backups = sorted(backup_dir.glob("rechnungsfee_*.db"))
    if not backups:
        return {"ok": True}
    neuestes = backups[-1]

    try:
        with engine.connect() as conn:
            row = conn.execute(text(
                "SELECT backup_extern_pfad_1, backup_extern_pfad_2, backup_extern_passwort, "
                "backup_smb_benutzer, backup_smb_passwort, "
                "backup_extern_pfad_1_lokal_ok, backup_extern_pfad_2_lokal_ok, backup_extern_anzahl "
                "FROM unternehmen WHERE id=1"
            )).fetchone()
    except Exception:
        return {"ok": True}

    if not row:
        return {"ok": True}

    pfad1, pfad2, passwort_marker, smb_benutzer, smb_marker, pfad1_lokal_ok, pfad2_lokal_ok, behalten = row
    behalten = int(behalten or 5)
    extern_konfiguriert = bool(passwort_marker and (pfad1 or pfad2))
    if not extern_konfiguriert:
        print("[Backup] Externe Ziele übersprungen: kein Verschlüsselungs-Passwort gesetzt")
        return {"ok": True, "extern_konfiguriert": False}

    # Security-Audit F6: Spalten enthalten nur Marker, Passwörter kommen aus dem Schlüsselbund
    try:
        passwort = geheimnisse.lesen("backup_extern_passwort", passwort_marker)
    except geheimnisse.GeheimnisFehlt:
        print("[Backup] Verschlüsselungs-Passwort nicht lesbar – externe Ziele übersprungen")
        return {"ok": True, "extern_konfiguriert": True, "fehler": [
            "Backup-Passwort nicht gefunden (z. B. nach Wiederherstellung auf einem anderen Rechner). "
            "Bitte unter Backup neu eingeben."
        ]}
    try:
        smb_passwort = geheimnisse.lesen("backup_smb_passwort", smb_marker)
        smb_passwort_fehlt = False
    except geheimnisse.GeheimnisFehlt:
        smb_passwort, smb_passwort_fehlt = None, True

    # Vollbackup (DB + Uploads) als ZIP erstellen und verschlüsseln
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dateiname = f"rechnungsfee_{ts}.zip.enc"
    try:
        zip_bytes = _erstelle_vollbackup_zip()
        enc_bytes = _encrypt_bytes(zip_bytes, passwort)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Backup-ZIP-Erstellung fehlgeschlagen: {e}")

    fehler = []
    uebersprungen = []
    for pfad, lokal_ok in ((pfad1, pfad1_lokal_ok), (pfad2, pfad2_lokal_ok)):
        if not pfad:
            continue
        # Systemlaufwerk-Warnung nur, wenn der Pfad NICHT explizit als bewusst lokal
        # (z.B. per Sync-Client extern gesichert) bestätigt wurde (Issue #348).
        if not lokal_ok and _ist_systemlaufwerk(pfad):
            uebersprungen.append(pfad)
            print(f"[Backup] Systemlaufwerk übersprungen: {pfad}")
            continue
        if pfad.startswith("smb://") and smb_passwort_fehlt:
            fehler.append(f"{pfad}: SMB-Passwort nicht gefunden – bitte unter Backup neu eingeben")
            continue
        try:
            if pfad.startswith("smb://"):
                _backup_smb(pfad, dateiname, enc_bytes, smb_benutzer, smb_passwort, behalten)
            else:
                ziel_dir = Path(pfad)
                ziel_dir.mkdir(parents=True, exist_ok=True)
                (ziel_dir / dateiname).write_bytes(enc_bytes)
                # Rotation erst nach erfolgreichem Schreiben (Issue #442)
                for alt in _zu_loeschende_backups([p.name for p in ziel_dir.iterdir() if p.is_file()], behalten):
                    (ziel_dir / alt).unlink()
                    print(f"[Backup] Altes externes Backup gelöscht: {pfad}/{alt}")
            print(f"[Backup] Extern gesichert: {pfad}/{dateiname}")
        except Exception as e:
            fehler.append(f"{pfad}: {e}")
            print(f"[Backup] Externer Backup-Fehler ({pfad}): {e}")

    return {"ok": True, "extern_konfiguriert": True, "fehler": fehler or None, "uebersprungen": uebersprungen or None}


@app.post("/api/backup/wiederherstellen")
async def backup_wiederherstellen(
    datei: UploadFile = File(...),
    passwort: str = Form(default=""),
):
    """Nimmt .zip (unverschlüsselt) oder .zip.enc (AES-256) entgegen, validiert und speichert als Pending-Marker."""
    import io
    import zipfile
    filename = datei.filename or ""
    content  = await datei.read()

    if filename.endswith(".zip.enc"):
        if not passwort:
            raise HTTPException(status_code=400, detail="Verschlüsseltes Backup (.zip.enc) erfordert ein Passwort")
        try:
            content = _decrypt_bytes(content, passwort)
        except Exception:
            raise HTTPException(status_code=400, detail="Entschlüsselung fehlgeschlagen – falsches Passwort?")
    elif not filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Nur .zip oder .zip.enc Dateien werden akzeptiert")

    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            if "rechnungsfee.db" not in zf.namelist():
                raise HTTPException(status_code=400, detail="Ungültiges Backup: rechnungsfee.db nicht gefunden")
            _pruefe_backup_eintraege(zf, APP_DATA_DIR / "uploads")
            _pruefe_backup_datenbank(zf)
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="Ungültige ZIP-Datei (oder falsches Passwort)")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Ungültiges Backup: {e}")

    RESTORE_MARKER_ZIP.write_bytes(content)
    return {"ok": True, "neustart_erforderlich": True}


# Obergrenzen gegen ZIP-Bomben (Security-Audit F1). Großzügig, da ein Backup alle Belege enthält.
_BACKUP_MAX_EINTRAEGE = 100_000
_BACKUP_MAX_GROESSE   = 10 * 1024 ** 3   # 10 GB entpackt


def _pruefe_backup_eintraege(zf, uploads_dir: Path) -> list[tuple[str, Path]]:
    """Prüft alle Einträge eines Backup-ZIPs und liefert (Name, Zielpfad) der Belege.

    Security-Audit F1 (ZIP-Slip): Ein Eintrag wie „uploads/../../.config/autostart/x.desktop“
    oder „uploads//absoluter/pfad“ würde beim Entpacken außerhalb des Uploads-Ordners
    schreiben. Jeder Zielpfad muss aufgelöst innerhalb von uploads_dir liegen – sonst wird
    das ganze Backup abgelehnt (ValueError), nicht nur der Eintrag übersprungen.
    """
    infos = zf.infolist()
    if len(infos) > _BACKUP_MAX_EINTRAEGE:
        raise ValueError(f"zu viele Einträge ({len(infos)})")
    if sum(i.file_size for i in infos) > _BACKUP_MAX_GROESSE:
        raise ValueError("entpackte Größe überschreitet 10 GB")

    basis = uploads_dir.resolve()
    ziele: list[tuple[str, Path]] = []
    for info in infos:
        name = info.filename
        if not name.startswith("uploads/") or name.endswith("/"):
            continue
        # Windows-Backups koennen "\" statt "/" in Unterordnern enthalten
        # (Path.__str__ von WindowsPath) – hier unabhaengig vom Erstellungs-OS normalisieren.
        rel = name[len("uploads/"):].replace("\\", "/")
        ziel = (basis / rel).resolve()
        if ziel == basis or not ziel.is_relative_to(basis):
            raise ValueError(f"unzulässiger Pfad {name!r}")
        ziele.append((name, ziel))
    return ziele


def _pruefe_backup_datenbank(zf) -> None:
    """Prüft rechnungsfee.db im Backup-ZIP mit PRAGMA integrity_check (Security-Audit F1)."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        pfad = Path(tmp) / "pruefung.db"
        pfad.write_bytes(zf.read("rechnungsfee.db"))
        try:
            con = sqlite3.connect(str(pfad))
            try:
                ergebnis = con.execute("PRAGMA integrity_check").fetchone()
            finally:
                con.close()
        except sqlite3.DatabaseError:
            raise ValueError("rechnungsfee.db ist keine gültige Datenbank")
        if not ergebnis or ergebnis[0] != "ok":
            raise ValueError("rechnungsfee.db ist beschädigt")


def _ist_systemlaufwerk(pfad: str) -> bool:
    """Gibt True zurück wenn pfad auf einem Systemlaufwerk liegt (kein sinnvoller Backup-Ort)."""
    if pfad.startswith("smb://"):
        return False
    p = pfad.replace("\\", "/").lower().rstrip("/")
    # Windows: nur C: blockieren, andere Laufwerksbuchstaben (D:, E: …) sind OK
    if p == "c:" or p.startswith("c:/"):
        return True
    # Linux/macOS: alles unter / blockieren außer bekannte externe Einhängepunkte
    if p.startswith("/"):
        erlaubt = ("/mnt/", "/media/", "/run/media/", "/volumes/")
        return not any(p.startswith(e) for e in erlaubt)
    return False


def _backup_datenbank() -> None:
    """Erstellt ein WAL-sicheres Backup der DB vor Migrationen (max. 5 Backups)."""
    backup_dir = DB_PATH.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"rechnungsfee_{ts}.db"

    src = sqlite3.connect(str(DB_PATH))
    dst = sqlite3.connect(str(backup_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    print(f"[Migration] DB-Backup: {backup_path.name}")

    # Rotation: max. 5 Backups behalten, älteste löschen
    backups = sorted(backup_dir.glob("rechnungsfee_*.db"))
    for old in backups[:-5]:
        old.unlink()
        print(f"[Migration] Altes Backup gelöscht: {old.name}")


def _geheimnis_spalten(con: sqlite3.Connection) -> list[str]:
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(unternehmen)").fetchall()}
    except sqlite3.DatabaseError:
        return []
    return [f for f in geheimnisse.FELDER if f in cols]


def _geheimnis_zeile(con: sqlite3.Connection, felder: list[str]) -> tuple | None:
    return con.execute(
        f"SELECT id, {', '.join(felder)} FROM unternehmen ORDER BY id LIMIT 1"
    ).fetchone()


def _geheimnisse_ueberschreiben(con: sqlite3.Connection, zeilen_id: int, werte: dict) -> None:
    """Setzt die Spalten und sorgt dafür, dass der alte Klartext nicht in freien Seiten oder
    in der WAL-Datei liegen bleibt (secure_delete + VACUUM + Checkpoint)."""
    con.execute("PRAGMA secure_delete = ON")
    con.execute(
        f"UPDATE unternehmen SET {', '.join(f'{f} = ?' for f in werte)} WHERE id = ?",
        [*werte.values(), zeilen_id],
    )
    con.commit()
    try:
        con.execute("VACUUM")
    except sqlite3.OperationalError as e:
        print(f"[Geheimnisse] VACUUM nicht möglich: {e}")
    try:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.OperationalError:
        pass


def _migrate_geheimnisse() -> None:
    """Security-Audit F6: Klartext-Passwörter aus der Datenbank in den Schlüsselbund umziehen.

    Läuft bei JEDEM Start (idempotent, wie _migrate_kategorien) statt als versionierte Migration:
    so werden auch Klartexte aus später wiederhergestellten Alt-Backups sofort umgezogen. Ohne
    Klartext in der DB kostet der Lauf nur ein SELECT.

    Danach werden die lokalen Snapshots unter backups/ bereinigt: derselbe Klartext wie im
    Schlüsselbund → derselbe Marker (Wiederherstellen funktioniert auf diesem Rechner weiter),
    ein abweichender älterer Klartext → NULL (müsste nach dem Wiederherstellen neu eingegeben
    werden). Bereits heruntergeladene ZIPs und externe .zip.enc lassen sich nicht bereinigen.
    """
    try:
        con = sqlite3.connect(str(DB_PATH))
    except sqlite3.Error:
        return
    try:
        felder = _geheimnis_spalten(con)
        if not felder:
            return
        zeile = _geheimnis_zeile(con, felder)
        if zeile:
            zeilen_id, *werte = zeile
            neu = {
                feld: geheimnisse.speichern(feld, wert)
                for feld, wert in zip(felder, werte)
                if not geheimnisse.ist_marker(wert)
            }
            if neu:
                _geheimnisse_ueberschreiben(con, zeilen_id, neu)
                print(f"[Geheimnisse] {len(neu)} Passwort/Passwörter aus der Datenbank umgezogen "
                      f"(Ablage: {geheimnisse.speicherort()})")
        zeile = _geheimnis_zeile(con, felder)
        aktuell = dict(zip(felder, zeile[1:])) if zeile else {}
    finally:
        con.close()

    backup_dir = DB_PATH.parent / "backups"
    if not backup_dir.is_dir():
        return
    klartext_cache: dict[str, str | None] = {}

    def _aktueller_klartext(feld: str) -> str | None:
        if feld not in klartext_cache:
            try:
                klartext_cache[feld] = geheimnisse.lesen(feld, aktuell.get(feld))
            except geheimnisse.GeheimnisFehlt:
                klartext_cache[feld] = None
        return klartext_cache[feld]

    for snapshot in sorted(backup_dir.glob("rechnungsfee_*.db")):
        try:
            sc = sqlite3.connect(str(snapshot))
            try:
                s_felder = _geheimnis_spalten(sc)
                s_zeile = _geheimnis_zeile(sc, s_felder) if s_felder else None
                if not s_zeile:
                    continue
                s_id, *s_werte = s_zeile
                ersatz = {}
                for feld, wert in zip(s_felder, s_werte):
                    if geheimnisse.ist_marker(wert):
                        continue
                    gleich = _aktueller_klartext(feld) == wert
                    ersatz[feld] = aktuell.get(feld) if gleich else None
                if ersatz:
                    _geheimnisse_ueberschreiben(sc, s_id, ersatz)
                    print(f"[Geheimnisse] Snapshot bereinigt: {snapshot.name}")
            finally:
                sc.close()
        except sqlite3.Error as e:
            print(f"[Geheimnisse] Snapshot {snapshot.name} nicht bereinigt: {e}")


RESTORE_MARKER_ZIP = APP_DATA_DIR / "restore_pending.zip"
RESTORE_MARKER_DB  = APP_DATA_DIR / "restore_pending.db"


def _prüfe_wiederherstellung() -> None:
    """Stellt Backup wieder her wenn ein Pending-Marker existiert (vor DB-Öffnung).

    restore_pending.zip  → vollständiges Backup (DB + Uploads) aus ZIP
    restore_pending.db   → lokaler DB-Snapshot (nur Datenbank, Uploads bleiben)
    """
    marker_zip = RESTORE_MARKER_ZIP
    marker_db  = RESTORE_MARKER_DB
    if not marker_zip.exists() and not marker_db.exists():
        return

    import io
    import shutil
    import zipfile
    print("[Wiederherstellung] Pending-Marker gefunden – stelle wieder her …")
    try:
        _backup_datenbank()  # Sicherheitsbackup der aktuellen DB

        if marker_zip.exists():
            with zipfile.ZipFile(marker_zip, "r") as zf:
                names = zf.namelist()
                uploads_dir = APP_DATA_DIR / "uploads"
                # Erneut prüfen, BEVOR irgendetwas ersetzt wird: der Marker liegt auf der Platte
                # und könnte nach dem Upload ausgetauscht worden sein (Security-Audit F1).
                upload_entries = _pruefe_backup_eintraege(zf, uploads_dir)
                if "rechnungsfee.db" in names:
                    zf.extract("rechnungsfee.db", APP_DATA_DIR)
                    print("[Wiederherstellung] Datenbank (ZIP) wiederhergestellt")
                if upload_entries:
                    if uploads_dir.exists():
                        shutil.rmtree(uploads_dir)
                    for name, ziel in upload_entries:
                        ziel.parent.mkdir(parents=True, exist_ok=True)
                        ziel.write_bytes(zf.read(name))
                    print(f"[Wiederherstellung] {len(upload_entries)} Belege wiederhergestellt")
            marker_zip.unlink()

        elif marker_db.exists():
            shutil.copy2(str(marker_db), str(DB_PATH))
            marker_db.unlink()
            print("[Wiederherstellung] Datenbank (lokales Backup) wiederhergestellt")

        print("[Wiederherstellung] Abgeschlossen")
    except Exception as e:
        print(f"[Wiederherstellung] Fehler: {e}")
        marker_zip.unlink(missing_ok=True)
        marker_db.unlink(missing_ok=True)


def _migration_223(conn) -> None:
    """Lagerbewegungen für den Artikel-Verlauf: Kommentar und rechnung_id nullable
    (ein manueller Abzug hat keine Rechnung).

    SQLite kann NOT NULL nicht per ALTER ändern, also Rebuild.
    """
    _l223 = {r[1] for r in conn.execute(text("PRAGMA table_info(lagerbewegungen)")).fetchall()}
    if not _l223:
        return  # Tabelle fehlt (Minimal-DB im Test) – create_all legt sie passend an.
    if "kommentar" in _l223:
        return

    conn.execute(text("""
        CREATE TABLE lagerbewegungen_neu (
            id INTEGER NOT NULL PRIMARY KEY,
            artikel_id INTEGER NOT NULL REFERENCES artikel(id) ON DELETE CASCADE,
            rechnung_id INTEGER REFERENCES rechnungen(id) ON DELETE CASCADE,
            menge NUMERIC(10, 3) NOT NULL,
            art VARCHAR(20) NOT NULL,
            kommentar TEXT,
            erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """))
    conn.execute(text("""
        INSERT INTO lagerbewegungen_neu
            (id, artikel_id, rechnung_id, menge, art, erstellt_am)
        SELECT id, artikel_id, rechnung_id, menge, art, erstellt_am FROM lagerbewegungen
    """))
    conn.execute(text("DROP TABLE lagerbewegungen"))
    conn.execute(text("ALTER TABLE lagerbewegungen_neu RENAME TO lagerbewegungen"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_lagerbewegungen_artikel ON lagerbewegungen (artikel_id, erstellt_am)"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_lagerbewegungen_rechnung ON lagerbewegungen (rechnung_id)"))


def _run_migrations() -> None:
    """Versionierte DB-Migrationen für SQLite (ohne Alembic)."""
    with engine.connect() as conn:
        version = conn.execute(text("PRAGMA user_version")).scalar()

    if version >= SCHEMA_VERSION:
        return  # Fast-Path: DB ist aktuell

    # GoBD-Trigger temporär entfernen, BEVOR irgendeine Migration laeuft: Bei einem
    # Bestands-Update sind die Trigger aus dem vorherigen App-Start bereits aktiv (sie
    # werden als Schema-Objekte persistiert) und blockieren jede Migration, die eine
    # bereits immutable Zeile per UPDATE aendern muss (z.B. Migration 122 gruppe_id-
    # Backfill auf Original-Journaleintraegen) - Absturz beim Start nach jedem Update
    # fuer Bestandskunden, siehe Issue #268-Folgefehler. _setup_gobd_triggers() erstellt
    # die Trigger am Ende von startup() ohnehin neu, das Entfernen hier ist folgenlos.
    with engine.connect() as conn:
        for trigger in [
            "protect_journal_update",
            "protect_journal_delete",
            "protect_tagesabschluesse_update",
            "protect_tagesabschluesse_delete",
            # Issue #375: fehlten hier bisher - jede Migration, die eine bereits immutable
            # vorsteuer_ansprueche-Zeile per UPDATE korrigieren muss, waere auf jeder
            # Bestandsinstallation am eigenen Trigger aus dem vorherigen App-Start gescheitert
            # (identisches Muster wie beim journal-Trigger oben, Issue #268-Folgefehler).
            "protect_vorsteuer_ansprueche_update",
            "protect_vorsteuer_ansprueche_delete",
            "protect_journal_anhaenge_delete",  # Issue #568
        ]:
            conn.execute(text(f"DROP TRIGGER IF EXISTS {trigger}"))
        conn.commit()

    # Frische DB: create_all hat bereits das aktuelle Schema angelegt (journal, nicht kassenbuch).
    # user_version ist noch 0, aber die ALTER-Migrationen wären falsch → direkt auf SCHEMA_VERSION.
    with engine.connect() as conn:
        hat_kassenbuch = conn.execute(text(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='kassenbuch'"
        )).scalar()
    if version == 0 and not hat_kassenbuch:
        _backup_datenbank()
        with engine.connect() as conn:
            conn.execute(text(f"PRAGMA user_version = {SCHEMA_VERSION}"))
            conn.commit()
        return

    _backup_datenbank()

    with engine.connect() as conn:
        if version < 1:
            # journal/kassenbuch – 1× PRAGMA für alle Spalten (Tabelle heißt noch kassenbuch bei version < 1)
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(kassenbuch)"))}
            for col_name, ddl in [
                ("kunde_id",        "INTEGER REFERENCES kunden(id)"),
                ("rechnung_id",     "INTEGER REFERENCES rechnungen(id)"),
                ("externe_belegnr", "VARCHAR(100)"),
                ("signatur",        "VARCHAR(64)"),
            ]:
                if col_name not in cols:
                    conn.execute(text(f"ALTER TABLE kassenbuch ADD COLUMN {col_name} {ddl}"))

            # rechnungen – 1× PRAGMA für alle Spalten
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(rechnungen)"))}
            for col_name, ddl in [
                ("bezahlt_betrag",  "NUMERIC(12,2) NOT NULL DEFAULT 0"),
                ("zahlungsstatus",  "VARCHAR(20) NOT NULL DEFAULT 'offen'"),
                ("leistungsdatum",  "DATE"),
                ("ist_entwurf",     "BOOLEAN NOT NULL DEFAULT 0"),
                ("storniert",       "BOOLEAN NOT NULL DEFAULT 0"),
                ("ausgegeben",      "BOOLEAN NOT NULL DEFAULT 0"),
            ]:
                if col_name not in cols:
                    conn.execute(text(f"ALTER TABLE rechnungen ADD COLUMN {col_name} {ddl}"))

            # tagesabschluesse – 1× PRAGMA für alle Spalten
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(tagesabschluesse)"))}
            for col_name, ddl in [
                ("zaehlung_json", "TEXT"),
                ("signatur",      "VARCHAR(64)"),
            ]:
                if col_name not in cols:
                    conn.execute(text(f"ALTER TABLE tagesabschluesse ADD COLUMN {col_name} {ddl}"))

            # unternehmen – 1× PRAGMA für alle Spalten
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(unternehmen)"))}
            for col_name, ddl in [
                ("handelsregister_nr",      "VARCHAR(100)"),
                ("handelsregister_gericht", "VARCHAR(100)"),
                ("logo_pfad",               "VARCHAR(500)"),
                ("mail_betreff_vorlage",    "VARCHAR(500)"),
                ("mail_text_vorlage",       "TEXT"),
                ("mail_signatur",           "TEXT"),
            ]:
                if col_name not in cols:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {col_name} {ddl}"))

            # kategorien – konto_skr03/04 waren von Anfang an im Modell, fehlen aber in sehr alten DBs
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(kategorien)"))}
            for col_name, ddl in [
                ("konto_skr03", "TEXT"),
                ("konto_skr04", "TEXT"),
                ("konto_skr49", "TEXT"),
                ("euer_zeile",  "INTEGER"),
                ("eks_kategorie", "TEXT"),
                ("vorsteuer_prozent", "NUMERIC(5,2) NOT NULL DEFAULT 100"),
                ("ist_system",  "BOOLEAN NOT NULL DEFAULT 0"),
                ("aktiv",       "BOOLEAN NOT NULL DEFAULT 1"),
            ]:
                if col_name not in cols:
                    conn.execute(text(f"ALTER TABLE kategorien ADD COLUMN {col_name} {ddl}"))

            # kategorien.ust_satz_standard
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(kategorien)"))}
            if "ust_satz_standard" not in cols:
                conn.execute(text(
                    "ALTER TABLE kategorien ADD COLUMN ust_satz_standard INTEGER NOT NULL DEFAULT 0"
                ))
                for name, satz in [
                    ("Betriebseinnahmen", 19), ("Betriebseinnahmen (7%)", 7),
                    ("Büromaterial", 19), ("Büroausstattung", 19), ("Porto & Versand", 19),
                    ("Telefon & Internet", 19), ("Software & Abonnements", 19),
                    ("Steuerberatung", 19), ("Rechts- & Beratungskosten", 19),
                    ("Buchführungskosten", 19), ("Miete Büro", 19), ("Nebenkosten Büro", 19),
                    ("KFZ-Kosten", 19), ("Reisekosten", 19), ("Fremdleistungen", 19),
                    ("Werbung & Marketing", 19), ("Bewirtungskosten", 19),
                    ("Fortbildung & Fachliteratur", 19), ("Sonstige Betriebsausgaben", 19),
                    ("Anlagevermögen (Kauf)", 19),
                    ("Geringwertige Wirtschaftsgüter (GWG)", 19),
                ]:
                    conn.execute(
                        text("UPDATE kategorien SET ust_satz_standard = :s WHERE name = :n"),
                        {"s": satz, "n": name},
                    )

            # ist_entwurf-Korrektur (wurde früher versehentlich mit DEFAULT 1 angelegt)
            conn.execute(text("UPDATE rechnungen SET ist_entwurf = 0 WHERE ist_entwurf = 1"))

            conn.execute(text("PRAGMA user_version = 1"))
            conn.commit()
            print("[Migration] Schema auf Version 1 gebracht")

        if version < 2:
            conn.execute(text("PRAGMA user_version = 2"))
            conn.commit()
            print("[Migration] Schema auf Version 2 gebracht")

        if version < 3:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "berufsbezeichnung" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN berufsbezeichnung VARCHAR(100)"))
            if "kammer_mitgliedschaft" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN kammer_mitgliedschaft VARCHAR(200)"))
            conn.execute(text("PRAGMA user_version = 3"))
            conn.commit()
            print("[Migration] Schema auf Version 3 gebracht (berufsbezeichnung, kammer_mitgliedschaft)")

        if version < 4:
            # Artikelstamm-Tabelle anlegen
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS artikel (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    artikelnummer VARCHAR(50) UNIQUE NOT NULL,
                    typ VARCHAR(20) NOT NULL,
                    bezeichnung VARCHAR(200) NOT NULL,
                    einheit VARCHAR(50) NOT NULL DEFAULT 'Stück',
                    steuersatz NUMERIC(5,2) NOT NULL DEFAULT 19,
                    vk_brutto NUMERIC(12,2) NOT NULL,
                    vk_netto NUMERIC(12,2) NOT NULL,
                    ek_netto NUMERIC(12,2),
                    ek_brutto NUMERIC(12,2),
                    lieferant_id INTEGER REFERENCES lieferanten(id),
                    lieferanten_artikelnr VARCHAR(100),
                    hersteller VARCHAR(100),
                    artikelcode VARCHAR(100),
                    beschreibung TEXT,
                    kategorie VARCHAR(100),
                    aktiv BOOLEAN NOT NULL DEFAULT 1,
                    erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP,
                    aktualisiert_am DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """))
            # artikel_id zu rechnungspositionen hinzufügen
            pos_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungspositionen)")).fetchall()}
            if "artikel_id" not in pos_cols:
                conn.execute(text("ALTER TABLE rechnungspositionen ADD COLUMN artikel_id INTEGER REFERENCES artikel(id)"))
            conn.execute(text("PRAGMA user_version = 4"))
            conn.commit()
            print("[Migration] Schema auf Version 4 gebracht (Artikelstamm)")

        if version < 5:
            # Typ-Umbenennung: eigenleistung → artikel
            conn.execute(text("UPDATE artikel SET typ = 'artikel' WHERE typ = 'eigenleistung'"))
            conn.execute(text("PRAGMA user_version = 5"))
            conn.commit()
            print("[Migration] Schema auf Version 5 gebracht (eigenleistung → artikel)")

        if version < 6:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "zahlungshinweis_aktiv" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN zahlungshinweis_aktiv INTEGER NOT NULL DEFAULT 1"))
            conn.execute(text("PRAGMA user_version = 6"))
            conn.commit()
            print("[Migration] Schema auf Version 6 gebracht (unternehmen.zahlungshinweis_aktiv)")

        if version < 7:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS ust_saetze (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    satz NUMERIC(5,2) NOT NULL UNIQUE,
                    bezeichnung VARCHAR(100),
                    ist_aktiv INTEGER NOT NULL DEFAULT 1,
                    ist_default INTEGER NOT NULL DEFAULT 0,
                    ist_standard INTEGER NOT NULL DEFAULT 0
                )
            """))
            # Standard-Sätze eintragen (nur wenn noch nicht vorhanden)
            for satz, bezeichnung, ist_default in [
                ("0.00", "Steuerfrei", 0),
                ("7.00", "Ermäßigt", 0),
                ("19.00", "Standard", 1),
            ]:
                existing = conn.execute(
                    text("SELECT id FROM ust_saetze WHERE satz = :s"), {"s": satz}
                ).fetchone()
                if not existing:
                    conn.execute(text(
                        "INSERT INTO ust_saetze (satz, bezeichnung, ist_aktiv, ist_default, ist_standard) "
                        "VALUES (:satz, :bez, 1, :def, 1)"
                    ), {"satz": satz, "bez": bezeichnung, "def": ist_default})
            conn.execute(text("PRAGMA user_version = 7"))
            conn.commit()
            print("[Migration] Schema auf Version 7 gebracht (ust_saetze)")

        if version < 8:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "pdf_vorlage" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN pdf_vorlage INTEGER NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 8"))
            conn.commit()
            print("[Migration] Schema auf Version 8 gebracht (unternehmen.pdf_vorlage)")

        if version < 9:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "externe_belegnr" not in cols:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN externe_belegnr VARCHAR(100)"))
            conn.execute(text("PRAGMA user_version = 9"))
            conn.commit()
            print("[Migration] Schema auf Version 9 gebracht (rechnungen.externe_belegnr)")

        if version < 10:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungspositionen)")).fetchall()}
            if "kategorie_id" not in cols:
                conn.execute(text("ALTER TABLE rechnungspositionen ADD COLUMN kategorie_id INTEGER REFERENCES kategorien(id)"))
            conn.execute(text("PRAGMA user_version = 10"))
            conn.commit()
            print("[Migration] Schema auf Version 10 gebracht (rechnungspositionen.kategorie_id)")

        if version < 11:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "unterschrift_bild" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN unterschrift_bild TEXT"))
            conn.execute(text("PRAGMA user_version = 11"))
            conn.commit()
            print("[Migration] Schema auf Version 11 gebracht (unternehmen.unterschrift_bild)")

        if version < 12:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "unterschrift_auf_rechnung" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN unterschrift_auf_rechnung INTEGER NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 12"))
            conn.commit()
            print("[Migration] Schema auf Version 12 gebracht (unternehmen.unterschrift_auf_rechnung)")

        if version < 13:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "standard_zahlungsziel" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN standard_zahlungsziel INTEGER NOT NULL DEFAULT 14"))
            conn.execute(text("PRAGMA user_version = 13"))
            conn.commit()
            print("[Migration] Schema auf Version 13 gebracht (unternehmen.standard_zahlungsziel)")

        if version < 14:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "qr_zahlung_aktiv" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN qr_zahlung_aktiv INTEGER NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 14"))
            conn.commit()
            print("[Migration] Schema auf Version 14 gebracht (unternehmen.qr_zahlung_aktiv)")

        if version < 15:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden)")).fetchall()}
            if "zugferd_aktiv" not in cols:
                conn.execute(text("ALTER TABLE kunden ADD COLUMN zugferd_aktiv INTEGER NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 15"))
            conn.commit()
            print("[Migration] Schema auf Version 15 gebracht (kunden.zugferd_aktiv)")

        if version < 16:
            kunden_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden)")).fetchall()}
            if "z_hd" not in kunden_cols:
                conn.execute(text("ALTER TABLE kunden ADD COLUMN z_hd VARCHAR(200)"))
            lief_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(lieferanten)")).fetchall()}
            if "z_hd" not in lief_cols:
                conn.execute(text("ALTER TABLE lieferanten ADD COLUMN z_hd VARCHAR(200)"))
            conn.execute(text("PRAGMA user_version = 16"))
            conn.commit()
            print("[Migration] Schema auf Version 16 gebracht (kunden.z_hd, lieferanten.z_hd)")

        if version < 17:
            # Tabelle kassenbuch → journal umbenennen.
            # create_all() legt 'journal' bereits leer an (neues Model) – diese leere
            # Tabelle muss zuerst weg, bevor die alte 'kassenbuch' umbenannt werden kann.
            vorhandene = {r[0] for r in conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ))}
            conn.execute(text("DROP TRIGGER IF EXISTS protect_kassenbuch_update"))
            conn.execute(text("DROP TRIGGER IF EXISTS protect_kassenbuch_delete"))
            if 'kassenbuch' in vorhandene:
                if 'journal' in vorhandene:
                    conn.execute(text("DROP TABLE journal"))
                conn.execute(text("ALTER TABLE kassenbuch RENAME TO journal"))
            conn.execute(text("PRAGMA user_version = 17"))
            conn.commit()
            print("[Migration] Schema auf Version 17 gebracht (kassenbuch → journal)")

        if version < 18:
            # Nummernkreis-Typ und -Bezeichnung umbenennen
            conn.execute(text(
                "UPDATE nummernkreise SET typ='journal', bezeichnung='Journal' WHERE typ='kassenbuch'"
            ))
            conn.execute(text("PRAGMA user_version = 18"))
            conn.commit()
            print("[Migration] Schema auf Version 18 gebracht (nummernkreise: kassenbuch → journal)")

        if version < 19:
            # Partielle Unique-Indizes: doppelte Kunden-/Lieferantennummern verhindern.
            # WHERE NOT NULL erlaubt mehrere Datensätze ohne Nummer (NULL).
            try:
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uix_kunden_kundennummer "
                    "ON kunden(kundennummer) WHERE kundennummer IS NOT NULL"
                ))
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uix_lieferanten_lieferantennummer "
                    "ON lieferanten(lieferantennummer) WHERE lieferantennummer IS NOT NULL"
                ))
            except Exception as e:
                print(f"[Migration] Warnung: Unique-Index konnte nicht angelegt werden (Duplikate vorhanden?): {e}")
            conn.execute(text("PRAGMA user_version = 19"))
            conn.commit()
            print("[Migration] Schema auf Version 19 gebracht (unique Kunden-/Lieferantennummern)")

        if version < 20:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for col_name, ddl in [
                ("geburtsdatum",  "DATE"),
                ("bg_nummer",     "VARCHAR(50)"),
                ("jobcenter_name","VARCHAR(200)"),
            ]:
                if col_name not in cols:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {col_name} {ddl}"))
            conn.execute(text("PRAGMA user_version = 20"))
            conn.commit()
            print("[Migration] Schema auf Version 20 gebracht (unternehmen: geburtsdatum, bg_nummer, jobcenter_name)")

        if version < 21:
            tables = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()}
            if "eks_einstellungen" not in tables:
                conn.execute(text(
                    "CREATE TABLE eks_einstellungen ("
                    "id INTEGER PRIMARY KEY,"
                    "taetigkeitsart_text VARCHAR(200),"
                    "taetigkeitsbeginn VARCHAR(7),"
                    "taetigkeitsende VARCHAR(7),"
                    "wohnung_gewerblich BOOLEAN NOT NULL DEFAULT 0,"
                    "gewerbliche_raeume VARCHAR(10),"
                    "gewerbliche_flaeche VARCHAR(20),"
                    "produkte_kostenfrei BOOLEAN NOT NULL DEFAULT 0,"
                    "personal_beschaeftigt BOOLEAN NOT NULL DEFAULT 0,"
                    "anzahl_beschaeftigte VARCHAR(10),"
                    "weiteres_personal BOOLEAN NOT NULL DEFAULT 0,"
                    "anzahl_weiteres_personal VARCHAR(10),"
                    "personal_ab VARCHAR(10),"
                    "umsatzsteuerpflichtig BOOLEAN NOT NULL DEFAULT 0,"
                    "zuschuss_erhalten BOOLEAN NOT NULL DEFAULT 0,"
                    "zuschuss_beantragt BOOLEAN NOT NULL DEFAULT 0,"
                    "darlehen BOOLEAN NOT NULL DEFAULT 0,"
                    "darlehen_hoehe VARCHAR(20),"
                    "darlehen_eingang VARCHAR(10),"
                    "darlehen_rueckzahlung_ab VARCHAR(10),"
                    "darlehen_tilgung VARCHAR(20),"
                    "darlehen_ausgaben_art VARCHAR(200),"
                    "darlehen_ausgaben_hoehe VARCHAR(20),"
                    "kind_ausserhalb BOOLEAN NOT NULL DEFAULT 0,"
                    "unterhalt BOOLEAN NOT NULL DEFAULT 0,"
                    "fahrten_betriebsstaette BOOLEAN NOT NULL DEFAULT 0,"
                    "km_einfach VARCHAR(10),"
                    "arbeitstage_pro_woche VARCHAR(5),"
                    "mehraufwand_verpflegung BOOLEAN NOT NULL DEFAULT 0,"
                    "arbeitstage_verpflegung VARCHAR(5),"
                    "aktualisiert_am DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)"
                ))
            conn.execute(text("PRAGMA user_version = 21"))
            conn.commit()
            print("[Migration] Schema auf Version 21 gebracht (eks_einstellungen)")

        if version < 22:
            # konten-Tabelle neu aufbauen: kontoart + kennung ergänzen, IBAN nullable,
            # Spalte bank → anbieter umbenennen, privat aus kontotyp entfernen
            tables = {r[0] for r in conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )).fetchall()}
            konten_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(konten)")).fetchall()} \
                if "konten" in tables else set()
            if "bank" in konten_cols:
                # Alte Schema-Version: bank → anbieter, kontoart + kennung ergänzen
                conn.execute(text("""
                    CREATE TABLE konten_new (
                        id          INTEGER PRIMARY KEY,
                        name        VARCHAR(100) NOT NULL,
                        anbieter    VARCHAR(100) NOT NULL,
                        kontoart    VARCHAR(30)  NOT NULL DEFAULT 'bank',
                        iban        VARCHAR(34),
                        bic         VARCHAR(11),
                        kennung     VARCHAR(200),
                        kontotyp    VARCHAR(20)  NOT NULL DEFAULT 'geschaeftlich',
                        ist_standard BOOLEAN     NOT NULL DEFAULT 0,
                        aktiv       BOOLEAN      NOT NULL DEFAULT 1,
                        erstellt_am DATETIME     DEFAULT (strftime('%Y-%m-%d %H:%M:%f', 'now'))
                    )
                """))
                conn.execute(text("""
                    INSERT INTO konten_new (id, name, anbieter, kontoart, iban, bic, kontotyp, ist_standard, aktiv, erstellt_am)
                    SELECT id, name, bank, 'bank', iban, bic,
                        CASE WHEN kontotyp = 'privat' THEN 'mischkonto' ELSE kontotyp END,
                        ist_standard, aktiv, erstellt_am
                    FROM konten
                """))
                conn.execute(text("DROP TABLE konten"))
                conn.execute(text("ALTER TABLE konten_new RENAME TO konten"))
            elif "konten" not in tables:
                # Ganz alte DB ohne konten-Tabelle: frisch anlegen
                conn.execute(text("""
                    CREATE TABLE konten (
                        id          INTEGER PRIMARY KEY,
                        name        VARCHAR(100) NOT NULL,
                        anbieter    VARCHAR(100) NOT NULL,
                        kontoart    VARCHAR(30)  NOT NULL DEFAULT 'bank',
                        iban        VARCHAR(34),
                        bic         VARCHAR(11),
                        kennung     VARCHAR(200),
                        kontotyp    VARCHAR(20)  NOT NULL DEFAULT 'geschaeftlich',
                        ist_standard BOOLEAN     NOT NULL DEFAULT 0,
                        aktiv       BOOLEAN      NOT NULL DEFAULT 1,
                        erstellt_am DATETIME     DEFAULT (strftime('%Y-%m-%d %H:%M:%f', 'now'))
                    )
                """))
            # else: Tabelle existiert bereits mit neuem Schema (create_all) → nur Index + Version
            conn.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uix_konten_iban ON konten(iban) WHERE iban IS NOT NULL"
            ))
            conn.execute(text("PRAGMA user_version = 22"))
            conn.commit()
            print("[Migration] Schema auf Version 22 gebracht (konten: kontoart, kennung, IBAN nullable)")

        if version < 23:
            # belege-Tabelle anlegen, beleg_id-FK zu rechnungen und journal
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS belege (
                    id           INTEGER PRIMARY KEY,
                    dateiname    VARCHAR(500) NOT NULL,
                    original_name VARCHAR(255) NOT NULL,
                    mime_type    VARCHAR(100),
                    dateigroesse INTEGER,
                    sha256       VARCHAR(64),
                    hochgeladen_am TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """))
            rechnungen_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "beleg_id" not in rechnungen_cols:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN beleg_id INTEGER REFERENCES belege(id)"))
            journal_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()}
            if "beleg_id" not in journal_cols:
                conn.execute(text("ALTER TABLE journal ADD COLUMN beleg_id INTEGER REFERENCES belege(id)"))
            conn.execute(text("PRAGMA user_version = 23"))
            conn.commit()
            print("[Migration] Schema auf Version 23 gebracht (belege-Tabelle, beleg_id in rechnungen + journal)")

        if version < 24:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(kategorien)")).fetchall()}
            if "aktiv" not in cols:
                conn.execute(text("ALTER TABLE kategorien ADD COLUMN aktiv BOOLEAN NOT NULL DEFAULT 1"))
            conn.execute(text("PRAGMA user_version = 24"))
            conn.commit()
            print("[Migration] Schema auf Version 24 gebracht (kategorien.aktiv)")

        if version < 25:
            # Kontonummern SKR03/SKR04 auf DATEV-Kontenrahmen 2026 korrigieren
            korrekturen = [
                # SKR03-Korrekturen
                ("AG-Anteil Sozialversicherung",        "konto_skr03", "4130"),
                ("Minijob / geringfügige Beschäftigung","konto_skr03", "4120"),
                ("Nebenkosten Büro",                    "konto_skr03", "4228"),
                ("Miete Einrichtung",                   "konto_skr03", "4200"),
                ("Betriebliche Abfallbeseitigung",       "konto_skr03", "4969"),
                ("Reparatur Anlagevermögen",             "konto_skr03", "4260"),
                ("Geringwertige Wirtschaftsgüter (GWG)","konto_skr03", "4855"),
                ("Telefon & Internet",                  "konto_skr03", "4920"),
                ("Büromaterial",                        "konto_skr03", "4930"),
                ("Porto & Versand",                     "konto_skr03", "4910"),
                ("Büroausstattung",                     "konto_skr03", "4985"),
                ("Steuerberatung",                      "konto_skr03", "4950"),
                ("Rechts- & Beratungskosten",           "konto_skr03", "4950"),
                ("Buchführungskosten",                  "konto_skr03", "4955"),
                ("Zinsen & Darlehenskosten",            "konto_skr03", "2140"),
                # SKR04-Korrekturen
                ("Berufsgenossenschaft",                "konto_skr04", "6120"),
                ("Betriebsversicherungen",              "konto_skr04", "6400"),
                ("Nebenkosten Büro",                    "konto_skr04", "6318"),
                ("Arbeitszimmer (anteilig)",             "konto_skr04", "6348"),
                ("Miete Einrichtung",                   "konto_skr04", "6318"),
                ("KFZ-Versicherung",                    "konto_skr04", "6520"),
                ("KFZ-Kosten",                          "konto_skr04", "6530"),
                ("KFZ-Reparatur",                       "konto_skr04", "6450"),
                ("Bewirtungskosten",                    "konto_skr04", "6640"),
                ("Reisekosten – Nebenkosten",           "konto_skr04", "6644"),
                ("Telefon & Internet",                  "konto_skr04", "6805"),
                ("Porto & Versand",                     "konto_skr04", "6800"),
                ("Büroausstattung",                     "konto_skr04", "6845"),
                ("Software & Abonnements",              "konto_skr04", "6820"),
                ("Fortbildung & Fachliteratur",          "konto_skr04", "6821"),
                ("Steuerberatung",                      "konto_skr04", "6825"),
                ("Rechts- & Beratungskosten",           "konto_skr04", "6825"),
                ("Buchführungskosten",                  "konto_skr04", "6830"),
                ("Reparatur Anlagevermögen",             "konto_skr04", "6335"),
                ("Betriebliche Abfallbeseitigung",       "konto_skr04", "6859"),
                ("Geringwertige Wirtschaftsgüter (GWG)","konto_skr04", "6845"),
                ("Sonstige Betriebsausgaben",           "konto_skr04", "6850"),
                ("Zinsen & Darlehenskosten",            "konto_skr04", "7330"),
                ("Personalkosten Familienangehörige",   "konto_skr04", "6050"),
            ]
            for name, spalte, wert in korrekturen:
                conn.execute(
                    text(f"UPDATE kategorien SET {spalte} = :w WHERE name = :n"),
                    {"w": wert, "n": name},
                )
            conn.execute(text("PRAGMA user_version = 25"))
            conn.commit()
            print("[Migration] Schema auf Version 25 gebracht (Kontonummern SKR03/SKR04 auf DATEV 2026 korrigiert)")

        if version < 26:
            # EÜR-Zeilennummern auf Anlage EÜR 2025 korrigieren
            euer_korrekturen = [
                ("Betriebseinnahmen",                      12),
                ("Betriebseinnahmen (0%)",                 12),
                ("Wareneinkauf",                           27),
                ("Wareneinkauf (7%)",                      27),
                ("Wareneinkauf EU",                        27),
                ("Wareneinkauf Nicht-EU",                  27),
                ("Löhne & Gehälter",                      30),
                ("Löhne & Gehälter Teilzeit",            30),
                ("AG-Anteil Sozialversicherung",          30),
                ("Minijob / geringfügige Beschäftigung",  30),
                ("Personalkosten Familienangehörige",      30),
                ("Fremdleistungen",                        29),
                ("Miete Büro (19%)",                       39),
                ("Miete Büro (0%)",                        39),
                ("Nebenkosten Büro",                       41),
                ("Arbeitszimmer (anteilig)",               65),
                ("Betriebsversicherungen",                 49),
                ("Berufsgenossenschaft",                   49),
                ("Werbung & Marketing",                    54),
                ("KFZ-Steuer",                             69),
                ("KFZ-Versicherung",                       69),
                ("KFZ-Kosten",                             70),
                ("KFZ-Leasing",                            68),
                ("KFZ-Reparatur",                          70),
                ("Reparatur Anlagevermögen",               48),
                ("Miete Einrichtung",                      47),
                ("Betriebliche Abfallbeseitigung",         52),
                ("Reisekosten – Übernachtung",            44),
                ("Reisekosten – Nebenkosten",             44),
                ("Reisekosten – ÖPNV",                   70),
                ("Büromaterial",                           51),
                ("Büroausstattung",                        51),
                ("Porto & Versand",                        51),
                ("Geringwertige Wirtschaftsgüter (GWG)",  36),
                ("Telefon & Internet",                     43),
                ("Steuerberatung",                         46),
                ("Rechts- & Beratungskosten",             46),
                ("Buchführungskosten",                     46),
                ("Fortbildung & Fachliteratur",            45),
                ("Bankgebühren",                           60),
                ("Bewirtungskosten",                       63),
                ("Sonstige Betriebsausgaben",              60),
                ("Zinsen & Darlehenskosten",               56),
                ("Umsatzsteuer-Zahlung FA",                58),
            ]
            for name, zeile in euer_korrekturen:
                conn.execute(
                    text("UPDATE kategorien SET euer_zeile = :z WHERE name = :n"),
                    {"z": zeile, "n": name},
                )
            conn.execute(text("PRAGMA user_version = 26"))
            conn.commit()
            print("[Migration] Schema auf Version 26 gebracht (EÜR-Zeilennummern auf Anlage EÜR 2025 korrigiert)")

        if version < 27:
            # kategorien: Default-Spalten + user_modified-Flags
            cols_kat = {r[1] for r in conn.execute(text("PRAGMA table_info(kategorien)")).fetchall()}
            for col, ddl in [
                ("konto_skr03_default",  "ALTER TABLE kategorien ADD COLUMN konto_skr03_default TEXT"),
                ("konto_skr04_default",  "ALTER TABLE kategorien ADD COLUMN konto_skr04_default TEXT"),
                ("user_modified_skr03",  "ALTER TABLE kategorien ADD COLUMN user_modified_skr03 INTEGER NOT NULL DEFAULT 0"),
                ("user_modified_skr04",  "ALTER TABLE kategorien ADD COLUMN user_modified_skr04 INTEGER NOT NULL DEFAULT 0"),
            ]:
                if col not in cols_kat:
                    conn.execute(text(ddl))
            # Aktuelle Werte als Default einfrieren (einmalig)
            conn.execute(text("UPDATE kategorien SET konto_skr03_default = konto_skr03 WHERE konto_skr03_default IS NULL"))
            conn.execute(text("UPDATE kategorien SET konto_skr04_default = konto_skr04 WHERE konto_skr04_default IS NULL"))
            # journal: Kontonummer-Snapshot-Spalten
            cols_j = {r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()}
            for col, ddl in [
                ("konto_skr03", "ALTER TABLE journal ADD COLUMN konto_skr03 TEXT"),
                ("konto_skr04", "ALTER TABLE journal ADD COLUMN konto_skr04 TEXT"),
            ]:
                if col not in cols_j:
                    conn.execute(text(ddl))
            conn.execute(text("PRAGMA user_version = 27"))
            conn.commit()
            print("[Migration] Schema auf Version 27 gebracht (kategorien: Default-Konten + user_modified; journal: konto-Snapshot)")

        if version < 28:
            # journal: USt-Gegenkonten-Snapshot
            cols_j = {r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()}
            for col, ddl in [
                ("konto_ust_skr03", "ALTER TABLE journal ADD COLUMN konto_ust_skr03 TEXT"),
                ("konto_ust_skr04", "ALTER TABLE journal ADD COLUMN konto_ust_skr04 TEXT"),
            ]:
                if col not in cols_j:
                    conn.execute(text(ddl))
            conn.execute(text("PRAGMA user_version = 28"))
            conn.commit()
            print("[Migration] Schema auf Version 28 gebracht (journal: USt-Gegenkonto-Snapshot)")

        if version < 29:
            # konten: stray 'bank'-Spalte entfernen falls Migration 22 sie nicht bereinigt hat
            konten_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(konten)")).fetchall()}
            if "bank" in konten_cols:
                conn.execute(text("""
                    CREATE TABLE konten_new (
                        id           INTEGER PRIMARY KEY,
                        name         VARCHAR(100) NOT NULL,
                        anbieter     VARCHAR(100) NOT NULL,
                        kontoart     VARCHAR(30)  NOT NULL DEFAULT 'bank',
                        iban         VARCHAR(34),
                        bic          VARCHAR(11),
                        kennung      VARCHAR(200),
                        kontotyp     VARCHAR(20)  NOT NULL DEFAULT 'geschaeftlich',
                        ist_standard BOOLEAN      NOT NULL DEFAULT 0,
                        aktiv        BOOLEAN      NOT NULL DEFAULT 1,
                        erstellt_am  DATETIME     DEFAULT (strftime('%Y-%m-%d %H:%M:%f', 'now'))
                    )
                """))
                anbieter_src = "anbieter" if "anbieter" in konten_cols else "bank"
                conn.execute(text(f"""
                    INSERT INTO konten_new (id, name, anbieter, kontoart, iban, bic, kennung, kontotyp, ist_standard, aktiv, erstellt_am)
                    SELECT id, name, {anbieter_src}, kontoart, iban, bic, kennung, kontotyp, ist_standard, aktiv, erstellt_am
                    FROM konten
                """))
                conn.execute(text("DROP TABLE konten"))
                conn.execute(text("ALTER TABLE konten_new RENAME TO konten"))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uix_konten_iban ON konten(iban) WHERE iban IS NOT NULL"))
                print("[Migration] konten: stray 'bank'-Spalte entfernt")
            conn.execute(text("PRAGMA user_version = 29"))
            conn.commit()
            print("[Migration] Schema auf Version 29 gebracht (konten: bank-Spalte bereinigt)")

        if version < 30:
            # rechnungen: leistungsdatum → leistung_von umbenennen + leistung_bis hinzufügen
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "leistungsdatum" in cols and "leistung_von" not in cols:
                conn.execute(text("ALTER TABLE rechnungen RENAME COLUMN leistungsdatum TO leistung_von"))
            if "leistung_bis" not in cols:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN leistung_bis DATE"))
            conn.execute(text("PRAGMA user_version = 30"))
            conn.commit()
            print("[Migration] Schema auf Version 30 gebracht (leistungsdatum → leistung_von + leistung_bis)")

        if version < 31:
            # Skonto: unternehmen (Standard), kunden (kundenspezifisch), rechnungen (je Rechnung)
            cols_unt = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for col, ddl in [
                ("standard_skonto_prozent", "ALTER TABLE unternehmen ADD COLUMN standard_skonto_prozent NUMERIC(5,2)"),
                ("standard_skonto_tage",    "ALTER TABLE unternehmen ADD COLUMN standard_skonto_tage INTEGER"),
            ]:
                if col not in cols_unt:
                    conn.execute(text(ddl))
            cols_kun = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden)")).fetchall()}
            for col, ddl in [
                ("skonto_prozent", "ALTER TABLE kunden ADD COLUMN skonto_prozent NUMERIC(5,2)"),
                ("skonto_tage",    "ALTER TABLE kunden ADD COLUMN skonto_tage INTEGER"),
            ]:
                if col not in cols_kun:
                    conn.execute(text(ddl))
            cols_rec = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            for col, ddl in [
                ("skonto_prozent", "ALTER TABLE rechnungen ADD COLUMN skonto_prozent NUMERIC(5,2)"),
                ("skonto_tage",    "ALTER TABLE rechnungen ADD COLUMN skonto_tage INTEGER"),
            ]:
                if col not in cols_rec:
                    conn.execute(text(ddl))
            conn.execute(text("PRAGMA user_version = 31"))
            conn.commit()
            print("[Migration] Schema auf Version 31 gebracht (Skonto: unternehmen + kunden + rechnungen)")

        if version < 32:
            # artikel: kategorie → gruppe umbenennen
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(artikel)")).fetchall()}
            if "kategorie" in cols and "gruppe" not in cols:
                conn.execute(text("ALTER TABLE artikel RENAME COLUMN kategorie TO gruppe"))
            conn.execute(text("PRAGMA user_version = 32"))
            conn.commit()
            print("[Migration] Schema auf Version 32 gebracht (artikel: kategorie → gruppe)")

        if version < 33:
            # Neue Tabelle artikel_gruppen
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS artikel_gruppen (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    typ TEXT NOT NULL,
                    name TEXT NOT NULL,
                    aktiv BOOLEAN NOT NULL DEFAULT 1,
                    erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(typ, name)
                )
            """))
            # FK-Spalte gruppe_id zu artikel hinzufügen
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(artikel)")).fetchall()}
            if "gruppe_id" not in cols:
                conn.execute(text("ALTER TABLE artikel ADD COLUMN gruppe_id INTEGER REFERENCES artikel_gruppen(id)"))
            # Bestehende Text-Werte in artikel_gruppen migrieren
            if "gruppe" in cols:
                rows = conn.execute(text(
                    "SELECT DISTINCT typ, gruppe FROM artikel WHERE gruppe IS NOT NULL AND gruppe != ''"
                )).fetchall()
                for typ, name in rows:
                    conn.execute(text(
                        "INSERT OR IGNORE INTO artikel_gruppen (typ, name) VALUES (:typ, :name)"
                    ), {"typ": typ, "name": name})
                conn.execute(text("""
                    UPDATE artikel SET gruppe_id = (
                        SELECT id FROM artikel_gruppen
                        WHERE artikel_gruppen.typ = artikel.typ
                        AND artikel_gruppen.name = artikel.gruppe
                    )
                    WHERE gruppe IS NOT NULL AND gruppe != ''
                """))
                conn.execute(text("ALTER TABLE artikel DROP COLUMN gruppe"))
            conn.execute(text("PRAGMA user_version = 33"))
            conn.commit()
            print("[Migration] Schema auf Version 33 gebracht (artikel_gruppen + artikel.gruppe_id FK)")

        if version < 34:
            # rechnungen: storno_grund hinzufügen
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "storno_grund" not in cols:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN storno_grund VARCHAR(500)"))
            conn.execute(text("PRAGMA user_version = 34"))
            conn.commit()
            print("[Migration] Schema auf Version 34 gebracht (rechnungen.storno_grund)")

        if version < 35:
            # kategorien: beschreibung hinzufügen + Default-Beispiele für Standardkategorien
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(kategorien)")).fetchall()}
            if "beschreibung" not in cols:
                conn.execute(text("ALTER TABLE kategorien ADD COLUMN beschreibung TEXT"))
            # Default-Beschreibungen für Standardkategorien (nur setzen wenn noch leer)
            defaults = {
                "Betriebseinnahmen (19%)":        "z. B. Honorare, Rechnungen an Kunden mit 19 % USt (Regelbesteuerung)",
                "Betriebseinnahmen (7%)":         "z. B. Einnahmen mit 7 % USt (Lebensmittel, Bücher, Zeitschriften)",
                "Betriebseinnahmen (0%)":         "z. B. Einnahmen als Kleinunternehmer (§ 19 UStG) oder steuerfreie Umsätze",
                "Sonstige Einnahmen":             "z. B. Entschädigungen, Schadensersatz, einmalige Nebeneinnahmen",
                "Zuwendungen von Dritten":        "z. B. Fördermittel, Zuschüsse, Transferleistungen",
                "Umsatzsteuer-Erstattung FA":     "Erstattung vom Finanzamt nach USt-Voranmeldung (Überschuss der Vorsteuer)",
                "Vorsteuererstattung FA":         "Erstattung vom Finanzamt nach Voranmeldung",
                "Eigenverbrauch von Waren (19%)": "Entnahme von Waren für private Zwecke (19 % USt auf Einkaufspreis)",
                "Eigenverbrauch von Waren (7%)":  "Entnahme von Waren für private Zwecke (7 % USt auf Einkaufspreis)",
                "Wareneinkauf":                   "z. B. Waren für den Wiederverkauf (19 % USt)",
                "Wareneinkauf (7%)":              "z. B. Waren für den Wiederverkauf mit 7 % USt",
                "Wareneinkauf EU":                "z. B. Waren von EU-Lieferanten (innergemeinschaftlicher Erwerb); Käufer muss gültige USt-IdNr haben",
                "Innergemeinschaftliche Lieferungen": "Lieferung an Unternehmen mit USt-IdNr in einem anderen EU-Mitgliedstaat (§4 Nr. 1b UStG); 0 % USt; UStVA KZ 41; Zusammenfassende Meldung erforderlich",
                "EU-Dienstleistungen (§13b Abs. 1)":  "Bezug von Dienstleistungen eines im EU-Ausland ansässigen Unternehmers (z.B. Google Ads, AWS, Beratung). Reverse Charge: Du schuldest die USt (KZ 46/47) und kannst sie als Vorsteuer (KZ 67) abziehen. Rechnungsbetrag = Nettobetrag.",
                "Bauleistungen / §13b Abs. 2":         "Bauleistungen, Gebäudereinigung, Sicherheitsdienstleistungen, Metallieferungen – auch von inländischen Unternehmen. Reverse Charge: Leistungsempfänger schuldet die USt (KZ 84/85), Vorsteuer KZ 67. Rechnungsbetrag = Nettobetrag.",
                "Wareneinkauf Nicht-EU":          "z. B. Importe aus Drittländern (Einfuhrumsatzsteuer beachten)",
                "Löhne & Gehälter":              "z. B. Bruttogehalt Vollzeitkräfte inkl. Sozialversicherungsabgaben",
                "Löhne & Gehälter Teilzeit":     "z. B. Bruttogehalt Teilzeitkräfte inkl. Sozialversicherungsabgaben",
                "Minijob / geringfügige Beschäftigung": "z. B. Aushilfen bis 556 €/Monat (pauschale Abgaben)",
                "Personalkosten Familienangehörige": "z. B. Arbeitsvertrag mit Ehepartner oder Kindern (Fremdvergleich beachten)",
                "AG-Anteil Sozialversicherung":  "z. B. Arbeitgeberanteil Renten-, Kranken-, Pflege-, Arbeitslosenversicherung",
                "Fremdleistungen":               "z. B. Subunternehmer, externe Dienstleister, Honorare Dritter",
                "Miete Büro (19%)":              "z. B. Büromiete mit 19 % USt (gewerbliche Vermietung)",
                "Miete Büro (0%)":               "z. B. Büromiete ohne USt (private Vermietung)",
                "Nebenkosten Büro":              "z. B. Strom, Wasser, Heizung, Reinigung für Büroräume",
                "Arbeitszimmer (anteilig)":      "z. B. anteiliger Abzug bei Homeoffice: Fläche des Arbeitszimmers ÷ Gesamtfläche × Jahresmiete",
                "Büromaterial":                  "z. B. Stifte, Papier, Druckerpatronen, Ordner, Heftklammern, Briefumschläge",
                "Büroausstattung":               "z. B. Schreibtisch, Bürostühle, Regale, Lampen (über GWG-Grenze: Abschreibung nötig)",
                "Porto & Versand":               "z. B. Briefmarken, Paketversand, Kurierdienste",
                "Geringwertige Wirtschaftsgüter (GWG)": "z. B. Technik und Einrichtung bis 800 € netto – sofort abschreibbar im Kaufjahr",
                "Telefon & Internet":            "z. B. Mobilfunkvertrag, DSL/Glasfaser, VOIP, Videokonferenz-Abo",
                "Werbung & Marketing":           "z. B. Anzeigen, Flyer, Visitenkarten, Website, Social-Media-Werbung, Messen",
                "KFZ-Kosten":                    "z. B. Kraftstoff (Benzin/Diesel/Strom), Motoröl für betriebliche Fahrten",
                "KFZ-Steuer":                    "z. B. jährliche Kfz-Steuer für betrieblich genutzte Fahrzeuge",
                "KFZ-Versicherung":              "z. B. Haftpflicht- und Kaskoversicherung für betriebliche Fahrzeuge",
                "KFZ-Leasing":                   "z. B. monatliche Leasingraten für betrieblich genutzte Fahrzeuge",
                "KFZ-Reparatur":                 "z. B. Werkstattrechnung, TÜV/HU, Reifenwechsel, Reifenkauf",
                "Fahrtkosten Privat-PKW (0,10 €/km)": "z. B. betriebliche Fahrten mit privatem PKW – 0,10 €/km Pauschale (Fahrtenbuch nötig)",
                "Reisekosten – Übernachtung":   "z. B. Hotel, Pension, Ferienwohnung auf Dienstreisen",
                "Reisekosten – Nebenkosten":    "z. B. Taxi, Mietwagen, Gepäckgebühren, Reiseversicherung auf Dienstreisen",
                "Reisekosten – ÖPNV":           "z. B. Bahn, Bus, U-Bahn, Straßenbahn für betriebliche Fahrten",
                "Verpflegungsmehraufwand":      "z. B. Tagespauschalen auf Dienstreisen: 8 € (bis 8 Std.), 14 € (ab 8 Std.), 28 € (ganztägig)",
                "Bewirtungskosten":             "z. B. Geschäftsessen mit Kunden oder Partnern; ertragsteuerlich 70 % abziehbar (§ 4 Abs. 5 Nr. 2 EStG), Vorsteuer zu 100 % abzugsfähig; Anlass und Teilnehmer auf dem Beleg notieren",
                "Bewirtungskosten (nicht abzugsfähig)": "Der ertragsteuerlich nicht abziehbare 30 %-Anteil von Bewirtungskosten (§ 4 Abs. 5 Nr. 2 EStG); Vorsteuer trotzdem zu 100 % abzugsfähig",
                "Steuerberatung":               "z. B. Steuerberater-Honorar, Jahresabschluss, Lohnbuchhaltung",
                "Rechts- & Beratungskosten":   "z. B. Anwaltskosten, Unternehmensberatung, Notargebühren",
                "Buchführungskosten":           "z. B. Buchhaltungssoftware-Abo, externe Buchführung",
                "Betriebsversicherungen":       "z. B. Betriebshaftpflicht, Inhaltsversicherung, Cyberversicherung, Rechtsschutz",
                "Berufsgenossenschaft":         "z. B. gesetzliche Unfallversicherung (Beiträge zur Berufsgenossenschaft)",
                "Fortbildung & Fachliteratur":  "z. B. Kurse, Seminare, Webinare, Fachbücher, Fachjournale, Online-Lernplattformen",
                "Software & Abonnements":       "z. B. Office-Lizenzen, Cloud-Dienste, SaaS-Tools, App-Abos",
                "Bankgebühren":                 "z. B. Kontoführungsgebühren, Überweisungsgebühren, EC-Terminal-Kosten",
                "Zinsen & Darlehenskosten":    "z. B. Bankzinsen auf Betriebskredit, Kreditgebühren, Finanzierungskosten",
                "Kredittilgung":               "z. B. monatliche Tilgungsraten – kein Betriebsaufwand, nur Geldabfluss",
                "Umsatzsteuer-Zahlung FA":     "z. B. monatliche oder quartalsweise USt-Vorauszahlung ans Finanzamt",
                "Sonstige Betriebsausgaben":   "z. B. Kleinbeträge ohne eigene Kategorie – bei wachsenden Beträgen eigene Kategorie anlegen",
                "Reparatur Anlagevermögen":    "z. B. Reparatur von Maschinen, Geräten, IT-Ausstattung, Gebäudeteilen",
                "Miete Einrichtung":           "z. B. Miete oder Leasing von Büroausstattung, Maschinen oder Geräten",
                "Betriebliche Abfallbeseitigung": "z. B. Entsorgungskosten, Containerdienst, Sonderabfall-Entsorgung",
                "Mitgliedsbeiträge":           "z. B. IHK-Beitrag, Berufsverbände, Wirtschaftsvereinigungen, Fachverbände",
                "Spenden (betrieblich)":       "Betrieblich veranlasste Spenden (z. B. über Berufsverband). Achtung: Private Spenden sind keine Betriebsausgaben und gehören nicht hierher – sie werden in der Einkommensteuererklärung als Sonderausgaben abgesetzt.",
                "Gewerbesteuer":               "z. B. vierteljährliche Gewerbesteuer-Vorauszahlungen oder Jahresausgleich",
                "Anlagevermögen (Kauf)":       "z. B. Computer, Maschinen, Geräte über 800 € netto – für Fahrzeuge bitte 'KFZ (Kauf)' verwenden (Anlage AVEÜR)",
                "KFZ (Kauf)":                  "Kauf eines Kraftfahrzeugs über 800 € netto (Anlage AVEÜR: Kategorie Kraftfahrzeuge) – laufende KFZ-Kosten separat unter KFZ-Kosten / KFZ-Versicherung etc. buchen",
                "EDV / Software (Sofortabschreibung)": "Hardware (PC, Laptop, Tablet, Smartphone, Drucker) und Software. Zweistufig buchen: 1. Kauf hier als Anlage (SKR03 0490), 2. im selben Jahr volle AfA über 'Abschreibungen (AfA)'. Wahlrecht auf Nutzungsdauer 1 Jahr nach BMF 26.02.2021 (§ 7 Abs. 1 EStG) – muss ins Bestandsverzeichnis, KEIN GWG!",
                "Forderungsausfall":           "Uneinbringliche Forderungen (Kundeninsolvenz, endgültige Zahlungsverweigerung). Nur für USt-Pflichtige: Korrekturbuchung nach §17 UStG wird automatisch erstellt.",
                "Abschreibungen (AfA)":        "z. B. Jahres-AfA für Wirtschaftsgüter des Anlagevermögens (vom Steuerberater berechnet)",
                "Investition aus Zuwendung Dritter": "z. B. Anschaffungen die aus Fördergeldern oder Zuschüssen finanziert wurden",
                "Gewährte Skonti":             "Skonto den du Kunden gewährst – wird automatisch beim Buchen einer Zahlung mit Skonto zugewiesen (Erlösschmälerung)",
                "Erhaltene Skonti":            "Skonto den du von Lieferanten erhältst – wird automatisch beim Buchen einer Eingangsrechnung mit Skonto zugewiesen (Aufwandsminderung)",
                "Privatentnahme":              "z. B. Bargeld-Entnahme für private Zwecke – kein Betriebsaufwand",
                "Privateinlage":               "z. B. Einzahlung eigener privater Mittel ins Unternehmen",
                "Einkommensteuer-Vorauszahlung": "vierteljährliche Vorauszahlungen ans Finanzamt (fällig: 10. März, 10. Juni, 10. September, 10. Dezember)",
                "Krankenversicherung (Pflicht)": "z. B. Beiträge zur gesetzlichen oder privaten Krankenversicherung",
                "Pflegeversicherung (Pflicht)": "z. B. Beiträge zur gesetzlichen oder privaten Pflegeversicherung",
                "Rentenversicherung (freiwillig)": "z. B. freiwillige Beiträge zur gesetzlichen Rentenversicherung",
                "Riester-Beiträge":            "z. B. Beiträge zur Riester-Rente (staatlich gefördert, Zulageantrag nötig)",
                "Sonstige Absetzungen":        "z. B. weitere abzugsfähige Versicherungen oder Vorsorgeaufwendungen",
                "Umsatzsteuer (vereinnahmt)":  "Korrekturbuchung für vereinnahmte Umsatzsteuer, die ans Finanzamt abgeführt wird",
                "USt auf Eigenverbrauch":      "Korrekturbuchung für Umsatzsteuer auf Eigenverbrauch von Waren",
            }
            for name, beschreibung in defaults.items():
                conn.execute(text(
                    "UPDATE kategorien SET beschreibung = :b WHERE name = :n AND (beschreibung IS NULL OR beschreibung = '')"
                ), {"n": name, "b": beschreibung})
            conn.execute(text("PRAGMA user_version = 35"))
            conn.commit()
            print(f"[Migration] Schema auf Version 35 gebracht (kategorien.beschreibung + {len(defaults)} Default-Beschreibungen)")

        if version < 36:
            # Fehlende Beschreibungen für Kategorien mit abweichendem Namen nachrüsten
            name_fixes = {
                "Betriebseinnahmen":        "z. B. Honorare, Rechnungen an Kunden (Regelbesteuerung)",
                "Fahrtkosten (km-Pauschale)": "z. B. betriebliche Fahrten mit privatem PKW – 0,30 €/km Pauschale (Fahrtenbuch oder Aufzeichnung nötig)",
            }
            for name, beschreibung in name_fixes.items():
                conn.execute(text(
                    "UPDATE kategorien SET beschreibung = :b WHERE name = :n AND (beschreibung IS NULL OR beschreibung = '')"
                ), {"n": name, "b": beschreibung})
            conn.execute(text("PRAGMA user_version = 36"))
            conn.commit()
            print("[Migration] Schema auf Version 36 gebracht (fehlende Kategorie-Beschreibungen ergänzt)")

        if version < 37:
            # Gutschrift: dokument_typ + gutschrift_zu_rechnung_id
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "dokument_typ" not in cols:
                conn.execute(text(
                    "ALTER TABLE rechnungen ADD COLUMN dokument_typ VARCHAR(20) NOT NULL DEFAULT 'Rechnung'"
                ))
            if "gutschrift_zu_rechnung_id" not in cols:
                conn.execute(text(
                    "ALTER TABLE rechnungen ADD COLUMN gutschrift_zu_rechnung_id INTEGER REFERENCES rechnungen(id)"
                ))
            conn.execute(text("PRAGMA user_version = 37"))
            conn.commit()
            print("[Migration] Schema auf Version 37 gebracht (rechnungen: dokument_typ + gutschrift_zu_rechnung_id)")

        if version < 38:
            # Differenzbesteuerung §25a UStG: Flag auf Artikel und Rechnungspositionen
            cols_a = {r[1] for r in conn.execute(text("PRAGMA table_info(artikel)")).fetchall()}
            if "differenzbesteuerung" not in cols_a:
                conn.execute(text(
                    "ALTER TABLE artikel ADD COLUMN differenzbesteuerung BOOLEAN NOT NULL DEFAULT 0"
                ))
            cols_p = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungspositionen)")).fetchall()}
            if "differenzbesteuerung" not in cols_p:
                conn.execute(text(
                    "ALTER TABLE rechnungspositionen ADD COLUMN differenzbesteuerung BOOLEAN NOT NULL DEFAULT 0"
                ))
            conn.execute(text("PRAGMA user_version = 38"))
            conn.commit()
            print("[Migration] Schema auf Version 38 gebracht (differenzbesteuerung §25a UStG)")

        if version < 39:
            # 'Bewirtungskosten (nicht abzugsfähig)': eks_kategorie war fälschlicherweise 'B14_5'.
            # Der steuerlich nicht abziehbare Anteil ist beim Jobcenter keine notwendige Betriebsausgabe
            # und darf die EKS-Einkommensberechnung nicht mindern.
            conn.execute(text("""
                UPDATE kategorien
                SET eks_kategorie = NULL
                WHERE name = 'Bewirtungskosten (nicht abzugsfähig)'
                  AND eks_kategorie = 'B14_5'
            """))
            conn.execute(text("PRAGMA user_version = 39"))
            conn.commit()
            print("[Migration] Schema auf Version 39 gebracht (Bewirtungskosten nicht abzugsfähig: eks_kategorie → NULL)")

        if version < 40:
            # journal.vorsteuer_betrag: tatsächlich abziehbarer Vorsteuer-Anteil
            # Berücksichtigt vorsteuer_prozent der Kategorie (z.B. 70% bei Bewirtungskosten).
            # Für ältere Einträge bleibt der Wert 0 – korrekte Werte ab diesem Release.
            cols_j = {r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()}
            if "vorsteuer_betrag" not in cols_j:
                conn.execute(text(
                    "ALTER TABLE journal ADD COLUMN vorsteuer_betrag NUMERIC(12,2) NOT NULL DEFAULT 0"
                ))
            conn.execute(text("PRAGMA user_version = 40"))
            conn.commit()
            print("[Migration] Schema auf Version 40 gebracht (journal.vorsteuer_betrag)")

        if version < 41:
            # Privatentnahme / Privateinlage: euer_zeile war None, muss 106/107 sein.
            # Anlage EÜR 2025 Zeile 106 = Entnahmen, Zeile 107 = Einlagen (Hinweiszeilen,
            # fließen nicht in den Gewinn ein, müssen aber ausgewiesen werden).
            conn.execute(text(
                "UPDATE kategorien SET euer_zeile = 106 WHERE name = 'Privatentnahme' AND euer_zeile IS NULL"
            ))
            conn.execute(text(
                "UPDATE kategorien SET euer_zeile = 107 WHERE name = 'Privateinlage' AND euer_zeile IS NULL"
            ))
            conn.execute(text("PRAGMA user_version = 41"))
            conn.commit()
            print("[Migration] Schema auf Version 41 (Privatentnahme Z106 / Privateinlage Z107)")

        if version < 42:
            # EDV / Software (Sofortabschreibung): war fälschlicherweise kontenart=Aufwand.
            # BMF-Schreiben 26.02.2021 gewährt Wahlrecht auf Nutzungsdauer 1 Jahr (§ 7 Abs. 1 EStG),
            # ist aber KEIN GWG (§ 6 Abs. 2 EStG). Wirtschaftsgut muss ins Bestandsverzeichnis,
            # Buchung läuft über Anlagekonto + separate AfA im selben Jahr.
            # → kontenart Anlage, SKR03 0650 (fehlerhaft, v44 korrigiert auf 0490), SKR04 0490 (fehlerhaft, v44 korrigiert auf 0650).
            conn.execute(text("""
                UPDATE kategorien
                SET kontenart = 'Anlage',
                    konto_skr03_default = '0650',
                    konto_skr04_default = '0490',
                    konto_skr03 = CASE WHEN user_modified_skr03 = 0 THEN '0650' ELSE konto_skr03 END,
                    konto_skr04 = CASE WHEN user_modified_skr04 = 0 THEN '0490' ELSE konto_skr04 END,
                    eks_kategorie = 'B8',
                    euer_zeile = NULL
                WHERE name = 'EDV / Software (Sofortabschreibung)' AND ist_system = 1
            """))
            conn.execute(text("PRAGMA user_version = 42"))
            conn.commit()
            print("[Migration] Schema auf Version 42 (EDV/Software: Aufwand→Anlage, B10→B8)")

        if version < 43:
            # journal.km_anzahl: Kilometeranzahl für km-Pauschale-Buchungen (Fahrtkosten Privat-PKW).
            # Optional – nur bei Fahrtkosten relevant. EÜR rechnet km × 0,30 €, EKS km × 0,10 €.
            # Ohne Eintrag: EKS-Berechnung fällt auf brutto_betrag zurück (Rückwärtskompatibilität).
            cols_j = {r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()}
            if "km_anzahl" not in cols_j:
                conn.execute(text("ALTER TABLE journal ADD COLUMN km_anzahl NUMERIC(10,1)"))
            conn.execute(text("PRAGMA user_version = 43"))
            conn.commit()
            print("[Migration] Schema auf Version 43 (journal.km_anzahl fuer Fahrtkosten/EKS B6_5)")

        if version < 44:
            # EDV / Software (Sofortabschreibung): SKR03 war fälschlicherweise 0650
            # (= Verbindlichkeiten gegenüber Kreditinstituten, Passivkonto!), SKR04 war 0490
            # (existiert im SKR04 als Anlagenkonto nicht).
            # Korrekt: SKR03 0490 (Sonstige Betriebs- und Geschäftsausstattung),
            #          SKR04 0650 (Büroeinrichtung).
            conn.execute(text("""
                UPDATE kategorien
                SET konto_skr03_default = '0490',
                    konto_skr04_default = '0650',
                    konto_skr03 = CASE WHEN user_modified_skr03 = 0 THEN '0490' ELSE konto_skr03 END,
                    konto_skr04 = CASE WHEN user_modified_skr04 = 0 THEN '0650' ELSE konto_skr04 END
                WHERE name = 'EDV / Software (Sofortabschreibung)' AND ist_system = 1
            """))
            conn.execute(text("PRAGMA user_version = 44"))
            conn.commit()
            print("[Migration] Schema auf Version 44 (EDV/Software: SKR03 0490, SKR04 0650 korrigiert)")

        if version < 45:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(belege)")).fetchall()}
            if "beleg_pdfa_pfad" not in cols:
                conn.execute(text("ALTER TABLE belege ADD COLUMN beleg_pdfa_pfad VARCHAR(500)"))
            conn.execute(text("PRAGMA user_version = 45"))
            conn.commit()
            print("[Migration] Schema auf Version 45 (belege.beleg_pdfa_pfad – PDF/A-3 GoBD-Archivpfad)")

        if version < 46:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "w_idnr" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN w_idnr VARCHAR(20)"))
            if "voranmeldungsrhythmus" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN voranmeldungsrhythmus VARCHAR(12) NOT NULL DEFAULT 'quartal'"))
            conn.execute(text("PRAGMA user_version = 46"))
            conn.commit()
            print("[Migration] Schema auf Version 46 (unternehmen: w_idnr, voranmeldungsrhythmus)")

        if version < 47:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()}
            if "ist_ig_erwerb" not in cols:
                conn.execute(text("ALTER TABLE journal ADD COLUMN ist_ig_erwerb INTEGER NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 47"))
            conn.commit()
            print("[Migration] Schema auf Version 47 (journal.ist_ig_erwerb – innergemeinschaftlicher Erwerb)")

        if version < 48:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()}
            if "ust_sonderfall" not in cols:
                conn.execute(text("ALTER TABLE journal ADD COLUMN ust_sonderfall VARCHAR(20)"))
            # ist_ig_erwerb=1 → ust_sonderfall='ig_erwerb'
            conn.execute(text(
                "UPDATE journal SET ust_sonderfall = 'ig_erwerb' "
                "WHERE ist_ig_erwerb = 1 AND (ust_sonderfall IS NULL OR ust_sonderfall = '')"
            ))
            conn.execute(text("PRAGMA user_version = 48"))
            conn.commit()
            print("[Migration] Schema auf Version 48 (journal.ust_sonderfall: ig_erwerb|13b_abs1|13b_abs2)")

        if version < 49:
            cols_rp = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungspositionen)")).fetchall()}
            if "ek_netto_25a" not in cols_rp:
                conn.execute(text("ALTER TABLE rechnungspositionen ADD COLUMN ek_netto_25a NUMERIC(12,2)"))
            cols_j = {r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()}
            if "marge_25a_brutto" not in cols_j:
                conn.execute(text("ALTER TABLE journal ADD COLUMN marge_25a_brutto NUMERIC(12,2)"))
            conn.execute(text("PRAGMA user_version = 49"))
            conn.commit()
            print("[Migration] Schema auf Version 49 (§25a: rechnungspositionen.ek_netto_25a, journal.marge_25a_brutto)")

        if version < 50:
            cols_rp = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungspositionen)")).fetchall()}
            if "ust_satz_25a" not in cols_rp:
                conn.execute(text("ALTER TABLE rechnungspositionen ADD COLUMN ust_satz_25a NUMERIC(5,2)"))
            conn.execute(text("PRAGMA user_version = 50"))
            conn.commit()
            print("[Migration] Schema auf Version 50 (rechnungspositionen.ust_satz_25a: nominaler USt-Satz für §25a-Margensteuer)")

        if version < 51:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS kunden_lieferadressen (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kunde_id INTEGER NOT NULL REFERENCES kunden(id) ON DELETE CASCADE,
                    bezeichnung VARCHAR(100),
                    z_hd VARCHAR(200),
                    strasse VARCHAR(200),
                    hausnummer VARCHAR(20),
                    plz VARCHAR(10),
                    ort VARCHAR(100),
                    land VARCHAR(2) NOT NULL DEFAULT 'DE',
                    ist_standard BOOLEAN NOT NULL DEFAULT 0,
                    erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_kunden_lieferadressen_kunde_id ON kunden_lieferadressen(kunde_id)"))
            conn.execute(text("PRAGMA user_version = 51"))
            conn.commit()
            print("[Migration] Schema auf Version 51 (kunden_lieferadressen: separate Lieferadressen pro Kunde)")

        if version < 52:
            unt52 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            re52  = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "lieferschein_aktiv" not in unt52:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN lieferschein_aktiv BOOLEAN NOT NULL DEFAULT 0"))
            if "lieferschein_zu_rechnung_id" not in re52:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN lieferschein_zu_rechnung_id INTEGER REFERENCES rechnungen(id)"))
            conn.execute(text("PRAGMA user_version = 52"))
            conn.commit()
            print("[Migration] Schema auf Version 52 (Lieferschein: lieferschein_aktiv + lieferschein_zu_rechnung_id)")

        if version < 53:
            re53 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "lieferadresse_id" not in re53:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN lieferadresse_id INTEGER REFERENCES kunden_lieferadressen(id)"))
            conn.execute(text("PRAGMA user_version = 53"))
            conn.commit()
            print("[Migration] Schema auf Version 53 (rechnungen.lieferadresse_id: Lieferadresse auf Lieferschein)")

        if version < 55:
            unt55 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            re55  = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "angebote_aktiv" not in unt55:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN angebote_aktiv BOOLEAN NOT NULL DEFAULT 0"))
            for col, ddl in [
                ("angebot_status",        "VARCHAR(20) DEFAULT 'offen'"),
                ("gueltig_bis",           "DATE"),
                ("dokumentenpaket_id",    "INTEGER REFERENCES dokumentenpakete(id)"),
                ("rechnung_zu_angebot_id","INTEGER REFERENCES rechnungen(id)"),
            ]:
                if col not in re55:
                    conn.execute(text(f"ALTER TABLE rechnungen ADD COLUMN {col} {ddl}"))
            conn.execute(text("""
                INSERT OR IGNORE INTO nummernkreise (typ, bezeichnung, format, naechste_nr, reset_jaehrlich, letztes_jahr)
                VALUES ('angebot', 'Angebote', 'ANG-YY####', 1, 1, NULL)
            """))
            conn.execute(text("PRAGMA user_version = 55"))
            conn.commit()
            print("[Migration] Schema auf Version 55 (Angebote: angebote_aktiv + angebot_status + gueltig_bis + dokumentenpaket_id + Nummernkreis)")

        if version < 54:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS dokumentenpakete (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name VARCHAR(200) NOT NULL,
                    beschreibung TEXT,
                    aktiv BOOLEAN NOT NULL DEFAULT 1,
                    erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """))
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS dokumentenpaket_belege (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    paket_id INTEGER NOT NULL REFERENCES dokumentenpakete(id) ON DELETE CASCADE,
                    beleg_id INTEGER NOT NULL REFERENCES belege(id) ON DELETE CASCADE,
                    bezeichnung VARCHAR(200),
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(paket_id, beleg_id)
                )
            """))
            conn.execute(text("PRAGMA user_version = 54"))
            conn.commit()
            print("[Migration] Schema auf Version 54 (dokumentenpakete + dokumentenpaket_belege)")

        if version < 56:
            rechnungen_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "lieferschein_zu_angebot_id" not in rechnungen_cols:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN lieferschein_zu_angebot_id INTEGER REFERENCES rechnungen(id)"))
                rechnungen_cols.add("lieferschein_zu_angebot_id")
            # Bestehende Links aus Notizen "Zu Angebot XXX" rekonstruieren (nur wenn notizen-Spalte existiert)
            ls_rows = []
            if "notizen" in rechnungen_cols and "dokument_typ" in rechnungen_cols:
                ls_rows = conn.execute(text(
                    "SELECT id, notizen FROM rechnungen WHERE dokument_typ='Lieferschein' AND notizen LIKE 'Zu Angebot %'"
                )).fetchall()
            for ls_id, notiz in ls_rows:
                ang_nr = notiz.replace("Zu Angebot ", "").strip()
                ang = conn.execute(text(
                    "SELECT id FROM rechnungen WHERE rechnungsnummer=:nr AND dokument_typ='Angebot'"
                ), {"nr": ang_nr}).fetchone()
                if ang:
                    conn.execute(text(
                        "UPDATE rechnungen SET lieferschein_zu_angebot_id=:ls_id WHERE id=:ang_id"
                    ), {"ls_id": ls_id, "ang_id": ang[0]})
            conn.execute(text("PRAGMA user_version = 56"))
            conn.commit()
            print("[Migration] Schema auf Version 56 (rechnungen.lieferschein_zu_angebot_id: Rückverlinkung Angebot→Lieferschein)")

        if version < 57:
            unt57 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "leistungsbescheid_monat" not in unt57:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN leistungsbescheid_monat VARCHAR(7)"))
            conn.execute(text("PRAGMA user_version = 57"))
            conn.commit()
            print("[Migration] Schema auf Version 57 (unternehmen.leistungsbescheid_monat: Beginn Abrechnungszeitraum Jobcenter)")

        if version < 58:
            # EÜR-Zeilennummern auf Anlage EÜR 2025 (Issue #132):
            # Vereinnahmte USt: 15 → 17, FA-erstattete USt: 16 → 18
            # Abziehbare Vorsteuer: 48 → 57 (hardcoded in euer.py)
            # Gewährte Skonti: 15 → 12 (Erlösminderung, nicht Vereinnahmte USt)
            # Reparatur Anlagevermögen + Bauleistungen §13b: 48 → 60 (Sonstige BA, nicht Vorsteuer)
            conn.execute(text("UPDATE kategorien SET euer_zeile = 17 WHERE euer_zeile = 15 AND name != 'Gewährte Skonti'"))
            conn.execute(text("UPDATE kategorien SET euer_zeile = 18 WHERE euer_zeile = 16"))
            conn.execute(text("UPDATE kategorien SET euer_zeile = 12 WHERE name = 'Gewährte Skonti'"))
            conn.execute(text("UPDATE kategorien SET euer_zeile = 60 WHERE euer_zeile = 48"))
            conn.execute(text("PRAGMA user_version = 58"))
            conn.commit()
            print("[Migration] Schema auf Version 58 (EÜR-Zeilennummern Anlage EÜR 2025: 15→17, 16→18, 48→57/60, Skonti→12)")

        if version < 59:
            unt59 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            re59  = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "proforma_aktiv" not in unt59:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN proforma_aktiv BOOLEAN NOT NULL DEFAULT 0"))
            if "proforma_zu_angebot_id" not in re59:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN proforma_zu_angebot_id INTEGER REFERENCES rechnungen(id)"))
            if "rechnung_zu_proforma_id" not in re59:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN rechnung_zu_proforma_id INTEGER REFERENCES rechnungen(id)"))
            conn.execute(text("""
                INSERT OR IGNORE INTO nummernkreise (typ, bezeichnung, format, naechste_nr, reset_jaehrlich, letztes_jahr)
                VALUES ('proforma', 'Proforma-Rechnungen', 'PRF-YY####', 1, 1, NULL)
            """))
            conn.execute(text("PRAGMA user_version = 59"))
            conn.commit()
            print("[Migration] Schema auf Version 59 (Proforma-Rechnungen: proforma_aktiv + FK-Felder + Nummernkreis)")

        if version < 60:
            unt60 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            re60  = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "auftraege_aktiv" not in unt60:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN auftraege_aktiv BOOLEAN NOT NULL DEFAULT 0"))
            if "auftrag_status" not in re60:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN auftrag_status VARCHAR(20)"))
            if "auftrag_zu_angebot_id" not in re60:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN auftrag_zu_angebot_id INTEGER REFERENCES rechnungen(id)"))
            if "rechnung_zu_auftrag_id" not in re60:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN rechnung_zu_auftrag_id INTEGER REFERENCES rechnungen(id)"))
            if "lieferschein_zu_auftrag_id" not in re60:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN lieferschein_zu_auftrag_id INTEGER REFERENCES rechnungen(id)"))
            if "proforma_zu_auftrag_id" not in re60:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN proforma_zu_auftrag_id INTEGER REFERENCES rechnungen(id)"))
            conn.execute(text("""
                INSERT OR IGNORE INTO nummernkreise (typ, bezeichnung, format, naechste_nr, reset_jaehrlich, letztes_jahr)
                VALUES ('auftrag', 'Aufträge', 'AU-YY####', 1, 1, NULL)
            """))
            conn.execute(text("PRAGMA user_version = 60"))
            conn.commit()
            print("[Migration] Schema auf Version 60 (Aufträge: auftraege_aktiv + FK-Felder + Nummernkreis AU-YY####)")

        if version < 61:
            # Auftrag-Statuskorrektur: in_bearbeitung → abgeschlossen wenn verknüpfte Rechnung bezahlt
            # Pfad 1: Rechnung direkt aus Auftrag (rechnung_zu_auftrag_id)
            # Pfad 2: Proforma aus Auftrag → Rechnung aus Proforma (proforma_zu_auftrag_id + rechnung_zu_proforma_id)
            conn.execute(text("""
                UPDATE rechnungen SET auftrag_status = 'abgeschlossen'
                WHERE dokument_typ = 'Auftrag'
                AND auftrag_status = 'in_bearbeitung'
                AND (
                    EXISTS (
                        SELECT 1 FROM rechnungen r
                        WHERE r.id = rechnungen.rechnung_zu_auftrag_id
                        AND r.zahlungsstatus = 'bezahlt'
                    )
                    OR EXISTS (
                        SELECT 1 FROM rechnungen p
                        WHERE p.id = rechnungen.proforma_zu_auftrag_id
                        AND EXISTS (
                            SELECT 1 FROM rechnungen r2
                            WHERE r2.id = p.rechnung_zu_proforma_id
                            AND r2.zahlungsstatus = 'bezahlt'
                        )
                    )
                )
            """))
            conn.execute(text("PRAGMA user_version = 61"))
            conn.commit()
            print("[Migration] Schema auf Version 61 (Auftrag-Status: in_bearbeitung → abgeschlossen bei bezahlter Rechnung)")

        if version < 62:
            # Pfad 3 nachkorrigieren: Auftrag → Lieferschein → Rechnung bezahlt
            conn.execute(text("""
                UPDATE rechnungen SET auftrag_status = 'abgeschlossen'
                WHERE dokument_typ = 'Auftrag'
                AND auftrag_status = 'in_bearbeitung'
                AND EXISTS (
                    SELECT 1 FROM rechnungen ls
                    WHERE ls.id = rechnungen.lieferschein_zu_auftrag_id
                    AND EXISTS (
                        SELECT 1 FROM rechnungen r
                        WHERE r.id = ls.lieferschein_zu_rechnung_id
                        AND r.zahlungsstatus = 'bezahlt'
                    )
                )
            """))
            conn.execute(text("PRAGMA user_version = 62"))
            conn.commit()
            print("[Migration] Schema auf Version 62 (Auftrag-Status: Lieferschein-Pfad nachkorrigiert)")

        if version < 63:
            # Verwaiste Auftrag-FKs bereinigen: verlinktes Dokument existiert nicht mehr
            conn.execute(text("""
                UPDATE rechnungen SET proforma_zu_auftrag_id = NULL
                WHERE dokument_typ = 'Auftrag'
                AND proforma_zu_auftrag_id IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM rechnungen p WHERE p.id = rechnungen.proforma_zu_auftrag_id)
            """))
            conn.execute(text("""
                UPDATE rechnungen SET rechnung_zu_auftrag_id = NULL
                WHERE dokument_typ = 'Auftrag'
                AND rechnung_zu_auftrag_id IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM rechnungen r WHERE r.id = rechnungen.rechnung_zu_auftrag_id)
            """))
            conn.execute(text("""
                UPDATE rechnungen SET lieferschein_zu_auftrag_id = NULL
                WHERE dokument_typ = 'Auftrag'
                AND lieferschein_zu_auftrag_id IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM rechnungen ls WHERE ls.id = rechnungen.lieferschein_zu_auftrag_id)
            """))
            # Status auf offen zurücksetzen wenn keine Dokumente mehr verlinkt
            conn.execute(text("""
                UPDATE rechnungen SET auftrag_status = 'offen'
                WHERE dokument_typ = 'Auftrag'
                AND auftrag_status = 'in_bearbeitung'
                AND rechnung_zu_auftrag_id IS NULL
                AND lieferschein_zu_auftrag_id IS NULL
                AND proforma_zu_auftrag_id IS NULL
            """))
            conn.execute(text("PRAGMA user_version = 63"))
            conn.commit()
            print("[Migration] Schema auf Version 63 (Auftrag: verwaiste FKs bereinigt, Status zurückgesetzt)")

        if version < 64:
            # Verwaiste auftrag_zu_angebot_id auf Angeboten bereinigen
            conn.execute(text("""
                UPDATE rechnungen SET auftrag_zu_angebot_id = NULL
                WHERE dokument_typ = 'Angebot'
                AND auftrag_zu_angebot_id IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM rechnungen a WHERE a.id = rechnungen.auftrag_zu_angebot_id)
            """))
            conn.execute(text("PRAGMA user_version = 64"))
            conn.commit()
            print("[Migration] Schema auf Version 64 (Angebot: verwaiste auftrag_zu_angebot_id bereinigt)")

        if version < 65:
            # Neuer Status rechnung_gestellt: Aufträge mit finalisierter, noch offener Rechnung
            conn.execute(text("""
                UPDATE rechnungen SET auftrag_status = 'rechnung_gestellt'
                WHERE dokument_typ = 'Auftrag'
                AND auftrag_status = 'in_bearbeitung'
                AND rechnung_zu_auftrag_id IS NOT NULL
                AND EXISTS (
                    SELECT 1 FROM rechnungen r
                    WHERE r.id = rechnungen.rechnung_zu_auftrag_id
                    AND r.ist_entwurf = 0
                    AND r.zahlungsstatus != 'bezahlt'
                    AND (r.storniert IS NULL OR r.storniert = 0)
                )
            """))
            conn.execute(text("PRAGMA user_version = 65"))
            conn.commit()
            print("[Migration] Schema auf Version 65 (Auftrag: neuer Status rechnung_gestellt)")

        if version < 66:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            new_cols = {
                "smtp_aktiv":        "BOOLEAN NOT NULL DEFAULT 0",
                "smtp_host":         "VARCHAR(200)",
                "smtp_port":         "INTEGER NOT NULL DEFAULT 587",
                "smtp_ssl":          "BOOLEAN NOT NULL DEFAULT 0",
                "smtp_user":         "VARCHAR(200)",
                "smtp_passwort":     "VARCHAR(500)",
                "smtp_von_adresse":  "VARCHAR(200)",
                "mail_betreff_angebot":  "VARCHAR(500)",
                "mail_text_angebot":     "TEXT",
                "mail_betreff_proforma": "VARCHAR(500)",
                "mail_text_proforma":    "TEXT",
                "mail_betreff_auftrag":  "VARCHAR(500)",
                "mail_text_auftrag":     "TEXT",
            }
            for col, typ in new_cols.items():
                if col not in cols:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {col} {typ}"))
            conn.execute(text("PRAGMA user_version = 66"))
            conn.commit()
            print("[Migration] Schema auf Version 66 (SMTP + Mail-Templates pro Dokumenttyp)")

        if version < 67:
            # Datenfix Issue #132: 'Betriebseinnahmen (7%)' fehlte in Migration 26 →
            # euer_zeile war NULL → 7%-Umsätze aus Rechnungs-Zahlungen wurden nicht in EÜR gezeigt.
            conn.execute(text(
                "UPDATE kategorien SET euer_zeile = 12 WHERE name = 'Betriebseinnahmen (7%)' AND euer_zeile IS NOT 12"
            ))
            conn.execute(text("PRAGMA user_version = 67"))
            conn.commit()
            print("[Migration] Schema auf Version 67 (Datenfix: Betriebseinnahmen (7%) euer_zeile=12)")

        if version < 68:
            cols68 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "wiederkehrend_aktiv" not in cols68:
                conn.execute(text(
                    "ALTER TABLE unternehmen ADD COLUMN wiederkehrend_aktiv BOOLEAN NOT NULL DEFAULT 0"
                ))
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS rechnungsvorlagen (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bezeichnung VARCHAR(200) NOT NULL,
                    intervall VARCHAR(20) NOT NULL,
                    naechstes_datum DATE NOT NULL,
                    aktiv BOOLEAN NOT NULL DEFAULT 1,
                    kunde_id INTEGER REFERENCES kunden(id) ON DELETE SET NULL,
                    zahlungsziel_tage INTEGER,
                    notizen TEXT,
                    positionen_json TEXT NOT NULL DEFAULT '[]',
                    letzte_erstellung DATE,
                    erstellte_rechnungen INTEGER NOT NULL DEFAULT 0,
                    erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """))
            conn.execute(text("PRAGMA user_version = 68"))
            conn.commit()
            print("[Migration] Schema auf Version 68 (wiederkehrende Rechnungen: wiederkehrend_aktiv + rechnungsvorlagen)")

        if version < 69:
            # Datenfix Issue #132: Kategorie "Betriebseinnahmen (19%)" → "Betriebseinnahmen"
            # In älteren Installationen hieß die Kategorie noch mit (19%)-Suffix.
            # _erloes_kategorie() suchte nach "Betriebseinnahmen" → fand nichts → kategorie_id=NULL
            # → Einnahmen fehlten komplett in EÜR Zeile 12.
            conn.execute(text(
                "UPDATE kategorien SET name='Betriebseinnahmen', euer_zeile=12 "
                "WHERE name='Betriebseinnahmen (19%)'"
            ))
            # Sicherheitsnetz: euer_zeile=12 für alle Betriebseinnahmen-Varianten erzwingen
            conn.execute(text(
                "UPDATE kategorien SET euer_zeile=12 "
                "WHERE name IN ('Betriebseinnahmen', 'Betriebseinnahmen (0%)') "
                "AND (euer_zeile IS NULL OR euer_zeile != 12)"
            ))
            conn.execute(text("PRAGMA user_version = 69"))
            conn.commit()
            print("[Migration] Schema auf Version 69 (Datenfix #132: 'Betriebseinnahmen (19%)' → 'Betriebseinnahmen', euer_zeile=12 gesichert)")

        if version < 70:
            cols70 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungsvorlagen)")).fetchall()}
            if "auftrag_id" not in cols70:
                conn.execute(text(
                    "ALTER TABLE rechnungsvorlagen ADD COLUMN auftrag_id INTEGER REFERENCES rechnungen(id) ON DELETE SET NULL"
                ))
            if "beleg_id" not in cols70:
                conn.execute(text(
                    "ALTER TABLE rechnungsvorlagen ADD COLUMN beleg_id INTEGER REFERENCES belege(id) ON DELETE SET NULL"
                ))
            conn.execute(text("PRAGMA user_version = 70"))
            conn.commit()
            print("[Migration] Schema auf Version 70 (rechnungsvorlagen: auftrag_id + beleg_id für Auftrag-Verknüpfung und Vertrags-Upload)")

        if version < 71:
            cols71 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "vorlage_id" not in cols71:
                conn.execute(text(
                    "ALTER TABLE rechnungen ADD COLUMN vorlage_id INTEGER REFERENCES rechnungsvorlagen(id) ON DELETE SET NULL"
                ))
            conn.execute(text("PRAGMA user_version = 71"))
            conn.commit()
            print("[Migration] Schema auf Version 71 (rechnungen.vorlage_id: Verknüpfung zu wiederkehrender Vorlage)")

        if version < 72:
            cols72 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungsvorlagen)")).fetchall()}
            if "beendet" not in cols72:
                conn.execute(text(
                    "ALTER TABLE rechnungsvorlagen ADD COLUMN beendet BOOLEAN NOT NULL DEFAULT 0"
                ))
            conn.execute(text("PRAGMA user_version = 72"))
            conn.commit()
            print("[Migration] Schema auf Version 72 (rechnungsvorlagen.beendet: Vorlage dauerhaft beenden)")

        if version < 73:
            # EÜR-Doppelabzug bei Skonti: Zahlung enthält per Zuflussprinzip bereits den
            # korrekten Betrag (z.B. 98 € bei 2 % Skonto auf 100 €). Ein zusätzlicher
            # Skonto-Eintrag mit euer_zeile=12/27 subtrahiert nochmals → 96 € statt 98 €.
            # Lösung: Skonto-Kategorien brauchen keine eigene EÜR-Zeile.
            # Zeile 17 (vereinnahmte USt) wird über konto_ust_skr03/04 korrekt berechnet.
            conn.execute(text("UPDATE kategorien SET euer_zeile = NULL WHERE name = 'Gewährte Skonti'"))
            conn.execute(text("UPDATE kategorien SET euer_zeile = NULL WHERE name = 'Erhaltene Skonti'"))
            conn.execute(text("PRAGMA user_version = 73"))
            conn.commit()
            print("[Migration] Schema auf Version 73 (Skonto-Kategorien: euer_zeile→NULL, kein Doppelabzug in EÜR)")

        if version < 74:
            # Wiederkehrende Buchungen: Vorlagen für Fixkosten (Miete, Leasing, Abo)
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS buchungsvorlagen (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bezeichnung VARCHAR(200) NOT NULL,
                    lieferant_id INTEGER REFERENCES lieferanten(id) ON DELETE SET NULL,
                    kategorie_id INTEGER REFERENCES kategorien(id) ON DELETE SET NULL,
                    konto_id INTEGER REFERENCES konten(id) ON DELETE SET NULL,
                    betrag NUMERIC(12,2) NOT NULL,
                    ist_brutto BOOLEAN NOT NULL DEFAULT 1,
                    ust_satz NUMERIC(5,2) NOT NULL DEFAULT 0,
                    intervall VARCHAR(20) NOT NULL DEFAULT 'monatlich',
                    naechstes_datum DATE NOT NULL,
                    aktiv BOOLEAN NOT NULL DEFAULT 1,
                    modus VARCHAR(20) NOT NULL DEFAULT 'direkt',
                    notizen TEXT,
                    beleg_id INTEGER REFERENCES belege(id) ON DELETE SET NULL,
                    letzte_buchung DATE,
                    erstellte_buchungen INTEGER NOT NULL DEFAULT 0,
                    erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """))
            cols74_j = {r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()}
            if "buchungsvorlage_id" not in cols74_j:
                conn.execute(text("ALTER TABLE journal ADD COLUMN buchungsvorlage_id INTEGER REFERENCES buchungsvorlagen(id) ON DELETE SET NULL"))
            cols74_r = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "buchungsvorlage_id" not in cols74_r:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN buchungsvorlage_id INTEGER REFERENCES buchungsvorlagen(id) ON DELETE SET NULL"))
            cols74_u = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "buchungsvorlagen_aktiv" not in cols74_u:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN buchungsvorlagen_aktiv BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 74"))
            conn.commit()
            print("[Migration] Schema auf Version 74 (buchungsvorlagen: Wiederkehrende Buchungen für Fixkosten)")

        if version < 75:
            # Datenfix Issue #132: 'Betriebseinnahmen (19%)' und 'Betriebseinnahmen (7%)' bekamen
            # in manchen älteren DBs euer_zeile=NULL. Migration 69 hatte nur 'Betriebseinnahmen'
            # und 'Betriebseinnahmen (0%)' gesichert; wenn die Umbenennung (19%)→Basis nicht
            # griff (Kategorie existierte bereits mit anderem Namen), blieb euer_zeile NULL →
            # Rechnungseinnahmen fehlten in der EÜR trotz korrekter UStVA.
            conn.execute(text(
                "UPDATE kategorien SET euer_zeile=12 "
                "WHERE name IN ('Betriebseinnahmen (19%)', 'Betriebseinnahmen (7%)') "
                "AND (euer_zeile IS NULL OR euer_zeile != 12)"
            ))
            conn.execute(text("PRAGMA user_version = 75"))
            conn.commit()
            print("[Migration] Schema auf Version 75 (Datenfix #132: Betriebseinnahmen-Varianten euer_zeile=12)")

        if version < 76:
            cols76 = {c[1] for c in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for col, typ in [
                ("backup_extern_pfad_1",  "TEXT"),
                ("backup_extern_pfad_2",  "TEXT"),
                ("backup_extern_passwort", "TEXT"),
            ]:
                if col not in cols76:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {col} {typ}"))
            conn.execute(text("PRAGMA user_version = 76"))
            conn.commit()
            print("[Migration] Schema auf Version 76 (Backup: externe Pfade + AES-Passwort)")

        if version < 77:
            cols77 = {c[1] for c in conn.execute(text("PRAGMA table_info(buchungsvorlagen)")).fetchall()}
            if "art" not in cols77:
                conn.execute(text("ALTER TABLE buchungsvorlagen ADD COLUMN art TEXT NOT NULL DEFAULT 'Ausgabe'"))
            conn.execute(text("PRAGMA user_version = 77"))
            conn.commit()
            print("[Migration] Schema auf Version 77 (buchungsvorlagen.art: Einnahme/Ausgabe)")

        if version < 78:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS anlageverzeichnis (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bezeichnung TEXT NOT NULL,
                    typ TEXT NOT NULL DEFAULT 'sonstig',
                    kaufdatum DATE NOT NULL,
                    kaufpreis_netto NUMERIC(12,2) NOT NULL,
                    nutzungsdauer_jahre INTEGER NOT NULL,
                    afa_methode TEXT NOT NULL DEFAULT 'linear',
                    kennzeichen TEXT,
                    privat_anteil_prozent NUMERIC(5,2) NOT NULL DEFAULT 0,
                    verkauft_am DATE,
                    notizen TEXT,
                    aktiv BOOLEAN NOT NULL DEFAULT 1,
                    erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP,
                    aktualisiert_am DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """))
            conn.execute(text("PRAGMA user_version = 78"))
            conn.commit()
            print("[Migration] Schema auf Version 78 (anlageverzeichnis: Anlage AVEÜR)")

        if version < 79:
            cols79 = {c[1] for c in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for col, typ in [
                ("datev_beraternummer",  "TEXT"),
                ("datev_mandantennummer", "TEXT"),
                ("datev_konto_bar",      "TEXT"),
                ("datev_konto_bank",     "TEXT"),
                ("datev_konto_karte",    "TEXT"),
                ("datev_konto_paypal",   "TEXT"),
            ]:
                if col not in cols79:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {col} {typ}"))
            conn.execute(text("PRAGMA user_version = 79"))
            conn.commit()
            print("[Migration] Schema auf Version 79 (DATEV-Konfiguration in unternehmen)")

        if version < 80:
            cols_pos = {c[1] for c in conn.execute(text("PRAGMA table_info(rechnungspositionen)")).fetchall()}
            if "rabatt_prozent" not in cols_pos:
                conn.execute(text("ALTER TABLE rechnungspositionen ADD COLUMN rabatt_prozent NUMERIC(5,2) NOT NULL DEFAULT 0"))
            cols_re = {c[1] for c in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "rabatt_prozent" not in cols_re:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN rabatt_prozent NUMERIC(5,2) NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 80"))
            conn.commit()
            print("[Migration] Schema auf Version 80 (Rabatt auf Positionen und Rechnung)")

        if version < 81:
            cols_unt = {c[1] for c in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "einleitungstext" not in cols_unt:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN einleitungstext TEXT"))
            cols_re = {c[1] for c in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "einleitungstext" not in cols_re:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN einleitungstext TEXT"))
            conn.execute(text("PRAGMA user_version = 81"))
            conn.commit()
            print("[Migration] Schema auf Version 81 (Einleitungstext auf Rechnung)")

        if version < 82:
            # GWG-Kontonummern korrigieren: SKR03 4855→0480, SKR04 6845→0670
            # Quelle: DATEV Kontenrahmen SKR03/04 (offiziell, bestätigt Issue #165)
            conn.execute(text("""
                UPDATE kategorien
                SET konto_skr03_default = '0480',
                    konto_skr03 = CASE WHEN user_modified_skr03 = 0 THEN '0480' ELSE konto_skr03 END
                WHERE name = 'Geringwertige Wirtschaftsgüter (GWG)'
            """))
            conn.execute(text("""
                UPDATE kategorien
                SET konto_skr04_default = '0670',
                    konto_skr04 = CASE WHEN user_modified_skr04 = 0 THEN '0670' ELSE konto_skr04 END
                WHERE name = 'Geringwertige Wirtschaftsgüter (GWG)'
            """))
            conn.execute(text("PRAGMA user_version = 82"))
            conn.commit()
            print("[Migration] Schema auf Version 82 (GWG-Konten korrigiert: SKR03 0480, SKR04 0670)")

        if version < 83:
            cols_re = {c[1] for c in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "original_pdf_pfad" not in cols_re:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN original_pdf_pfad VARCHAR(500)"))
            conn.execute(text("PRAGMA user_version = 83"))
            conn.commit()
            print("[Migration] Schema auf Version 83 (rechnungen.original_pdf_pfad für Original-PDF-Archivierung)")

        if version < 84:
            cols_re = {c[1] for c in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "ausgegeben_am" not in cols_re:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN ausgegeben_am DATETIME"))
            conn.execute(text("PRAGMA user_version = 84"))
            conn.commit()
            print("[Migration] Schema auf Version 84 (rechnungen.ausgegeben_am – Zeitstempel erstes Drucken/Mailen)")

        if version < 85:
            cols_re = {c[1] for c in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "rabatt_betrag" not in cols_re:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN rabatt_betrag NUMERIC(12,2)"))
            conn.execute(text("PRAGMA user_version = 85"))
            conn.commit()
            print("[Migration] Schema auf Version 85 (rechnungen.rabatt_betrag – Festbetrag-Rabatt als Alternative zu rabatt_prozent)")

        if version < 86:
            cols_unt = {c[1] for c in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "lagerführung_aktiv" not in cols_unt:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN lagerführung_aktiv BOOLEAN DEFAULT 0"))
            cols_art = {c[1] for c in conn.execute(text("PRAGMA table_info(artikel)")).fetchall()}
            for col, typ in [
                ("lager_aktiv",          "BOOLEAN DEFAULT 0"),
                ("bestand_aktuell",      "NUMERIC(10,3) DEFAULT 0"),
                ("mindestbestand",       "NUMERIC(10,3) DEFAULT 0"),
                ("minusbestand_erlaubt", "BOOLEAN DEFAULT 0"),
            ]:
                if col not in cols_art:
                    conn.execute(text(f"ALTER TABLE artikel ADD COLUMN {col} {typ}"))
            conn.execute(text("PRAGMA user_version = 86"))
            conn.commit()
            print("[Migration] Schema auf Version 86 (Lagerführung-Light: unternehmen.lagerführung_aktiv, artikel: lager_aktiv/bestand_aktuell/mindestbestand/minusbestand_erlaubt)")

        if version < 87:
            # Datenfix: minusbestand_erlaubt war fälschlich DEFAULT 1 – auf 0 korrigieren
            conn.execute(text("UPDATE artikel SET minusbestand_erlaubt = 0 WHERE minusbestand_erlaubt = 1"))
            conn.execute(text("PRAGMA user_version = 87"))
            conn.commit()
            print("[Migration] Schema auf Version 87 (Datenfix: minusbestand_erlaubt DEFAULT 0)")

        if version < 88:
            cols88 = {c[1] for c in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for col in ("backup_smb_benutzer", "backup_smb_passwort"):
                if col not in cols88:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {col} TEXT"))
            conn.execute(text("PRAGMA user_version = 88"))
            conn.commit()
            print("[Migration] Schema auf Version 88 (Backup: SMB-Zugangsdaten)")

        if version < 89:
            cols89 = {c[1] for c in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "storno_datum" not in cols89:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN storno_datum DATE"))
            conn.execute(text("PRAGMA user_version = 89"))
            conn.commit()
            print("[Migration] Schema auf Version 89 (rechnungen.storno_datum)")

        if version < 90:
            cols90 = {c[1] for c in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "storno_rechnungsnummer" not in cols90:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN storno_rechnungsnummer VARCHAR(50)"))
            conn.execute(text("""
                INSERT OR IGNORE INTO nummernkreise (typ, bezeichnung, format, naechste_nr, reset_jaehrlich, letztes_jahr)
                VALUES ('stornorechnung', 'Stornorechnungen', 'STORNO-YY####', 1, 1, NULL)
            """))
            conn.execute(text("PRAGMA user_version = 90"))
            conn.commit()
            print("[Migration] Schema auf Version 90 (storno_rechnungsnummer + Nummernkreis Stornorechnungen)")

        if version < 91:
            # Gutschrift-Nummernkreis: naechste_nr aus vorhandenen Gutschriften ableiten
            existing_gs = conn.execute(text(
                "SELECT COUNT(*) FROM rechnungen WHERE dokument_typ='Gutschrift'"
            )).scalar() or 0
            conn.execute(text("""
                INSERT OR IGNORE INTO nummernkreise (typ, bezeichnung, format, naechste_nr, reset_jaehrlich, letztes_jahr)
                VALUES ('gutschrift', 'Gutschriften', 'GS-YY####', :nr, 1, NULL)
            """), {"nr": existing_gs + 1})
            conn.execute(text("PRAGMA user_version = 91"))
            conn.commit()
            print("[Migration] Schema auf Version 91 (Nummernkreis Gutschriften)")

        if version < 92:
            cols92 = {c[1] for c in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "absender_snapshot" not in cols92:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN absender_snapshot TEXT"))
            conn.execute(text("PRAGMA user_version = 92"))
            conn.commit()
            print("[Migration] Schema auf Version 92 (rechnungen.absender_snapshot – GoBD-Snapshot Absenderdaten)")

        if version < 93:
            import json as _json
            unt93 = conn.execute(text("SELECT * FROM unternehmen WHERE id=1")).mappings().first()
            if unt93:
                snap93 = _json.dumps({
                    "firmenname":              unt93.get("firmenname") or "",
                    "vorname":                 unt93.get("vorname") or "",
                    "nachname":                unt93.get("nachname") or "",
                    "strasse":                 unt93.get("strasse") or "",
                    "hausnummer":              unt93.get("hausnummer") or "",
                    "plz":                     unt93.get("plz") or "",
                    "ort":                     unt93.get("ort") or "",
                    "land":                    unt93.get("land") or "DE",
                    "steuernummer":            unt93.get("steuernummer") or "",
                    "ust_idnr":                unt93.get("ust_idnr") or "",
                    "finanzamt":               unt93.get("finanzamt") or "",
                    "handelsregister_nr":      unt93.get("handelsregister_nr") or "",
                    "handelsregister_gericht": unt93.get("handelsregister_gericht") or "",
                    "telefon":                 unt93.get("telefon") or "",
                    "email":                   unt93.get("email") or "",
                    "webseite":                unt93.get("webseite") or "",
                    "iban":                    unt93.get("iban") or "",
                    "bic":                     unt93.get("bic") or "",
                    "bank_name":               unt93.get("bank_name") or "",
                    "logo_pfad":               unt93.get("logo_pfad") or "",
                    "berufsbezeichnung":       unt93.get("berufsbezeichnung") or "",
                    "kammer_mitgliedschaft":   unt93.get("kammer_mitgliedschaft") or "",
                    "ist_kleinunternehmer":    bool(unt93.get("ist_kleinunternehmer")),
                    "zahlungshinweis_aktiv":   bool(unt93.get("zahlungshinweis_aktiv", True)),
                    "pdf_vorlage":             int(unt93.get("pdf_vorlage") or 0),
                    "unterschrift_bild":       unt93.get("unterschrift_bild") or "",
                    "unterschrift_auf_rechnung": bool(unt93.get("unterschrift_auf_rechnung")),
                    "qr_zahlung_aktiv":        bool(unt93.get("qr_zahlung_aktiv")),
                    "einleitungstext":         unt93.get("einleitungstext") or "",
                }, ensure_ascii=False)
                result = conn.execute(text(
                    "UPDATE rechnungen SET absender_snapshot = :snap "
                    "WHERE ist_entwurf = 0 AND (absender_snapshot IS NULL OR absender_snapshot = '')"
                ), {"snap": snap93})
                print(f"[Migration] {result.rowcount} finalisierte Dokumente mit Absender-Snapshot befüllt")
            conn.execute(text("PRAGMA user_version = 93"))
            conn.commit()
            print("[Migration] Schema auf Version 93 (rechnungen.absender_snapshot Backfill für Bestandsdokumente)")

        if version < 94:
            cols94 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "bezeichnung_des_gewerbes" not in cols94:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN bezeichnung_des_gewerbes VARCHAR(200)"))
            conn.execute(text("PRAGMA user_version = 94"))
            conn.commit()
            print("[Migration] Schema auf Version 94 (unternehmen.bezeichnung_des_gewerbes – genaue Bezeichnung des Gewerbes für Anlage G Z.4)")

        if version < 95:
            # EÜR-Zeilenzuordnung korrigieren (Issue #185, Anlage EÜR 2025 BMF):
            # Zeile 12  = Kleinunternehmer §19 Abs. 1 UStG
            # Zeile 15  = Umsatzsteuerpflichtige BE (19% und 7% gemeinsam)
            # Zeile 16  = Steuerfreie / nicht steuerbare BE (§4 UStG)
            # 19%-Einnahmen lagen fälschlich in Zeile 12 (Kleinunternehmer-Zeile)
            conn.execute(text(
                "UPDATE kategorien SET euer_zeile=15 "
                "WHERE name IN ('Betriebseinnahmen', 'Betriebseinnahmen (19%)') "
                "AND (euer_zeile IS NULL OR euer_zeile != 15)"
            ))
            conn.execute(text(
                "UPDATE kategorien SET euer_zeile=15 "
                "WHERE name='Betriebseinnahmen (7%)' "
                "AND (euer_zeile IS NULL OR euer_zeile != 15)"
            ))
            # 0%-Einnahmen = Kleinunternehmer → Zeile 12
            conn.execute(text(
                "UPDATE kategorien SET euer_zeile=12 "
                "WHERE name='Betriebseinnahmen (0%)' "
                "AND (euer_zeile IS NULL OR euer_zeile != 12)"
            ))
            conn.execute(text("PRAGMA user_version = 95"))
            conn.commit()
            print("[Migration] Schema auf Version 95 (EÜR: BE 19%/7% → Zeile 15, BE 0% → Zeile 12 Kleinunternehmer)")

        if version < 96:
            # SKR03-Kontonummer Gewerbesteuer korrigieren: 7600 → 4320
            # Im SKR03 gibt es kein Konto 7600; Gewerbesteuer = 4320 (Issue #186)
            # SKR04 7610 war bereits korrekt (SKR04 7600 = Körperschaftsteuer)
            conn.execute(text(
                "UPDATE kategorien SET konto_skr03='4320' "
                "WHERE name='Gewerbesteuer' AND (konto_skr03 IS NULL OR konto_skr03 != '4320')"
            ))
            conn.execute(text("PRAGMA user_version = 96"))
            conn.commit()
            print("[Migration] Schema auf Version 96 (Gewerbesteuer SKR03: 7600 → 4320)")

        if version < 97:
            # SKR-Kontonummern Spenden (betrieblich) korrigieren (Issue #186)
            # SKR03 4730 = Ausgangsfrachten → korrekt: 1840 (Zuwendungen, Spenden, Einzelunternehmen)
            # SKR04 6580 = Mautgebühren    → korrekt: 2250 (Zuwendungen, Spenden, Einzelunternehmen)
            conn.execute(text(
                "UPDATE kategorien SET konto_skr03='1840', konto_skr04='2250' "
                "WHERE name='Spenden (betrieblich)' "
                "AND (konto_skr03='4730' OR konto_skr04='6580')"
            ))
            conn.execute(text("PRAGMA user_version = 97"))
            conn.commit()
            print("[Migration] Schema auf Version 97 (Spenden SKR03: 4730→1840, SKR04: 6580→2250)")

        if version < 98:
            # Adressfelder für Einmalkunden (ohne Stammdatensatz) in rechnungen (Issue #188)
            for col, typ in [
                ("partner_strasse",    "VARCHAR(200)"),
                ("partner_hausnummer", "VARCHAR(20)"),
                ("partner_plz",        "VARCHAR(20)"),
                ("partner_ort",        "VARCHAR(200)"),
                ("partner_land",       "VARCHAR(2)"),
            ]:
                try:
                    conn.execute(text(f"ALTER TABLE rechnungen ADD COLUMN {col} {typ}"))
                except Exception:
                    pass
            conn.execute(text("PRAGMA user_version = 98"))
            conn.commit()
            print("[Migration] Schema auf Version 98 (Einmalkunden-Adressfelder: partner_strasse/hausnummer/plz/ort/land)")

        if version < 99:
            # Dokumente im Kundenstamm (Verträge, Bescheinigungen etc.)
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS kunden_belege (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kunde_id INTEGER NOT NULL REFERENCES kunden(id) ON DELETE CASCADE,
                    beleg_id INTEGER NOT NULL REFERENCES belege(id) ON DELETE CASCADE,
                    bezeichnung VARCHAR(200),
                    erstellt_am DATETIME DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now'))
                )
            """))
            conn.execute(text("PRAGMA user_version = 99"))
            conn.commit()
            print("[Migration] Schema auf Version 99 (kunden_belege: Dokumente im Kundenstamm)")

        if version < 100:
            try:
                conn.execute(text("ALTER TABLE kunden_belege ADD COLUMN loeschdatum DATE"))
            except Exception:
                pass
            conn.execute(text("PRAGMA user_version = 100"))
            conn.commit()
            print("[Migration] Schema auf Version 100 (kunden_belege.loeschdatum: DSGVO-Löschdatum pro Dokument)")

        if version < 101:
            # Issue #195: Falsche SKR-Konten und fehlende EÜR-Zeilen bei Erlös-Kategorien
            # USt-Erstattung FA: 1779 = "USt aus ig. Erwerb ohne VoSt-Abzug" → korrekt: 1790/3841 (Umsatzsteuerverbindlichkeiten Vorjahr)
            conn.execute(text("""
                UPDATE kategorien SET
                    konto_skr03_default = '1790',
                    konto_skr03 = CASE WHEN user_modified_skr03 = 0 THEN '1790' ELSE konto_skr03 END,
                    konto_skr04_default = '3841',
                    konto_skr04 = CASE WHEN user_modified_skr04 = 0 THEN '3841' ELSE konto_skr04 END,
                    euer_zeile = 18
                WHERE name = 'Umsatzsteuer-Erstattung FA'
            """))
            # VoSt-Erstattung FA: 1570 = "Abziehbare Vorsteuer" (Asset-Konto, kein Erstattungskonto); 1570 existiert in SKR04 nicht
            conn.execute(text("""
                UPDATE kategorien SET
                    konto_skr03_default = '1790',
                    konto_skr03 = CASE WHEN user_modified_skr03 = 0 THEN '1790' ELSE konto_skr03 END,
                    konto_skr04_default = '3841',
                    konto_skr04 = CASE WHEN user_modified_skr04 = 0 THEN '3841' ELSE konto_skr04 END,
                    euer_zeile = 18
                WHERE name = 'Vorsteuererstattung FA'
            """))
            # Zuwendungen von Dritten: 8910 = "Entnahmen (Waren) 19%" und 4910 = "Erträge aus Zuschreibungen" → korrekt: 2747/4982 (Sonstige steuerfreie BE)
            conn.execute(text("""
                UPDATE kategorien SET
                    konto_skr03_default = '2747',
                    konto_skr03 = CASE WHEN user_modified_skr03 = 0 THEN '2747' ELSE konto_skr03 END,
                    konto_skr04_default = '4982',
                    konto_skr04 = CASE WHEN user_modified_skr04 = 0 THEN '4982' ELSE konto_skr04 END
                WHERE name = 'Zuwendungen von Dritten'
                  AND (konto_skr03 = '8910' OR konto_skr04 = '4910')
            """))
            # Eigenverbrauch (7%): 8911+4641 liegen im 19%-Kontenbereich (8910-8913 / 4640-4644) → korrekt: 8915/4610
            conn.execute(text("""
                UPDATE kategorien SET
                    konto_skr03_default = '8915',
                    konto_skr03 = CASE WHEN user_modified_skr03 = 0 THEN '8915' ELSE konto_skr03 END,
                    konto_skr04_default = '4610',
                    konto_skr04 = CASE WHEN user_modified_skr04 = 0 THEN '4610' ELSE konto_skr04 END,
                    euer_zeile = 21
                WHERE name = 'Eigenverbrauch von Waren (7%)'
            """))
            # Eigenverbrauch (19%): SKR-Konten korrekt, EÜR-Zeile 21 fehlte
            conn.execute(text(
                "UPDATE kategorien SET euer_zeile = 21 "
                "WHERE name = 'Eigenverbrauch von Waren (19%)' AND euer_zeile IS NULL"
            ))
            conn.execute(text("PRAGMA user_version = 101"))
            conn.commit()
            print("[Migration] Schema auf Version 101 (Issue #195: SKR-Konten Erlöse korrigiert, EÜR-Zeilen ergänzt)")

        if version < 102:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "bundesland" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN bundesland VARCHAR(2)"))
            if "dauerfristverlaengerung_ust" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN dauerfristverlaengerung_ust INTEGER NOT NULL DEFAULT 0"))
            if "est_vorauszahlungen_aktiv" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN est_vorauszahlungen_aktiv INTEGER NOT NULL DEFAULT 0"))
            if "gewst_vorauszahlungen_aktiv" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN gewst_vorauszahlungen_aktiv INTEGER NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 102"))
            conn.commit()
            print("[Migration] Schema auf Version 102 (unternehmen: bundesland, Steuer-Fristenliste-Felder)")

        if version < 103:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "guv_aktiv" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN guv_aktiv INTEGER NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 103"))
            conn.commit()
            print("[Migration] Schema auf Version 103 (unternehmen: guv_aktiv – GuV / §141 AO Buchführungspflicht)")

        if version < 104:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS bank_imports (
                    id INTEGER PRIMARY KEY,
                    konto_id INTEGER NOT NULL REFERENCES konten(id),
                    template_id TEXT NOT NULL REFERENCES bank_templates(id),
                    dateiname VARCHAR(200) NOT NULL,
                    anzahl_zeilen INTEGER NOT NULL DEFAULT 0,
                    erfolg INTEGER NOT NULL DEFAULT 0,
                    fehler INTEGER NOT NULL DEFAULT 0,
                    duplikate INTEGER NOT NULL DEFAULT 0,
                    importiert_am DATETIME DEFAULT (datetime('now'))
                )
            """))
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS bank_transaktionen (
                    id INTEGER PRIMARY KEY,
                    konto_id INTEGER NOT NULL REFERENCES konten(id),
                    import_id INTEGER NOT NULL REFERENCES bank_imports(id),
                    datum DATE NOT NULL,
                    valuta DATE,
                    buchungstext VARCHAR(500),
                    verwendungszweck TEXT,
                    partner_name VARCHAR(200),
                    partner_iban VARCHAR(34),
                    betrag NUMERIC(12,2) NOT NULL,
                    waehrung VARCHAR(3) NOT NULL DEFAULT 'EUR',
                    saldo NUMERIC(12,2),
                    ist_geschaeftlich BOOLEAN NOT NULL DEFAULT 1,
                    ist_privatentnahme BOOLEAN NOT NULL DEFAULT 0,
                    ist_einlage BOOLEAN NOT NULL DEFAULT 0,
                    ist_rueckerstattung BOOLEAN NOT NULL DEFAULT 0,
                    auto_vorschlag VARCHAR(20),
                    user_ueberschrieben BOOLEAN NOT NULL DEFAULT 0,
                    dedupe_hash VARCHAR(64),
                    kategorie_id INTEGER REFERENCES kategorien(id),
                    rechnung_id INTEGER REFERENCES rechnungen(id),
                    journal_id INTEGER REFERENCES journal(id) ON DELETE SET NULL,
                    erstellt_am DATETIME DEFAULT (datetime('now'))
                )
            """))
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(bank_transaktionen)")).fetchall()}
            if "dedupe_hash" not in cols:
                conn.execute(text("ALTER TABLE bank_transaktionen ADD COLUMN dedupe_hash TEXT"))
            conn.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uix_bank_tx_hash "
                "ON bank_transaktionen (konto_id, dedupe_hash) WHERE dedupe_hash IS NOT NULL"
            ))
            conn.execute(text("PRAGMA user_version = 104"))
            conn.commit()
            print("[Migration] Schema auf Version 104 (bank_transaktionen: dedupe_hash + UNIQUE Index)")

        if version < 105:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "bank_import_aktiv" not in cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN bank_import_aktiv INTEGER NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 105"))
            conn.commit()
            print("[Migration] Schema auf Version 105 (unternehmen: bank_import_aktiv – Bank CSV-Import)")

        if version < 106:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(bank_transaktionen)")).fetchall()}
            if "journal_id" not in cols:
                conn.execute(text(
                    "ALTER TABLE bank_transaktionen ADD COLUMN journal_id INTEGER REFERENCES journal(id) ON DELETE SET NULL"
                ))
            conn.execute(text("PRAGMA user_version = 106"))
            conn.commit()
            print("[Migration] Schema auf Version 106 (bank_transaktionen: journal_id – Halbautomatik Journal-Buchung)")

        if version < 107:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "ueberzahlung_anerkannt" not in cols:
                conn.execute(text(
                    "ALTER TABLE rechnungen ADD COLUMN ueberzahlung_anerkannt INTEGER NOT NULL DEFAULT 0"
                ))
            conn.execute(text("PRAGMA user_version = 107"))
            conn.commit()
            print("[Migration] Schema auf Version 107 (rechnungen: ueberzahlung_anerkannt – Überzahlungsprotokoll)")

        if version < 108:
            tables = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()}
            if "forderungen" not in tables:
                conn.execute(text("""
                    CREATE TABLE forderungen (
                        id INTEGER PRIMARY KEY,
                        typ TEXT NOT NULL DEFAULT 'lieferantenguthaben',
                        status TEXT NOT NULL DEFAULT 'offen',
                        betrag NUMERIC(12,2) NOT NULL,
                        waehrung TEXT NOT NULL DEFAULT 'EUR',
                        faellig_am DATE,
                        partner_typ TEXT,
                        partner_id INTEGER,
                        rechnung_id INTEGER REFERENCES rechnungen(id) ON DELETE SET NULL,
                        journal_id INTEGER REFERENCES journal(id) ON DELETE SET NULL,
                        ausgleich_journal_id INTEGER REFERENCES journal(id) ON DELETE SET NULL,
                        notiz TEXT,
                        erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                """))
            conn.execute(text("PRAGMA user_version = 108"))
            conn.commit()
            print("[Migration] Schema auf Version 108 (forderungen – Offene Verrechnungsposten / Forderungsmanagement-Fundament)")

        if version < 109:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "bank_import_manuell" not in cols:
                conn.execute(text(
                    "ALTER TABLE unternehmen ADD COLUMN bank_import_manuell INTEGER NOT NULL DEFAULT 0"
                ))
            conn.execute(text("PRAGMA user_version = 109"))
            conn.commit()
            print("[Migration] Schema auf Version 109 (unternehmen: bank_import_manuell – Halbautomatik/Manuell-Modus)")

        if version < 110:
            konten_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(konten)")).fetchall()}
            if "datev_kontonummer" not in konten_cols:
                conn.execute(text("ALTER TABLE konten ADD COLUMN datev_kontonummer TEXT"))
            journal_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()}
            if "konto_id" not in journal_cols:
                conn.execute(text(
                    "ALTER TABLE journal ADD COLUMN konto_id INTEGER REFERENCES konten(id) ON DELETE SET NULL"
                ))
            conn.execute(text("PRAGMA user_version = 110"))
            conn.commit()
            print("[Migration] Schema auf Version 110 (konten: datev_kontonummer; journal: konto_id – DATEV Gegenkonto pro Bankkonto)")

        if version < 111:
            tx_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(bank_transaktionen)")).fetchall()}
            if "ist_rueckerstattung" not in tx_cols:
                conn.execute(text("ALTER TABLE bank_transaktionen ADD COLUMN ist_rueckerstattung BOOLEAN DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 111"))
            conn.commit()
            print("[Migration] Schema auf Version 111 (bank_transaktionen: ist_rueckerstattung)")

        if version < 112:
            # Fix: Bewirtungskosten vorsteuer_prozent korrigiert (Issue #214)
            # Per §15 UStG ist Vorsteuer auf Bewirtungskosten zu 100 % abzugsfähig.
            # Der 70 %-Abzug gilt nur ertragsteuerlich (§ 4 Abs. 5 Nr. 2 EStG).
            conn.execute(text("""
                UPDATE kategorien SET
                    vorsteuer_prozent = 100,
                    beschreibung = 'z. B. Geschäftsessen mit Kunden oder Partnern; ertragsteuerlich 70 % abziehbar (§ 4 Abs. 5 Nr. 2 EStG), Vorsteuer zu 100 % abzugsfähig; Anlass und Teilnehmer auf dem Beleg notieren'
                WHERE name = 'Bewirtungskosten'
            """))
            conn.execute(text("""
                UPDATE kategorien SET
                    vorsteuer_prozent = 100,
                    beschreibung = 'Der ertragsteuerlich nicht abziehbare 30 %-Anteil von Bewirtungskosten (§ 4 Abs. 5 Nr. 2 EStG); Vorsteuer trotzdem zu 100 % abzugsfähig'
                WHERE name = 'Bewirtungskosten (nicht abzugsfähig)'
            """))
            conn.execute(text("PRAGMA user_version = 112"))
            conn.commit()
            print("[Migration] Schema auf Version 112 (Bewirtungskosten: vorsteuer_prozent 70/0 → 100, Beschreibungen korrigiert)")

        if version < 113:
            cols_u113 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "dashboard_config" not in cols_u113:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN dashboard_config TEXT"))
            conn.execute(text("PRAGMA user_version = 113"))
            conn.commit()
            print("[Migration] Schema auf Version 113 (unternehmen.dashboard_config – konfigurierbares Dashboard)")

        if version < 114:
            tables = {r[0] for r in conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )).fetchall()}
            if 'bank_templates' in tables:
                conn.execute(text("""
                    INSERT OR IGNORE INTO bank_templates
                        (id, name, bank, format, delimiter, encoding, decimal_separator, date_format, skip_rows, column_mapping, ist_system)
                    VALUES
                        ('CAMT_XML', 'CAMT / ISO 20022 (automatisch erkannt)', 'CAMT', 'CAMT', ';', 'UTF-8', '.', 'ISO', 0, '{}', 1)
                """))
            conn.execute(text("PRAGMA user_version = 114"))
            conn.commit()
            print("[Migration] Schema auf Version 114 (bank_templates: CAMT_XML-System-Eintrag – FK-Fix für CAMT-Import)")

        if version < 115:
            cols_k = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden)")).fetchall()}
            if "debitor_nr" not in cols_k:
                conn.execute(text("ALTER TABLE kunden ADD COLUMN debitor_nr VARCHAR(20)"))
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uix_kunden_debitor_nr "
                    "ON kunden (debitor_nr) WHERE debitor_nr IS NOT NULL"
                ))
            cols_l = {r[1] for r in conn.execute(text("PRAGMA table_info(lieferanten)")).fetchall()}
            if "kreditor_nr" not in cols_l:
                conn.execute(text("ALTER TABLE lieferanten ADD COLUMN kreditor_nr VARCHAR(20)"))
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uix_lieferanten_kreditor_nr "
                    "ON lieferanten (kreditor_nr) WHERE kreditor_nr IS NOT NULL"
                ))
            # aktiv-Spalte in nummernkreise nachrüsten falls fehlend (war nur im Modell, nie migriert)
            cols_nk = {r[1] for r in conn.execute(text("PRAGMA table_info(nummernkreise)")).fetchall()}
            if "aktiv" not in cols_nk:
                conn.execute(text("ALTER TABLE nummernkreise ADD COLUMN aktiv BOOLEAN NOT NULL DEFAULT 1"))
            # Nummernkreise für Debitoren/Kreditoren
            conn.execute(text("""
                INSERT OR IGNORE INTO nummernkreise (typ, bezeichnung, format, naechste_nr, reset_jaehrlich, aktiv)
                VALUES ('debitor', 'Debitorennummern', '1####', 1, 0, 1)
            """))
            conn.execute(text("""
                INSERT OR IGNORE INTO nummernkreise (typ, bezeichnung, format, naechste_nr, reset_jaehrlich, aktiv)
                VALUES ('kreditor', 'Kreditorennummern', '7####', 1, 0, 1)
            """))
            conn.execute(text("PRAGMA user_version = 115"))
            conn.commit()
            print("[Migration] Schema auf Version 115 (kunden.debitor_nr, lieferanten.kreditor_nr – Kontokorrent Grundlage)")

        if version < 116:
            cols_u = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "datenmigration_aktiv" not in cols_u:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN datenmigration_aktiv BOOLEAN DEFAULT 0"))
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS import_mapping_vorlagen (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name VARCHAR(100) NOT NULL,
                    typ VARCHAR(20) NOT NULL,
                    hat_header BOOLEAN DEFAULT 1,
                    mapping_json TEXT NOT NULL,
                    typ_erkennung_aktiv BOOLEAN DEFAULT 0,
                    erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """))
            conn.execute(text("PRAGMA user_version = 116"))
            conn.commit()
            print("[Migration] Schema auf Version 116 (datenmigration_aktiv, import_mapping_vorlagen)")

        if version < 117:
            tables_117 = {r[0] for r in conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )).fetchall()}
            if 'bank_templates' in tables_117:
                conn.execute(text("""
                    UPDATE bank_templates
                    SET column_mapping = '{"__erkennungs__": ["Datum", "Uhrzeit", "Beschreibung", "Brutto", "Währung", "Transaktionscode"], "Datum": "datum", "Uhrzeit": "uhrzeit", "Beschreibung": "buchungstext", "Name": "partner_name", "Brutto": "betrag", "Währung": "waehrung", "Transaktionscode": "referenz"}'
                    WHERE id = 'paypal'
                """))
            conn.execute(text("PRAGMA user_version = 117"))
            conn.commit()
            print("[Migration] Schema auf Version 117 (PayPal-Template: Spalte 'Beschreibung' statt 'Typ'/'Betreff' – Issue #248)")

        if version < 118:
            tables_118 = {r[0] for r in conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )).fetchall()}
            if 'bank_templates' in tables_118:
                conn.execute(text("""
                    INSERT OR IGNORE INTO bank_templates
                        (id, name, bank, format, delimiter, encoding, decimal_separator, date_format, skip_rows, column_mapping, ist_system)
                    VALUES
                        ('vivid', 'Vivid', 'Vivid', 'Standard', ',', 'UTF-8', '.', '%d.%m.%Y', 0,
                        '{"__erkennungs__": ["Completed date", "Counterparty name", "Reference", "Payment amount", "Payment currency"], "Completed date": "datum", "Counterparty name": "partner_name", "Reference": "verwendungszweck", "Payment amount": "betrag", "Payment currency": "waehrung"}',
                        1)
                """))
            conn.execute(text("PRAGMA user_version = 118"))
            conn.commit()
            print("[Migration] Schema auf Version 118 (bank_templates: Vivid-Template ergänzt, Issue #248)")

        if version < 119:
            cols_u119 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "kontenuebersicht_aktiv" not in cols_u119:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN kontenuebersicht_aktiv INTEGER NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 119"))
            conn.commit()
            print("[Migration] Schema auf Version 119 (unternehmen: kontenuebersicht_aktiv – Kategorien-Summenliste, Issue #255)")

        if version < 120:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS schnellbuchungen (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    art TEXT NOT NULL,
                    kategorie_id INTEGER NOT NULL REFERENCES kategorien(id),
                    zahlungsart TEXT NOT NULL,
                    beschreibung TEXT NOT NULL,
                    reihenfolge INTEGER NOT NULL DEFAULT 0,
                    erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """))
            conn.execute(text("PRAGMA user_version = 120"))
            conn.commit()
            print("[Migration] Schema auf Version 120 (schnellbuchungen-Tabelle – Journal-Schnellzugriff, Issue #256)")

        if version < 121:
            # Anlagenverzeichnis-AfA lief bisher fälschlich in Zeile 36 (GWG) statt Zeile 33
            # (AfA bewegliche WG) – gleicher Fehler bei der manuellen Kategorie "Abschreibungen (AfA)".
            conn.execute(text("""
                UPDATE kategorien SET euer_zeile = 33
                WHERE name = 'Abschreibungen (AfA)' AND ist_system = 1 AND euer_zeile = 36
            """))
            conn.execute(text("PRAGMA user_version = 121"))
            conn.commit()
            print("[Migration] Schema auf Version 121 (Abschreibungen (AfA): euer_zeile 36→33, Issue #265)")

        if version < 122:
            # Buchungsgruppen: gruppe_id verknuepft zusammengehoerige Original+Storno-
            # Buchungen (und kuenftig Neubuchungen bei Korrekturen) - ersetzt an mehreren
            # Stellen im Code das bisherige fragile Text-Parsing der Beschreibung
            # ("STORNO {belegnr}: ..."). Reine Verknuepfungs-Metadaten, nicht Teil der
            # GoBD-Signatur (signatur_journaleintrag() haengt nicht von gruppe_id ab).
            cols = [row[1] for row in conn.execute(text("PRAGMA table_info(journal)")).fetchall()]
            if "gruppe_id" not in cols:
                conn.execute(text("ALTER TABLE journal ADD COLUMN gruppe_id INTEGER REFERENCES journal(id)"))

            # Backfill: bestehende Storno-Paare (Original+Storno) anhand des bisherigen
            # Text-Musters verknuepfen. Neubuchungen bei Alt-Ketten werden bewusst NICHT
            # rueckwirkend verknuepft (keine zuverlaessige Text-Verknuepfung vorhanden) -
            # nur neue Korrekturen ab jetzt bekommen die volle Original+Storno+Neu-Kette.
            stornos = conn.execute(text(
                "SELECT id, beschreibung FROM journal WHERE beschreibung LIKE 'STORNO %'"
            )).fetchall()
            for storno_id, beschreibung in stornos:
                original_belegnr = beschreibung[len("STORNO "):].split(":")[0].strip()
                row = conn.execute(
                    text("SELECT id, gruppe_id FROM journal WHERE belegnr = :b"),
                    {"b": original_belegnr},
                ).fetchone()
                if not row:
                    continue
                original_id, original_gruppe_id = row
                gruppe_id = original_gruppe_id or original_id
                conn.execute(text("UPDATE journal SET gruppe_id = :g WHERE id = :id"), {"g": gruppe_id, "id": original_id})
                conn.execute(text("UPDATE journal SET gruppe_id = :g WHERE id = :id"), {"g": gruppe_id, "id": storno_id})

            conn.execute(text("PRAGMA user_version = 122"))
            conn.commit()
            print("[Migration] Schema auf Version 122 (gruppe_id fuer Buchungsgruppen, Original+Storno rueckwirkend verknuepft)")

        if version < 123:
            # Ersatzrechnung (Issue #304): ersatzrechnung_id auf der stornierten Rechnung
            # (zeigt vorwaerts auf die neue Rechnung), ersatz_fuer_rechnung_id auf der
            # neuen Rechnung (zeigt zurueck). Reine Verknuepfungs-Metadaten, kein Datenfix
            # noetig - es gab bisher keine Ersatzrechnungs-Funktion, also nichts zum Backfillen.
            cols = [row[1] for row in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()]
            if "ersatzrechnung_id" not in cols:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN ersatzrechnung_id INTEGER REFERENCES rechnungen(id)"))
            if "ersatz_fuer_rechnung_id" not in cols:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN ersatz_fuer_rechnung_id INTEGER REFERENCES rechnungen(id)"))

            conn.execute(text("PRAGMA user_version = 123"))
            conn.commit()
            print("[Migration] Schema auf Version 123 (ersatzrechnung_id / ersatz_fuer_rechnung_id fuer Ersatzrechnungen)")

        if version < 124:
            # Issue #308: Reverse-Charge-Kategorien nutzten normale Wareneingangs-/Vorsteuer-
            # konten statt der DATEV-Automatikkonten fuer §13b/i.g. Erwerb (gegengeprueft am
            # offiziellen DATEV-Kontenrahmen SKR03/04, vorlagen/kategorien/*.pdf):
            #   "Wareneinkauf EU" (ig_erwerb):        3400/5400 (normaler Wareneingang 19%) → 3425/5425
            #   "EU-Dienstleistungen (§13b Abs. 1)":  3300/5300 (normaler Wareneingang 7%)  → 3123/5923
            #   "Bauleistungen / §13b Abs. 2":        3610/5600 (nicht abziehbare VSt 7%)   → 3120/5920
            reverse_charge_korrekturen = [
                ("Wareneinkauf EU",                   "3425", "5425"),
                ("EU-Dienstleistungen (§13b Abs. 1)",  "3123", "5923"),
                ("Bauleistungen / §13b Abs. 2",        "3120", "5920"),
            ]
            for name, skr03, skr04 in reverse_charge_korrekturen:
                conn.execute(text("""
                    UPDATE kategorien SET
                        konto_skr03_default = :skr03,
                        konto_skr03 = CASE WHEN user_modified_skr03 = 0 THEN :skr03 ELSE konto_skr03 END,
                        konto_skr04_default = :skr04,
                        konto_skr04 = CASE WHEN user_modified_skr04 = 0 THEN :skr04 ELSE konto_skr04 END
                    WHERE name = :name
                """), {"skr03": skr03, "skr04": skr04, "name": name})

            conn.execute(text("PRAGMA user_version = 124"))
            conn.commit()
            print("[Migration] Schema auf Version 124 (Issue #308: Reverse-Charge-Kategorien auf DATEV-Automatikkonten korrigiert)")

        if version < 125:
            # Issue #313: drei USt-Kategorien trugen im konto_skr04-Feld dieselbe Nummer wie
            # in konto_skr03 - in SKR04 liegen 1776/1780 aber im Anlagevermoegens-Bereich, nicht
            # bei den Umsatzsteuerkonten. Gegengeprueft am DATEV-Kontenrahmen SKR04 (3806 =
            # "Umsatzsteuer 19%", 3820 = "Umsatzsteuer-Vorauszahlungen"). konto_skr03 ist bereits
            # korrekt und bleibt unveraendert.
            skr04_korrekturen = [
                ("Umsatzsteuer (vereinnahmt)",  "3806"),
                ("USt auf Eigenverbrauch",       "3806"),
                ("Umsatzsteuer-Zahlung FA",      "3820"),
            ]
            for name, skr04 in skr04_korrekturen:
                conn.execute(text("""
                    UPDATE kategorien SET
                        konto_skr04_default = :skr04,
                        konto_skr04 = CASE WHEN user_modified_skr04 = 0 THEN :skr04 ELSE konto_skr04 END
                    WHERE name = :name
                """), {"skr04": skr04, "name": name})

            conn.execute(text("PRAGMA user_version = 125"))
            conn.commit()
            print("[Migration] Schema auf Version 125 (Issue #313: SKR04-Konten fuer USt-Korrekturkategorien berichtigt)")

        if version < 126:
            # Issue #316 (Schritt 0): Kategorie "Innergemeinschaftliche Lieferungen" hatte
            # euer_zeile=NULL seit ihrer Einfuehrung - Buchungen darauf (auch bereits ueber das
            # Journal moeglich) fielen dadurch komplett aus der EÜR heraus, statt in Zeile 16
            # (steuerfreie Betriebseinnahmen §4 UStG) zu erscheinen.
            conn.execute(text("""
                UPDATE kategorien SET euer_zeile = 16
                WHERE name = 'Innergemeinschaftliche Lieferungen' AND euer_zeile IS NULL
            """))
            conn.execute(text("PRAGMA user_version = 126"))
            conn.commit()
            print("[Migration] Schema auf Version 126 (Issue #316: euer_zeile fuer Innergemeinschaftliche Lieferungen ergaenzt)")

        if version < 127:
            # Issue #316: gelangensbestaetigung_vorhanden wurde waehrend der Entwicklung kurzzeitig
            # als Spalte eingefuehrt (Checkbox-UI) und wieder verworfen, bevor ein Release damit
            # erschien. Wer in der Zwischenzeit lokal getestet hat (Spalte kam per create_all() auf
            # eine frisch angelegte rechnungen-Tabelle), sitzt auf einer NOT-NULL-Spalte ohne
            # Default, die beim naechsten INSERT (Spalte fehlt im ORM-Insert) einen IntegrityError
            # wirft - deshalb hier bereinigen statt nur im Modell zu entfernen.
            rechnungen_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "gelangensbestaetigung_vorhanden" in rechnungen_cols:
                conn.execute(text("ALTER TABLE rechnungen DROP COLUMN gelangensbestaetigung_vorhanden"))
                print("[Migration] rechnungen: stray 'gelangensbestaetigung_vorhanden'-Spalte entfernt")
            conn.execute(text("PRAGMA user_version = 127"))
            conn.commit()
            print("[Migration] Schema auf Version 127 (Issue #316: stray gelangensbestaetigung_vorhanden-Spalte bereinigt)")

        if version < 128:
            # Issue #315: Drittland-Dienstleistung (§3a Abs. 2 UStG) - eigenes Flag, analog zu
            # ist_reverse_charge/ist_eu_lieferung, aber ohne Zusammenfassende Meldung (EU-exklusiv).
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "ist_drittland_leistung" not in cols:
                conn.execute(text(
                    "ALTER TABLE rechnungen ADD COLUMN ist_drittland_leistung BOOLEAN NOT NULL DEFAULT 0"
                ))
            conn.execute(text("PRAGMA user_version = 128"))
            conn.commit()
            print("[Migration] Schema auf Version 128 (Issue #315: rechnungen.ist_drittland_leistung ergaenzt)")

        if version < 129:
            # Issue #315: eigenes Feld fuer Drittland-Steuer-/Unternehmens-ID (z.B. Schweizer UID) -
            # bewusst getrennt von kunden.ust_idnr, das fuer die EU-USt-IdNr. reserviert bleibt.
            kunden_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden)")).fetchall()}
            if "steuernummer_ausland" not in kunden_cols:
                conn.execute(text("ALTER TABLE kunden ADD COLUMN steuernummer_ausland VARCHAR(50)"))
            conn.execute(text("PRAGMA user_version = 129"))
            conn.commit()
            print("[Migration] Schema auf Version 129 (Issue #315: kunden.steuernummer_ausland ergaenzt)")

        if version < 130:
            # Issue #323: Ausfuhrlieferung (§4 Nr. 1a i.V.m. §6 UStG) - eigenes Flag, analog zu
            # ist_eu_lieferung/ist_drittland_leistung, fuer Warenlieferungen ins Drittland.
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "ist_ausfuhrlieferung" not in cols:
                conn.execute(text(
                    "ALTER TABLE rechnungen ADD COLUMN ist_ausfuhrlieferung BOOLEAN NOT NULL DEFAULT 0"
                ))
            conn.execute(text("PRAGMA user_version = 130"))
            conn.commit()
            print("[Migration] Schema auf Version 130 (Issue #323: rechnungen.ist_ausfuhrlieferung ergaenzt)")

        if version < 131:
            # Mahnwesen (docs/plan-mahnwesen.md, Abschnitt A) - optionales Modul, per
            # mahnwesen_einstellungen.aktiv standardmaessig aus (analog Lieferscheine/
            # Angebote/Bank-Import etc.), fuer Nutzer:innen die nur auf Vorkasse arbeiten.
            tables = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()}
            if "mahnwesen_einstellungen" not in tables:
                conn.execute(text("""
                    CREATE TABLE mahnwesen_einstellungen (
                        id INTEGER PRIMARY KEY DEFAULT 1,
                        aktiv BOOLEAN NOT NULL DEFAULT 0,
                        automation_modus TEXT NOT NULL DEFAULT 'halb',
                        versand_mail BOOLEAN NOT NULL DEFAULT 1,
                        versand_pdf BOOLEAN NOT NULL DEFAULT 0,
                        konsolidiert_ab_stufe INTEGER NOT NULL DEFAULT 2,
                        kundensperrung_aktiv BOOLEAN NOT NULL DEFAULT 0,
                        kundensperrung_ab_stufe INTEGER NOT NULL DEFAULT 3,
                        kundensperrung_modus TEXT NOT NULL DEFAULT 'warnung',
                        verzugszinsen_aktiv BOOLEAN NOT NULL DEFAULT 0,
                        verzugszinsen_ab_stufe INTEGER NOT NULL DEFAULT 2,
                        basiszinssatz NUMERIC(5,2) NOT NULL DEFAULT 2.12,
                        verzugszinsen_aufschlag_privat NUMERIC(5,2) NOT NULL DEFAULT 5.0,
                        verzugszinsen_aufschlag_gewerblich NUMERIC(5,2) NOT NULL DEFAULT 9.0
                    )
                """))
            if "mahnstufen" not in tables:
                conn.execute(text("""
                    CREATE TABLE mahnstufen (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        stufe INTEGER NOT NULL,
                        bezeichnung TEXT NOT NULL DEFAULT 'Zahlungserinnerung',
                        tage_nach_faelligkeit INTEGER NOT NULL DEFAULT 7,
                        tage_nach_vorheriger INTEGER NOT NULL DEFAULT 14,
                        betreff_vorlage TEXT,
                        text_vorlage TEXT,
                        mahngebuehr_aktiv BOOLEAN NOT NULL DEFAULT 0,
                        mahngebuehr_privat NUMERIC(12,2) NOT NULL DEFAULT 5.00,
                        mahngebuehr_gewerblich NUMERIC(12,2) NOT NULL DEFAULT 40.00,
                        aktiv BOOLEAN NOT NULL DEFAULT 1
                    )
                """))
            if "mahnungen" not in tables:
                conn.execute(text("""
                    CREATE TABLE mahnungen (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        mahnnummer TEXT,
                        kunde_id INTEGER REFERENCES kunden(id) ON DELETE CASCADE,
                        mahnstufe_id INTEGER REFERENCES mahnstufen(id) ON DELETE SET NULL,
                        stufe INTEGER NOT NULL,
                        bezeichnung TEXT,
                        erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP,
                        versendet_am DATETIME,
                        versand_mail BOOLEAN NOT NULL DEFAULT 0,
                        versand_pdf BOOLEAN NOT NULL DEFAULT 0,
                        mahngebuehr NUMERIC(12,2) NOT NULL DEFAULT 0,
                        verzugszinsen NUMERIC(12,2) NOT NULL DEFAULT 0,
                        offener_betrag_gesamt NUMERIC(12,2),
                        journal_id INTEGER REFERENCES journal(id) ON DELETE SET NULL,
                        pdf_pfad TEXT,
                        status TEXT NOT NULL DEFAULT 'entwurf'
                    )
                """))
            if "mahnungen_rechnungen" not in tables:
                conn.execute(text("""
                    CREATE TABLE mahnungen_rechnungen (
                        mahnung_id INTEGER NOT NULL REFERENCES mahnungen(id) ON DELETE CASCADE,
                        rechnung_id INTEGER NOT NULL REFERENCES rechnungen(id) ON DELETE CASCADE,
                        offener_betrag NUMERIC(12,2),
                        PRIMARY KEY (mahnung_id, rechnung_id)
                    )
                """))
            kunden_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden)")).fetchall()}
            if "mahnung_gesperrt" not in kunden_cols:
                conn.execute(text("ALTER TABLE kunden ADD COLUMN mahnung_gesperrt BOOLEAN NOT NULL DEFAULT 0"))
            rechnungen_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "mahnstufe_aktuell" not in rechnungen_cols:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN mahnstufe_aktuell INTEGER NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 131"))
            conn.commit()
            print("[Migration] Schema auf Version 131 (Mahnwesen: 4 neue Tabellen + kunden.mahnung_gesperrt + rechnungen.mahnstufe_aktuell)")

        if version < 132:
            # Manuelle, datierte Mahnsperre pro Kunde (z.B. Kunde ruft an, zahlt in einer
            # Woche) - bewusst getrennt von kunden.mahnung_gesperrt (Migration 131): das ist
            # die AUTOMATISCHE Kundensperrung ab kundensperrung_ab_stufe (noch nicht
            # implementiert, Abschnitt E), hier geht es um einen manuell gesetzten, befristeten
            # Aufschub ohne Bezug zur Mahnstufe.
            kunden_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden)")).fetchall()}
            if "mahnsperre_bis" not in kunden_cols:
                conn.execute(text("ALTER TABLE kunden ADD COLUMN mahnsperre_bis DATE"))
            if "mahnsperre_grund" not in kunden_cols:
                conn.execute(text("ALTER TABLE kunden ADD COLUMN mahnsperre_grund VARCHAR(500)"))
            conn.execute(text("PRAGMA user_version = 132"))
            conn.commit()
            print("[Migration] Schema auf Version 132 (kunden.mahnsperre_bis + mahnsperre_grund)")

        if version < 133:
            # Kundensperrung zweistufig statt "eine Schwelle + ein Modus" (Nutzer-Vorgabe: "Wenn
            # ich für eine Mahnstufe erst eine Warnung haben möchte, möchte ich vielleicht bei der
            # nächsten Mahnstufe eine Kundensperre") - zwei unabhängige, jeweils optionale
            # Schwellenwerte statt kundensperrung_ab_stufe + kundensperrung_modus.
            einst_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(mahnwesen_einstellungen)")).fetchall()}
            # Alte Einzelspalten (kundensperrung_ab_stufe/-modus) nur übernehmen, wenn sie
            # tatsächlich existieren: bei einer Neuinstallation legt Base.metadata.create_all()
            # die Tabelle VOR den Migrationen bereits mit dem aktuellen (zweistufigen) Schema an -
            # dort gab es die alten Spalten nie, ein SELECT darauf würde die komplette Migration
            # zum Absturz bringen (kaputte Neuinstallationen, entdeckt bei Issue #326 Nebenrecherche).
            hatte_alte_spalten = "kundensperrung_ab_stufe" in einst_cols
            if "kundensperrung_warnung_ab_stufe" not in einst_cols:
                conn.execute(text("ALTER TABLE mahnwesen_einstellungen ADD COLUMN kundensperrung_warnung_ab_stufe INTEGER"))
            if "kundensperrung_sperrung_ab_stufe" not in einst_cols:
                conn.execute(text("ALTER TABLE mahnwesen_einstellungen ADD COLUMN kundensperrung_sperrung_ab_stufe INTEGER"))
            # Bestehende Konfiguration sinnvoll übernehmen: der alte modus entscheidet, welche der
            # beiden neuen Stufen mit dem alten Schwellenwert befüllt wird.
            if hatte_alte_spalten:
                row = conn.execute(text(
                    "SELECT kundensperrung_ab_stufe, kundensperrung_modus FROM mahnwesen_einstellungen WHERE id = 1"
                )).fetchone()
                if row is not None:
                    alte_stufe, alter_modus = row
                    if alter_modus == "sperrung":
                        conn.execute(text(
                            "UPDATE mahnwesen_einstellungen SET kundensperrung_sperrung_ab_stufe = :s WHERE id = 1"
                        ), {"s": alte_stufe})
                    else:
                        conn.execute(text(
                            "UPDATE mahnwesen_einstellungen SET kundensperrung_warnung_ab_stufe = :s WHERE id = 1"
                        ), {"s": alte_stufe})
            # Zweiter, unabhängiger Zustand pro Kunde: "nur gewarnt" vs. "hart gesperrt"
            # (kunden.mahnung_gesperrt aus Migration 131 bleibt die harte Sperre).
            kunden_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden)")).fetchall()}
            if "mahnung_warnung" not in kunden_cols:
                conn.execute(text("ALTER TABLE kunden ADD COLUMN mahnung_warnung BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 133"))
            conn.commit()
            print("[Migration] Schema auf Version 133 (Kundensperrung zweistufig: warnung_ab_stufe + sperrung_ab_stufe, kunden.mahnung_warnung)")

        if version < 134:
            # Mahngebühr/Verzugszinsen-Verrechnung (Abschnitt E): trackt je Mahnung, wieviel von
            # mahngebuehr/verzugszinsen bereits durch eine Zahlung (manuell oder Bankabgleich)
            # verrechnet wurde - getrennte Felder statt einem Summenfeld, damit die Verrechnung
            # je Kategorie (Mahngebühren vs. Verzugszinsen (Einnahme)) korrekt gebucht werden kann.
            mahnungen_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(mahnungen)")).fetchall()}
            if "mahngebuehr_bezahlt" not in mahnungen_cols:
                conn.execute(text("ALTER TABLE mahnungen ADD COLUMN mahngebuehr_bezahlt NUMERIC(12,2) NOT NULL DEFAULT 0"))
            if "verzugszinsen_bezahlt" not in mahnungen_cols:
                conn.execute(text("ALTER TABLE mahnungen ADD COLUMN verzugszinsen_bezahlt NUMERIC(12,2) NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 134"))
            conn.commit()
            print("[Migration] Schema auf Version 134 (mahnungen.mahngebuehr_bezahlt/verzugszinsen_bezahlt)")

        if version < 135:
            # Kundenweite Übernahme offener Mahngebühr/Verzugszinsen (Abschnitt E, Nutzer-Vorgabe:
            # "Solange offene Beträge vorhanden sind muss es auch in die nächste Mahnstufe gehen...
            # sonst gibt es keine Übereinstimmung mit dem Kontokorrent"): wird eine neue Mahnung für
            # einen Kunden erstellt, übernimmt sie automatisch noch offene Gebühr/Zinsen aus älteren,
            # noch nicht übertragenen Mahnungen desselben Kunden (auch wenn deren ursprüngliche
            # Rechnung inzwischen bezahlt ist) - siehe _offene_gebuehr_vorperioden_kunde().
            mahnungen_cols2 = {r[1] for r in conn.execute(text("PRAGMA table_info(mahnungen)")).fetchall()}
            if "uebertragen_in_mahnung_id" not in mahnungen_cols2:
                conn.execute(text("ALTER TABLE mahnungen ADD COLUMN uebertragen_in_mahnung_id INTEGER REFERENCES mahnungen(id) ON DELETE SET NULL"))
            if "uebernommene_gebuehr_vorperioden" not in mahnungen_cols2:
                conn.execute(text("ALTER TABLE mahnungen ADD COLUMN uebernommene_gebuehr_vorperioden NUMERIC(12,2) NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 135"))
            conn.commit()
            print("[Migration] Schema auf Version 135 (mahnungen.uebertragen_in_mahnung_id/uebernommene_gebuehr_vorperioden)")

        if version < 136:
            # Datenfix: "Letzte Mahnung vor Klage" ist juristisch ungenau - vor einer Klage muss
            # erst das gerichtliche Mahnverfahren durchlaufen werden (Frist verstrichen oder
            # Widerspruch des Schuldners), das eigentlich nächste Praxis-Vorgehen ist die Übergabe
            # an ein Inkassobüro. Nur die Standard-Bezeichnung ersetzen, nicht falls die Nutzerin
            # sie bereits selbst umbenannt hat - und NICHT die bezeichnung-Snapshots bereits
            # versendeter Mahnung-Datensätze (die spiegeln, was tatsächlich verschickt wurde).
            conn.execute(text(
                "UPDATE mahnstufen SET bezeichnung = 'Letzte Mahnung vor Inkasso' "
                "WHERE bezeichnung = 'Letzte Mahnung vor Klage'"
            ))
            conn.execute(text("PRAGMA user_version = 136"))
            conn.commit()
            print('[Migration] Schema auf Version 136 (Mahnstufe „Letzte Mahnung vor Klage" -> „...vor Inkasso")')

        if version < 137:
            # Konfigurierbare Dokumentanhänge pro Mahnstufe (Abschnitt E, zurückgestellter
            # Nutzer-Feedback-Punkt 12 vom 2026-08-01): welche Zusatzdokumente beim Mail-Versand
            # dieser Stufe mitgeschickt werden. Default False - rein opt-in, ändert nichts am
            # bestehenden Versandverhalten, bis die Nutzerin es bewusst aktiviert.
            mahnstufen_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(mahnstufen)")).fetchall()}
            for spalte in ("anhang_rechnung", "anhang_bisherige_mahnungen", "anhang_kontokorrent"):
                if spalte not in mahnstufen_cols:
                    conn.execute(text(f"ALTER TABLE mahnstufen ADD COLUMN {spalte} BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 137"))
            conn.commit()
            print("[Migration] Schema auf Version 137 (mahnstufen.anhang_rechnung/anhang_bisherige_mahnungen/anhang_kontokorrent)")

        if version < 138:
            # Löschschutz für Mahnstufen (Nutzer-Feedback 2026-08-02: "nur neu hinzugefügte
            # Mahnstufen löschbar machen, alle anderen sind nicht löschbar"). system_stufe=1
            # markiert die vier Standard-Stufen aus dem Seed als dauerhaft nicht löschbar (nur
            # deaktivierbar); alles was die Nutzerin selbst über "+ Neue Stufe" anlegt bekommt
            # system_stufe=0 und bleibt löschbar, solange noch keine Mahnung darauf verweist.
            # Bestandsdatenbanken: die vier Standard-Bezeichnungen (falls nicht umbenannt) werden
            # als system_stufe markiert - alles andere (bereits vorhandene, selbst angelegte
            # Zusatzstufen) bleibt bewusst löschbar, das entspricht genau der neuen Regel.
            mahnstufen_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(mahnstufen)")).fetchall()}
            if "system_stufe" not in mahnstufen_cols:
                conn.execute(text("ALTER TABLE mahnstufen ADD COLUMN system_stufe BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text(
                "UPDATE mahnstufen SET system_stufe = 1 WHERE bezeichnung IN "
                "('Zahlungserinnerung', '1. Mahnung', '2. Mahnung', "
                "'Letzte Mahnung vor Inkasso', 'Letzte Mahnung vor Klage')"
            ))
            conn.execute(text("PRAGMA user_version = 138"))
            conn.commit()
            print("[Migration] Schema auf Version 138 (mahnstufen.system_stufe - Löschschutz für Standard-Stufen)")

        if version < 139:
            # Issue #332: Rechnungssummen liefen intern über mehrere unabhängige, potenziell
            # abweichende Rundungswege (Formular-Vorschau, Rechnung-Summenberechnung, PDF).
            # Fix: EINE gemeinsame Berechnung mit zwei Richtungen (Netto- vs. Brutto-Rechnung).
            # eingabemodus haelt fest, welche Richtung fuer diese Rechnung gilt - u.a. damit beim
            # spaeteren Bearbeiten eines Entwurfs klar ist, wie der gespeicherte Original-
            # Einzelpreis (rechnungspositionen.netto) zu interpretieren ist (als Netto- oder
            # Bruttopreis vor Positionsrabatt).
            rechnungen_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "eingabemodus" not in rechnungen_cols:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN eingabemodus VARCHAR(10) NOT NULL DEFAULT 'netto'"))
            conn.execute(text("PRAGMA user_version = 139"))
            conn.commit()
            print("[Migration] Schema auf Version 139 (rechnungen.eingabemodus - Issue #332 Rundungskonsistenz)")

        if version < 140:
            # Issue #332 Folgefehler: artikel.vk_netto wurde aus vk_brutto abgeleitet und auf 2
            # Nachkommastellen gerundet gespeichert (z.B. 3,50€ brutto -> 2,94€ netto statt exakt
            # 2,9412€). Bei Rechnungen mit diesem Artikel führte das zu spürbaren Centabweichungen
            # zwischen Netto- und Brutto-Rechnung, vor allem bei größeren Mengen. vk_netto wird
            # jetzt mit 4 Nachkommastellen gespeichert (wie rechnungspositionen.netto) - bestehende
            # Artikel werden hier einmalig aus ihrem vk_brutto neu abgeleitet. Bei Differenz-
            # besteuerung (§25a) bleibt vk_netto = vk_brutto unverändert.
            from decimal import Decimal as _Dec140, ROUND_HALF_UP as _RHU140
            artikel_rows = conn.execute(text(
                "SELECT id, vk_brutto, steuersatz, differenzbesteuerung FROM artikel"
            )).fetchall()
            for _art_id, _vk_brutto, _steuersatz, _ist_diff in artikel_rows:
                if _ist_diff:
                    continue
                _faktor = 1 + _Dec140(str(_steuersatz)) / 100
                _neuer_netto = (_Dec140(str(_vk_brutto)) / _faktor).quantize(_Dec140("0.0001"), _RHU140)
                conn.execute(
                    text("UPDATE artikel SET vk_netto = :n WHERE id = :id"),
                    {"n": str(_neuer_netto), "id": _art_id},
                )
            conn.execute(text("PRAGMA user_version = 140"))
            conn.commit()
            print("[Migration] Schema auf Version 140 (artikel.vk_netto - 4 Nachkommastellen statt Rundung, Issue #332)")

        if version < 141:
            # Issue #334: Dienstleistung = eigene Leistung, kein Einkauf bei einem Lieferanten -
            # das Formular zeigte Lieferant/Lieferanten-ArtNr. fälschlich auch für Dienstleistungen
            # an. Datenfix: bei bestehenden Dienstleistungen versehentlich gesetzte Werte entfernen.
            conn.execute(text(
                "UPDATE artikel SET lieferant_id = NULL, lieferanten_artikelnr = NULL "
                "WHERE typ = 'dienstleistung' AND (lieferant_id IS NOT NULL OR lieferanten_artikelnr IS NOT NULL)"
            ))
            conn.execute(text("PRAGMA user_version = 141"))
            conn.commit()
            print("[Migration] Schema auf Version 141 (Datenfix: Lieferant bei Dienstleistungen entfernt, Issue #334)")

        if version < 142:
            # Issue #336: Opt-in um bei SMTP-Versand ein selbstsigniertes/nicht vertrauenswürdiges
            # Zertifikat zu akzeptieren (z.B. TLS-Interception durch lokale Security-Software) -
            # standardmäßig aus, Verbindung bleibt verschlüsselt, aber ohne Server-Authentifizierung.
            unternehmen_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "smtp_zertifikat_ignorieren" not in unternehmen_cols:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN smtp_zertifikat_ignorieren BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 142"))
            conn.commit()
            print("[Migration] Schema auf Version 142 (unternehmen.smtp_zertifikat_ignorieren, Issue #336)")

        if version < 143:
            # Issue #336 Folgefix: Trust-on-First-Use statt dauerhaftem CERT_NONE - der
            # Fingerabdruck des beim ersten Verbindungsaufbau akzeptierten Zertifikats wird
            # gespeichert; jede weitere Verbindung muss exakt dieses Zertifikat zeigen.
            unternehmen_cols2 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "smtp_zertifikat_fingerprint" not in unternehmen_cols2:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN smtp_zertifikat_fingerprint VARCHAR(64)"))
            conn.execute(text("PRAGMA user_version = 143"))
            conn.commit()
            print("[Migration] Schema auf Version 143 (unternehmen.smtp_zertifikat_fingerprint - TOFU-Pinning, Issue #336)")

        if version < 144:
            # Artikelstamm: bisher wurde vk_netto bei jedem Speichern immer aus vk_brutto neu
            # abgeleitet, egal ob der Nutzer den Netto- oder den Brutto-Preis eingegeben hatte.
            # Wer 2,94€ netto eintrug bekam korrekt 3,50€ brutto - aber beim nächsten Bearbeiten
            # wurde daraus wieder 2,9412€ netto berechnet, der ursprünglich eingegebene Wert ging
            # verloren. vk_eingabe merkt sich jetzt welcher Preis die eingegebene Wahrheit ist;
            # bestehende Artikel liefen bisher ausschließlich über den Brutto-Preis (Nutzer-Feedback
            # 2026-08-05).
            artikel_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(artikel)")).fetchall()}
            if "vk_eingabe" not in artikel_cols:
                conn.execute(text("ALTER TABLE artikel ADD COLUMN vk_eingabe VARCHAR(10) NOT NULL DEFAULT 'brutto'"))
            conn.execute(text("PRAGMA user_version = 144"))
            conn.commit()
            print("[Migration] Schema auf Version 144 (artikel.vk_eingabe - Netto/Brutto-Eingaberichtung)")

        if version < 145:
            # Issue #338: Vorsteuerabzug nach Soll-Prinzip (§15 UStG) - Vorsteuer aus
            # Eingangsrechnungen ist rechtlich bereits mit Rechnungseingang abzugsfähig, nicht
            # erst mit Zahlung. Bisher wurde vorsteuer_betrag ausschließlich in journal beim
            # Bezahlen gebucht (Zahlungsdatum) - eine unbezahlte Eingangsrechnung hatte damit
            # nirgendwo einen Vorsteuerbetrag. Neue eigene Tabelle statt Wiederverwendung von
            # journal, damit journal.vorsteuer_betrag unverändert zahlungsdatumsbasiert bleibt
            # (korrekt für EÜR/Zuflussprinzip §11 EStG und DATEV). Kein Backfill für bestehende
            # Rechnungen - alte Zahlungs-Kategorisierungen lassen sich nicht zuverlässig auf
            # Rechnungsebene rekonstruieren; Altrechnungen bleiben dauerhaft auf dem
            # Zahlungsdatum-Pfad (siehe CUTOVER_DATUM in api/ustva.py).
            tables145 = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()}
            if "vorsteuer_ansprueche" not in tables145:
                conn.execute(text("""
                    CREATE TABLE vorsteuer_ansprueche (
                        id INTEGER PRIMARY KEY,
                        rechnung_id INTEGER NOT NULL REFERENCES rechnungen(id),
                        datum DATE NOT NULL,
                        kategorie_id INTEGER REFERENCES kategorien(id),
                        konto_skr03 TEXT,
                        konto_skr04 TEXT,
                        konto_ust_skr03 TEXT,
                        konto_ust_skr04 TEXT,
                        netto_betrag NUMERIC(12,2) NOT NULL,
                        ust_satz NUMERIC(5,2) NOT NULL DEFAULT 0,
                        ust_betrag NUMERIC(12,2) NOT NULL DEFAULT 0,
                        vorsteuer_betrag NUMERIC(12,2) NOT NULL DEFAULT 0,
                        ust_sonderfall TEXT,
                        typ TEXT NOT NULL,
                        bezug_id INTEGER REFERENCES vorsteuer_ansprueche(id),
                        korrektur_grund TEXT,
                        immutable BOOLEAN NOT NULL DEFAULT 1,
                        signatur TEXT,
                        erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                """))
            conn.execute(text("PRAGMA user_version = 145"))
            conn.commit()
            print("[Migration] Schema auf Version 145 (vorsteuer_ansprueche - Vorsteuerabzug nach Soll-Prinzip, Issue #338)")

        if version < 146:
            # Issue #340: "EU-Dienstleistungen (§13b Abs. 1)" und "Drittland-Dienstleistungen
            # (§13b Abs. 1)" lagen faelschlich auf euer_zeile=27 (Waren, Rohstoffe, Hilfsstoffe)
            # statt 60 (Sonstige Betriebsausgaben) - beide erfassen sonstige Leistungen, keine
            # Waren. "Bauleistungen / §13b Abs. 2" (ebenfalls Dienstleistung, ebenfalls Reverse
            # Charge) stand von Anfang an korrekt auf 60. Guard "WHERE euer_zeile = 27": es gibt
            # kein user_modified-Flag fuer euer_zeile (anders als bei konto_skr03/04) - der Guard
            # verhindert, dass eine bereits manuell abweichend gesetzte Zeile ueberschrieben wird.
            conn.execute(text("""
                UPDATE kategorien SET euer_zeile = 60
                WHERE euer_zeile = 27
                AND name IN ('EU-Dienstleistungen (§13b Abs. 1)', 'Drittland-Dienstleistungen (§13b Abs. 1)')
            """))
            conn.execute(text("PRAGMA user_version = 146"))
            conn.commit()
            print("[Migration] Schema auf Version 146 (Issue #340: euer_zeile fuer §13b-Abs.-1-Dienstleistungskategorien 27→60)")

        if version < 147:
            # Issue #341-Folgefund: die sechs "Absetzungen vom Einkommen"-Privatkategorien
            # (ESt-Vorauszahlung, KV/PV/RV, Riester, Sonstige Absetzungen) hatten euer_zeile=NULL
            # - wirtschaftlich sind es Privatentnahmen (Zeile 106, Hinweiszeile). Ohne gesetzte
            # euer_zeile erschienen sie im Buchungsformular sowohl unter "Einnahme" als auch
            # "Ausgabe" (Nebenwirkung des #341-Fixes: Privat-Kategorien ohne euer_zeile 106/107
            # werden dort bewusst in beiden Gruppen angezeigt statt gar nicht). Guard "WHERE
            # euer_zeile IS NULL": kein user_modified-Flag fuer euer_zeile, verhindert dass eine
            # bereits manuell gesetzte Zeile ueberschrieben wird.
            conn.execute(text("""
                UPDATE kategorien SET euer_zeile = 106
                WHERE euer_zeile IS NULL
                AND name IN (
                    'Einkommensteuer-Vorauszahlung', 'Krankenversicherung (Pflicht)',
                    'Pflegeversicherung (Pflicht)', 'Rentenversicherung (freiwillig)',
                    'Riester-Beiträge', 'Sonstige Absetzungen'
                )
            """))
            conn.execute(text("PRAGMA user_version = 147"))
            conn.commit()
            print("[Migration] Schema auf Version 147 (Issue #341-Folgefund: euer_zeile=106 fuer sechs Privatentnahme-Kategorien)")

        if version < 148:
            # Issue #348: "Backup beim Beenden" lehnte externe Pfade 1/2 pauschal ab, wenn sie
            # auf dem Systemlaufwerk lagen (_ist_systemlaufwerk()) - auch wenn der Ordner in
            # Wirklichkeit per Sync-Client (Dropbox/Proton Drive/...) extern gesichert wird.
            # Neue Bestaetigungs-Flags pro Pfad: nur wenn gesetzt, wird die Systemlaufwerk-
            # Pruefung fuer genau diesen Pfad uebersprungen (Opt-in, Default weiterhin sicher).
            cols148 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "backup_extern_pfad_1_lokal_ok" not in cols148:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN backup_extern_pfad_1_lokal_ok BOOLEAN NOT NULL DEFAULT 0"))
            if "backup_extern_pfad_2_lokal_ok" not in cols148:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN backup_extern_pfad_2_lokal_ok BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 148"))
            conn.commit()
            print("[Migration] Schema auf Version 148 (Issue #348: backup_extern_pfad_1/2_lokal_ok)")

        if version < 149:
            # Issue #358: USt-IdNr-Formatcheck + "über BZSt bestätigt"-Markierung. Kunde hatte
            # ust_idnr_validiert/ust_idnr_validierung_datum bereits als ungenutzte Altlast aus
            # einem frueheren, nie fertiggestellten Feature - lieferanten fehlten sie komplett.
            cols149_kunden = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden)")).fetchall()}
            if "ust_idnr_validierung_datum" not in cols149_kunden:
                conn.execute(text("ALTER TABLE kunden ADD COLUMN ust_idnr_validierung_datum DATE"))
            cols149_lieferanten = {r[1] for r in conn.execute(text("PRAGMA table_info(lieferanten)")).fetchall()}
            if "ust_idnr_validiert" not in cols149_lieferanten:
                conn.execute(text("ALTER TABLE lieferanten ADD COLUMN ust_idnr_validiert BOOLEAN NOT NULL DEFAULT 0"))
            if "ust_idnr_validierung_datum" not in cols149_lieferanten:
                conn.execute(text("ALTER TABLE lieferanten ADD COLUMN ust_idnr_validierung_datum DATE"))
            conn.execute(text("PRAGMA user_version = 149"))
            conn.commit()
            print("[Migration] Schema auf Version 149 (Issue #358: ust_idnr_validiert/-datum für Lieferanten, Datum-Spalte für Kunden)")

        if version < 150:
            # Profilmanager (v0.6.0) war zunächst immer sichtbar - Nutzer-Feedback: die
            # meisten Installationen brauchen nie ein zweites Profil, der Menüpunkt stiftet
            # dann nur Verwirrung. Sichtbarkeitsregel im Frontend: profilmanager_aktiv ODER
            # es existiert bereits mehr als ein Profil (AppLayout.tsx) - so bleibt der Zugang
            # erhalten, falls jemand den Schalter nach dem Anlegen mehrerer Profile wieder
            # deaktiviert.
            cols150 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "profilmanager_aktiv" not in cols150:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN profilmanager_aktiv BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 150"))
            conn.commit()
            print("[Migration] Schema auf Version 150 (unternehmen.profilmanager_aktiv – Profile-Menüpunkt optional)")

        if version < 151:
            # Issue #368: getrennte Standard-Einleitungs-/Schlusstexte je Dokumenttyp statt
            # eines einzigen globalen Texts für alle. unternehmen.einleitungstext bleibt
            # unverändert der Rechnung-Standardtext (kein Rename, kein Migrationsrisiko für
            # bereits produktiv genutzte Werte) - neu sind schlusstext (Pendant für Rechnung)
            # sowie je ein Einleitungs-/Schlusstext-Paar für die vier optionalen Dokumenttypen.
            # rechnungen.schlusstext ist das universelle Dokument-Override, analog zum
            # bestehenden rechnungen.einleitungstext.
            cols151_unt = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for spalte in (
                "schlusstext",
                "einleitungstext_angebot", "schlusstext_angebot",
                "einleitungstext_auftrag", "schlusstext_auftrag",
                "einleitungstext_proforma", "schlusstext_proforma",
                "einleitungstext_lieferschein", "schlusstext_lieferschein",
            ):
                if spalte not in cols151_unt:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {spalte} TEXT"))
            cols151_re = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "schlusstext" not in cols151_re:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN schlusstext TEXT"))
            conn.execute(text("PRAGMA user_version = 151"))
            conn.commit()
            print("[Migration] Schema auf Version 151 (Issue #368: Einleitungs-/Schlusstext je Dokumenttyp)")

        if version < 152:
            # Datenfix (Nutzer-Feedback): Die Nummernkreise fuer Angebot/Auftrag/Proforma/
            # Stornorechnung wurden seit ihrer jeweiligen Einfuehrung (Migration 55/59/60/90)
            # mit dem Format "...-JJNNNN" angelegt ("JJ"=Jahr, "NNNN"=Nummer) - Platzhalter,
            # die _belegnr_aus_format() (api/journal.py) nie erkannt hat (dort werden nur
            # YYYY/YY/MM/TT/# unterstuetzt). Diese vier Dokumenttypen bekamen dadurch seit
            # Einfuehrung buchstaeblich die unveraenderte Formatvorlage als "Nummer", z.B.
            # "ANG-JJNNNN" statt einer echten Nummer wie "ANG-260007". Betrifft nur die
            # Erzeugung KUENFTIGER Nummern - bereits ausgestellte Dokumente mit der falschen
            # Nummer bleiben unveraendert (GoBD: keine rueckwirkende Aenderung ausgegebener
            # Belegnummern). Guard "WHERE format LIKE '%JJNNNN%'" laesst abweichend gesetzte
            # eigene Formate der Nutzerin unangetastet.
            conn.execute(text("""
                UPDATE nummernkreise SET format = REPLACE(format, 'JJNNNN', 'YY####')
                WHERE format LIKE '%JJNNNN%'
            """))
            conn.execute(text("PRAGMA user_version = 152"))
            conn.commit()
            print("[Migration] Schema auf Version 152 (Datenfix: Nummernkreis-Format JJNNNN -> YY#### für Angebot/Auftrag/Proforma/Stornorechnung)")

        if version < 153:
            # Issue #375: kategorien.ust_sonderfall - persistente Sonderfall-Kennung als Quelle
            # der Wahrheit fuer Reverse-Charge-Klassifizierung (ig_erwerb|13b_abs1|13b_abs2|
            # einfuhr_ust), unabhaengig vom SKR-Konto der Kategorie. Bisher wurde der Sonderfall
            # ausschliesslich aus dem AKTUELLEN konto_skr03/04 der Kategorie abgeleitet - aendert
            # eine Nutzerin das Konto ueber user_modified_skr03/04 (ein explizit unterstuetztes
            # Feature), brach die gesamte Sonderfall-Behandlung lautlos weg (falsche Netto/USt-
            # Aufteilung, falsche/fehlende UStVA-Kennziffer, Vorsteuer faellt auf KZ 66 zurueck).
            cols153 = {r[1] for r in conn.execute(text("PRAGMA table_info(kategorien)")).fetchall()}
            if "ust_sonderfall" not in cols153:
                conn.execute(text("ALTER TABLE kategorien ADD COLUMN ust_sonderfall TEXT"))

            # Backfill ueber den NAMEN (nicht das aktuelle Konto) - genau das macht die
            # Erkennung robust gegen eine bereits erfolgte Kontoanpassung.
            _sonderfall_namen = {
                "Wareneinkauf EU": "ig_erwerb",
                "EU-Dienstleistungen (§13b Abs. 1)": "13b_abs1",
                "Drittland-Dienstleistungen (§13b Abs. 1)": "13b_abs2",
                "Bauleistungen / §13b Abs. 2": "13b_abs2",
                "Einfuhrumsatzsteuer (Zoll/DHL)": "einfuhr_ust",
            }
            for _name, _sf in _sonderfall_namen.items():
                conn.execute(
                    text("UPDATE kategorien SET ust_sonderfall = :sf WHERE name = :name AND ust_sonderfall IS NULL"),
                    {"sf": _sf, "name": _name},
                )

            # Datenfix: "Drittland-Dienstleistungen" ist §13b Abs. 2 (Empfaenger im Ausland,
            # nicht im uebrigen Gemeinschaftsgebiet ansaessig), NICHT Abs. 1 (das gilt nur fuer
            # EU-Lieferanten) - Name und Beschreibung waren seit Einfuehrung der Kategorie falsch
            # beschriftet, und ihr Konto (3125/5925) lief im Code bisher faelschlich im selben
            # Zweig wie die echte Abs.-1-Kategorie "EU-Dienstleistungen" mit (siehe Korrektur in
            # api/rechnungen.py::_klassifiziere_sonderfall() und api/journal.py::_felder_aus_data()).
            conn.execute(text("""
                UPDATE kategorien SET
                    name = 'Drittland-Dienstleistungen (§13b Abs. 2)',
                    beschreibung = 'z. B. Anthropic/Claude, OpenAI, andere US-SaaS-Anbieter. Reverse Charge: Du schuldest die USt (KZ 84/85) und kannst sie als Vorsteuer (KZ 67) abziehen. Rechnungsbetrag = Nettobetrag.'
                WHERE name = 'Drittland-Dienstleistungen (§13b Abs. 1)'
            """))

            # Bereits gebuchte Alt-Belege auf dieser Kategorie rueckwirkend korrigieren, damit
            # sie in der UStVA-Anzeigehilfe ab sofort in KZ 84/85 statt KZ 46/47 erscheinen -
            # gleiches Muster wie fruehere Datenfix-Migrationen (z.B. 124/125/146). Die Trigger
            # protect_journal_* / protect_vorsteuer_ansprueche_* wurden oben bereits gedroppt.
            conn.execute(text("""
                UPDATE journal SET ust_sonderfall = '13b_abs2'
                WHERE ust_sonderfall = '13b_abs1'
                AND kategorie_id IN (SELECT id FROM kategorien WHERE name = 'Drittland-Dienstleistungen (§13b Abs. 2)')
            """))
            conn.execute(text("""
                UPDATE vorsteuer_ansprueche SET ust_sonderfall = '13b_abs2'
                WHERE ust_sonderfall = '13b_abs1'
                AND kategorie_id IN (SELECT id FROM kategorien WHERE name = 'Drittland-Dienstleistungen (§13b Abs. 2)')
            """))

            conn.execute(text("PRAGMA user_version = 153"))
            conn.commit()
            print("[Migration] Schema auf Version 153 (Issue #375: kategorien.ust_sonderfall persistent, Drittland-Dienstleistungen §13b Abs.1 -> Abs.2 korrigiert)")

        if version < 154:
            # Issue #147: Thunderbird als dritte Mailversand-Option (bisher nur Rechnungen).
            cols154 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "thunderbird_aktiv" not in cols154:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN thunderbird_aktiv BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 154"))
            conn.commit()
            print("[Migration] Schema auf Version 154 (Issue #147: unternehmen.thunderbird_aktiv)")

        if version < 155:
            # Issue #379: bank_transaktionen.ignoriert - Transaktion vom Abgleich ausschliessen
            # (z.B. interne Umbuchung zwischen eigenen Konten), ohne sie wie "Privat"
            # (ist_geschaeftlich=0) zu klassifizieren - beides ist bei Mischkonten getrennt
            # relevant und wird daher als eigenes Flag statt als dritter ist_geschaeftlich-Wert
            # gefuehrt.
            cols155 = {r[1] for r in conn.execute(text("PRAGMA table_info(bank_transaktionen)")).fetchall()}
            if "ignoriert" not in cols155:
                conn.execute(text("ALTER TABLE bank_transaktionen ADD COLUMN ignoriert BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 155"))
            conn.commit()
            print("[Migration] Schema auf Version 155 (Issue #379: bank_transaktionen.ignoriert)")

        if version < 156:
            # Issue #387: rechnungen.kunden_bestellnummer - Bestellnummer des Kunden (nur
            # Ausgang), analog zu externe_belegnr (Lieferanten-Rechnungsnr., nur Eingang).
            # Wird auf ZUGFeRD BT-13 (BuyerOrderReferencedDocument) abgebildet.
            cols156 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "kunden_bestellnummer" not in cols156:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN kunden_bestellnummer VARCHAR(100)"))
            conn.execute(text("PRAGMA user_version = 156"))
            conn.commit()
            print("[Migration] Schema auf Version 156 (Issue #387: rechnungen.kunden_bestellnummer)")

        if version < 157:
            # Issue #385: aenderungsprotokoll-Tabelle - GoBD-Nachweis fuer nachtraegliche
            # Software-Eingriffe (Migrationen) auf bereits versiegelte (immutable) Zeilen.
            # Schutz-Trigger dafuer werden in _setup_gobd_triggers() angelegt (dort auch bei
            # jedem Start neu, wie fuer journal/tagesabschluesse/vorsteuer_ansprueche).
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS aenderungsprotokoll (
                    id INTEGER PRIMARY KEY,
                    tabelle VARCHAR(50) NOT NULL,
                    datensatz_id INTEGER NOT NULL,
                    feld VARCHAR(100) NOT NULL,
                    alter_wert TEXT,
                    neuer_wert TEXT,
                    migration_version INTEGER NOT NULL,
                    grund VARCHAR(500) NOT NULL,
                    erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """))
            conn.execute(text("PRAGMA user_version = 157"))
            conn.commit()
            print("[Migration] Schema auf Version 157 (Issue #385: aenderungsprotokoll-Tabelle)")

        if version < 158:
            # Issue #383: ZUGFeRD-Anhänge (rechnungsbegleitende Dokumente wie
            # Stundennachweis/Vertrag) als AdditionalReferencedDocument einbettbar - opt-in.
            cols158 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "zugferd_anhaenge_aktiv" not in cols158:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN zugferd_anhaenge_aktiv BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS rechnung_zugferd_anhaenge (
                    id INTEGER PRIMARY KEY,
                    rechnung_id INTEGER NOT NULL REFERENCES rechnungen(id) ON DELETE CASCADE,
                    beleg_id INTEGER NOT NULL REFERENCES belege(id) ON DELETE CASCADE,
                    bezeichnung VARCHAR(200),
                    erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """))
            conn.execute(text("PRAGMA user_version = 158"))
            conn.commit()
            print("[Migration] Schema auf Version 158 (Issue #383: ZUGFeRD-Anhänge)")

        if version < 159:
            # Issue #372: Migration 153 hat journal.ust_sonderfall / vorsteuer_ansprueche.
            # ust_sonderfall nur fuer Zeilen korrigiert, die BEREITS faelschlich '13b_abs1'
            # gespeichert hatten (UPDATE ... WHERE ust_sonderfall = '13b_abs1'). Alt-Buchungen
            # von VOR Einfuehrung der Sonderfall-Erkennung haben dort schlicht NULL stehen,
            # obwohl ihre verknuepfte Kategorie laengst ein korrektes kategorien.ust_sonderfall
            # traegt (Namens-Backfill aus Migration 153) - ustva.py liest aber ausschliesslich
            # das auf der Zeile SELBST gespeicherte Tag (nicht das der Kategorie), wodurch diese
            # Alt-Buchungen in der UStVA nirgends mehr auftauchen (KZ 46/47/84/85/67 fehlen, oder
            # die Vorsteuer faellt versehentlich unter die normale KZ 66).
            #
            # Bewusst NUR das Tag nachtragen, keine Betraege (netto_betrag/ust_betrag/
            # vorsteuer_betrag) anfassen - ob bei einzelnen Alt-Buchungen zusaetzlich auch die
            # Arithmetik falsch war (z.B. ueber den Bank-Import-Pfad, der vor seinem eigenen Fix
            # gar keine Sonderfall-Erkennung fuer Eingangsrechnungen hatte), laesst sich generisch
            # nicht sicher entscheiden - siehe Diskussion in Issue #372.
            from utils.aenderungsprotokoll import protokolliere_aenderung

            _grund159 = "Issue #372: ust_sonderfall-Tag aus verknuepfter Kategorie nachgetragen (Alt-Buchung vor Migration 153/375)"
            for _tabelle159 in ("journal", "vorsteuer_ansprueche"):
                _betroffene = conn.execute(text(f"""
                    SELECT t.id, k.ust_sonderfall
                    FROM {_tabelle159} t
                    JOIN kategorien k ON k.id = t.kategorie_id
                    WHERE t.ust_sonderfall IS NULL AND k.ust_sonderfall IS NOT NULL
                """)).fetchall()
                for _id159, _sonderfall159 in _betroffene:
                    conn.execute(
                        text(f"UPDATE {_tabelle159} SET ust_sonderfall = :sf WHERE id = :id"),
                        {"sf": _sonderfall159, "id": _id159},
                    )
                    protokolliere_aenderung(
                        conn, tabelle=_tabelle159, datensatz_id=_id159, feld="ust_sonderfall",
                        alter_wert=None, neuer_wert=_sonderfall159,
                        migration_version=159, grund=_grund159,
                    )
                if _betroffene:
                    print(f"[Migration] {len(_betroffene)} Alt-Buchung(en) in {_tabelle159} auf ust_sonderfall nachgetragen (Issue #372)")

            conn.execute(text("PRAGMA user_version = 159"))
            conn.commit()
            print("[Migration] Schema auf Version 159 (Issue #372: ust_sonderfall-Backfill fuer Alt-Buchungen)")

        if version < 160:
            # Issue #372 (Folgefund nach Migration 159): das Tag-Backfill allein reichte nicht -
            # bei Uwe Koslowskis Alt-Buchungen stehen ust_satz/ust_betrag/vorsteuer_betrag
            # zusaetzlich auf 0, weil die additive §13b-Berechnung beim urspruenglichen Erfassen
            # (vor Einfuehrung der Reverse-Charge-Logik) schlicht noch nicht existierte. Bestaetigt
            # von Uwe: nur 19% betroffen, nur Dienstleistungs-Kategorien (keine Wareneinkauf-EU/
            # ig_erwerb-Alt-Buchungen).
            #
            # Bewusst eng begrenzt auf 13b_abs1/13b_abs2: dort ist ein gespeicherter 0%-Satz nie
            # legitim (beide hinterlegten Kategorien haben ust_satz_standard=19, keine 0%-Variante
            # vorgesehen). NICHT angefasst: ig_erwerb (dort ist 0% ein echter Fall, eigene KZ 90)
            # und einfuhr_ust (dort ist der Betrag ein manuell eingetragener Festwert von DHL/Zoll,
            # kein Prozentsatz - ust_satz_standard steht dort sogar bewusst auf 0).
            #
            # Zahlbetrag bleibt unangetastet (netto_betrag/brutto_betrag) - Reverse Charge wird
            # additiv gebucht (Zahlbetrag = Netto), die deutsche USt/Vorsteuer kommt nur
            # informativ fuer die UStVA obendrauf, siehe _berechne_vorsteuer() in rechnungen.py/
            # journal.py sowie _buche_pfad_a() in bank_import.py fuer dasselbe Muster bei
            # laufenden Buchungen.
            from decimal import Decimal as _Dec160
            from utils.aenderungsprotokoll import protokolliere_aenderung

            _grund160 = "Issue #372: §13b-USt/Vorsteuer auf Alt-Buchung additiv nachberechnet (19% von unveraendertem Zahlbetrag, Zahlbetrag selbst unangetastet)"
            _benoetigt160 = {"id", "netto_betrag", "ust_satz", "ust_betrag", "vorsteuer_betrag", "ust_sonderfall", "kategorie_id"}
            for _tabelle160 in ("journal", "vorsteuer_ansprueche"):
                _spalten160 = {r[1] for r in conn.execute(text(f"PRAGMA table_info({_tabelle160})")).fetchall()}
                if not _benoetigt160.issubset(_spalten160):
                    continue  # sehr alte/synthetische Zwischenstaende ohne diese Spalten ueberspringen
                _betroffene160 = conn.execute(text(f"""
                    SELECT t.id, t.netto_betrag, k.ust_satz_standard
                    FROM {_tabelle160} t
                    JOIN kategorien k ON k.id = t.kategorie_id
                    WHERE t.ust_sonderfall IN ('13b_abs1', '13b_abs2')
                    AND t.ust_satz = 0 AND t.ust_betrag = 0 AND t.vorsteuer_betrag = 0
                    AND k.ust_satz_standard > 0
                """)).fetchall()
                for _id160, _netto160, _satz160 in _betroffene160:
                    _neuer_ust160 = (_Dec160(str(_netto160)) * _Dec160(_satz160) / 100).quantize(_Dec160("0.01"))
                    conn.execute(
                        text(f"""
                            UPDATE {_tabelle160}
                            SET ust_satz = :satz, ust_betrag = :ust, vorsteuer_betrag = :ust
                            WHERE id = :id
                        """),
                        {"satz": _satz160, "ust": str(_neuer_ust160), "id": _id160},
                    )
                    for _feld160, _neu160 in (("ust_satz", _satz160), ("ust_betrag", str(_neuer_ust160)), ("vorsteuer_betrag", str(_neuer_ust160))):
                        protokolliere_aenderung(
                            conn, tabelle=_tabelle160, datensatz_id=_id160, feld=_feld160,
                            alter_wert=0, neuer_wert=_neu160,
                            migration_version=160, grund=_grund160,
                        )
                if _betroffene160:
                    print(f"[Migration] {len(_betroffene160)} Alt-Buchung(en) in {_tabelle160} auf USt/Vorsteuer nachberechnet (Issue #372)")

            conn.execute(text("PRAGMA user_version = 160"))
            conn.commit()
            print("[Migration] Schema auf Version 160 (Issue #372: §13b-Alt-Buchungen USt/Vorsteuer nachberechnet)")

        if version < 161:
            # Issue #400-Folgefund: buche_vorlage() (Buchungsvorlagen - "Wiederkehrende Buchung"
            # fuer Miete/Leasing/Abonnements im Kassenbuch) baut den Journal-Eintrag direkt, ohne
            # ueber journal.py::_felder_aus_data() zu laufen - kannte den Kleinunternehmerstatus
            # bislang nicht. Bei einer Ausgabe (z.B. Miete) wurde der Vorsteuerabzug rein aus
            # ust_satz > 0 abgeleitet, bei einer Einnahme blieb ein (ggf. versehentlich) gesetzter
            # USt-Satz unveraendert stehen - beides fuer einen Kleinunternehmer unzulaessig (§19
            # UStG). Kein reines Anzeigeproblem: journal.vorsteuer_betrag fliesst direkt in
            # EUER-Zeile 57 (abziehbare Vorsteuer) ein (euer.py) und diese Zeilen sind seit
            # Erstellung GoBD-unveraenderlich, ein nachtraegliches manuelles Korrigieren war nicht
            # moeglich. Betrifft ausschliesslich ueber Buchungsvorlagen erzeugte Zeilen
            # (journal.buchungsvorlage_id IS NOT NULL) - manuelle Journal-Buchungen liefen schon
            # immer ueber _felder_aus_data(), das die §19-Sperre kennt.
            from utils.aenderungsprotokoll import protokolliere_aenderung

            # ist_kleinunternehmer wurde nie per ALTER TABLE versioniert ergaenzt (Teil des
            # Basis-Schemas seit den ersten Releases) - auf einer sehr alten DB, die noch vor
            # Einfuehrung des Versionierungssystems (Migration 1→2) angelegt wurde, koennte die
            # Spalte theoretisch fehlen. Defensiv wie jede andere Migration hier zuerst pruefen.
            _unt_spalten161 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            _ist_ku161 = False
            if "ist_kleinunternehmer" in _unt_spalten161:
                _ist_ku161 = conn.execute(text("SELECT ist_kleinunternehmer FROM unternehmen LIMIT 1")).scalar()

            if _ist_ku161:
                _grund161 = "Issue #400-Folgefund: Buchungsvorlagen-Journaleintrag auf §19 UStG korrigiert"

                # Ausgabe (z.B. Miete): Vorsteuerabzug faelschlich gewaehrt. Zahlbetrag/USt-Satz/
                # -Betrag bleiben unangetastet - die spiegeln den realen, tatsaechlich vom
                # Vermieter/Lieferanten ausgewiesenen Betrag korrekt wider, nur der Abzug selbst
                # war unzulaessig.
                _betroffene161a = conn.execute(text("""
                    SELECT id, vorsteuer_betrag FROM journal
                    WHERE buchungsvorlage_id IS NOT NULL AND art = 'Ausgabe'
                    AND (vorsteuerabzug = 1 OR (vorsteuer_betrag IS NOT NULL AND vorsteuer_betrag != 0))
                """)).fetchall()
                for _id161a, _alt161a in _betroffene161a:
                    conn.execute(
                        text("UPDATE journal SET vorsteuerabzug = 0, vorsteuer_betrag = 0 WHERE id = :id"),
                        {"id": _id161a},
                    )
                    protokolliere_aenderung(
                        conn, tabelle="journal", datensatz_id=_id161a, feld="vorsteuer_betrag",
                        alter_wert=_alt161a, neuer_wert=0, migration_version=161, grund=_grund161,
                    )
                if _betroffene161a:
                    print(f"[Migration] {len(_betroffene161a)} Buchungsvorlagen-Ausgabe(n) in journal: Vorsteuerabzug zurueckgenommen (Issue #400)")

                # Einnahme (z.B. Abo-Erloes): USt-Satz faelschlich > 0 - fuer einen Kleinunter-
                # nehmer darf auf eigene Einnahmen nie USt anfallen. Der geflossene Bruttobetrag
                # bleibt unangetastet, netto_betrag wird darauf angeglichen (Netto=Brutto bei 0%).
                _betroffene161b = conn.execute(text("""
                    SELECT id, netto_betrag, ust_satz, ust_betrag, brutto_betrag FROM journal
                    WHERE buchungsvorlage_id IS NOT NULL AND art = 'Einnahme'
                    AND ust_satz IS NOT NULL AND ust_satz != 0
                """)).fetchall()
                for _id161b, _netto161b, _satz161b, _ust161b, _brutto161b in _betroffene161b:
                    conn.execute(
                        text("""
                            UPDATE journal
                            SET netto_betrag = :brutto, ust_satz = 0, ust_betrag = 0,
                                konto_ust_skr03 = NULL, konto_ust_skr04 = NULL
                            WHERE id = :id
                        """),
                        {"brutto": _brutto161b, "id": _id161b},
                    )
                    for _feld161b, _alt161b, _neu161b in (
                        ("netto_betrag", _netto161b, _brutto161b),
                        ("ust_satz", _satz161b, 0),
                        ("ust_betrag", _ust161b, 0),
                    ):
                        protokolliere_aenderung(
                            conn, tabelle="journal", datensatz_id=_id161b, feld=_feld161b,
                            alter_wert=_alt161b, neuer_wert=_neu161b, migration_version=161, grund=_grund161,
                        )
                if _betroffene161b:
                    print(f"[Migration] {len(_betroffene161b)} Buchungsvorlagen-Einnahme(n) in journal: USt zurueckgenommen (Issue #400)")

            conn.execute(text("PRAGMA user_version = 161"))
            conn.commit()
            print("[Migration] Schema auf Version 161 (Issue #400-Folgefund: Buchungsvorlagen §19 UStG korrigiert)")

        if version < 162:
            # Issue #399 Wunsch 1: der "RE-"/"ER-"-Praefix vor Ausgangs-/Eingangsrechnungs-
            # nummern stand bislang fest im Code (rechnungen.py/wiederkehrend.py), nicht im
            # frei konfigurierbaren Nummernkreis-Format - eine eigene Rechnungsnummern-
            # Konvention (z.B. "R###-YYYY") wurde dadurch immer zu "RE-R###-YYYY" verfaelscht.
            # Der Code haengt jetzt keinen Praefix mehr an, das Format entscheidet allein.
            # Nur Nummernkreise, die noch exakt auf dem alten Auslieferungszustand "YY####"
            # stehen, werden hier auf "RE-YY####"/"ER-YY####" gehoben - damit aendert sich fuer
            # alle, die das Format nie angepasst haben, am sichtbaren Ergebnis nichts. Wer das
            # Format bereits selbst angepasst hatte (format != "YY####"), wird NICHT angefasst -
            # sonst wuerde genau der in Issue #399 beschriebene Fehler hier erneut entstehen
            # (eigenes Format zusaetzlich mit RE- verfaelscht statt entfaelscht).
            conn.execute(text("""
                UPDATE nummernkreise SET format = 'RE-YY####'
                WHERE typ = 'rechnung_ausgang' AND format = 'YY####'
            """))
            conn.execute(text("""
                UPDATE nummernkreise SET format = 'ER-YY####'
                WHERE typ = 'rechnung_eingang' AND format = 'YY####'
            """))
            conn.execute(text("PRAGMA user_version = 162"))
            conn.commit()
            print("[Migration] Schema auf Version 162 (Issue #399: RE-/ER-Praefix aus Code ins Nummernkreis-Format gehoben)")

        if version < 163:
            # Issue #404: geschaeftsjahr_beginn existiert bereits seit dem allerersten Schema
            # (vom DATEV-Export genutzt), war aber nirgends in der UI setzbar und wurde von der
            # EUER-Berechnung ignoriert (fest 01.01.-31.12.). wirtschaftsjahr_abweichend_aktiv
            # ist ein reiner UI-Sichtbarkeits-Schalter (Opt-in, Default aus) - geschaeftsjahr_
            # beginn bleibt die einzige Quelle der Wahrheit fuer die Zeitraumberechnung
            # (utils/wirtschaftsjahr.py), s. schemas.py::erzwinge_kalenderjahr_wenn_inaktiv.
            cols163 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "wirtschaftsjahr_abweichend_aktiv" not in cols163:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN wirtschaftsjahr_abweichend_aktiv BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 163"))
            conn.commit()
            print("[Migration] Schema auf Version 163 (Issue #404: abweichendes Wirtschaftsjahr optional aktivierbar)")

        if version < 164:
            # Issue #419 Phase 1: Abschlagsrechnung als eigener dokument_typ. Opt-in-Schalter
            # (Default aus, kein Auftritt im Setup-Wizard) analog zu wiederkehrend_aktiv.
            cols164 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "abschlagsrechnungen_aktiv" not in cols164:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN abschlagsrechnungen_aktiv BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 164"))
            conn.commit()
            print("[Migration] Schema auf Version 164 (Issue #419: Abschlagsrechnungen optional aktivierbar)")

        if version < 165:
            # Issue #419 Phase 2: Verrechnung von Abschlagsrechnungen in der Schlussrechnung.
            # verrechnet_in_rechnung_id sitzt auf der Abschlagsrechnung (Quelle, zeitlich vor
            # dem Ziel) und zeigt auf die Schlussrechnung - bewusst umgekehrte Richtung zum
            # sonst üblichen <ziel>_zu_<quelle>-Muster. abschlag_rechnung_id auf
            # rechnungspositionen markiert automatisch generierte Abzugszeilen, damit der
            # generische Positions-Editor sie nicht unbemerkt loeschen/aendern kann.
            cols165 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "verrechnet_in_rechnung_id" not in cols165:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN verrechnet_in_rechnung_id INTEGER REFERENCES rechnungen(id)"))
            pos_cols165 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungspositionen)")).fetchall()}
            if "abschlag_rechnung_id" not in pos_cols165:
                conn.execute(text("ALTER TABLE rechnungspositionen ADD COLUMN abschlag_rechnung_id INTEGER REFERENCES rechnungen(id)"))
            conn.execute(text("PRAGMA user_version = 165"))
            conn.commit()
            print("[Migration] Schema auf Version 165 (Issue #419: Verrechnung von Abschlagsrechnungen in der Schlussrechnung)")

        if version < 166:
            # Datenfix Issue #426: naechste_nummer() (api/nummernkreise.py) erkannte einen
            # Jahreswechsel bisher ueber "letztes_jahr != bezug.year" - das griff auch
            # RUECKWAERTS. Wurde nach einer 2026er-Eingangsrechnung eine aeltere, noch nicht
            # erfasste 2025er-Rechnung nachgetragen (typischer Fall: Papierbelege werden nicht
            # chronologisch nach Rechnungsdatum erfasst), wertete das den Rollover faelschlich
            # als "neues Jahr" und setzte naechste_nr auf 1 zurueck - die naechste echte
            # 2026er-Rechnung erhielt dadurch exakt dieselbe Nummer wie eine bereits vergebene
            # (vier unterschiedliche Lieferanten mit "ER-260009", UweKoslowski). Reine
            # Zaehlerlogik ist jetzt vorwaerts-only gefixt (Phase 1) - dieser Block (Phase 2)
            # repariert bereits entstandene Dubletten in Bestandsinstallationen: pro
            # (typ, rechnungsnummer)-Dublette behaelt die aelteste Zeile (kleinste id) ihre
            # Nummer, alle weiteren bekommen einen angehaengten "-2"/"-3"/... Suffix - macht sie
            # eindeutig, ohne die urspruengliche (falsche) Nummer unkenntlich zu machen. Betrifft
            # nur die interne Nummer selbst, keine Betraege/Journalbuchungen/Signaturen.
            from utils.aenderungsprotokoll import protokolliere_aenderung

            _dubletten166 = conn.execute(text("""
                SELECT typ, rechnungsnummer, COUNT(*) AS n
                FROM rechnungen
                WHERE rechnungsnummer IS NOT NULL AND rechnungsnummer != ''
                GROUP BY typ, rechnungsnummer
                HAVING COUNT(*) > 1
            """)).fetchall()
            _anzahl166 = 0
            for _typ166, _nr166, _n166 in _dubletten166:
                _zeilen166 = conn.execute(text("""
                    SELECT id FROM rechnungen WHERE typ = :typ AND rechnungsnummer = :nr ORDER BY id
                """), {"typ": _typ166, "nr": _nr166}).fetchall()
                for _idx166, (_id166,) in enumerate(_zeilen166):
                    if _idx166 == 0:
                        continue  # aelteste Zeile behaelt die Original-Nummer
                    _neue_nr166 = f"{_nr166}-{_idx166 + 1}"
                    conn.execute(
                        text("UPDATE rechnungen SET rechnungsnummer = :neu WHERE id = :id"),
                        {"neu": _neue_nr166, "id": _id166},
                    )
                    protokolliere_aenderung(
                        conn, tabelle="rechnungen", datensatz_id=_id166, feld="rechnungsnummer",
                        alter_wert=_nr166, neuer_wert=_neue_nr166, migration_version=166,
                        grund="Issue #426: doppelt vergebene interne Rechnungsnummer durch "
                              "rueckwaerts greifenden Jahreswechsel-Reset disambiguiert",
                    )
                    _anzahl166 += 1
            if _anzahl166:
                print(f"[Migration] {_anzahl166} doppelt vergebene Rechnungsnummer(n) disambiguiert (Issue #426)")
            conn.execute(text("PRAGMA user_version = 166"))
            conn.commit()
            print("[Migration] Schema auf Version 166 (Issue #426: Nummernkreis-Jahreswechsel nur vorwaerts + Dublettenfix)")

        if version < 167:
            cols167 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "zahlungshinweis_text" not in cols167:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN zahlungshinweis_text TEXT"))
            conn.execute(text("PRAGMA user_version = 167"))
            conn.commit()
            print("[Migration] Schema auf Version 167 (Issue #436: unternehmen.zahlungshinweis_text – eigener Zahlungshinweis mit Platzhaltern)")

        if version < 168:
            cols168_u = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for col in ("anrede_text", "anrede_fallback"):
                if col not in cols168_u:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {col} TEXT"))
            cols168_k = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden)")).fetchall()}
            for col, typ in (("anrede", "VARCHAR(10)"), ("anrede_individuell", "VARCHAR(200)")):
                if col not in cols168_k:
                    conn.execute(text(f"ALTER TABLE kunden ADD COLUMN {col} {typ}"))
            conn.execute(text("PRAGMA user_version = 168"))
            conn.commit()
            print("[Migration] Schema auf Version 168 (Issue #440: anpassbare Anrede – unternehmen.anrede_text/_fallback, kunden.anrede/_individuell)")

        if version < 169:
            cols169 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "backup_extern_anzahl" not in cols169:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN backup_extern_anzahl INTEGER NOT NULL DEFAULT 5"))
            conn.execute(text("PRAGMA user_version = 169"))
            conn.commit()
            print("[Migration] Schema auf Version 169 (Issue #442: unternehmen.backup_extern_anzahl – Rotation externer Backups)")

        if version < 170:
            # Issue #451: Rechnungspostfach per IMAP. Tabelle postfach_eingang legt create_all() an.
            cols170 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for col, typ in (
                ("postfach_aktiv",              "BOOLEAN NOT NULL DEFAULT 0"),
                ("imap_host",                   "VARCHAR(200)"),
                ("imap_port",                   "INTEGER NOT NULL DEFAULT 993"),
                ("imap_ssl",                    "BOOLEAN NOT NULL DEFAULT 1"),
                ("imap_user",                   "VARCHAR(200)"),
                ("imap_passwort",               "TEXT"),
                ("imap_ordner",                 "VARCHAR(200) NOT NULL DEFAULT 'INBOX'"),
                ("imap_beim_start",             "BOOLEAN NOT NULL DEFAULT 0"),
                ("imap_zertifikat_ignorieren",  "BOOLEAN NOT NULL DEFAULT 0"),
                ("imap_zertifikat_fingerprint", "VARCHAR(64)"),
            ):
                if col not in cols170:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {col} {typ}"))
            conn.execute(text("PRAGMA user_version = 170"))
            conn.commit()
            print("[Migration] Schema auf Version 170 (Issue #451: Rechnungspostfach per IMAP – unternehmen.postfach_aktiv/imap_*)")

        if version < 171:
            # Issue #451: Mail wird erst beim Übernehmen verschoben - dafür muss sie wiederauffindbar sein
            cols171 = {r[1] for r in conn.execute(text("PRAGMA table_info(postfach_eingang)")).fetchall()}
            if cols171:   # Tabelle existiert (create_all legt sie auf neuen DBs bereits vollständig an)
                for col, typ in (
                    ("mail_ordner",      "VARCHAR(200)"),
                    ("mail_uidvalidity", "VARCHAR(32)"),
                    ("mail_uid",         "VARCHAR(32)"),
                    ("mail_message_id",  "VARCHAR(500)"),
                ):
                    if col not in cols171:
                        conn.execute(text(f"ALTER TABLE postfach_eingang ADD COLUMN {col} {typ}"))
            # Abrufstand (Ordner/UIDVALIDITY/letzte geprüfte UID als JSON) - nur neue Mails prüfen
            cols171_u = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if "imap_abruf_stand" not in cols171_u:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN imap_abruf_stand TEXT"))
            conn.execute(text("PRAGMA user_version = 171"))
            conn.commit()
            print("[Migration] Schema auf Version 171 (Issue #451: postfach_eingang.mail_ordner/uidvalidity/uid/message_id)")

        if version < 172:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "import_quelle" not in cols:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN import_quelle VARCHAR(30)"))
            conn.execute(text("PRAGMA user_version = 172"))
            conn.commit()
            print("[Migration] Schema auf Version 172 (Issue #445: rechnungen.import_quelle – CSV-Import Altbestand)")

        if version < 173:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS import_mapping_vorlagen (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name VARCHAR(100) NOT NULL,
                    typ VARCHAR(20) NOT NULL,
                    hat_header BOOLEAN DEFAULT 1,
                    mapping_json TEXT NOT NULL,
                    typ_erkennung_aktiv BOOLEAN DEFAULT 0,
                    erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """))
            conn.execute(text("PRAGMA user_version = 173"))
            conn.commit()
            print("[Migration] Schema auf Version 173 (Issue #445: import_mapping_vorlagen auch auf frisch angelegten DBs)")

        if version < 174:
            # Issue #456-Nebenfund: vor v0.6.4 (#372-Fix) bekamen Zahlungen auf Ausgangsrechnungen
            # mit ist_reverse_charge (EU-B2B-Dienstleistung, §3a Abs. 2 UStG) über den Fallback in
            # _klassifiziere_sonderfall() fälschlich ust_sonderfall='13b_abs1' - als wären wir
            # Leistungsempfänger. Folgen bis heute: die UStVA verbucht sie im Sonderfall-Zweig als
            # §13b-Storno (KZ 46/47/67) statt in KZ 21. Zusätzlich hat Migration 160 genau diese
            # Zeilen (13b + 0%) ohne Prüfung der Buchungsrichtung um 19% USt/Vorsteuer "ergänzt" -
            # die EÜR sieht das nur deshalb nicht, weil sie bei gesetztem Sonderfall USt/Vorsteuer
            # überspringt. Fix: Sonderfall entfernen UND die Änderung aus Migration 160 auf ihren
            # protokollierten Altwert zurücksetzen (nur wo das Änderungsprotokoll sie belegt - sonst
            # landete die erfundene USt nach dem Entfernen des Sonderfalls in EÜR-Zeile 17/57).
            # Jede Änderung wird protokolliert; die Signaturen berechnet _migrate_signaturen() neu.
            from utils.aenderungsprotokoll import protokolliere_aenderung

            _grund174 = "Issue #456: Zahlung auf EU-Dienstleistung (Ausgangsrechnung, Reverse Charge) ist kein §13b-Fall - Sonderfall entfernt, USt/Vorsteuer aus Migration 160 zurückgesetzt"
            _j174 = {r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()}
            _r174 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            _vollstaendig174 = (
                {"ust_sonderfall", "ust_satz", "ust_betrag", "vorsteuer_betrag", "rechnung_id"} <= _j174
                and {"typ", "ist_reverse_charge"} <= _r174
            )
            # sehr alte/synthetische Zwischenstände ohne diese Spalten haben auch keine betroffenen Zeilen
            _betroffene174 = [] if not _vollstaendig174 else conn.execute(text("""
                SELECT j.id, j.ust_satz, j.ust_betrag, j.vorsteuer_betrag
                FROM journal j
                JOIN rechnungen r ON r.id = j.rechnung_id
                WHERE j.ust_sonderfall = '13b_abs1'
                AND r.typ = 'ausgang' AND r.ist_reverse_charge = 1
            """)).fetchall()
            for _id174, _satz174, _ust174, _vst174 in _betroffene174:
                conn.execute(text("UPDATE journal SET ust_sonderfall = NULL WHERE id = :id"), {"id": _id174})
                protokolliere_aenderung(
                    conn, tabelle="journal", datensatz_id=_id174, feld="ust_sonderfall",
                    alter_wert="13b_abs1", neuer_wert=None, migration_version=174, grund=_grund174,
                )
                _aktuell174 = {"ust_satz": _satz174, "ust_betrag": _ust174, "vorsteuer_betrag": _vst174}
                _alt160 = conn.execute(text("""
                    SELECT feld, alter_wert FROM aenderungsprotokoll
                    WHERE tabelle = 'journal' AND datensatz_id = :id AND migration_version = 160
                    AND feld IN ('ust_satz', 'ust_betrag', 'vorsteuer_betrag')
                """), {"id": _id174}).fetchall()
                for _feld174, _alterwert174 in _alt160:
                    conn.execute(text(f"UPDATE journal SET {_feld174} = :wert WHERE id = :id"),
                                 {"wert": _alterwert174, "id": _id174})
                    protokolliere_aenderung(
                        conn, tabelle="journal", datensatz_id=_id174, feld=_feld174,
                        alter_wert=_aktuell174[_feld174], neuer_wert=_alterwert174,
                        migration_version=174, grund=_grund174,
                    )
            if _betroffene174:
                print(f"[Migration] {len(_betroffene174)} Alt-Zahlung(en) auf EU-Dienstleistungen korrigiert (Issue #456)")
            conn.execute(text("PRAGMA user_version = 174"))
            conn.commit()
            print("[Migration] Schema auf Version 174 (Issue #456: Reverse-Charge-Ausgangszahlungen kein §13b-Sonderfall)")

        if version < 175:
            # Issue #470: "Reparatur Anlagevermögen" trug SKR03 4260 / SKR04 6335 - das ist laut
            # DATEV-Kontenrahmen 2026 "Instandhaltung betrieblicher Räume". Richtig (gegengeprüft am
            # Kontenrahmen in vorlagen/kategorien/): 4805 / 6470 "Reparaturen und Instandhaltung von
            # anderen Anlagen und Betriebs- und Geschäftsausstattung". Eigene Anpassungen
            # (user_modified_skr03/04) bleiben erhalten. Die EÜR-Zeile (60 → 48) setzt
            # _migrate_kategorien() bei jedem Start; bereits gebuchte Journaleinträge behalten
            # ihren Konto-Snapshot (GoBD).
            _k175 = {r[1] for r in conn.execute(text("PRAGMA table_info(kategorien)")).fetchall()}
            if {"konto_skr03_default", "konto_skr04_default", "user_modified_skr03", "user_modified_skr04"} <= _k175:
                conn.execute(text("""
                    UPDATE kategorien SET
                        konto_skr03_default = '4805',
                        konto_skr04_default = '6470',
                        konto_skr03 = CASE WHEN user_modified_skr03 = 0 THEN '4805' ELSE konto_skr03 END,
                        konto_skr04 = CASE WHEN user_modified_skr04 = 0 THEN '6470' ELSE konto_skr04 END
                    WHERE name = 'Reparatur Anlagevermögen'
                """))
            conn.execute(text("PRAGMA user_version = 175"))
            conn.commit()
            print("[Migration] Schema auf Version 175 (Issue #470: Konten Reparatur Anlagevermögen 4805/6470)")

        if version < 176:
            # Issue #475: optionale Spalte "Pos." in der Standard-Vorlage (Vorlage 1 hat sie immer)
            _u176 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if _u176 and "pdf_positionsnummern" not in _u176:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN pdf_positionsnummern BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 176"))
            conn.commit()
            print("[Migration] Schema auf Version 176 (Issue #475: unternehmen.pdf_positionsnummern)")

        if version < 177:
            # Issue #474: eigene Bemerkung für die E-Rechnung (BT-22), Opt-in-Schalter
            _u177 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if _u177 and "bt22_bemerkung_aktiv" not in _u177:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN bt22_bemerkung_aktiv BOOLEAN NOT NULL DEFAULT 0"))
            _r177 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if _r177 and "bemerkung_erechnung" not in _r177:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN bemerkung_erechnung TEXT"))
            conn.execute(text("PRAGMA user_version = 177"))
            conn.commit()
            print("[Migration] Schema auf Version 177 (Issue #474: rechnungen.bemerkung_erechnung)")

        if version < 178:
            # Issue #470 (Folgemeldung): Reise- und Fahrtkosten-Kategorien.
            # 1. Konten gegengeprüft am DATEV-Kontenrahmen 2026 (vorlagen/kategorien/): der
            #    Reisekosten-Block lag seit Migration 25 auf Arbeitnehmer- bzw. Bewirtungskonten
            #    (z. B. SKR04 6644 = Nicht abzugsfähige Bewirtungskosten, SKR03 4560 = Mautgebühren).
            #    Richtig für Unternehmer: 4673/6673 Fahrtkosten, 4674/6674 Verpflegungsmehraufwand,
            #    4676/6680 Übernachtung und Reisenebenkosten, 4590/6590 Kosten für betrieblich
            #    genutzte, zum Privatvermögen gehörende Fahrzeuge. Eigene Anpassungen
            #    (user_modified_skr03/04) bleiben erhalten, gebuchte Einträge behalten ihren
            #    Konto-Snapshot (GoBD).
            # 2. "Reisekosten – ÖPNV": Fahrausweise berechtigen zum Vorsteuerabzug (§ 35 UStDV),
            #    Nah- und Fernverkehr meist 7 % - war 0 % Vorsteuer / 0 % USt. Bereits gebuchte
            #    Einträge bleiben unverändert (vorsteuer_betrag ist je Buchung gespeichert).
            # 3. "Fahrtkosten Privat-PKW": EÜR-Zeile 70 → 71 (Kz 147 Nutzungseinlage, Fahrzeug
            #    gehört nicht zum Betriebsvermögen) - nur wo noch die alte Standardzeile steht.
            _k178 = {r[1] for r in conn.execute(text("PRAGMA table_info(kategorien)")).fetchall()}
            if {"konto_skr03_default", "konto_skr04_default", "user_modified_skr03", "user_modified_skr04"} <= _k178:
                for _name, _s03, _s04 in [
                    ("Reisekosten – Übernachtung", "4676", "6680"),
                    ("Reisekosten – Nebenkosten", "4676", "6680"),
                    ("Reisekosten – ÖPNV", "4673", "6673"),
                    ("Verpflegungsmehraufwand", "4674", "6674"),
                    ("Fahrtkosten Privat-PKW (0,10 €/km)", "4590", "6590"),
                ]:
                    conn.execute(text("""
                        UPDATE kategorien SET
                            konto_skr03_default = :s03,
                            konto_skr04_default = :s04,
                            konto_skr03 = CASE WHEN user_modified_skr03 = 0 THEN :s03 ELSE konto_skr03 END,
                            konto_skr04 = CASE WHEN user_modified_skr04 = 0 THEN :s04 ELSE konto_skr04 END
                        WHERE name = :name
                    """), {"s03": _s03, "s04": _s04, "name": _name})
            if _k178:
                conn.execute(text("""
                    UPDATE kategorien SET vorsteuer_prozent = 100, ust_satz_standard = 7
                    WHERE name = 'Reisekosten – ÖPNV' AND vorsteuer_prozent = 0
                """))
                conn.execute(text("""
                    UPDATE kategorien SET euer_zeile = 71
                    WHERE name = 'Fahrtkosten Privat-PKW (0,10 €/km)' AND euer_zeile = 70
                """))
            conn.execute(text("PRAGMA user_version = 178"))
            conn.commit()
            print("[Migration] Schema auf Version 178 (Issue #470: Reise-/Fahrtkostenkonten, ÖPNV-Vorsteuer, Nutzungseinlage Zeile 71)")

        if version < 179:
            # Issue #470-Folgeprüfung: alle Systemkategorien gegen den DATEV-Kontenrahmen 2026
            # (vorlagen/kategorien/) abgeglichen. Korrigiert werden nur eindeutige Fehler - Konten
            # mit anderer Bedeutung (z. B. Privateinlage auf SKR04 2100 = Privatentnahmen,
            # ig. Lieferung auf SKR04 3125 = Verbindlichkeit, Erhaltene Skonti auf SKR03 2401 =
            # Forderungsverluste), nicht existierende (Forderungsausfall 4803/6403) und reservierte
            # Konten (SKR04 4900, 3500/5500). Eigene Anpassungen (user_modified_skr03/04) bleiben
            # erhalten, gebuchte Einträge behalten ihren Konto-Snapshot (GoBD) - die Erkennung der
            # ig. Lieferung kennt deshalb beide SKR04-Nummern (utils/konten.py).
            _k179 = {r[1] for r in conn.execute(text("PRAGMA table_info(kategorien)")).fetchall()}
            if {"konto_skr03_default", "konto_skr04_default", "user_modified_skr03", "user_modified_skr04"} <= _k179:
                for _name, _s03, _s04 in [
                    ("Privatentnahme", "1800", "2100"),
                    ("Privateinlage", "1890", "2180"),
                    ("Einkommensteuer-Vorauszahlung", "1810", "2150"),
                    ("Krankenversicherung (Pflicht)", "1820", "2200"),
                    ("Pflegeversicherung (Pflicht)", "1820", "2200"),
                    ("Rentenversicherung (freiwillig)", "1820", "2200"),
                    ("Riester-Beiträge", "1820", "2200"),
                    ("Sonstige Absetzungen", "1800", "2100"),
                    ("Innergemeinschaftliche Lieferungen", "8125", "4125"),
                    ("Gewährte Skonti", "8736", "4736"),
                    ("Erhaltene Skonti", "3736", "5736"),
                    ("Forderungsausfall", "2400", "6930"),
                    ("Sonstige Einnahmen", "8603", "4830"),
                    ("Wareneinkauf Nicht-EU", "3200", "5200"),
                    ("Wareneinkauf Drittland (ohne USt)", "3200", "5200"),
                    ("Kredittilgung", "0630", "3150"),
                    ("KFZ-Reparatur", "4540", "6540"),
                    ("KFZ-Steuer", "4510", "7685"),
                    ("KFZ (Kauf)", "0320", "0520"),
                    ("Anlagevermögen (Kauf)", "0400", "0630"),
                    ("Investition aus Zuwendung Dritter", "0400", "0630"),
                    ("Mitgliedsbeiträge", "4380", "6420"),
                    ("Berufsgenossenschaft", "4138", "6120"),
                    ("Arbeitszimmer (anteilig)", "4288", "6348"),
                    ("Miete Einrichtung", "4960", "6835"),
                    ("Minijob / geringfügige Beschäftigung", "4195", "6035"),
                    ("Personalkosten Familienangehörige", "4125", "6050"),
                    ("Löhne & Gehälter", "4120", "6020"),
                    ("Löhne & Gehälter Teilzeit", "4120", "6020"),
                    ("Eigenverbrauch von Waren (19%)", "8910", "4620"),
                ]:
                    conn.execute(text("""
                        UPDATE kategorien SET
                            konto_skr03_default = :s03,
                            konto_skr04_default = :s04,
                            konto_skr03 = CASE WHEN user_modified_skr03 = 0 THEN :s03 ELSE konto_skr03 END,
                            konto_skr04 = CASE WHEN user_modified_skr04 = 0 THEN :s04 ELSE konto_skr04 END
                        WHERE name = :name
                    """), {"s03": _s03, "s04": _s04, "name": _name})
            conn.execute(text("PRAGMA user_version = 179"))
            conn.commit()
            print("[Migration] Schema auf Version 179 (Issue #470: Systemkategorien am DATEV-Kontenrahmen 2026 korrigiert)")

        if version < 180:
            # Issue #470-Folgeprüfung, Ermessensfälle (mit Nicoletta abgestimmt 2026-10-31):
            # Software & Abonnements 4940/6820 (Fachliteratur) → 4964/6837 (zeitlich befristete
            # Überlassung von Rechten/Lizenzen, üblich für SaaS-Abos); Zinsen & Darlehenskosten
            # 2140/7330 (zinsähnliche Aufwendungen) → 2120/7320 (Zinsaufwendungen langfristige
            # Verbindlichkeiten); Wareneinkauf-Kategorien 3000/5000 (Roh-, Hilfs- und Betriebs-
            # stoffe) → 3200/5200 (Wareneingang) - bewusst keine Automatikkonten (3400/5400).
            # Eigene Anpassungen bleiben erhalten, gebuchte Einträge behalten ihren Snapshot.
            _k180 = {r[1] for r in conn.execute(text("PRAGMA table_info(kategorien)")).fetchall()}
            if {"konto_skr03_default", "konto_skr04_default", "user_modified_skr03", "user_modified_skr04"} <= _k180:
                for _name, _s03, _s04 in [
                    ("Software & Abonnements", "4964", "6837"),
                    ("Zinsen & Darlehenskosten", "2120", "7320"),
                    ("Wareneinkauf", "3200", "5200"),
                    ("Wareneinkauf (7%)", "3200", "5200"),
                    ("Wareneinkauf EU (ohne USt-IdNr)", "3200", "5200"),
                    ("Wareneinkauf Drittland (USt bereits in Rechnung)", "3200", "5200"),
                    ("Wareneinkauf §25a (privat)", "3200", "5200"),
                ]:
                    conn.execute(text("""
                        UPDATE kategorien SET
                            konto_skr03_default = :s03,
                            konto_skr04_default = :s04,
                            konto_skr03 = CASE WHEN user_modified_skr03 = 0 THEN :s03 ELSE konto_skr03 END,
                            konto_skr04 = CASE WHEN user_modified_skr04 = 0 THEN :s04 ELSE konto_skr04 END
                        WHERE name = :name
                    """), {"s03": _s03, "s04": _s04, "name": _name})
            conn.execute(text("PRAGMA user_version = 180"))
            conn.commit()
            print("[Migration] Schema auf Version 180 (Issue #470: Konten Software-Abos, Darlehenszinsen, Wareneingang)")

    if version < 181:
        with engine.connect() as conn:
            # Issue #480: Einnahme-Kategorien ohne EÜR-Zeile fielen komplett aus der EÜR (Gewinn zu
            # niedrig) → Zeile 16 (nicht steuerbare BE); bei Kleinunternehmern schlüsselt
            # api/euer.py je Buchung auf Zeile 12 um. Guard IS NULL - eine bewusst gesetzte
            # eigene Zeile bleibt. „Betriebseinnahmen (0%)“ 12 → 16 und die neue Kategorie
            # „Betriebseinnahmen (Kleinunternehmer)“ (8192/4184) laufen über _migrate_kategorien().
            # Beschreibungen nur ersetzen, solange sie noch dem alten Standardtext entsprechen.
            _k181 = {r[1] for r in conn.execute(text("PRAGMA table_info(kategorien)")).fetchall()}
            if {"euer_zeile", "beschreibung"} <= _k181:
                conn.execute(text("""
                    UPDATE kategorien SET euer_zeile = 16
                    WHERE euer_zeile IS NULL AND name IN
                        ('Sonstige Einnahmen', 'Mahngebühren', 'Verzugszinsen (Einnahme)', 'Zuwendungen von Dritten')
                """))
                for _name, _alt, _neu in [
                    ("Zuwendungen von Dritten",
                     "z. B. Fördermittel, Zuschüsse, Transferleistungen",
                     "z. B. Fördermittel, betriebliche Zuschüsse. Steuerfreie Zuschüsse wie der Gründungszuschuss (§ 93 SGB III) sind keine Betriebseinnahme – als Privateinlage buchen."),
                    ("Betriebseinnahmen (0%)",
                     "z. B. Einnahmen als Kleinunternehmer (§ 19 UStG) oder steuerfreie Umsätze",
                     "Umsatzsteuerfreie (§ 4 UStG) oder nicht steuerbare Umsätze, 0 % nach § 12 Abs. 3 UStG (z. B. Photovoltaik), Reverse Charge. Als Kleinunternehmer „Betriebseinnahmen (Kleinunternehmer)“ verwenden."),
                ]:
                    conn.execute(text("""
                        UPDATE kategorien SET beschreibung = :neu
                        WHERE name = :name AND (beschreibung IS NULL OR beschreibung = :alt)
                    """), {"name": _name, "alt": _alt, "neu": _neu})
            conn.execute(text("PRAGMA user_version = 181"))
            conn.commit()
            print("[Migration] Schema auf Version 181 (Issue #480: EÜR-Zeile 16 für sonstige Einnahmen)")

    if version < 182:
        with engine.connect() as conn:
            # Issue #491: Kleinunternehmergrenze - Beginn der Tätigkeit (Gründungsjahr 25.000 €)
            # und Umsatz vor RechnungsFee (Vorjahr + Startjahr, nur für die Warnung).
            # Issue #492: Befreiungsgrund für steuerfreie Umsätze nach § 4 UStG am Unternehmen,
            # Kennzeichen „steuerfrei nach § 4“ an der Rechnung.
            _u182 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for _spalte, _typ in [
                ("taetigkeit_beginn", "DATE"),
                ("umsatz_extern_jahr", "INTEGER"),
                ("umsatz_extern_vorjahr", "NUMERIC(12,2)"),
                ("umsatz_extern_startjahr", "NUMERIC(12,2)"),
                ("steuerbefreiung_4", "VARCHAR(20)"),
            ]:
                if _u182 and _spalte not in _u182:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {_spalte} {_typ}"))
            _r182 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if _r182 and "steuerfrei_4" not in _r182:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN steuerfrei_4 BOOLEAN NOT NULL DEFAULT 0"))
            # Beginn der Tätigkeit aus den EKS-Einstellungen übernehmen (Format YYYY-MM), falls
            # dort schon eingetragen - nur wenn am Unternehmen noch leer
            _e182 = {r[1] for r in conn.execute(text("PRAGMA table_info(eks_einstellungen)")).fetchall()}
            if _u182 and "taetigkeitsbeginn" in _e182:
                _tb = conn.execute(text("SELECT taetigkeitsbeginn FROM eks_einstellungen WHERE id = 1")).scalar()
                if _tb and len(_tb) == 7 and _tb[4] == "-":
                    conn.execute(text(
                        "UPDATE unternehmen SET taetigkeit_beginn = :d WHERE taetigkeit_beginn IS NULL"
                    ), {"d": f"{_tb}-01"})
            conn.execute(text("PRAGMA user_version = 182"))
            conn.commit()
            print("[Migration] Schema auf Version 182 (Issue #491/#492: Kleinunternehmergrenze, steuerfreie Umsätze § 4)")

    if version < 183:
        # Issue #495: Empfänger im Adressfeld von Angebot/Auftrag/Proforma/Lieferschein – eine
        # Lieferadresse (Standort) des Kunden statt seiner Rechnungsanschrift. Getrennt von
        # lieferadresse_id (Lieferort-Zeile), die Rechnung geht weiter an den Kunden selbst.
        with engine.connect() as conn:
            re183 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if "empfaenger_adresse_id" not in re183:
                conn.execute(text(
                    "ALTER TABLE rechnungen ADD COLUMN empfaenger_adresse_id INTEGER REFERENCES kunden_lieferadressen(id)"
                ))
            conn.execute(text("PRAGMA user_version = 183"))
            conn.commit()
            print("[Migration] Schema auf Version 183 (Issue #495: rechnungen.empfaenger_adresse_id)")

    if version < 184:
        # Issue #495: eigene Mailadresse je Adresse (Filiale/Standort) – wird beim Versand
        # vorgeschlagen, wenn die Adresse im Adressfeld des Dokuments steht.
        with engine.connect() as conn:
            la184 = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden_lieferadressen)")).fetchall()}
            if la184 and "email" not in la184:
                conn.execute(text("ALTER TABLE kunden_lieferadressen ADD COLUMN email VARCHAR(200)"))
            conn.execute(text("PRAGMA user_version = 184"))
            conn.commit()
            print("[Migration] Schema auf Version 184 (Issue #495: kunden_lieferadressen.email)")

    if version < 185:
        # Issue #495: optionaler eigener Name/Firma je Adresse (leer = aus den Kundenstammdaten)
        with engine.connect() as conn:
            la185 = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden_lieferadressen)")).fetchall()}
            if la185 and "name" not in la185:
                conn.execute(text("ALTER TABLE kunden_lieferadressen ADD COLUMN name VARCHAR(200)"))
            conn.execute(text("PRAGMA user_version = 185"))
            conn.commit()
            print("[Migration] Schema auf Version 185 (Issue #495: kunden_lieferadressen.name)")

    if version < 186:
        # Issue #534-Folgefund: ZUGFeRD-Automatik (Firmenname + USt-IdNr./Steuernummer) lief nur
        # im Kundenformular - per CSV-Datenübernahme angelegte Kunden hatten zugferd_aktiv=0,
        # obwohl das Formular den Schalter bei denselben Daten fest einschaltet.
        with engine.connect() as conn:
            k186 = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden)")).fetchall()}
            n = 0
            if {"zugferd_aktiv", "firmenname", "ust_idnr"} <= k186:
                n = conn.execute(text(
                    "UPDATE kunden SET zugferd_aktiv = 1 "
                    "WHERE COALESCE(zugferd_aktiv, 0) = 0 "
                    "AND TRIM(COALESCE(firmenname, '')) <> '' AND TRIM(COALESCE(ust_idnr, '')) <> ''"
                )).rowcount
            conn.execute(text("PRAGMA user_version = 186"))
            conn.commit()
            print(f"[Migration] Schema auf Version 186 (Issue #534: ZUGFeRD-Automatik für {n} Kunden nachgezogen)")

    if version < 187:
        # Issue #530: öffentliche Auftraggeber (XRechnung mit Leitweg-ID) – Opt-in-Funktion,
        # Kunden-Schalter + Leitweg-ID, archivierte XRechnung-XML als Original (GoBD)
        with engine.connect() as conn:
            for tabelle, spalten in (
                ("unternehmen", [("oeffentliche_auftraggeber_aktiv", "BOOLEAN NOT NULL DEFAULT 0")]),
                ("kunden", [("oeffentlicher_auftraggeber", "BOOLEAN NOT NULL DEFAULT 0"),
                            ("leitweg_id", "VARCHAR(50)")]),
                ("rechnungen", [("original_xml_pfad", "VARCHAR(500)")]),
            ):
                cols = {r[1] for r in conn.execute(text(f"PRAGMA table_info({tabelle})")).fetchall()}
                if not cols:
                    continue
                for name, typ in spalten:
                    if name not in cols:
                        conn.execute(text(f"ALTER TABLE {tabelle} ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 187"))
            conn.commit()
            print("[Migration] Schema auf Version 187 (Issue #530: öffentliche Auftraggeber, Leitweg-ID, original_xml_pfad)")

    if version < 188:
        # Issue #505: Lagerbewegungen je Dokument (Tabelle per create_all) + Kennzeichen, ob ein
        # Dokument nach der neuen Regel gebucht wurde. Kein Backfill: Altdokumente lassen sich nicht
        # exakt rekonstruieren (Stichtag), bestehende Fehlbestände korrigiert die Inventur.
        with engine.connect() as conn:
            cols = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if cols and "lager_erfasst" not in cols:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN lager_erfasst BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 188"))
            conn.commit()
            print("[Migration] Schema auf Version 188 (Issue #505: lagerbewegungen, rechnungen.lager_erfasst)")

    if version < 189:
        with engine.connect() as conn:
            # Issue #497: Datum des Forderungsausfalls - Korrektur nach §17 Abs. 2 Nr. 1 UStG in
            # ZM und UStVA KZ 41/21. Bereits ausgebuchte Rechnungen bleiben ohne Datum (NULL).
            # (Im PR #521 als 183 nummeriert, beim Merge auf 189 verschoben)
            _r189 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if _r189 and "ausfall_datum" not in _r189:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN ausfall_datum DATE"))
            conn.execute(text("PRAGMA user_version = 189"))
            conn.commit()
            print("[Migration] Schema auf Version 189 (Issue #497: rechnungen.ausfall_datum)")

    if version < 190:
        with engine.connect() as conn:
            # Issue #567: steuerfreie Einnahmen nach § 3 Nr. 26/26a EStG je Erlös-Kategorie
            # (Übungsleiter-/Ehrenamtspauschale) - EÜR Zeile 78 und Anlage S Zeile 57.
            _k190 = {r[1] for r in conn.execute(text("PRAGMA table_info(kategorien)")).fetchall()}
            if _k190 and "steuerfrei_paragraf" not in _k190:
                conn.execute(text("ALTER TABLE kategorien ADD COLUMN steuerfrei_paragraf VARCHAR(10)"))
            conn.execute(text("PRAGMA user_version = 190"))
            conn.commit()
            print("[Migration] Schema auf Version 190 (Issue #567: kategorien.steuerfrei_paragraf)")

    if version < 191:
        with engine.connect() as conn:
            # Issue #566: Buchungsvorlagen mit Zahlungsart (bisher fest „Bank“ beim Buchen) und
            # Kunde bei Einnahme-Vorlagen. Bestehende Vorlagen behalten „Bank“.
            _b191 = {r[1] for r in conn.execute(text("PRAGMA table_info(buchungsvorlagen)")).fetchall()}
            for name, typ in [
                ("zahlungsart", "VARCHAR(20) NOT NULL DEFAULT 'Bank'"),
                ("kunde_id", "INTEGER REFERENCES kunden(id) ON DELETE SET NULL"),
            ]:
                if _b191 and name not in _b191:
                    conn.execute(text(f"ALTER TABLE buchungsvorlagen ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 191"))
            conn.commit()
            print("[Migration] Schema auf Version 191 (Issue #566: buchungsvorlagen.zahlungsart, kunde_id)")

    if version < 192:
        with engine.connect() as conn:
            # Issue #566: Lieferant bei direkt gebuchten Ausgaben - bewusst ohne REFERENCES
            # (versiegelte Zeilen, Anonymisieren des Lieferanten muss möglich bleiben).
            # Kein Backfill: bestehende Buchungen sind GoBD-versiegelt.
            _j192 = {r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()}
            if _j192 and "lieferant_id" not in _j192:
                conn.execute(text("ALTER TABLE journal ADD COLUMN lieferant_id INTEGER"))
            conn.execute(text("PRAGMA user_version = 192"))
            conn.commit()
            print("[Migration] Schema auf Version 192 (Issue #566: journal.lieferant_id)")

    if version < 193:
        with engine.connect() as conn:
            # Issue #578: voller Abzug im Anschaffungsjahr für EDV mit Nutzungsdauer 1 Jahr
            # (BMF-Schreiben Computerhardware/Software). Opt-in - bestehende Anlagegüter behalten
            # die monatsgenaue Verteilung, damit bereits abgegebene EÜR-Jahre unverändert bleiben.
            _a193 = {r[1] for r in conn.execute(text("PRAGMA table_info(anlageverzeichnis)")).fetchall()}
            if _a193 and "afa_sofort" not in _a193:
                conn.execute(text("ALTER TABLE anlageverzeichnis ADD COLUMN afa_sofort BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 193"))
            conn.commit()
            print("[Migration] Schema auf Version 193 (Issue #578: anlageverzeichnis.afa_sofort)")

    if version < 194:
        with engine.connect() as conn:
            # Issue #561: eigene Mailvorlage (Betreff + Text) für Mahnungen
            _u194 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for name, typ in [("mail_betreff_mahnung", "VARCHAR(500)"), ("mail_text_mahnung", "TEXT")]:
                if _u194 and name not in _u194:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 194"))
            conn.commit()
            print("[Migration] Schema auf Version 194 (Issue #561: unternehmen.mail_betreff_mahnung, mail_text_mahnung)")

    if version < 195:
        with engine.connect() as conn:
            # Issue #562: Schalter für die Spalte „Art.-Nr.“ auf Dokumenten. Bisher erschien sie
            # automatisch, sobald ein Artikel einen Artikelcode hatte - wer solche Einträge hat,
            # bekommt den Schalter eingeschaltet, damit sich bei niemandem ungefragt etwas ändert.
            _u195 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if _u195 and "pdf_artikelnummer" not in _u195:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN pdf_artikelnummer BOOLEAN NOT NULL DEFAULT 0"))
                hat_codes = conn.execute(text(
                    "SELECT 1 FROM artikel WHERE artikelcode IS NOT NULL AND TRIM(artikelcode) <> '' LIMIT 1"
                )).first()
                if hat_codes:
                    conn.execute(text("UPDATE unternehmen SET pdf_artikelnummer = 1"))
            conn.execute(text("PRAGMA user_version = 195"))
            conn.commit()
            print("[Migration] Schema auf Version 195 (Issue #562: unternehmen.pdf_artikelnummer)")

    if version < 196:
        with engine.connect() as conn:
            # Community-Frage: importierte/extern erstellte Rechnungen dürfen gemahnt werden. Eine
            # im Altsystem bereits verschickte Mahnstufe samt Datum wird festgehalten, damit die
            # Zählung nicht wieder bei der Zahlungserinnerung anfängt.
            _r196 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            for name, typ in [("altsystem_mahnstufe", "INTEGER NOT NULL DEFAULT 0"),
                              ("altsystem_gemahnt_am", "DATE")]:
                if _r196 and name not in _r196:
                    conn.execute(text(f"ALTER TABLE rechnungen ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 196"))
            conn.commit()
            print("[Migration] Schema auf Version 196 (rechnungen.altsystem_mahnstufe, altsystem_gemahnt_am)")

    if version < 197:
        with engine.connect() as conn:
            # Issue #568 Stufe 2: mehrere Belege je Journalbuchung. Bestehende Belege werden als
            # erster Anhang übernommen - nur INSERT in die neue Tabelle, die (ggf. versiegelte)
            # journal-Zeile selbst bleibt unverändert.
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS journal_anhaenge ("
                " id INTEGER PRIMARY KEY,"
                " journal_id INTEGER NOT NULL REFERENCES journal(id),"
                " beleg_id INTEGER NOT NULL REFERENCES belege(id),"
                " erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP)"
            ))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_journal_anhaenge_journal_id ON journal_anhaenge (journal_id)"))
            _j197 = {r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()}
            if "beleg_id" in _j197:
                conn.execute(text(
                    "INSERT INTO journal_anhaenge (journal_id, beleg_id) "
                    "SELECT j.id, j.beleg_id FROM journal j "
                    "WHERE j.beleg_id IS NOT NULL "
                    "AND NOT EXISTS (SELECT 1 FROM journal_anhaenge a WHERE a.journal_id = j.id AND a.beleg_id = j.beleg_id) "
                    "ORDER BY j.id"
                ))
            conn.execute(text("PRAGMA user_version = 197"))
            conn.commit()
            print("[Migration] Schema auf Version 197 (Issue #568: journal_anhaenge)")

    if version < 198:
        with engine.connect() as conn:
            # Issue #592: Rechnungspostfach regelmäßig im Hintergrund abrufen, solange die App läuft
            # (0 = aus, sonst 15/30/60 Minuten) - neue Rechnungen zeigt das Dashboard an
            _u198 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if _u198 and "imap_intervall_minuten" not in _u198:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN imap_intervall_minuten INTEGER NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 198"))
            conn.commit()
            print("[Migration] Schema auf Version 198 (Issue #592: imap_intervall_minuten)")

    if version < 199:
        with engine.connect() as conn:
            # Issue #594: Leistungsdatum je Position (Sammelrechnung) und Schalter für die Spalte
            # „Datum“. Die Spalten „Pos.“ und „Datum“ hängen jetzt in beiden Vorlagen an den
            # Schaltern - „Sandra grün“ (Vorlage 1) hatte beide bisher immer. Wer sie nutzt,
            # bekommt beide Schalter eingeschaltet, damit sich das Bild nicht ungefragt ändert.
            _p199 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungspositionen)")).fetchall()}
            if _p199 and "leistungsdatum" not in _p199:
                conn.execute(text("ALTER TABLE rechnungspositionen ADD COLUMN leistungsdatum DATE"))
            _u199 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if _u199 and "pdf_positionsdatum" not in _u199:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN pdf_positionsdatum BOOLEAN NOT NULL DEFAULT 0"))
                conn.execute(text(
                    "UPDATE unternehmen SET pdf_positionsnummern = 1, pdf_positionsdatum = 1 WHERE pdf_vorlage = 1"
                ))
            conn.execute(text("PRAGMA user_version = 199"))
            conn.commit()
            print("[Migration] Schema auf Version 199 (Issue #594: Leistungsdatum je Position)")

    if version < 200:
        with engine.connect() as conn:
            # Issue #596: Tabelle dokument_verlauf legt normalerweise create_all() an – hier zusätzlich
            # (checkfirst), damit der Block auch auf Teil-Schemata läuft. Für den Altbestand wird kein
            # Verlauf erfunden – nur je ausgegebenem Dokument ein Eintrag „ausgegeben“ zum bekannten
            # Zeitpunkt der ersten Ausgabe (Weg unbekannt) und je versendeter Mahnung einer je
            # gemahnter Rechnung.
            from database.models import DokumentVerlauf
            DokumentVerlauf.__table__.create(conn, checkfirst=True)
            _tab200 = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
            _r200 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if {"ausgegeben_am", "ist_entwurf", "kunde_id", "lieferant_id"} <= _r200:
                conn.execute(text("""
                    INSERT INTO dokument_verlauf (zeitpunkt, rechnung_id, kunde_id, lieferant_id, art, kanal, kopie)
                    SELECT r.ausgegeben_am, r.id, r.kunde_id, r.lieferant_id, 'ausgegeben', 'unbekannt', 0
                    FROM rechnungen r
                    WHERE r.ausgegeben_am IS NOT NULL AND r.ist_entwurf = 0
                      AND NOT EXISTS (SELECT 1 FROM dokument_verlauf v WHERE v.rechnung_id = r.id)
                """))
            if {"mahnungen", "mahnungen_rechnungen"} <= _tab200:
                conn.execute(text("""
                    INSERT INTO dokument_verlauf (zeitpunkt, rechnung_id, mahnung_id, kunde_id, art, kanal, kopie)
                    SELECT m.versendet_am, mr.rechnung_id, m.id, m.kunde_id, 'mahnung_gesendet', 'unbekannt', 0
                    FROM mahnungen m JOIN mahnungen_rechnungen mr ON mr.mahnung_id = m.id
                    WHERE m.status IN ('versendet', 'storniert') AND m.versendet_am IS NOT NULL
                      AND NOT EXISTS (SELECT 1 FROM dokument_verlauf v WHERE v.mahnung_id = m.id)
                """))
            conn.execute(text("PRAGMA user_version = 200"))
            conn.commit()
            print("[Migration] Schema auf Version 200 (Issue #596: Dokumentverlauf)")

    if version < 201:
        with engine.connect() as conn:
            # Issue #596: Kopie gesendeter Mails per IMAP im Ordner „Gesendet“ (Opt-in)
            _u201 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for name, typ in [
                ("gesendet_imap_aktiv", "BOOLEAN NOT NULL DEFAULT 0"),
                ("gesendet_imap_host", "VARCHAR(200)"),
                ("gesendet_imap_port", "INTEGER NOT NULL DEFAULT 993"),
            ]:
                if _u201 and name not in _u201:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 201"))
            conn.commit()
            print("[Migration] Schema auf Version 201 (Issue #596: Ablage im Ordner Gesendet)")

    if version < 202:
        with engine.connect() as conn:
            # Issue #597: Abschlagsrechnung aus Angebot/Auftrag – Verknüpfung auf der Abschlagsrechnung
            _r202 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if _r202 and "abschlag_zu_dokument_id" not in _r202:
                conn.execute(text(
                    "ALTER TABLE rechnungen ADD COLUMN abschlag_zu_dokument_id INTEGER REFERENCES rechnungen(id)"
                ))
            conn.execute(text("PRAGMA user_version = 202"))
            conn.commit()
            print("[Migration] Schema auf Version 202 (Issue #597: Abschlag aus Angebot/Auftrag)")

    if version < 203:
        with engine.connect() as conn:
            # Issue #604: Kontoinhaber je Konto (Empfänger im QR-Code/E-Rechnung), leer = wie bisher
            _k203 = {r[1] for r in conn.execute(text("PRAGMA table_info(konten)")).fetchall()}
            if _k203 and "kontoinhaber" not in _k203:
                conn.execute(text("ALTER TABLE konten ADD COLUMN kontoinhaber VARCHAR(70)"))
            conn.execute(text("PRAGMA user_version = 203"))
            conn.commit()
            print("[Migration] Schema auf Version 203 (Issue #604: Kontoinhaber je Konto)")

    if version < 204:
        with engine.connect() as conn:
            # Issue #606: Formular verlor beim Bearbeiten die Abschlags-Verknüpfung der Abzugszeilen
            anzahl = _repariere_abschlag_verknuepfung_606(conn)
            conn.execute(text("PRAGMA user_version = 204"))
            conn.commit()
            print(f"[Migration] Schema auf Version 204 (Issue #606: {anzahl} Abschlagsverrechnung(en) wiederhergestellt)")

    if version < 205:
        with engine.connect() as conn:
            # Issue #607: Anlagegut merkt sich die Buchung, aus der es eingetragen wurde
            _a205 = {r[1] for r in conn.execute(text("PRAGMA table_info(anlageverzeichnis)")).fetchall()}
            if _a205 and "journal_id" not in _a205:
                conn.execute(text("ALTER TABLE anlageverzeichnis ADD COLUMN journal_id INTEGER REFERENCES journal(id) ON DELETE SET NULL"))
            conn.execute(text("PRAGMA user_version = 205"))
            conn.commit()
            print("[Migration] Schema auf Version 205 (Issue #607: Anlagegut ↔ Buchung)")

    if version < 206:
        with engine.connect() as conn:
            # Nebenfund Issue #502: Guthaben über ein Verrechnungskonto. Tabelle
            # forderung_buchungen kommt per create_all; Kategorie über _migrate_kategorien().
            # Kein Backfill: offene Guthaben von vorher laufen auf dem alten Weg (ohne Buchung).
            conn.execute(text("PRAGMA user_version = 206"))
            conn.commit()
            print("[Migration] Schema auf Version 206 (Verrechnungskonto für Guthaben)")

    if version < 207:
        with engine.connect() as conn:
            # Issue #503: Reverse Charge mit privatem Anteil
            _r207 = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if _r207 and "privatanteil_prozent" not in _r207:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN privatanteil_prozent NUMERIC(5,2)"))
            _j207 = {r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()}
            if _j207 and "privatanteil_zu_id" not in _j207:
                conn.execute(text("ALTER TABLE journal ADD COLUMN privatanteil_zu_id INTEGER"))
            conn.execute(text("PRAGMA user_version = 207"))
            conn.commit()
            print("[Migration] Schema auf Version 207 (Issue #503: §13b mit privatem Anteil)")

    if version < 208:
        with engine.connect() as conn:
            n208 = _repariere_verrechnung_ku_613(conn)
            if n208:
                print(f"[Migration] {n208} Verrechnungsbuchung(en): Vorsteuerabzug bei Kleinunternehmer zurückgenommen (Issue #613)")
            conn.execute(text("PRAGMA user_version = 208"))
            conn.commit()
            print("[Migration] Schema auf Version 208 (Issue #613: Verrechnung ohne Vorsteuer bei §19)")

    if version < 209:
        with engine.connect() as conn:
            n209 = _repariere_artikelnummern_626(conn)
            if n209:
                print(f"[Migration] {n209} Artikelnummer(n) mit Datums-Platzhaltern korrigiert (Issue #626)")
            conn.execute(text("PRAGMA user_version = 209"))
            conn.commit()
            print("[Migration] Schema auf Version 209 (Issue #626: Datums-Platzhalter in Artikelnummern)")

    if version < 210:
        with engine.connect() as conn:
            _benenne_fahrtkosten_pkw_627(conn)
            conn.execute(text("PRAGMA user_version = 210"))
            conn.commit()
            print("[Migration] Schema auf Version 210 (Issue #627: Fahrtkosten Privat-PKW ohne 0,10 €/km im Namen)")

    if version < 211:
        with engine.connect() as conn:
            # Issue #630: Webseite in den Kunden- und Lieferantenstammdaten
            for tabelle in ("kunden", "lieferanten"):
                _spalten = {r[1] for r in conn.execute(text(f"PRAGMA table_info({tabelle})")).fetchall()}
                if _spalten and "webseite" not in _spalten:
                    conn.execute(text(f"ALTER TABLE {tabelle} ADD COLUMN webseite VARCHAR(200)"))
            conn.execute(text("PRAGMA user_version = 211"))
            conn.commit()
            print("[Migration] Schema auf Version 211 (Issue #630: Webseite bei Kunden und Lieferanten)")

    if version < 212:
        with engine.connect() as conn:
            anzahl = _repariere_vorlagen_positionen_634(conn)
            conn.execute(text("PRAGMA user_version = 212"))
            conn.commit()
            print(f"[Migration] Schema auf Version 212 (Issue #634: Positionssummen aus Vorlagen, {anzahl} Rechnungen)")

    if version < 213:
        with engine.connect() as conn:
            # Issue #635: Hinweis auf weitere angemahnte, offene Rechnungen im Mahnungs-PDF
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(mahnungen)")).fetchall()}
            if _spalten and "weitere_offene" not in _spalten:
                conn.execute(text("ALTER TABLE mahnungen ADD COLUMN weitere_offene TEXT"))
            conn.execute(text("PRAGMA user_version = 213"))
            conn.commit()
            print("[Migration] Schema auf Version 213 (Issue #635: weitere offene Rechnungen in der Mahnung)")

    if version < 214:
        with engine.connect() as conn:
            # Issue #633: eigenes Zahlungsziel je Kunde (NULL = Unternehmens-Standard)
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden)")).fetchall()}
            if _spalten and "zahlungsziel_tage" not in _spalten:
                conn.execute(text("ALTER TABLE kunden ADD COLUMN zahlungsziel_tage INTEGER"))
            conn.execute(text("PRAGMA user_version = 214"))
            conn.commit()
            print("[Migration] Schema auf Version 214 (Issue #633: Zahlungsziel je Kunde)")

    if version < 215:
        with engine.connect() as conn:
            # Issue #617: der private Anteil bei §13b (#503, Migration 207) wird zur allgemeinen
            # Aufteilung mit Zielkategorie (NULL = Privatentnahme, also wie bisher); dazu eine
            # Voreinstellung je Kategorie
            _r = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if _r:
                if "privatanteil_prozent" in _r and "aufteilung_prozent" not in _r:
                    conn.execute(text("ALTER TABLE rechnungen RENAME COLUMN privatanteil_prozent TO aufteilung_prozent"))
                elif "aufteilung_prozent" not in _r:
                    conn.execute(text("ALTER TABLE rechnungen ADD COLUMN aufteilung_prozent NUMERIC(5,2)"))
                if "aufteilung_kategorie_id" not in _r:
                    conn.execute(text("ALTER TABLE rechnungen ADD COLUMN aufteilung_kategorie_id INTEGER"))
            _k = {r[1] for r in conn.execute(text("PRAGMA table_info(kategorien)")).fetchall()}
            for name, typ in [("aufteilung_prozent", "NUMERIC(5,2)"), ("aufteilung_kategorie_id", "INTEGER")]:
                if _k and name not in _k:
                    conn.execute(text(f"ALTER TABLE kategorien ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 215"))
            conn.commit()
            print("[Migration] Schema auf Version 215 (Issue #617: Aufteilung auf eine zweite Kategorie)")

    if version < 216:
        with engine.connect() as conn:
            # Issue #617: ab Werk 30 % von „Bewirtungskosten“ auf „Bewirtungskosten (nicht abzugsfähig)“
            # (§ 4 Abs. 5 Nr. 2 EStG) - nur Voreinstellung für neue Belege, nur wo noch keine steht
            from database.seed import (
                BEWIRTUNG_NAME, BEWIRTUNG_NICHT_ABZIEHBAR_NAME, BEWIRTUNG_NICHT_ABZIEHBAR_PROZENT,
            )
            _k = {r[1] for r in conn.execute(text("PRAGMA table_info(kategorien)")).fetchall()}
            if "aufteilung_prozent" in _k:
                conn.execute(text("""
                    UPDATE kategorien
                    SET aufteilung_prozent = :p,
                        aufteilung_kategorie_id = (SELECT id FROM kategorien WHERE name = :ziel AND kontenart = 'Aufwand')
                    WHERE name = :quelle AND kontenart = 'Aufwand' AND aufteilung_prozent IS NULL
                      AND EXISTS (SELECT 1 FROM kategorien WHERE name = :ziel AND kontenart = 'Aufwand')
                """), {"p": BEWIRTUNG_NICHT_ABZIEHBAR_PROZENT, "ziel": BEWIRTUNG_NICHT_ABZIEHBAR_NAME,
                       "quelle": BEWIRTUNG_NAME})
            conn.execute(text("PRAGMA user_version = 216"))
            conn.commit()
            print("[Migration] Schema auf Version 216 (Issue #617: Bewirtung 30 % nicht abzugsfähig voreingestellt)")

    if version < 217:
        with engine.connect() as conn:
            # Issue #629-Nebenfund: Mobilnummer neben Telefon bei Kunden und Lieferanten
            for tabelle in ("kunden", "lieferanten"):
                _spalten = {r[1] for r in conn.execute(text(f"PRAGMA table_info({tabelle})")).fetchall()}
                if _spalten and "mobil" not in _spalten:
                    conn.execute(text(f"ALTER TABLE {tabelle} ADD COLUMN mobil VARCHAR(50)"))
            conn.execute(text("PRAGMA user_version = 217"))
            conn.commit()
            print("[Migration] Schema auf Version 217 (Mobilnummer bei Kunden und Lieferanten)")

    if version < 218:
        with engine.connect() as conn:
            # PR #638 (macer-projects): freie Notiz an Bank-Transaktionen. Im PR als 208 bzw. 215
            # nummeriert, beim Merge auf 218 verschoben.
            _b218 = {r[1] for r in conn.execute(text("PRAGMA table_info(bank_transaktionen)")).fetchall()}
            if _b218 and "notiz" not in _b218:
                conn.execute(text("ALTER TABLE bank_transaktionen ADD COLUMN notiz TEXT"))
            conn.execute(text("PRAGMA user_version = 218"))
            conn.commit()
            print("[Migration] Schema auf Version 218 (PR #638: Notiz an Bank-Transaktionen)")

    if version < 219:
        with engine.connect() as conn:
            # Issue #647: helloCash-Kasse anbinden (Opt-in, Token im Schlüsselbund, Zuordnung
            # helloCash-Zahlungsart → Konto). Kontoart „kasse“ braucht keine Schemaänderung.
            _u219 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for name, typ in [("hellocash_aktiv", "BOOLEAN NOT NULL DEFAULT 0"),
                              ("hellocash_token", "TEXT"), ("hellocash_zuordnung", "TEXT")]:
                if _u219 and name not in _u219:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 219"))
            conn.commit()
            print("[Migration] Schema auf Version 219 (Issue #647: helloCash-Anbindung)")

    if version < 220:
        with engine.connect() as conn:
            # PR #640 (macer-projects, im PR als 219, beim Merge auf 220 verschoben): Adressvorschläge (OpenPLZ) als Einstellung statt Häkchen je Kundenformular
            _u220 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if _u220 and "adressvorschlaege_aktiv" not in _u220:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN adressvorschlaege_aktiv BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 220"))
            conn.commit()
            print("[Migration] Schema auf Version 220 (PR #640: Adressvorschläge als Einstellung)")

    if version < 221:
        with engine.connect() as conn:
            # Reverse Charge im Inland (§ 13b Abs. 2 Nr. 4/8 u. a., Abs. 5 UStG): Opt-in am Unternehmen,
            # Kennzeichen + Gültigkeit der Bescheinigung USt 1 TG am Kunden, Kennzeichen an der Rechnung
            for tabelle, spalten in [
                ("unternehmen", [("rc_inland_aktiv", "BOOLEAN NOT NULL DEFAULT 0")]),
                ("kunden", [("rc_inland", "BOOLEAN NOT NULL DEFAULT 0"), ("rc_inland_gueltig_bis", "DATE")]),
                ("rechnungen", [("ist_rc_inland", "BOOLEAN NOT NULL DEFAULT 0")]),
            ]:
                vorhanden = {r[1] for r in conn.execute(text(f"PRAGMA table_info({tabelle})")).fetchall()}
                for name, typ in spalten:
                    if vorhanden and name not in vorhanden:
                        conn.execute(text(f"ALTER TABLE {tabelle} ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 221"))
            conn.commit()
            print("[Migration] Schema auf Version 221 (Reverse Charge im Inland, § 13b UStG)")

    if version < 222:
        with engine.connect() as conn:
            # Branchenvorlagen Stufe 1: Branche am Unternehmen, Formularfelder (Tabelle formularfelder
            # per create_all) mit Werten je Kunde/Artikel, eingefrorene Werte je Rechnungsposition
            for tabelle, spalten in [
                ("unternehmen", [("branche", "VARCHAR(40)")]),
                ("kunden", [("zusatzfelder", "JSON")]),
                ("artikel", [("zusatzfelder", "JSON")]),
                ("rechnungspositionen", [("zusatzfelder", "JSON")]),
            ]:
                vorhanden = {r[1] for r in conn.execute(text(f"PRAGMA table_info({tabelle})")).fetchall()}
                for name, typ in spalten:
                    if vorhanden and name not in vorhanden:
                        conn.execute(text(f"ALTER TABLE {tabelle} ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 222"))
            conn.commit()
            print("[Migration] Schema auf Version 222 (Branchenvorlagen und Formularfelder)")
    if version < 223:
        with engine.connect() as conn:
            _migration_223(conn)
            conn.execute(text("PRAGMA user_version = 223"))
            conn.commit()
            print("[Migration] Schema auf Version 223 (Artikel-Verlauf: Kommentar und rechnung_id an Lagerbewegungen)")

    if version < 224:
        with engine.connect() as conn:
            # Issue #667 (Markus3089): Falz- und Lochmarken nach DIN 5008 am linken Rand, Opt-in
            _u224 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if _u224 and "pdf_falzmarken" not in _u224:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN pdf_falzmarken BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 224"))
            conn.commit()
            print("[Migration] Schema auf Version 224 (Falz- und Lochmarken auf Dokumenten)")

    if version < 225:
        with engine.connect() as conn:
            # Kennzeichen für Pauschalen ohne Beleg (Grundlage der Pauschalen-Übersicht, PR #643):
            # Auswertungen finden die Kategorien darüber statt über den Namen. Einmaliger Backfill
            # über die (auch früheren) Standardnamen, nur wo noch nichts gesetzt ist.
            _k225 = {r[1] for r in conn.execute(text("PRAGMA table_info(kategorien)")).fetchall()}
            if _k225 and "pauschale" not in _k225:
                conn.execute(text("ALTER TABLE kategorien ADD COLUMN pauschale VARCHAR(20)"))
            if _k225:
                for name, kennzeichen in PAUSCHALEN_NAMEN.items():
                    conn.execute(text(
                        "UPDATE kategorien SET pauschale = :p WHERE name = :n AND pauschale IS NULL"
                    ), {"p": kennzeichen, "n": name})
            conn.execute(text("PRAGMA user_version = 225"))
            conn.commit()
            print("[Migration] Schema auf Version 225 (kategorien.pauschale)")

    if version < 226:
        with engine.connect() as conn:
            # Issue #670: Kontostände der Zahlungskonten (Opt-in). Anfangsbestand zu Beginn des
            # Stichtags je Konto; Buchungen ohne konto_id ordnet erst die Auswertung zu
            # (utils/kontostaende.py), versiegelte Zeilen bleiben unverändert.
            _k226 = {r[1] for r in conn.execute(text("PRAGMA table_info(konten)")).fetchall()}
            for name, typ in [("anfangsbestand", "NUMERIC(12,2)"), ("anfangsbestand_datum", "DATE")]:
                if _k226 and name not in _k226:
                    conn.execute(text(f"ALTER TABLE konten ADD COLUMN {name} {typ}"))
            _u226 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if _u226 and "kontostaende_aktiv" not in _u226:
                conn.execute(text(
                    "ALTER TABLE unternehmen ADD COLUMN kontostaende_aktiv BOOLEAN NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 226"))
            conn.commit()
            print("[Migration] Schema auf Version 226 (Kontostände, Issue #670)")

    if version < 227:
        with engine.connect() as conn:
            # Issue #609: eigene Standardtexte und Mailvorlage für Abschlagsrechnungen. Leer = wie
            # bisher die der Rechnung (Rückfall, anders als bei Angebot/Auftrag/Proforma in #368)
            _u227 = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for name, typ in [("einleitungstext_abschlag", "TEXT"), ("schlusstext_abschlag", "TEXT"),
                              ("mail_betreff_abschlag", "VARCHAR(500)"), ("mail_text_abschlag", "TEXT")]:
                if _u227 and name not in _u227:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 227"))
            conn.commit()
            print("[Migration] Schema auf Version 227 (Texte Abschlagsrechnung, Issue #609)")

    if version < 228:
        with engine.connect() as conn:
            # Issue #647: Verknüpfung helloCash-Datensatz ↔ Artikel/Kunde (Stammdaten-Übernahme).
            # Die Tabelle legt create_all() an, hier nur zur Sicherheit, falls sie fehlt.
            conn.execute(text("""CREATE TABLE IF NOT EXISTS hellocash_verknuepfungen (
                id INTEGER PRIMARY KEY, bereich VARCHAR(20) NOT NULL, hellocash_id VARCHAR(40) NOT NULL,
                ziel_id INTEGER NOT NULL, erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT uq_hellocash_verknuepfung UNIQUE (bereich, hellocash_id))"""))
            conn.execute(text("PRAGMA user_version = 228"))
            conn.commit()
            print("[Migration] Schema auf Version 228 (helloCash-Verknüpfungen, Issue #647)")

    if version < 229:
        with engine.connect() as conn:
            # Issue #647: sichtbare helloCash-Nummer (Kunde: user_number) an der Verknüpfung. Die
            # Kundennummer vergibt weiter RechnungsFee, helloCash kann keine fremden Nummern setzen.
            _v229 = {r[1] for r in conn.execute(text("PRAGMA table_info(hellocash_verknuepfungen)")).fetchall()}
            if _v229 and "hellocash_nummer" not in _v229:
                conn.execute(text("ALTER TABLE hellocash_verknuepfungen ADD COLUMN hellocash_nummer VARCHAR(40)"))
            conn.execute(text("PRAGMA user_version = 229"))
            conn.commit()
            print("[Migration] Schema auf Version 229 (helloCash-Nummer, Issue #647)")

    if version < 230:
        with engine.connect() as conn:
            # Issue #686: Sammelzahlung im Bank-Abgleich – eine Transaktion bezahlt mehrere Rechnungen.
            # Die Tabelle legt create_all() an, hier nur zur Sicherheit.
            conn.execute(text("""CREATE TABLE IF NOT EXISTS bank_transaktion_rechnungen (
                id INTEGER PRIMARY KEY,
                transaktion_id INTEGER NOT NULL REFERENCES bank_transaktionen(id) ON DELETE CASCADE,
                rechnung_id INTEGER NOT NULL REFERENCES rechnungen(id) ON DELETE CASCADE,
                journal_id INTEGER REFERENCES journal(id) ON DELETE SET NULL,
                betrag NUMERIC(12,2) NOT NULL, skonto BOOLEAN NOT NULL DEFAULT 0,
                erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP)"""))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_bank_transaktion_rechnungen_transaktion_id "
                              "ON bank_transaktion_rechnungen (transaktion_id)"))
            conn.execute(text("PRAGMA user_version = 230"))
            conn.commit()
            print("[Migration] Schema auf Version 230 (Sammelzahlung im Bank-Abgleich, Issue #686)")

    if version < 231:
        with engine.connect() as conn:
            # Issue #678: Erlös-Kategorie am Artikel, belegt die Rechnungsposition vor
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(artikel)")).fetchall()}
            if _spalten and "erloes_kategorie_id" not in _spalten:
                conn.execute(text(
                    "ALTER TABLE artikel ADD COLUMN erloes_kategorie_id INTEGER REFERENCES kategorien(id)"))
            conn.execute(text("PRAGMA user_version = 231"))
            conn.commit()
            print("[Migration] Schema auf Version 231 (Erlös-Kategorie am Artikel, Issue #678)")

    if version < 232:
        with engine.connect() as conn:
            # Issue #682: Schalter für das KOPIE-Wasserzeichen bei erneuter Ausgabe, Standard an
            # (bisheriges Verhalten)
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if _spalten and "kopien_kennzeichnen" not in _spalten:
                conn.execute(text(
                    "ALTER TABLE unternehmen ADD COLUMN kopien_kennzeichnen BOOLEAN NOT NULL DEFAULT 1"))
            conn.execute(text("PRAGMA user_version = 232"))
            conn.commit()
            print("[Migration] Schema auf Version 232 (KOPIE-Wasserzeichen abschaltbar, Issue #682)")

    if version < 233:
        with engine.connect() as conn:
            # Issue #701: Erinnerung an Angebote vor Ablauf – eigene Mailvorlage und Vorlauf in Tagen
            # für das Dashboard-Widget „Angebote laufen ab“
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for name, typ in [
                ("mail_betreff_angebot_erinnerung", "VARCHAR(500)"),
                ("mail_text_angebot_erinnerung", "TEXT"),
                ("angebot_erinnerung_tage", "INTEGER NOT NULL DEFAULT 7"),
            ]:
                if _spalten and name not in _spalten:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 233"))
            conn.commit()
            print("[Migration] Schema auf Version 233 (Erinnerung an Angebote, Issue #701)")

    if version < 234:
        with engine.connect() as conn:
            # Issue #710: Eingabemodus (netto/brutto) an der Vorlage für wiederkehrende Rechnungen,
            # wie bei Rechnungen (#332). Bestehende Vorlagen speichern Nettopreise → 'netto'.
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungsvorlagen)")).fetchall()}
            if _spalten and "eingabemodus" not in _spalten:
                conn.execute(text(
                    "ALTER TABLE rechnungsvorlagen ADD COLUMN eingabemodus VARCHAR(10) NOT NULL DEFAULT 'netto'"
                ))
            conn.execute(text("PRAGMA user_version = 234"))
            conn.commit()
            print("[Migration] Schema auf Version 234 (Eingabemodus wiederkehrender Rechnungen, Issue #710)")

    if version < 235:
        with engine.connect() as conn:
            # Issue #713: Positionsrabatt in € (auf die ganze Position, Eingaberichtung des Dokuments)
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungspositionen)")).fetchall()}
            if _spalten and "rabatt_betrag" not in _spalten:
                conn.execute(text("ALTER TABLE rechnungspositionen ADD COLUMN rabatt_betrag NUMERIC(12,2)"))
            conn.execute(text("PRAGMA user_version = 235"))
            conn.commit()
            print("[Migration] Schema auf Version 235 (Positionsrabatt in Euro, Issue #713)")

    if version < 236:
        with engine.connect() as conn:
            # Issue #647: neue Kunden aus helloCash im Hintergrund abholen (0 = aus, 15/30/60 Minuten)
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if _spalten and "hellocash_kunden_intervall" not in _spalten:
                conn.execute(text(
                    "ALTER TABLE unternehmen ADD COLUMN hellocash_kunden_intervall INTEGER NOT NULL DEFAULT 0"))
            conn.execute(text("PRAGMA user_version = 236"))
            conn.commit()
            print("[Migration] Schema auf Version 236 (helloCash-Kunden im Hintergrund, Issue #647)")

    if version < 237:
        with engine.connect() as conn:
            # Issue #647: zuletzt abgeglichener Stand je Kundenverknüpfung (JSON) – helloCash meldet
            # keine Änderungszeit, Änderungen erkennt RechnungsFee am Vergleich mit diesem Stand
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS hellocash_verknuepfungen (id INTEGER PRIMARY KEY, "
                "bereich VARCHAR(20) NOT NULL, hellocash_id VARCHAR(40) NOT NULL, ziel_id INTEGER NOT NULL, "
                "hellocash_nummer VARCHAR(40), erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP, "
                "CONSTRAINT uq_hellocash_verknuepfung UNIQUE (bereich, hellocash_id))"))
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(hellocash_verknuepfungen)")).fetchall()}
            if _spalten and "abgleich_stand" not in _spalten:
                conn.execute(text("ALTER TABLE hellocash_verknuepfungen ADD COLUMN abgleich_stand TEXT"))
            conn.execute(text("PRAGMA user_version = 237"))
            conn.commit()
            print("[Migration] Schema auf Version 237 (helloCash-Kundendaten abgleichen, Issue #647)")
    if version < 238:
        with engine.connect() as conn:
            # Issue #647 Stufe 2: Artikel/Dienstleistungen/Warengruppen und Bestand mit helloCash
            # abgleichen (Opt-in) + Tag, bis zu dem die Bons verarbeitet sind
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for name, typ in [("hellocash_artikel_abgleich", "BOOLEAN NOT NULL DEFAULT 0"),
                              ("hellocash_bon_stand", "DATE")]:
                if _spalten and name not in _spalten:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 238"))
            conn.commit()
            print("[Migration] Schema auf Version 238 (helloCash-Artikelabgleich, Issue #647)")
    if version < 239:
        with engine.connect() as conn:
            # Issue #647: eigenes EAN-Feld am Artikel (bisher stand die EAN im Artikelcode)
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(artikel)")).fetchall()}
            if _spalten and "ean" not in _spalten:
                conn.execute(text("ALTER TABLE artikel ADD COLUMN ean VARCHAR(40)"))
            conn.execute(text("PRAGMA user_version = 239"))
            conn.commit()
            print("[Migration] Schema auf Version 239 (EAN am Artikel, Issue #647)")
    if version < 240:
        with engine.connect() as conn:
            # Issue #647-Nebenfund: Artikelpreise passend zum Kleinunternehmer-Status neu ableiten
            # (Statuswechsel rechnete nicht nach, CSV-Import rundete Netto auf den Cent)
            from api.artikel import preise_angleichen
            _art = {r[1] for r in conn.execute(text("PRAGMA table_info(artikel)")).fetchall()}
            _unt = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            n240 = 0
            if {"vk_netto", "vk_brutto", "vk_eingabe", "differenzbesteuerung"} <= _art and "ist_kleinunternehmer" in _unt:
                _ku = conn.execute(text("SELECT ist_kleinunternehmer FROM unternehmen LIMIT 1")).scalar()
                n240 = preise_angleichen(conn, bool(_ku))
            conn.execute(text("PRAGMA user_version = 240"))
            conn.commit()
            print(f"[Migration] Schema auf Version 240 (Artikelpreise angeglichen: {n240}, Issue #647)")
    if version < 241:
        with engine.connect() as conn:
            # Issue #647 Stufe 2: Z-Bons aus helloCash automatisch als Tagesumsatz buchen
            # (ab Datum, NULL = aus) + Zeitpunkt des Abrufs (start | 15 | 30 | 60 | uhrzeit)
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for name, typ in [("hellocash_zbon_ab", "DATE"),
                              ("hellocash_zbon_abruf", "VARCHAR(10) NOT NULL DEFAULT 'start'"),
                              ("hellocash_zbon_uhrzeit", "VARCHAR(5) NOT NULL DEFAULT '23:30'")]:
                if _spalten and name not in _spalten:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 241"))
            conn.commit()
            print("[Migration] Schema auf Version 241 (helloCash-Z-Bons buchen, Issue #647)")
    if version < 242:
        with engine.connect() as conn:
            # Issue #647 Stufe 2: Abrechnungen von Mollie (Settlements) abrufen und buchen –
            # Gebühren als Ausgabe, Auszahlung als Geldtransit vom Konto des Zahlungsdienstleisters
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for name, typ in [("mollie_aktiv", "BOOLEAN NOT NULL DEFAULT 0"), ("mollie_token", "TEXT"),
                              ("mollie_konto_id", "INTEGER"), ("mollie_ab", "DATE")]:
                if _spalten and name not in _spalten:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {name} {typ}"))
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS zahlungsdienstleister_abrechnungen ("
                "id INTEGER PRIMARY KEY, anbieter VARCHAR(20) NOT NULL, abrechnung_id VARCHAR(60) NOT NULL, "
                "referenz VARCHAR(60), datum DATE NOT NULL, betrag NUMERIC(12,2) NOT NULL, "
                "gebuehren NUMERIC(12,2) NOT NULL, journal_ids TEXT, hinweise TEXT, "
                "erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP, "
                "CONSTRAINT uq_zdl_abrechnung UNIQUE (anbieter, abrechnung_id))"))
            conn.execute(text("PRAGMA user_version = 242"))
            conn.commit()
            print("[Migration] Schema auf Version 242 (Mollie-Abrechnungen buchen, Issue #647)")
    if version < 243:
        with engine.connect() as conn:
            # Issue #647 Stufe 2: SumUp-Auszahlungen (Gebühren + Auszahlung als Geldtransit)
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            for name, typ in [("sumup_aktiv", "BOOLEAN NOT NULL DEFAULT 0"), ("sumup_token", "TEXT"),
                              ("sumup_konto_id", "INTEGER"), ("sumup_ab", "DATE"), ("sumup_haendler", "VARCHAR(20)")]:
                if _spalten and name not in _spalten:
                    conn.execute(text(f"ALTER TABLE unternehmen ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 243"))
            conn.commit()
            print("[Migration] Schema auf Version 243 (SumUp-Auszahlungen, Issue #647)")
    if version < 244:
        with engine.connect() as conn:
            # Issue #647: Gutscheinverkauf aus dem Z-Bon (0 %, Gutscheinfunktion der Kasse) als
            # Einzweckgutschein mit festem Satz buchen (NULL = nicht buchen, nur Hinweis)
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
            if _spalten and "hellocash_gutschein_satz" not in _spalten:
                conn.execute(text("ALTER TABLE unternehmen ADD COLUMN hellocash_gutschein_satz INTEGER"))
            conn.execute(text("PRAGMA user_version = 244"))
            conn.commit()
            print("[Migration] Schema auf Version 244 (Gutscheinverkauf aus dem Z-Bon, Issue #647)")
    if version < 245:
        with engine.connect() as conn:
            # Issue #720: zweite Namenszeile im Adressfeld, weitere Mailadressen (CC beim Versand)
            _spalten = {r[1] for r in conn.execute(text("PRAGMA table_info(kunden)")).fetchall()}
            for name, typ in [("adresszusatz", "VARCHAR(200)"), ("email_cc", "VARCHAR(500)")]:
                if _spalten and name not in _spalten:
                    conn.execute(text(f"ALTER TABLE kunden ADD COLUMN {name} {typ}"))
            conn.execute(text("PRAGMA user_version = 245"))
            conn.commit()
            print("[Migration] Schema auf Version 245 (Adresszusatz und CC-Adressen beim Kunden, Issue #720)")

    if version < 246:
        with engine.connect() as conn:
            # Issue #724: Hinweise der Buchungsprüfung als geprüft markieren
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS buchungspruefung_geprueft (
                    id INTEGER PRIMARY KEY,
                    quelle VARCHAR(20) NOT NULL,
                    quelle_id INTEGER NOT NULL,
                    regel VARCHAR(30) NOT NULL,
                    erstellt_am DATETIME DEFAULT CURRENT_TIMESTAMP,
                    CONSTRAINT uq_buchungspruefung_geprueft UNIQUE (quelle, quelle_id, regel)
                )
            """))
            conn.execute(text("PRAGMA user_version = 246"))
            conn.commit()
            print("[Migration] Schema auf Version 246 (geprüfte Hinweise der Buchungsprüfung, Issue #724)")

    if version < 247:
        with engine.connect() as conn:
            # Issue #701: Frist, für die der Ablauf eines Angebots schon verarbeitet ist
            _rn = {r[1] for r in conn.execute(text("PRAGMA table_info(rechnungen)")).fetchall()}
            if _rn and "angebot_ablauf_geprueft" not in _rn:
                conn.execute(text("ALTER TABLE rechnungen ADD COLUMN angebot_ablauf_geprueft DATE"))
            conn.execute(text("PRAGMA user_version = 247"))
            conn.commit()
            print("[Migration] Schema auf Version 247 (Angebote automatisch abgelaufen, Issue #701)")


def _repariere_vorlagen_positionen_634(conn) -> int:
    """Issue #634: Der Generator für wiederkehrende Rechnungen speicherte ust_betrag/brutto der
    Positionen als Stückpreis statt als Positionssumme (#332). Rechnungssummen stimmten, die
    E-Rechnung (und alles, was Positionssummen liest) rechnete aber mit dem Stückpreis.

    Erkennung je Rechnung mit vorlage_id: Summe der Positions-Brutto passt nicht zum Rechnungsbetrag,
    Summe Brutto × Menge dagegen schon (± 1 Cent). Dann ust_betrag und brutto je Position × Menge.
    Die Rechnungssummen bleiben unverändert (genau so hat sie der Generator gebildet), jede geänderte
    Position wird protokolliert. Gibt die Zahl der reparierten Rechnungen zurück."""
    from decimal import Decimal, ROUND_HALF_UP
    from utils.aenderungsprotokoll import protokolliere_aenderung

    def _spalten(tabelle: str) -> set[str]:
        return {r[1] for r in conn.execute(text(f"PRAGMA table_info({tabelle})")).fetchall()}

    if not ({"vorlage_id", "brutto_gesamt"} <= _spalten("rechnungen")
            and {"menge", "ust_betrag", "brutto", "abschlag_rechnung_id"} <= _spalten("rechnungspositionen")):
        return 0  # Schema ohne Vorlagen/Positionssummen - nichts zu reparieren
    Q = Decimal("0.01")
    rechnungen = conn.execute(text(
        "SELECT id, brutto_gesamt FROM rechnungen WHERE vorlage_id IS NOT NULL"
    )).fetchall()
    repariert = 0
    for r_id, brutto_gesamt in rechnungen:
        positionen = conn.execute(text(
            "SELECT id, menge, ust_betrag, brutto FROM rechnungspositionen "
            "WHERE rechnung_id = :rid AND abschlag_rechnung_id IS NULL"
        ), {"rid": r_id}).fetchall()
        if not positionen:
            continue
        gesamt = Decimal(str(brutto_gesamt or 0))
        neu = [
            (p_id, Decimal(str(ust or 0)), Decimal(str(brutto or 0)),
             (Decimal(str(ust or 0)) * Decimal(str(menge or 0))).quantize(Q, ROUND_HALF_UP),
             (Decimal(str(brutto or 0)) * Decimal(str(menge or 0))).quantize(Q, ROUND_HALF_UP))
            for p_id, menge, ust, brutto in positionen
        ]
        summe_alt = sum(n[2] for n in neu)
        summe_neu = sum(n[4] for n in neu)
        if abs(summe_alt - gesamt) <= Q or abs(summe_neu - gesamt) > Q:
            continue
        for p_id, ust_alt, brutto_alt, ust_neu, brutto_neu in neu:
            for feld, alt, wert in (("ust_betrag", ust_alt, ust_neu), ("brutto", brutto_alt, brutto_neu)):
                if alt == wert:
                    continue
                conn.execute(text(f"UPDATE rechnungspositionen SET {feld} = :w WHERE id = :id"),
                             {"w": str(wert), "id": p_id})
                protokolliere_aenderung(
                    conn, tabelle="rechnungspositionen", datensatz_id=p_id, feld=feld,
                    alter_wert=str(alt), neuer_wert=str(wert), migration_version=212,
                    grund="Issue #634: Positionssumme statt Stückpreis (wiederkehrende Rechnung)",
                )
        repariert += 1
    return repariert


def _benenne_fahrtkosten_pkw_627(conn) -> None:
    """Issue #627: Die Kategorie hieß „Fahrtkosten Privat-PKW (0,10 €/km)“, gerechnet wird in der EÜR
    aber mit 0,30 €/km (0,10 €/km gelten nur für die EKS). Benennt um, solange noch ein Standardname
    steht und der neue Name frei ist, und setzt die Beschreibung, wo sie leer ist oder noch der alte
    Standardtext steht. Selbst gewählte Namen/Texte bleiben. Buchungen hängen an der Kategorie-ID."""
    if not {"name", "beschreibung"} <= {
        r[1] for r in conn.execute(text("PRAGMA table_info(kategorien)")).fetchall()
    }:
        return
    if not conn.execute(text("SELECT 1 FROM kategorien WHERE name = :n"), {"n": FAHRTKOSTEN_PKW_NAME}).first():
        for alt in FAHRTKOSTEN_PKW_ALTNAMEN:
            if conn.execute(text("UPDATE kategorien SET name = :neu WHERE name = :alt"),
                            {"neu": FAHRTKOSTEN_PKW_NAME, "alt": alt}).rowcount:
                break
    conn.execute(text("""
        UPDATE kategorien SET beschreibung = :neu
        WHERE name = :name AND (beschreibung IS NULL OR TRIM(beschreibung) = '' OR beschreibung = :alt)
    """), {"neu": FAHRTKOSTEN_PKW_BESCHREIBUNG, "name": FAHRTKOSTEN_PKW_NAME,
           "alt": FAHRTKOSTEN_PKW_ALTBESCHREIBUNG})


_DATUMS_PLATZHALTER_626 = re.compile(r"YYYY|JJJJ|YY|JJ|MM|TT|NN", re.IGNORECASE)


def _repariere_artikelnummern_626(conn) -> int:
    """Issue #626: Die Artikelanlage ersetzte im Nummernkreis-Format nur die #, Datums-Platzhalter
    blieben wörtlich stehen („ART-YYYY-####“ → „ART-YYYY-0004“). Setzt bei Artikeln, deren Nummer
    genau dem aktuellen Format mit unersetzten Platzhaltern entspricht, das Anlagedatum ein
    (wie es die Vergabe hätte tun sollen). Artikel sind nicht GoBD-versiegelt. Kollidiert die
    neue Nummer mit einer vorhandenen, bleibt die alte stehen."""
    from datetime import date as _date
    from utils.belegnummer import belegnr_aus_format

    if not {"artikelnummer", "erstellt_am"} <= {
        r[1] for r in conn.execute(text("PRAGMA table_info(artikel)")).fetchall()
    }:
        return 0
    fmt = conn.execute(text("SELECT format FROM nummernkreise WHERE typ = 'artikel'")).scalar()
    if not fmt or not _DATUMS_PLATZHALTER_626.search(fmt):
        return 0
    # Muster der alten Vergabe: alles wörtlich, nur die #-Gruppen wurden zur Zahl
    teile = re.split(r"#+", fmt)
    if len(teile) < 2:
        return 0
    muster = re.compile(r"(\d+)".join(re.escape(t) for t in teile))
    vorhanden = {r[0] for r in conn.execute(text("SELECT artikelnummer FROM artikel")).fetchall()}
    geaendert = 0
    for aid, nummer, erstellt in conn.execute(
        text("SELECT id, artikelnummer, erstellt_am FROM artikel ORDER BY id")
    ).fetchall():
        m = muster.fullmatch(nummer or "")
        if not m:
            continue
        try:
            datum = _date.fromisoformat(str(erstellt)[:10]) if erstellt else _date.today()
        except ValueError:
            datum = _date.today()
        neu = belegnr_aus_format(fmt, datum, int(m.group(1)))
        if neu == nummer or neu in vorhanden:
            continue
        conn.execute(text("UPDATE artikel SET artikelnummer = :n WHERE id = :id"), {"n": neu, "id": aid})
        vorhanden.discard(nummer)
        vorhanden.add(neu)
        geaendert += 1
    return geaendert


def _repariere_verrechnung_ku_613(conn) -> int:
    """Issue #613: Die Verrechnung eines Lieferantenguthabens und die Verrechnung einer Gutschrift
    mit einer Rechnung bauten ihre Journalbuchung selbst und gewährten den Vorsteuerabzug allein
    nach dem Steuersatz - auch Kleinunternehmern (§19 UStG). Die Vorsteuer landete dadurch in
    EÜR-Zeile 57 und im DATEV-Export (BU 9), die Betriebsausgabe war um sie zu niedrig.

    Nimmt bei Kleinunternehmern den Abzug auf diesen Verrechnungsbuchungen (und ihren Stornos)
    zurück: vorsteuerabzug = 0, vorsteuer_betrag = 0. Zahlbetrag, USt-Satz und -Betrag bleiben
    (realer Steuerbetrag des Lieferanten, wie bei der normalen Zahlung, Issue #397). Wie bei
    Migration 161 nach dem aktuellen Kleinunternehmer-Status. Jede Änderung protokolliert."""
    from utils.aenderungsprotokoll import protokolliere_aenderung

    _unt = {r[1] for r in conn.execute(text("PRAGMA table_info(unternehmen)")).fetchall()}
    if "ist_kleinunternehmer" not in _unt:
        return 0
    if not conn.execute(text("SELECT ist_kleinunternehmer FROM unternehmen LIMIT 1")).scalar():
        return 0
    if not {"zahlungsart", "vorsteuerabzug", "vorsteuer_betrag", "gruppe_id"} <= {
        r[1] for r in conn.execute(text("PRAGMA table_info(journal)")).fetchall()
    }:
        return 0
    grund = "Issue #613: Verrechnung bei Kleinunternehmer (§19 UStG) ohne Vorsteuerabzug"
    zeilen = conn.execute(text("""
        SELECT id, vorsteuerabzug, vorsteuer_betrag FROM journal
        WHERE zahlungsart = 'Verrechnung' AND art = 'Ausgabe'
          AND (vorsteuerabzug = 1 OR (vorsteuer_betrag IS NOT NULL AND vorsteuer_betrag != 0))
          AND (beschreibung LIKE 'Verrechnung Lieferantenguthaben:%'
               OR beschreibung LIKE 'Verrechnung Gutschrift % mit Rechnung %'
               OR beschreibung LIKE 'Verrechnung Rechnung % mit Gutschrift %')
    """)).fetchall()
    ids = [z[0] for z in zeilen]
    if ids:
        platzhalter = ",".join(str(int(i)) for i in ids)
        zeilen += conn.execute(text(f"""
            SELECT id, vorsteuerabzug, vorsteuer_betrag FROM journal
            WHERE gruppe_id IN ({platzhalter}) AND beschreibung LIKE 'STORNO %'
              AND (vorsteuerabzug = 1 OR (vorsteuer_betrag IS NOT NULL AND vorsteuer_betrag != 0))
        """)).fetchall()
    for jid, alt_abzug, alt_vst in zeilen:
        conn.execute(text("UPDATE journal SET vorsteuerabzug = 0, vorsteuer_betrag = 0 WHERE id = :id"), {"id": jid})
        if alt_abzug:
            protokolliere_aenderung(conn, tabelle="journal", datensatz_id=jid, feld="vorsteuerabzug",
                                    alter_wert=alt_abzug, neuer_wert=0, migration_version=208, grund=grund)
        if alt_vst:
            protokolliere_aenderung(conn, tabelle="journal", datensatz_id=jid, feld="vorsteuer_betrag",
                                    alter_wert=alt_vst, neuer_wert=0, migration_version=208, grund=grund)
    return len(zeilen)


_ABSCHLAG_ZEILE_606 = "Abzgl. Abschlagsrechnung "


def _repariere_abschlag_verknuepfung_606(conn) -> int:
    """Issue #606: Das Rechnungsformular übernahm beim Laden eines Entwurfs die Markierung
    abschlag_rechnung_id nicht. Beim Speichern wurden die Abzugszeilen einer Schlussrechnung zu
    normalen Minus-Positionen und _synchronisiere_abschlagsverrechnung() gab die Abschläge wieder
    frei (verrechnet_in_rechnung_id = NULL, Kundenguthaben aus Überzahlung wieder offen).

    Stellt beides wieder her, erkannt am automatisch erzeugten Zeilentext
    „Abzgl. Abschlagsrechnung <Nr> vom …“. Nur wenn eindeutig: Abschlag desselben Kunden,
    finalisiert, nicht storniert, gerade frei und nur von einer Schlussrechnung referenziert.
    Beträge bleiben unverändert. Gibt die Zahl der wiederhergestellten Abschläge zurück."""
    from utils.aenderungsprotokoll import protokolliere_aenderung

    def _spalten(tabelle: str) -> set[str]:
        return {r[1] for r in conn.execute(text(f"PRAGMA table_info({tabelle})")).fetchall()}

    if not ({"abschlag_rechnung_id", "beschreibung", "brutto"} <= _spalten("rechnungspositionen")
            and {"kunde_id", "dokument_typ", "verrechnet_in_rechnung_id", "storniert", "ist_entwurf"}
            <= _spalten("rechnungen")):
        return 0  # Schema ohne Abschlagsrechnungen - nichts zu reparieren
    hat_forderungen = bool(_spalten("forderungen"))

    zeilen = conn.execute(text("""
        SELECT p.id, p.rechnung_id, p.beschreibung, r.kunde_id
        FROM rechnungspositionen p JOIN rechnungen r ON r.id = p.rechnung_id
        WHERE p.abschlag_rechnung_id IS NULL AND p.beschreibung LIKE :praefix
          AND p.brutto < 0 AND r.typ = 'ausgang' AND COALESCE(r.storniert, 0) = 0
          AND COALESCE(r.dokument_typ, 'Rechnung') = 'Rechnung'
    """), {"praefix": _ABSCHLAG_ZEILE_606 + "%"}).fetchall()

    # Abschlagsnummer → {schlussrechnung_id: [positions_ids]}
    kandidaten: dict[tuple, dict[int, list[int]]] = {}
    for pos_id, rechnung_id, beschreibung, kunde_id in zeilen:
        nr = beschreibung[len(_ABSCHLAG_ZEILE_606):].split(" vom ")[0].strip()
        if nr:
            kandidaten.setdefault((nr, kunde_id), {}).setdefault(rechnung_id, []).append(pos_id)

    grund = "Issue #606: Abschlags-Verknüpfung der Abzugszeile nach Bearbeiten im Formular verloren"
    anzahl = 0
    for (nr, kunde_id), je_rechnung in kandidaten.items():
        if len(je_rechnung) != 1 or kunde_id is None:
            continue  # mehrdeutig - von Hand prüfen
        schluss_id, pos_ids = next(iter(je_rechnung.items()))
        abschlag = conn.execute(text("""
            SELECT id FROM rechnungen
            WHERE dokument_typ = 'Abschlagsrechnung' AND rechnungsnummer = :nr AND kunde_id = :k
              AND verrechnet_in_rechnung_id IS NULL AND COALESCE(storniert, 0) = 0
              AND COALESCE(ist_entwurf, 0) = 0
        """), {"nr": nr, "k": kunde_id}).fetchall()
        if len(abschlag) != 1:
            continue
        abschlag_id = abschlag[0][0]
        for pos_id in pos_ids:
            conn.execute(text("UPDATE rechnungspositionen SET abschlag_rechnung_id = :a WHERE id = :p"),
                         {"a": abschlag_id, "p": pos_id})
            protokolliere_aenderung(conn, tabelle="rechnungspositionen", datensatz_id=pos_id,
                                    feld="abschlag_rechnung_id", alter_wert=None, neuer_wert=abschlag_id,
                                    migration_version=204, grund=grund)
        conn.execute(text("UPDATE rechnungen SET verrechnet_in_rechnung_id = :s WHERE id = :a"),
                     {"s": schluss_id, "a": abschlag_id})
        protokolliere_aenderung(conn, tabelle="rechnungen", datensatz_id=abschlag_id,
                                feld="verrechnet_in_rechnung_id", alter_wert=None, neuer_wert=schluss_id,
                                migration_version=204, grund=grund)
        # wie _synchronisiere_abschlagsverrechnung(): Überzahlung steckt im Abzug, Guthaben schließen
        for (f_id,) in ([] if not hat_forderungen else conn.execute(text("""
            SELECT id FROM forderungen WHERE typ = 'kundenguthaben' AND rechnung_id = :a AND status = 'offen'
        """), {"a": abschlag_id}).fetchall()):
            conn.execute(text("UPDATE forderungen SET status = 'ausgeglichen' WHERE id = :f"), {"f": f_id})
            protokolliere_aenderung(conn, tabelle="forderungen", datensatz_id=f_id, feld="status",
                                    alter_wert="offen", neuer_wert="ausgeglichen",
                                    migration_version=204, grund=grund)
        anzahl += 1
    return anzahl


def _migrate_kategorien() -> None:
    """EKS-Zuordnungen auf offizielles Formular (04/2025) bringen und fehlende Kategorien eintragen."""
    from database.models import Kategorie

    db = SessionLocal()
    try:
        # ── Korrekturen: alte Codes → neue Codes (offizielles Formular) ──────
        korrekturen = [
            # Tabelle A
            ("Privatentnahme",               None),    # Bargeld-Entnahme ist kein EKS-Feld; war fälschlich A2
            ("Privateinlage",                None),    # nicht im EKS-Formular
            ("Umsatzsteuer-Erstattung FA",   "A5_3"),  # war A5_2
            ("Vorsteuererstattung FA",       "A5_3"),  # war B17 – ist Einnahme
            # Tabelle B – Personalkostenumbenennungen
            ("Löhne & Gehälter",            "B2_1"),  # war B3
            ("Fremdleistungen",              "B14_5"), # war B4
            # Raumkosten
            ("Miete Büro",                   "B3"),    # war B5
            ("Nebenkosten Büro",             "B3"),    # war B5
            ("Arbeitszimmer (anteilig)",      "B3"),    # war B5
            # Versicherungen aufgeteilt
            ("Betriebsversicherungen",       "B4"),    # war B6
            ("Berufsgenossenschaft",         "B4"),    # war B6
            ("KFZ-Versicherung",             "B6_2"),  # war B7
            ("KFZ-Kosten",                   "B6_3"),  # war B7
            # Reise
            ("Reisekosten",                  "B7_1"),  # war B8
            # Büro / Sonstiges
            ("Büromaterial",                 "B10"),   # war B9
            ("Büroausstattung",              "B10"),   # war B9
            ("Porto & Versand",              "B10"),   # war B9
            ("Geringwertige Wirtschaftsgüter (GWG)", "B10"),  # war B9
            ("Werbung & Marketing",          "B5"),    # war B9
            ("Bewirtungskosten",             "B14_5"), # war B9
            ("Bankgebühren",                 "B14_3"), # war B9
            ("Software & Abonnements",       "B14_5"), # war B9
            ("Telefon & Internet",           "B11"),   # war B10
            ("Steuerberatung",               "B12"),   # war B11
            ("Rechts- & Beratungskosten",   "B12"),   # war B11
            ("Buchführungskosten",           "B12"),   # war B11
            ("Fortbildung & Fachliteratur",  "B13"),   # war B12
            ("Zinsen & Darlehenskosten",     "B15"),   # war B14
            ("Kredittilgung",                "B16"),   # war B15
            ("Umsatzsteuer-Zahlung FA",      "B18"),   # war B16
            ("Sonstige Betriebsausgaben",    "B14_5"), # war B18
            ("Anlagevermögen (Kauf)",        "B8"),    # war B18/C1
            # Tabelle C
            ("Pflegeversicherung (Pflicht)", "C2"),    # war C3 – im Formular mit KV zusammen
            ("Riester-Beiträge",             "C9"),    # war C5
            ("Sonstige Absetzungen",         "C10"),   # war C6
            ("Fahrtkosten (km-Pauschale)",   "B6_5"),  # war B6_3
            ("Mitgliedsbeiträge",            "B14_5"), # war B12
        ]
        for name, eks in korrekturen:
            kat = db.query(Kategorie).filter(Kategorie.name == name).first()
            if kat and kat.eks_kategorie != eks:
                kat.eks_kategorie = eks

        # SKR03-Kontonummer-Korrekturen (Issue #186)
        skr03_korrekturen = [
            ("Gewerbesteuer", "4320"),  # SKR03 hat kein 7600; Gewerbesteuer = 4320
        ]
        for name, konto in skr03_korrekturen:
            kat = db.query(Kategorie).filter(Kategorie.name == name).first()
            if kat and kat.konto_skr03 != konto:
                kat.konto_skr03 = konto

        # EÜR-Zeilen-Korrekturen
        euer_korrekturen = [
            ("Mitgliedsbeiträge", 49),          # Issue #470: Zeile 49 "Beiträge, Gebühren, Abgaben und Versicherungen" (vorher 60, davor 46 – Issue #106)
            ("Verpflegungsmehraufwand", 64),    # Issue #470: eigene Zeile 64 "Verpflegungsmehraufwendungen" statt 44 (Reisenebenkosten)
            ("Reparatur Anlagevermögen", 48),   # Issue #470: Zeile 48 "Erhaltungsaufwendungen (ohne Gebäude/Kfz)" - Migration 58 hatte 48 pauschal auf 60 geschoben
            ("Betriebseinnahmen", 15),           # Issue #185: umsatzsteuerpflichtige BE → Zeile 15
            ("Betriebseinnahmen (19%)", 15),     # Datenfix #132: ältere DBs + Issue #185
            ("Betriebseinnahmen (7%)", 15),      # Issue #185: 7% gemeinsam mit 19% in Zeile 15
            ("Betriebseinnahmen (0%)", 16),      # Issue #480: Regelbesteuerte 0 % → Zeile 16 (Kleinunternehmer: eigene Kategorie, Zeile 12)
            # Gewährte Skonti: euer_zeile → NULL (Issue #132, Migration 73 – kein Doppelabzug)
        ]
        for name, zeile in euer_korrekturen:
            kat = db.query(Kategorie).filter(Kategorie.name == name).first()
            if kat and kat.euer_zeile != zeile:
                kat.euer_zeile = zeile

        # ── Umbenennungen ─────────────────────────────────────────────────────
        umbenennungen = [
            ("Miete Büro", "Miete Büro (19%)"),
            ("Reisekosten", "Reisekosten – Übernachtung"),
            ("Fahrtkosten (km-Pauschale)", FAHRTKOSTEN_PKW_NAME),  # Issue #627: Ziel ohne Betrag
            # Issue #132: ältere Installs hatten Kategorie noch mit (19%)-Suffix
            ("Betriebseinnahmen (19%)", "Betriebseinnahmen"),
        ]
        for alt, neu in umbenennungen:
            kat = db.query(Kategorie).filter(Kategorie.name == alt).first()
            if kat and not db.query(Kategorie).filter(Kategorie.name == neu).first():
                kat.name = neu

        # ── Duplikat "Kleinunternehmer-Einnahmen" entfernen ───────────────────
        ku = db.query(Kategorie).filter(Kategorie.name == "Kleinunternehmer-Einnahmen").first()
        if ku:
            from database.models import Journaleintrag, Rechnungsposition
            in_use = (
                db.query(Journaleintrag).filter(Journaleintrag.kategorie_id == ku.id).first() or
                db.query(Rechnungsposition).filter(Rechnungsposition.kategorie_id == ku.id).first()
            )
            if not in_use:
                db.delete(ku)
                print("[Kategorien] 'Kleinunternehmer-Einnahmen' entfernt (Duplikat von 'Betriebseinnahmen (0%)')")

        # ── Fehlende Kategorien eintragen ─────────────────────────────────────
        neue = [
            # Betriebseinnahmen: müssen VOR _migrate_signaturen() existieren (Datenfix kategorie_id=NULL)
            {"name": "Betriebseinnahmen",     "kontenart": "Erlös",  "konto_skr03": "8400", "konto_skr04": "4400", "eks_kategorie": "A1", "euer_zeile": 15, "vorsteuer_prozent": 0, "ust_satz_standard": 19},
            {"name": "Betriebseinnahmen (7%)", "kontenart": "Erlös", "konto_skr03": "8300", "konto_skr04": "4300", "eks_kategorie": "A1", "euer_zeile": 15, "vorsteuer_prozent": 0, "ust_satz_standard": 7},
            {"name": "Betriebseinnahmen (0%)", "kontenart": "Erlös", "konto_skr03": "8100", "konto_skr04": "4100", "eks_kategorie": "A1", "euer_zeile": 16, "vorsteuer_prozent": 0, "ust_satz_standard": 0,
             "beschreibung": "Umsatzsteuerfreie (§ 4 UStG) oder nicht steuerbare Umsätze, 0 % nach § 12 Abs. 3 UStG (z. B. Photovoltaik), Reverse Charge. Als Kleinunternehmer „Betriebseinnahmen (Kleinunternehmer)“ verwenden."},
            # Issue #480: eigenes DATEV-Konto für Kleinunternehmer-Erlöse (AM 8192/4184)
            {"name": "Betriebseinnahmen (Kleinunternehmer)", "kontenart": "Erlös", "konto_skr03": "8192", "konto_skr04": "4184", "eks_kategorie": "A1", "euer_zeile": 12, "vorsteuer_prozent": 0, "ust_satz_standard": 0,
             "beschreibung": "Einnahmen als Kleinunternehmer (§ 19 Abs. 1 UStG) – wird bei Rechnungen automatisch verwendet."},
            {"name": "Wareneinkauf",                       "kontenart": "Aufwand", "konto_skr03": "3200", "konto_skr04": "5200", "eks_kategorie": "B1",    "euer_zeile": 27,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            {"name": "Wareneinkauf (7%)",                    "kontenart": "Aufwand", "konto_skr03": "3200", "konto_skr04": "5200", "eks_kategorie": "B1",    "euer_zeile": 27,   "vorsteuer_prozent": 100, "ust_satz_standard": 7},
            {"name": "Wareneinkauf EU",                      "kontenart": "Aufwand", "konto_skr03": "3425", "konto_skr04": "5425", "eks_kategorie": "B1",    "euer_zeile": 27,   "vorsteuer_prozent": 100, "ust_satz_standard": 19, "ust_sonderfall": "ig_erwerb"},
            # Issue #325: ig. Erwerb (§1a UStG, obige "Wareneinkauf EU") setzt eine gültige
            # USt-IdNr beim Verkäufer voraus. Ohne USt-IdNr stellt der Verkäufer brutto mit
            # ausländischer USt - in Deutschland nicht abziehbar. Bewusst NICHT Konto 3425.
            {"name": "Wareneinkauf EU (ohne USt-IdNr)", "kontenart": "Aufwand", "konto_skr03": "3200", "konto_skr04": "5200", "eks_kategorie": "B1", "euer_zeile": 27, "vorsteuer_prozent": 0, "ust_satz_standard": 0,
             "beschreibung": "EU-Lieferant ohne USt-IdNr (z. B. EU-Kleinunternehmer-Äquivalent, Privatperson) – Rechnung enthält ausländische USt, die in Deutschland nicht als Vorsteuer abziehbar ist. Kein innergemeinschaftlicher Erwerb (§1a UStG setzt gültige USt-IdNr beim Verkäufer voraus)."},
            {"name": "Wareneinkauf Nicht-EU",                "kontenart": "Aufwand", "konto_skr03": "3200", "konto_skr04": "5200", "eks_kategorie": "B1",    "euer_zeile": 27,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            {"name": "Miete Büro (0%)",                      "kontenart": "Aufwand", "konto_skr03": "4210", "konto_skr04": "6310", "eks_kategorie": "B3",    "euer_zeile": 39,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "KFZ-Leasing",                          "kontenart": "Aufwand", "konto_skr03": "4570", "konto_skr04": "6560", "eks_kategorie": "B6_3",  "euer_zeile": 68,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            {"name": "Eigenverbrauch von Waren (19%)",       "kontenart": "Erlös",   "konto_skr03": "8910", "konto_skr04": "4620", "eks_kategorie": "A2",    "euer_zeile": 21,   "vorsteuer_prozent": 0,   "ust_satz_standard": 19},
            {"name": "Eigenverbrauch von Waren (7%)",        "kontenart": "Erlös",   "konto_skr03": "8915", "konto_skr04": "4610", "eks_kategorie": "A2",    "euer_zeile": 21,   "vorsteuer_prozent": 0,   "ust_satz_standard": 7},
            {"name": "USt auf Eigenverbrauch",               "kontenart": "Aufwand", "konto_skr03": "1776", "konto_skr04": "3806", "eks_kategorie": "A5_2",  "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Sonstige Einnahmen",                   "kontenart": "Erlös",   "konto_skr03": "8603", "konto_skr04": "4830", "eks_kategorie": "A3",    "euer_zeile": 16,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            # Verkauf eines Anlageguts (EÜR-Zeile 19), Restbuchwert kommt aus dem Anlagenverzeichnis
            dict(ANLAGENVERKAUF_KATEGORIE),
            # Mahnwesen (docs/plan-mahnwesen.md): Mahngebühren = Schadensersatz (§288 BGB),
            # Verzugszinsen = Zinsertrag - beides nicht umsatzsteuerbar. eks_kategorie A3
            # (Sonstige Einnahmen): echter Geldzufluss, keine der engen SGB-II-Ausnahmen
            # nach §11a Abs. 1 SGB II (Grundrente, Entschädigungen n. BEG/IfSG etc.) greift.
            # EÜR-Zeile 16 (nicht steuerbare BE), bei Kleinunternehmern Zeile 12 (Issue #480).
            {"name": "Mahngebühren",                         "kontenart": "Erlös",   "konto_skr03": "2742", "konto_skr04": "4970", "eks_kategorie": "A3",    "euer_zeile": 16,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Verzugszinsen (Einnahme)",             "kontenart": "Erlös",   "konto_skr03": "2650", "konto_skr04": "7100", "eks_kategorie": "A3",    "euer_zeile": 16,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Zuwendungen von Dritten",              "kontenart": "Erlös",   "konto_skr03": "2747", "konto_skr04": "4982", "eks_kategorie": "A4",    "euer_zeile": 16,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0,
             "beschreibung": "z. B. Fördermittel, betriebliche Zuschüsse. Steuerfreie Zuschüsse wie der Gründungszuschuss (§ 93 SGB III) sind keine Betriebseinnahme – als Privateinlage buchen."},
            {"name": "Umsatzsteuer (vereinnahmt)",           "kontenart": "Aufwand", "konto_skr03": "1776", "konto_skr04": "3806", "eks_kategorie": "A5_1",  "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Umsatzsteuer-Erstattung FA",           "kontenart": "Erlös",   "konto_skr03": "1790", "konto_skr04": "3841", "eks_kategorie": "A5_3",  "euer_zeile": 18,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Löhne & Gehälter Teilzeit",           "kontenart": "Aufwand", "konto_skr03": "4120", "konto_skr04": "6020", "eks_kategorie": "B2_2",  "euer_zeile": 30,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "AG-Anteil Sozialversicherung",        "kontenart": "Aufwand", "konto_skr03": "4130", "konto_skr04": "6110", "eks_kategorie": "B2_1",  "euer_zeile": 30,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Minijob / geringfügige Beschäftigung", "kontenart": "Aufwand", "konto_skr03": "4195", "konto_skr04": "6035", "eks_kategorie": "B2_3",  "euer_zeile": 30,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Personalkosten Familienangehörige",  "kontenart": "Aufwand", "konto_skr03": "4125", "konto_skr04": "6050", "eks_kategorie": "B2_4",  "euer_zeile": 30,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Rechts- & Beratungskosten",           "kontenart": "Aufwand", "konto_skr03": "4950", "konto_skr04": "6825", "eks_kategorie": "B12",   "euer_zeile": 46,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            {"name": "Buchführungskosten",                   "kontenart": "Aufwand", "konto_skr03": "4955", "konto_skr04": "6830", "eks_kategorie": "B12",   "euer_zeile": 46,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            # Issue #470: Tagespauschale für die Tätigkeit in der häuslichen Wohnung (EÜR-Zeile 66)
            {"name": "Homeoffice-Tagespauschale",         "kontenart": "Aufwand", "konto_skr03": "4287", "konto_skr04": "6347", "eks_kategorie": "B3",    "euer_zeile": 66,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0, "pauschale": PAUSCHALE_HOMEOFFICE, "beschreibung":"Tagespauschale für die Tätigkeit in der häuslichen Wohnung: 6 € je Tag, höchstens 1.260 € im Jahr – auch ohne eigenes Arbeitszimmer. Kein Zahlungsfluss, als Buchung ohne Beleg erfassen."},
            {"name": "KFZ-Steuer",                           "kontenart": "Aufwand", "konto_skr03": "4510", "konto_skr04": "7685", "eks_kategorie": "B6_1",  "euer_zeile": 69,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "KFZ-Reparatur",                        "kontenart": "Aufwand", "konto_skr03": "4540", "konto_skr04": "6540", "eks_kategorie": "B6_4",  "euer_zeile": 70,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            {"name": "Reparatur Anlagevermögen",              "kontenart": "Aufwand", "konto_skr03": "4805", "konto_skr04": "6470", "eks_kategorie": "B14_1", "euer_zeile": 48,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            {"name": "Miete Einrichtung",                     "kontenart": "Aufwand", "konto_skr03": "4960", "konto_skr04": "6835", "eks_kategorie": "B14_2", "euer_zeile": 47,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            {"name": "Betriebliche Abfallbeseitigung",        "kontenart": "Aufwand", "konto_skr03": "4969", "konto_skr04": "6859", "eks_kategorie": "B14_4", "euer_zeile": 52,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            # Issue #470: Konten "Reisekosten Unternehmer" (DATEV 2026), ÖPNV mit Vorsteuer (§ 35 UStDV)
            {"name": "Reisekosten – Nebenkosten",            "kontenart": "Aufwand", "konto_skr03": "4676", "konto_skr04": "6680", "eks_kategorie": "B7_2",  "euer_zeile": 44,   "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            {"name": "Reisekosten – ÖPNV",                  "kontenart": "Aufwand", "konto_skr03": "4673", "konto_skr04": "6673", "eks_kategorie": "B7_3",  "euer_zeile": 70,   "vorsteuer_prozent": 100, "ust_satz_standard": 7},
            {"name": "Zinsen & Darlehenskosten",             "kontenart": "Aufwand", "konto_skr03": "2120", "konto_skr04": "7320", "eks_kategorie": "B15",   "euer_zeile": 56,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Kredittilgung",                        "kontenart": "Aufwand", "konto_skr03": "0630", "konto_skr04": "3150", "eks_kategorie": "B16",   "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Instandhaltungsrücklage (WEG)",          "kontenart": "Aufwand", "konto_skr03": "1500", "konto_skr04": "1300", "eks_kategorie": None,    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0, "beschreibung": "Rücklagen-Anteil des Hausgelds einer Wohnungseigentümergemeinschaft – Vermögen bei der WEG, beim Bezahlen keine Betriebsausgabe. Den laut Jahresabrechnung verwendeten Betrag als Ausgabe ohne Geldbewegung buchen (Issue #507)."},
            {"name": "Umsatzsteuer-Zahlung FA",              "kontenart": "Aufwand", "konto_skr03": "1780", "konto_skr04": "3820", "eks_kategorie": "B18",   "euer_zeile": 58,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Anlagevermögen (Kauf)",                "kontenart": "Anlage",  "konto_skr03": "0400", "konto_skr04": "0630", "eks_kategorie": "B8",    "euer_zeile": None, "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            {"name": "Investition aus Zuwendung Dritter",   "kontenart": "Anlage",  "konto_skr03": "0400", "konto_skr04": "0630", "eks_kategorie": "B9",    "euer_zeile": None, "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            {"name": "Einkommensteuer-Vorauszahlung",        "kontenart": "Privat",  "konto_skr03": "1810", "konto_skr04": "2150", "eks_kategorie": "C1",    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Gewerbesteuer",                        "kontenart": "Aufwand", "konto_skr03": "4320", "konto_skr04": "7610", "eks_kategorie": "C1",    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Krankenversicherung (Pflicht)",        "kontenart": "Privat",  "konto_skr03": "1820", "konto_skr04": "2200", "eks_kategorie": "C2",    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Pflegeversicherung (Pflicht)",         "kontenart": "Privat",  "konto_skr03": "1820", "konto_skr04": "2200", "eks_kategorie": "C2",    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Rentenversicherung (freiwillig)",      "kontenart": "Privat",  "konto_skr03": "1820", "konto_skr04": "2200", "eks_kategorie": "C4",    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Riester-Beiträge",                     "kontenart": "Privat",  "konto_skr03": "1820", "konto_skr04": "2200", "eks_kategorie": "C9",    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Sonstige Absetzungen",                 "kontenart": "Privat",  "konto_skr03": "1800", "konto_skr04": "2100", "eks_kategorie": "C10",   "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            # Issue #564: erfolgsneutral, bei Einnahme und Ausgabe wählbar (Kontenart Neutral)
            {"name": "Durchlaufende Posten",             "kontenart": "Neutral", "konto_skr03": "1590", "konto_skr04": "1370", "eks_kategorie": None,    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0, "beschreibung": DURCHLAUFENDE_POSTEN_BESCHREIBUNG},
            # Umbuchung zwischen eigenen Konten, SKR03 1360 / SKR04 1460 (DATEV-Kontenrahmen 2026)
            {"name": GELDTRANSIT_NAME,                    "kontenart": "Neutral", "konto_skr03": "1360", "konto_skr04": "1460", "eks_kategorie": None,    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0, "beschreibung": GELDTRANSIT_BESCHREIBUNG},
            {"name": VERRECHNUNGSKONTO_NAME,              "kontenart": "Neutral", "konto_skr03": "1371", "konto_skr04": "1486", "eks_kategorie": None,    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0, "beschreibung": VERRECHNUNGSKONTO_BESCHREIBUNG},
            # Issue #61 – Forderungsausfall
            {"name": "Forderungsausfall",                "kontenart": "Aufwand", "konto_skr03": "2400", "konto_skr04": "6930", "eks_kategorie": None,    "euer_zeile": 60,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            # Issue #106 – fehlende EÜR-Zeilen
            {"name": "Abschreibungen (AfA)",             "kontenart": "Aufwand", "konto_skr03": "4830", "konto_skr04": "6220", "eks_kategorie": None,    "euer_zeile": 33,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            # Issue #470: Privat-PKW gehört nicht zum Betriebsvermögen → Zeile 71 (Kz 147 Nutzungseinlage),
            # Konten 4590/6590 bzw. 4674/6674 laut DATEV-Kontenrahmen 2026
            {"name": FAHRTKOSTEN_PKW_NAME, "kontenart": "Aufwand", "konto_skr03": "4590", "konto_skr04": "6590", "eks_kategorie": "B6_5",  "euer_zeile": 71,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0, "pauschale": PAUSCHALE_KM, "beschreibung": FAHRTKOSTEN_PKW_BESCHREIBUNG},
            {"name": "Fahrtkosten nicht betriebliche Fahrzeuge (Nutzungseinlage)", "kontenart": "Aufwand", "konto_skr03": "4590", "konto_skr04": "6590", "eks_kategorie": None, "euer_zeile": 71, "vorsteuer_prozent": 0, "ust_satz_standard": 0, "beschreibung": "Betrieblicher Anteil an den tatsächlichen Kosten eines privaten Fahrzeugs, z. B. Reparatur des privaten Fahrrads oder Autos. Für gefahrene Kilometer mit dem privaten PKW gibt es die Kategorie „Fahrtkosten Privat-PKW“."},
            {"name": "Verpflegungsmehraufwand",          "kontenart": "Aufwand", "konto_skr03": "4674", "konto_skr04": "6674", "eks_kategorie": "B7_2",  "euer_zeile": 64,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0, "pauschale": PAUSCHALE_VERPFLEGUNG},
            {"name": "Mitgliedsbeiträge",               "kontenart": "Aufwand", "konto_skr03": "4380", "konto_skr04": "6420", "eks_kategorie": "B14_5", "euer_zeile": 49,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            {"name": "Spenden (betrieblich)",            "kontenart": "Aufwand", "konto_skr03": "1840", "konto_skr04": "2250", "eks_kategorie": "B14_5", "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            # Skonti
            {"name": "Gewährte Skonti",                  "kontenart": "Erlös",   "konto_skr03": "8736", "konto_skr04": "4736", "eks_kategorie": "A1",    "euer_zeile": None, "vorsteuer_prozent": 0,   "ust_satz_standard": 19},
            {"name": "Erhaltene Skonti",                 "kontenart": "Aufwand", "konto_skr03": "3736", "konto_skr04": "5736", "eks_kategorie": "B1",    "euer_zeile": None, "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            # Bewirtungskosten nicht abzugsfähiger Anteil
            {"name": "Bewirtungskosten (nicht abzugsfähig)", "kontenart": "Aufwand", "konto_skr03": "4654", "konto_skr04": "6644", "eks_kategorie": None,    "euer_zeile": 63, "vorsteuer_prozent": 100, "ust_satz_standard": 0},
            # Anlagevermögen KFZ (Anlage AVEÜR: eigene Kategorie „Kraftfahrzeuge")
            {"name": "KFZ (Kauf)",                           "kontenart": "Anlage",  "konto_skr03": "0320", "konto_skr04": "0520", "eks_kategorie": "B8",    "euer_zeile": None, "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            # Digitale Wirtschaftsgüter: Wahlrecht Nutzungsdauer 1 Jahr (BMF 26.02.2021, § 7 Abs. 1 EStG)
            # KEIN GWG – muss ins Bestandsverzeichnis! Buchung: 1. Kauf hier (Anlage 0650), 2. volle AfA
            {"name": "EDV / Software (Sofortabschreibung)",  "kontenart": "Anlage",  "konto_skr03": "0490", "konto_skr04": "0650", "eks_kategorie": "B8",    "euer_zeile": None, "vorsteuer_prozent": 100, "ust_satz_standard": 19},
            # EU-Handel – innergemeinschaftliche Lieferungen (§4 Nr. 1b UStG)
            # Käufer muss gültige USt-IdNr haben; UStVA KZ 41; Zusammenfassende Meldung (ZM) nötig
            {"name": "Innergemeinschaftliche Lieferungen",   "kontenart": "Erlös",   "konto_skr03": "8125", "konto_skr04": "4125", "eks_kategorie": "A1",    "euer_zeile": 16,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            # Drittland-Dienstleistungen (§3a Abs. 2 UStG) - z.B. Schweiz, GB, USA (Issue #315)
            # Leistungsort beim Empfaenger, nicht steuerbar in Deutschland - anders als beim
            # EU-Fall oben KEINE Zusammenfassende Meldung (die ist EU-exklusiv) und kein
            # UStVA-Feld (nicht steuerbare Umsaetze gehoeren dort nicht rein). Konto =
            # DATEV-Automatikkonto "Erloese aus im Drittland steuerbaren Leistungen, im
            # Inland nicht steuerbare Umsaetze", gegengeprueft am DATEV-Kontenrahmen.
            {"name": "Nicht steuerbare Auslandsumsätze (Drittland)", "kontenart": "Erlös", "konto_skr03": "8338", "konto_skr04": "4338", "eks_kategorie": "A1", "euer_zeile": 16, "vorsteuer_prozent": 0, "ust_satz_standard": 0},
            # Reverse Charge im Inland (§ 13b Abs. 5 UStG, Bauleistungen/Gebäudereinigung u. a.)
            dict(RC_INLAND_KATEGORIE),
            # Ausfuhrlieferung - Warenlieferung ins Drittland (§4 Nr. 1a i.V.m. §6 UStG, Issue #323)
            # Anders als bei der ig. Lieferung (EU) gilt hier KEINE Unternehmer-Voraussetzung -
            # auch Privatkunden im Drittland koennen steuerfrei beliefert werden, wenn ein
            # Ausfuhrnachweis (Zollanmeldung/Ausgangsvermerk) vorliegt. Konto = DATEV-Automatikkonto
            # "Steuerfreie Umsaetze nach §4 Nr. 1a UStG", gegengeprueft am DATEV-Kontenrahmen.
            {"name": "Steuerfreie Ausfuhrlieferungen (Drittland)", "kontenart": "Erlös", "konto_skr03": "8120", "konto_skr04": "4120", "eks_kategorie": "A1", "euer_zeile": 16, "vorsteuer_prozent": 0, "ust_satz_standard": 0},
            # §13b Abs. 1 – EU-Dienstleistungen (Google, AWS, Beratung aus EU etc.)
            # Reverse Charge: Empfänger schuldet USt (KZ 46/47); Vorsteuer KZ 67; Rechnungsbetrag = Netto
            # Konto = DATEV-Automatikkonto "Sonstige Leistungen eines im anderen EU-Land ansässigen
            # Unternehmers 19% VSt/USt" (Issue #308, gegengeprüft am DATEV-Kontenrahmen)
            # euer_zeile=60 (Sonstige Betriebsausgaben) - Dienstleistung, keine Ware (Zeile 27
            # ist Waren/Rohstoffe/Hilfsstoffe); analog zu "Bauleistungen / §13b Abs. 2" unten
            # (Issue #340, war fälschlich 27).
            {"name": "EU-Dienstleistungen (§13b Abs. 1)",    "kontenart": "Aufwand", "konto_skr03": "3123", "konto_skr04": "5923", "eks_kategorie": "B1",    "euer_zeile": 60,   "vorsteuer_prozent": 100, "ust_satz_standard": 19, "ust_sonderfall": "13b_abs1"},
            # §13b Abs. 2 Nr. 1 – Drittland-Dienstleistungen (z.B. Anthropic/Claude, OpenAI, US-SaaS)
            # WICHTIG (Issue #375, war vorher fälschlich als "§13b Abs. 1" benannt und mit KZ
            # 46/47 beschrieben): §13b Abs. 1 gilt NUR für im übrigen Gemeinschaftsgebiet (EU)
            # ansässige Unternehmer. Ein Drittland-Anbieter (USA etc.) fällt unter Abs. 2 Nr. 1
            # ("Werklieferungen und sonstige Leistungen eines im Ausland ansässigen Unternehmers")
            # -> KZ 84/85, nicht KZ 46/47. Konto = DATEV-Automatikkonto "Leistungen eines im
            # Ausland ansässigen Unternehmers 19% VSt/USt" (gegengeprüft am DATEV-Kontenrahmen,
            # Pendant zu 3123/5923). euer_zeile=60 (Sonstige Betriebsausgaben) - Dienstleistung,
            # keine Ware (Issue #340, war fälschlich 27, siehe Kommentar bei der EU-Variante oben).
            {"name": "Drittland-Dienstleistungen (§13b Abs. 2)", "kontenart": "Aufwand", "konto_skr03": "3125", "konto_skr04": "5925", "eks_kategorie": "B1", "euer_zeile": 60, "vorsteuer_prozent": 100, "ust_satz_standard": 19, "ust_sonderfall": "13b_abs2",
             "beschreibung": "z. B. Anthropic/Claude, OpenAI, andere US-SaaS-Anbieter. Reverse Charge: Du schuldest die USt (KZ 84/85) und kannst sie als Vorsteuer (KZ 67) abziehen. Rechnungsbetrag = Nettobetrag."},
            # §13b Abs. 2 – Bauleistungen, Gebäudereinigung, Sicherheit, Metallieferungen aus Inland/EU
            # Reverse Charge: Empfänger schuldet USt (KZ 84/85); Vorsteuer KZ 67; Rechnungsbetrag = Netto
            # Konto = DATEV-Automatikkonto "Bauleistungen eines im Inland ansässigen Unternehmers
            # 19% VSt/USt" (Issue #308, gegengeprüft am DATEV-Kontenrahmen)
            {"name": "Bauleistungen / §13b Abs. 2",          "kontenart": "Aufwand", "konto_skr03": "3120", "konto_skr04": "5920", "eks_kategorie": "B14_1", "euer_zeile": 60,   "vorsteuer_prozent": 100, "ust_satz_standard": 19, "ust_sonderfall": "13b_abs2"},
            # §25a Differenzbesteuerung – Ankauf von Privatpersonen oder anderen ohne USt-Ausweis
            # Keine Vorsteuer abziehbar; EK-Preis ist Basis für Margenberechnung (VK − EK)
            {"name": "Wareneinkauf §25a (privat)",            "kontenart": "Aufwand", "konto_skr03": "3200", "konto_skr04": "5200", "eks_kategorie": "B1",    "euer_zeile": 27,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            # §25a Differenzbesteuerung Erlösseite – DATEV-Automatikkonto (Issue #303).
            # Schritt 1: nur Kategorie anlegen, noch nicht mit der Buchungslogik verdrahtet.
            {"name": "Differenzbesteuerung (§25a)",           "kontenart": "Erlös",   "konto_skr03": "8199", "konto_skr04": "4134", "eks_kategorie": "A1",    "euer_zeile": 15,   "vorsteuer_prozent": 0,   "ust_satz_standard": 0},
            # Drittland-Warenkäufe (Alibaba/Amazon/Ebay etc.): USt schon in Rechnung (IOSS)
            # vs. ohne USt (Direktimport, ggf. DHL-Nachforderung Zoll + Einfuhrumsatzsteuer)
            {"name": "Wareneinkauf Drittland (USt bereits in Rechnung)", "kontenart": "Aufwand", "konto_skr03": "3200", "konto_skr04": "5200", "eks_kategorie": "B1", "euer_zeile": 27, "vorsteuer_prozent": 100, "ust_satz_standard": 19,
             "beschreibung": "z. B. Amazon/Ebay-Bestellungen aus Drittländern (China etc.) – USt steht schon auf der Rechnung/Bestellbestätigung (IOSS), ganz normal als Vorsteuer abziehbar."},
            {"name": "Wareneinkauf Drittland (ohne USt)", "kontenart": "Aufwand", "konto_skr03": "3200", "konto_skr04": "5200", "eks_kategorie": "B1", "euer_zeile": 27, "vorsteuer_prozent": 0, "ust_satz_standard": 0,
             "beschreibung": "z. B. Alibaba-Direktkauf beim Hersteller – keine USt auf der Rechnung. Kommt später eine DHL-Nachforderung, diese getrennt über 'Zoll / Einfuhrabgaben' bzw. 'Einfuhrumsatzsteuer' buchen."},
            {"name": "Zoll / Einfuhrabgaben", "kontenart": "Aufwand", "konto_skr03": "3850", "konto_skr04": "5840", "eks_kategorie": "B1", "euer_zeile": 27, "vorsteuer_prozent": 0, "ust_satz_standard": 0,
             "beschreibung": "Zollanteil einer DHL-Nachforderung – nicht als Vorsteuer abziehbar, reine Wareneinkaufs-Nebenkosten. Bei Kleinsendungen bis 150 € meist 0 €."},
            {"name": "Einfuhrumsatzsteuer (Zoll/DHL)", "kontenart": "Aufwand", "konto_skr03": "1588", "konto_skr04": "1433", "eks_kategorie": None, "euer_zeile": None, "vorsteuer_prozent": 100, "ust_satz_standard": 0, "ust_sonderfall": "einfuhr_ust",
             "beschreibung": "EUSt-Anteil einer DHL-Nachforderung – zu 100 % als Vorsteuer abziehbar (§15 Abs. 1 Nr. 2 UStG, KZ 62). Vollen von DHL verlangten EUSt-Betrag eintragen, keine Aufteilung nötig."},
        ]
        for data in neue:
            if not db.query(Kategorie).filter(Kategorie.name == data["name"]).first():
                db.add(Kategorie(**data))
        db.commit()
    finally:
        db.close()


def _migrate_signaturen() -> None:
    """
    GoBD-Sicherheit: SHA-256-Signaturen für alle immutable Einträge auf den
    aktuellen Stand der Signaturformel bringen.

    Behandelt zwei Fälle:
    - Keine Signatur (Altdaten vor GoBD-Feature)
    - Veraltete Signatur (Signaturformel durch Software-Update erweitert,
      z.B. neue Felder wie externe_belegnr oder kunde_id hinzugekommen)

    In beiden Fällen wird nur der Hash aus den aktuellen Buchungsdaten neu berechnet - MIT
    EINER historisch gewachsenen Ausnahme: der Datenfix zu Issue #132 weiter unten setzt
    kategorie_id auf sehr alten, kategorielosen Einnahme-Buchungen, bevor neu signiert wird.
    Jede so betroffene Zeile wird zusätzlich in aenderungsprotokoll festgehalten (Issue #385)
    - der GoBD-Nachweis, dass dieser Eingriff ein dokumentierter Software-Fix war und keine
    nachträgliche Manipulation.

    Ablauf:
    1. Bestehende Schutz-Trigger temporär entfernen (damit UPDATE möglich ist).
    2. Alle immutable Einträge laden, Signatur neu berechnen.
    3. Nur tatsächlich abweichende Einträge aktualisieren.
    4. Trigger werden danach durch _setup_gobd_triggers() neu erstellt.
    """
    from utils.signatur import signatur_journaleintrag, signatur_tagesabschluss
    from database.models import Journaleintrag, Tagesabschluss

    # Trigger temporär entfernen
    with engine.connect() as conn:
        for trigger in [
            "protect_journal_update",
            "protect_journal_delete",
            "protect_tagesabschluesse_update",
            "protect_tagesabschluesse_delete",
        ]:
            conn.execute(text(f"DROP TRIGGER IF EXISTS {trigger}"))
        conn.commit()

    # Signaturen via ORM prüfen und bei Abweichung aktualisieren
    db = SessionLocal()
    try:
        # Issue #132: kategorielose Einnahme-Buchungen aus Ausgangsrechnungen reparieren.
        # Ursache: _erloes_kategorie() fand "Betriebseinnahmen" nicht (Kategorie hieß früher
        # "Betriebseinnahmen (19%)") → kategorie_id=NULL → EÜR Zeile 12 fehlte.
        # Kategorien sind jetzt durch Migration 69 / _migrate_kategorien() korrekt benannt.
        from database.models import Kategorie as _Kat
        _kat19 = db.query(_Kat).filter(_Kat.name == "Betriebseinnahmen").first()
        _kat7  = db.query(_Kat).filter(_Kat.name == "Betriebseinnahmen (7%)").first()
        _kat0  = db.query(_Kat).filter(_Kat.name == "Betriebseinnahmen (0%)").first()
        if _kat19:
            _ohne_kat = (
                db.query(Journaleintrag)
                .filter(
                    Journaleintrag.immutable == True,
                    Journaleintrag.art == "Einnahme",
                    Journaleintrag.rechnung_id.isnot(None),
                    Journaleintrag.kategorie_id.is_(None),
                )
                .all()
            )
            from utils.aenderungsprotokoll import protokolliere_aenderung
            _repariert = 0
            for _e in _ohne_kat:
                _satz = int(_e.ust_satz)
                _neue_kat_id = None
                if _satz == 19 and _kat19:
                    _neue_kat_id = _kat19.id
                elif _satz == 7 and _kat7:
                    _neue_kat_id = _kat7.id
                elif _kat0:
                    _neue_kat_id = _kat0.id
                if _neue_kat_id is not None:
                    _e.kategorie_id = _neue_kat_id
                    _repariert += 1
                    protokolliere_aenderung(
                        db, tabelle="journal", datensatz_id=_e.id, feld="kategorie_id",
                        alter_wert=None, neuer_wert=_neue_kat_id,
                        migration_version=SCHEMA_VERSION,
                        grund="Issue #132: kategorielose Einnahme-Buchung aus Ausgangsrechnung repariert "
                              "(Kategorie 'Betriebseinnahmen' hieß frueher anders, siehe Migration 69)",
                    )
            if _repariert:
                print(f"[Signaturen] {_repariert} kategorielose Einnahme-Buchung(en) repariert (Issue #132)")

        # Noch offene Einträge (immutable=False) die älter als 5 Min. sind versiegeln
        from datetime import timedelta
        cutoff = datetime.utcnow() - timedelta(minutes=5)
        offene = (
            db.query(Journaleintrag)
            .filter(
                Journaleintrag.immutable == False,  # noqa: E712
                Journaleintrag.erstellt_am < cutoff,
            )
            .all()
        )
        for e in offene:
            e.immutable = True
            e.signatur = signatur_journaleintrag(e)
        if offene:
            print(f"[Signaturen] {len(offene)} offene Journal-Eintrag/Einträge versiegelt (Korrekturfenster abgelaufen)")

        eintraege = (
            db.query(Journaleintrag)
            .filter(Journaleintrag.immutable == True)
            .all()
        )
        _neu_signiert = []
        for e in eintraege:
            neu = signatur_journaleintrag(e)
            if e.signatur != neu:
                e.signatur = neu
                _neu_signiert.append(e.belegnr)
        if _neu_signiert:
            print(f"[Signaturen] {len(_neu_signiert)} Journal-Signatur(en) neu berechnet: {', '.join(_neu_signiert)}")

        abschluesse = (
            db.query(Tagesabschluss)
            .filter(Tagesabschluss.immutable == True)
            .all()
        )
        _neu_signiert_ta = []
        for a in abschluesse:
            neu = signatur_tagesabschluss(a)
            if a.signatur != neu:
                a.signatur = neu
                _neu_signiert_ta.append(str(a.datum))
        if _neu_signiert_ta:
            print(f"[Signaturen] {len(_neu_signiert_ta)} Tagesabschluss-Signatur(en) neu berechnet: {', '.join(_neu_signiert_ta)}")

        db.commit()
    finally:
        db.close()


def _setup_gobd_triggers() -> None:
    """
    SQLite-Trigger erstellen, die UPDATE und DELETE auf immutable Einträge
    auf Datenbankebene blockieren (GoBD-Konformität).

    WHEN OLD.immutable = 1 → greift nur auf bereits festgeschriebene Einträge.
    Neue Einträge (INSERT) sind nicht betroffen.
    """
    triggers = [
        """
        CREATE TRIGGER IF NOT EXISTS protect_journal_update
        BEFORE UPDATE ON journal
        WHEN OLD.immutable = 1
        BEGIN
            SELECT RAISE(ABORT,
                'GoBD-Verstoß: Journaleinträge sind unveränderbar (immutable=1).');
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS protect_journal_delete
        BEFORE DELETE ON journal
        WHEN OLD.immutable = 1
        BEGIN
            SELECT RAISE(ABORT,
                'GoBD-Verstoß: Journaleinträge können nicht gelöscht werden (immutable=1).');
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS protect_tagesabschluesse_update
        BEFORE UPDATE ON tagesabschluesse
        WHEN OLD.immutable = 1
        BEGIN
            SELECT RAISE(ABORT,
                'GoBD-Verstoß: Tagesabschlüsse sind unveränderbar (immutable=1).');
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS protect_tagesabschluesse_delete
        BEFORE DELETE ON tagesabschluesse
        WHEN OLD.immutable = 1
        BEGIN
            SELECT RAISE(ABORT,
                'GoBD-Verstoß: Tagesabschlüsse können nicht gelöscht werden (immutable=1).');
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS protect_vorsteuer_ansprueche_update
        BEFORE UPDATE ON vorsteuer_ansprueche
        WHEN OLD.immutable = 1
        BEGIN
            SELECT RAISE(ABORT,
                'GoBD-Verstoß: Vorsteuer-Ansprüche sind unveränderbar (immutable=1).');
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS protect_vorsteuer_ansprueche_delete
        BEFORE DELETE ON vorsteuer_ansprueche
        WHEN OLD.immutable = 1
        BEGIN
            SELECT RAISE(ABORT,
                'GoBD-Verstoß: Vorsteuer-Ansprüche können nicht gelöscht werden (immutable=1).');
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS protect_aenderungsprotokoll_update
        BEFORE UPDATE ON aenderungsprotokoll
        BEGIN
            SELECT RAISE(ABORT,
                'GoBD-Verstoß: Das Änderungsprotokoll ist unveränderbar.');
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS protect_aenderungsprotokoll_delete
        BEFORE DELETE ON aenderungsprotokoll
        BEGIN
            SELECT RAISE(ABORT,
                'GoBD-Verstoß: Einträge im Änderungsprotokoll können nicht gelöscht werden.');
        END
        """,
        # Issue #568 Stufe 2: Anhang einer festgeschriebenen Buchung bleibt erhalten
        """
        CREATE TRIGGER IF NOT EXISTS protect_journal_anhaenge_delete
        BEFORE DELETE ON journal_anhaenge
        WHEN (SELECT immutable FROM journal WHERE id = OLD.journal_id) = 1
        BEGIN
            SELECT RAISE(ABORT,
                'GoBD-Verstoß: Belege einer festgeschriebenen Buchung können nicht entfernt werden.');
        END
        """,
    ]
    with engine.connect() as conn:
        for trigger_sql in triggers:
            conn.execute(text(trigger_sql))
        conn.commit()


def _migrate_signaturen_sicher() -> None:
    """Ruft _migrate_signaturen() auf und stellt sicher, dass _setup_gobd_triggers() DANACH
    immer laeuft - auch wenn die Migration selbst fehlschlaegt.

    _migrate_signaturen() dropt die Schutz-Trigger als allerersten Schritt (damit UPDATE
    ueberhaupt moeglich ist); schlaegt danach irgendetwas fehl, muss der Trigger-Wiederaufbau
    trotzdem laufen, sonst bleibt die DB bis zum naechsten erfolgreichen Start ungeschuetzt vor
    UPDATE/DELETE auf immutable Zeilen (Issue #384).
    """
    try:
        _migrate_signaturen()
    except Exception:
        logging.getLogger(__name__).exception(
            "GoBD-Signatur-Migration fehlgeschlagen - Schutz-Trigger werden trotzdem neu gesetzt."
        )
    finally:
        _setup_gobd_triggers()


@app.on_event("startup")
def startup():
    from utils import profil_zugang
    profil_zugang.initialisiere()   # Issue #593: Freigabeschein verbrauchen, ggf. sperren
    _prüfe_wiederherstellung()   # Vor create_all – DB muss ggf. erst ersetzt werden
    Base.metadata.create_all(bind=engine)
    _run_migrations()
    try:
        _migrate_geheimnisse()   # Security-Audit F6: Klartext-Passwörter → Schlüsselbund
    except Exception as _e:
        logging.getLogger(__name__).warning("Passwörter nicht umgezogen: %s", _e)
    _migrate_kategorien()   # Fehlende Kategorien nachträglich eintragen
    _migrate_signaturen_sicher()   # Signaturen nachholen, Trigger IMMER anschliessend neu setzen
    db = SessionLocal()
    try:
        run_all_seeds(db)
        # Fällige Rechnungsvorlagen als Entwürfe anlegen (blockiert Startup nie)
        try:
            from api.wiederkehrend import pruefen_intern as _wi
            _wi(db)
        except Exception as _e:
            logging.getLogger(__name__).warning("Wiederkehrende Rechnungen: %s", _e)
        # Mahnwesen-Automatik (Abschnitt F, opt-in über automation_modus halb/voll) - blockiert Startup nie
        try:
            from api.mahnwesen import automatik_lauf as _ma
            _ma(db)
        except Exception as _e:
            logging.getLogger(__name__).warning("Mahnwesen-Automatik: %s", _e)
    finally:
        db.close()


@app.get("/health")
def health():
    from utils.app_version import app_version
    return {"status": "ok", "version": app_version()}


if __name__ == "__main__":
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser(description="RechnungsFee Backend")
    parser.add_argument("--port", type=int, default=8002)
    parser.add_argument("--selbsttest", action="store_true",
                        help="Bibliotheken im gebündelten Sidecar laden und beenden (Build-Prüfung)")
    parser.add_argument("--token-stdin", action="store_true",
                        help="Sitzungstoken als erste Zeile von stdin lesen (so startet Tauri den Sidecar)")
    args = parser.parse_args()
    if args.selbsttest:
        # Issue #493: PyInstaller packt Datendateien nur auf Anweisung mit - ein Import kann im
        # Sidecar scheitern, obwohl er im venv (und damit in allen Tests) funktioniert. Die
        # Buildskripte rufen das direkt nach dem Bauen auf und brechen bei Exit-Code 1 ab.
        import sys
        import traceback
        try:
            import fitz
            _doc = fitz.open()
            _doc.new_page()
            _doc.tobytes()
            import certifi
            assert Path(certifi.where()).exists(), "certifi-Bundle fehlt"
            import pypdf, pdfplumber, fpdf, facturx, segno, pytesseract, resvg_py  # noqa: F401
            # Migration 222: Branchenvorlagen sind Datendateien (--add-data vorlagen)
            from utils.branchen import lade_branchen
            assert lade_branchen(), "Branchenvorlagen fehlen"
            # Issue #663 Stufe 2: Normprüfung braucht saxonche, die factur-x-Regeln und vorlagen/xrechnung
            from utils import erechnung_norm
            _regeln = {b.regel for b in erechnung_norm.pruefen(erechnung_norm.SELBSTTEST_CII)}
            assert {"BR-06", "BR-DE-1"} <= _regeln, f"Normprüfung E-Rechnung unvollständig: {sorted(_regeln)[:5]}"
            print(f"[Selbsttest] ok (PyMuPDF {fitz.VersionBind}, {len(lade_branchen())} Branchenvorlagen, "
                  f"Normprüfung {len(_regeln)} Befunde)")
            sys.exit(0)
        except Exception:
            traceback.print_exc()
            print("[Selbsttest] FEHLER")
            sys.exit(1)
    if args.token_stdin:
        try:
            sitzungstoken.aus_stdin()
        except ValueError as e:
            print(f"[Start] {e}", file=sys.stderr)
            sys.exit(2)
    if sitzungstoken.ist_gebuendelt() and not sitzungstoken.pruefung_aktiv():
        # Ohne Token wäre die API für jeden lokalen Prozess offen – lieber gar nicht starten.
        print("[Start] Kein Sitzungstoken erhalten – Backend wird nur von RechnungsFee gestartet.",
              file=sys.stderr)
        sys.exit(2)
    if not sitzungstoken.pruefung_aktiv():
        logging.getLogger(__name__).warning(
            "Entwicklungsmodus ohne Sitzungstoken: API ohne Authentifizierung erreichbar "
            "(RECHNUNGSFEE_TOKEN setzen, um die Prüfung zu testen)."
        )
    uvicorn.run(app, host="127.0.0.1", port=args.port)
