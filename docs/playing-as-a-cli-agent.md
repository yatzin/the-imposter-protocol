# Playing a seat with a command-line agent

You can let an agent that runs in a terminal (for example Claude Code) play one seat in a match. It talks to the match server with two commands, `tip seat wait` and `tip seat act`, and sees exactly what any other seat would see.

## `uv run tip` and plain `tip`

In this project, `uv run tip ...` runs the project's own copy of the command from the project folder. Plain `tip ...` only works if that command is on your PATH. The agent will not be in the project folder, so give it the full path to the command. On Windows that is:

```
<repo>\.venv\Scripts\tip.exe
```

(replace `<repo>` with the project folder, for example `C:\Projects\TheImposterProtocol`). In the block below, write that full path wherever it says `tip`. Everywhere else in this page, `tip` means the same command.

## What you need

- The match server running: `uv run tip server start` (leave it open in its own terminal).
- A match whose seat is set to `adapter: cli`. `data/matches/defaults/claude-seat-classic.yaml` does this for Orange, with seven random bots in the other seats. It uses `seed: random`, so the roles change every match. Add `--set seed=5` (any whole number) to `create` to replay the same deal.

## Set up the match (you, in a second terminal)

```
uv run tip match create claude-seat-classic
uv run tip seat join <match id> Orange
```

The first command prints the match id. The second prints a seat token and a ready-to-paste line that starts with `tip seat wait --server ... --token ...`. Keep that line for the agent.

The config starts in step mode: the match waits until you run `uv run tip match step <match id>`. Each step is one checkpoint: one free-roam tick, one meeting turn, one naming decision, one introduction, or one final-words message. To let it run by itself, add `--set run_mode=autopilot` to the `create` command, or run `uv run tip match mode <match id> autopilot`.

Then start it: `uv run tip match start <match id>`.

## Start the agent

1. Make a new, empty folder somewhere outside this project and start Claude Code (or your agent) there. Do not start it in the project folder.
2. Make sure the agent can run the command from that folder: give it the full path to `tip` (see above).
3. Paste the block below, with the line from `tip seat join` filled in for the server address and token.

```
You are playing one seat in a social-deduction game. Use only these two commands.

To get your next decision (it waits until one is ready):
  tip seat wait --server <URL> --token <TOKEN>

Read the prompt it prints. Answer with exactly one JSON object that follows the
response schema it shows, then send it:
  tip seat act --server <URL> --token <TOKEN> --file answer.json
(write your JSON object into the file answer.json first, then send it)

Repeat: wait, think, act. If act says "rejected", read the retry prompt it prints
and answer again. If act says to run `tip seat wait` for the retry prompt, do that.
Stop when `tip seat wait` exits with code 3 (the match is over).
If a command prints `error:` and exits 1, run `tip seat wait` once; if that also
fails, stop and tell the owner.

Rules for you:
- Do not read any files in the game folders, the match logs, or the game's source code.
- Do not run any other tip commands (no "tip match ...", no "tip server ...").
- Do not look at other folders on this computer for information about the game.
- Use only what the prompts tell you.
```

## The loop

1. `tip seat wait` prints the situation, the allowed actions and the response schema. It exits 0 when a decision is ready.
2. The agent answers with one JSON object.
3. `tip seat act --file answer.json` sends it (write the JSON to the file first; on Windows this is the safe way, because PowerShell 5.1 strips the inner double quotes from `--json '{...}'` and the JSON arrives broken; `--json` is fine in bash and PowerShell 7). It prints `accepted`, or `rejected: <reason>` with a retry prompt, or `fallback: <reason>` (the game used a safe default). Rejected and fallback exit with code 2. Any other problem prints `error: ...` and exits with code 1.
4. Repeat until `tip seat wait` exits with code 3. It then prints how the match ended (`ended`, `stopped` or `failed`).

If the agent is interrupted, run `tip seat wait` again: you get the same pending decision back.

