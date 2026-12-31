"""Artikelstamm-API."""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from database.connection import get_db
from database.models import (
    Artikel, Kategorie, Lagerbewegung, Lieferant, Nummernkreis, Rechnung, Rechnungsposition, Kunde, UstSatz,
    Unternehmen,
)
from utils.lager import bestand_aendern, fmt_menge
from utils.belegnummer import belegnr_aus_format
from utils.zusatzfelder import bereich_fuer_artikel, bereinige_werte, felder as zusatzfelder_von
from .schemas_artikel import (
    AbzugCreate, ArtikelCreate, ArtikelUpdate, ArtikelResponse, ArtikelSucheResponse,
    ArtikelRechnungKurz, ArtikelVerlaufEintrag, ArtikelVerlaufResponse,
)

router = APIRouter(prefix="/api/artikel", tags=["Artikel"])

def _prüfe_lagerfuehrung(lager_aktiv: bool, unternehmen) -> None:
    """Lagerführung je Artikel nur, wenn das Unternehmen sie aktiviert hat.

    Ohne diese Prüfung ließe sich über die API ein bestandsführender Artikel anlegen,
    obwohl die Lagerführung aus ist – der Bestand würde dann gebucht, ohne dass die
    Inventurliste oder das Lager-Dashboard verfügbar wären.
    """
    if lager_aktiv and not (unternehmen and unternehmen.lagerführung_aktiv):
        raise HTTPException(
            status_code=409,
            detail="Lagerführung ist für dieses Unternehmen nicht aktiviert. "
                   "Aktiviere sie unter Einstellungen → Unternehmen → Artikel.",
        )


ART_LABELS = {
    "abgang": "Verkauf",
    "storno": "Verkauf storniert",
    "abzug_manuell": "Manueller Abzug",
    "korrektur": "Bestandskorrektur",
    "kasse": "Verkauf Kasse",              # Issue #647: Bon aus helloCash
    "kasse_storno": "Kassenbon storniert",
}


def _ist_storniert(bewegung: Lagerbewegung, storno_herkuenfte: set[tuple]) -> bool:
    """Wurde diese Bewegung durch ein Storno-Gegenstück zurückgebucht?"""
    if bewegung.art == "abgang" and bewegung.rechnung_id:
        return ("re", bewegung.rechnung_id, bewegung.artikel_id) in storno_herkuenfte
    return False


