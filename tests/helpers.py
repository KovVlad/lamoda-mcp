import json
import sqlite3
import time
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "fixtures"


def cookie_store(profile: Path) -> Path:
    """The profile's cookie store, shaped like Chromium's: an empty cookies table."""
    store = profile / "Default" / "Network" / "Cookies"
    store.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(store)
    connection.execute("CREATE TABLE cookies "
                       "(host_key TEXT, name TEXT, encrypted_value BLOB, is_persistent INTEGER, expires_utc INTEGER)")
    connection.commit()
    connection.close()
    return store


def add_cookie(store: Path, host: str, name: str, value: str, persistent: int = 0, expires: int = 0) -> None:
    """Inserts one cookie row; encrypted_value goes in as a BLOB, like Chromium stores it."""
    connection = sqlite3.connect(store)
    connection.execute("INSERT INTO cookies VALUES (?, ?, ?, ?, ?)",
                       (host, name, sqlite3.Binary(value.encode("utf-8")), persistent, expires))
    connection.commit()
    connection.close()


def cookie_rows(store: Path) -> list[tuple]:
    """All rows of the store, for assertions."""
    connection = sqlite3.connect(store)
    rows = connection.execute("SELECT host_key, name, is_persistent, expires_utc FROM cookies").fetchall()
    connection.close()
    return rows


def chromium_now() -> int:
    """Chromium's clock now: microseconds since 1601-01-01, the unit of cookies.expires_utc."""
    return int((time.time() + 11644473600) * 1_000_000)


def fixture(name: str) -> dict:
    """A recorded response: {"status": int, "body": str}."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def payload(name: str) -> Any:
    """The JSON body of a recorded response."""
    return json.loads(fixture(name)["body"])
