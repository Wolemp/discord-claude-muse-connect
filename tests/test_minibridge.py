"""Tests for bridge/minibridge.py with the real discord.py classes but no network.

Skipped when discord.py is not installed (`pip install -r bridge/requirements.txt`).
"""
import asyncio
import datetime as dt
import pathlib
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bridge"))
sys.path.insert(0, str(ROOT / "tests"))
import core  # noqa: E402
from test_core import BOT, CHANNEL, OWNER, PARTNER, STRANGER, make_cfg  # noqa: E402

try:
    import discord  # noqa: F401
    import minibridge
except ImportError:                      # pragma: no cover
    discord = None


class FakeChannel:
    def __init__(self):
        self.id = CHANNEL
        self.sent = []

    async def send(self, text, **kw):
        self.sent.append(text)

    def typing(self):
        class _T:
            async def __aenter__(s):
                return s

            async def __aexit__(s, *a):
                return False
        return _T()


_ids = [5000]


def fake_message(channel, author_id, text, bot=False, mentions=()):
    _ids[0] += 1
    author = types.SimpleNamespace(id=author_id, bot=bot, name=f"u{author_id % 100}", display_name=f"U{author_id % 100}")
    return types.SimpleNamespace(
        id=_ids[0], channel=channel, author=author, content=text, webhook_id=None, reference=None,
        created_at=dt.datetime(2026, 11, 30, tzinfo=dt.timezone.utc),
        mentions=[types.SimpleNamespace(id=i, name=f"n{i % 100}", display_name=f"N{i % 100}") for i in mentions])


@unittest.skipIf(discord is None, "discord.py not installed")
class ClientWiringTest(unittest.TestCase):
    def test_intents_and_allowed_mentions(self):
        cfg = make_cfg(pathlib.Path(tempfile.mkdtemp()))
        client = minibridge.make_client(cfg, core.Room(cfg))
        self.assertTrue(client.intents.message_content)
        am = client.allowed_mentions
        self.assertFalse(am.everyone)
        self.assertFalse(am.roles)
        self.assertEqual(sorted(u.id for u in am.users), sorted([OWNER, PARTNER]))

    def test_message_to_reply(self):
        cfg = make_cfg(pathlib.Path(tempfile.mkdtemp()), DEBOUNCE_S=0)
        prompts = []

        def runner(c, prompt, resume_id):
            prompts.append(prompt)
            return core.ClaudeResult("@muse 確認お願いします", "sess-1", True)

        room = core.Room(cfg, runner=runner)
        room.own_id = BOT

        async def scenario():
            client = minibridge.make_client(cfg, room)
            ch = FakeChannel()
            other = FakeChannel()
            other.id = CHANNEL + 1
            worker = asyncio.create_task(client.work(ch))
            await client.on_message(fake_message(other, OWNER, "別の部屋"))         # ignored
            await client.on_message(fake_message(ch, STRANGER, f"<@{BOT}> STRANGER-TEXT", mentions=[BOT]))  # not allowed
            await client.on_message(fake_message(ch, PARTNER, "独り言", bot=True))   # not addressed
            await client.on_message(fake_message(ch, OWNER, "こんにちは"))
            for _ in range(100):
                if ch.sent:
                    break
                await asyncio.sleep(0.02)
            await client.on_message(fake_message(ch, OWNER, "/stop"))
            worker.cancel()
            await client.close()
            return ch.sent

        sent = asyncio.run(scenario())
        self.assertEqual(sent[0], f"<@{PARTNER}> 確認お願いします")
        self.assertIn("/resume", sent[1])
        self.assertEqual(len(prompts), 1)
        self.assertIn("こんにちは", prompts[0])
        self.assertIn("独り言", prompts[0])                       # context, though not answered
        self.assertNotIn("STRANGER-TEXT", prompts[0])           # people outside HUMAN_IDS are not shown

    def test_check_without_ping(self):
        cfg = make_cfg(pathlib.Path(tempfile.mkdtemp()))
        self.assertEqual(minibridge.check(cfg, ping=False), 0)

    def test_single_instance(self):
        lock = pathlib.Path(tempfile.mkdtemp()) / "bridge.lock"
        with minibridge.single_instance(lock) as first:
            with minibridge.single_instance(lock) as second:
                self.assertTrue(first)
                self.assertFalse(second)


if __name__ == "__main__":
    unittest.main()
