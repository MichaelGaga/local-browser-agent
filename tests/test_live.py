"""The live view: follows the agent's page, acknowledges every picture, sends at most ~12 a second."""

import asyncio
import base64


class FakeSession:
    def __init__(self, log):
        self.log, self.handlers = log, {}

    def on(self, name, fn):
        self.handlers[name] = fn

    async def send(self, method, params=None):
        self.log.append((method, params))

    async def detach(self):
        self.log.append(("detach", None))

    def push(self, n):
        self.handlers["Page.screencastFrame"]({"data": base64.b64encode(b"jpeg%d" % n).decode(), "sessionId": n})


class FakeContext:
    def __init__(self, log):
        self.log, self.sessions = log, []

    async def new_cdp_session(self, page):
        s = FakeSession(self.log)
        self.sessions.append(s)
        return s


class FakePage:
    def __init__(self, ctx):
        self.context = ctx

    def is_closed(self):
        return False


class Env:
    _page = None


def test_feed_follows_new_tabs_and_acks():
    from lba.live import LiveFeed

    async def go():
        log, frames = [], []
        ctx = FakeContext(log)
        env = Env()
        env._page = FakePage(ctx)
        feed = LiveFeed(env, frames.append, fps=1000)
        feed.start()
        await asyncio.sleep(0.1)
        assert log[0][0] == "Page.startScreencast" and log[0][1]["format"] == "jpeg"
        ctx.sessions[0].push(1)
        await asyncio.sleep(0.05)
        assert frames == [b"jpeg1"]
        assert ("Page.screencastFrameAck", {"sessionId": 1}) in log
        # The agent opens a new tab: the feed moves to it.
        env._page = FakePage(ctx)
        await asyncio.sleep(0.4)
        assert len(ctx.sessions) == 2 and ("Page.stopScreencast", None) in log
        ctx.sessions[1].push(2)
        await asyncio.sleep(0.05)
        assert frames[-1] == b"jpeg2"
        await feed.stop()
        assert log[-1] == ("detach", None)

    asyncio.run(go())


def test_feed_limits_frame_rate():
    from lba.live import LiveFeed

    async def go():
        log, frames = [], []
        env = Env()
        env._page = FakePage(FakeContext(log))
        feed = LiveFeed(env, frames.append, fps=12)
        feed.start()
        await asyncio.sleep(0.1)
        s = env._page.context.sessions[0]
        for n in range(30):            # a burst of 30 pictures at once
            s.push(n)
        await asyncio.sleep(0.05)
        assert len(frames) == 1        # only one gets drawn
        assert sum(1 for m, _ in log if m == "Page.screencastFrameAck") == 30   # but all are answered
        await feed.stop()

    asyncio.run(go())
