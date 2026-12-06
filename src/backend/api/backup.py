import io
import re
import shutil
from datetime import date, datetime

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from database.connection import DB_PATH, APP_DATA_DIR
from utils import backup_metadata, backup_zip

router = APIRouter(prefix="/api/backup", tags=["backup"])


@router.get("/download")
def backup_download():
    """Vollständiges Backup als ZIP: WAL-sicherer DB-Snapshot + Uploads-Ordner + Manifest."""
    datum = date.today().strftime("%Y-%m-%d")
    filename = f"RechnungsFee-Backup-{datum}.zip"

    inhalt, manifest = backup_zip.erstelle_backup_zip(DB_PATH, APP_DATA_DIR, "manual")
    backup_zip.notiere_backup(APP_DATA_DIR, manifest, dateiname=filename, ort="download",
                              ziel=None, umfang="voll", groesse=len(inhalt))
    return StreamingResponse(
        io.BytesIO(inhalt),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _lies_verlauf() -> list[dict]:
    return backup_metadata.lies_verlauf(APP_DATA_DIR / "backups" / backup_metadata.VERLAUF_DATEI)


@router.get("/liste")
def backup_liste():
    """Lokale Snapshots (neueste zuerst), ergänzt um Art und Version aus dem Verlauf.

    Externe Backups und Downloads stehen nur im Verlauf, nicht in der Liste.
    """
    backups_dir = APP_DATA_DIR / "backups"
    if not backups_dir.exists():
        return []
    verlauf = _lies_verlauf()
    lokal = {e.get("dateiname"): e for e in verlauf if e.get("ort") == "lokal"}

    eintraege = []
    for f in backups_dir.glob("rechnungsfee_*.db"):
        try:
            teile = f.stem.split("_")  # rechnungsfee_20260613_143022
            ts = datetime.strptime(f"{teile[1]}_{teile[2]}", "%Y%m%d_%H%M%S").isoformat() if len(teile) >= 3 else None
        except (ValueError, IndexError):
            ts = None
        daten = lokal.get(f.name) or {}
        eintraege.append({
            "dateiname": f.name,
            "timestamp": ts,
            "groesse": f.stat().st_size,
            "backup_type": daten.get("backup_type"),
            "app_version": daten.get("app_version"),
        })
    eintraege.sort(key=lambda x: x["dateiname"], reverse=True)
    return eintraege


class LokalWiederherstellenBody(BaseModel):
    dateiname: str


@router.post("/wiederherstellen-lokal")
def backup_wiederherstellen_lokal(body: LokalWiederherstellenBody):
    """Kopiert einen lokalen DB-Snapshot als restore_pending.db – wird beim Neustart eingespielt."""
    # Security-Audit F8: Präfix + Endung allein ließen „rechnungsfee_\..\..\x.db“ durch
    # (Windows löst „..“ rein textuell auf) → exaktes Namensmuster aus _backup_datenbank()
    # und zusätzlich der aufgelöste Pfad muss direkt im backups-Ordner liegen.
    if not re.fullmatch(r"rechnungsfee_\d{8}_\d{6}\.db", body.dateiname):
        raise HTTPException(400, "Ungültiger Dateiname")
    backups_dir = (APP_DATA_DIR / "backups").resolve()
    backup_pfad = (backups_dir / body.dateiname).resolve()
    if backup_pfad.parent != backups_dir:
        raise HTTPException(400, "Ungültiger Dateiname")
    if not backup_pfad.exists():
        raise HTTPException(404, "Backup nicht gefunden")
    eintrag = next((e for e in reversed(_lies_verlauf())
                    if e.get("ort") == "lokal" and e.get("dateiname") == body.dateiname), None)
    erwartet = ((eintrag or {}).get("integrity") or {}).get("files", {}).get(body.dateiname)
    if erwartet and backup_zip.sha256_datei(backup_pfad) != erwartet:
        raise HTTPException(400, "Dieses Backup wurde verändert oder ist beschädigt und wird nicht eingespielt.")
    schema = backup_zip.lies_schema_version(backup_pfad)
    aktuell = backup_zip.lies_schema_version(DB_PATH)
    if schema is not None and aktuell is not None and schema > aktuell:
        raise HTTPException(400, "Dieses Backup stammt aus einer neueren Version. Aktualisiere RechnungsFee zuerst.")
    shutil.copy2(str(backup_pfad), str(APP_DATA_DIR / "restore_pending.db"))
    return {"ok": True, "neustart_erforderlich": True}
