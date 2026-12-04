"""Stand-in for an agentic CLI. Records what it received, then replies by TIP_FAKE_MODE."""
import json
import os
import sys
import time

stdin = sys.stdin.buffer.read().decode("utf-8")
argv = sys.argv[1:]
system = None
if "--system-file" in argv:
    with open(argv[argv.index("--system-file") + 1], encoding="utf-8") as fh:
        system = fh.read()
seen = {"stdin": stdin, "argv": argv, "system": system, "cwd": os.getcwd(),
        "listing": sorted(os.listdir("."))}
out = os.environ.get("TIP_FAKE_OUT")
if out:
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(seen, fh)
log = os.environ.get("TIP_FAKE_LOG")
if log:
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(seen) + "\n")
mode = os.environ.get("TIP_FAKE_MODE", "ok")
if mode == "big":
    print(json.dumps({"type": "result", "is_error": False, "result": '{"vote":"skip"}',
                      "usage": {"input_tokens": 10, "cache_read_input_tokens": 70000,
                                "cache_creation_input_tokens": 0, "output_tokens": 5}}))
elif mode == "ok":
    print(json.dumps({"type": "result", "is_error": False, "result": '{"vote":"skip"}',
                      "usage": {"input_tokens": 3, "output_tokens": 4}}))
elif mode == "utf8":
    sys.stdout.buffer.write(json.dumps({"is_error": False, "result": "café ☃"},
                                       ensure_ascii=False).encode("utf-8"))
elif mode == "text":
    sys.stdout.write("plain reply")
elif mode == "is_error":
    print(json.dumps({"type": "result", "is_error": True, "subtype": "error_max_turns"}))
elif mode == "no_result":
    print(json.dumps({"type": "result", "is_error": False}))
elif mode == "fail_envelope":
    print(json.dumps({"type": "result", "is_error": True, "subtype": "error_during_execution"}))
    sys.exit(2)
elif mode == "api_refusal":
    # What claude -p prints when the API refuses a prompt: exit 1, subtype "success",
    # and the real reason only in "result".
    print(json.dumps({"type": "result", "is_error": True, "subtype": "success",
                      "terminal_reason": "api_error",
                      "result": "API Error: safeguards flagged this message"}))
    sys.exit(1)
elif mode == "api_refusal_exit0":
    print(json.dumps({"type": "result", "is_error": True, "subtype": "success",
                      "result": "API Error: safeguards flagged this message"}))
elif mode == "badjson":
    print("not json")
elif mode == "fail":
    sys.stderr.write("boom happened")
    sys.exit(3)
elif mode == "sleep":
    time.sleep(10)
