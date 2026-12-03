"""
Pauschalen-Auswertung: genutzte und mögliche Absetzungen je Wirtschaftsjahr.

Prüft, dass „genutzt" exakt der EÜR-Logik folgt (Storno spiegelt, nicht abziehbare USt
zählt mit) und dass die Obergrenzen (Homeoffice 1.260 €, Telefon 20 %/20 € pro Monat,
Bewirtung 70 %, Fahrtkosten 0,30 €/km) korrekt gerechnet werden.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.journal import create_eintrag
from api.pauschalen import PAUSCHALEN, _berechne
from api.schemas import JournalEintragCreate
from database.connection import Base
from database.models import Journaleintrag, Kategorie, Unternehmen
from database.seed import STANDARD_KATEGORIEN


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Unternehmen(firmenname="Test", strasse="X", hausnummer="1", plz="12345", ort="Y",
                            ist_kleinunternehmer=True))
    for k in STANDARD_KATEGORIEN:
        session.add(Kategorie(**k))
    session.commit()
    yield session
    session.close()


def _kat(db, name: str) -> Kategorie:
    return db.query(Kategorie).filter(Kategorie.name == name).one()


def _buche(db, name: str, betrag: str, *, art: str = "Ausgabe", ust: str = "0",
           km: str | None = None, monat: int = 3):
    create_eintrag(JournalEintragCreate(
        datum=date(2026, monat, 1), beschreibung="Test",
        kategorie_id=_kat(db, name).id, art=art,
        brutto_betrag=Decimal(betrag), ust_satz=Decimal(ust),
        vorsteuerabzug=Decimal(ust) > 0, zahlungsart="Bank",
        km_anzahl=Decimal(km) if km else None,
    ), db=db)


def _pos(ergebnis: dict, pid: str) -> dict:
    return next(p for p in ergebnis["positionen"] if p["id"] == pid)


def test_leeres_jahr_zeigt_potenzial(db):
    e = _berechne(2026, db)
    home = _pos(e, "homeoffice")
    assert home["genutzt"] == "0.00"
    assert home["moeglich"] == "1260.00"
    assert home["potenzial"] == "1260.00"
    assert home["status"] == "ungenutzt"
    assert _pos(e, "fahrtkosten")["moeglich"] is None


def test_homeoffice_tage_und_deckel(db):
    _buche(db, "Homeoffice-Tagespauschale", "600.00")
    home = _pos(_berechne(2026, db), "homeoffice")
    assert home["genutzt"] == "600.00"
    assert home["menge"] == "100.00"
    assert home["potenzial"] == "660.00"
    assert home["status"] == "teilweise"


def test_homeoffice_ueber_deckel(db):
    _buche(db, "Homeoffice-Tagespauschale", "1300.00")
    home = _pos(_berechne(2026, db), "homeoffice")
    assert home["status"] == "ueber"
    assert home["potenzial"] == "0.00"


def test_fahrtkosten_km_pauschale(db):
    _buche(db, "Fahrtkosten Privat-PKW (0,10 €/km)", "30.00", km="100")
    f = _pos(_berechne(2026, db), "fahrtkosten")
    assert f["genutzt"] == "30.00"
    assert f["menge"] == "100.00"
    assert f["moeglich"] == "30.00"
    assert f["status"] == "ausgeschoepft"


def test_umbenannte_fahrtkosten_kategorie_wird_gefunden(db):
    """Umbenennung „(0,10 €/km)" → „(km-Pauschale)" bricht die Auswertung nicht."""
    _kat(db, "Fahrtkosten Privat-PKW (0,10 €/km)").name = "Fahrtkosten Privat-PKW (km-Pauschale)"
    db.commit()
    _buche(db, "Fahrtkosten Privat-PKW (km-Pauschale)", "30.00", km="100")
    f = _pos(_berechne(2026, db), "fahrtkosten")
    assert f["genutzt"] == "30.00"
    assert f["menge"] == "100.00"


def test_jede_pauschale_hat_eine_seed_kategorie():
    """Schutznetz: eine Umbenennung im Seed fällt im Test auf, statt still 0,00 € zu zeigen."""
    seed = {k["name"] for k in STANDARD_KATEGORIEN}
    for p in PAUSCHALEN:
        assert seed & set(p["kategorien"]), p["id"]


def test_telefon_anteil_und_monatsdeckel(db):
    # 200 € in einem Monat: 20 % = 40 €, gedeckelt auf 20 €
    _buche(db, "Telefon & Internet", "200.00", ust="19", monat=3)
    t = _pos(_berechne(2026, db), "telefon")
    assert t["genutzt"] == "200.00"
    assert t["moeglich"] == "20.00"
    assert t["potenzial"] == "0.00"


def test_bewirtung_siebzig_prozent(db):
    _buche(db, "Bewirtungskosten", "100.00", ust="19")
    b = _pos(_berechne(2026, db), "bewirtung")
    assert b["genutzt"] == "100.00"
    assert b["moeglich"] == "70.00"
    assert b["potenzial"] == "0.00"


def test_bewirtung_geteilte_buchung_wird_nicht_nochmal_gekuerzt(db):
    """70/30 geteilt gebucht: „möglich" folgt der Buchung, nicht erneut 70 %."""
    _buche(db, "Bewirtungskosten", "70.00")
    _buche(db, "Bewirtungskosten (nicht abzugsfähig)", "30.00")
    b = _pos(_berechne(2026, db), "bewirtung")
    assert b["genutzt"] == "100.00"
    assert b["moeglich"] == "70.00"
    assert b["potenzial"] == "0.00"
    assert "bereits geteilt gebucht" in b["zusatz"]


