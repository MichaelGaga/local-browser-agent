"""Readable dates for folder names and the UI, e.g. 16-Dec-2026 8.55am."""

from datetime import datetime


def stamp(dt: datetime | None = None) -> str:
    dt = dt or datetime.now()
    hour = dt.strftime("%I").lstrip("0") or "12"
    return f"{dt.day:02d}-{dt.strftime('%b')}-{dt.year} {hour}.{dt.strftime('%M')}{dt.strftime('%p').lower()}"


def read_stamp(text: str) -> datetime | None:
    """The date at the start of a run folder's name ("16-Dec-2026 8.55am - ..."), or None."""
    try:
        return datetime.strptime(" ".join(text.split(" ")[:2]), "%d-%b-%Y %I.%M%p")
    except ValueError:
        return None
