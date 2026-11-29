"""Unit tests for bridge/core.py. No Discord, no network, no model calls.

    python -m unittest discover -s tests -v
"""
import datetime as dt
import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bridge"))
import core  # noqa: E402

BOT, PARTNER, OWNER, MEMBER, STRANGER = 900000000000000001, 900000000000000002, 100000000000000001, \
    100000000000000002, 100000000000000099
CHANNEL = 200000000000000001


def make_cfg(tmp: pathlib.Path, **extra) -> core.Config:
    env = {"DISCORD_BOT_TOKEN": "dummy-token", "CHAT_CHANNEL_ID": str(CHANNEL),
           "HUMAN_IDS": f"{OWNER},{MEMBER}", "OWNER_ID": str(OWNER), "PARTNER_BOT_IDS": str(PARTNER),
           "STATE_DIR": str(tmp / "state"), "CLAUDE_WORKDIR": str(tmp / "work"),
           "CLAUDE_CMD": f'"{sys.executable}" "{ROOT / "tests" / "fake_claude.py"}"'}
    env.update({k: str(v) for k, v in extra.items()})
    return core.load_config(env, env_file=tmp / "missing.env")


_next = [1000]


def msg(speaker, author, text, mentions=(), reply_to=None):
    _next[0] += 1
    return core.Msg(id=_next[0], speaker=speaker, author_id=author, name=f"user{author % 100}", text=text,
                    ts=dt.datetime(2026, 11, 30, 0, 0, tzinfo=dt.timezone.utc), mentions=frozenset(mentions),
                    reply_to_author=reply_to)


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())

    def test_file_then_env_override(self):
        f = self.tmp / "chat.env"
        f.write_text("# comment\nDISCORD_BOT_TOKEN='from-file'\nCHAT_CHANNEL_ID=5\nHUMAN_IDS=7   # me\n"
                     "export CLAUDE_MODEL=haiku\nPARTNER_NAME='a # b'\n", encoding="utf-8")
        cfg = core.load_config({"CHAT_CHANNEL_ID": "6"}, env_file=f)
        self.assertEqual(cfg.token, "from-file")
        self.assertEqual(cfg.channel_id, 6)
        self.assertEqual(cfg.owner_id, 7)            # one human -> owner by default
        self.assertEqual(cfg.model, "haiku")
        self.assertEqual(cfg.mode, "chat")
        self.assertEqual(cfg.partner_name, "a # b")                # quoted values keep '#'

    def test_problems_listed_without_secrets(self):
        with self.assertRaises(core.ConfigError) as e:
            core.load_config({"DISCORD_BOT_TOKEN": "s3cret-value", "CHAT_CHANNEL_ID": "abc",
                              "HUMAN_IDS": "1,2", "PARTNER_BOT_IDS": "x"}, env_file=self.tmp / "none")
        text = str(e.exception)
        self.assertIn("CHAT_CHANNEL_ID", text)
        self.assertIn("OWNER_ID", text)               # two humans need an explicit owner
        self.assertIn("PARTNER_BOT_IDS", text)
        self.assertNotIn("s3cret-value", text)

    def test_owner_must_be_a_human(self):
        with self.assertRaises(core.ConfigError):
            core.load_config({"DISCORD_BOT_TOKEN": "t", "CHAT_CHANNEL_ID": "1", "HUMAN_IDS": "2",
                              "OWNER_ID": "3"}, env_file=self.tmp / "none")

    def test_example_file_parses_once_filled(self):
        text = (ROOT / "config" / "chat.env.example").read_text(encoding="utf-8")
        f = self.tmp / "chat.env"
        f.write_text(text.replace("DISCORD_BOT_TOKEN=", "DISCORD_BOT_TOKEN=dummy"), encoding="utf-8")
        cfg = core.load_config({}, env_file=f)
        self.assertEqual(cfg.mode, "chat")
        self.assertIn(cfg.owner_id, cfg.human_ids)