def test_bewirtung_folgt_auch_einer_anderen_aufteilung(db):
    """Die Auswertung rechnet nicht fest 70 %, sondern übernimmt die gebuchte Aufteilung."""
    _buche(db, "Bewirtungskosten", "80.00")
    _buche(db, "Bewirtungskosten (nicht abzugsfähig)", "20.00")
    b = _pos(_berechne(2026, db), "bewirtung")
    assert b["moeglich"] == "80.00"


def test_storno_hebt_genutzt_auf(db):
    _buche(db, "Homeoffice-Tagespauschale", "600.00")
    # Storno-Gegenbuchung: gleiche Kategorie, Art gedreht
    _buche(db, "Homeoffice-Tagespauschale", "600.00", art="Einnahme")
    home = _pos(_berechne(2026, db), "homeoffice")
    assert home["genutzt"] == "0.00"
    assert home["status"] == "ungenutzt"


def test_echtes_storno_zaehlt_nicht_als_buchung(db):
    """Storno-Paar (Original + Gegenbuchung) darf weder Betrag noch Buchungszahl verfälschen."""
    from api.journal import storno_eintrag
    from api.schemas import StornoRequest

    _buche(db, "Homeoffice-Tagespauschale", "600.00")
    original = db.query(Journaleintrag).one()
    storno_eintrag(original.id, StornoRequest(grund="doppelt erfasst"), db)

    home = _pos(_berechne(2026, db), "homeoffice")
    assert home["genutzt"] == "0.00"
    assert home["anzahl"] == 0
    assert home["status"] == "ungenutzt"


def test_korrektur_neubuchung_zaehlt_als_eine_buchung(db):
    """Issue #601: Storno + Neubuchung in derselben Gruppe – nur die gültige Buchung zählt."""
    from api.journal import storno_eintrag
    from api.schemas import StornoRequest

    _buche(db, "Homeoffice-Tagespauschale", "600.00")
    original = db.query(Journaleintrag).one()
    storno_eintrag(original.id, StornoRequest(grund="Betrag falsch"), db)
    _buche(db, "Homeoffice-Tagespauschale", "300.00")

    home = _pos(_berechne(2026, db), "homeoffice")
    assert home["genutzt"] == "300.00"
    assert home["anzahl"] == 1


