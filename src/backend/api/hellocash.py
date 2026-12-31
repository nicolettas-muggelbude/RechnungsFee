"""
Issue #647: helloCash-Kasse anbinden.

Stufe 1: Verbindungstest (Token prüfen, Zahlungsarten und Kassensaldo lesen). Der Abruf von
Bons und Kassenbuch folgt in Stufe 2.
"""
import itertools
import re
import threading
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import Artikel, HelloCashVerknuepfung, Unternehmen
from utils import geheimnisse, hellocash
from .schemas_rechnungen import RechnungCreate, RechnungspositionCreate

router = APIRouter(prefix="/api/hellocash", tags=["helloCash"])


class HelloCashZahlungsart(BaseModel):
    id: str
    name: str


class HelloCashTestErgebnis(BaseModel):
    zahlungsarten: list[HelloCashZahlungsart]
    kassensaldo: Optional[str] = None


def hellocash_token(db: Session) -> str:
    """Token aus dem Schlüsselbund – nur bei eingeschalteter Anbindung."""
    u = db.query(Unternehmen).first()
    if not u or not u.hellocash_aktiv:
        raise HTTPException(409, "Die helloCash-Anbindung ist nicht eingeschaltet.")
    if not u.hellocash_token:
        raise HTTPException(409, "Für helloCash ist noch kein Token hinterlegt.")
    try:
        token = geheimnisse.passwort(u, "hellocash_token")
    except geheimnisse.GeheimnisFehlt:
        token = None
    if not token:
        raise HTTPException(
            409, "Das helloCash-Token ist auf diesem Rechner nicht lesbar. Bitte unter Einstellungen neu eintragen.")
    return token


@router.post("/test", response_model=HelloCashTestErgebnis)
def verbindung_testen(db: Session = Depends(get_db)):
    """Prüft das Token und liefert die Zahlungsarten der Kasse (Grundlage der Zuordnung zu Konten)."""
    token = hellocash_token(db)
    try:
        arten = hellocash.zahlungsarten(token)
        saldo = hellocash.kassensaldo(token)
    except hellocash.HelloCashFehler as e:
        raise HTTPException(502, str(e)) from e
    return HelloCashTestErgebnis(zahlungsarten=[HelloCashZahlungsart(**a) for a in arten], kassensaldo=saldo)


# ── Geparkte Belege → Rechnungs-Entwurf ──────────────────────────────────────────────────────
# Für Rechnungen parkt man den Beleg an der Kasse (Zahlungsart „Rechnung“ in helloCash aus, damit
# nicht versehentlich eine Rechnung statt eines EC-Belegs entsteht). RechnungsFee übernimmt ihn als
# Entwurf ohne Kunde (geparkte Belege haben keinen), danach wird er in helloCash verworfen.
# Übernommene merkt sich hellocash_verknuepfungen (bereich "geparkt" → rechnungen.id).

GEPARKT_GRUND = "In RechnungsFee als Rechnungsentwurf übernommen"


class HelloCashMitarbeiter(BaseModel):
    id: str
    name: str


class HelloCashGeparkterBeleg(BaseModel):
    id: str
    name: str
    positionen: int
    brutto: Decimal
    geaendert_am: Optional[str] = None
    rechnung_id: Optional[int] = None  # schon übernommen (nur das Verwerfen ist noch offen)


class HelloCashGeparktListe(BaseModel):
    belege: list[HelloCashGeparkterBeleg]
    mitarbeiter: list[HelloCashMitarbeiter]
    mitarbeiter_fehler: Optional[str] = None


class HelloCashGeparktAnfrage(BaseModel):
    mitarbeiter_id: int


class HelloCashGeparktErgebnis(BaseModel):
    rechnung_id: int
    name: str
    verworfen: bool
    hinweis: Optional[str] = None


def _uebernommene(db: Session) -> dict[str, int]:
    return {v.hellocash_id: v.ziel_id for v in
            db.query(HelloCashVerknuepfung).filter(HelloCashVerknuepfung.bereich == "geparkt").all()}


@router.get("/geparkt", response_model=HelloCashGeparktListe)
def geparkte_belege(db: Session = Depends(get_db)):
    token = hellocash_token(db)
    try:
        belege = hellocash.geparkte_belege(token)
    except hellocash.HelloCashFehler as e:
        raise HTTPException(502, str(e)) from e
    mitarbeiter, mitarbeiter_fehler = [], None
    try:
        mitarbeiter = hellocash.mitarbeiter(token)
    except hellocash.HelloCashFehler:
        mitarbeiter_fehler = ("helloCash liefert keine Mitarbeiter. Ergänze im Token das Leserecht „Mitarbeiter“, "
                              "sonst kann RechnungsFee den Beleg nach der Übernahme nicht verwerfen.")
    uebernommen = _uebernommene(db)
    return HelloCashGeparktListe(
        belege=[HelloCashGeparkterBeleg(
            id=str(b.get("id")), name=str(b.get("name") or "").strip() or "(ohne Namen)",
            positionen=int(b.get("positions_count") or 0),
            brutto=Decimal(str(b.get("total_gross") or 0)).quantize(Decimal("0.01")),
            geaendert_am=b.get("updated_at"), rechnung_id=uebernommen.get(str(b.get("id"))),
        ) for b in belege],
        mitarbeiter=[HelloCashMitarbeiter(**m) for m in mitarbeiter],
        mitarbeiter_fehler=mitarbeiter_fehler,
    )


