"""Batch leads: one short leads job per suburb, every lead saved into one spreadsheet.

Short jobs stay on track; one long job would run out of memory and lose the thread. The
spreadsheet is a plain CSV that Excel opens. A business already in it (same phone, or same
name when there's no phone) is never added twice, even across batches.
"""

import csv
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


class LeadsSheet:
    """One CSV per trade. Opening an old one keeps what's in it, so nothing is listed twice."""

    def __init__(self, trade: str, folder: Path | None = None):
        safe = re.sub(r"[^\w ]", "", trade).strip() or "leads"
        self.path = (folder or leads_dir()) / f"{safe} leads.csv"
        self.seen: set[str] = set()
        if self.path.exists():
            with open(self.path, newline="", encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    self.seen.add(Lead(row.get("Business", ""), "", row.get("Phone", "")).key())

    def add(self, leads: list[Lead], trade: str, searched: str, today: date | None = None) -> list[Lead]:
        new = []
        for lead in leads:
            k = lead.key()
            if k in self.seen:
                continue
            self.seen.add(k)
            new.append(lead)
        if not new:
            return new
        first = not self.path.exists()
        with open(self.path, "a", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            if first:
                w.writerow(COLUMNS)
            for lead in new:
                w.writerow([lead.name, lead.suburb, lead.phone, trade, searched, nice_date(today or date.today())])
        return new


def saved_sheets(folder: Path | None = None) -> list[tuple[str, int, date, Path]]:
    """Every leads spreadsheet so far, newest first: (trade, how many leads, last added to, file)."""
    out = []
    for path in (folder or leads_dir()).glob("*leads.csv"):
        trade = path.stem.removesuffix("leads").strip() or "leads"
        try:
            with open(path, newline="", encoding="utf-8-sig") as f:
                count = sum(1 for _ in csv.DictReader(f))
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
        if self.fails >= 2:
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
        lines += [f"{lead.name} | {lead.suburb} | {lead.phone or 'no phone shown'}" for lead in self.found]
        if not self.found:
            lines.append("No new leads this time. Businesses already in the spreadsheet aren't added twice.")
        return "\n".join(lines)
