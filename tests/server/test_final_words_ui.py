"""Final words in the web UI: the decision panel, the end card and the transcript (checked on source; no browser)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "src" / "tip" / "web"


def _read(*parts):
    return (WEB.joinpath(*parts)).read_text(encoding="utf-8")


def test_decision_panel_answers_final_words_with_the_speech_box():
    panel = _read("components", "DecisionPanel.js")
    assert 'SPEECH_KINDS = new Set(["speak", "reply", "hand", "introduce", "final_words"])' in panel
    assert 'final_words: "Say your last words"' in panel
    assert "cannot be answered here" in panel  # still the fallback for unknown kinds
    # the backstory prefill stays introduce-only
    assert 'request.kind !== "introduce"' in panel
    # buttons: "Say it" / "Pass" for final words
    assert '"Pass"' in panel and '"Say it"' in panel


def test_transcript_renders_final_words_rows():
    tr = _read("components", "Transcript.js")
    assert 'case "final_words"' in tr
    assert '"final_words"' in tr.split("const ")[0] or tr.count("final_words") >= 2
    assert "(neural link)" in tr
    assert "p.dead" in tr


def test_end_card_lists_final_words_from_events():
    card = _read("components", "EndCard.js")
    assert "events" in card.split("export function EndCard")[1].split(")")[0]
    assert "final_words" in card
    assert "(neural link)" in card
    assert "p.dead" in card or ".dead" in card


def test_review_passes_events_to_the_end_card():
    review = _read("views", "Review.js")
    assert "<${EndCard} view=${view} seats=${status.seats} events=${events}" in review


def test_play_keeps_the_panel_when_the_request_comes_after_the_end():
    """Play ends only on a seat state ended/stopped/failed, never on a match_ended event, so a final_words
    request that arrives after match_ended is still shown with the panel."""
    play = _read("views", "Play.js")
    assert "match_ended" not in play
    assert '"ended", "stopped", "failed"' in play