def test_nicht_abziehbare_ust_zaehlt_mit(db):
    # Kleinunternehmer: Vorsteuer nicht abziehbar -> Brutto ist der Betriebsausgaben-Anteil
    _buche(db, "Telefon & Internet", "119.00", ust="19")
    t = _pos(_berechne(2026, db), "telefon")
    assert t["genutzt"] == "119.00"


def test_summen_und_export_csv(db):
    from fastapi.testclient import TestClient
    from main import app

    _buche(db, "Homeoffice-Tagespauschale", "600.00")
    e = _berechne(2026, db)
    assert Decimal(e["summen"]["genutzt"]) == Decimal("600.00")
    assert Decimal(e["summen"]["potenzial"]) == Decimal("660.00")

    client = TestClient(app, base_url="http://localhost:8002")
    r = client.get("/api/pauschalen/export", params={"jahr": 2026, "format": "csv"})
    assert r.status_code == 200
    assert "Homeoffice-Tagespauschale" in r.text
    assert "attachment" in r.headers["content-disposition"]


# ---------------------------------------------------------------------------
# Jahresbuchung: Pauschale gebündelt für ein Jahr eintragen
# ---------------------------------------------------------------------------

def _buchen(db, pid: str, menge: str, *, jahr: int = 2026, trotzdem: bool = False):
    from api.pauschalen import PauschaleBuchen, buche_pauschale
    return buche_pauschale(
        PauschaleBuchen(jahr=jahr, pauschale_id=pid, menge=Decimal(menge), trotzdem=trotzdem),
        db=db,
    )


def test_jahresbuchung_homeoffice_eine_buchung(db):
    r = _buchen(db, "homeoffice", "180")
    assert r["betrag"] == "1080.00"
    assert r["rechenweg"] == "180 Tag(e) × 6,00 €"

    eintraege = db.query(Journaleintrag).all()
    assert len(eintraege) == 1
    e = eintraege[0]
    assert e.zahlungsart == "Keine"
    assert e.art == "Ausgabe"
    assert e.brutto_betrag == Decimal("1080.00")
    assert e.kategorie.name == "Homeoffice-Tagespauschale"
    assert "180 Tag(e)" in e.beschreibung

    # Die Auswertung sieht die Jahresbuchung sofort als genutzt
    assert _pos(r["pauschale"], "homeoffice")["genutzt"] == "1080.00"


def test_jahresbuchung_homeoffice_deckelt_auf_210_tage(db):
    r = _buchen(db, "homeoffice", "300")
    assert r["betrag"] == "1260.00"
    assert r["menge"] == "210"


def test_jahresbuchung_fahrtkosten_setzt_km(db):
    r = _buchen(db, "fahrtkosten", "120.5")
    assert r["betrag"] == "36.15"
    e = db.query(Journaleintrag).one()
    assert e.km_anzahl == Decimal("120.5")
    assert e.kategorie.name == "Fahrtkosten Privat-PKW (0,10 €/km)"


def test_jahresbuchung_findet_umbenannte_fahrtkosten_kategorie(db):
    _kat(db, "Fahrtkosten Privat-PKW (0,10 €/km)").name = "Fahrtkosten Privat-PKW (km-Pauschale)"
    db.commit()
    r = _buchen(db, "fahrtkosten", "100")
    assert r["betrag"] == "30.00"
    assert db.query(Journaleintrag).one().kategorie.name == "Fahrtkosten Privat-PKW (km-Pauschale)"


def test_jahresbuchung_verpflegung(db):
    r = _buchen(db, "verpflegung", "10")
    assert r["betrag"] == "280.00"
    assert db.query(Journaleintrag).one().kategorie.name == "Verpflegungsmehraufwand"


