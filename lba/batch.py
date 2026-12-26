"""Batch leads: one short leads job per suburb, every lead saved into one spreadsheet.

Short jobs stay on track; one long job would run out of memory and lose the thread. The
spreadsheet is a plain CSV that Excel opens. A business already in it (same phone, or same
name when there's no phone) is never added twice, even across batches.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from . import quick_jobs
from .paths import leads_dir

COLUMNS = ["Business", "Suburb", "Phone", "Trade", "Searched in", "Found on"]
PHONE = re.compile(r"(?:\+?61[\s-]?|\(?0)\(?\d\)?[\d\s-]{7,12}\d|\b1[38]00[\s\d]{6,8}\d|\b13\s?\d{2}\s?\d{2}\b")
LEADS = next(j for j in quick_jobs.BUILT_IN if j.title == "Gold Coast leads")


def nice_date(d: date) -> str:
    return d.strftime("%d-%b-%Y")


def phone_key(phone: str) -> str:
    """Digits only, with +61 written the Australian way (0410 208 177), so the same number matches."""
    digits = re.sub(r"\D", "", phone)
    if digits.startswith("61") and len(digits) >= 10:
        digits = "0" + digits[2:]
    return digits


def tidy_phone(phone: str) -> str:
    d = phone_key(phone)
    if len(d) == 10 and d.startswith("04"):
        return f"{d[:4]} {d[4:7]} {d[7:]}"
    if len(d) == 10 and d.startswith("0"):
        return f"({d[:2]}) {d[2:6]} {d[6:]}"
    return phone.strip()


@dataclass
class Lead:
    name: str
    suburb: str
    phone: str

    def key(self) -> str:
        return phone_key(self.phone) or "name:" + re.sub(r"\W", "", self.name.lower())


def _clean(text: str) -> str:
    return text.strip().strip("*-•#`\"' ").strip()


def parse_leads(answer: str, area: str) -> list[Lead]:
    """Pull 'name | suburb | phone' lines out of the agent's answer. Lines without bars still
    count when they hold a phone number: the name is the text before it."""
    out: list[Lead] = []
    for line in answer.splitlines():
        line = re.sub(r"^\s*(?:\d+[.)]|[-*•])\s*", "", line).strip()
        if not line or set(line) <= set("|-: "):
            continue
        if "|" in line:
            parts = [_clean(p) for p in line.strip("|").split("|")]
            if len(parts) < 2 or parts[0].lower() in ("name", "business", "business name"):
                continue
            phone = next((p for p in parts[1:] if PHONE.search(p)), "")
            rest = [p for p in parts[1:] if p and p != phone]
            suburb = rest[0] if rest else ""
            if suburb.lower() in ("not shown", "n/a", "unknown", "-", "none"):
                suburb = ""
            out.append(Lead(parts[0], suburb or area, tidy_phone(phone) if phone else ""))
            continue
        m = PHONE.search(line)
        if m:
            name = _clean(re.split(r"[,(–—:]| - ", line[:m.start()])[0])
            if name and not name.lower().startswith(("phone", "ran out", "i ")):
                out.append(Lead(name, area, tidy_phone(m.group(0))))
    return [lead for lead in out if lead.name and lead.name.lower() not in ("name", "business")]


def read_rows(path: Path) -> list[list]:
    """A leads file's rows, without its headings. Excel can save one in Windows' own letters, so both are read."""
    try:
        data = path.read_bytes()
    except OSError:
        return []
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    return [[row.get(c) or "" for c in COLUMNS] for row in csv.DictReader(io.StringIO(text, newline=""))]


class LeadsSheet:
    """One CSV per trade. Opening an old one keeps what's in it, so nothing is listed twice."""

    def __init__(self, trade: str, folder: Path | None = None):
        safe = re.sub(r"[^\w ]", "", trade).strip() or "leads"
        self.path = (folder or leads_dir()) / f"{safe} leads.csv"
        # Excel locks a spreadsheet while it's open. Leads that can't go in yet wait in this file
        # beside it, and go in the next time the sheet is free.
        self.waiting_path = self.path.with_name(f"{safe} - waiting to be added.csv")
        self.save([])
        self.seen = {Lead(row[0], "", row[2]).key() for row in read_rows(self.path) + read_rows(self.waiting_path)}

    def save(self, rows: list[list]) -> None:
        """Puts these rows, and any that are waiting, in the spreadsheet, or keeps them waiting if it's locked."""
        rows = read_rows(self.waiting_path) + rows
        if not rows:
            return
        try:
            head = [] if self.path.exists() else [COLUMNS]
            with open(self.path, "a", newline="", encoding="utf-8-sig") as f:
                csv.writer(f).writerows(head + rows)
            self.waiting_path.unlink(missing_ok=True)
        except OSError:
            with open(self.waiting_path, "w", newline="", encoding="utf-8-sig") as f:
                csv.writer(f).writerows([COLUMNS] + rows)

    def add(self, leads: list[Lead], trade: str, searched: str, today: date | None = None) -> list[Lead]:
        new = []
        for lead in leads:
            k = lead.key()
            if k in self.seen:
                continue
            self.seen.add(k)
            new.append(lead)
        day = nice_date(today or date.today())
        self.save([[lead.name, lead.suburb, lead.phone, trade, searched, day] for lead in new])
        return new

    @property
    def note(self) -> str:
        """What to say when some leads couldn't go in yet."""
        n = len(read_rows(self.waiting_path))
        return (f"The spreadsheet was open, so {n} lead{'s are' if n != 1 else ' is'} waiting beside it. Close it, and "
                "they go in next time you open the Leads page." if n else "")


