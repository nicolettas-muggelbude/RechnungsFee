"""
Mail-Versand via SMTP – Rechnungen, Angebote, Proforma, Aufträge.
"""
import base64
import hashlib
import socket
import ssl
import smtplib
import logging
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.application import MIMEApplication
from email.mime.image import MIMEImage
from email.utils import formataddr, formatdate, make_msgid
from typing import Optional

import markdown as md
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database.connection import get_db, APP_DATA_DIR
from database.models import Unternehmen, Rechnung, DokumentenPaket
from utils.pdf_rechnung import generate_rechnung_pdf
from utils.pdf_rechnung_vorlage1 import generate_rechnung_pdf_vorlage1
from utils.zugferd import generate_zugferd_pdf, ist_oeffentlicher_auftraggeber
from utils import geheimnisse
from utils.mailfelder import MailEmpfaenger, ascii_rechnername, bereinige_mailfeld, ist_ascii, mail_adressen
from utils.pdf_kopie import speichere_original_pdf, lade_original_mit_kopie_stempel
from utils.signatur_bilder import bild_speichern, html_mit_eingebetteten_bildern, text_ohne_bilder
from utils.mail_tls import (
    MailTLSConfigurationError,
    certificate_verification_detail,
    create_mail_tls_context,
)

router = APIRouter(prefix="/api/mail", tags=["Mail"])
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class MailSendenRequest(BaseModel):
    an: str
    cc: Optional[str] = None
    bcc: Optional[str] = None  # Issue #720
    betreff: str
    text: str
    rechnung_id: Optional[int] = None
    dokumentenpaket_id: Optional[int] = None
    mahnung_id: Optional[int] = None
    # Datenauskunft nach Art. 15 DSGVO als Anhang (Issue #526)
    dsgvo_kunde_id: Optional[int] = None
    dsgvo_lieferant_id: Optional[int] = None
    # Bereits ausgegebenes Dokument: False = archiviertes Original unverändert erneut senden
    # statt mit KOPIE-Stempel (z. B. Kunde bittet nach dem Postversand um die Rechnung per Mail).
    # None = Einstellung unternehmen.kopien_kennzeichnen (Issue #682)
    als_kopie: Optional[bool] = None
    # Issue #701: Erinnerung an ein Angebot vor Ablauf (Angebot geht als Anhang mit, im Verlauf
    # als Erinnerung statt als erneuter Versand)
    erinnerung: bool = False


class TestMailRequest(BaseModel):
    an: str


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def pruefe_empfaenger(an: str, cc: Optional[str] = None, bcc: Optional[str] = None) -> MailEmpfaenger:
    """Issue #720: je Feld mehrere Adressen, durch Komma oder Semikolon getrennt. Vorher ging der
    ganze Feldinhalt als eine (ungültige) Empfängeradresse an den SMTP-Server."""
    try:
        ziel = MailEmpfaenger(an=mail_adressen(an), cc=mail_adressen(cc), bcc=mail_adressen(bcc))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if not ziel.an:
        raise HTTPException(400, "Bitte eine E-Mail-Adresse im Feld „An“ eintragen.")
    return ziel


def _smtp_einstellungen(db: Session) -> Unternehmen:
    u = db.query(Unternehmen).first()
    if not u or not u.smtp_aktiv:
        raise HTTPException(400, "SMTP nicht aktiviert")
    if not u.smtp_host or not u.smtp_user or not u.smtp_passwort:
        raise HTTPException(400, "SMTP-Einstellungen unvollständig (Host, Benutzer und Passwort erforderlich)")
    return u


