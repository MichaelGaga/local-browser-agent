"""Makes the page text that Fara's "read the page" step sees shorter, so more of a page fits in
the 20,000 characters it reads. Long web addresses (Google Maps puts a 400-character one on
every result) are cut to their first part, and pictures are dropped. Words are never changed."""

import re

LINK = re.compile(r"(!?)\[([^\]]*)\]\((\S+?)\)", re.S)
KEEP = 80  # a link this short or shorter is left whole


def _short(m: re.Match) -> str:
    bang, text, url = m.groups()
    if bang:                       # a picture: nothing to read
        return ""
    text = " ".join(text.split())
    if len(url) > KEEP:
        url = url.split("?")[0].split("#")[0]
        if len(url) > KEEP:
            url = url[:KEEP] + "..."
    return f"[{text}]({url})"


def compact(md: str) -> str:
    md = LINK.sub(_short, md)
    return re.sub(r"\n{3,}", "\n\n", md)