class RulesTest(unittest.TestCase):
    def setUp(self):
        self.cfg = make_cfg(pathlib.Path(tempfile.mkdtemp()))

    def test_classify(self):
        c = lambda a, bot=False, hook=None: core.classify(a, bot, hook, BOT, self.cfg)
        self.assertEqual(c(BOT, True), "self")
        self.assertEqual(c(PARTNER, True), "partner")
        self.assertEqual(c(OWNER), "human")
        self.assertEqual(c(STRANGER), "guest")
        self.assertEqual(c(555, True), "other")
        self.assertEqual(c(PARTNER, True, hook=77), "other")      # webhooks are never the partner

    def test_should_answer(self):
        ok = lambda m: core.should_answer(m, BOT, self.cfg)
        self.assertTrue(ok(msg("human", OWNER, "hello")))
        self.assertTrue(ok(msg("human", MEMBER, "hello")))
        self.assertFalse(ok(msg("human", OWNER, "<@%d> please" % PARTNER, mentions=[PARTNER])))
        self.assertTrue(ok(msg("human", OWNER, "both", mentions=[PARTNER, BOT])))
        self.assertFalse(ok(msg("partner", PARTNER, "thinking aloud")))
        self.assertTrue(ok(msg("partner", PARTNER, "<@%d> q" % BOT, mentions=[BOT])))
        self.assertTrue(ok(msg("partner", PARTNER, "re", reply_to=BOT)))
        self.assertFalse(ok(msg("guest", STRANGER, "<@%d> hi" % BOT, mentions=[BOT])))
        self.assertFalse(ok(msg("other", 555, "<@%d> hi" % BOT, mentions=[BOT])))

    def test_answer_humans_mention_only(self):
        cfg = make_cfg(pathlib.Path(tempfile.mkdtemp()), ANSWER_HUMANS="mention")
        ok = lambda m: core.should_answer(m, BOT, cfg)
        self.assertFalse(ok(msg("human", OWNER, "hello")))
        self.assertTrue(ok(msg("human", OWNER, f"<@{BOT}> hello", mentions=[BOT])))
        self.assertTrue(ok(msg("human", OWNER, "re", reply_to=BOT)))
        with self.assertRaises(core.ConfigError):
            make_cfg(pathlib.Path(tempfile.mkdtemp()), ANSWER_HUMANS="sometimes")

    def test_repeat_guard(self):
        a = msg("partner", PARTNER, "<@1> 了解です")
        b = msg("partner", PARTNER, "了解です ")
        self.assertTrue(core.is_repeat(b, [a, b]))
        self.assertFalse(core.is_repeat(msg("partner", PARTNER, "別の話"), [a]))

    def test_rate_window(self):
        r = core.RateWindow(2, seconds=10)
        self.assertTrue(r.allow(0))
        self.assertTrue(r.allow(1))
        self.assertFalse(r.allow(2))
        self.assertTrue(r.allow(11))
        self.assertTrue(core.RateWindow(0).allow(0))              # 0 = no cap

    def test_finalize_reply(self):
        f = lambda t: core.finalize_reply(t, self.cfg)
        self.assertIsNone(f("[SILENT]"))
        self.assertIsNone(f("  "))
        self.assertEqual(f("@muse 確認して"), f"<@{PARTNER}> 確認して")
        self.assertEqual(f("@owner 決めてください"), f"<@{OWNER}> 決めてください")
        self.assertNotIn("@everyone", f("@everyone 見て").replace("@\u200beveryone", ""))
        self.assertEqual(f("<@&123> hi"), "hi")
        self.assertEqual(f("mail@muse.example"), "mail@muse.example")   # not a call

    def test_split_message(self):
        parts = core.split_message(("a" * 1500 + "\n") * 3)
        self.assertTrue(all(len(p) <= 2000 for p in parts))
        self.assertEqual("".join(parts).count("a"), 4500)
        self.assertEqual(core.split_message("x" * 4100), ["x" * 2000, "x" * 2000, "x" * 100])

    def test_parse_output(self):
        self.assertEqual(core.parse_claude_output('{"result":"hi","session_id":"s","is_error":false}'),
                         ("hi", "s", False))
        self.assertEqual(core.parse_claude_output("plain text"), ("plain text", None, False))
        self.assertTrue(core.parse_claude_output('{"subtype":"error_max_turns","result":""}')[2])

    def test_build_cmd_modes(self):
        chat = core.build_cmd(self.cfg, None)
        self.assertEqual(chat[chat.index("--tools") + 1], "")
        self.assertNotIn("--resume", chat)
        self.assertIn("--strict-mcp-config", chat)
        tmp = pathlib.Path(tempfile.mkdtemp())
        work = core.build_cmd(make_cfg(tmp, CLAUDE_MODE="work"), "abc")
        self.assertEqual(work[work.index("--tools") + 1], core.WORK_TOOLS)
        self.assertEqual(work[-2:], ["--resume", "abc"])

    def test_child_env_drops_discord_keys(self):
        env = core.child_env({"DISCORD_BOT_TOKEN": "x", "PATH": "p", "CLAUDE_CODE_OAUTH_TOKEN": "y"})
        self.assertEqual(sorted(env), ["CLAUDE_CODE_OAUTH_TOKEN", "PATH"])
        env = core.child_env({"PATH": "p"}, {"ANTHROPIC_API_KEY": "k"})
        self.assertEqual(env["ANTHROPIC_API_KEY"], "k")

    def test_secrets_not_in_repr_and_auth_names_only(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        cfg = make_cfg(tmp, CLAUDE_CODE_OAUTH_TOKEN="oauth-secret")
        self.assertNotIn("dummy-token", repr(cfg))
        self.assertNotIn("oauth-secret", repr(cfg))
        src = core.auth_source(cfg, {"PATH": "p"})
        self.assertEqual(src, "CLAUDE_CODE_OAUTH_TOKEN")
        self.assertIn("none set", core.auth_source(make_cfg(tmp), {"PATH": "p"}))

    def test_prompt_uses_names_not_ids(self):
        names = core.mention_names(self.cfg, BOT)
        p = core.build_prompt(self.cfg, new_session=True, context=[msg("partner", PARTNER, "hi")],
                              answer=[msg("human", OWNER, f"<@{BOT}> と <@{PARTNER}> へ")], names=names)
        self.assertIn("@claude と @muse へ", p)
        self.assertIn("owner:", p)
        self.assertNotIn(str(BOT), p)
        self.assertNotIn(str(OWNER), p)
        self.assertIn("[SILENT]", p)                               # rules are sent on a new session


class RoomTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.cfg = make_cfg(self.tmp)
        self.now = [1_000_000.0]
        self.calls = []

        def runner(cfg, prompt, resume_id):
            self.calls.append((prompt, resume_id))
            if resume_id and getattr(self, "fail_resume", False):
                return core.ClaudeResult("", None, False, "exit 1")
            return core.ClaudeResult(getattr(self, "reply", "了解"), resume_id or f"s{len(self.calls)}", True)

        self.room = core.Room(self.cfg, runner=runner, clock=lambda: self.now[0])
        self.room.own_id = BOT

    def test_new_then_resume(self):
        self.room.seed([msg("human", OWNER, "前の話")])
        self.room.add(msg("human", OWNER, "最初"))
        t = self.room.take_turn()
        self.assertEqual(t.posts, ["了解"])
        self.assertIsNone(self.calls[0][1])
        self.assertIn("前の話", self.calls[0][0])
        self.room.history.append(msg("self", BOT, "了解"))
        self.room.add(msg("partner", PARTNER, "独り言"))           # not addressed: context only
        self.room.add(msg("human", OWNER, "次"))
        self.room.take_turn()
        prompt, resume = self.calls[1]
        self.assertEqual(resume, "s1")
        self.assertIn("独り言", prompt)
        self.assertNotIn("前の話", prompt)
        self.assertNotIn("[SILENT]", prompt.split("## ")[0])     # rules only on a new session

    def test_resume_failure_falls_back(self):
        self.room.add(msg("human", OWNER, "a"))
        self.room.take_turn()
        self.fail_resume = True
        self.room.add(msg("human", OWNER, "b"))
        t = self.room.take_turn()
        self.assertEqual([c[1] for c in self.calls], [None, "s1", None])
        self.assertIn("new", t.log)

    def test_session_expires(self):
        self.room.add(msg("human", OWNER, "a"))
        self.room.take_turn()
        self.now[0] += 7 * 3600
        self.room.add(msg("human", OWNER, "b"))
        self.room.take_turn()
        self.assertEqual([c[1] for c in self.calls], [None, None])

    def test_silent_posts_nothing(self):
        self.reply = "[SILENT]"
        self.room.add(msg("human", OWNER, "ありがとう"))
        self.assertEqual(self.room.take_turn().posts, [])

    def test_stop_resume_reset(self):
        self.assertIn("/resume", self.room.add(msg("human", OWNER, "/stop")))
        self.assertIsNone(self.room.add(msg("human", OWNER, "聞こえる?")))
        self.assertIsNone(self.room.take_turn())
        self.assertIsNone(self.room.add(msg("partner", PARTNER, "/resume")))   # only humans can resume
        self.assertTrue(self.room.stopped)
        self.room.add(msg("human", OWNER, "/resume"))
        self.room.add(msg("human", OWNER, "a"))
        self.room.take_turn()
        self.room.add(msg("human", OWNER, "/reset"))
        self.room.add(msg("human", OWNER, "b"))
        self.room.take_turn()
        self.assertEqual([c[1] for c in self.calls], [None, None])

    def test_partner_breaker_and_repeat(self):
        room = core.Room(make_cfg(self.tmp, AI_REPLIES_PER_HOUR=2), runner=lambda *a: None,
                         clock=lambda: self.now[0])
        room.own_id = BOT
        m = lambda t: msg("partner", PARTNER, f"<@{BOT}> {t}", mentions=[BOT])
        self.assertIsNone(room.add(m("1")))
        self.assertIsNone(room.add(m("2")))
        notice = room.add(m("3"))
        self.assertIn("上限", notice)
        self.assertIsNone(room.add(m("4")))                        # notice only once
        self.assertEqual(len(room.pending), 2)
        self.assertIsNone(room.add(m("1")))                        # repeat: ignored, not counted
        self.assertEqual(len(room.pending), 2)
        room.add(msg("human", OWNER, "人間は上限なし"))
        self.assertEqual(len(room.pending), 3)


class RealSubprocessTest(unittest.TestCase):
    """run_claude with a fake `claude` executable: stdin prompt, JSON parse, env scrubbing, --tools ""."""

    def test_run_claude_end_to_end(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        cfg = make_cfg(tmp)
        os.environ["DISCORD_BOT_TOKEN"] = "must-not-leak"
        os.environ["FAKE_REPLY"] = "こんにちは"
        try:
            res = core.run_claude(cfg, "テスト", None)
            self.assertTrue(res.ok, res.note)
            self.assertEqual(res.session_id, "sess-new-0001")
            self.assertIn("こんにちは", res.text)
            self.assertIn("leaked=False", res.text)
            self.assertIn("tools=''", res.text)
            os.environ["FAKE_FAIL_RESUME"] = "1"
            self.assertFalse(core.run_claude(cfg, "x", "old-session").ok)
        finally:
            for k in ("DISCORD_BOT_TOKEN", "FAKE_REPLY", "FAKE_FAIL_RESUME"):
                os.environ.pop(k, None)
        self.assertTrue((tmp / "work").is_dir())


if __name__ == "__main__":
    unittest.main()