def _pdf_bytes_fuer(rechnung_id: int, db: Session, als_kopie: bool = True) -> tuple[bytes, str, Optional[tuple[int, str]]]:
    """Gibt (pdf_bytes, dateiname, frisches_original) zurück. frisches_original ist
    (rechnung_id, rel_pfad) wenn hier ein neues Original-PDF erzeugt wurde, das noch NICHT
    als versendet markiert ist - der Aufrufer committed das erst nach erfolgreichem Versand
    (Issue #410: Ein fehlgeschlagener Sendeversuch, z.B. SMTP-Rate-Limit, markierte die
    Rechnung bisher trotzdem sofort als "ausgegeben" - ein erneuter, diesmal erfolgreicher
    Versandversuch bekam dadurch fälschlich den KOPIE-Stempel statt des echten Originals)."""
    r = db.query(Rechnung).filter(Rechnung.id == rechnung_id).first()
    if not r:
        raise HTTPException(404, "Dokument nicht gefunden")
    if r.import_quelle:
        raise HTTPException(409, "Extern erstellte bzw. importierte Rechnung: Versand ist gesperrt – maßgeblich ist das Original.")
    if r.typ == "eingang":
        # Issue #591: Eingangsrechnungen stammen vom Lieferanten - kein eigener Versand
        raise HTTPException(409, "Eingangsrechnungen werden nicht aus RechnungsFee versendet.")

    u = db.query(Unternehmen).first()
    unt_dict = {c.name: getattr(u, c.name) for c in u.__table__.columns} if u else {}

    _dok = getattr(r, "dokument_typ", "Rechnung") or "Rechnung"
    if _dok == "Auftrag":
        angebot = db.query(Rechnung).filter(
            Rechnung.auftrag_zu_angebot_id == rechnung_id,
            Rechnung.dokument_typ == "Angebot",
        ).first()
        r._quell_angebot_nr = angebot.rechnungsnummer if angebot else None

    # Netto- oder Bruttorechnung: entscheidet r.eingabemodus (Issue #332), nicht kunde.zugferd_aktiv
    # - sonst interpretiert das PDF den gespeicherten Einzelpreis falsch (siehe rechnungen.py).
    ist_netto = r.typ == "ausgang" and r.eingabemodus == "netto"
    # ZUGFeRD per Kunden-Schalter, nicht per Netto-Modus (Issue #534, siehe rechnungen.py)
    kunde_zugferd = (
        not r.ist_entwurf and r.typ == "ausgang" and _dok in ("Rechnung", "Abschlagsrechnung")
        and r.kunde is not None and bool(r.kunde.zugferd_aktiv)
        and u and (u.steuernummer or u.ust_idnr)
        # Issue #530: öffentlicher Auftraggeber – XML geht als eigene Datei mit, PDF = Sichtkopie
        and not ist_oeffentlicher_auftraggeber(r)
    )

    _ist_storno_mail = getattr(r, "storniert", False) and _dok == "Rechnung"
    # Dokumente ohne Original-Archivierung (Auftrag/Angebot/Proforma/Storno: beliebig oft sendbar)
    _kein_archiv = _dok in ("Auftrag", "Angebot", "Proforma") or _ist_storno_mail
    ist_gutschrift = _dok == "Gutschrift"
    gutschrift_erstattet = ist_gutschrift and str(getattr(r, "zahlungsstatus", "offen")) == "bezahlt"
    darf_archiviert = (
        not r.ist_entwurf
        and not _kein_archiv
        and (not ist_gutschrift or gutschrift_erstattet)
    )

    # Erneuter Versand ohne Kennzeichnung: archiviertes Original Byte für Byte (inkl. E-Rechnung)
    if darf_archiviert and r.original_pdf_pfad and not als_kopie:
        orig_pfad = APP_DATA_DIR / r.original_pdf_pfad
        if orig_pfad.exists():
            nr = (r.rechnungsnummer or str(r.id)).replace("/", "-").replace(" ", "_")
            return orig_pfad.read_bytes(), f"{_dok}_{nr}.pdf", None

    # Kopie: gespeichertes Original laden + Wasserzeichen
    if darf_archiviert and r.original_pdf_pfad:
        kopie_bytes = lade_original_mit_kopie_stempel(APP_DATA_DIR, r.original_pdf_pfad)
        if kopie_bytes:
            nr = (r.rechnungsnummer or str(r.id)).replace("/", "-").replace(" ", "_")
            return kopie_bytes, f"{_dok}_{nr}_Kopie.pdf", None

    pdf_bytes = None
    if kunde_zugferd:
        try:
            pdf_bytes = generate_zugferd_pdf(r, unt_dict, ist_netto=ist_netto)  # Vorlage aus unt_dict (#556)
        except Exception:
            pdf_bytes = None
    if pdf_bytes is not None:
        pass
    elif u and u.pdf_vorlage == 1:
        pdf_bytes = generate_rechnung_pdf_vorlage1(r, unt_dict, ist_entwurf=r.ist_entwurf, ist_netto=ist_netto)
    else:
        pdf_bytes = generate_rechnung_pdf(r, unt_dict, ist_entwurf=r.ist_entwurf, ist_netto=ist_netto)

    # Original-PDF auf Disk schreiben (deterministischer Dateiname, siehe speichere_original_pdf -
    # wiederholtes Schreiben vor einem erfolgreichen Versand ist harmlos, kein Problem bei Retries).
    # DB-Markierung "ausgegeben" erfolgt bewusst NICHT hier, sondern erst nach erfolgreichem
    # _sende() im Aufrufer (Issue #410).
    frisches_original = None
    if darf_archiviert and not r.original_pdf_pfad:
        rel_pfad = speichere_original_pdf(APP_DATA_DIR, r, pdf_bytes)
        frisches_original = (r.id, rel_pfad)

    nr = (r.rechnungsnummer or str(r.id)).replace("/", "-").replace(" ", "_")
    prefix = "Stornorechnung" if _ist_storno_mail else _dok
    return pdf_bytes, f"{prefix}_{nr}.pdf", frisches_original