def rechnung_aus_geparktem_beleg(db: Session, beleg: dict) -> RechnungCreate:
    """Entwurf einer Ausgangsrechnung im Brutto-Modus (helloCash rechnet brutto). Positionen mit
    verknüpftem Artikel/Dienstleistung bekommen den Artikel (Einheit, Erlös-Kategorie)."""
    verknuepft = {(v.bereich, v.hellocash_id): v.ziel_id for v in
                  db.query(HelloCashVerknuepfung).filter(HelloCashVerknuepfung.bereich.in_(["artikel", "dienstleistung"]))}
    positionen = []
    for p in beleg.get("items") or []:
        artikel = None
        if p.get("article_id") is not None:
            ziel = verknuepft.get(("artikel", str(p["article_id"])))
        elif p.get("service_id") is not None:
            ziel = verknuepft.get(("dienstleistung", str(p["service_id"])))
        else:
            ziel = None
        if ziel:
            artikel = db.get(Artikel, ziel)
        menge = Decimal(str(p.get("quantity") or 0))
        preis = Decimal(str(p.get("price") or 0))
        rabatt_prozent, rabatt_betrag = Decimal("0"), None
        wert = Decimal(str(p.get("discount_value") or 0))
        if p.get("discount_unit") == "percent" and wert:
            rabatt_prozent = wert
        elif p.get("discount_unit") == "absolute" and wert:
            # Zeilensumme der Kasse ist maßgeblich (gleich ob der Betrag je Stück oder je Zeile gemeint ist)
            summe = Decimal(str(p.get("gross_total") if p.get("gross_total") is not None else menge * preis))
            rabatt_betrag = abs(menge * preis - summe).quantize(Decimal("0.01")) or None
        beschreibung = str(p.get("name") or "").strip() or (artikel.bezeichnung if artikel else "Position")
        if p.get("note"):
            beschreibung += f"\n{p['note']}"
        positionen.append(RechnungspositionCreate(
            beschreibung=beschreibung, menge=menge, einheit=(artikel.einheit if artikel and artikel.einheit else "Stück"),
            netto=preis, rabatt_prozent=rabatt_prozent, rabatt_betrag=rabatt_betrag,
            ust_satz=Decimal(str(p.get("tax_rate") or 0)),
            artikel_id=artikel.id if artikel else None,
            kategorie_id=artikel.erloes_kategorie_id if artikel else None,
        ))
    if not positionen:
        raise HTTPException(422, "Der geparkte Beleg hat keine Positionen.")
    # Ausgangsrechnung braucht Kunde oder Freitext: der Name des Belegs steht als Freitext im Feld
    # Kunde, bis man einen Kunden wählt (das Formular leert ihn dann)
    name = str(beleg.get("name") or "").strip() or f"helloCash-Beleg {beleg.get('id')}"
    return RechnungCreate(
        typ="ausgang", datum=date.today(), ist_entwurf=True, eingabemodus="brutto", partner_freitext=name[:200],
        rabatt_prozent=Decimal(str(beleg.get("discount_percent") or 0)), positionen=positionen,
    )


@router.post("/geparkt/{beleg_id}/uebernehmen", response_model=HelloCashGeparktErgebnis)
def geparkten_beleg_uebernehmen(beleg_id: str, data: HelloCashGeparktAnfrage, db: Session = Depends(get_db)):
    """Entwurf anlegen (einmal je Beleg), danach den Beleg in helloCash verwerfen. Scheitert das
    Verwerfen, bleibt der Entwurf; ein erneuter Aufruf versucht nur noch das Verwerfen."""
    from api.rechnungen import _create_rechnung

    token = hellocash_token(db)
    name = ""
    rechnung_id = _uebernommene(db).get(beleg_id)
    if rechnung_id is None:
        try:
            beleg = hellocash.geparkter_beleg(token, beleg_id)
        except hellocash.HelloCashFehler as e:
            raise HTTPException(502, str(e)) from e
        name = str(beleg.get("name") or "").strip()
        rechnung = _create_rechnung(rechnung_aus_geparktem_beleg(db, beleg), db)
        rechnung_id = rechnung.id
        db.add(HelloCashVerknuepfung(bereich="geparkt", hellocash_id=beleg_id, ziel_id=rechnung_id))
        db.commit()
    try:
        hellocash.geparkten_beleg_verwerfen(token, beleg_id, data.mitarbeiter_id, GEPARKT_GRUND)
    except hellocash.HelloCashFehler as e:
        return HelloCashGeparktErgebnis(
            rechnung_id=rechnung_id, name=name, verworfen=False,
            hinweis=f"Der Entwurf ist angelegt, aber helloCash hat den geparkten Beleg nicht verworfen: {e} "
                    "Verwirf ihn in helloCash von Hand oder versuche es hier erneut.")
    return HelloCashGeparktErgebnis(rechnung_id=rechnung_id, name=name, verworfen=True)


