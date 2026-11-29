"""Stand-in for `claude -p --output-format json` used by the tests (never calls a model).

Reads the prompt from stdin and prints a JSON result. Behaviour is chosen with environment variables:
  FAKE_REPLY       reply text (default "ok")
  FAKE_FAIL_RESUME "1" = fail when --resume is given (to test the new-session fallback)
The reply also says whether a DISCORD_* variable leaked into this process.
"""
import json
import os
import sys

args = sys.argv[1:]
prompt = sys.stdin.read()
leaked = any(k.startswith("DISCORD_") for k in os.environ)
if "--resume" in args and os.environ.get("FAKE_FAIL_RESUME") == "1":
    print(json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True, "result": ""}))
    sys.exit(1)
sid = args[args.index("--resume") + 1] if "--resume" in args else "sess-new-0001"
reply = os.environ.get("FAKE_REPLY", "ok")
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": sid,
                  "result": f"{reply} | leaked={leaked} | tools={args[args.index('--tools') + 1]!r}"}))
