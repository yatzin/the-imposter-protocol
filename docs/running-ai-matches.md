# Running AI matches

This page shows how to run a match where AI models play the seats, and which settings you can change.

The easiest way is the app: double-click `Start Impostor Protocol.bat` in the project folder (or run `uv run tip app`), and the game opens in your browser. Press New game, set each seat's "Who plays" to a saved model server (for example "local (AI)") with a personality, and press Create and start. Save keys in Settings, test a server in Library → Model servers, and replay finished matches from Matches. `docs/user-guide.html` explains every screen. The rest of this page covers the same settings as files and commands, for advanced use.

## Quick start

Run these from the project folder.

```
uv run tip match run data/matches/defaults/local-classic.yaml --watch
uv run tip match run data/matches/defaults/claude-vs-local.yaml --watch
```

- `local-classic.yaml`: all 8 seats played by the model on the local server. The lean preset takes roughly 10-15+ minutes. The settings are untuned.
- `claude-vs-local.yaml`: the same, but Orange is played by Claude Code. The shipped `claude` server keeps one conversation per player (`session: true`), so the first decision starts a conversation and later ones resume it (`--resume`), sending only what is new. It is slower than a bot and uses your Claude account. Set `session: false` on the server to start a fresh command for every decision.
- `bots-classic.yaml`: 8 random bots. Instant, needs no server. Good for checking the game itself.

Options for `tip match run`:

| Option | What it does |
|---|---|
| `--watch` | Prints a live feed while the match runs: public events, plus one line per decision (marked `[fallback]` or `[retry]` when the model answer was bad). The app's live screen shows the same in a browser. |
| `--seed 5` | Replace the seed from the config (see "Seeds" below). |
| `--set key=value` | Change any setting for this run. Repeatable. Example: `--set rules.max_ticks=40`. Lists work too, but give the whole list. To change the Claude command, repeat the default and edit it: `--set 'endpoints.claude.command=["claude","-p","--output-format","json","--tools","","--no-session-persistence","--strict-mcp-config","--setting-sources","project","--disable-slash-commands","--system-prompt-file","{system_file}"]'`. The `{system_file}` entry must stay in the list. In conversation mode (`session: true`) the game removes `--no-session-persistence` for you and adds `--session-id` or `--resume`. |
| `--out folder` | Where match folders go (default `matches/`). |
| `--no-ping` | Skip the network check of model servers. Missing commands are still checked. |
| `--data folder` | Use another data folder (default `data/`). |

Replay a finished match with `uv run tip match replay <match folder>`.

## The check before the match

Before anything is written, the command checks every model server and command the match will use (`--no-ping` skips only the server check). An unreachable server, a rejected key (401/403), a server error (500 or higher) or a missing command (such as `claude`) stops the run with `error: endpoint <name>: <reason>`. No match folder is created. Bot-only matches skip the check. A server with no `/models` page (404/405) still passes.

At the end you get a summary line, for example:
`decisions: 412, fallbacks: 9, retries: 14, model calls: 431, wall: 812.4s`

- fallbacks: decisions where the model answer was unusable twice, so the game used a safe default (wait, skip, or say nothing).
- retries: decisions where the first answer was bad and one more try was made.
- model calls: every call to a model: decisions, retries and memory summaries.

## How settings layer

Later layers override earlier ones:

1. the preset (`data/presets/defaults/lean.yaml` or `rich.yaml`, chosen by `preset:`)
2. mode defaults
3. the match file (for example `data/matches/defaults/local-classic.yaml`)
4. `--seed` and `--set` on the command line

Personalities are applied to each seat after that: a seat's own values in the match file win over the personality's.

## Seeds

The seed decides the deal: who is an impostor, the tasks, and every random choice the game and the bots make.

- A whole number (`seed: 5`) gives the same deal every time. Use it to replay a match or to compare models on the same setup. Seats played by a model can still answer differently from run to run.
- `seed: random` picks a new seed for each match, so the roles change every time. The seed it picked is saved in the match folder's `config.yaml` (and in the folder name), so you can replay that deal later with `--seed`.