# ── Laufender Abgleich neuer Kunden ───────────────────────────────────────────────────────────

class HelloCashKundeVorschlag(BaseModel):
    kunde_id: int
    kundennummer: Optional[str] = None
    name: str
    anschrift: str = ""


class HelloCashKundeFall(BaseModel):
    hellocash_id: str
    hellocash_nummer: Optional[str] = None
    name: str
    person: str = ""
    anschrift: str = ""
    email: Optional[str] = None
    vorschlaege: list[HelloCashKundeVorschlag]


class HelloCashKundeAngelegt(BaseModel):
    kunde_id: int
    kundennummer: Optional[str] = None
    name: str


class HelloCashKundeGeaendert(BaseModel):
    kunde_id: int
    name: str
    aus_hellocash: list[str] = []
    nach_hellocash: list[str] = []


class HelloCashAbweichungFeld(BaseModel):
    feld: str
    label: str
    rechnungsfee: str
    hellocash: str
    # Artikelabgleich: seit dem letzten Abgleich geändert in "hellocash" | "beide" | "neu" (kein Stand)
    geaendert: Optional[str] = None


class HelloCashAbweichung(BaseModel):
    hellocash_id: str
    kunde_id: int
    kundennummer: Optional[str] = None
    name: str
    felder: list[HelloCashAbweichungFeld]


class HelloCashKundenAbgleich(BaseModel):
    angelegt: list[HelloCashKundeAngelegt]
    offen: list[HelloCashKundeFall]
    geaendert: list[HelloCashKundeGeaendert] = []
    abweichungen: list[HelloCashAbweichung] = []
    hinweise: list[str] = []


class HelloCashAbweichungAnfrage(BaseModel):
    auswahl: dict[str, str]   # feld → "rf" (RechnungsFee gilt) | "hc" (helloCash gilt)


class HelloCashKundeKlaerenAnfrage(BaseModel):
    aktion: str  # zuordnen | anlegen | ignorieren
    kunde_id: Optional[int] = None


class HelloCashKundeKlaerenErgebnis(BaseModel):
    aktion: str
    kunde_id: Optional[int] = None
    adresse_ergaenzt: bool = False
    ergaenzt: list[str] = []


@router.post("/kunden/abgleich", response_model=HelloCashKundenAbgleich)
def kunden_abgleich(hintergrund: bool = False, db: Session = Depends(get_db)):
    """Neue Kunden aus helloCash: ohne möglichen Treffer anlegen, sonst als offenen Fall melden.
    Danach geänderte Daten der verknüpften Kunden in beide Richtungen abgleichen
    (`utils/hellocash_kundensync.py`). Läuft im Hintergrund (Takt unter Kassensystem und App-Start,
    hintergrund=true) und über „Aus helloCash“ in der Kundenliste (von Hand, schnell). Einzelabfragen
    für neue Kunden immer; Zusatzfelder verknüpfter Kunden nur im Hintergrund, je Lauf eine Etappe
    (ZF_ETAPPE), geholt vor der Sperre."""
    from utils import hellocash_laden
    from utils.hellocash_kundensync import zusatzfelder_vorholen

    zf_vorab = None
    # lädt gerade die Stammdaten-Übernahme, gehört ihr das Minutenlimit
    if hintergrund and not hellocash_laden.laeuft() and _KUNDEN_VORAB.acquire(blocking=False):
        try:
            zf_vorab = zusatzfelder_vorholen(db, hellocash_token(db))
        except hellocash.HelloCashFehler:
            zf_vorab = {}
        finally:
            _KUNDEN_VORAB.release()
    # nie parallel, sonst entstehen neue Kunden doppelt (wie beim Artikelabgleich)
    return _nacheinander(_KUNDEN_SPERRE, _KUNDEN_LETZTER, hintergrund, db,
                         lambda: _kunden_abgleich(db, zf_vorab))


_KUNDEN_SPERRE = threading.Lock()
_KUNDEN_VORAB = threading.Lock()
_KUNDEN_LETZTER: dict = {}


