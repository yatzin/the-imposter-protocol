"""The chat box pieces that can run without a browser: the conversation and the review's
private-conversation grouping (Messages.js, run with Node when it is installed), and the chat
box's wiring in the page files."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "src" / "tip" / "web"
NODE = shutil.which("node")


def _run_js(body: str):
    script = f'import * as M from {json.dumps((WEB / "components" / "Messages.js").as_uri())};' + "\n" + body
    r = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True,
                       encoding="utf-8", timeout=60, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _said(seq, frm, to, private, text, actor=True, quick=False):
    return {"seq": seq, "tick": 1, "type": "said", "actor": frm if actor else None,
            "payload": {"from": frm, "to": to, "private": private, "text": text, "quick": quick}}


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_review_groups_private_said_and_legacy_pairs():
    events = [
        _said(1, "Red", "Blue", True, "psst"),
        _said(2, "Red", "Blue", True, "psst", actor=False),  # the target's copy: not counted twice
        _said(3, "Blue", "Red", True, "what?"),
        _said(4, "Red", None, False, "hello all"),  # open: not a private conversation
        {"seq": 5, "tick": 2, "type": "private_message", "actor": "Red",
         "payload": {"from": "Red", "to": "Blue", "kind": "talk", "text": "old talk"}},
        {"seq": 6, "tick": 2, "type": "private_message", "actor": "Green",
         "payload": {"from": "Green", "to": "Pink", "kind": "buddy_proposal"}},
    ]
    pairs = _run_js(f"console.log(JSON.stringify(M.pairMessages({json.dumps(events)})));")
    assert [(p["a"], p["b"]) for p in pairs] == [("Green", "Pink"), ("Blue", "Red")]  # newest first
    assert [m["text"] for m in pairs[1]["msgs"]] == ["psst", "what?", "old talk"]
    assert pairs[0]["msgs"][0]["text"] == "asked to be buddies" and pairs[0]["msgs"][0]["plain"]


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_conversation_lists_open_private_whisper_and_legacy_lines():
    events = [
        _said(1, "Red", None, False, "anyone seen it?", actor=False),
        _said(2, "Orange", "Red", True, "I was in Cargo", actor=True),
        _said(3, "Red", "Orange", True, "prove it", actor=False),
        {"seq": 4, "tick": 1, "type": "seen_talking", "actor": None, "payload": {"a": "Blue", "b": "Pink"}},
        {"seq": 5, "tick": 1, "type": "private_message", "actor": None,
         "payload": {"from": "Blue", "to": "Orange", "kind": "talk", "text": "old"}},
        {"seq": 6, "tick": 1, "type": "private_message", "actor": None,
         "payload": {"from": "Blue", "to": "Pink", "kind": "talk", "text": "not mine"}},
    ]
    rows = _run_js(f"console.log(JSON.stringify(M.conversation({json.dumps(events)}, 'Orange')));")
    assert [r["seq"] for r in rows] == [1, 2, 3, 4, 5]
    open_row, mine, toMe, whisper, legacy = rows
    assert open_row["to"] is None and not open_row["private"] and not open_row["toMe"]
    assert mine["mine"] and mine["private"]
    assert toMe["toMe"] and toMe["private"] and not toMe["mine"]
    assert whisper["whisper"] and whisper["from"] == "Blue" and whisper["to"] == "Pink"
    assert legacy["private"] and legacy["toMe"] and legacy["text"] == "old"


def test_chat_box_covers_the_documented_behaviour():
    chat = (WEB / "components" / "ChatBox.js").read_text(encoding="utf-8")
    for text in ("Say (uses your turn)", "too dark to see who is here", "Reply now (free)", "Skip",
                 "+1 in", "Free messages", 'type: "say"'):
        assert text in chat, text
    play = (WEB / "views" / "Play.js").read_text(encoding="utf-8")
    assert "/api/seat/talk_now" in play and "say: held" in play
    panel = (WEB / "components" / "DecisionPanel.js").read_text(encoding="utf-8")
    assert re.search(r'o\.type !== "say"', panel)  # the say card is the chat box's job
    assert 'quick_reply' in panel


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_last_spoken_to_finds_the_newest_direct_message():
    events = [_said(1, "Red", "Orange", False, "first"), _said(2, "Blue", None, False, "room"),
              _said(3, "Blue", "Orange", True, "psst"), _said(4, "Orange", "Blue", True, "mine")]
    script = (f'import {{ lastSpokenTo }} from {json.dumps((WEB / "components" / "ChatBox.js").as_uri())};\n'
              f"console.log(JSON.stringify(lastSpokenTo({json.dumps(events)}, 'Orange')));")
    r = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True,
                       encoding="utf-8", timeout=60, check=False)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["from"] == "Blue" and json.loads(r.stdout)["private"] is True


def _chat_js(body: str):
    script = (f'import * as C from {json.dumps((WEB / "components" / "ChatBox.js").as_uri())};' + chr(10) + body)
    r = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True,
                       encoding="utf-8", timeout=60, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_held_message_decisions():
    held = {"to": "Blue", "private": True, "text": "psst"}
    out = _chat_js(f"""const held = {json.dumps(held)};
