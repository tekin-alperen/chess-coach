"""Interface text.

Code and templates refer to text by key; the wording lives in app/text.json, so it can be
reviewed and changed in one place.
"""
import json
from pathlib import Path

TEXT = json.loads((Path(__file__).parent / "text.json").read_text(encoding="utf-8"))


def t(key: str, **args) -> str:
    """Text for `key`, filled with `args`. An unknown key is returned as is."""
    text = TEXT.get(key, key)
    return text.format(**args) if args else text


def labels(prefix: str, keys) -> dict[str, str]:
    """{"hanging_piece": "Hanging a piece", ...} for keys stored as "<prefix>.<key>"."""
    return {k: t(f"{prefix}.{k}") for k in keys}