def _kunden_abgleich(db: Session, zf_vorab: dict | None = None) -> "HelloCashKundenAbgleich":
    from utils import hellocash_laden
    from utils.hellocash_kundensync import ZF_ETAPPE, kunden_aenderungen_abgleichen
    from utils.hellocash_uebernahme import bekannte_kunden_ids, kunden_abgleichen

    token = hellocash_token(db)
    try:
        bekannt = bekannte_kunden_ids(db)
        alle = hellocash.kunden(token)
        neue = [k for k in alle if str(k.get("id")) not in bekannt]   # neueste zuerst
        spaeter = 0
        if hellocash_laden.laeuft():   # die Stammdaten-Übernahme holt sie gerade
            neue = []
        elif len(neue) > ZF_ETAPPE and hellocash.hat_kundenfelder(token):
            # je Kunde eine Einzelabfrage: auf mehrere Läufe verteilen (Minutenlimit)
            spaeter = len(neue) - ZF_ETAPPE
            neue = neue[:ZF_ETAPPE]
        neue = hellocash.kunden_mit_zusatzfeldern(token, neue)
        verknuepft = [k for k in alle if str(k.get("id")) in bekannt]
        geloescht = hellocash.geloeschte_kunden_ids(token)
    except hellocash.HelloCashFehler as e:
        raise HTTPException(502, str(e)) from e
    try:
        # die Einzelabfragen können Minuten dauern: inzwischen Übernommenes nicht noch einmal anlegen
        db.expire_all()
        inzwischen = bekannte_kunden_ids(db)
        verknuepft += [k for k in neue if str(k.get("id")) in inzwischen]
        neue = [k for k in neue if str(k.get("id")) not in inzwischen]
        ergebnis = kunden_abgleichen(db, neue)
        db.flush()
        aenderungen = kunden_aenderungen_abgleichen(db, token, verknuepft + neue, geloescht, zf_vorab)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return HelloCashKundenAbgleich(
        angelegt=ergebnis["angelegt"], offen=ergebnis["offen"],
        geaendert=aenderungen["geaendert"], abweichungen=aenderungen["abweichungen"],
        hinweise=ergebnis["hinweise"] + aenderungen["hinweise"] + (
            [f"{spaeter} weitere neue Kunden aus helloCash folgen bei den nächsten Abgleichen."] if spaeter else []),
    )


@router.post("/kunden/{hellocash_id}/abweichung", status_code=204)
def kunde_abweichung_klaeren(hellocash_id: str, data: HelloCashAbweichungAnfrage, db: Session = Depends(get_db)):
    """Abweichende Kundendaten entscheiden: je Feld gilt RechnungsFee ("rf") oder helloCash ("hc")."""
    from utils.hellocash_kundensync import abweichung_klaeren

    token = hellocash_token(db)
    try:
        hc = hellocash.kunde(token, hellocash_id)
        abweichung_klaeren(db, token, hc, data.auswahl)
        db.commit()
    except hellocash.HelloCashFehler as e:
        db.rollback()
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        db.rollback()
        raise HTTPException(409, str(e)) from e


@router.post("/kunden/{hellocash_id}/klaeren", response_model=HelloCashKundeKlaerenErgebnis)
def kunde_klaeren(hellocash_id: str, data: HelloCashKundeKlaerenAnfrage, db: Session = Depends(get_db)):
    from utils import hellocash_uebernahme

    token = hellocash_token(db)
    try:
        hc = hellocash.kunde(token, hellocash_id)
    except hellocash.HelloCashFehler as e:
        raise HTTPException(502, str(e)) from e
    try:
        ergebnis = hellocash_uebernahme.kunde_klaeren(db, hc, data.aktion, data.kunde_id)
        db.commit()
    except ValueError as e:
        db.rollback()
        raise HTTPException(409, str(e)) from e
    except Exception:
        db.rollback()
        raise
    return HelloCashKundeKlaerenErgebnis(**ergebnis)


class HelloCashKundeVerknuepfung(BaseModel):
    id: int
    hellocash_id: str
    hellocash_nummer: Optional[str] = None


ANREDE_HELLOCASH = {"herr": "Herr", "frau": "Frau"}


# Länder, die helloCash kennt (country_code, Pflicht) und ihre Telefonvorwahl
HELLOCASH_LAENDER = {"at": "43", "de": "49", "cz": "420", "ch": "41", "sk": "421", "hu": "36", "bg": "359",
                     "pl": "48", "ro": "40", "fr": "33", "es": "34"}
_UST_IDNR = re.compile(r"^[A-Z]{2}[0-9A-Z]{2,13}$")


