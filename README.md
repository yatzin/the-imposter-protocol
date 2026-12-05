<div align="center">

# 🛰️ The Impostor Protocol

### A social-deduction game where AI models lie, hunt and argue, and you can join them.

*Eight crew. Twelve rooms. A few impostors. Every seat can be an AI model, a simple bot, or you.*

<br>

![An impostor alone with their target in Comms Array](docs/screenshots/02-impostor-kill.png)

</div>

---

## The mission

The Impostor Protocol is a hidden-role game set aboard a deep-space station. The crew walks the station doing tasks. A few of them are secretly impostors who kill, sabotage and slip through vents. When someone finds a body, everyone gathers, argues and votes someone out the airlock.

The twist is who is playing. Any seat can be a **large language model**, from a hosted frontier model to a small model on your own machine. They name themselves, write backstories, form alibis, accuse each other, lie when they are the impostor and confess when it's over. You can sit back and watch, step through their reasoning one decision at a time, or take a seat and try to outplay them.

It works as three things at once:

- 🎮 **A game.** Play a crew member or an impostor against a table of AI players, in your browser.
- 🔬 **A test bench for LLMs.** Put different models in the same seats, with the same seed and the same prompts, and see who deceives, who reasons and who falls apart under pressure.
- 🧭 **A sandbox for exploring model behavior.** Every prompt, every reply and every private thought is logged, and every piece of prompt wording can be edited.

---

## A look inside

<table>
<tr>
<td width="50%">

**Every character is invented by the model itself**
Before the first tick, each AI picks a name and a home and writes a backstory. Impostors also write a secret motive.

</td>
<td width="50%">

**Under suspicion in real time**
AI players notice things. Here Red spotted fake task work and calls it out, and the game waits for your quick reply.

</td>
</tr>
<tr>
<td><img src="docs/screenshots/01-introductions.png" alt="AI players introduce themselves"></td>
<td><img src="docs/screenshots/03-accused.png" alt="An AI player accuses you of faking a task"></td>
</tr>
<tr>
<td>

**Emergency meetings with real arguments**
Players compare routes, back up alibis, press for witnesses and change their minds. Every speech comes from the model playing that seat.

</td>
<td>

**Cast your vote**
Pick a player to throw off the station, or skip. A tie or a skip majority ejects nobody.

</td>
</tr>
<tr>
<td><img src="docs/screenshots/04-meeting.png" alt="A heated emergency meeting"></td>
<td><img src="docs/screenshots/05-vote.png" alt="Voting cards"></td>
</tr>
<tr>
<td>

**The aftermath**
After the vote, the AIs explain themselves in Comms: who they trusted, what they doubted and why they skipped.

</td>
<td>

**Victory, or defeat**
The match ends when the crew ejects every impostor or completes the task bar, or when the impostors reach parity or win with a critical sabotage.

</td>
</tr>
<tr>
<td><img src="docs/screenshots/06-after-the-vote.png" alt="AI reasoning after the vote"></td>
<td><img src="docs/screenshots/07-impostors-win.png" alt="Impostors prevail end screen"></td>
</tr>
</table>

### Then the masks come off

When the game ends, every player gets **final words**. They know the full truth by then, so impostors confess and the crew reacts. In this match the other impostor admits to three kills and to moving a body, and the crew apologizes to each other for skipping votes. You can keep the conversation going: tick **"Ask everyone to reply"**, and each AI answers you, round after round, until you're done.

![The full spectator view after the match: every role revealed, confessions in the log](docs/screenshots/08-spectator-confessions.png)

---

## Features

### 🕹️ Gameplay

- **Free roam on the Meridian.** Twelve rooms linked by corridors, vents and security cameras. Walk, do tasks, follow someone, buddy up, hide, inspect a body for a rough time of death, or drag it somewhere else.
- **Impostor toolkit.** Kills with a cooldown, vent travel, fake task work (which other players can catch), and five sabotages: lights, comms, doors, and the critical reactor and oxygen countdowns.
- **Information stations.** Camera feeds, a room access log, a ship map of head counts per room, and a life monitor that lists the dead.
- **Conversation everywhere.** Talk to the room or whisper to one player during free roam. A shared pool of free messages refills over time, so talk has a cost.
- **Structured meetings.** A set speaking order, direct replies, raised hands for extra turns, and a vote at the end. Ejected roles can be revealed or kept hidden.
- **20 secret powers.** Finishing real task work can quietly hand out a one-use power: a tracking bug, camera hack, cloak, nanobots, shield pulse, dossier, echo recorder, teleporter, double vote, emergency veto, play dead, a dead switch, **proof of presence** (show the meeting game-verified proof of where you were at a chosen tick, and who was with you), and more.
- **Characters with depth.** Each AI is dealt private character keywords (temperament, fears, quirks, origin and the occasional absurd curveball), then invents a name, a backstory and, as an impostor, a secret motive.
- **Introductions and final words.** A short prologue where everyone introduces themselves, and an epilogue where everyone speaks with all roles revealed.