def _build_message(
    u: Unternehmen,
    an: str,
    cc: Optional[str],
    betreff: str,
    text: str,
    attachments: list[tuple[bytes, str]],
) -> MIMEMultipart:
    msg = MIMEMultipart("mixed")
    # Issue #537: unsichtbare Zeichen (auch in schon gespeicherten Altwerten) entfernen; echte
    # Umlaute in der Adresse kann SMTP ohne SMTPUTF8 nicht übertragen → verständliche Meldung
    von_adresse = bereinige_mailfeld(u.smtp_von_adresse or u.smtp_user or "")
    if not ist_ascii(von_adresse):
        raise HTTPException(
            400,
            f"Die Absenderadresse „{von_adresse}“ enthält Sonderzeichen (z. B. Umlaute), die der "
            "SMTP-Versand nicht übertragen kann. Bitte unter Einstellungen → Unternehmen → E-Mail "
            "die Absenderadresse prüfen und ggf. neu eintippen.",
        )
    msg["From"] = formataddr((u.firmenname or "", von_adresse))
    msg["To"] = an
    if cc:
        msg["Cc"] = cc
    msg["Subject"] = betreff
    # Issue #596: setzte bisher erst der SMTP-Server - die Kopie im Ordner „Gesendet“ (IMAP)
    # braucht beides selbst, sonst zeigt das Mailprogramm dort kein Datum
    msg["Date"] = formatdate(localtime=True)
    # ohne Domain nähme make_msgid den Rechnernamen – der kann Umlaute haben (Issue #537)
    msg["Message-ID"] = make_msgid(domain=von_adresse.rpartition("@")[2] or ascii_rechnername())

    signatur_md = (u.mail_signatur or "").strip()

    # Plain-Text-Teil – ohne Verweise auf eingebettete Bilder (Issue #653)
    plain = text
    signatur_text = text_ohne_bilder(signatur_md) if signatur_md else ""
    if signatur_text:
        plain += f"\n\n--\n{signatur_text}"

    # HTML-Teil: Text-Body + Markdown-Signatur; Logo/Signaturbilder eingebettet (Issue #653)
    html_body = "<br>\n".join(text.replace("\r\n", "\n").split("\n"))
    sig_html = md.markdown(signatur_md) if signatur_md else ""
    sig_html, bilder = html_mit_eingebetteten_bildern(sig_html, u.logo_pfad)
    html = (
        "<!DOCTYPE html><html><body "
        'style="font-family:Arial,sans-serif;font-size:14px;color:#333;max-width:700px">'
        f"<p>{html_body}</p>"
    )
    if sig_html:
        html += (
            '<hr style="border:none;border-top:1px solid #ddd;margin:16px 0">'
            f'<div style="font-size:13px;color:#555">{sig_html}</div>'
        )
    html += "</body></html>"

    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(plain, "plain", "utf-8"))
    if bilder:
        # HTML und seine Bilder gehören zusammen (multipart/related), der Textteil bleibt ohne
        related = MIMEMultipart("related")
        related.attach(MIMEText(html, "html", "utf-8"))
        for daten, untertyp, cid in bilder:
            bild = MIMEImage(daten, _subtype=untertyp)
            bild["Content-ID"] = f"<{cid}>"
            bild["Content-Disposition"] = "inline"
            related.attach(bild)
        alt.attach(related)
    else:
        alt.attach(MIMEText(html, "html", "utf-8"))
    msg.attach(alt)

    for content, filename in attachments:
        part = MIMEApplication(content, Name=filename)
        part["Content-Disposition"] = f'attachment; filename="{filename}"'
        msg.attach(part)

    return msg