def test_jahresbuchung_verpflegung_mit_an_abreisetagen(db):
    """§ 9 Abs. 4a EStG: 28 € je vollem Tag, 14 € am An- und am Abreisetag."""
    from api.pauschalen import PauschaleBuchen, buche_pauschale

    r = buche_pauschale(
        PauschaleBuchen(jahr=2026, pauschale_id="verpflegung", menge=Decimal("10"),
                        menge_an_abreise=Decimal("2")),
        db=db,
    )
    assert r["betrag"] == "308.00"  # 10 × 28 + 2 × 14
    assert r["rechenweg"] == "10 volle Tag(e) × 28,00 € + 2 An-/Abreisetag(e) × 14,00 €"
    assert r["menge"] == "12"
    assert db.query(Journaleintrag).one().brutto_betrag == Decimal("308.00")


def test_jahresbuchung_verpflegung_nur_an_abreisetage(db):
    from api.pauschalen import PauschaleBuchen, buche_pauschale

    r = buche_pauschale(
        PauschaleBuchen(jahr=2026, pauschale_id="verpflegung", menge=Decimal("0"),
                        menge_an_abreise=Decimal("3")),
        db=db,
    )
    assert r["betrag"] == "42.00"
    assert r["rechenweg"] == "3 An-/Abreisetag(e) × 14,00 €"


def test_jahresbuchung_verpflegung_ohne_tage_abgelehnt(db):
    from fastapi import HTTPException
    from api.pauschalen import PauschaleBuchen, buche_pauschale

    with pytest.raises(HTTPException) as exc:
        buche_pauschale(
            PauschaleBuchen(jahr=2026, pauschale_id="verpflegung", menge=Decimal("0"),
                            menge_an_abreise=Decimal("0")),
            db=db,
        )
    assert exc.value.status_code == 422
    assert db.query(Journaleintrag).count() == 0


def test_jahresbuchung_verhindert_doppelbuchung(db):
    from fastapi import HTTPException

    _buchen(db, "homeoffice", "100")
    with pytest.raises(HTTPException) as exc:
        _buchen(db, "homeoffice", "50")
    assert exc.value.status_code == 409
    assert "bereits gebucht" in exc.value.detail
    assert db.query(Journaleintrag).count() == 1

    # mit trotzdem entsteht eine zweite Buchung
    _buchen(db, "homeoffice", "50", trotzdem=True)
    assert db.query(Journaleintrag).count() == 2


def test_jahresbuchung_nach_storno_wieder_moeglich(db):
    """Stornierte Buchungen (und ihre Gegenbuchungen) blockieren die Jahresbuchung nicht."""
    from api.journal import storno_eintrag
    from api.schemas import StornoRequest

    _buchen(db, "homeoffice", "100")
    _buchen(db, "homeoffice", "50", trotzdem=True)
    for e in db.query(Journaleintrag).all():
        storno_eintrag(e.id, StornoRequest(grund="ersetzen"), db)

    r = _buchen(db, "homeoffice", "200")
    assert r["betrag"] == "1200.00"
    assert _pos(r["pauschale"], "homeoffice")["genutzt"] == "1200.00"


def test_jahresbuchung_nach_storno_der_korrektur_wieder_moeglich(db):
    """Auch eine stornierte Korrektur-Neubuchung (gleiche gruppe_id) blockiert nicht."""
    from api.journal import storno_eintrag
    from api.schemas import StornoRequest

    _buchen(db, "homeoffice", "100")
    storno_eintrag(db.query(Journaleintrag).one().id, StornoRequest(grund="falsch"), db)
    _buche(db, "Homeoffice-Tagespauschale", "300.00")
    korrektur = db.query(Journaleintrag).order_by(Journaleintrag.id.desc()).first()
    storno_eintrag(korrektur.id, StornoRequest(grund="auch falsch"), db)

    assert _pos(_berechne(2026, db), "homeoffice")["genutzt"] == "0.00"
    r = _buchen(db, "homeoffice", "10")
    assert r["betrag"] == "60.00"


