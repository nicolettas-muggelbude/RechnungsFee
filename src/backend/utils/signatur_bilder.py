"""Issue #653: Bilder in der Mail-Signatur (SMTP-Versand).

In der Markdown-Signatur stehen zwei besondere Bildverweise:
- `![Firmenlogo](logo)`        – das unter Firma hinterlegte Logo
- `![Name](bild:datei.png)`   – ein über „Bild“ hochgeladenes Bild aus uploads/signatur/

Beim Versand werden sie in die Mail eingebettet (multipart/related, cid:), damit der Empfänger sie
ohne Nachladen sieht. Gelesen werden nur das Logo und Dateien aus uploads/signatur/ – nie ein
beliebiger Pfad aus dem Text. Bilder aus dem Netz (`https://…`) bleiben unverändert.
"""
from __future__ import annotations

import io
import re
import uuid
from pathlib import Path

from database.connection import APP_DATA_DIR

MAX_BYTES = 2 * 1024 * 1024
MAX_BREITE = 600          # px, hochgeladene Bilder
LOGO_HOEHE = 120          # px (doppelte Auflösung, angezeigt mit 60 px)
_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,60}\.(png|jpg)$")
# Markdown-Bildverweis auf Logo oder hochgeladenes Bild
BILD_MD_RE = re.compile(r"!\[([^\]]*)\]\((logo|bild:[A-Za-z0-9_.-]+)\)")
# dasselbe im HTML, das python-markdown daraus macht
_BILD_HTML_RE = re.compile(r'<img([^>]*?)src="(logo|bild:[A-Za-z0-9_.-]+)"([^>]*)>')


def signatur_ordner() -> Path:
    return APP_DATA_DIR / "uploads" / "signatur"


def bild_datei(name: str) -> Path | None:
    if not _NAME_RE.match(name):
        return None
    pfad = signatur_ordner() / name
    return pfad if pfad.is_file() else None


def _bildtyp(daten: bytes) -> str | None:
    if daten[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if daten[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if daten[:4] == b"RIFF" and daten[8:12] == b"WEBP":
        return "webp"
    if daten[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    kopf = daten[:512].lstrip()
    if kopf.startswith(b"<?xml") or kopf.startswith(b"<svg"):
        return "svg"
    return None


def bild_speichern(daten: bytes, original_name: str) -> str:
    """Prüft, verkleinert und speichert ein Signaturbild als PNG (bzw. JPEG bei Fotos).
    Gibt den Dateinamen zurück. ValueError bei ungültigen Daten."""
    if len(daten) > MAX_BYTES:
        raise ValueError("Das Bild darf höchstens 2 MB groß sein.")
    typ = _bildtyp(daten)
    if typ is None:
        raise ValueError("Nur PNG, JPEG, GIF, WEBP und SVG sind erlaubt.")
    if typ == "svg":
        import resvg_py
        from api.unternehmen import _svg_ohne_ungueltige_groesse
        try:
            daten = bytes(resvg_py.svg_to_bytes(svg_string=_svg_ohne_ungueltige_groesse(daten.decode("utf-8"))))
        except Exception as e:
            raise ValueError(f"SVG-Umwandlung fehlgeschlagen: {e}") from e
        typ = "png"
    from PIL import Image
    try:
        bild = Image.open(io.BytesIO(daten))
        bild.load()
    except Exception as e:
        raise ValueError("Das Bild lässt sich nicht lesen.") from e
    if bild.width > MAX_BREITE:
        bild = bild.resize((MAX_BREITE, round(bild.height * MAX_BREITE / bild.width)), Image.LANCZOS)
    als_jpeg = typ == "jpeg"
    stamm = re.sub(r"[^A-Za-z0-9_-]+", "-", Path(original_name or "bild").stem).strip("-")[:40] or "bild"
    endung = "jpg" if als_jpeg else "png"
    ordner = signatur_ordner()
    ordner.mkdir(parents=True, exist_ok=True)
    name = f"{stamm}.{endung}"
    while (ordner / name).exists():
        name = f"{stamm}-{uuid.uuid4().hex[:6]}.{endung}"
    puffer = io.BytesIO()
    if als_jpeg:
        bild.convert("RGB").save(puffer, "JPEG", quality=88)
    else:
        bild.save(puffer, "PNG", optimize=True)
    (ordner / name).write_bytes(puffer.getvalue())
    return name


def _logo_png(logo_pfad: str | None) -> bytes | None:
    from utils.logo import logo_datei
    pfad = logo_datei(logo_pfad)
    if not pfad:
        return None
    from PIL import Image
    try:
        bild = Image.open(pfad)
        bild.load()
    except Exception:
        return None
    if bild.height > LOGO_HOEHE:
        bild = bild.resize((round(bild.width * LOGO_HOEHE / bild.height), LOGO_HOEHE), Image.LANCZOS)
    puffer = io.BytesIO()
    bild.save(puffer, "PNG", optimize=True)  # WEBP zeigen viele Mailprogramme nicht an
    return puffer.getvalue()


def text_ohne_bilder(signatur_md: str) -> str:
    """Für den reinen Textteil: Verweise auf Logo/Signaturbilder entfernen."""
    text = BILD_MD_RE.sub("", signatur_md)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def html_mit_eingebetteten_bildern(sig_html: str, logo_pfad: str | None) -> tuple[str, list[tuple[bytes, str, str]]]:
    """Ersetzt die besonderen Bildverweise durch cid:-Adressen. Gibt das HTML und die Bilder
    (Daten, Untertyp, Content-ID) zurück. Fehlt ein Bild (Logo gelöscht, Datei weg), entfällt
    der Verweis ohne Fehler."""
    bilder: dict[str, tuple[bytes, str, str]] = {}

    def ersetze(m: re.Match) -> str:
        ref = m.group(2)
        if ref not in bilder:
            if ref == "logo":
                daten, untertyp = _logo_png(logo_pfad), "png"
            else:
                pfad = bild_datei(ref.removeprefix("bild:"))
                daten = pfad.read_bytes() if pfad else None
                untertyp = "jpeg" if pfad and pfad.suffix == ".jpg" else "png"
            if daten is None:
                return ""
            bilder[ref] = (daten, untertyp, f"{uuid.uuid4().hex}@rechnungsfee")
        cid = bilder[ref][2]
        stil = ' style="max-height:60px;height:60px;width:auto"' if ref == "logo" else ' style="max-width:100%"'
        rest = m.group(3).rstrip().removesuffix("/").rstrip()  # python-markdown schließt mit " />"
        return f'<img{m.group(1)}src="cid:{cid}"{rest}{stil} />'

    return _BILD_HTML_RE.sub(ersetze, sig_html), list(bilder.values())


def aufraeumen(signatur_md: str | None, schonfrist_s: int = 86400) -> int:
    """Hochgeladene Bilder entfernen, auf die die Signatur nicht mehr verweist (kein Datenmüll).
    Frisch hochgeladene Bilder (Schonfrist) bleiben: Sie stehen evtl. schon im Textfeld, das noch
    nicht gespeichert ist, während ein anderer Teil der Einstellungen gespeichert wird."""
    import time
    ordner = signatur_ordner()
    if not ordner.is_dir():
        return 0
    genutzt = {ref.removeprefix("bild:") for _, ref in BILD_MD_RE.findall(signatur_md or "")}
    grenze = time.time() - schonfrist_s
    entfernt = 0
    for datei in ordner.iterdir():
        if datei.is_file() and datei.name not in genutzt and datei.stat().st_mtime < grenze:
            datei.unlink(missing_ok=True)
            entfernt += 1
    return entfernt