def _zertifikat_fingerprint(sock) -> str:
    der = sock.getpeercert(binary_form=True)
    return hashlib.sha256(der).hexdigest()


def _pruefe_gepinntes_zertifikat(u: Unternehmen, srv, db: Session) -> None:
    """Trust-on-First-Use (Issue #336): Bei der ersten Verbindung mit aktivem
    smtp_zertifikat_ignorieren wird der Fingerabdruck des präsentierten Zertifikats gespeichert.
    Jede weitere Verbindung muss GENAU dieses Zertifikat zeigen - andernfalls wird abgebrochen,
    BEVOR Zugangsdaten gesendet werden. So bleibt "einmal akzeptieren" auch wirklich sicher:
    ein späterer Man-in-the-Middle-Angriff mit einem anderen (auch selbstsignierten) Zertifikat
    wird erkannt und blockiert, statt wie bei bloßem CERT_NONE unbemerkt durchgelassen zu werden."""
    fp = _zertifikat_fingerprint(srv.sock)
    if not u.smtp_zertifikat_fingerprint:
        u.smtp_zertifikat_fingerprint = fp
        db.commit()
    elif fp != u.smtp_zertifikat_fingerprint:
        raise HTTPException(
            400,
            "Das Zertifikat des Mailservers hat sich geändert! Das kann eine legitime "
            "Zertifikatserneuerung sein - oder ein Angriff auf die Verbindung. Zur Sicherheit "
            "wurde der Versand abgebrochen, bevor Zugangsdaten gesendet wurden. Bitte in den "
            "SMTP-Einstellungen das neue Zertifikat bewusst zurücksetzen (nur wenn du dir "
            "sicher bist, dass die Änderung erwartet ist) und den Versand erneut versuchen.",
        )


def _smtp_login(srv: smtplib.SMTP, user: str, passwort: str) -> None:
    """Anmeldung – smtplib überträgt Benutzer/Passwort nur als ASCII. Enthält das Passwort
    Umlaute, €, § o. Ä., warf das einen UnicodeEncodeError (Issue #537: „Failed to fetch“).
    Dann AUTH PLAIN mit UTF-8 wie Thunderbird (RFC 4616 sieht UTF-8 vor)."""
    try:
        srv.login(user, passwort)
        return
    except UnicodeEncodeError:
        pass
    srv.ehlo_or_helo_if_needed()
    if not srv.has_extn("auth"):
        raise smtplib.SMTPNotSupportedError("Der Server bietet keine Anmeldung (AUTH) an.")
    token = base64.b64encode(f"\0{user}\0{passwort}".encode("utf-8")).decode("ascii")
    code, antwort = srv.docmd("AUTH", "PLAIN " + token)
    if code not in (235, 503):  # 503 = bereits angemeldet
        raise smtplib.SMTPAuthenticationError(code, antwort)