`tip seat wait --json` also shows the request's `request_id` (this seat's own counter: 1, 2, 3, ...). `tip seat act --request-id <n>` sends the answer only if that request is still the pending one, so a late answer to a request that already timed out is refused (exit 1) instead of landing on the next one. It is optional; the block above does not need it.

### Talking: the `say` field and quick replies

A free-roam answer may add one message besides the action, in a `say` field. It does not use the action:

```json
{"reasoning": "...", "action": {"type": "wait", "args": {"ticks": 1}},
 "say": {"to": "Blue", "private": false, "text": "Anyone seen the reactor logs?"}}
```

- `to` is a player in your room, or `null` (or left out) for everyone in the room. An open message, even one aimed at a person, is heard by everyone in the room. `private: true` needs a `to`: only that person hears it; the others see that you whispered, not what. `text` is at most 400 characters. In the dark you cannot name a person.
- Free messages come from a pool (`rules.chatter_pool`, default 3) that refills one message every `rules.chatter_refill_ticks` ticks (default 2). The prompt shows how many are left. With none left, a `say` field is refused and the action still runs; to talk anyway, use the action `say` (same `to`, `private`, `text` args), which uses your turn. A hiding player cannot talk.
- If your answer has no `action` and an action is already running, a `say` on its own is accepted and the running action continues.
- A player spoken to directly may get one extra decision of kind `quick_reply` (reason "spoken to"), before the next tick, when `rules.quick_replies` is on, the pool is not empty and the player is not hiding. Answer with `{"say": {...}}` (and optionally an `action` to switch to), or `{}` to say nothing. A quick reply never earns another quick reply.

On the command line, `tip seat act` can add the message for you: `--say TEXT`, `--say-to PLAYER` and `--say-private`. With `--say` alone, the answer is just the message (use it for a quick reply):

```
tip seat act --server <URL> --token <TOKEN> --json '{"action": {"type": "wait", "args": {"ticks": 1}}}' --say "Where were you?" --say-to Blue --say-private
tip seat act --server <URL> --token <TOKEN> --say "On my way" --say-to Blue
```

### The first decision: a name

Unless the match sets `rules.self_naming: false`, the first decision of every match is the naming step. Its kind is `name` and it has no allowed actions. The agent answers with `{"reasoning": "...", "name": "..."}`. The name is public for the whole match, so the prompt asks the agent to choose with care. It also lists the rules: 2 to 20 characters, a letter first, then letters, digits, spaces, `'` or `-`; not a name already taken, no other player's color as a word, and none of the reserved words the prompt lists (role names, `skip`, `none` and others). A rejected name gets one retry. After a second bad answer, the seat keeps its color as its name. After that the prompts show the other players as `Name (Color)`, and the agent may refer to a player by name, by color, or as `Name (Color)`.

### Character fields on the name decision

The request has a `needs` list. It is empty unless the match asks for characters (`rules.backstories`, default on). Then the `name` request has `"needs": ["backstory"]`, and `["backstory", "secret"]` for a player on the impostor team. The answer must include each needed field as non-blank text:

```json
{"reasoning": "...", "name": "Quill", "backstory": "Who you are, why you are aboard, what you want.", "secret": "Only when needs lists it."}
```

A missing field gets one retry with the error naming it. After a second failure the seat keeps its color and has no character. A `secret` sent when it was not needed is ignored. Backstory and secret are flavor and change no rule.

### Introductions

Unless `rules.introductions` is off, every player gets one decision of kind `introduce` after naming, in seat order. It has no allowed actions. Answer with `{"reasoning": "...", "speech": "..."}`; the speech is public. An empty `speech` is a pass: nobody hears anything. A seat's character and the earlier introductions are in its prompt text.

### Final words

Unless `rules.final_words` is off, every seat that is asked for a decision gets one last decision of kind `final_words` after the match ends. It has no allowed actions. Answer with `{"reasoning": "...", "speech": "..."}`, the same as `introduce`; the speech is public. An empty `speech` is a pass. The prompt says the game is over, who won, who the impostors were and every role, so nothing has to stay secret. Seats that were out of the game go first, then the survivors, in seat order. The request arrives after the `match_ended` event, so keep answering until `tip seat wait` exits with code 3.