def ist_ust_idnr(wert: str) -> bool:
    """USt-IdNr. (Ländercode + Ziffern, z. B. DE123456789, ATU12345678) statt Steuernummer
    (z. B. 12/345/67890) – in RechnungsFee steht beides im selben Feld (#335)."""
    return bool(_UST_IDNR.match(re.sub(r"[\s.\-]", "", wert or "").upper()))


def telefon_international(nummer: str, land: str) -> str:
    """helloCash erwartet die Ländervorwahl: 0171 1234567 → +49 171 1234567."""
    nummer = (nummer or "").strip()
    if not nummer:
        return nummer
    if nummer.startswith("00"):
        nummer = "+" + nummer[2:].lstrip()
    if nummer.startswith("+"):
        # „+49 0171…“ / „+490171…“: die 0 der Ortsvorwahl gehört nicht hinter die Ländervorwahl
        for vw in sorted(HELLOCASH_LAENDER.values(), key=len, reverse=True):
            rest = nummer[1:].lstrip()
            if rest.startswith(vw):
                rest = rest[len(vw):].lstrip()
                return f"+{vw} {rest[1:].lstrip() if rest.startswith('0') else rest}"
        return nummer
    vorwahl = HELLOCASH_LAENDER.get(land)
    if not vorwahl:
        return nummer
    # ohne Ländervorwahl: Vorwahl des Landes davor, führende 0 weg (auch Nummern ohne 0)
    return f"+{vorwahl} {nummer[1:].lstrip() if nummer.startswith('0') else nummer}"


def hellocash_daten_aus_kunde(db: Session, k) -> dict:
    """Kunde → helloCash (POST /customers). helloCash-Telefon ist das Handy (wie bei der Übernahme),
    mit Ländervorwahl. Zusatzfelder kann die API nicht schreiben: Festnetz, Zusatzfelder und Notizen
    stehen im Kommentar. RechnungsFee-Kundennummer als sonstige Identifikationsnummer (an der Kasse
    auffindbar). USt-IdNr. und Steuernummer getrennt (helloCash hat zwei Felder)."""
    from utils.zusatzfelder import lesbare_werte

    def t(wert, laenge):
        wert = (wert or "").strip()
        return wert[:laenge] or None

    land = (k.land or "DE").lower()
    if land not in HELLOCASH_LAENDER:
        land = "de"   # Pflichtfeld, helloCash kennt nur seine Länder
    uid, steuernr = None, None
    for wert in (k.ust_idnr, k.steuernummer_ausland):
        wert = (wert or "").strip()
        if not wert:
            continue
        if ist_ust_idnr(wert) and not uid:
            uid = wert
        elif not steuernr:
            steuernr = wert
        elif not uid:
            uid = wert
    # Reihenfolge im Kommentar: erst die Notizen, dann Festnetz und Zusatzfelder
    zeilen = [k.notizen.strip()] if (k.notizen or "").strip() else []
    if k.telefon and k.mobil:
        zeilen.append(f"Festnetz: {telefon_international(k.telefon, land)}")
    zeilen += [f"{b}: {w}" for b, w in lesbare_werte(db, "kunde", k.zusatzfelder).items()]
    return {
        "country_code": land,
        "salutation": ANREDE_HELLOCASH.get(k.anrede or ""),
        "first_name": t(k.vorname, 100), "last_name": t(k.nachname, 100), "company_name": t(k.firmenname, 100),
        "email": t(k.email, 100), "phone_number": t(telefon_international(k.mobil or k.telefon or "", land), 50),
        "street": t(k.strasse, 100), "house_number": t(k.hausnummer, 20),
        "postal_code": t(k.plz, 20), "city": t(k.ort, 100),
        "uid_number": t(uid, 50), "tax_number": t(steuernr, 50),
        "other_identification_number": t(k.kundennummer, 50),
        "comment": t("\n".join(zeilen), 2000),
    }


@router.post("/kunden/uebertragen/{kunde_id}", response_model=HelloCashKundeVerknuepfung)
def kunde_uebertragen(kunde_id: int, db: Session = Depends(get_db)):
    """Kunden aus RechnungsFee in helloCash anlegen und verknüpfen (z. B. Kunde, der bisher nur per
    Rechnung kam und jetzt an der Kasse kauft). Nur mit eingeschalteter Anbindung (hellocash_token)."""
    from database.models import Kunde

    token = hellocash_token(db)
    k = db.get(Kunde, kunde_id)
    if k is None:
        raise HTTPException(404, "Kunde nicht gefunden.")
    if db.query(HelloCashVerknuepfung).filter_by(bereich="kunde", ziel_id=kunde_id).first():
        raise HTTPException(409, "Der Kunde ist schon mit helloCash verknüpft.")
    if not (k.firmenname or k.vorname or k.nachname):
        raise HTTPException(422, "Der Kunde hat keinen Namen.")
    try:
        neu = hellocash.kunde_anlegen(token, hellocash_daten_aus_kunde(db, k))
    except hellocash.HelloCashFehler as e:
        raise HTTPException(502, str(e)) from e
    nummer = str(neu.get("customer_number") or "")[:40] or None
    v = HelloCashVerknuepfung(bereich="kunde", hellocash_id=str(neu["id"]), ziel_id=kunde_id, hellocash_nummer=nummer)
    from utils.hellocash_kundensync import stand_rf, stand_setzen
    stand_setzen(v, stand_rf(k))   # gerade übertragen: beide Seiten gleich
    db.add(v)
    db.commit()
    return HelloCashKundeVerknuepfung(id=v.id, hellocash_id=v.hellocash_id, hellocash_nummer=v.hellocash_nummer)


