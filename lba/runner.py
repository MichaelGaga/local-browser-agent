"""Runs one browser job with Microsoft's Fara agent, in a background thread.

Fara looks at a screenshot, decides one action (click, type, scroll, visit a page...),
does it with Playwright, and repeats until it has the answer. Before anything you
can't undo (buying, sending, booking) it stops and asks you; that comes through
`ask`, which the window answers with a pop-up.
"""

import asyncio
import json
import logging
import re
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .config import Config
from .dates import stamp
from .paths import runs_dir

FARA_LOGGER = "fara.agents.fara.fara15_agent"
STEP_RE = re.compile(r"Thought #(\d+):\s*(.*?)\nAction #\d+: executing tool '[^']*' with arguments (\{.*\})", re.S)


@dataclass
class Step:
    number: int
    thought: str
    action: str          # plain-English line, e.g. "Click at (412, 230)"
    raw: dict
    screenshot: Optional[Path]


def describe(args: dict) -> str:
    a = args.get("action", "?")
    if a in ("left_click", "double_click", "right_click", "triple_click", "mouse_move"):
        word = {"left_click": "Click", "double_click": "Double-click", "right_click": "Right-click",
                "triple_click": "Triple-click", "mouse_move": "Move mouse"}[a]
        return f"{word} at {tuple(args.get('coordinate', []))}"
    if a == "type":
        return f"Type \"{args.get('text', '')}\""
    if a == "key":
        return "Press " + "+".join(args.get("keys", []))
    if a in ("scroll", "hscroll"):
        try:                                  # Fara counts up as plus and down as minus
            down = float(args.get("pixels", 0)) < 0
        except (TypeError, ValueError):
            return "Scroll"
        return ("Scroll down" if down else "Scroll up") if a == "scroll" else "Scroll sideways"
    if a == "visit_url":
        return f"Open {args.get('url', '')}"
    if a == "web_search":
        return f"Search for \"{args.get('query', '')}\""
    if a == "history_back":
        return "Go back"
    if a == "read_page_answer_question":
        return f"Read the page: {args.get('question', '')}"
    if a == "pause_and_memorize_fact":
        return f"Note: {args.get('fact', '')}"
    if a == "ask_user_question":
        return f"Ask you: {args.get('question', '')}"
    if a == "wait":
        return "Wait"
    if a == "terminate":
        return "Done"
    return a


class _StepHandler(logging.Handler):
    def __init__(self, run_dir: Path, on_step: Callable[[Step], None]):
        super().__init__(logging.DEBUG)
        self.run_dir, self.on_step = run_dir, on_step

    def emit(self, record):
        m = STEP_RE.search(record.getMessage())
        if not m:
            return
        n = int(m.group(1))
        try:
            args = json.loads(m.group(3))
        except Exception:
            args = {"action": "?"}
        shot = self.run_dir / f"screenshot_{n}_pre.png"
        self.on_step(Step(n, m.group(2).strip(), describe(args), args, shot if shot.exists() else None))


def fix_reply(message) -> None:
    """Fara reads "thoughts, then <tool_call>{...}</tool_call>" from the reply text.
    Some servers (Ollama, some llama.cpp settings) move the thinking into a separate
    field or turn the tool call into structured data. Put it back the way Fara expects."""
    content = getattr(message, "content", None) or ""
    if "<tool_call>" in content:
        return
    extra = getattr(message, "model_extra", None) or {}
    thinking = (getattr(message, "reasoning_content", None) or extra.get("reasoning_content")
                or getattr(message, "reasoning", None) or extra.get("reasoning") or "")
    calls = getattr(message, "tool_calls", None) or []
    call_text = ""
    if calls:
        fn = calls[0].function
        try:
            args = json.loads(fn.arguments) if isinstance(fn.arguments, str) else fn.arguments
        except ValueError:
            args = fn.arguments
        call_text = "<tool_call>\n" + json.dumps({"name": fn.name, "arguments": args}) + "\n</tool_call>"
    if thinking and "<tool_call>" in thinking and not call_text:
        message.content = thinking.strip() if not content else thinking.strip() + "\n" + content
    elif thinking or call_text:
        message.content = "\n".join(p for p in (thinking.strip(), content.strip(), call_text) if p)


