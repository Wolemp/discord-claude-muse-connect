#!/usr/bin/env python3
"""Minimal Discord <-> Claude Code (`claude -p`) bridge for one room.

  python bridge/minibridge.py              # run (reads ~/.config/dcm/chat.env)
  python bridge/minibridge.py --check      # check the config and that `claude` exists (no Discord, no model call)
  python bridge/minibridge.py --check --ping   # ... and ask Claude for one word (uses your Claude plan / key)
  python bridge/minibridge.py --login-check    # log in to Discord, report what the bot can see, then exit

Logic lives in core.py. This file only talks to Discord.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import logging.handlers
import os
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import core  # noqa: E402

log = logging.getLogger("dcm")


def setup_logging(state_dir: pathlib.Path) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    fh = logging.handlers.RotatingFileHandler(state_dir / "bridge.log", maxBytes=1_000_000, backupCount=3,
                                              encoding="utf-8")
    handlers: list[logging.Handler] = [fh]
    if sys.stderr is not None:                 # pythonw.exe has no stderr
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("discord").setLevel(logging.WARNING)


@contextlib.contextmanager
def single_instance(path: pathlib.Path):
    """Exclusive lock: a second copy (e.g. from a 5-minute watchdog task) exits at once."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a+")
    try:
        if sys.platform == "win32":
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        yield False
        return
    try:
        yield True
    finally:
        fh.close()


def to_msg(m, cfg: core.Config, own_id: int | None) -> core.Msg:
    ref = getattr(m, "reference", None)
    reply_author = None
    resolved = getattr(ref, "resolved", None) if ref else None
    if resolved is not None and getattr(resolved, "author", None) is not None:
        reply_author = resolved.author.id
    return core.Msg(
        id=m.id,
        speaker=core.classify(m.author.id, m.author.bot, m.webhook_id, own_id, cfg),
        author_id=m.author.id,
        name=getattr(m.author, "display_name", None) or m.author.name,
        text=m.content or "",
        ts=m.created_at,
        mentions=frozenset(u.id for u in m.mentions),
        reply_to_author=reply_author,
    )


def make_client(cfg: core.Config, room: core.Room):
    import discord

    intents = discord.Intents.default()
    intents.message_content = True            # privileged: turn it on in the Developer Portal (Bot page)
    allowed = discord.AllowedMentions(everyone=False, roles=False, replied_user=False,
                                      users=[discord.Object(id=i) for i in
                                             sorted(cfg.partner_ids | ({cfg.owner_id} - {None}))])

    class Client(discord.Client):
        def __init__(self):
            super().__init__(intents=intents, allowed_mentions=allowed)
            self.wake = asyncio.Event()
            self.worker: asyncio.Task | None = None
            self.seeded = False

        async def on_ready(self):
            room.own_id = self.user.id
            log.info("connected as bot id %s (guilds: %d)", str(self.user.id)[-4:], len(self.guilds))
            ch = self.get_channel(cfg.channel_id)
            if ch is None:
                log.error("channel not visible: check CHAT_CHANNEL_ID and the bot's View Channel permission")
                return
            if not self.seeded:
                try:
                    old = [to_msg(m, cfg, room.own_id) async for m in ch.history(limit=cfg.history_limit)]
                    room.seed(sorted(old, key=lambda x: x.id))
                    log.info("history: %d messages loaded (not answered)", len(old))
                except discord.Forbidden:
                    log.warning("history: no Read Message History permission")
                self.seeded = True
            if self.worker is None:
                self.worker = asyncio.create_task(self.work(ch))

        async def on_message(self, m):
            if m.channel.id != cfg.channel_id or room.own_id is None:
                return
            msg = to_msg(m, cfg, room.own_id)
            if msg.speaker == "self":
                room.history.append(msg)
                return
            for u in m.mentions:
                room.names.setdefault(u.id, getattr(u, "display_name", None) or u.name)
            direct = room.add(msg)
            if direct:
                await m.channel.send(direct)
            if room.pending:
                self.wake.set()

        async def work(self, ch):
            while True:
                await self.wake.wait()
                await asyncio.sleep(cfg.debounce_s)           # gather messages sent in a burst
                self.wake.clear()
                if not room.pending:
                    continue
                plan = room.plan()                    # on the loop thread (reads history)
                if plan is None:
                    continue
                async with ch.typing():
                    turn = await asyncio.to_thread(room.execute, plan)
                log.info(turn.log)
                for part in turn.posts:
                    await ch.send(part, suppress_embeds=True)

    return Client()


