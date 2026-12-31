import sys
from pathlib import Path

# Backend-Verzeichnis zum Suchpfad hinzufügen, damit alle Module importierbar sind
sys.path.insert(0, str(Path(__file__).parent.parent))

from datetime import date, datetime

import keyring
import pytest
from keyring.backend import KeyringBackend

# Tag, an dem der Testlauf startet. Viele Testmodule legen HEUTE = date.today() beim Laden fest
# (auch in parametrize). Läuft die Suite über Mitternacht (CI-Start kurz vor 0 Uhr UTC), rechnet
# der Code schon mit dem neuen Tag und die Tests schlagen fehl.
SITZUNGSTAG = date.today()


@pytest.fixture(autouse=True)
def datum_ueber_mitternacht_festhalten():
    """Nur wenn der Lauf über Mitternacht geht: Datum auf den Starttag festhalten, die Uhrzeit
    läuft weiter. Sonst greift nichts, die Tests laufen mit der echten Zeit."""
    if date.today() == SITZUNGSTAG:
        yield
        return
    from freezegun import freeze_time
    with freeze_time(datetime.combine(SITZUNGSTAG, datetime.now().time()), tick=True):
        yield


@pytest.fixture(autouse=True)
def hellocash_drossel_leeren(monkeypatch):
    """Je Test ein frisches Minutenlimit für helloCash (#647), sonst wartet ein Test auf den vorigen."""
    from utils import hellocash
    from utils.hellocash_drossel import Drossel
    monkeypatch.setattr(hellocash, "_DROSSEL", Drossel())


class SpeicherSchluesselbund(KeyringBackend):
    """Schlüsselbund im Speicher – Tests dürfen nie den echten des Rechners anfassen (F6)."""
    priority = 1

    def __init__(self):
        super().__init__()
        self.eintraege: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.eintraege.get((service, username))

    def set_password(self, service, username, password):
        self.eintraege[(service, username)] = password

    def delete_password(self, service, username):
        from keyring.errors import PasswordDeleteError
        if self.eintraege.pop((service, username), None) is None:
            raise PasswordDeleteError("nicht vorhanden")


@pytest.fixture(autouse=True)
def schluesselbund(tmp_path_factory, monkeypatch):
    from utils import geheimnisse
    vorher = keyring.get_keyring()
    kr = SpeicherSchluesselbund()
    keyring.set_keyring(kr)
    monkeypatch.setattr(geheimnisse, "DATEN_DIR", tmp_path_factory.mktemp("profil"))
    monkeypatch.delenv("RECHNUNGSFEE_KEIN_SCHLUESSELBUND", raising=False)
    # Issue #593: ein Passwort auf dem lokalen Entwicklerprofil darf die Tests nicht sperren
    from utils import profil_zugang
    monkeypatch.setattr(profil_zugang, "_entsperrt", True)
    yield kr
    keyring.set_keyring(vorher)