def _berechne_preise(
    vk_brutto: Decimal,
    vk_netto: Optional[Decimal],
    vk_eingabe: str,
    ek_netto: Optional[Decimal],
    steuersatz: Decimal,
    differenzbesteuerung: bool = False,
    ist_kleinunternehmer: bool = False,
):
    """Berechnet vk_brutto und vk_netto - je nachdem welcher der beiden Preise laut vk_eingabe
    die vom Nutzer eingegebene Wahrheit ist, wird der jeweils andere daraus abgeleitet. Gibt
    (vk_brutto, vk_netto, ek_brutto) zurück.

    Bei Kleinunternehmern (§19 UStG) gilt das nur für den Verkauf (VK) - vk_netto = vk_brutto,
    unabhängig vom gespeicherten steuersatz. Der Lieferant, bei dem eingekauft wird, berechnet
    aber ganz normal USt, auch wenn man selbst Kleinunternehmer ist - ek_brutto wird deshalb
    weiterhin mit dem echten steuersatz berechnet (Issue #412-Folgefund). steuersatz ist für
    Kleinunternehmer dadurch faktisch nur noch der Einkaufs-Steuersatz.

    Ohne diese Unterscheidung ging beim Runden Präzision verloren: wer 2,94€ netto einträgt,
    bekommt korrekt 3,50€ brutto (2,94 x 1,19 = 3,4986€ -> 3,50€) - eine Rückrechnung
    3,50€ / 1,19 ergibt aber 2,9412€ statt der ursprünglich eingegebenen 2,94€. Beim nächsten
    Speichern "wanderte" der Netto-Preis dadurch vom eingegebenen Wert weg (Nutzer-Feedback
    2026-08-05).

    Bei Differenzbesteuerung (§25a UStG) wird keine USt separat ausgewiesen –
    VK-Brutto ist gleichzeitig der Rechnungspreis (ohne USt-Aufschlag).
    ek_brutto = ek_netto (Ankauf von Privatperson, kein USt-Abzug).

    Der jeweils ABGELEITETE Preis wird NICHT auf 2 Nachkommastellen gerundet, sondern behält
    4 Nachkommastellen (wie rechnungspositionen.netto): würde z.B. bei vk_eingabe="brutto" der
    daraus abgeleitete Netto-Preis auf den Cent gerundet (3,50€ / 1,19 = 2,9412€ -> 2,94€), würde
    eine daraus erstellte Netto-Rechnung bei größeren Mengen spürbar vom eingegebenen Brutto-Preis
    abweichen (2,94€ x 1,19 = 3,4986€, nicht 3,50€). Symmetrisch dazu wird bei vk_eingabe="netto"
    der abgeleitete Brutto-Preis ebenfalls nicht gerundet - sonst weicht umgekehrt eine
    Brutto-Rechnung mit diesem Artikel von einer Netto-Rechnung ab (z.B. 2,94€ netto x 1,19 würde
    auf 3,50€ gerundet, eine Brutto-Rechnung mit 100 Stück ergäbe dann 350,00€ statt der zur
    Netto-Rechnung passenden 349,86€ - Issue #332/#344).
    """
    ek_brutto = None
    if ek_netto is not None:
        ek_brutto = (ek_netto * (1 + steuersatz / 100)).quantize(Decimal("0.01"), ROUND_HALF_UP)

    if differenzbesteuerung:
        # §25a: kein USt-Aufschlag auf den Rechnungspreis
        return vk_brutto, vk_brutto, ek_brutto

    if ist_kleinunternehmer:
        # §19: kein USt-Ausweis auf dem Verkauf, unabhängig vom (Einkaufs-)Steuersatz
        return vk_brutto, vk_brutto, ek_brutto

    faktor = 1 + steuersatz / 100
    if vk_eingabe == "netto" and vk_netto is not None:
        vk_brutto = (vk_netto * faktor).quantize(Decimal("0.0001"), ROUND_HALF_UP)
    else:
        vk_netto = (vk_brutto / faktor).quantize(Decimal("0.0001"), ROUND_HALF_UP)
    return vk_brutto, vk_netto, ek_brutto


def preise_angleichen(db, ist_kleinunternehmer: bool) -> int:
    """Migration 240: leitet bei allen Artikeln den nicht eingegebenen Preis (laut vk_eingabe) neu ab,
    wo er nicht zu _berechne_preise passt – z. B. nach einem Wechsel des Kleinunternehmer-Status
    (bei § 19 ist vk_netto = vk_brutto, danach blieb der Nettopreis gleich dem Bruttopreis) oder bei
    Artikeln aus dem CSV-Import (Netto auf den Cent gerundet). Der eingegebene Preis bleibt.
    Arbeitet per SQL, daher mit Session und roher Connection nutzbar. Gibt die Zahl der Artikel zurück."""
    from sqlalchemy import text

    def _d(x):
        return Decimal(str(x)) if x is not None else None

    geaendert = 0
    for aid, netto, brutto, eingabe, ek, satz, diff in db.execute(text(
        "SELECT id, vk_netto, vk_brutto, vk_eingabe, ek_netto, steuersatz, differenzbesteuerung FROM artikel"
    )).fetchall():
        if brutto is None and netto is None:
            continue
        b_alt, n_alt = _d(brutto) or Decimal("0"), _d(netto)
        b_neu, n_neu, _ = _berechne_preise(b_alt, n_alt, eingabe or "brutto", _d(ek), _d(satz) or Decimal("0"),
                                                   bool(diff), ist_kleinunternehmer)
        if n_alt is not None and abs(b_neu - b_alt) < Decimal("0.00005") and abs(n_neu - n_alt) < Decimal("0.00005"):
            continue
        db.execute(text("UPDATE artikel SET vk_brutto = :b, vk_netto = :n WHERE id = :id"),
                   {"b": float(b_neu), "n": float(n_neu), "id": aid})
        geaendert += 1
    return geaendert


