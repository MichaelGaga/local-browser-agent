"""Every past job, read back from its run folder: what you asked, the answer and the pictures.

Each job already keeps a folder with its pictures, job.txt and answer.txt. When a job ends the
window adds run.json with the rest (each step's words, how long it took, whether it finished).
Folders from before 0.6.0 have no run.json; what they do have is still shown.
"""

import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .dates import read_stamp
from .paths import runs_dir

NOTE = "run.json"


@dataclass
class PastRun:
    folder: Path
    when: datetime
    title: str                    # what the list shows
    job: str                      # the words it can be run again with
    answer: str = ""
    ok: bool = True
    took: str = ""
    recording: str = ""           # the recording it replayed, if it was one
    steps: list = field(default_factory=list)      # (caption, picture path or None), oldest first

    @property
    def first_line(self) -> str:
        return first_line(self.answer)


def first_line(text: str) -> str:
    return next((line.strip(" -*#").replace("**", "") for line in text.splitlines() if line.strip()), "")


def save(folder: Path, *, title: str, job: str, answer: str, ok: bool, took: str, steps: list,
         recording: str = "") -> None:
    """Keeps what the window knows about a job that just ended. Harmless if the folder can't be written."""
    def place(pic):
        try:
            return str(Path(pic).relative_to(folder)) if pic else None
        except ValueError:
            return str(pic)
    note = {"title": title, "job": job, "answer": answer, "ok": ok, "took": took, "recording": recording,
            "steps": [[caption, place(pic)] for caption, pic in steps]}
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / NOTE).write_text(json.dumps(note, indent=1), encoding="utf-8")
    except OSError:
        pass


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _number(path: Path) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", path.stem)) or (0,)


def _old_steps(folder: Path) -> list:
    """Step pictures from a folder with no run.json: the agent's, or a replay's."""
    pics = sorted(folder.glob("screenshot_*_pre.png"), key=_number)
    if pics:
        return [(f"Step {_number(p)[0]}", str(p)) for p in pics]
    runs = sorted((p for p in folder.glob("run_*") if p.is_dir()), key=lambda p: _number(p))
    return [(f"Run {_number(r)[0]}, step {_number(p)[0]}", str(p)) for r in runs
            for p in sorted(r.glob("step_*.png"), key=_number)]


def load(folder: Path) -> PastRun:
    when = read_stamp(folder.name) or datetime.fromtimestamp(folder.stat().st_mtime)
    try:
        d = json.loads((folder / NOTE).read_text(encoding="utf-8"))
        steps = [(str(c), str(folder / p) if p else None) for c, p in d.get("steps", [])]
        return PastRun(folder, when, d.get("title") or d.get("job", ""), d.get("job", ""), d.get("answer", ""),
                       bool(d.get("ok", True)), d.get("took", ""), d.get("recording", ""), steps)
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    job, answer = _text(folder / "job.txt"), _text(folder / "answer.txt")
    title = job or folder.name.split(" - ", 1)[-1]
    recording = title[len("Replay "):] if not job and title.startswith("Replay ") else ""
    return PastRun(folder, when, title, job, answer or "This job stopped before it had an answer.",
                   bool(answer), "", recording, _old_steps(folder))


def load_all(root: Path | None = None, limit: int = 300) -> list[PastRun]:
    """Newest first."""
    out = []
    for p in (root or runs_dir()).iterdir():
        if p.is_dir():
            try:
                out.append((load_time(p), p))
            except OSError:
                continue
    out.sort(key=lambda x: x[0], reverse=True)
    return [load(p) for _, p in out[:limit]]


def load_time(folder: Path) -> tuple:
    """Folder names only hold minutes, so the folder's own time settles two jobs in the same minute."""
    made = folder.stat().st_mtime
    return (read_stamp(folder.name) or datetime.fromtimestamp(made)).replace(second=0, microsecond=0), made


def delete(run: PastRun) -> None:
    shutil.rmtree(run.folder, ignore_errors=True)
