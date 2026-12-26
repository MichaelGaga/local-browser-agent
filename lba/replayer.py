"""Plays a recording once for each set of fill-ins (say, each suburb), in the app's browser.

The steps run straight in the browser, without the model. The model is only used if a step
breaks (Fara does just that one step, and the recording learns the new button) and, if the
recording has a question, for one quick read of the last page per run.
"""

import asyncio
import copy
import logging
import time
from datetime import date
from pathlib import Path
from typing import Callable, Optional

from . import batch, recorder
from .config import Config
from .runner import JobRunner, Step, install_reply_fix, plain_error, run_folder

log = logging.getLogger(__name__)

REPAIR_STEPS = 6
REPAIR_ASK = ("On the page that's open now, do only this one step, then stop at once with the terminate "
              "action: {what}. Don't open any other page and don't do anything else.")


class Replay:
    """One press of a recording's chip: maybe several runs (one per suburb)."""

    def __init__(self, cfg: Config, endpoint: dict, session, rec: recorder.Recording, runs: list, *,
                 on_step: Callable[[Step], None], on_done: Callable[[str, Path], None],
                 on_error: Callable[[str, Optional[Path]], None], ask: Callable[[str], str] = lambda q: ""):
        self.cfg, self.endpoint, self.session, self.rec, self.runs = cfg, endpoint, session, rec, runs
        self.on_step, self.on_done, self.on_error, self.ask = on_step, on_done, on_error, ask
        self.run_dir: Optional[Path] = None
        self._future = None
        self.repaired: list = []          # (step number, words)
        self._n = 0
        self._parts: list = []            # what each run so far found

    # ---- the same face as JobRunner, so the window treats it like any job ----

    def start(self, _text: str = "") -> Path:
        self.run_dir = run_folder(f"Replay {recorder.safe_name(self.rec.title)[:30]}")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._future = self.session.submit(self._guarded())
        return self.run_dir

    def stop(self) -> None:
        if self._future is not None:
            self._future.cancel()

    def busy(self) -> bool:
        return self._future is not None and not self._future.done()

    # ----

    async def _guarded(self) -> None:
        try:
            text = await self._all()
            self.on_done(text, self.run_dir)
        except asyncio.CancelledError:
            self.on_error(self._so_far(self.session.error or "Stopped."), self.run_dir)
        except recorder.StepFailed as e:
            self.on_error(self._so_far(f"Replay stopped: {e}, and the agent couldn't do that step either. "
                                       "The pictures show where it got to."), self.run_dir)
        except Exception as e:  # shown in plain words
            log.exception("replay failed")
            self.on_error(self._so_far(f"Replay stopped: {plain_error(e)}"), self.run_dir)

    def _so_far(self, why: str) -> str:
        """A replay that stops partway still gives what the runs before it found."""
        return why + (f"\n\nBefore that, {len(self._parts)} of {len(self.runs)} runs finished:\n\n"
                      + "\n\n".join(self._parts) if self._parts else "")

    def _step(self, action: str, thought: str, shot: Optional[Path] = None) -> None:
        self._n += 1
        self.on_step(Step(self._n, thought, action, {}, shot))

    async def _all(self) -> str:
        env = self.session.env
        rec_ = self.session.recorder
        await rec_.install(env)
        started = time.monotonic()
        parts, total_new, sheet = self._parts, 0, None
        for k, answers in enumerate(self.runs, 1):
            label = ", ".join(v for v in answers.values() if v) or self.rec.title
            head = f"Run {k} of {len(self.runs)}: {label}" if len(self.runs) > 1 else label
            shots = self.run_dir / f"run_{k}"
            shots.mkdir(exist_ok=True)
            t0 = time.monotonic()

            def on_step(i, act, pic, _a=answers, _h=head):
                self._step(act.words(_a), f"{_h} · step {i} of {len(self.rec.acts)} · no model", pic)

            fixed = await recorder.replay(env, self.rec, answers, on_step=on_step,
                                          repair=self._repair, shots=shots)
            for i in fixed:
                self.repaired.append((i, self.rec.acts[i - 1].words(answers)))
            secs = time.monotonic() - t0
            line = f"{label}: done in {secs:.0f} s"
            if self.rec.question.strip():
                found = await self._ask_page(recorder.fill(self.rec.question, answers))
                self._step("Read the page", f"{head} · one quick read by the model:\n{found[:400]}")
                area = answers.get("area") or label
                leads = batch.parse_leads(found, area)
                if leads:
                    sheet = sheet or batch.LeadsSheet(self.rec.title)
                    new = sheet.add(leads, answers.get("business", self.rec.title), area, date.today())
                    total_new += len(new)
                    line += f", {len(leads)} found ({len(new)} new)"
                parts.append(line + "\n" + found.strip())
            else:
                parts.append(line)
        if self.repaired:
            self.rec.save()
        took = time.monotonic() - started
        head = f"Replayed “{self.rec.title}” {len(self.runs)} time{'s' if len(self.runs) != 1 else ''} in {took:.0f} s."
        if sheet is not None:
            head += f" {total_new} new leads saved to:\n{sheet.path}"
            if sheet.note:
                head += f"\n{sheet.note}"
        if self.repaired:
            fixes = "; ".join(f"step {i} ({w})" for i, w in self.repaired)
            head += f"\n\nA button had moved, so the agent did {fixes} and the recording now uses the new one."
        (self.run_dir / "answer.txt").write_text(head + "\n\n" + "\n\n".join(parts), encoding="utf-8")
        return head + "\n\n" + "\n\n".join(parts)

    async def _repair(self, act: recorder.Act, answers: dict) -> Optional[dict]:
        """Fara does just this one step; the recorder notes which button it used."""
        what = act.words(answers)
        self._step(f"Fixing: {what}", "The recorded button wasn't found, so the agent is doing this one step.")
        cfg = copy.copy(self.cfg)
        cfg.max_steps = REPAIR_STEPS
        runner = JobRunner(cfg, self.endpoint, on_step=lambda s: self._step(s.action, s.thought, s.screenshot),
                           ask=self.ask, on_done=lambda a, d: None, on_error=lambda m, d: None,
                           session=self.session)
        runner.run_dir = self.run_dir / f"fix_{self._n}"
        job = REPAIR_ASK.format(what=what)
        try:
            return await recorder.capture_one(self.session.recorder, act.kind, lambda: runner._run(job))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("repair failed")
            return None

    async def _ask_page(self, question: str) -> str:
        from fara.agents.computer_agent.utils import extract_from_page
        from fara.clients.create_utils import create_client_from_config

        install_reply_fix()
        md = await self.session.env.get_page_markdown()
        client = create_client_from_config(self.endpoint)
        try:
            return await extract_from_page(md, question, client)
        except Exception as e:
            return f"(Couldn't read the page with the model: {e})"
