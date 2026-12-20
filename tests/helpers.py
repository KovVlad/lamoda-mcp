import json
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> dict:
    """A recorded response: {"status": int, "body": str}."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def payload(name: str) -> Any:
    """The JSON body of a recorded response."""
    return json.loads(fixture(name)["body"])
