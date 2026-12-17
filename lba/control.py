"""Who drives the browser: you or the agent.

Fara checks in before every step. If you've taken control (or the page is asking a
person to prove they're human), it waits there until you press Hand back. An action
Fara had already planned while you took over is skipped, because the page has changed
under it; on its next step it looks at the page fresh, with a note that you stepped in.
"""

import asyncio
from typing import Callable, Optional

NOTE = ("Note: the user took control of the browser for a while and may have changed the page "
        "(for example signed in or passed a check). Look at the current screenshot and carry on "
        "with the task from here.")
SKIPPED = "Skipped: the user took control of the browser before this action ran."

# Pages that are a "prove you're a person" check. These are always handed to you.
CHECK_URLS = ("google.com/sorry", "/recaptcha/api2/anchor", "/recaptcha/enterprise/anchor",
              "/recaptcha/api2/bframe", "hcaptcha.com/captcha", "challenges.cloudflare.com",
              "arkoselabs.com", "funcaptcha.com", "geo.captcha-delivery.com", "perimeterx.net")
CHECK_TITLES = ("just a moment", "attention required", "are you a robot", "verify you are human",
                "unusual traffic")


def looks_like_check(url: str, frame_urls: list, title: str) -> Optional[str]:
    """Plain-English reason if the page is asking for a human check, else None."""
    t = (title or "").strip().lower()
    for u in [url or ""] + [f for f in frame_urls if "size=invisible" not in f]:
        low = u.lower()
        if any(k in low for k in CHECK_URLS):
            return "This page wants you to prove you're a person"
    if any(k in t for k in CHECK_TITLES):
        return "This page wants you to prove you're a person"
    return None


async def page_check(env) -> Optional[str]:
    page = getattr(env, "_page", None)
    if page is None:
        return None
    try:
        frames = [f.url for f in page.frames]
        return looks_like_check(page.url, frames, await page.title())
    except Exception:
        return None


class Control:
    """Lives on the browser's own thread. The window talks to it through BrowserSession."""

    def __init__(self, on_driver: Callable[[str, str], None] = lambda who, why: None,
                 on_turn: Callable[[str], None] = lambda why: None):
        self.on_driver, self.on_turn = on_driver, on_turn
        self.go = asyncio.Event()
        self.go.set()
        self.serial = 0           # goes up each time you take control
        self.step_serial = 0
        self.needs_note = False
        self.agent = None         # the Fara agent while a job runs
        self.job_running = False

    @property
    def you_drive(self) -> bool:
        return not self.job_running or not self.go.is_set()

    # ---- from the window ----

    def take(self, why: str = "") -> None:
        if self.job_running and self.go.is_set():
            self.serial += 1
            self.go.clear()
            self.on_driver("you", why)

    def give_back(self) -> None:
        if not self.go.is_set():
            self.go.set()
            self.needs_note = True
            self.on_driver("agent", "")

    # ---- from the job ----

    def job_started(self, agent) -> None:
        self.agent, self.job_running = agent, True
        self.go.set()
        self.needs_note = False
        self.on_driver("agent", "")

    def job_ended(self) -> None:
        self.agent, self.job_running = None, False
        self.go.set()
        self.on_driver("idle", "")

    async def before_step(self, env) -> None:
        why = await page_check(env)
        if why and self.go.is_set():
            self.take(why)
            self.on_turn(why)
        await self.go.wait()
        self.step_serial = self.serial
        if self.needs_note and self.agent is not None:
            self.agent._pending_observation = NOTE
            self.needs_note = False

    async def before_action(self) -> bool:
        """Waits while you drive. True means you stepped in after Fara planned this action."""
        await self.go.wait()
        return self.serial != self.step_serial


_patched = False


def install() -> None:
    """Hooks the checks above into Fara's own loop (it already pauses before each step
    for captchas, so that pause point is used)."""
    global _patched
    if _patched:
        return
    from fara.agents.fara import fara15_agent as fa
    original_wait = fa.wait_for_captcha
    original_execute = fa.Fara15Agent._execute_action

    async def wait(env, *a, **kw):
        ctl = getattr(env, "_lba_control", None)
        if ctl is None:
            return await original_wait(env, *a, **kw)
        await ctl.before_step(env)
        return True

    async def execute(self, env, function_call):
        ctl = getattr(env, "_lba_control", None)
        if ctl is not None and await ctl.before_action():
            return False, SKIPPED
        return await original_execute(self, env, function_call)

    fa.wait_for_captcha = wait
    fa.Fara15Agent._execute_action = execute
    _patched = True