def _naechste_artikelnummer(db: Session) -> str:
    nk = db.query(Nummernkreis).filter(Nummernkreis.typ == "artikel").first()
    if not nk:
        count = db.query(Artikel).count()
        return f"ART-{count + 1:04d}"
    nr = nk.naechste_nr
    nk.naechste_nr += 1
    # Issue #626: dieselbe Formatierung wie die Vorschau unter Nummernkreise - vorher wurden nur
    # die # ersetzt, aus „ART-YYYY-####“ wurde „ART-YYYY-0004“
    return belegnr_aus_format(nk.format, date.today(), nr)


@router.get("/suche", response_model=list[ArtikelSucheResponse])
def suche_artikel(
    q: str = Query(..., min_length=2, description="Suchbegriff (min. 2 Zeichen)"),
    db: Session = Depends(get_db),
):
    """Volltextsuche in Artikelnummer, eigenem Artikelcode, Lieferanten-Artikelnummer, Bezeichnung
    und Lieferantenname (Issue #471: Artikelcode wie "AW5010KS" wurde bisher nicht gefunden)."""
    qlike = f"%{q}%"
    treffer = (
        db.query(Artikel)
        .outerjoin(Lieferant, Artikel.lieferant_id == Lieferant.id)
        .filter(
            Artikel.aktiv == True,
            (
                Artikel.artikelnummer.ilike(qlike)
                | Artikel.artikelcode.ilike(qlike)
                | Artikel.ean.ilike(qlike)
                | Artikel.lieferanten_artikelnr.ilike(qlike)
                | Artikel.bezeichnung.ilike(qlike)
                | Lieferant.firmenname.ilike(qlike)
            ),
        )
        .order_by(Artikel.bezeichnung)
        .limit(20)
        .all()
    )
    result = []
    for a in treffer:
        result.append(ArtikelSucheResponse(
            id=a.id,
            artikelnummer=a.artikelnummer,
            artikelcode=a.artikelcode,
            typ=a.typ,
            bezeichnung=a.bezeichnung,
            einheit=a.einheit,
            steuersatz=a.steuersatz,
            vk_brutto=a.vk_brutto,
            vk_netto=a.vk_netto,
            ek_brutto=a.ek_brutto,
            differenzbesteuerung=a.differenzbesteuerung,
            erloes_kategorie_id=a.erloes_kategorie_id,
            lieferant_name=a.lieferant.firmenname if a.lieferant else None,
            beschreibung=a.beschreibung,
            lager_aktiv=a.lager_aktiv,
            bestand_aktuell=a.bestand_aktuell,
            minusbestand_erlaubt=a.minusbestand_erlaubt,
        ))
    return result