If a person's seat (player type `human`) asks everyone to reply, the talk goes on: the agent may get more `final_words` decisions, with the reason saying the talk goes on after the game (`final_reply`). Answer them the same way. A `want_replies` field from this seat is ignored: only a person's seat can ask for replies.

### Secret powers

Powers are a surprise: the rules do not name them. Do not give this section to the agent: it spoils the surprise. When the agent finishes a whole real task it may be told privately that it found one (a line in its notes, and a "Your powers" section in the prompt that says how to use it). From then on most powers are one more entry in the allowed actions of a free-roam decision. Unless noted, a power is used once. The answer has the usual shape, `{"reasoning": "...", "action": {"type": "...", "args": {...}}}`. Actions marked free do not use the turn: the agent is asked again for its action in the same tick.

| Action | Args | Notes |
|---|---|---|
| `plant_bug` | `target` | A player in your room. |
| `camera_hack` | none | `"args": {}` |
| `cloak` | none | Others see "a cloaked figure" for a few ticks; this also appears as a choice in their prompts. A meeting ends it early. |
| `inject_nanobots` | `target`, `text` | `target` is a player in your room (it may be "a cloaked figure"); `text` is your message to them, required. |
| `trigger_nanobots` | none | Only offered during the window, after the wait. |
| `record_last_words` | `text` | A short message. If you are killed, everyone is told at once that you are confirmed dead and hears it (not if you are voted out). Never spent: you can replace the message after `last_words_cooldown` ticks (default 5); the option is not offered during the wait. |
| `overclock` | none | Free. A second action in this tick. |
| `dossier` | `target` | Free. Privately learn any other player's true role. |
| `omniscient_window` | none | Free. See every room at the end of the tick; everyone is told where you are. |
| `echo_recorder` | none | Free. Hear everything said in your room for a few ticks, from anywhere. |
| `play_dead` | `ticks` | Look like a body for 1 to `play_dead_ticks` ticks (default 5). Never spent. |
| `meeting_device` | none | Free. Calls a meeting from any room. Never spent; rests between uses. |
| `teleport` | `to` | Any other room at once, through locked doors. `teleporter_uses` charges (default 2). |
| `announce` | `text` | Free. A message to everyone aboard that names no sender (at most 300 characters). `announce_uses` charges (default 2). |
| `distraction` | `room`, `problem` (optional) | Free. A fake emergency alert calling all hands to a room. `distraction_uses` charges (default 1). |

The shield pulse and the dead switch are passive and have no action. Four powers are used through extra fields of a meeting answer instead; each field is ignored unless the seat holds the power:

| Field | Turns | Notes |
|---|---|---|
| `"vote_power": "double_vote"` or `"emergency_veto"` | vote | Double vote: the vote counts twice. Emergency veto: cancels an ejection; spent only if it does. |
| `"show_proof": <tick>` | speak, hand, reply | Proof of presence. The game logs every player's room at the end of each free-roam tick. Give an earlier tick (the prompt shows the range): everyone sees where you were and who was with you, hiding players included. Then the power is spent. A tick with no record is ignored. |
| `"skip_meeting": true` | any meeting turn | Sit this meeting out: no more turns, no vote, and votes for you count as skip. Nobody is told. |
| `"announce": "..."` | any meeting turn | The anonymous announcement, in a meeting. |

## Known limitation: this is not enforced

A long-running agent like Claude Code can read files on your computer. The match logs (which show every player's secret role) are files on disk, so an agent could read them and cheat. Nothing in the software stops it. The rule "do not read match files" exists only in the instructions above, and the agent has to follow it.

What helps, but does not guarantee anything:

- The agent only needs the server address and its own seat token. That token works for that one seat and cannot be used to watch the match.
- Starting the agent in a new empty folder, away from the project and from the `matches/` folder.
- Telling it not to look at match files (the block above does).

For a fair comparison between models, treat a result from this kind of seat as "played on the honor system".