_patched = False


def install_reply_fix() -> None:
    global _patched
    if _patched:
        return
    from fara.clients import wrapper
    original = wrapper.ChatCompletionClient.create

    async def create(self, *a, **kw):
        result = await original(self, *a, **kw)
        try:
            fix_reply(result.content)
        except Exception:
            pass
        return result

    wrapper.ChatCompletionClient.create = create
    _patched = True


def run_folder(job: str) -> Path:
    slug = re.sub(r"[^A-Za-z0-9 ]+", "", job)[:40].strip() or "job"
    p = runs_dir() / f"{stamp()} - {slug}"
    if p.exists():
        p = p.with_name(p.name + f" {uuid.uuid4().hex[:4]}")
    return p


WRAP_UP_STEPS = 3
READ_ANSWER_CHARS = 3000  # how much of a "read the page" answer the agent keeps (Fara's own is 1000)
WRAP_UP_ASK = ("You have run out of steps. Stop browsing now and finish with the terminate action. "
               "In your answer, give everything you found so far that answers the task, and say "
               "what is still missing.")


class JobRunner:
    """One job at a time. Callbacks are called from the worker thread.

    With a BrowserSession the job runs in the app's shared browser (the one in the left
    pane), and you can take control and hand back while it works. Without one it opens
    a browser of its own for the job (used by the tests)."""

    def __init__(self, cfg: Config, endpoint: dict, *,
                 on_step: Callable[[Step], None],
                 ask: Callable[[str], str],
                 on_done: Callable[[str, Path], None],
                 on_error: Callable[[str, Optional[Path]], None],
                 on_frame: Optional[Callable[[bytes], None]] = None,
                 env_factory=None, session=None):
        self.cfg, self.endpoint = cfg, endpoint
        self.on_step, self.ask, self.on_done, self.on_error = on_step, ask, on_done, on_error
        self.on_frame = on_frame
        self.session = session
        self.env_factory = env_factory or self._playwright_env
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._task: Optional[asyncio.Task] = None
        self._future = None
        self.thread: Optional[threading.Thread] = None
        self.run_dir: Optional[Path] = None

    def _playwright_env(self):
        from .browser import make_env
        return make_env(self.cfg)

    def start(self, job: str) -> Path:
        self.run_dir = run_folder(job)
        if self.session is not None:
            self._future = self.session.submit(self._guarded(job))
            return self.run_dir
        self.thread = threading.Thread(target=self._thread_main, args=(job,), daemon=True)
        self.thread.start()
        return self.run_dir

    def stop(self) -> None:
        if self._future is not None:
            self._future.cancel()
        elif self._loop and self._task:
            self._loop.call_soon_threadsafe(self._task.cancel)

    def busy(self) -> bool:
        if self._future is not None:
            return not self._future.done()
        return bool(self.thread and self.thread.is_alive())

    async def _guarded(self, job: str) -> None:
        try:
            await self._run(job)
        except asyncio.CancelledError:
            self.on_error(self.session.error or "Stopped.", self.run_dir)
        except Exception as e:  # shown to the user in plain words
            self.on_error(plain_error(e), self.run_dir)

    def _thread_main(self, job: str) -> None:
        self._loop = asyncio.new_event_loop()
        try:
            self._task = self._loop.create_task(self._run(job))
            self._loop.run_until_complete(self._task)
        except asyncio.CancelledError:
            self.on_error("Stopped.", self.run_dir)
        except Exception as e:  # shown to the user in plain words
            self.on_error(plain_error(e), self.run_dir)
        finally:
            self._loop.close()
            self._loop = None

    async def _run(self, job: str) -> None:
        from fara.agents.fara.fara15_agent import Fara15Agent, Fara15AgentConfig
        from fara.core.data_point import SolverStatus, Task, UserMessage, UserMessageType
        from fara.core.run_context import RunContext

        from . import control

        install_reply_fix()
        control.install()
        run_dir = self.run_dir
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "job.txt").write_text(job, encoding="utf-8")

        log = logging.getLogger(FARA_LOGGER)
        log.setLevel(logging.DEBUG)
        handler = _StepHandler(run_dir, self.on_step)
        log.addHandler(handler)

        shared = self.session is not None
        env = self.session.env if shared else self.env_factory()
        ctl = self.session.control if shared else None
        agent = Fara15Agent(Fara15AgentConfig(
            client_config=self.endpoint, max_rounds=self.cfg.max_steps,
            identity="fara_qwen35", critical_points="fara-1.5", save_screenshots=True,
            max_observation_chars=READ_ANSWER_CHARS))
        ctx = None
        feed = None
        try:
            if not shared:
                await env.initialize()
                if self.on_frame and hasattr(env, "_page"):   # live view in the app window
                    from .live import LiveFeed
                    feed = LiveFeed(env, self.on_frame)
                    feed.start()
            ctx = RunContext.create(environment=env, task=Task(task_id=uuid.uuid4().hex, instruction=job),
                                    output_dir=run_dir)
            await agent.initialize(ctx)
            if ctl is not None:
                ctl.job_started(agent)
            answer, _, _ = await agent.run(ctx)
            while ctx.solver_log.status == SolverStatus.WAITING_FOR_USER:
                question = answer.replace("I asked the user: ", "", 1)
                reply = await asyncio.to_thread(self.ask, question)
                if not reply:
                    answer = "Stopped: you chose not to go ahead."
                    break
                ctx.add_observation(UserMessage(content=reply,
                                                message_type=UserMessageType.CRITICAL_POINT_RESPONSE))
                answer, _, _ = await agent.run(ctx)
            if ran_out(ctx):
                answer = await self._wrap_up(agent, ctx)
            (run_dir / "answer.txt").write_text(answer, encoding="utf-8")
            self.on_done(answer, run_dir)
        finally:
            log.removeHandler(handler)
            if ctl is not None:
                ctl.job_ended()
            if feed is not None:
                await feed.stop()
            if ctx is not None:
                try:
                    await agent.close(ctx)
                except Exception:
                    pass
            if not shared:
                try:
                    await env.close()
                except Exception:
                    pass


    async def _wrap_up(self, agent, ctx) -> str:
        """Out of steps: Fara's own "answer" would be its last click. Give it a couple more
        steps to stop and say what it found, and say plainly that it ran out."""
        from fara.core.data_point import UserMessage, UserMessageType

        limit = agent.config.max_rounds
        agent.config.max_rounds = limit + WRAP_UP_STEPS
        ctx.add_observation(UserMessage(content=WRAP_UP_ASK, message_type=UserMessageType.FOLLOWUP_TASK))
        answer, _, _ = await agent.run(ctx)
        if ran_out(ctx):
            return (f"Ran out of steps ({limit}) before finishing, and it couldn't sum up what it found. "
                    "The screenshots show how far it got. Try a smaller job.")
        return f"Ran out of steps ({limit}) before finishing. What it found so far:\n\n{answer}"


def ran_out(ctx) -> bool:
    """True when the job stopped because it hit the step limit, not because Fara finished."""
    from fara.core.data_point import get_actions

    actions = get_actions(ctx.solver_log.events)
    return bool(actions) and actions[-1].action_name not in ("terminate", "ask_user_question")


def plain_error(e: Exception) -> str:
    text = f"{type(e).__name__}: {e}"
    if "TargetClosed" in text or "has been closed" in text:
        return "The agent's browser was closed, so the job stopped. Press Run job to open it again."
    if "Connection" in text or "connect" in text.lower():
        return ("Couldn't reach the model. It may still be loading, it stopped, or the PC with "
                "the graphics card dropped off the network. Check it's on, then run the job again.")
    if "Executable doesn't exist" in text:
        return "The agent's browser isn't installed. Run setup again."
    return text