`bots-classic.yaml` and `local-classic.yaml` use fixed seeds. `claude-seat-classic.yaml` and `claude-vs-local.yaml` use `seed: random`, so a seat cannot learn the roles from an earlier match. On the command line, `--seed 5` or `--set seed=random` replaces whatever the file says.

Two settings also shape the deal:

- **A set role per seat.** Give a seat `role: impostor` (or any role in the match's `roles:`) and that seat is always dealt it; the other roles are dealt at random to the rest. A role that is not in `roles:`, or more seats set to a role than the match has, is an error. In the app this is the seat's "Role" choice (Random by default).
- **Fair impostor turns** (`rules.fair_rotation`, on by default). Before the match's `config.yaml` is written, the game reads the last 12 matches in the same match folder (`--out`) and gives each seat that has not been on the impostor team lately a better chance to be dealt it: +0.5 weight per match in a row without an impostor turn, up to 4 times the plain chance. A seat is followed by its color, except a person's seat (player type `human`), which is followed as one player whatever color it takes. The weights are saved in `config.yaml` as `role_weights`, so replaying that config with the same seed deals the same roles. Turn it off with `--set rules.fair_rotation=false`; then the deal depends only on the seed (and any set roles).

## Endpoints and API keys

An endpoint is a named model server. Seats point at it with `endpoint: <name>`.

```yaml
endpoints:
  local:
    adapter: openai_compat
    base_url: http://localhost:8080/v1   # your server's address
    model: local-model
    concurrency: 1      # the local server handles one request at a time
    # api_key_env: MY_KEY_VAR
```

- `api_key_env` is the **name** of the key. The game reads the environment variable of that name first, then the keys saved in the app's Settings (`secrets.json` in `%USERPROFILE%\.tip`, or in `$TIP_HOME` when that is set). Never put the key itself in a match file. Keys are not written to the match folder.
- A seat's `endpoint:` name is looked up in the match file's `endpoints:` block first, then in the endpoint library: `data/endpoints/defaults/` (ships `local.yaml` and `claude.yaml`) and `data/endpoints/custom/` (the app's Library → Model servers saves there; this folder, like every `data/*/custom/` folder, is not committed to git, so your server addresses stay private). A match file's `endpoints.<name>` block is laid over the library entry of the same name, so `--set endpoints.local.base_url=...` changes only the address. The values used are copied into the match's `config.yaml`.
- `timeout_s` (default 120) limits each model call. A slow or failed call counts as a bad answer: one retry, then a fallback. A match never crashes because of a model.
- `adapter: cli_subprocess` runs a command instead (default: `claude -p`). Set `command:` to change it; it must contain `{system_file}`.

### If the local model thinks out loud

Some local models spend their reply budget on hidden "thinking" before the answer, so the reply is cut off (`finish_reason: length`) or empty. `model_io.jsonl` records `reasoning_chars` (the length of that thinking, not the text) so you can tell. Two things to try:

- Raise `max_tokens` on the endpoint.
- Turn thinking off with `extra_body: {chat_template_kwargs: {enable_thinking: false}}` on the endpoint. This is an untested option and is not in the shipped configs; whether the server honors it depends on its template.

When a call fails with an HTTP error, `model_io.jsonl` keeps the first 300 characters of the response body under `error_body`.

## Running a match on the server

The server lets you start matches, pause them, step through them one step at a time and play a seat yourself. `tip match run` (above) does not need it.

Start it in one terminal and leave it open:

```
uv run tip server start
```

It listens on `127.0.0.1` (this computer only), port 8765. Options: `--port`, `--data`, `--out` (where match folders go), `--max-running` (matches at once, default 1) and `--no-ping`. It writes its address and access token to `server.json` in `~/.tip` (or the folder in `$TIP_HOME`) and prints where that file is. The token is never printed. Anyone with the token controls the server, so do not share it. If you pass a `--host` other than `127.0.0.1`, `localhost` or `::1`, the server prints a warning saying so. The server keeps no access log, because a log could contain the token.

If the port is already in use (for example, a server is already running), `tip server start` stops with an error and leaves the running server's `server.json` alone. When the server stops cleanly (Ctrl+C), it stops the matches that are still open, gives open requests up to 5 seconds to finish, and removes its `server.json`.

The other commands find the server from `server.json`. To use another server, pass `--server` and `--token`, or set `TIP_SERVER` and `TIP_TOKEN`.

### Step through a match from the terminal

```
uv run tip match create claude-seat-classic
uv run tip match start <id>
uv run tip match step <id>          # one step; --n 5 for five
uv run tip match status <id>
uv run tip match log <id> --type decision
```

- `tip match create <config>` takes a name under `data/matches` or a path to a YAML file. `--set key=value` works as it does for `tip match run`. It prints the match id and any warnings.
- Other controls: `pause`, `resume`, `stop`, `list`, and `tip match mode <id> autopilot` or `step`.
- `tip match log <id>` prints one line per event: `seq tick type actor payload`. Filters: `--agent`, `--type`, `--since`. It shows everything, including secret roles, so it is the owner's view.
- Matches whose config says `run_mode: step` wait for `tip match step`. Matches in `autopilot` run on their own.
- A step is one checkpoint: one free-roam tick (with every decision made in it), one meeting turn, one naming decision, one introduction, or one final-words message.
- A match you create but do not start keeps its `events.jsonl` open until you stop it or the server exits. On Windows you cannot delete its folder before then; run `tip match stop <id>` first.

### Join a seat yourself

To play a seat from the terminal (or hand it to a command-line agent), use `claude-seat-classic.yaml` or any config with a seat set to `adapter: cli`:

```
uv run tip seat join <match id> Orange     # prints a token and the wait command
tip seat wait --server <url> --token <token>
tip seat act --server <url> --token <token> --file answer.json
```

Here `tip` is the project's command: use `uv run tip` from the project folder, or the full path `<repo>\.venv\Scripts\tip.exe` on Windows. Put the JSON answer in `answer.json`. On Windows, prefer `--file`: PowerShell 5.1 strips the inner double quotes from `--json '{...}'`. `--json` works in bash and PowerShell 7.

`--file` reads UTF-8 (with or without a BOM) or UTF-16 with a BOM, which is what PowerShell 5.1's `>` and `Out-File` write. Any other encoding fails with `error: ... save answer.json as UTF-8`.

`tip seat wait --json` prints the request as JSON, including its `request_id`: this seat's own counter (1, 2, 3, ...). To make sure an answer only goes to the request it was written for, pass that number to `tip seat act --request-id <n>`. If the request is no longer waiting (for example, it timed out and the match moved on), the answer is refused with an error and exit 1; run `tip seat wait` for the current request. Without `--request-id`, the answer goes to whatever request is pending.

`tip seat wait` exits 3 when the match is over. See `docs/playing-as-a-cli-agent.md` for the full loop and the fairness limits.

### Edit or reset prompts and personalities over HTTP

The server exposes the same editable texts as the folders described below. These examples use `$TIP_TOKEN` (the token from `server.json`) and the default address. Names include the file ending.

```
# list, read
curl -H "Authorization: Bearer $TIP_TOKEN" http://127.0.0.1:8765/api/prompts
curl -H "Authorization: Bearer $TIP_TOKEN" http://127.0.0.1:8765/api/prompts/retry.md
curl -H "Authorization: Bearer $TIP_TOKEN" http://127.0.0.1:8765/api/personalities/detective.yaml

# edit (saves a custom copy; the reply lists any warnings)
curl -X PUT -H "Authorization: Bearer $TIP_TOKEN" -H "Content-Type: application/json" \
  -d '{"text": "new wording here"}' http://127.0.0.1:8765/api/prompts/retry.md

# reset to the shipped default
curl -X DELETE -H "Authorization: Bearer $TIP_TOKEN" http://127.0.0.1:8765/api/prompts/retry.md
```

A read shows the current text, the default and whether it is customized. The same routes work under `/api/personalities/`. Edits apply to matches created **after** the edit; a match keeps a copy of the texts it was created with.

## Players name themselves

After roles and personalities are handed out, and before the first tick, each player picks a public name. They go one at a time, in the order of the seats in the config, and each one sees the names already taken. The prompt says the name is public and stays for the whole match: everyone sees it, and the others use it to talk to them and to vote. It also says the name should fit the character and must not give away anything secret.

- The game checks each name. Odd character forms (such as full-width letters) are first turned into their plain form, and the plain form is what gets saved.
  - 2 to 20 characters, starting with a letter, then only letters, digits, spaces, `'` or `-`.
  - Not a name already taken (in any case).
  - No other player's color, as the whole name or as a word ("Red Fox" is fine for Red, not for Yellow).
  - No reserved word as a whole word, in any case, also in the plural (such as "Impostors" or "Imposters"). Reserved words are every role name, the vote words `skip`, `none` and `no one` (always, so a vote by name can never count as a skip), and the words in `rules.reserved_names`. The default list is `skip`, `you`, `nobody`, `everyone`, `system`, `narrator`, `host`, `crewmate`, `someone`, `anyone`, `imposter`. The naming prompt lists all reserved words.
- The prompt also lists the names chosen in the last 10 matches in the same match folder and asks the player to pick a fresh one. This is a request in the prompt, not a check: a repeated name is still accepted.
- A bad name gets one retry with the reason. If the second try also fails, the player keeps its color as its name.
- The color stays the player's id everywhere: config, logs and events. The name is for display. Players see each other as `Name (Color)` in every list in the prompt: the player list, who is in the room, the meeting lists, the choices for each action, their notes on players and their own past answers ("You voted: Nia (Red)"). The event lines use the name. Players can answer with the name, the color, or `Name (Color)`.
- Bots (`random`) pick from a fixed list of 16 names, so bot matches stay repeatable.
- Each name is logged as a public `agent_named` event. `tip match run --watch` shows the names, and the server's match status (`GET /api/matches/<id>`) lists each seat's `name`.
- In step mode each naming decision is one step, and so is each introduction.
- To turn naming off: `--set rules.self_naming=false` (or `self_naming: false` under `rules:` in the match file). Then nobody is asked and no names are logged.
- The naming instructions are the prompt text `response_name.md` (the recent-names line is `recent_names` in `formats.yaml`). Edit or reset it like any other prompt text (see below). The names already taken are shown in `user.md`, so the system text stays the same for every player.
- If you keep a custom copy of `system.md`, `user.md`, `response_name.md` or `formats.yaml` from an older version, it may lack newer lines such as the player list (`${roster}`), your public name (`${self_name}`), the names already taken (`${taken_names}`), the recent names (`${recent_names}`) and the `player` / `player_self` / `recent_names` formats. Reset the file, or copy those lines from the current default, to get them.

## Final words

When a match ends (a win or a stall or time limit), every seat gets one last turn, and so the game has a short epilogue. The setting is `rules.final_words` ("Final words", on by default).

- Each seat makes one `final_words` decision. Seats that were out of the game speak first (their message is tagged as coming from the neural link), then the survivors, each group in seat order. Later speakers see the earlier messages.
- The prompt says the game is over and gives the result, the impostors and every player's role. Nothing has to stay secret. The seat should stay in character and write a real message. An empty `speech` is a pass.
- Answer with `{"reasoning": "...", "speech": "..."}`, the same shape as `introduce`. Each message is a public `final_words` event with `{who, text, dead}`, logged after `match_ended`. The replay shows them in the transcript and on the end card.
- Only seats that are asked for a prompt (humans and AI seats) speak. Built-in bots are skipped, so bot-only matches are unchanged. In step mode each message is one step. The match shows as running until the last message arrives, and a human seat with no time limit holds it open until it answers or passes.
- The talk can go on after the last words. A person's seat (player type `human`) may add `"want_replies": true` to a non-empty final message (in the app: "Ask everyone to reply"). After everyone's last words, every AI seat replies once (reason `final_reply`), and each person who asked is asked again (reason `final_more`), where they may write more and ask again, or pass. This repeats while someone asks, up to 50 rounds per match. These messages are `final_words` events too, with an extra `after` field: the round number, from 1. `want_replies` from any other seat, or on any other decision, is ignored.
- Turn it off with `--set rules.final_words=false`. The wording is the prompt text `response_final_words.md`, plus the `final_words`, `final_reply` and `final_more` reasons in `reasons.yaml`, the `result_*`, `final_role`, `final_dead` and `final_alive` lines in `formats.yaml`, and the `final_words` lines in `event_text.yaml`.

## Characters and introductions

Two rules (both on by default) add role-play. They change no game rule: backstories, secrets and introductions are flavor.

- `rules.backstories` ("Players invent characters"): in the naming round each prompted player also writes a backstory (who it is, why it is aboard, what it wants). Players on the impostor team also write a secret: why their character works against the crew. A missing backstory (or secret) gets one retry naming the missing field; after a second failure the player keeps its color and has no character. It needs `rules.self_naming`: with naming off, nobody is asked for a backstory. A crew answer that includes a secret anyway is ignored. Bots are never asked.
- `rules.character_words` ("Character keywords", on by default) and `rules.curveball_chance` ("Curveball chance (%)", 35; 0 turns curveballs off): before its naming decision each prompted player is dealt private keywords, one each for temperament, wants, fears, quirks, hobbies and origin, plus one curveball (an odd, extreme or funny trait) with that chance. The draw is seeded by the match seed (child rng `words:<color>`), and a word is not dealt twice in a match while its list has more. It is logged as a private `character_seeded` event (`{"agent", "words"}`, visible to that player; the replay shows the words next to the backstory with Show secrets). The naming request lists the words and tells the player to let the origin shape its name and backstory and to use the rest as inspiration. The words give no abilities. It needs `rules.backstories`; bots get none. A human player gets keywords too: the name form shows them as "Ideas for your character" (to use or ignore). The lists live in `character_words.yaml`, the wording in `character_words.md`; turn it off with `--set rules.character_words=false`.
- `rules.introductions` ("Players introduce themselves"): after naming and before the first tick, each player in seat order makes one `introduce` decision and speaks once to everyone. An empty introduction is a pass: nobody hears anything. Introductions are public (`introduction` events) and are never summarized away. Bots always pass.
- A player's character, secret and the introductions go into its system text (`## Your character`, `## Introductions`). The player is told to believe its story and speak in character.
- Turn them off with `--set rules.backstories=false` or `--set rules.introductions=false`.
- The wording lives in prompt texts you can edit or reset: `character_backstory.md` (open questions only, no examples), `character_secret.md`, `character_words.md`, `character_words.yaml` (the word lists), `character_rules.md`, `response_introduce.md`, plus the `introductions` reason in `reasons.yaml` and the `introduction` line in `event_text.yaml`. If you keep a custom copy of `system.md` from an older version, it may lack the character and introductions sections; reset it or copy them from the default.

## Personalities and prompts

Every personality and every piece of prompt wording is a text file you can edit.

- Shipped defaults: `data/personalities/defaults/` and `data/prompts/defaults/`. Do not edit these.
- Your edits: a file with the same name in `data/personalities/custom/` or `data/prompts/custom/`. A custom file wins over the default.
- **Edit**: copy the default into the `custom/` folder and change the copy.
- **Add** a personality: create a new `.yaml` in `data/personalities/custom/` (copy an existing one for the format), then use its name in a seat: `personality: my_name`.
- **Reset**: delete the custom file. The default is back. With the server running you can also edit and reset over HTTP (see above).
- Prompt texts use `${name}` placeholders. An unknown placeholder is kept as written and shown as a warning at the start of the run.
- Each match saves a copy of the texts it used (`prompt_texts.json`) and each seat's final settings (`personalities.json`), so edits never change a finished match.

The app does all of this with buttons: the New game wizard picks a personality per seat, and the Library edits personalities, prompts and the other files, with Reset to default.

## Memory settings

Each AI seat keeps notes of what it has seen and done. Under `memory:` in a config:

- `budget_tokens` (default 24000): the most note text a seat sends with each question. Size is estimated as characters divided by 4. Keep it well below your model server's context size.
- `summarizer` (default `local`): which endpoint shortens old notes when the budget is exceeded, or `self` to let each seat do it. If none is available, the oldest notes are cut instead.
- `strategy` (default `full_then_summarize`): keep everything until the budget is hit, then shorten the oldest.

## Secret powers and fake task work

Finishing a whole real task can sometimes give a player a one-use secret power. Players are not told in advance: the rules text only says "Finishing real task work can sometimes bring unexpected benefits." (shown only when powers are on). The player who finds one is told privately what it is and how to use it. Set these under `rules:` in a setup, or with `--set rules.power_chance=50`.

| Setting | Default | What it does |
|---|---|---|
| `powers` | `true` | Master switch for secret powers. |
| `power_chance` | `30` | Chance (0-100) that finishing a real task gives a power. |
| `powers_per_game` | `2` | The most powers handed out in one match. |
| `powers_per_player` | `1` | The most powers one player can get. A player never gets the same power twice. |
| `power_deck` | all twenty | Which powers can be handed out: `tracking_bug`, `camera_hack`, `cloak`, `nanobots`, `last_words`, `shield_pulse`, `overclock`, `dossier`, `omniscient_window`, `proof_of_presence`, `echo_recorder`, `play_dead`, `dead_switch`, `double_vote`, `emergency_veto`, `meeting_device`, `teleporter`, `skip_meeting`, `anonymous_announcement`, `distraction`. |
| `bug_ticks` | `5` | How long a tracking bug keeps reporting its target's room and action. |
| `camera_hack_ticks` | `2` | How long a camera hack shows every room and every kill. |
| `cloak_ticks` | `3` | How long a cloak shows the user as "a cloaked figure". It does not stop kills. |
| `nanobot_delay` | `3` | Ticks after injecting before the nanobots can be set off (the target can react). |
| `nanobot_window` | `3` | Ticks the holder then has to set them off. After that they are spent. |
| `echo_ticks` | `5` | How long a planted echo recorder passes on everything said in its room. |
| `play_dead_ticks` | `5` | The most ticks a player can play dead (they choose 1 up to this). |
| `dead_switch_sabotage` | `lights` | The sabotage a dead switch starts when its holder is killed. |
| `last_words_cooldown` | `5` | Ticks a last-words holder must wait after recording a message before they can replace it. The message is broadcast, as a system-confirmed death notice, at the end of the tick the holder is killed (not when voted out). |
| `meeting_device_cooldown` | `5` | Ticks a portable meeting device must rest after it called a meeting before it can be used again. |
| `teleporter_uses` | `2` | How many times a portable teleporter works before it is spent. |
| `announce_uses` | `2` | How many anonymous announcements the holder can send before the power is spent. |
| `distraction_uses` | `1` | How many fake emergency alerts the holder of a distraction can play before it is spent. |
| `fake_task_time` | `50` | How long a fake task takes, as a percentage of the real task time. |
| `fake_notice_chance` | `10` | Each tick, the chance (0-100) that each other player in the room notices the work looks fake. |
| `impostor_real_tasks` | `true` | Impostors may do a task for real: full time, it counts toward the crew's task bar, and it can earn a power. Faking stays available. |

The twenty powers. Unless noted, a power is used once and then spent.

- **Free-roam actions:** a tracking bug (`plant_bug`, target in your room; you learn their room and action for a while), a camera hack (see every room and kill for a while), a cloak, nanobots (inject a player in your room with a message; after the wait you get a window to kill them from anywhere; crew can hold them), last words (a message you can replace every few ticks; if you are killed, everyone is told at once that you are confirmed dead and hears it; never spent), overclock (a second action in the same tick), dossier (privately learn any player's true role), echo recorder (hear everything said in your room for a while), omniscient window (see every room at the end of the tick; everyone is told where you are) and play dead (look like a body for 1 to `play_dead_ticks` ticks; never spent, so it can be used again).
- **Portable:** a meeting device (calls a meeting from any room with reason `device`, the caller speaks first; never spent, rests `meeting_device_cooldown` ticks; blocked during a reactor or oxygen emergency) and a teleporter (the `teleport` action with `to`: any other room at once, through locked doors, `teleporter_uses` charges; others see `vanished` / `appeared`; a follower loses you).
- **Messages from nobody:** an anonymous announcement (`announce` with `text`, up to 300 characters: a public message to everyone that names no sender; `announce_uses` charges; in free roam it is an action, in a meeting it rides on any meeting answer as an `"announce"` field) and a distraction (`distraction` with `room` and an optional `problem`: a fake station alert to everyone calling all hands to that room; there is no real emergency and nobody has to go; `distraction_uses` charges).
- **Passive:** a shield pulse (blocks the first kill or nanobots attempt and tells you who tried) and a dead switch (a system fault, `dead_switch_sabotage`, starts when you are killed).
- **Used in a meeting:** double vote (your vote counts twice) and emergency veto (cancels an ejection; it is spent only when it actually cancels one), both sent with the vote as `"vote_power": "double_vote"` or `"emergency_veto"`; skip meeting (`"skip_meeting": true` on any meeting turn: you sit that meeting out, with no more turns and no vote, nobody else is told, and votes for you count as skip); and proof of presence (see below).

Proof of presence works from a log the game keeps itself: while powers are on and `proof_of_presence` is in the deck, the game records at the end of every free-roam tick which room each living player is in (a hidden record that no player sees). A holder can, on any discussion turn of a meeting (speak, hand raise or reply), add `"show_proof": <tick>` with an earlier free-roam tick. The game then posts a public `proof_shown` event after the speech: where the holder was at the end of that tick and who else was in that room (true names, hiding players included). The power is then spent. A tick with no record is ignored and the power is kept. The prompt shows the range of ticks the holder can prove.

Overclock, dossier, echo recorder, omniscient window, the meeting device, the anonymous announcement and the distraction are free: the action list marks them `free`, and the player is asked again for the action in the same tick. The meeting fields (`vote_power`, `show_proof`, `skip_meeting`, `announce`) are ignored unless the player holds that power and the turn allows it. The player who calls a meeting speaks first; the others follow in a seeded shuffle.

## Where the logs land

Each match gets a folder like `matches/20261129-101500-1/`:

| File | Contents |
|---|---|
| `events.jsonl` | Every game event, in order. This is the match record. |
| `config.yaml` | The final settings used. |
| `prompts.jsonl` | Every prompt sent to an AI seat (AI matches only): id, agent, tick, kind, attempt, and the system and user texts; for conversation-mode seats also `session` (system, first-turn and later-turn texts). |
| `model_io.jsonl` | Every model call: reply, timing, token counts, errors (AI matches only; absent for bots). |
| `prompt_texts.json`, `personalities.json` | The prompt wording and seat settings used. |

## Fairness notes

All seats get the same prompt, built from only what that seat could see. Conversation-mode seats get the same facts split across the conversation and keep earlier turns until the conversation passes its size limit, instead of the memory summary. Prompts never say which model or provider is playing.

For `cli_subprocess` seats (Claude Code):
- No tools: it cannot read files, browse or run commands.
- It runs in an empty temporary folder (with `session: true`, in `~/.tip/seat-sessions`; the system file is still written to a temporary folder) with project-only settings (`--setting-sources project`) and slash commands off, so your user-level hooks, plugins and slash commands do not apply. `--bare` is not used because it requires an API key and this setup uses your Claude login.
- Claude Code may still load your user-level `CLAUDE.md`; this has not been checked. Treat the Claude seat as possibly carrying that extra context.
- With `session: false` it is stateless: each decision is a new process, and its memory is the notes sent in the prompt, same as every other seat.
- With `session: true` (the shipped `claude` server) each player keeps one conversation, run in `~/.tip/seat-sessions`, using `--session-id` and `--resume`. After any failed call, or when the conversation passes `session_max_tokens` (default 60000), the player starts a new one. The size limit only works with the default `output: claude_json`. Claude Code keeps its own session files and cleans old ones up itself. The wording is in the editable prompts `session_start.md` and `session_turn.md`. In one test on Haiku, one player over 22 turns cost $0.0395 without this mode and $0.0165 with it (about 58% less); your costs will vary.
- `model` sets the model (empty uses the Claude Code default).

## Live tests

Tests that use the real local server are off by default. To run them (needs the server to be reachable):

```
TIP_LIVE=1 uv run pytest tests/test_live.py -q
```

On Windows PowerShell: `$env:TIP_LIVE=1; uv run pytest tests/test_live.py -q`. They check that one decision parses and that a short match (8 ticks) finishes with fewer than 25% fallbacks. The normal `uv run pytest` never touches the network.
