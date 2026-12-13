"""
Issue #647 Stufe 1: einmalige Übernahme der Stammdaten aus helloCash.

Artikel, Dienstleistungen und Kunden aus helloCash werden mit RechnungsFee abgeglichen und
verknüpft (Tabelle `hellocash_verknuepfungen`, Grundlage für Stufe 2). Reihenfolge je Datensatz:

1. schon verknüpft → nichts tun (RechnungsFee ist ab der Übernahme führend, auch für den Bestand)
2. vorhandenen Datensatz eindeutig erkennen → nur verknüpfen, Stammdaten bleiben unverändert
   - Artikel: Artikelcode oder EAN = Artikelcode/Artikelnummer, sonst gleiche Bezeichnung
   - Dienstleistung: EAN = Artikelcode, sonst gleiche Bezeichnung
   - Kunde: gleiche E-Mail, sonst gleicher Firmenname bzw. Vor- und Nachname
3. sonst neu anlegen

Mehrdeutige Treffer werden übersprungen statt geraten. Lagerbestände (nur mit Lagerführung im
Unternehmen und bei Artikeln, deren Bestand helloCash führt) gelten als Anfangsbestand: bei neuen
Artikeln direkt, bei neu verknüpften als Bestandskorrektur im Artikel-Verlauf.

Die Funktion committet nicht. Der Endpunkt nutzt das für die Vorschau (gleicher Lauf, danach
rollback).
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from database.models import (
    Artikel, ArtikelGruppe, HelloCashVerknuepfung, Kunde, Lagerbewegung, Unternehmen, UstSatz,
)

ANREDEN = {"herr": "herr", "mr": "herr", "mr.": "herr", "frau": "frau", "mrs": "frau", "mrs.": "frau",
           "ms": "frau", "ms.": "frau"}
EINHEITEN = {"piece": "Stück", "pieces": "Stück", "stk": "Stück", "stk.": "Stück", "stück": "Stück",
             "hour": "Stunden", "hours": "Stunden", "std": "Stunden", "std.": "Stunden", "h": "Stunden"}


def _text(wert: Any) -> str:
    return str(wert).strip() if wert is not None else ""


def _zahl(wert: Any) -> Decimal | None:
    s = _text(wert).replace(",", ".")
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _einheit(wert: Any) -> str:
    s = _text(wert)
    return EINHEITEN.get(s.lower(), s[:50]) if s else "Stück"


class _Lauf:
    def __init__(self, db: Session, bestaende: bool):
        self.db = db
        self.unt = db.query(Unternehmen).first()
        self.kleinunternehmer = bool(self.unt and self.unt.ist_kleinunternehmer)
        self.lager = bool(self.unt and self.unt.lagerführung_aktiv)
        self.bestaende = bestaende and self.lager
        self.saetze = {Decimal(s.satz) for s in db.query(UstSatz).filter(UstSatz.ist_aktiv == True).all()}  # noqa: E712
        self.hinweise: list[str] = []
        if bestaende and not self.lager:
            self.hinweise.append(
                "Lagerbestände wurden nicht übernommen, weil die Lagerführung unter Funktionen ausgeschaltet ist.")

    # -- Verknüpfungen ----------------------------------------------------------------------
    def verknuepfung(self, bereich: str, hc_id: str) -> int | None:
        v = self.db.query(HelloCashVerknuepfung).filter_by(bereich=bereich, hellocash_id=hc_id).first()
        if not v:
            return None
        modell = Kunde if bereich == "kunde" else Artikel
        if self.db.get(modell, v.ziel_id) is None:   # Ziel gelöscht → Verknüpfung verwerfen
            self.db.delete(v)
            self.db.flush()
            return None
        return v.ziel_id

    def ziel_vergeben(self, bereich: str, ziel_id: int) -> bool:
        return self.db.query(HelloCashVerknuepfung).filter_by(bereich=bereich, ziel_id=ziel_id).first() is not None

    def verknuepfen(self, bereich: str, hc_id: str, ziel_id: int) -> None:
        self.db.add(HelloCashVerknuepfung(bereich=bereich, hellocash_id=hc_id, ziel_id=ziel_id))
        self.db.flush()

    def eindeutig(self, bereich: str, kandidaten: list, grund: str):
        """(ziel, grund) bei genau einem freien Treffer, ('mehrdeutig', grund) bei mehreren, sonst None."""
        if not kandidaten:
            return None
        if len(kandidaten) > 1:
            return "mehrdeutig", grund
        ziel = kandidaten[0]
        if self.ziel_vergeben(bereich, ziel.id):
            return "vergeben", grund
        return ziel, grund

    # -- Hilfen Artikel ---------------------------------------------------------------------
    def gruppe(self, typ: str, name: str) -> int | None:
        name = name.strip()[:100]
        if not name:
            return None
        g = self.db.query(ArtikelGruppe).filter_by(typ=typ, name=name).first()
        if not g:
            g = ArtikelGruppe(typ=typ, name=name, aktiv=True)
            self.db.add(g)
            self.db.flush()
        return g.id

    def anfangsbestand(self, artikel: Artikel, hc: dict, zeile: dict) -> None:
        """Bestand aus helloCash bei einem gerade verknüpften Artikel als Korrektur buchen."""
        if not self.bestaende or str(hc.get("article_stockStatus", "1")) == "2":
            return
        neu = _zahl(hc.get("article_stock"))
        if neu is None:
            return
        alt = Decimal(artikel.bestand_aktuell or 0)
        artikel.lager_aktiv = True
        if neu != alt:
            artikel.bestand_aktuell = neu
            self.db.add(Lagerbewegung(artikel_id=artikel.id, rechnung_id=None, menge=neu - alt,
                                      art="korrektur", kommentar="Anfangsbestand aus helloCash"))
            zeile["bestand_alt"] = str(alt)
            zeile["bestand_neu"] = str(neu)


def _zeile(hc_id: str, name: str, aktion: str, grund: str = "", ziel=None) -> dict:
    z = {"hellocash_id": hc_id, "name": name, "aktion": aktion, "grund": grund,
         "ziel_id": None, "ziel_nummer": None}
    if ziel is not None:
        z["ziel_id"] = ziel.id
        z["ziel_nummer"] = getattr(ziel, "artikelnummer", None) or getattr(ziel, "kundennummer", None)
    return z


def _treffer_auswerten(lauf: _Lauf, bereich: str, hc_id: str, name: str, treffer) -> dict | None:
    """Gemeinsame Auswertung von eindeutig(): verknüpfen oder überspringen. None = kein Treffer."""
    if treffer is None:
        return None
    ziel, grund = treffer
    if ziel == "mehrdeutig":
        return _zeile(hc_id, name, "uebersprungen", f"mehrere Einträge mit {grund} gefunden")
    if ziel == "vergeben":
        return _zeile(hc_id, name, "uebersprungen", f"Eintrag mit {grund} ist schon mit einem anderen helloCash-Eintrag verknüpft")
    lauf.verknuepfen(bereich, hc_id, ziel.id)
    return _zeile(hc_id, name, "verknuepfen", grund, ziel)


def _artikel_treffer(lauf: _Lauf, typ: str, codes: list[str], name: str):
    q = lauf.db.query(Artikel).filter(Artikel.aktiv == True, Artikel.typ == typ)  # noqa: E712
    for code in codes:
        if not code:
            continue
        c = code.lower()
        kandidaten = q.filter((func.lower(Artikel.artikelcode) == c) | (func.lower(Artikel.artikelnummer) == c)).all()
        if kandidaten:
            return lauf.eindeutig(typ, kandidaten, f"Code {code}")
    if name:
        kandidaten = q.filter(func.lower(Artikel.bezeichnung) == name.lower()).all()
        if kandidaten:
            return lauf.eindeutig(typ, kandidaten, "gleicher Bezeichnung")
    return None


def _neuer_artikel(lauf: _Lauf, typ: str, *, name: str, satz: Decimal, brutto: Decimal, ek_netto,
                   code: str, beschreibung: str, einheit: str, gruppe_id) -> Artikel:
    from api.artikel import _berechne_preise, _naechste_artikelnummer
    vk_brutto, vk_netto, ek_brutto = _berechne_preise(brutto, None, "brutto", ek_netto, satz, False,
                                                      lauf.kleinunternehmer)
    a = Artikel(artikelnummer=_naechste_artikelnummer(lauf.db), typ=typ, bezeichnung=name[:200],
                einheit=einheit, steuersatz=satz, vk_brutto=vk_brutto, vk_netto=vk_netto, vk_eingabe="brutto",
                ek_netto=ek_netto, ek_brutto=ek_brutto, artikelcode=code[:100] or None,
                beschreibung=beschreibung or None, gruppe_id=gruppe_id, aktiv=True)
    lauf.db.add(a)
    lauf.db.flush()
    return a


def _satz_pruefen(lauf: _Lauf, wert: Any) -> tuple[Decimal | None, str]:
    satz = _zahl(wert)
    if satz is None:
        satz = Decimal("19")
    satz = satz.quantize(Decimal("0.01"))
    if satz not in lauf.saetze:
        return None, f"Steuersatz {format(satz.normalize(), 'f').replace('.', ',')} % ist unter MwSt.-Sätze nicht eingerichtet"
    return satz, ""


def _artikel_uebernehmen(lauf: _Lauf, liste: list[dict], kategorien: dict[str, str]) -> list[dict]:
    zeilen = []
    for hc in liste:
        hc_id = _text(hc.get("article_id"))
        name = _text(hc.get("article_name"))
        if not hc_id or not name:
            zeilen.append(_zeile(hc_id, name or "(ohne Namen)", "uebersprungen", "ohne ID oder Namen"))
            continue
        ziel_id = lauf.verknuepfung("artikel", hc_id)
        if ziel_id:
            zeilen.append(_zeile(hc_id, name, "verknuepft", "", lauf.db.get(Artikel, ziel_id)))
            continue
        code, ean = _text(hc.get("article_code")), _text(hc.get("article_eanCode"))
        z = _treffer_auswerten(lauf, "artikel", hc_id, name, _artikel_treffer(lauf, "artikel", [code, ean], name))
        if z:
            if z["aktion"] == "verknuepfen":
                lauf.anfangsbestand(lauf.db.get(Artikel, z["ziel_id"]), hc, z)
            zeilen.append(z)
            continue
        satz, fehler = _satz_pruefen(lauf, hc.get("article_taxRate"))
        if fehler:
            zeilen.append(_zeile(hc_id, name, "uebersprungen", fehler))
            continue
        ek = _zahl(hc.get("article_net_purchasePrice") or hc.get("article_net_purchacePrice"))
        a = _neuer_artikel(
            lauf, "artikel", name=name, satz=satz, brutto=_zahl(hc.get("article_gross_sellingPrice")) or Decimal("0"),
            ek_netto=ek.quantize(Decimal("0.01")) if ek else None, code=code or ean,
            beschreibung=_text(hc.get("article_comment")), einheit=_einheit(hc.get("article_unit")),
            gruppe_id=lauf.gruppe("artikel", kategorien.get(_text(hc.get("article_category_id")), "")),
        )
        z = _zeile(hc_id, name, "neu", "", a)
        if lauf.bestaende and str(hc.get("article_stockStatus", "1")) != "2":
            bestand = _zahl(hc.get("article_stock"))
            a.lager_aktiv = True
            a.bestand_aktuell = bestand or Decimal("0")
            a.mindestbestand = _zahl(hc.get("article_minStock")) or Decimal("0")
            a.minusbestand_erlaubt = str(hc.get("article_negativeStock")).lower() in ("true", "1")
            z["bestand_neu"] = str(a.bestand_aktuell)
        lauf.verknuepfen("artikel", hc_id, a.id)
        zeilen.append(z)
    return zeilen


def _dienstleistungen_uebernehmen(lauf: _Lauf, liste: list[dict]) -> list[dict]:
    zeilen = []
    for hc in liste:
        hc_id = _text(hc.get("service_id"))
        name = _text(hc.get("service_name"))
        if not hc_id or not name:
            zeilen.append(_zeile(hc_id, name or "(ohne Namen)", "uebersprungen", "ohne ID oder Namen"))
            continue
        ziel_id = lauf.verknuepfung("dienstleistung", hc_id)
        if ziel_id:
            zeilen.append(_zeile(hc_id, name, "verknuepft", "", lauf.db.get(Artikel, ziel_id)))
            continue
        ean = _text(hc.get("service_eanCode"))
        z = _treffer_auswerten(lauf, "dienstleistung", hc_id, name,
                               _artikel_treffer(lauf, "dienstleistung", [ean], name))
        if z:
            zeilen.append(z)
            continue
        satz, fehler = _satz_pruefen(lauf, hc.get("service_taxRate"))
        if fehler:
            zeilen.append(_zeile(hc_id, name, "uebersprungen", fehler))
            continue
        a = _neuer_artikel(
            lauf, "dienstleistung", name=name, satz=satz,
            brutto=_zahl(hc.get("service_gross_sellingPrice")) or Decimal("0"), ek_netto=None, code=ean,
            beschreibung=_text(hc.get("service_comment")), einheit="Stück", gruppe_id=None,
        )
        lauf.verknuepfen("dienstleistung", hc_id, a.id)
        zeilen.append(_zeile(hc_id, name, "neu", "", a))
    return zeilen


def _kunde_treffer(lauf: _Lauf, email: str, firma: str, vorname: str, nachname: str):
    q = lauf.db.query(Kunde).filter(Kunde.aktiv == True)  # noqa: E712
    if email:
        kandidaten = q.filter(func.lower(Kunde.email) == email.lower()).all()
        if kandidaten:
            return lauf.eindeutig("kunde", kandidaten, f"E-Mail {email}")
    if firma:
        kandidaten = q.filter(func.lower(Kunde.firmenname) == firma.lower()).all()
        if kandidaten:
            return lauf.eindeutig("kunde", kandidaten, "gleichem Firmennamen")
    elif vorname and nachname:
        kandidaten = q.filter(func.lower(Kunde.vorname) == vorname.lower(),
                              func.lower(Kunde.nachname) == nachname.lower()).all()
        if kandidaten:
            return lauf.eindeutig("kunde", kandidaten, "gleichem Namen")
    return None


def nummernkreis_hinweis(db: Session) -> str | None:
    """helloCash zählt Kundennummern als reine Zahlen (1, 2, 3 …). Vergibt der eigene Nummernkreis
    ebenfalls reine Zahlen, bekäme ein neuer Kunde früher oder später eine schon übernommene Nummer."""
    from datetime import date

    from database.models import Nummernkreis
    from utils.belegnummer import belegnr_aus_format

    nk = db.query(Nummernkreis).filter(Nummernkreis.typ == "kunde").first()
    if not nk:
        return None
    naechste = belegnr_aus_format(nk.format, date.today(), nk.naechste_nr)
    if not naechste.isdigit():
        return None
    return (f"Dein Nummernkreis für Kunden vergibt reine Zahlen (nächste Nummer: {naechste}). "
            "helloCash-Kundennummern sind ebenfalls Zahlen. Damit neue Kunden keine übernommene Nummer "
            "bekommen, gib dem Nummernkreis unter Einstellungen → Nummernkreise ein Präfix, z. B. KD-####.")


def _kunden_uebernehmen(lauf: _Lauf, liste: list[dict]) -> list[dict]:
    from api.kunden import zugferd_automatisch
    from api.nummernkreise import naechste_nummer

    zeilen = []
    hinweis = nummernkreis_hinweis(lauf.db) if any(_text(hc.get("user_number")) for hc in liste) else None
    if hinweis:
        lauf.hinweise.append(hinweis)
    for hc in liste:
        hc_id = _text(hc.get("user_id"))
        firma, vorname, nachname = (_text(hc.get(k)) for k in ("user_company", "user_firstname", "user_surname"))
        name = firma or " ".join(t for t in (vorname, nachname) if t)
        if not hc_id or not name:
            zeilen.append(_zeile(hc_id, name or "(ohne Namen)", "uebersprungen", "ohne ID oder Namen"))
            continue
        ziel_id = lauf.verknuepfung("kunde", hc_id)
        if ziel_id:
            zeilen.append(_zeile(hc_id, name, "verknuepft", "", lauf.db.get(Kunde, ziel_id)))
            continue
        email = _text(hc.get("user_email"))
        hc_nr = _text(hc.get("user_number"))
        z = _treffer_auswerten(lauf, "kunde", hc_id, name, _kunde_treffer(lauf, email, firma, vorname, nachname))
        if z:
            if z["aktion"] == "verknuepfen" and hc_nr and z["ziel_nummer"] != hc_nr:
                # Vorhandene Kundennummer bleibt (steht schon auf Rechnungen), nur sichtbar machen
                z["grund"] += f" · Kundennummer bleibt {z['ziel_nummer'] or '–'} (in helloCash {hc_nr})"
            zeilen.append(z)
            continue
        # Kundennummer aus helloCash übernehmen, sonst hätte der Kunde zwei Nummern. Ist sie in
        # RechnungsFee schon vergeben, lieber überspringen als eine zweite Nummer erfinden.
        if hc_nr and lauf.db.query(Kunde).filter(Kunde.kundennummer == hc_nr).first():
            zeilen.append(_zeile(hc_id, name, "uebersprungen",
                                 f"Kundennummer {hc_nr} ist in RechnungsFee schon an einen anderen Kunden vergeben"))
            continue
        ust_idnr = _text(hc.get("user_uidNumber")) or None
        k = Kunde(
            firmenname=firma[:200] or None, vorname=vorname[:100] or None, nachname=nachname[:100] or None,
            anrede=ANREDEN.get(_text(hc.get("user_salutation")).lower()),
            strasse=_text(hc.get("user_street")) or None, hausnummer=_text(hc.get("user_houseNumber")) or None,
            plz=_text(hc.get("user_postalCode")) or None, ort=_text(hc.get("user_city")) or None,
            land=(_text(hc.get("user_country")) or "DE").upper()[:2],
            email=email or None, telefon=_text(hc.get("user_phoneNumber")) or None, ust_idnr=ust_idnr,
            notizen=_text(hc.get("user_notes")) or None,
            zugferd_aktiv=bool(zugferd_automatisch(firma or None, ust_idnr)),
            kundennummer=hc_nr[:50] or naechste_nummer("kunde", lauf.db),
        )
        for _ in range(10):
            kandidat = naechste_nummer("debitor", lauf.db)
            if not kandidat or not lauf.db.query(Kunde).filter(Kunde.debitor_nr == kandidat).first():
                k.debitor_nr = kandidat
                break
        lauf.db.add(k)
        lauf.db.flush()
        lauf.verknuepfen("kunde", hc_id, k.id)
        zeilen.append(_zeile(hc_id, name, "neu", "", k))
    return zeilen


def uebernehmen(db: Session, *, artikel: list[dict] | None, dienstleistungen: list[dict] | None,
                kunden: list[dict] | None, kategorien: dict[str, str] | None = None,
                bestaende: bool = True) -> dict:
    """Führt den Abgleich aus (ohne commit). None = Bereich nicht gewählt."""
    lauf = _Lauf(db, bestaende)
    ergebnis: dict[str, Any] = {"artikel": [], "dienstleistungen": [], "kunden": []}
    if artikel is not None:
        ergebnis["artikel"] = _artikel_uebernehmen(lauf, artikel, kategorien or {})
    if dienstleistungen is not None:
        ergebnis["dienstleistungen"] = _dienstleistungen_uebernehmen(lauf, dienstleistungen)
    if kunden is not None:
        ergebnis["kunden"] = _kunden_uebernehmen(lauf, kunden)
    ergebnis["hinweise"] = lauf.hinweise
    return ergebnis
