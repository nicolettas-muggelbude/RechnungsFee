"""
Mail-Zugangsdaten bereinigen (Issue #537).

Beim Kopieren aus Webmailern/Hosting-Panels rutschen oft unsichtbare Zeichen mit (geschütztes
Leerzeichen, Zero-Width-Space, BOM). In Host, Benutzer oder Absenderadresse führen sie zu einem
UnicodeEncodeError, weil SMTP/IMAP dort nur ASCII übertragen – vorher als „Failed to fetch“
sichtbar. Passwörter werden bewusst NICHT angefasst (Sonderzeichen sind dort legitim).
"""
import re
from dataclasses import dataclass

_UNSICHTBAR = dict.fromkeys(map(ord, " ​‌‍⁠﻿  "), None)


def bereinige_mailfeld(wert: str | None) -> str | None:
    if wert is None:
        return None
    return wert.translate(_UNSICHTBAR).strip()


def ist_ascii(wert: str | None) -> bool:
    return (wert or "").isascii()


def ascii_rechnername(name: str | None = None) -> str:
    """Name des eigenen Rechners für EHLO und Message-ID, garantiert ASCII (Issue #537).

    smtplib schickt bei der Begrüßung von sich aus socket.getfqdn() und kann nur ASCII senden.
    Heißt der Windows-PC z. B. „Noël-PC“, scheiterte jeder Versand mit UnicodeEncodeError
    (IMAP war nicht betroffen). Umlaute → IDNA-Schreibweise (xn--…), sonst „localhost“."""
    import socket
    name = bereinige_mailfeld(name if name is not None else socket.getfqdn()) or ""
    if name and name.isascii():
        return name
    try:
        kodiert = name.encode("idna").decode("ascii")
        if kodiert:
            return kodiert
    except UnicodeError:
        pass
    return "localhost"


# Issue #720: „a@b.de“ oder „Name <a@b.de>“
_ADRESSE_RE = re.compile(r"(?:[^<>]*<)?([^\s<>@,;]+@[^\s<>@,;]+\.[^\s<>@,;]+?)>?")


def mail_adressen(text: str | None) -> list[str]:
    """Mehrere Mailadressen aus einem Feld, getrennt durch Komma, Semikolon oder Zeilenumbruch.
    ValueError mit verständlicher Meldung bei einer ungültigen Adresse."""
    ergebnis: list[str] = []
    for teil in re.split(r"[,;\r\n]+", text or ""):
        teil = (bereinige_mailfeld(teil) or "").strip()
        if not teil:
            continue
        treffer = _ADRESSE_RE.fullmatch(teil)
        if not treffer:
            raise ValueError(f"„{teil}“ ist keine gültige E-Mail-Adresse. Mehrere Adressen bitte mit Komma trennen.")
        if treffer.group(1).lower() not in (e.lower() for e in ergebnis):
            ergebnis.append(treffer.group(1))
    return ergebnis


@dataclass
class MailEmpfaenger:
    an: list[str]
    cc: list[str]
    bcc: list[str]

    @property
    def an_text(self) -> str:
        return ", ".join(self.an)

    @property
    def cc_text(self) -> str | None:
        return ", ".join(self.cc) or None

    @property
    def alle(self) -> list[str]:
        """Empfänger für den SMTP-Umschlag, jede Adresse einmal (BCC steht nur hier, nie im Kopf)."""
        return list({e.lower(): e for e in self.an + self.cc + self.bcc}.values())

    def verlauf_text(self, zugestellt: list[str]) -> str:
        """Für den Dokumentverlauf: tatsächlich angenommene Empfänger, BCC gekennzeichnet."""
        ok = {e.lower() for e in zugestellt}
        offen = [e for e in self.an + self.cc if e.lower() in ok]
        verdeckt = [e for e in self.bcc if e.lower() in ok]
        return ", ".join(offen) + (f" (BCC: {', '.join(verdeckt)})" if verdeckt else "")