def add_waiting(folder: Path | None = None) -> None:
    """Leads that waited because their spreadsheet was open go in now, if it's been closed."""
    for path in (folder or leads_dir()).glob("* - waiting to be added.csv"):
        LeadsSheet(path.name.removesuffix(" - waiting to be added.csv"), path.parent)


def saved_sheets(folder: Path | None = None) -> list[tuple[str, int, date, Path]]:
    """Every leads spreadsheet so far, newest first: (trade, how many leads, last added to, file)."""
    out = []
    for path in (folder or leads_dir()).glob("*leads.csv"):
        trade = path.stem.removesuffix("leads").strip() or "leads"
        try:
            count = len(read_rows(path))
            out.append((path.stat().st_mtime, (trade, count, date.fromtimestamp(path.stat().st_mtime), path)))
        except (OSError, ValueError, csv.Error):
            continue
    return [row for _, row in sorted(out, key=lambda x: x[0], reverse=True)]


@dataclass
class Batch:
    trade: str
    suburbs: list
    per_suburb: str = "5"
    sheet: LeadsSheet = None
    done: int = 0
    found: list = field(default_factory=list)
    stopped: bool = False
    fails: int = 0
    why: str = ""

    def __post_init__(self):
        if self.sheet is None:
            self.sheet = LeadsSheet(self.trade)

    @property
    def current(self) -> str:
        return self.suburbs[self.done] if self.done < len(self.suburbs) else ""

    def job_text(self) -> str:
        return LEADS.fill({"business": self.trade, "area": self.current, "count": self.per_suburb})

    def record(self, answer: str, ok: bool = True) -> list[Lead]:
        """Save the leads from the job that just ran, then move on to the next suburb.
        Two jobs in a row that fail (say the model PC is off) stop the batch."""
        new = self.sheet.add(parse_leads(answer, self.current), self.trade, self.current)
        self.found += new
        self.fails = 0 if ok else self.fails + 1
        if self.fails >= 2 and not self.stopped:          # not when he pressed Stop himself
            self.stopped = True
            self.why = "Two jobs in a row failed, so the batch stopped. Check the model PC is on."
        if not self.stopped or ok:
            self.done += 1
        return new

    def finished(self) -> bool:
        return self.stopped or self.done >= len(self.suburbs)

    def progress(self) -> str:
        return (f"Batch: {self.trade} in {self.current} ({self.done + 1} of {len(self.suburbs)}), "
                f"{len(self.found)} new leads so far")

    def summary(self) -> str:
        head = (f"Batch stopped after {self.done} of {len(self.suburbs)} suburbs." if self.stopped
                else f"Batch done: {self.trade} in {len(self.suburbs)} suburbs.")
        lines = [f"{head} {len(self.found)} new leads with no website, saved to:", str(self.sheet.path), ""]
        if self.why:
            lines[0:0] = [self.why]
        if self.sheet.note:
            lines.insert(-1, self.sheet.note)
        lines += [f"{lead.name} | {lead.suburb} | {lead.phone or 'no phone shown'}" for lead in self.found]
        if not self.found:
            lines.append("No new leads this time. Businesses already in the spreadsheet aren't added twice.")
        return "\n".join(lines)
