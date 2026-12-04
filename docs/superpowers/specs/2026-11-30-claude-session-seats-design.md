# Claude seats keep one conversation per player — design

Status: approved by the owner on 2026-11-30 ("LOOKS GOOD... go"), after a measurement.

## Why

A match with eight Claude Code seats (`cli_subprocess`, `claude -p`) used a lot of credit.
Every decision starts a fresh one-message `claude -p` session. The system text differs per
player and per decision kind, and the user text (whole memory plus situation) is rewritten
every call, so Claude Code writes the whole prompt to its cache on every call and almost never
reads it back (match `20261130-090124-1357049996`: 1.62M tokens written to cache, 0.26M read).

Measured on Haiku, replaying Red's 22 recorded prompts from that match:

| | fresh per call | one conversation |
|---|---|---|
| cache written | 171,922 | 43,024 |
| cache read | 28,382 | 490,852 |
| output | 9,619 | 6,034 |
| cost | $0.0395 | $0.0165 (−58%) |

Claude Code's cache lasts 1 hour; Red's longest gap between turns was 165 s.

## Goals

- A Claude Code seat can keep one ongoing conversation for its player: the first call sends the
  full briefing, later calls resume the conversation and send only what is new.
- On by default for the shipped `claude` model server; a setting on the model server turns it
  off.
- Same information as today; only the delivery changes.

## Non-goals

- No change for web (`openai_compat`) seats, bots, or human/CLI-agent seats.
- No change to the engine, memory, or bot determinism.
- No deleting of Claude Code's session files (Claude Code cleans up old sessions itself).

## Approaches considered

1. **Stable system text only** (move per-kind parts out of the system text). Small, but the
   user text dominates and still changes every call: little saving. Rejected.
2. **The seat diffs full prompts itself.** Brittle string surgery on rendered text. Rejected.
3. **The template renders session texts; the seat chooses** (chosen). For a seat that wants
   sessions, the template also renders a stable session system text, a full "start" text and a
   short "turn" text. The seat sends start (new conversation) or turn (`--resume`).

## Design

- **Prompt texts** (editable in the Library like the others):
  - `session_start.md`: `user.md` plus a `## How to answer` section (`${response_format}`).
  - `session_turn.md`: `## Since your last turn` (`${new_events}`), then the same sections as
    `user.md` without `## What you remember`, then `## How to answer`, then `${retry}`.
  - Session system text = `system.md` filled with an empty `response_format` (its heading
    drops), so it is the same for every decision of that player.
  - `${new_events}`: the observation events of this request rendered one per line, exactly as
    memory stores them; empty on a retry (the events were already sent).
- **Runner**: seats with `wants_session = True` get the session texts in the rendered prompt;
  `prompts.jsonl` records them for those seats.
- **CLI seat**, when its model server has `session: true`:
  - New conversation: a fresh uuid, `--session-id <uuid>`, session system text + start text.
  - Later calls: `--resume <uuid>`, same session system text + turn text.
  - `--no-session-persistence` is removed from the command in session mode.
  - All Claude Code seats run in one stable folder, `~/.tip/seat-sessions`, so their session
    files share one Claude Code project; the system file still goes in a per-call temp folder.
  - Starts over (next call is a new conversation with the full start text, which carries the
    engine's memory) when: the call failed at process level (error, timeout, bad reply), or the
    last reply's context (input + cache read + cache write tokens) passed `session_max_tokens`
    (default 60,000).
  - A rejected answer keeps the conversation: the retry turn names the error.
  - A handed-over seat is a new seat object, so it starts a new conversation.
  - io log records add `"session": "start" | "resume"` (absent when sessions are off).
- **Settings**: `EndpointConfig.session: bool = False` ("Keep one conversation per player"),
  `EndpointConfig.session_max_tokens: int = 60000` (≥ 1000). `data/endpoints/defaults/claude.yaml`
  sets `session: true`.
- **Docs**: user guide (model server settings, cost note) and `docs/running-ai-matches.md`.

## Left to the builder

Names of private helpers, test structure, exact help wording beyond the field labels above.