async def login_check(cfg: core.Config) -> int:
    import discord

    intents = discord.Intents.default()
    intents.message_content = True
    client = discord.Client(intents=intents)
    result = {"code": 1}

    @client.event
    async def on_ready():
        ch = client.get_channel(cfg.channel_id)
        print(f"login: ok (guilds: {len(client.guilds)})")
        if ch is None:
            print("channel: NOT visible (CHAT_CHANNEL_ID / View Channel permission)")
        else:
            perms = ch.permissions_for(ch.guild.me)
            need = {"view_channel": perms.view_channel, "send_messages": perms.send_messages,
                    "read_message_history": perms.read_message_history}
            print("channel: visible; " + ", ".join(f"{k}={'yes' if v else 'NO'}" for k, v in need.items()))
            result["code"] = 0 if all(need.values()) else 2
        await client.close()

    try:
        await client.start(cfg.token)
    except discord.PrivilegedIntentsRequired:
        print("login: refused - turn on MESSAGE CONTENT INTENT on the Bot page of the Developer Portal")
        return 3
    except discord.LoginFailure:
        print("login: refused - DISCORD_BOT_TOKEN is wrong (reset it on the Bot page)")
        return 3
    return result["code"]


def check(cfg: core.Config, ping: bool) -> int:
    print(f"config: ok (humans: {len(cfg.human_ids)}, partner bots: {len(cfg.partner_ids)}, "
          f"mode: {cfg.mode}, model: {cfg.model})")
    try:
        cmd = core.build_cmd(cfg, None)
    except FileNotFoundError as e:
        print(f"claude: {e}")
        return 1
    print(f"claude: {cmd[0]}")
    print(f"claude auth: {core.auth_source(cfg)}")
    if not ping:
        return 0
    res = core.run_claude(cfg, "動作確認です。ok とだけ答えてください。", None)
    print(f"ping: {'ok' if res.ok else 'FAILED (' + res.note + ')'} -> {res.text.strip()[:40]!r}")
    return 0 if res.ok else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--env", type=pathlib.Path, help="config file (default ~/.config/dcm/chat.env)")
    ap.add_argument("--check", action="store_true", help="check config and the claude CLI, then exit")
    ap.add_argument("--ping", action="store_true", help="with --check: one real `claude -p` call")
    ap.add_argument("--login-check", action="store_true", help="log in to Discord, report, exit")
    args = ap.parse_args(argv)
    try:
        cfg = core.load_config(env_file=args.env)
    except core.ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    if args.check:
        return check(cfg, args.ping)
    if args.login_check:
        return asyncio.run(login_check(cfg))
    setup_logging(cfg.state_dir)
    import discord
    with single_instance(cfg.state_dir / "bridge.lock") as ok:
        if not ok:
            return 0
        log.info("start (pid %d, mode %s, model %s)", os.getpid(), cfg.mode, cfg.model)
        room = core.Room(cfg)
        client = make_client(cfg, room)
        while True:
            try:
                client.run(cfg.token, log_handler=None)
                return 0
            except discord.PrivilegedIntentsRequired:
                log.error("discord: MESSAGE CONTENT INTENT is off (Developer Portal > Bot)")
                return 3
            except discord.LoginFailure:
                log.error("discord: login refused (DISCORD_BOT_TOKEN)")
                return 3
            except Exception as e:                       # network trouble: wait and reconnect
                log.error("discord: %s: %s", type(e).__name__, str(e)[:200])
                time.sleep(30)
                client = make_client(cfg, room)


if __name__ == "__main__":
    sys.exit(main())