@router.get("/kunden/verknuepfungen", response_model=list[HelloCashKundeVerknuepfung])
def kunden_verknuepfungen(kunde_id: int, db: Session = Depends(get_db)):
    """helloCash-Kunden, die mit diesem Kunden verknüpft sind (Dubletten in helloCash: mehrere)."""
    return [HelloCashKundeVerknuepfung(id=v.id, hellocash_id=v.hellocash_id, hellocash_nummer=v.hellocash_nummer)
            for v in db.query(HelloCashVerknuepfung).filter_by(bereich="kunde", ziel_id=kunde_id)
            .order_by(HelloCashVerknuepfung.id)]


@router.delete("/kunden/verknuepfungen/{verknuepfung_id}", status_code=204)
def kunden_verknuepfung_loesen(verknuepfung_id: int, db: Session = Depends(get_db)):
    """Zuordnung lösen (z. B. versehentlich falschem Kunden zugeordnet). Der helloCash-Kunde
    erscheint danach wieder beim Abgleich. Kunde, zusätzliche Adresse und ergänzte Angaben bleiben."""
    v = db.get(HelloCashVerknuepfung, verknuepfung_id)
    if v is None or v.bereich != "kunde":
        raise HTTPException(404, "Zuordnung nicht gefunden.")
    db.delete(v)
    db.commit()


# ── Artikel, Dienstleistungen, Warengruppen und Bestand (Stufe 2) ────────────────────────────

class HelloCashArtikelEintrag(BaseModel):
    artikel_id: int
    name: str
    bereich: Optional[str] = None
    nach_hellocash: list[str] = []
    text: Optional[str] = None


class HelloCashArtikelAbweichung(BaseModel):
    bereich: str
    hellocash_id: str
    artikel_id: int
    artikelnummer: Optional[str] = None
    name: str
    felder: list[HelloCashAbweichungFeld]
    # zuletzt geändert (ganzer Datensatz, auch Bestand) – nur Hilfe bei „beide“
    zeit_rf: Optional[str] = None
    zeit_hc: Optional[str] = None


class HelloCashArtikelAbgleich(BaseModel):
    angelegt: list[HelloCashArtikelEintrag] = []
    geaendert: list[HelloCashArtikelEintrag] = []
    abweichungen: list[HelloCashArtikelAbweichung] = []
    bestand: list[HelloCashArtikelEintrag] = []
    hinweise: list[str] = []


def _artikel_abgleich_token(db: Session) -> str:
    token = hellocash_token(db)
    u = db.query(Unternehmen).first()
    if not u.hellocash_artikel_abgleich:
        raise HTTPException(409, "Der Artikelabgleich mit helloCash ist nicht eingeschaltet.")
    return token


# Artikelabgleich nie parallel: zwei gleichzeitige Läufe (Takt in AppLayout + Fenster, React-StrictMode)
# buchten denselben Bon doppelt bzw. legten Artikel doppelt in helloCash an (UNIQUE-Fehler auf
# hellocash_verknuepfungen). Der zweite Lauf wartet und sieht danach den Stand des ersten.
_ARTIKEL_SPERRE = threading.Lock()
_ARTIKEL_LETZTER: dict = {}
_LAUF_NR = itertools.count(1)   # fortlaufend über alle Läufe, auch nach clear()


def _nacheinander(sperre: threading.Lock, letzter: dict, gruendlich: bool, db: Session, lauf):
    """Läuft gerade ein Abgleich, wird nicht noch einmal abgeglichen: der Aufruf wartet und bekommt
    dessen Ergebnis, sofern der mindestens so gründlich war (details/zusatzfelder). Sonst ein eigener
    Lauf danach. So bleibt es bei einem Lauf, wenn Takt und Fenster gleichzeitig anfragen."""
    nr_vorher = letzter.get("nr", 0)
    sperre.acquire()
    try:
        # nur ein Ergebnis, das nach Beginn des Wartens fertig wurde (Klären leert `letzter`)
        if letzter.get("nr", 0) > nr_vorher and (letzter["gruendlich"] or not gruendlich):
            return letzter["erg"]
        db.expire_all()   # vor dem Warten Geladenes könnte veraltet sein
        erg = lauf()
        letzter.update(erg=erg, gruendlich=gruendlich, nr=next(_LAUF_NR))
        return erg
    except Exception:
        letzter.clear()
        raise
    finally:
        sperre.release()