@router.get("", response_model=list[ArtikelResponse])
def list_artikel(
    aktiv: Optional[bool] = Query(None),
    typ: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    q = db.query(Artikel)
    if aktiv is not None:
        q = q.filter(Artikel.aktiv == aktiv)
    if typ:
        q = q.filter(Artikel.typ == typ)
    return q.order_by(Artikel.bezeichnung).all()


def _prüfe_erloes_kategorie(kategorie_id: Optional[int], db: Session) -> None:
    """Issue #678: nur Erlös-Kategorien, die auch in der Rechnung frei wählbar sind."""
    if kategorie_id is None:
        return
    from .rechnungen import erloes_kategorie_waehlbar
    if not erloes_kategorie_waehlbar(db.get(Kategorie, kategorie_id)):
        raise HTTPException(
            status_code=422,
            detail="Diese Kategorie passt nicht als Erlös-Kategorie – bitte eine andere wählen oder „automatisch“ lassen.",
        )


def _prüfe_ean(ean: Optional[str], db: Session, artikel_id: Optional[int] = None) -> None:
    """Migration 239: eine EAN gehört zu genau einem Artikel (helloCash verlangt das ebenfalls)."""
    if not ean:
        return
    q = db.query(Artikel).filter(Artikel.ean == ean)
    if artikel_id is not None:
        q = q.filter(Artikel.id != artikel_id)
    anderer = q.first()
    if anderer:
        raise HTTPException(409, f"Die EAN {ean} ist schon beim Artikel {anderer.artikelnummer} {anderer.bezeichnung} eingetragen.")


def _prüfe_steuersatz(satz: Decimal, db: Session) -> None:
    erlaubt = {row.satz for row in db.query(UstSatz).filter(UstSatz.ist_aktiv == True).all()}
    if satz not in erlaubt:
        raise HTTPException(
            status_code=422,
            detail=f"Steuersatz {satz}% ist nicht in den aktiven MwSt.-Sätzen vorhanden.",
        )


@router.post("", response_model=ArtikelResponse, status_code=201)
def create_artikel(data: ArtikelCreate, db: Session = Depends(get_db)):
    if not data.differenzbesteuerung:
        _prüfe_steuersatz(data.steuersatz, db)
    _prüfe_erloes_kategorie(data.erloes_kategorie_id, db)
    _prüfe_ean(data.ean, db)
    unternehmen = db.query(Unternehmen).first()
    _prüfe_lagerfuehrung(data.lager_aktiv, unternehmen)
    vk_brutto, vk_netto, ek_brutto = _berechne_preise(
        data.vk_brutto, data.vk_netto, data.vk_eingabe, data.ek_netto, data.steuersatz, data.differenzbesteuerung,
        bool(unternehmen and unternehmen.ist_kleinunternehmer),
    )
    artikelnummer = _naechste_artikelnummer(db)
    artikel = Artikel(
        artikelnummer=artikelnummer,
        typ=data.typ,
        bezeichnung=data.bezeichnung,
        einheit=data.einheit,
        steuersatz=data.steuersatz,
        vk_brutto=vk_brutto,
        vk_netto=vk_netto,
        vk_eingabe=data.vk_eingabe,
        ek_netto=data.ek_netto,
        ek_brutto=ek_brutto,
        # Dienstleistung = eigene Leistung, kein Einkauf bei einem Lieferanten (Issue #334)
        lieferant_id=data.lieferant_id if data.typ != "dienstleistung" else None,
        lieferanten_artikelnr=data.lieferanten_artikelnr if data.typ != "dienstleistung" else None,
        hersteller=data.hersteller,
        artikelcode=data.artikelcode,
        ean=data.ean,
        beschreibung=data.beschreibung,
        gruppe_id=data.gruppe_id,
        erloes_kategorie_id=data.erloes_kategorie_id,
        differenzbesteuerung=data.differenzbesteuerung,
        lager_aktiv=data.lager_aktiv,
        bestand_aktuell=data.bestand_aktuell if data.bestand_aktuell is not None else Decimal("0"),
        mindestbestand=data.mindestbestand,
        minusbestand_erlaubt=data.minusbestand_erlaubt,
        zusatzfelder=bereinige_werte(db, bereich_fuer_artikel(data.typ), data.zusatzfelder),
    )
    db.add(artikel)
    db.commit()
    db.refresh(artikel)
    return artikel


@router.get("/{artikel_id}", response_model=ArtikelResponse)
def get_artikel(artikel_id: int, db: Session = Depends(get_db)):
    artikel = db.query(Artikel).filter(Artikel.id == artikel_id).first()
    if not artikel:
        raise HTTPException(status_code=404, detail="Artikel nicht gefunden.")
    return artikel


@router.put("/{artikel_id}", response_model=ArtikelResponse)
def update_artikel(artikel_id: int, data: ArtikelUpdate, db: Session = Depends(get_db)):
    artikel = db.query(Artikel).filter(Artikel.id == artikel_id).first()
    if not artikel:
        raise HTTPException(status_code=404, detail="Artikel nicht gefunden.")

    update = data.model_dump(exclude_unset=True)
    # Kommentar zur Bestandskorrektur gehört an die Lagerbewegung, nicht an den Artikel.
    bestand_kommentar = update.pop("bestand_kommentar", None)
    alter_bestand = Decimal(artikel.bestand_aktuell or 0)

    # Nur das Einschalten prüfen: ein bereits lagergeführter Artikel bleibt bearbeitbar,
    # wenn die Lagerführung im Unternehmen später abgeschaltet wird (das Formular sendet
    # lager_aktiv unverändert mit).
    if update.get("lager_aktiv") and not artikel.lager_aktiv:
        _prüfe_lagerfuehrung(True, db.query(Unternehmen).first())

    differenzbesteuerung = update.get("differenzbesteuerung", artikel.differenzbesteuerung)

    # Dienstleistung = eigene Leistung, kein Einkauf bei einem Lieferanten (Issue #334) - greift
    # auch wenn nur der Typ gewechselt wird, ohne dass lieferant_id im Request enthalten ist.
    if update.get("typ", artikel.typ) == "dienstleistung":
        update["lieferant_id"] = None
        update["lieferanten_artikelnr"] = None

    if "steuersatz" in update and not differenzbesteuerung:
        _prüfe_steuersatz(update["steuersatz"], db)
    if "erloes_kategorie_id" in update:
        _prüfe_erloes_kategorie(update["erloes_kategorie_id"], db)
    if "ean" in update:
        _prüfe_ean(update["ean"], db, artikel.id)

    # Preise neu berechnen wenn vk_brutto, vk_netto, steuersatz oder differenzbesteuerung geändert wurde
    vk_brutto_in = update.get("vk_brutto", artikel.vk_brutto)
    vk_netto_in = update.get("vk_netto", None)
    vk_eingabe = update.get("vk_eingabe", artikel.vk_eingabe)
    steuersatz = update.get("steuersatz", artikel.steuersatz)
    ek_netto = update.get("ek_netto", artikel.ek_netto)
    unternehmen = db.query(Unternehmen).first()
    vk_brutto, vk_netto, ek_brutto = _berechne_preise(
        vk_brutto_in, vk_netto_in, vk_eingabe, ek_netto, steuersatz, differenzbesteuerung,
        bool(unternehmen and unternehmen.ist_kleinunternehmer),
    )
    update["vk_brutto"] = vk_brutto
    update["vk_netto"] = vk_netto
    update["vk_eingabe"] = vk_eingabe
    if ek_brutto is not None or "ek_netto" in update:
        update["ek_brutto"] = ek_brutto

    # Migration 222: Formularfelder – Ware und Leistung haben eigene Felder, bei Typwechsel bleiben
    # nur Werte, deren Feld es im neuen Bereich auch gibt
    alter_bereich = bereich_fuer_artikel(artikel.typ)
    neuer_bereich = bereich_fuer_artikel(update.get("typ", artikel.typ))
    alt = artikel.zusatzfelder if alter_bereich == neuer_bereich else None
    if "zusatzfelder" in update:
        update["zusatzfelder"] = bereinige_werte(db, neuer_bereich, update["zusatzfelder"], alt)
    elif alter_bereich != neuer_bereich and artikel.zusatzfelder:
        bekannt = {f.schluessel for f in zusatzfelder_von(db, neuer_bereich)}
        update["zusatzfelder"] = {k: v for k, v in artikel.zusatzfelder.items() if k in bekannt} or None

    for k, v in update.items():
        setattr(artikel, k, v)

    # Bestandszähler im Artikel: die Änderung ist eine echte Bewegung und gehört in den
    # Verlauf, sonst taucht sie dort nirgends auf. Kommentar optional, sonst sprechender Text.
    neuer_bestand = Decimal(artikel.bestand_aktuell or 0)
    if "bestand_aktuell" in update and neuer_bestand != alter_bestand and artikel.lager_aktiv:
        db.add(Lagerbewegung(
            artikel_id=artikel.id,
            rechnung_id=None,
            menge=neuer_bestand - alter_bestand,
            art="korrektur",
            kommentar=(bestand_kommentar or "").strip() or (
                f"Bestand von {fmt_menge(alter_bestand)} auf "
                f"{fmt_menge(neuer_bestand)} {artikel.einheit} gesetzt"
            ),
        ))

    db.commit()
    db.refresh(artikel)
    return artikel


@router.get("/{artikel_id}/rechnungen", response_model=list[ArtikelRechnungKurz])
def get_artikel_rechnungen(artikel_id: int, db: Session = Depends(get_db)):
    """Alle Rechnungen in denen dieser Artikel vorkommt, inkl. Kundeninfo."""
    artikel = db.query(Artikel).filter(Artikel.id == artikel_id).first()
    if not artikel:
        raise HTTPException(status_code=404, detail="Artikel nicht gefunden.")

    positionen = (
        db.query(Rechnungsposition)
        .filter(Rechnungsposition.artikel_id == artikel_id)
        .join(Rechnung, Rechnungsposition.rechnung_id == Rechnung.id)
        .all()
    )

    result = []
    for pos in positionen:
        rechnung = pos.rechnung
        kunde = db.query(Kunde).filter(Kunde.id == rechnung.kunde_id).first() if rechnung.kunde_id else None
        # pos.brutto ist die Positionssumme (Einzelpreis x Menge, Issue #332) - für die Anzeige
        # "zu welchem Stückpreis wurde der Artikel verkauft" durch die Menge zurückrechnen.
        vk_brutto_stueck = (pos.brutto / pos.menge).quantize(Decimal("0.01"), ROUND_HALF_UP) if pos.menge else pos.brutto
        result.append(ArtikelRechnungKurz(
            rechnung_id=rechnung.id,
            rechnungsnummer=rechnung.rechnungsnummer,
            datum=str(rechnung.datum),
            menge=pos.menge,
            einheit=pos.einheit,
            vk_brutto=vk_brutto_stueck,
            kunde_id=rechnung.kunde_id,
            kunde_name=" ".join(p for p in [kunde.firmenname, kunde.vorname, kunde.nachname] if p) or None if kunde else None,
        ))
    return result


@router.get("/{artikel_id}/verlauf", response_model=ArtikelVerlaufResponse)
def get_artikel_verlauf(
    artikel_id: int,
    von: Optional[date] = None,
    bis: Optional[date] = None,
    art: Annotated[Optional[str], Query(description="kommagetrennte Bewegungsarten")] = None,
    db: Session = Depends(get_db),
):
    """Bestandsverlauf eines Artikels mit laufendem Bestand.

    Grundlage sind die Lagerbewegungen. Der Anfangsbestand wird aus bestand_aktuell
    zurückgerechnet, damit der letzte Eintrag exakt auf den geführten Bestand läuft – auch
    bei Altbestand ohne Bewegungen (vor #505 bzw. Altdokumente ohne lager_erfasst).
    Der Filter nach Art blendet nur Zeilen aus; der laufende Bestand zählt alle Bewegungen.
    """
    artikel = db.query(Artikel).filter(Artikel.id == artikel_id).first()
    if not artikel:
        raise HTTPException(status_code=404, detail="Artikel nicht gefunden.")

    arten: Optional[set[str]] = None
    if art:
        arten = {a.strip() for a in art.split(",") if a.strip()}
        unbekannt = arten - set(ART_LABELS)
        if unbekannt:
            raise HTTPException(
                status_code=422,
                detail=f"Unbekannte Bewegungsart: {', '.join(sorted(unbekannt))}",
            )

    alle = (
        db.query(Lagerbewegung)
        .filter(Lagerbewegung.artikel_id == artikel_id)
        .order_by(Lagerbewegung.erstellt_am, Lagerbewegung.id)
        .all()
    )

    bestand_aktuell = Decimal(artikel.bestand_aktuell or 0)
    basis = bestand_aktuell - sum((b.menge for b in alle), Decimal("0"))

    anfangsbestand = basis
    for b in alle:
        if von and b.erstellt_am.date() < von:
            anfangsbestand += b.menge

    im_zeitraum = [
        b for b in alle
        if (not von or b.erstellt_am.date() >= von)
        and (not bis or b.erstellt_am.date() <= bis)
    ]

    # Storno-Gegenstücke aus ALLEN Bewegungen sammeln, nicht nur aus dem Zeitraum: ein
    # Abgang bleibt auch dann als storniert erkennbar, wenn der Storno ausserhalb des
    # gewählten Filters liegt.
    storno_herkuenfte: set[tuple] = set()
    for b in alle:
        if b.art == "storno" and b.rechnung_id:
            storno_herkuenfte.add(("re", b.rechnung_id, b.artikel_id))

    # Herkünfte sammeln, damit die Schleife keine Abfrage pro Zeile auslöst.
    rechnung_ids = {b.rechnung_id for b in im_zeitraum if b.rechnung_id}
    dokumente = {
        rid: (nr, typ) for rid, nr, typ in
        db.query(Rechnung.id, Rechnung.rechnungsnummer, Rechnung.dokument_typ)
        .filter(Rechnung.id.in_(rechnung_ids or [0])).all()
    }

    laufend = anfangsbestand
    abgang = Decimal("0")
    storno_abgang = Decimal("0")
    korrektur = Decimal("0")
    eintraege = []
    for b in im_zeitraum:
        laufend += b.menge
        if arten is not None and b.art not in arten:
            continue
        ist_storniert = _ist_storniert(b, storno_herkuenfte)
        if b.art in ("abgang", "abzug_manuell", "kasse") and not ist_storniert:
            abgang += b.menge
        elif b.art in ("storno", "kasse_storno"):
            storno_abgang += abs(b.menge)
        elif b.art == "korrektur":
            korrektur += b.menge

        herkunft = None
        herkunft_id = None
        if b.rechnung_id:
            herkunft_id = b.rechnung_id
            # Abgänge kommen auch aus Lieferschein und Gutschrift (Issue #505)
            nummer, typ = dokumente.get(b.rechnung_id, (None, None))
            typ = typ or "Rechnung"
            herkunft = f"{typ} {nummer}" if nummer else f"{typ} #{b.rechnung_id}"

        eintraege.append(ArtikelVerlaufEintrag(
            id=b.id,
            datum=b.erstellt_am,
            art=b.art,
            art_label=ART_LABELS.get(b.art, b.art),
            menge=b.menge,
            bestand_danach=laufend,
            herkunft=herkunft,
            herkunft_id=herkunft_id,
            kommentar=b.kommentar,
            storniert=ist_storniert,
        ))

    return ArtikelVerlaufResponse(
        artikel_id=artikel.id,
        einheit=artikel.einheit,
        von=von,
        bis=bis,
        anfangsbestand=anfangsbestand,
        abgang=abgang,
        storno_abgang=storno_abgang,
        korrektur=korrektur,
        endbestand=laufend,
        bestand_aktuell=bestand_aktuell,
        eintraege=eintraege,
    )


@router.delete("/{artikel_id}", status_code=204)
def delete_artikel(artikel_id: int, db: Session = Depends(get_db)):
    artikel = db.query(Artikel).filter(Artikel.id == artikel_id).first()
    if not artikel:
        raise HTTPException(status_code=404, detail="Artikel nicht gefunden.")
    links = db.query(Rechnungsposition).filter(Rechnungsposition.artikel_id == artikel_id).count()
    if links > 0:
        raise HTTPException(status_code=409, detail=f"Artikel ist in {links} Rechnung(en) verwendet und kann nicht gelöscht werden.")
    if artikel.lager_aktiv and artikel.bestand_aktuell and artikel.bestand_aktuell != Decimal("0"):
        raise HTTPException(status_code=409, detail=f"Lagerbestand ist {artikel.bestand_aktuell} – bitte zuerst auf 0 setzen.")
    from utils.hellocash_uebernahme import verknuepfungen_entfernen
    verknuepfungen_entfernen(db, ["artikel", "dienstleistung"], artikel_id)  # Issue #647
    db.delete(artikel)
    db.commit()


@router.patch("/{artikel_id}/archivieren", response_model=ArtikelResponse)
def archiviere_artikel(artikel_id: int, db: Session = Depends(get_db)):
    artikel = db.query(Artikel).filter(Artikel.id == artikel_id).first()
    if not artikel:
        raise HTTPException(status_code=404, detail="Artikel nicht gefunden.")
    if artikel.lager_aktiv and artikel.bestand_aktuell and artikel.bestand_aktuell != Decimal("0"):
        raise HTTPException(
            status_code=409,
            detail=f"Artikel kann nicht archiviert werden: Lagerbestand ist {artikel.bestand_aktuell} {artikel.einheit} (muss 0 sein).",
        )
    artikel.aktiv = False
    db.commit()
    db.refresh(artikel)
    return artikel


@router.get("/lagerwarnung/liste", response_model=list[ArtikelResponse])
def get_lagerwarnung(db: Session = Depends(get_db)):
    """Artikel mit aktivierter Lagerführung deren Bestand den Mindestbestand erreicht oder unterschreitet
    (0 = keiner festgelegt) oder im Minus ist, obwohl kein Minusbestand erlaubt ist."""
    return (
        db.query(Artikel)
        .filter(
            Artikel.lager_aktiv == True,   # noqa: E712
            Artikel.aktiv == True,          # noqa: E712
            or_(and_(Artikel.mindestbestand > 0, Artikel.bestand_aktuell <= Artikel.mindestbestand),
                and_(Artikel.bestand_aktuell < 0, Artikel.minusbestand_erlaubt == False)),  # noqa: E712
        )
        .order_by(Artikel.bezeichnung)
        .all()
    )


@router.post("/{artikel_id}/abzug", response_model=ArtikelResponse)
def manueller_abzug(artikel_id: int, data: AbzugCreate, db: Session = Depends(get_db)):
    """Bestand manuell verringern – mit Pflichtkommentar (Schwund, Bruch, Eigenverbrauch).

    Bewusst ohne Charge, Qualität oder Seriennummer: die Artikelverwaltung bleibt einfach.
    Jeder Abzug landet als Lagerbewegung mit Kommentar und ist damit nachvollziehbar.
    """
    artikel = db.query(Artikel).filter(Artikel.id == artikel_id).first()
    if not artikel:
        raise HTTPException(status_code=404, detail="Artikel nicht gefunden.")
    if not artikel.lager_aktiv:
        raise HTTPException(
            status_code=409,
            detail=f'Für Artikel "{artikel.bezeichnung}" ist die Lagerführung nicht aktiv.',
        )
    bestand_aendern(artikel, -data.menge, data.menge)
    db.add(Lagerbewegung(
        artikel_id=artikel.id,
        rechnung_id=None,
        menge=-data.menge,
        art="abzug_manuell",
        kommentar=data.kommentar.strip(),
    ))
    db.commit()
    db.refresh(artikel)
    return artikel
