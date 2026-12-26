"""Kontist-CSV (Issue #705): tabulatorgetrennt, Dezimalkomma, ISO-Datum - synthetische Daten."""
import csv
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from database.connection import Base
from database.models import BankTemplate
from database.seed import run_all_seeds, seed_bank_templates
from utils.bank_csv_parser import detect_delimiter, find_best_template, parse_csv_mit_template


KOPF = ['Buchungsdatum', 'Wertstellungsdatum', 'Transaktionstyp', 'Empfänger', 'Betrag', 'IBAN',
        'Verwendungszweck', 'end_to_end_id', 'Buchungsstatus', 'Kategorie', 'Persönliche Notiz']


def _zeile(werte: list[str]) -> str:
    # Wie der Kontist-Export: gefüllte Felder in Anführungszeichen, leere ganz leer
    return '\t'.join(f'"{w}"' if w else '' for w in werte)


KONTIST_CSV = '\n'.join([
    _zeile(KOPF),
    _zeile(['2026-12-02', '2026-12-02', 'Kartenzahlung', 'Testladen', '-9,99', '', '', '', 'Gebucht', '', '']),
    _zeile(['2026-12-02', '2026-12-03', 'Lastschrift', 'Testanbieter', '-1.234,61', 'DE00000000000000000000',
            'Rechnung 4711, Dezember', 'E2E-1', 'Gebucht', 'Umsatzsteuer 0%', 'Notiz']),
    _zeile(['2026-12-04', '2026-12-04', 'Überweisung', 'Testkunde', '250,00', 'DE11111111111111111111',
            'RE-260001', '', 'Gebucht', '', '']),
]).encode('utf-8')


@pytest.fixture
def db():
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_kontist_wird_automatisch_erkannt(db):
    seed_bank_templates(db)
    text = KONTIST_CSV.decode('utf-8')
    assert detect_delimiter(text) == '\t'
    header = next(csv.reader(text.splitlines(), delimiter='\t', quotechar='"'))
    template = find_best_template(header, db.query(BankTemplate).all())
    assert template is not None
    assert template.id == 'kontist'


def test_kontist_buchungen(db):
    seed_bank_templates(db)
    rows, _ = parse_csv_mit_template(KONTIST_CSV, db.get(BankTemplate, 'kontist'))
    assert len(rows) == 3

    karte, lastschrift, eingang = rows
    assert karte['datum'] == date(2026, 12, 2)
    assert karte['betrag'] == Decimal('-9.99')
    assert karte['buchungstext'] == 'Kartenzahlung'
    assert karte['partner_name'] == 'Testladen'
    assert karte['partner_iban'] is None
    assert karte['verwendungszweck'] is None

    assert lastschrift['valuta'] == date(2026, 12, 3)
    assert lastschrift['betrag'] == Decimal('-1234.61')
    assert lastschrift['partner_iban'] == 'DE00000000000000000000'
    assert lastschrift['verwendungszweck'] == 'Rechnung 4711, Dezember'
    assert lastschrift['referenz'] == 'E2E-1'

    assert eingang['betrag'] == Decimal('250.00')
    assert eingang['verwendungszweck'] == 'RE-260001'
    assert all(r['waehrung'] == 'EUR' for r in rows)


def test_kontist_ueber_import_vorschau(db):
    from api.bank_import import _vorschau_fuer_bytes

    seed_bank_templates(db)
    vorschau = _vorschau_fuer_bytes(KONTIST_CSV, None, None, db)
    assert vorschau.erkanntes_template == 'kontist'
    assert len(vorschau.transaktionen) == 3


def test_kontist_vorgemerkte_werden_ausgelassen(db):
    # Vorgemerkte Umsätze kommen später gebucht noch einmal - sonst Dubletten
    from api.bank_import import _vorschau_fuer_bytes

    seed_bank_templates(db)
    csv_mit_vormerkung = KONTIST_CSV + ('\n' + _zeile([
        '2026-12-05', '2026-12-05', 'Kartenzahlung', 'Tankstelle', '-60,00', '', 'Tank, Diesel', '',
        'Vorgemerkt', '', '',
    ])).encode('utf-8')
    rows, _ = parse_csv_mit_template(csv_mit_vormerkung, db.get(BankTemplate, 'kontist'))
    assert len(rows) == 3
    assert all(r['partner_name'] != 'Tankstelle' for r in rows)
    assert rows[1]['verwendungszweck'] == 'Rechnung 4711, Dezember'
    assert len(_vorschau_fuer_bytes(csv_mit_vormerkung, None, None, db).transaktionen) == 3


def test_kontist_kommt_auch_in_bestehende_datenbank(db):
    run_all_seeds(db)
    db.query(BankTemplate).filter(BankTemplate.id == 'kontist').delete()
    db.commit()
    anzahl = db.query(BankTemplate).count()

    run_all_seeds(db)
    vorlage = db.get(BankTemplate, 'kontist')
    assert vorlage is not None and vorlage.ist_system is True
    assert vorlage.delimiter == '\t'
    run_all_seeds(db)
    assert db.query(BankTemplate).count() == anzahl + 1