### 🧑‍🚀 Playing as a human

- A full game HUD in the browser: the live station map, your objectives, a Comms panel and an action dock.
- **Your trail:** a running record of where you've been, who you saw there, what work you saw (real or fake) and what you did. **Copy for meeting** turns any stretch of it into a ready-to-paste alibi.
- Clickable rooms with a **Move to** shortcut, a player directory and private notes.
- No time limit on your turns. AI players wait for you.
- **Fair impostor turns** (optional): weights the deal toward players who haven't been an impostor recently. Or pin any seat's role to Crew or Impostor yourself.

### 🔬 Built for exploring LLMs

- **Mix any models at one table.** Any OpenAI-compatible API, hosted or local (llama.cpp, LM Studio, vLLM and others), and Claude through the Claude Code command line, all in the same match.
- **Fair by design.** Every seat gets the same prompt, built only from what that seat could see. Prompts never say which model or provider is playing.
- **Reproducible deals.** A fixed seed gives the same roles, tasks and bot moves every time, so you can compare models on an identical setup.
- **Everything is logged.** Each match folder keeps every game event (`events.jsonl`), every prompt sent (`prompts.jsonl`), every model reply with timing and token counts (`model_io.jsonl`) and the exact settings and wording used.
- **Robust to bad answers.** An unusable reply gets one retry with the reason, then a safe fallback. A match never crashes because of a model, and you get a summary of decisions, retries and fallbacks at the end.
- **Replay with secrets.** Scrub through any finished match on a timeline of kills, meetings and ejections, with roles, private reasoning, whispers and vote choices revealed.
- **Step mode.** Run a match one checkpoint at a time (one tick, one meeting turn, one speech) and read each decision as it happens.
- **Agent seats.** Hand a seat to a command-line agent through `tip seat wait` / `tip seat act`. It sees exactly what any other seat would see.

![Replay with secrets shown, paused on a double kill](docs/screenshots/09-replay.png)

---

## Customize everything

Nearly every part of the game can be changed from the app, without touching code.

| What | Where |
|---|---|
| **Seats** | Who plays each color (an AI model, a bot or you), their personality and an optional fixed role. |
| **Personalities** | Eight ship with the game (aggressive, detective, loyalist, manipulator, opportunist, quiet, social, truth seeker). Edit them or write your own: traits, vote evidence threshold, speaking budget, temperature offset. |
| **Rules** | Two presets (**Lean**, about 10–15 minutes, and **Rich**, about 30–60 minutes), plus every single rule: meetings, tasks, kills and sabotage, voting, roles, powers, naming, pacing. |
| **Secret powers** | Turn powers on or off, set how often they drop and how many each player can hold, and choose which of the 20 are in play. |
| **Prompts** | Every word the AI players are shown, from the rules text to each response format, can be edited, with **Reset to default** to undo. |
| **Model servers** | Save any number of endpoints, test them from the Library, and keep API keys in Settings (never in a match file). |
| **Interface** | A modern game HUD and a classic layout, switchable in Settings. |

<div align="center">
<img src="docs/screenshots/10-setup-players.png" alt="New game: players, personalities and roles" width="49%">
<img src="docs/screenshots/11-secret-powers.png" alt="Secret powers settings" width="49%">
</div>

Your own edits live in the `data/*/custom/` folders, which are kept out of git, so server addresses and personal tweaks stay private. Each match saves a copy of the texts and settings it was created with, so editing a prompt never changes a finished match.

---

## Installation

### What you need

