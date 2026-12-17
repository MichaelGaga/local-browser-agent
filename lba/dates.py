"""Readable dates for folder names and the UI, e.g. 16-Dec-2026 8.55am."""

from datetime import datetime


def stamp(dt: datetime | None = None) -> str:
    dt = dt or datetime.now()
    hour = dt.strftime("%I").lstrip("0") or "12"
    return f"{dt.day:02d}-{dt.strftime('%b')}-{dt.year} {hour}.{dt.strftime('%M')}{dt.strftime('%p').lower()}"
