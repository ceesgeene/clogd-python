"""Sink, group, context and level names: ASCII, compared case-insensitively, "-" and "_" alike."""

from ._scanner import trim


def name_key(name: str) -> str:
    """The canonical form: trimmed, lowercase, "-" as "_". "My-Sink" and "my_sink" give "my_sink"."""
    return trim(name).replace("-", "_").lower()


def valid_name(key: str) -> bool:
    """Whether a canonical key is a valid name: a letter, then letters and digits, single "_" between them."""
    if not key or not ("a" <= key[0] <= "z"):
        return False
    underscore = False
    for c in key[1:]:
        if c == "_":
            if underscore:
                return False
            underscore = True
        elif "a" <= c <= "z" or "0" <= c <= "9":
            underscore = False
        else:
            return False
    return not underscore


def env_name(name: str) -> str:
    """The name as part of a variable name: uppercase, "-" as "_"."""
    return name.replace("-", "_").upper()