console.log(JSON.stringify({{
  send: C.heldOutcome(held, "free_roam", 2), restore: C.heldOutcome(held, "free_roam", 0),
  quick: C.heldOutcome(held, "quick_reply", 0), vote: C.heldOutcome(held, "vote", 3),
  none: C.heldOutcome(null, "free_roam", 0),
  back: C.restoreDraft({{to: "", private: false, text: ""}}, held),
  backTyped: C.restoreDraft({{to: "", private: false, text: " more "}}, {{to: null, private: true, text: "hi"}}),
  gone: C.replyPreset({{from: "Red", private: true}}, ["Blue"]),
  here: C.replyPreset({{from: "Red", private: true}}, ["Blue", "Red"]),
  open: C.replyPreset({{from: "Red", private: false}}, ["Red"]),
  nothing: C.replyPreset(null, ["Red"]),
}}));""")
    assert (out["send"], out["restore"], out["quick"], out["vote"], out["none"]) == (
        "send", "restore", "keep", "keep", "keep")
    assert out["back"] == held  # text, To and Private as they were
    assert out["backTyped"] == {"to": "", "private": False, "text": "hi more"}
    assert out["gone"] == {"to": "", "private": False}  # speaker left: Everyone, not private
    assert out["here"] == {"to": "Red", "private": True}
    assert out["open"] == {"to": "Red", "private": False}
    assert out["nothing"] == {"to": "", "private": False}


def test_quick_reply_preset_waits_for_the_events_and_an_unsent_message_goes_back_to_the_box():
    play = (WEB / "views" / "Play.js").read_text(encoding="utf-8")
    assert "events.length," in play and "presetFor" in play  # re-runs as events arrive, once per request
    assert "replyPreset" in play and "restoreDraft" in play and "NO_FREE_NOTE" in play
    chat = (WEB / "components" / "ChatBox.js").read_text(encoding="utf-8")
    assert "Your message was not sent: you have no free messages left." in chat
    assert "You can send it now as your turn, or do something else." in chat
    assert "speaker.from" not in chat.split("<select")[1].split("</select>")[0]  # To lists the room only
    panel = (WEB / "components" / "DecisionPanel.js").read_text(encoding="utf-8")
    assert "Send my message (uses your turn)" not in panel


# -- the meeting round shown to a person (rounds.js) --

def _label(*meetings):
    script = (f'import {{ roundLabel }} from {json.dumps((WEB / "rounds.js").as_uri())};'
              f"console.log(JSON.stringify({json.dumps(list(meetings))}.map(roundLabel)));")
    r = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True,
                       encoding="utf-8", timeout=60, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_round_label_counts_from_one_warns_on_the_last_round_and_says_voting():
    got = _label({"round": 0, "rounds": 3, "phase": "meeting"},
                 {"round": 1, "rounds": 3, "phase": "meeting"},
                 {"round": 2, "rounds": 3, "phase": "meeting"},
                 {"round": 3, "rounds": 3, "phase": "voting"},
                 {"round": 3, "rounds": 3, "phase": "meeting"},
                 {"round": 2, "rounds": 3, "phase": "voting"},
                 {"round": 0, "rounds": 0, "phase": "voting"},
                 {"round": 0, "rounds": 1, "phase": "meeting"},
                 {"round": 1, "rounds": None, "phase": "meeting"}, None)
    assert got == ["Round 1 of 3", "Round 2 of 3", "Round 3 of 3 — last round, voting is next",
                   "Voting", "Round 3 of 3 — last round, voting is next", "Voting", "Voting",
                   "Round 1 of 1 — last round, voting is next",
                   "Round 2", ""]


def test_pages_use_the_round_label_not_the_raw_counter():
    live = (WEB / "views" / "Live.js").read_text(encoding="utf-8")
    assert "roundLabel(meeting)" in live and "round ${meeting.round}" not in live
    panel = (WEB / "components" / "DecisionPanel.js").read_text(encoding="utf-8")
    assert "roundLabel(request.meeting)" in panel