# ---------------------------------------------------------------------------
# Rechtsform: welche Pauschalen überhaupt abziehbar sind
# ---------------------------------------------------------------------------

def _rechtsform(db, wert: str):
    unt = db.query(Unternehmen).one()
    unt.rechtsform = wert
    db.commit()


def test_homeoffice_bei_einzelunternehmer_sichtbar(db):
    _rechtsform(db, "Einzelunternehmer")
    e = _berechne(2026, db)
    assert _pos(e, "homeoffice")["moeglich"] == "1260.00"
    assert e["ausgeblendet"] == []


def test_homeoffice_bei_gmbh_ausgeblendet(db):
    _rechtsform(db, "GmbH")
    e = _berechne(2026, db)
    assert all(p["id"] != "homeoffice" for p in e["positionen"])
    assert [a["id"] for a in e["ausgeblendet"]] == ["homeoffice"]
    assert "Einkommensteuererklärung" in e["ausgeblendet"][0]["grund"]
    # Der Deckel von 1.260 € darf die Summe nicht mehr erhöhen
    assert Decimal(e["summen"]["moeglich"]) == Decimal("0.00")


def test_homeoffice_bei_verein_ausgeblendet(db):
    _rechtsform(db, "Eingetragener Verein (e.V.)")
    e = _berechne(2026, db)
    assert all(p["id"] != "homeoffice" for p in e["positionen"])


def test_jahresbuchung_homeoffice_bei_gmbh_abgelehnt(db):
    from fastapi import HTTPException

    _rechtsform(db, "UG (haftungsbeschränkt)")
    with pytest.raises(HTTPException) as exc:
        _buchen(db, "homeoffice", "100")
    assert exc.value.status_code == 422
    assert "Einkommensteuererklärung" in exc.value.detail
    assert db.query(Journaleintrag).count() == 0


def test_jahresbuchung_verpflegung_bei_gmbh_erlaubt(db):
    _rechtsform(db, "GmbH")
    r = _buchen(db, "verpflegung", "10")
    assert r["betrag"] == "280.00"


def test_rechtsformwechsel_im_jahr_zeigt_gebuchte_homeoffice_tage(db):
    """Wechsel zur GmbH mitten im Jahr: gebuchte Beträge bleiben sichtbar, Buchen ist gesperrt."""
    _buche(db, "Homeoffice-Tagespauschale", "600.00")
    _rechtsform(db, "GmbH")

    e = _berechne(2026, db)
    home = _pos(e, "homeoffice")
    assert home["genutzt"] == "600.00"
    assert home["buchen_erlaubt"] is False
    assert "Einkommensteuererklärung" in home["rechtsform_hinweis"]
    assert e["ausgeblendet"] == []
    assert Decimal(e["summen"]["genutzt"]) == Decimal("600.00")


def test_verpflegung_bleibt_bei_gmbh_buchbar(db):
    _rechtsform(db, "GmbH")
    assert _pos(_berechne(2026, db), "verpflegung")["buchen_erlaubt"] is True


def test_jahresbuchung_nur_menge_basierte_pauschalen(db):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        _buchen(db, "telefon", "12")
    assert exc.value.status_code == 422
    assert "tatsächlichen Kosten" in exc.value.detail


def test_jahresbuchung_menge_null_abgelehnt(db):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        _buchen(db, "homeoffice", "0")
    assert exc.value.status_code == 422
    assert db.query(Journaleintrag).count() == 0


def test_jahresbuchung_datum_im_wirtschaftsjahr(db):
    from fastapi import HTTPException
    from api.pauschalen import PauschaleBuchen, buche_pauschale

    with pytest.raises(HTTPException) as exc:
        buche_pauschale(
            PauschaleBuchen(jahr=2026, pauschale_id="homeoffice", menge=Decimal("10"),
                            datum=date(2025, 12, 31)),
            db=db,
        )
    assert exc.value.status_code == 422
    assert db.query(Journaleintrag).count() == 0
