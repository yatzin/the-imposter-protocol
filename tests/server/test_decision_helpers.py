"""The human screens' pure helpers (src/tip/web/decisionHelpers.js), run with Node when it is
installed, plus the wiring of the name form, introduction box and notes in the page files."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "src" / "tip" / "web"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node is not installed")


def _js(body: str):
    script = (f'import * as H from {json.dumps((WEB / "decisionHelpers.js").as_uri())};\n' + body)
    r = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True,
                       encoding="utf-8", timeout=60, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_prefill_cuts_at_a_sentence_end_then_a_word():
    story = "I grew up on a barge. I fled a debt! Now I want a quiet life aboard."
    out = _js(f"""const s = {json.dumps(story)};
console.log(JSON.stringify({{
  whole: H.backstoryPrefill(s, 500), none: H.backstoryPrefill(s, null),
  two: H.backstoryPrefill(s, 40), one: H.backstoryPrefill(s, 25),
  exact: H.backstoryPrefill(s, 21),
  words: H.backstoryPrefill("no stops here at all just words and more words", 20),
  single: H.backstoryPrefill("Supercalifragilistic", 5),
  empty: H.backstoryPrefill("", 100), blank: H.backstoryPrefill(null, 100),
  quote: H.backstoryPrefill('He said "go." Then left for good.', 20),
}}));""")
    assert out["whole"] == story and out["none"] == story
    assert out["two"] == "I grew up on a barge. I fled a debt!"
    assert out["one"] == "I grew up on a barge."
    assert out["exact"] == "I grew up on a barge."
    assert out["words"] == "no stops here at all" and len(out["words"]) <= 20
    assert out["single"] == "Super"
    assert out["empty"] == "" and out["blank"] == ""
    assert out["quote"] == 'He said "go."'


def test_storage_key_and_safe_storage():
    out = _js("""const broken = { getItem() { throw new Error("no"); }, setItem() { throw new Error("no"); } };
const mem = { d: {}, getItem(k) { return k in this.d ? this.d[k] : null; }, setItem(k, v) { this.d[k] = v; } };
const key = H.notesKey("m1", "Red");
H.saveNotes(mem, key, { text: "hi", sent: "h", tried: null });
console.log(JSON.stringify({ key, other: H.notesKey("m1", "Blue"), other2: H.notesKey("m2", "Red"),
  back: H.loadNotes(mem, key), fresh: H.loadNotes(mem, "nothing"), bad: H.loadNotes(broken, "k.bad"),
  none: H.loadNotes(null, "k.none"), junk: H.loadNotes({ getItem: () => "{oops" }, "k.junk"),
  saved: H.saveNotes(broken, "k.saved", { text: "x" }) }));""")
    assert out["key"] == "tip.notes.m1.Red" and len({out["key"], out["other"], out["other2"]}) == 3
    assert out["back"] == {"text": "hi", "sent": "h", "tried": None, "triedFor": None}
    empty = {"text": "", "sent": "", "tried": None, "triedFor": None}
    assert out["fresh"] == out["bad"] == out["none"] == out["junk"] == empty
    assert out["saved"] is False  # the browser would not keep it


def test_reasoning_is_sent_only_when_the_notes_changed_and_a_retry_resends():
    out = _js("""let s = H.loadNotes(null, "k");
const log = [];
let turn = 0;
const send = (text, retry) => {
  if (!retry) turn += 1;
  s = H.settle({ ...s, text }, retry, "t" + turn);
  const r = H.prepareSend(s, "t" + turn); s = r.state; log.push(r.reasoning);
};
send("  ", false);            // nothing typed: empty
send("plan A", false);       // new text: sent
send("plan A", false);       // unchanged: empty
send("plan B", false);       // changed: sent
send("plan C", false);       // changed: sent ... but the answer is rejected
send("plan C", true);        // retry of the same turn: sent again
send("plan C", false);       // next turn after an accepted answer: unchanged, empty
send("", false);             // cleared: empty
send("plan C", false);       // typed back after being cleared: sent
console.log(JSON.stringify(log));""")
    assert out == ["", "plan A", "", "plan B", "plan C", "plan C", "", "", "plan C"]


def test_notes_survive_the_panel_unmounting_without_browser_storage():
    out = _js("""const broken = { getItem() { throw new Error("no"); }, setItem() { throw new Error("no"); } };
const key = H.notesKey("m9", "Red");
H.saveNotes(broken, key, { text: "keep me", sent: "old", tried: null, triedFor: null });
console.log(JSON.stringify({ again: H.loadNotes(broken, key), other: H.loadNotes(broken, H.notesKey("m9", "Blue")),
  noStorage: H.loadNotes(null, key) }));""")
    assert out["again"]["text"] == "keep me" and out["again"]["sent"] == "old"
    assert out["noStorage"]["text"] == "keep me"  # the in-memory copy is used when there is no storage
    assert out["other"]["text"] == ""


def test_a_send_that_may_not_have_arrived_is_not_counted_as_sent_after_a_reload():
    out = _js("""let s = { text: "plan A", sent: "", tried: null, triedFor: null };
const r = H.prepareSend(s, "name-1"); s = r.state;       // sent with turn name-1
const reloaded = H.settle(s, false, "name-1");           // same turn again: the answer may be lost
const resend = H.prepareSend(reloaded, "name-1").reasoning;
const moved = H.settle(s, false, "free_roam-2");          // the game moved on: it was recorded
console.log(JSON.stringify({ resend, sentAfterMove: moved.sent }));""")
    assert out == {"resend": "plan A", "sentAfterMove": "plan A"}


def test_prefill_decision_waits_for_the_backstory_and_never_overwrites():
    out = _js("""const story = "I grew up on a barge. I fled a debt!";
const d = (o) => H.prefillFor({ done: false, touched: false, speech: "", backstory: story, cap: 30, ...o });
console.log(JSON.stringify({
  ready: d({}), late: d({ backstory: "" }), done: d({ done: true }), typed: d({ touched: true }),
  text: d({ speech: "hello" }), cleared: d({ done: true, speech: "" }), nocap: d({ cap: null }),
}));""")
    assert out["ready"] == "I grew up on a barge."
    assert out["late"] == ""  # no backstory yet: nothing, and the caller tries again when it arrives
    assert out["done"] == out["typed"] == out["text"] == out["cleared"] == ""
    assert out["nocap"] == "I grew up on a barge. I fled a debt!"


def _read(*parts):
    return (WEB.joinpath(*parts)).read_text(encoding="utf-8")


def test_wiring_name_ideas_introduction_prefill_and_kept_notes():
    panel = _read("components", "DecisionPanel.js")
    assert "Ideas for your character" in panel and "ideas to use or ignore" in panel
    assert "Where you come from could shape your name" in panel
    assert "Started from your backstory. Edit it freely, or clear it." in panel
    assert "prefillFor" in panel and "prepareSend" in panel and "loadNotes" in panel
    assert "[backstory," in panel  # the prefill runs again when the backstory arrives late
    assert 'setNotes("")' not in panel  # the notes are no longer cleared each turn
    assert "onSubmit: send" in panel  # every form answers through the notes wrapper
    play = _read("views", "Play.js")
    assert "words=${" in play and "backstory=${" in play and "matchId=${id}" in play
    kw = _read("components", "Keywords.js")
    assert "heading" in kw


def test_end_card_shows_a_backstory_only_when_there_is_one():
    card = _read("components", "EndCard.js")
    assert "p.character.backstory &&" in card.replace("\r", "") or "p.character.backstory ?" in card