_ARTIKEL_VORAB = threading.Lock()   # höchstens ein Hintergrund-Lauf holt gerade seine Etappe


@router.post("/artikel/abgleich", response_model=HelloCashArtikelAbgleich)
def artikel_abgleich(hintergrund: bool = False, db: Session = Depends(get_db)):
    """Artikel/Dienstleistungen/Warengruppen nach helloCash, Bons → Lagerabgang, eigene
    Bestandsänderungen → helloCash (`utils/hellocash_artikelsync.py`). Von Hand (Fenster in der
    Artikelliste) nur Listen und nötige Einzelabfragen, damit es schnell geht. hintergrund=true (Takt,
    App-Start): zusätzlich eine Etappe Einzelabfragen, geholt vor der Sperre – ein Abgleich von Hand
    wartet so nicht auf hunderte Abfragen."""
    from utils import hellocash_laden
    from utils.hellocash_artikelsync import details_vorholen

    vorab = {} if hellocash_laden.laeuft() else None   # {} = keine Etappe, das Minutenlimit gehört der Übernahme
    if hintergrund and vorab is None and _ARTIKEL_VORAB.acquire(blocking=False):
        try:
            vorab = details_vorholen(db, _artikel_abgleich_token(db))
        except hellocash.HelloCashFehler:
            vorab = {}
        finally:
            _ARTIKEL_VORAB.release()
    return _nacheinander(_ARTIKEL_SPERRE, _ARTIKEL_LETZTER, hintergrund, db,
                         lambda: _artikel_abgleich(hintergrund, db, vorab))


def _artikel_abgleich(hintergrund: bool, db: Session, vorab: dict | None = None) -> "HelloCashArtikelAbgleich":
    from utils.hellocash_artikelsync import artikel_abgleichen

    token = _artikel_abgleich_token(db)
    try:
        ergebnis = artikel_abgleichen(db, token, hintergrund=hintergrund, vorab=vorab)
        db.commit()
    except hellocash.HelloCashFehler as e:
        db.commit()   # bereits nach helloCash Geschriebenes (Anlegen, Bestand) muss gemerkt bleiben
        raise HTTPException(502, str(e)) from e
    except Exception:
        db.rollback()
        raise
    return HelloCashArtikelAbgleich(**ergebnis)


@router.post("/artikel/{bereich}/{hellocash_id}/abweichung", status_code=204)
def artikel_abweichung_klaeren(bereich: str, hellocash_id: str, data: HelloCashAbweichungAnfrage,
                               db: Session = Depends(get_db)):
    """Abweichende Artikeldaten entscheiden: je Feld gilt RechnungsFee ("rf") oder helloCash ("hc")."""
    from utils.hellocash_artikelsync import abweichung_klaeren

    token = _artikel_abgleich_token(db)
    try:
        with _ARTIKEL_SPERRE:
            _ARTIKEL_LETZTER.clear()   # wartende Abgleiche gleichen danach neu ab
            db.expire_all()
            abweichung_klaeren(db, token, bereich, hellocash_id, data.auswahl)
            db.commit()
    except hellocash.HelloCashFehler as e:
        db.rollback()
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        db.rollback()
        raise HTTPException(409, str(e)) from e


class HelloCashUebernahmeAnfrage(BaseModel):
    artikel: bool = True
    dienstleistungen: bool = True
    kunden: bool = True
    bestaende: bool = True


class HelloCashUebernahmeZeile(BaseModel):
    hellocash_id: str
    name: str
    aktion: str            # neu | verknuepfen | verknuepft | uebersprungen
    grund: str = ""
    ziel_id: Optional[int] = None
    ziel_nummer: Optional[str] = None
    bestand_alt: Optional[str] = None
    bestand_neu: Optional[str] = None


class HelloCashUebernahmeErgebnis(BaseModel):
    vorschau: bool
    artikel: list[HelloCashUebernahmeZeile]
    dienstleistungen: list[HelloCashUebernahmeZeile]
    kunden: list[HelloCashUebernahmeZeile]
    hinweise: list[str]


class HelloCashLadeStand(BaseModel):
    laeuft: bool = False
    fertig: bool = False
    bereich: Optional[str] = None   # artikel | dienstleistungen | kunden
    bereiche: list[str] = []
    rest_minuten: int = 0
    geholt: int = 0
    gesamt: int = 0
    fehler: Optional[str] = None


def _uebernahme_bereiche(data: HelloCashUebernahmeAnfrage) -> list[str]:
    return [b for b in ("artikel", "dienstleistungen", "kunden") if getattr(data, b)]


