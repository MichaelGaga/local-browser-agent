"""One-click jobs: ready-made jobs with blanks to fill, plus the jobs Mike saves himself.

A blank is written {name} in the job text. Each blank has a question and a starting answer,
so a job with every blank filled in can run at a press.
"""

import re
from dataclasses import dataclass, field

BLANK = re.compile(r"\{(\w+)\}")
MAX_SAVED = 6


@dataclass(frozen=True)
class Blank:
    name: str
    question: str
    default: str = ""
    hint: str = ""
    choices: tuple = ()       # suggestions in a drop-down; he can still type his own


@dataclass(frozen=True)
class QuickJob:
    title: str
    text: str
    tip: str
    blanks: tuple = field(default_factory=tuple)

    def fill(self, answers: dict) -> str:
        """Put the answers into the job text. A blank left empty keeps its starting answer."""
        given = {b.name: (answers.get(b.name) or "").strip() or b.default for b in self.blanks}
        return BLANK.sub(lambda m: given.get(m.group(1), m.group(0)), self.text)

    def ready(self) -> bool:
        """True when every blank has a starting answer, so the job can run without asking."""
        return all(b.default for b in self.blanks)


TRADES = ("plumbers", "electricians", "builders", "landscapers", "painters", "cleaners",
          "mechanics", "hairdressers", "barbers", "beauty salons", "cafes", "restaurants",
          "dog groomers", "personal trainers", "removalists", "pool cleaners")

BUILT_IN = (
    QuickJob(
        "Gold Coast leads",
        "Go to google.com/maps and search for \"{business} in {area}\". In the results list on the "
        "left, a business that has a website shows a Website button; skip those. Scroll the list and "
        "find {count} businesses with no Website button. The phone number is usually in the list "
        "too; only open a business if its phone isn't shown. For each one, give the business name, "
        "suburb and phone number.",
        "Businesses with no website, with their phone numbers. Pick a trade; the area can be any "
        "suburb.",
        (Blank("business", "What kind of business?", "plumbers", "one trade works best",
               choices=TRADES),
         Blank("area", "Where?", "Gold Coast", "the whole Gold Coast, or a suburb like Coomera"),
         Blank("count", "How many?", "5")),
    ),
    QuickJob(
        "Fight-week check",
        "Go to tapology.com and open {event}. List any bouts that were cancelled, any late "
        "replacement opponents, and any fighters who missed weight, with the fighter names.",
        "Late changes and weigh-in misses for a UFC card, from Tapology.",
        (Blank("event", "Which event?", "the next UFC event", "or a name like UFC 324"),),
    ),
    QuickJob(
        "Odds snapshot",
        "Go to {site} and find the current odds for {fighter1} vs {fighter2}. Tell me both "
        "fighters' odds. Only read the odds: don't sign in and don't place a bet.",
        "Reads the current odds for one fight. It never signs in or bets.",
        (Blank("fighter1", "First fighter?"),
         Blank("fighter2", "Second fighter?"),
         Blank("site", "Which site?", "sportsbet.com.au")),
    ),
    QuickJob(
        "Fighter facts",
        "Go to ufcstats.com and find {fighter}. Tell me their record, height, reach, stance "
        "and the results of their last 3 fights.",
        "Record, reach, stance and last 3 results from UFCStats.",
        (Blank("fighter", "Which fighter?"),),
    ),
)


def short_title(text: str, width: int = 26) -> str:
    """A chip title for a saved job: its first few words."""
    one_line = " ".join(text.split())
    if len(one_line) <= width:
        return one_line
    cut = one_line[:width].rsplit(" ", 1)[0] or one_line[:width]
    return cut + "…"


def add_saved(saved: list, text: str) -> tuple[bool, str]:
    """Add a job to the saved list. Returns (added, message)."""
    text = text.strip()
    if not text:
        return False, "Type a job first, then save it."
    if any(s.get("text") == text for s in saved):
        return False, "That job is already saved."
    if len(saved) >= MAX_SAVED:
        return False, f"You have {MAX_SAVED} saved jobs. Right-click one to delete it first."
    saved.append({"title": short_title(text), "text": text})
    return True, "Saved. It's in the quick jobs row now."