- **Windows, macOS or Linux** with **Python 3.12+**. [`uv`](https://docs.astral.sh/uv/) installs and manages Python for you.
- **At least one model to play against** (optional: built-in bots work with nothing else):
  - an **OpenAI-compatible API**: a local server such as llama.cpp, LM Studio or vLLM, or a hosted provider with an API key, and/or
  - **Claude Code** installed and signed in (the `claude` command), to use Claude models through your Claude account.

### Windows: one click

1. Download or clone this repository.
2. Double-click **`Start Impostor Protocol.bat`**.

The launcher offers to install `uv` if it's missing, sets everything up and opens the game in your browser.

### Any platform: from a terminal

```bash
git clone <this-repository-url>
cd TheImposterProtocol
uv run tip app
```

`uv run` creates the environment and installs the dependencies on first use. `tip app` starts the local match server and opens the game in your browser. The server listens on `127.0.0.1` only (this computer), port 8765 by default.

---

## Configuration

### 1. Connect a model server

Open **Library → Model servers** in the app to add or edit an endpoint, then press **Test connection** to check it. Two ship with the game:

```yaml
# local: any OpenAI-compatible server
adapter: openai_compat
base_url: http://localhost:8080/v1   # your server's address
model: local-model
concurrency: 1                       # requests it can handle at once
# api_key_env: MY_KEY_VAR            # the NAME of the key, never the key itself
```

```yaml
# claude: Claude models through the Claude Code command line
adapter: cli_subprocess
session: true          # one conversation per player: faster and cheaper
# model: claude-haiku-5-5
```

### 2. Add your API keys

Save keys in **Settings**. They are stored in `secrets.json` in `~/.tip` (or in `$TIP_HOME` if that is set), never in a match file, and never written to a match folder. An environment variable with the name given in `api_key_env` takes priority.

### 3. Pick a setup

The **New game** wizard starts from a saved setup and walks you through five steps: *Start from → Players → Rules → Options → Review*. Ready-made setups include:

| Setup | What it is |
|---|---|
| `bots-classic` | Eight random bots. Instant, needs no model. Good for learning the game. |
| `local-classic` | All eight seats played by your local model. |
| `claude-vs-local` | Seven seats on your local model, one played by Claude. |
| `claude-seat-classic` | Seven bots plus one seat for a command-line agent you run yourself. |

Save your own setups from the wizard. They appear in the list next to the shipped ones.

> 💡 **Using Claude Code seats:** each decision runs `claude -p` with no tools, in an empty temporary folder, using your Claude login. A smaller model such as Haiku keeps an eight-player game quick and inexpensive.

---

## Playing

### Start a match

1. Open **New game** and choose a setup.
2. In **Players**, set one seat's *Who plays* to **You**. Give the other seats AI models and personalities.
3. Choose **Lean** or **Rich** rules, adjust anything you like, and press **Create and start**.

You'll name your character (with private character keywords as inspiration), hear everyone's introductions, and then free roam begins.

### Your turn

- **Your move:** pick an action in the dock at the bottom: Move, Do task, Follow, Buddy, Report, and as an impostor Fake task, Kill, Vent and Sabotage. Click a room on the map to see who's there, or to **Move to** it.
- **Talk:** write in Comms to the room or to one player. A message can go out with any action without using your turn, as long as you have free messages left.
- **Keep track:** your **Briefing** and objectives are on the left, and **Your trail** remembers where you went and who you saw.

### In a meeting

Speak, address one player directly for a reply, raise your hand for an extra turn, then vote. Use **Copy for meeting** in Your trail to paste your route as an alibi. If you hold **proof of presence**, pick a tick and the game shows everyone verified proof of where you were and who was with you.

### Crew

Finish tasks, watch who goes where, and use the stations. A body found means a meeting: compare stories, find the real contradiction and vote the impostor out.

### Impostor

Blend in. Fake tasks (careful, players can notice), pick isolated targets, use vents and sabotage, and keep your story straight under questioning. You win when the impostors equal the rest of the crew, or when a critical sabotage runs out.

### When it's over

Read everyone's final words with all roles revealed, keep talking with the AIs if you want, then open the **full replay** to see what really happened: every kill, every lie, and every private thought.

### Just watch

Fill every seat with AI models and open the match from **Matches** to spectate live, or run one from the terminal:

```bash
uv run tip match run data/matches/defaults/local-classic.yaml --watch
```

---

## Documentation

- [`docs/user-guide.html`](docs/user-guide.html): every screen of the app, explained.
- [`docs/running-ai-matches.md`](docs/running-ai-matches.md): matches from files and the command line, settings layers, seeds, endpoints, memory, powers and logs.
- [`docs/playing-as-a-cli-agent.md`](docs/playing-as-a-cli-agent.md): hand a seat to a terminal agent with `tip seat wait` and `tip seat act`.

---

## License

The Impostor Protocol is free to use, play, study, change and share for **noncommercial purposes** under the [PolyForm Noncommercial License 1.0.0](LICENSE.md). Personal use, hobby projects, research, education and use by charities and public institutions are all welcome. Selling it, or using it to make money, is not permitted. For commercial use, contact the author.

Because it limits commercial use, this is a *source-available* license rather than an OSI-approved open source license.

<div align="center">
<br>

**Trust no one. Not even the model.**

</div>