@router.post("/uebernahme/laden", response_model=HelloCashLadeStand)
def stammdaten_laden(data: HelloCashUebernahmeAnfrage, db: Session = Depends(get_db)):
    """Daten für Vorschau und Übernahme im Hintergrund holen (`utils/hellocash_laden.py`), dosiert
    unter dem Minutenlimit von helloCash. Fortschritt über GET."""
    from utils import hellocash_laden

    token = hellocash_token(db)
    from utils.hellocash_artikelsync import stand_lesen
    from utils.hellocash_uebernahme import minus_erlaubnis_fehlt, servicegruppe_fehlt

    vorhanden = {a.id: a for a in db.query(Artikel)}
    verknuepft = {   # fehlt Servicegruppe oder Minusbestand-Erlaubnis: Einzelabfrage zum Nachtragen
        plural: {v.hellocash_id for v in db.query(HelloCashVerknuepfung).filter_by(bereich=bereich)
                 if v.ziel_id in vorhanden
                 and not fehlt(vorhanden[v.ziel_id], stand_lesen(v).get("felder"))}
        for plural, bereich, fehlt in (("artikel", "artikel", minus_erlaubnis_fehlt),
                                       ("dienstleistungen", "dienstleistung", servicegruppe_fehlt))
    }
    return hellocash_laden.starten(token, _uebernahme_bereiche(data), verknuepft)


@router.get("/uebernahme/laden", response_model=HelloCashLadeStand)
def stammdaten_ladestand():
    from utils import hellocash_laden

    return hellocash_laden.stand() or HelloCashLadeStand()


@router.delete("/uebernahme/laden", status_code=204)
def stammdaten_laden_abbrechen():
    from utils import hellocash_laden

    hellocash_laden.abbrechen()


@router.post("/uebernahme", response_model=HelloCashUebernahmeErgebnis)
def stammdaten_uebernehmen(data: HelloCashUebernahmeAnfrage, vorschau: bool = False,
                           db: Session = Depends(get_db)):
    """Artikel, Dienstleistungen und Kunden aus helloCash abgleichen, verknüpfen bzw. anlegen.
    Mit vorschau=true derselbe Lauf ohne Speichern. Die Daten holt vorher /uebernahme/laden."""
    from utils import hellocash_laden
    from utils.hellocash_uebernahme import uebernehmen

    daten = hellocash_laden.geladen(hellocash_token(db), _uebernahme_bereiche(data))
    if daten is None:
        raise HTTPException(409, "Die Daten aus helloCash sind nicht mehr aktuell. Bitte die Vorschau neu anzeigen.")
    try:
        ergebnis = uebernehmen(db, artikel=daten.get("artikel"), dienstleistungen=daten.get("dienstleistungen"),
                               kunden=daten.get("kunden"), bestaende=data.bestaende)
        if vorschau:
            db.rollback()
        else:
            db.commit()
            hellocash_laden.verwerfen()
    except Exception:
        db.rollback()
        raise
    return HelloCashUebernahmeErgebnis(vorschau=vorschau, **ergebnis)


# ── Z-Bons als Tagesumsatz buchen (Migration 241) ───────────────────────────────────────────────

class HelloCashZbonGebucht(BaseModel):
    art: str = "zbon"      # zbon | kassenbuch
    nummer: str
    datum: date
    betrag: Decimal
    buchungen: int
    hinweise: list[str]


class HelloCashZbonOffen(BaseModel):
    art: str = "zbon"
    nummer: str
    datum: date
    betrag: Decimal
    grund: str


class HelloCashZbonAbgleich(BaseModel):
    gebucht: list[HelloCashZbonGebucht]
    offen: list[HelloCashZbonOffen]
    hinweise: list[str]


_ZBON_SPERRE = threading.Lock()


@router.post("/zbons/abgleich", response_model=HelloCashZbonAbgleich)
def zbons_abgleich(db: Session = Depends(get_db)):
    """Neue Z-Bons ab „Z-Bons buchen ab“ als Einnahmen je Zahlungsart und Steuersatz buchen
    (`utils/hellocash_zbon.py`). Jeder Z-Bon höchstens einmal; nicht buchbare bleiben offen und
    werden beim nächsten Lauf erneut versucht. Läufe nacheinander (Start, Takt, Knopf)."""
    from utils.hellocash_zbon import zbons_buchen

    token = hellocash_token(db)
    with _ZBON_SPERRE:
        db.expire_all()
        try:
            ergebnis = zbons_buchen(db, token)
            db.commit()
        except hellocash.HelloCashFehler as e:
            db.rollback()
            raise HTTPException(502, str(e)) from e
        except Exception:
            db.rollback()
            raise
    return HelloCashZbonAbgleich(**ergebnis)
