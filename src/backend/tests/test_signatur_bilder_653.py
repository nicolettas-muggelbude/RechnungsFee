"""Issue #653: Firmenlogo und eigene Bilder in der Mail-Signatur, beim SMTP-Versand eingebettet."""
import io
import os
import time
from pathlib import Path

import pytest
from PIL import Image

import api.mail as mail_mod
import utils.logo as logo_mod
import utils.signatur_bilder as sb
from database.models import Unternehmen


def _png(breite=800, hoehe=400) -> bytes:
    puffer = io.BytesIO()
    Image.new("RGB", (breite, hoehe), (200, 30, 30)).save(puffer, "PNG")
    return puffer.getvalue()


@pytest.fixture
def ordner(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(sb, "APP_DATA_DIR", tmp_path)
    monkeypatch.setattr(logo_mod, "APP_DATA_DIR", tmp_path)
    (tmp_path / "uploads").mkdir()
    (tmp_path / "uploads" / "logo.webp").write_bytes(b"")
    Image.new("RGB", (900, 300), (0, 0, 255)).save(tmp_path / "uploads" / "logo.webp", "WEBP")
    return tmp_path


def _teile(msg):
    return [(p.get_content_type(), p) for p in msg.walk()]


def test_bild_speichern_verkleinert_und_benennt(ordner):
    name = sb.bild_speichern(_png(), "Mein Siegel (2026).png")
    assert name == "Mein-Siegel-2026.png"
    with Image.open(sb.signatur_ordner() / name) as b:
        assert b.width == sb.MAX_BREITE
    assert sb.bild_speichern(_png(100, 50), "Mein Siegel (2026).png") != name  # kein Überschreiben
    for falsch in (b"kein bild", b"x" * (sb.MAX_BYTES + 1)):
        with pytest.raises(ValueError):
            sb.bild_speichern(falsch, "a.png")


def test_mail_bettet_logo_und_bild_ein(ordner):
    name = sb.bild_speichern(_png(), "siegel.png")
    u = Unternehmen(firmenname="Radwerk", smtp_von_adresse="info@radwerk.de", logo_pfad="uploads/logo.webp",
                    mail_signatur=f"**Radwerk**\n\n![Firmenlogo](logo)\n\n![siegel](bild:{name})\n\n"
                                  "![extern](https://example.org/x.png)")
    msg = mail_mod._build_message(u, "a@b.de", None, "Test", "Hallo", [])
    teile = _teile(msg)
    typen = [t for t, _ in teile]
    assert "multipart/related" in typen and typen.count("image/png") == 2
    html = next(p for t, p in teile if t == "text/html").get_payload(decode=True).decode()
    cids = [p["Content-ID"].strip("<>") for t, p in teile if t == "image/png"]
    for cid in cids:
        assert f'src="cid:{cid}"' in html
    assert 'src="logo"' not in html and "bild:" not in html
    assert "https://example.org/x.png" in html  # Bilder aus dem Netz unverändert
    # Logo als PNG verkleinert (WEBP zeigen viele Mailprogramme nicht an)
    logo = next(p for t, p in teile if t == "image/png" and p["Content-ID"].strip("<>") in html.split("Firmenlogo")[1][:200])
    with Image.open(io.BytesIO(logo.get_payload(decode=True))) as b:
        assert b.height == sb.LOGO_HOEHE
    plain = next(p for t, p in teile if t == "text/plain").get_payload(decode=True).decode()
    assert "logo)" not in plain and "bild:" not in plain and "**Radwerk**" in plain


def test_ohne_logo_und_ohne_datei_kein_fehler(ordner):
    u = Unternehmen(firmenname="F", smtp_von_adresse="a@b.de", logo_pfad=None,
                    mail_signatur="Gruß\n\n![Firmenlogo](logo) ![weg](bild:weg.png)")
    msg = mail_mod._build_message(u, "a@b.de", None, "T", "x", [])
    typen = [t for t, _ in _teile(msg)]
    assert "multipart/related" not in typen and "image/png" not in typen
    html = next(p for t, p in _teile(msg) if t == "text/html").get_payload(decode=True).decode()
    assert "<img" not in html


def test_ohne_bilder_unveraendert(ordner):
    u = Unternehmen(firmenname="F", smtp_von_adresse="a@b.de", mail_signatur="**Gruß**")
    typen = [t for t, _ in _teile(mail_mod._build_message(u, "a@b.de", None, "T", "x", []))]
    assert typen == ["multipart/mixed", "multipart/alternative", "text/plain", "text/html"]


def test_aufraeumen_nur_alte_ungenutzte(ordner):
    genutzt = sb.bild_speichern(_png(), "genutzt.png")
    alt = sb.bild_speichern(_png(), "alt.png")
    frisch = sb.bild_speichern(_png(), "frisch.png")
    vor_zwei_tagen = time.time() - 2 * 86400
    for n in (genutzt, alt):
        os.utime(sb.signatur_ordner() / n, (vor_zwei_tagen, vor_zwei_tagen))
    assert sb.aufraeumen(f"![g](bild:{genutzt})") == 1
    rest = {p.name for p in sb.signatur_ordner().iterdir()}
    assert rest == {genutzt, frisch}