def _smtp_passwort(u: Unternehmen) -> str:
    """SMTP-Passwort aus Schlüsselbund bzw. verschlüsselter Ablage (Security-Audit F6)."""
    try:
        passwort = geheimnisse.passwort(u, "smtp_passwort")
    except geheimnisse.GeheimnisFehlt:
        passwort = None
    if not passwort:
        raise HTTPException(
            400,
            "SMTP-Passwort nicht gefunden (z. B. nach Wiederherstellung auf einem anderen Rechner). "
            "Bitte unter Einstellungen → Unternehmen → E-Mail neu eingeben.",
        )
    return passwort


def _sende(u: Unternehmen, msg: MIMEMultipart, empfaenger: list[str], db: Session) -> Optional[str]:
    """Versand per SMTP; wirft bei Fehlern HTTPException. Rückgabe: Hinweis, falls die Kopie im
    Ordner „Gesendet“ (IMAP, Issue #596) nicht abgelegt werden konnte – der Versand selbst hat
    dann trotzdem geklappt – oder falls der Server einzelne von mehreren Empfängern abgelehnt hat
    (Issue #720; diese werden aus der übergebenen Liste `empfaenger` entfernt)."""
    port = u.smtp_port or 587
    host = bereinige_mailfeld(u.smtp_host) or ""
    user = bereinige_mailfeld(u.smtp_user) or ""
    for feld, wert in (("SMTP-Server", host), ("SMTP-Benutzer", user)):
        if not ist_ascii(wert):
            raise HTTPException(
                400,
                f"{feld} „{wert}“ enthält Sonderzeichen (z. B. Umlaute), die SMTP nicht übertragen "
                "kann. Bitte unter Einstellungen → Unternehmen → E-Mail prüfen und ggf. neu eintippen.",
            )
    passwort = _smtp_passwort(u)
    try:
        ctx = create_mail_tls_context(public_cas=not u.smtp_zertifikat_ignorieren)
    except MailTLSConfigurationError as e:
        raise HTTPException(400, str(e)) from e
    if u.smtp_zertifikat_ignorieren:
        # Opt-in (Issue #336, z.B. TLS-Interception durch lokale Security-Software mit
        # selbstsigniertem Zertifikat) - die CA-Kettenprüfung entfällt, dafür übernimmt
        # _pruefe_gepinntes_zertifikat() unten die eigentliche Sicherheitsprüfung (TOFU-Pinning).
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    # EHLO-Name selbst setzen: smtplib nähme sonst den Rechnernamen, und ein Umlaut darin
    # (z. B. „Noël-PC“) ließ jeden Versand mit UnicodeEncodeError scheitern (Issue #537)
    rechnername = ascii_rechnername()
    try:
        if u.smtp_ssl:
            with smtplib.SMTP_SSL(host, port, local_hostname=rechnername, context=ctx, timeout=15) as srv:
                if u.smtp_zertifikat_ignorieren:
                    _pruefe_gepinntes_zertifikat(u, srv, db)
                _smtp_login(srv, user, passwort)
                abgelehnt = srv.sendmail(msg["From"], empfaenger, msg.as_string())
        else:
            with smtplib.SMTP(host, port, local_hostname=rechnername, timeout=15) as srv:
                srv.ehlo()
                srv.starttls(context=ctx)
                srv.ehlo()
                if u.smtp_zertifikat_ignorieren:
                    _pruefe_gepinntes_zertifikat(u, srv, db)
                _smtp_login(srv, user, passwort)
                abgelehnt = srv.sendmail(msg["From"], empfaenger, msg.as_string())
    except UnicodeEncodeError:
        # z. B. Empfängeradresse mit Umlaut – alles andere ist oben abgefangen. Mit Traceback
        # ins Log: bisher blieb backend.log hier leer, die Stelle war nicht zu ermitteln (#537)
        logger.warning("SMTP-Versand: Zeichen nicht als ASCII übertragbar", exc_info=True)
        raise HTTPException(
            400,
            "Die Mail enthält Zeichen, die der SMTP-Server nicht annimmt (z. B. einen Umlaut in der "
            "Empfänger- oder Absenderadresse). Bitte die Adressen prüfen und ggf. neu eintippen. "
            "Die genaue Stelle steht in der Protokolldatei backend.log.",
        )
    except smtplib.SMTPAuthenticationError:
        raise HTTPException(400, "SMTP-Authentifizierung fehlgeschlagen – Benutzer oder Passwort prüfen")
    except smtplib.SMTPConnectError:
        raise HTTPException(400, f"Verbindung zu {u.smtp_host}:{port} fehlgeschlagen")
    except smtplib.SMTPException as e:
        raise HTTPException(400, f"SMTP-Fehler: {e}")
    # Ab hier: technische OSError-Unterklassen, die von smtplib unverändert durchgereicht werden
    # (z.B. "[Error 11001] getaddrinfo failed" unter Windows) - für Fehlersuche unverständlich,
    # deshalb vor dem generischen OSError-Fallback in verständliche Meldungen übersetzt (Issue #336).
    # ssl.SSLCertVerificationError ist eine Unterklasse von ssl.SSLError, die wiederum eine
    # Unterklasse von OSError ist - muss deshalb vor den allgemeineren Fällen geprüft werden.
    except ssl.SSLCertVerificationError as e:
        raise HTTPException(400, certificate_verification_detail("SMTP", u.smtp_host, e))
    except ssl.SSLError as e:
        raise HTTPException(400, f"TLS/SSL-Fehler bei der Verbindung zu {u.smtp_host}:{port}: {e}")
    except socket.gaierror:
        raise HTTPException(
            400,
            f'SMTP-Server „{u.smtp_host}" konnte nicht gefunden werden. Bitte den Servernamen '
            "prüfen (z. B. smtp.gmail.com) sowie die Internetverbindung kontrollieren.",
        )
    except (TimeoutError, socket.timeout):
        raise HTTPException(
            400,
            f"Zeitüberschreitung bei der Verbindung zu {u.smtp_host}:{port}. Bitte Servername, "
            "Port und Firewall/Internetverbindung prüfen.",
        )
    except ConnectionRefusedError:
        raise HTTPException(
            400,
            f"Verbindung zu {u.smtp_host}:{port} wurde abgelehnt. Bitte den Port und die "
            "SSL/TLS-Einstellung prüfen (z. B. Port 465 mit SSL oder 587 mit STARTTLS).",
        )
    except OSError as e:
        raise HTTPException(400, f"Netzwerkfehler: {e}")

    # Issue #720: smtplib wirft nur, wenn ALLE Empfänger abgelehnt wurden
    hinweise: list[str] = []
    if isinstance(abgelehnt, dict) and abgelehnt:
        empfaenger[:] = [e for e in empfaenger if e not in abgelehnt]
        hinweise.append(f"Nicht zugestellt an {', '.join(abgelehnt)}: Der Mailserver hat die Adresse abgelehnt.")

    # Issue #596: Kopie im Ordner „Gesendet“ ablegen (Opt-in, IMAP mit den Zugangsdaten des
    # Mailversands) - Fehler dabei brechen den bereits erfolgten Versand nie ab
    if getattr(u, "gesendet_imap_aktiv", False):
        from utils.gesendet_ablage import lege_gesendet_ab
        hinweise.append(lege_gesendet_ab(u, msg.as_bytes(), user, passwort) or "")
    return " ".join(h for h in hinweise if h) or None


