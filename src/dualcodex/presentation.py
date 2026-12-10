import unicodedata
from datetime import datetime


def terminal_text(value):
    """Render data without terminal escapes, controls, or bidirectional formatting."""
    return "".join(
        " " if unicodedata.category(char).startswith("C") else char
        for char in str(value)
    )


def local_time(value):
    if value is None:
        return "Unavailable"
    return datetime.fromisoformat(value).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