# ---------------------------------------------------------------------------
# Endpunkte
# ---------------------------------------------------------------------------

@router.post("/senden")
def mail_senden(req: MailSendenRequest, db: Session = Depends(get_db)):
    u = _smtp_einstellungen(db)
    ziel = pruefe_empfaenger(req.an, req.cc, req.bcc)  # vor dem Erzeugen von PDF und Mahnnummer

    attachments: list[tuple[bytes, str]] = []
    frisches_original: Optional[tuple[int, str]] = None

    from api.rechnungen import (
        XRECHNUNG_DOKUMENTTYPEN, kopien_kennzeichnen, vermerke_xrechnung_original, xrechnung_xml_fuer,
    )
    frisches_xml: Optional[str] = None
    war_ausgegeben = False   # Issue #596: Kopie oder Original im Verlauf
    if req.erinnerung:
        _dok = db.query(Rechnung).filter(Rechnung.id == req.rechnung_id).first() if req.rechnung_id else None
        if not _dok or _dok.dokument_typ != "Angebot" or _dok.ist_entwurf:
            raise HTTPException(422, "Erinnerungen gibt es nur für finalisierte Angebote.")
    if req.rechnung_id:
        _vorher = db.query(Rechnung).filter(Rechnung.id == req.rechnung_id).first()
        war_ausgegeben = bool(_vorher and (_vorher.ausgegeben or _vorher.original_pdf_pfad))
        als_kopie = req.als_kopie if req.als_kopie is not None else kopien_kennzeichnen(u)  # Issue #682
        pdf_bytes, dateiname, frisches_original = _pdf_bytes_fuer(req.rechnung_id, db, als_kopie=als_kopie)
        # Verlauf hält fest, was tatsächlich rausging: ohne Kopie-Kennzeichnung kein „Kopie“-Vermerk
        if not als_kopie and not dateiname.endswith("_Kopie.pdf"):
            war_ausgegeben = False
        # Issue #530: an öffentliche Auftraggeber geht die XRechnung-XML (das Original) zuerst mit
        r = db.query(Rechnung).filter(Rechnung.id == req.rechnung_id).first()
        if (r and ist_oeffentlicher_auftraggeber(r) and not r.ist_entwurf and r.typ == "ausgang"
                and r.dokument_typ in XRECHNUNG_DOKUMENTTYPEN and not r.storniert):
            xml_bytes, xml_name, frisches_xml = xrechnung_xml_fuer(r, db)
            attachments.append((xml_bytes, xml_name))
        attachments.append((pdf_bytes, dateiname))

    if req.mahnung_id:
        from database.models import Mahnung
        from api.mahnwesen import mahnung_pdf_bytes, sammle_mahnung_anhaenge
        mahnung = db.query(Mahnung).filter(Mahnung.id == req.mahnung_id).first()
        if not mahnung:
            raise HTTPException(404, "Mahnung nicht gefunden")
        pdf_bytes, dateiname = mahnung_pdf_bytes(db, mahnung)
        attachments.append((pdf_bytes, dateiname))
        # Issue #621: Entwürfe bekommen ihre Nummer erst hier - im Dialog stand dafür noch der
        # Platzhalter {mahnnummer}
        if mahnung.mahnnummer:
            req.betreff = req.betreff.replace("{mahnnummer}", mahnung.mahnnummer)
            req.text = req.text.replace("{mahnnummer}", mahnung.mahnnummer)
        # Konfigurierbare Zusatzanhänge je Mahnstufe (Rechnung/bisherige Mahnungen/Kontokorrent,
        # Migration 137) - gilt für manuellen wie automatischen Versand gleichermaßen, da beide
        # über diesen Endpunkt laufen.
        attachments.extend(sammle_mahnung_anhaenge(db, mahnung))

    if req.dsgvo_kunde_id:
        from api.kunden import dsgvo_pdf_kunde
        attachments.append(dsgvo_pdf_kunde(req.dsgvo_kunde_id, db))
    if req.dsgvo_lieferant_id:
        from api.lieferanten import dsgvo_pdf_lieferant
        attachments.append(dsgvo_pdf_lieferant(req.dsgvo_lieferant_id, db))

    if req.dokumentenpaket_id:
        paket =db.query(DokumentenPaket).filter(DokumentenPaket.id == req.dokumentenpaket_id).first()
        if paket:
            for eintrag in sorted(paket.dateien, key=lambda e: e.sort_order):
                pfad = APP_DATA_DIR / "uploads" / eintrag.beleg.dateiname
                if pfad.exists():
                    attachments.append((pfad.read_bytes(), eintrag.bezeichnung or eintrag.beleg.original_name or eintrag.beleg.dateiname))

    empfaenger = ziel.alle
    msg = _build_message(u, ziel.an_text, ziel.cc_text, req.betreff, req.text, attachments)
    hinweis = _sende(u, msg, empfaenger, db)

    # Erst nach erfolgreichem Versand als ausgegeben markieren (Issue #410) - _sende() wirft bei
    # jedem Fehler eine HTTPException, der Code hier wird dann nicht erreicht.
    if frisches_original:
        rid, rel_pfad = frisches_original
        r = db.query(Rechnung).filter(Rechnung.id == rid).first()
        r.original_pdf_pfad = rel_pfad
        r.ausgegeben = True
        r.ausgegeben_am = datetime.now()
        db.commit()
    if frisches_xml:
        r = db.query(Rechnung).filter(Rechnung.id == req.rechnung_id).first()
        vermerke_xrechnung_original(r, frisches_xml)
        db.commit()

    # Issue #596: Versand im Dokumentverlauf festhalten (nur hier steht fest, dass er klappte)
    from utils.dokument_verlauf import protokolliere, protokolliere_mahnung
    an = ziel.verlauf_text(empfaenger)
    if req.rechnung_id:
        r = db.query(Rechnung).filter(Rechnung.id == req.rechnung_id).first()
        if r and req.erinnerung:
            protokolliere(db, art="erinnerung_gesendet", kanal="smtp", rechnung=r,
                          empfaenger=an, betreff=req.betreff)
        elif r:
            protokolliere(db, art="mail_gesendet", kanal="smtp", rechnung=r,
                          kopie=war_ausgegeben, empfaenger=an, betreff=req.betreff)
    if req.mahnung_id:
        protokolliere_mahnung(db, mahnung, art="mahnung_gesendet", kanal="smtp",
                              empfaenger=an, betreff=req.betreff)
    db.commit()

    return {"ok": True, "hinweis": hinweis}


@router.post("/signatur-bild")
async def signatur_bild_hochladen(file: UploadFile = File(...)):
    """Issue #653: Bild für die Mail-Signatur – wird verkleinert unter uploads/signatur/ abgelegt
    und beim SMTP-Versand eingebettet. Liefert den Markdown-Verweis zum Einfügen. Nicht mehr
    verwendete Bilder räumt das Speichern der Signatur auf."""
    try:
        name = bild_speichern(await file.read(), file.filename or "bild")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    alt = name.rsplit(".", 1)[0]
    return {"name": name, "markdown": f"![{alt}](bild:{name})"}


@router.get("/signatur-bild/{name}")
def signatur_bild_anzeigen(name: str):
    """Issue #653: Signaturbild für die Vorschau in den Einstellungen (nur Dateien aus uploads/signatur/)."""
    from fastapi.responses import FileResponse
    from utils.signatur_bilder import bild_datei
    pfad = bild_datei(name)
    if pfad is None:
        raise HTTPException(status_code=404, detail="Bild nicht gefunden.")
    return FileResponse(str(pfad), media_type="image/jpeg" if pfad.suffix == ".jpg" else "image/png")


@router.post("/test")
def test_mail(req: TestMailRequest, db: Session = Depends(get_db)):
    u = _smtp_einstellungen(db)
    msg = _build_message(
        u, req.an, None,
        "RechnungsFee – SMTP-Test",
        "Diese Nachricht bestätigt, dass dein SMTP-Versand funktioniert.",
        [],
    )
    hinweis = _sende(u, msg, [req.an], db)
    return {"ok": True, "hinweis": hinweis}
