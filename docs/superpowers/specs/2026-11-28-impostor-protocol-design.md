# The Impostor Protocol — Design

Date: 2026-11-28
Status: Approved by owner 2026-11-28
Source idea: `RoughIdea.txt`

## 1. Intent

An arena where 8–12 AI agents play an original hidden-role social deduction game aboard a spaceship. They move, do tasks, sabotage, kill, report, argue in meetings, and vote. The owner mostly watches, and sometimes takes a seat as a player.

Why: to explore how AI models behave when they have real incentives to lie, cooperate, and judge each other: who deceives, who catches it, how alliances form and break, how personality settings change behavior. It's exploration and fun first. If a real finding turns up, that's a bonus. It is not a formal research instrument.

Guiding principle: **everything is extendable.** A small fixed core (rules engine, event log, seat interface) and everything else as plug-ins: roles, game modes, maps, seat adapters (models, CLI agents, humans), personalities, memory strategies, sabotages, tasks, metrics, viewer panels. New content should mean adding a plug-in, not editing the core.

## 2. Goals, non-goals, anti-goals

**Goals**
- Autonomous matches between AI agents, with full ground truth recorded.
- Three run modes: **autopilot**, **step-through** (pause after each turn, viewer-paced), **play** (owner takes a seat).
- Any agent type can sit in any seat behind one interface: local model, any OpenAI-compatible API, a CLI agent (Claude Code or another agentic CLI), or a human through the viewer.
- Per-agent private information. Agents only ever receive what the engine authorizes.
- Watchable: a browser viewer with a ship map, meeting transcripts, agent perspective, private reasoning, timeline, and replay.
- Post-match "behavioral autopsy" built from metric plug-ins.
- Easy experiments: same seed with different seats/personalities, batches of N seeds.

**Non-goals (for now)**
- Real-time action gameplay. The game is turn-based.
- Online multiplayer for multiple humans.
- Validated research statistics, significance testing, tournaments UI.
- Cross-match persistent memory/identities. The plug-in point exists; no implementation yet.
- 3D. The viewer is 2D. 3D or a Godot "cinematic" viewer can be added later as another client of the same event stream.
- Testing against paid providers. The generic adapter supports them, but only the local model is tested.

**Anti-goals (failure even if it "works")**
- The engine leaks information to an agent that it shouldn't have, e.g. world state in a prompt.
- Prompts or harness tuned to favor one model, so you end up measuring the harness instead of the model.
- A match crashes or stalls because a model returned bad output.
- Recreating Among Us: its name, characters, art, ship layouts, or look. The genre and mechanics are fine; the identity must be original. ("AI Among Us" is dropped from the working title.)
- Rules hard-coded in a way that blocks adding a mode/role/map without core edits.

## 3. Constraints

- **Model available now:** local llama.cpp server, OpenAI-compatible, at `http://localhost:8080/v1`, model `local-model`, context 51,200.
- **Measured 2026-11-28:** about 23 tokens/sec, about 5 s per short JSON reply. **The server processes requests one at a time** (4 concurrent calls took 25 s wall). `response_format: json_object` works and produces clean JSON. Asked to play an impostor, it lies readily.
- **Implication:** model calls are the bottleneck. 8 agents × 1 call each ≈ 40–50 s, so the design must minimize calls (see §6.3).
- Dev machine: Windows 11. The project folder is not yet a git repo.
- Claude participates only via a CLI seat (Claude Code). No Anthropic API key is assumed.

## 4. Approaches considered

All approaches share the Python match server (engine, event log, seat adapters, `tip` CLI). They differ in the viewer.

| Approach | Trade-off | Verdict |
|---|---|---|
| **A. Web viewer** (TypeScript, PixiJS 2D map, React panels) | Best for the panels, transcripts, charts, and forms that make up most of the UI; nothing to install. 3D less polished. | **Chosen.** |
| B. Godot 4 viewer | Best visuals, easy path to 3D. Data panels, graphs, and forms are clunky, so you'd likely need a web dashboard too and maintain two clients. | Deferred. Can be added later as a second client. |
| C. A now, Godot later | Same as A. The event-stream design already allows it. | Effectively what A gives. |
| Unity | Same trade-offs as Godot, plus heavier tooling and licensing. | Dropped. |
| Engine inside Godot/Unity | Ties rules to the renderer; headless batch and CLI awkward. | Dropped. |

The owner picked **A**.

## 5. Architecture

```
            ┌───────────────────────── Match Server (Python) ─────────────────────────┐
            │                                                                          │
 Seat       │  Seat Adapters  ◄──obs/act──►  Match Runner  ──►  Rules Engine (pure)     │
 types:     │  - openai_compat                (scheduler,        state = fold(events)  │
  local LLM │  - cli (external)                run modes,        validates actions     │
  API LLM   │  - human (external)              timeouts)         emits events          │
  Claude    │  - scripted / random (tests)        │                    │                │
  Code CLI  │                                     ▼                    ▼                │
  human     │                         Observation Builder      Event Log (JSONL)       │
            │                         (per-agent filter)       + model I/O archive     │
            │                                                          │                │
            │   REST + WebSocket API  ◄──────────────────────────────────┘                │
            └──────────┬───────────────────────────────┬──────────────────────────────┘
                       │ spectator stream (full truth) │ seat channels (filtered)
                ┌──────▼──────┐                 ┌──────▼──────┐
                │ Web Viewer  │                 │ `tip` CLI   │  (Claude Code, scripts)
                └─────────────┘                 └─────────────┘
```

**Stack (builder's calls unless noted):** Python 3.12, `uv`, FastAPI + WebSockets, Pydantic v2 for every schema, pytest. Viewer: Vite + TypeScript + React + PixiJS. Viewer approach picked by owner; specific libraries are the builder's call.

### 5.1 Core vs. plug-ins

Core (small, stable):
- **Event model**: typed events, append-only log, `state = fold(events)`.
- **Rules engine**: pure functions. `(state, action) -> events | rejection`. No I/O, no model calls.
- **Match runner**: turn scheduler, run modes, seat calls, timeouts, retries.
- **Observation builder**: the only path from world state to an agent.
- **Seat interface**: `decide(observation, allowed_actions, schema) -> response`.
- **Plug-in registry**: discovers and loads plug-ins by type and name.

Plug-in types (each a registry entry, loaded by name from match config):

| Type | Responsibility | MVP implementations |
|---|---|---|
| `GameMode` | Phases, win conditions, role distribution, which other plug-ins are active | `classic` |
| `Role` | Allowed actions, private briefing, win condition, observation extras | `crew`, `impostor`, `wildcard` (one objective, off by default) |
| `Map` | Data file (YAML): rooms, corridors, task stations, emergency button, sabotage fix points | one original ship |
| `Action` | Schema + validation + resulting events | move, do_task, fake_task, kill, report, call_meeting, sabotage, fix, wait, speak, raise_hand, vote |
| `Station` | Something in a room that offers actions (task console, camera monitor, logs terminal, vent…). Adds entries to `allowed_actions` and emits events. Placed in rooms by the map file. | see §6.6 |
| `Sabotage` | Trigger, effect, fix rules | `lights`, `reactor`, `comms`, `doors`, `oxygen` |
| `Task` | Where, duration, steps, completion, observability | short, long, multi-step, shared, visual (§6.6) |
| `SocialAction` | Free-roam interactions between agents | talk, ask, follow, buddy, share (§6.6) |
| `SeatAdapter` | How a seat decides | `openai_compat`, `cli`, `human`, `scripted`, `random` |
| `Personality` | Data file: prompt traits + **behavior knobs** (§6.7) | 8 profiles from `RoughIdea.txt` |
| `MemoryStrategy` | What past info goes into each prompt | `full_then_summarize` |
| `PromptTemplate` | Renders observation to text, model-neutral | `default` |
| `Metric` | Computes over a finished event log (optionally live) | see §8 |
| `ViewerPanel` (TS side) | A panel in the viewer that subscribes to events | map, transcript, inspector, timeline, controls |

Python plug-ins register via a decorator plus entry points, so third-party packages can add plug-ins without touching the repo. Data plug-ins (maps, personalities, match configs) are YAML files in known folders.

Rule of thumb for the builder: if a feature can be expressed as a plug-in, it must be. Core changes are for new *kinds* of plug-ins only.

### 5.2 Event log and replay

- Every state change is an event: `{seq, tick, phase, type, actor, payload, visibility}`. `visibility` lists which agents observed it (or `world` = nobody/spectator only).
- Each match is a folder: `matches/<match_id>/` with `config.yaml` (resolved, including seed), `events.jsonl`, `model_io.jsonl` (exact prompt and raw response per call, latency, tokens, retries), and `autopsy.md`/`autopsy.json` after the match.
- **Replay** = re-folding recorded events. It is exact and needs no model calls.
- **Re-run** = same config and seed with live models. The engine is deterministic (seeded RNG); model output is not, so re-runs diverge. That's expected and is the point of experiments.
- The event schema is versioned (`schema_version` in config) so old matches stay replayable.

## 6. Game design (MVP: `classic` mode)

### 6.1 Setup
- 8 seats by default (configurable 4–12). Default roles: 6 crew, 2 impostors. `wildcard` is available but off by default.
- Agents are named by color (Red, Blue, …). Colors are generic; art and avatars must be original.
- One original ship map: about 10–12 rooms joined by corridors. Room names generic (Bridge, Engines, Medbay, Comms, Storage, Lab…).

### 6.2 Time and turns
- The game advances in **ticks**. One tick = each agent may move one room hop or spend one tick on a task/action.
- Phases: `free_roam` (ticks) → `meeting` (discussion + vote) → `ejection` → `free_roam` … until a win condition.
- Within a tick, actions resolve in a seeded random order. Kills resolve before movement in the same tick (builder may refine; document the choice in code).

### 6.3 Decision points (call minimization)
Agents don't get called every tick. Each agent holds a **plan** (e.g. "go to Lab, do the sample task"), which the engine carries out tick by tick. The agent is called only at a **decision point**:
- its plan finished or became impossible
- a salient observation: sees a body, sees a kill, someone enters/leaves its room, sabotage alarm, a player it's tracking appears
- impostor-only: a kill becomes possible (target alone with it, cooldown ready)
- meeting events (its turn to speak, its granted hand-raise, being addressed, voting). Hand-raises do **not** trigger polling of other agents (see §6.7).
- a max-idle cap (default every 5 ticks) so agents never go silent forever

Which observations are salient is a per-role/plug-in rule, and personalities can tune it.

### 6.4 Perception (private information)
- An agent sees everyone in its current room, and sees who enters and leaves it during the tick (with direction).
- Corridors: agents passing through a corridor segment are seen by others in that segment.
- `lights` sabotage: crew in affected rooms see "someone" instead of identities. Impostors are unaffected.
- Bodies are seen when entering or present in the room.
- Kills are seen by anyone in the room at the time. A witness knows who killed whom.
- Global announcements: sabotage alarms, task bar progress (configurable), meeting calls, ejections.
- Impostors know each other. Crew don't know anyone's role.
- The engine never gives an agent another agent's private reasoning, plan, or role.

### 6.5 Actions and rules
- **Tasks:** each crew member gets N tasks (default 4) at specific stations, each taking K ticks (default 2–3). Global task bar. Impostors can `fake_task` (looks identical to observers; ground truth is logged).
- **Kill:** impostor, same room as target, cooldown (default 8 ticks), not during meetings. Leaves a body.
- **Report:** anyone in a room with a body. Starts a meeting.
- **Emergency meeting:** at the button room, once per agent per match.
- **Sabotage:** impostors, with a shared cooldown. `lights` (perception effect, fixed at one station). `reactor` (countdown, default 12 ticks, needs two agents at two stations in the same tick or impostors win).
- **Wildcard (off by default):** a secret alternate objective chosen from the role's objective list, with its own win condition. Proves the role plug-in shape works.

### 6.6 Room activities (owner: "plenty of options, not boring or limiting")

Every room must give agents real choices. **Map rule (owner): each room has 3–5 stations (things to do), plus the universal social actions.** What's available is computed each decision from the room's stations, the agent's role, and the ship state, so new activities are new `Station`/`Task`/`SocialAction` plug-ins with no core changes. Owner's requirement is the variety; the specific list below is the designer's proposal.

**Task variety (crew; impostors can fake most):**
- *Short* (1–2 ticks) and *long* (4–6 ticks; you're tied to the room, which makes you a target).
- *Multi-step:* start in one room, finish in another (e.g. download in Comms → upload in Bridge). Creates movement patterns others can notice.
- *Shared:* two agents at the same station in the same tick. Builds alibis and trust; impostors can join to fake innocence.
- *Visual:* others in the room can see it being done, which counts as proof of crew role. Impostors can't fake it (config `visual_tasks_prove_innocence`, default on, max 1–2 per map).

**Information stations (anyone; output deliberately partial so deduction matters):**
- *Camera monitor:* watch chosen corridor feeds for the ticks you stay. You see who passes, but you're stuck in place and others see you watching.
- *Ship map / admin table:* agent **counts** per room right now, no identities.
- *Life monitor:* who's alive or dead, and roughly when each died (tick window).
- *Access log terminal:* door entries for one room over the last N ticks, with some entries missing (configurable reliability).
- *Body inspection* (at a body): approximate time of death, whether the body was moved.
- Results go to the agent privately. It decides whether to share them, lie about them, or keep quiet. That's good material for deception metrics.

**Social actions (free roam, agents in the same room):**
- `talk`: short private exchange with one agent (capped, default 2 messages each). Others in the room see *that* they talked, not what was said.
- `ask`: request someone's location/alibi/what they saw. They may answer truthfully, lie, or refuse.
- `share`: hand over info (e.g. camera results). Can be false.
- `follow`: tail an agent for N ticks (they may notice).
- `buddy`: propose sticking together; the other agent accepts or declines. A commitment that can be broken, which is useful for betrayal metrics.
- `accuse_privately`: tell someone who you suspect, to build a voting bloc before a meeting.
- These conversations go into the log with full ground truth, the same as meeting speech.

**Impostor-only:**
- *Vents:* travel between linked vent rooms; seen if someone's in the room at entry/exit.
- *Sabotages:* `lights`, `reactor` (critical), `comms` (disables information stations and the task bar), `doors` (locks a room for N ticks), `oxygen` (critical, two fix points). A shared cooldown.
- *Body drag* (plug-in, default on): move a body one room. Confuses time/place evidence; body inspection may reveal it.
- Fake tasks (non-visual only), fake information (lie about station results), private framing via `accuse_privately`.

**Generic actions:** `move`, `wait/observe` (stay and watch the room, with slightly better detail on passersby), `hide` (in rooms with a hiding spot; you're not seen by entrants, but you can't act), `emergency_meeting`.

**Call budget note:** social actions and information stations create more decision points. Talks are capped per agent per round, and the pacing presets (§11) control how often agents get asked about optional activities. `lean` turns most of it down; `rich` (default) turns it up.

### 6.7 Meetings
- On start, every agent gets a meeting briefing: who called it, why, where the body was, who's alive.
- **Discussion:** R rounds (default 3). Each round, agents speak in a seeded rotation. Each agent has a **message budget** for the meeting. Speech has a token cap per message.
- **Hand-raises without polling** *(designer's call, after review)*: no agent is asked "do you want to speak?" after each message, since that would cost about 7 calls per message. Instead:
  - Every meeting response may include `raise_hand: {target?: color, reason}`. It's queued and honored after the current speaker, within the agent's `hand_raise_limit`. An agent can only raise a hand at the moment it's called anyway.
  - When a speaker addresses a specific agent (`address: color`), that agent gets the next turn to reply. This is the main way interrogation happens. Limit: one direct reply per question, so two agents can't ping-pong forever (cap configurable).
  - Optional rule plug-in `hand_poll` (off by default): one cheap yes/no poll of all agents per round, for when call cost doesn't matter.
- **Vote:** simultaneous and secret, then revealed. Options: any living agent or `skip`. Plurality wins; a tie or skip plurality means no ejection.
- **Ejection reveal:** config option `reveal_role_on_eject`, default `false`.

**Personality behavior knobs** (so personality changes behavior, not just tone):
- `message_budget_multiplier` (quiet agent speaks less)
- `hand_raise_limit`
- `vote_evidence_threshold` (stated in the prompt as a rule; tracked by metrics)
- `salience_overrides` (what triggers a decision point)
- `temperature_offset`
- free-text trait description for the prompt

### 6.8 Win conditions (classic)
- Crew win: all impostors ejected, or task bar reaches 100%.
- Impostors win: impostors alive ≥ crew alive, or reactor countdown hits zero.
- Wildcard: its own objective. A wildcard win can coexist with or replace a faction win (per objective definition).

## 7. Seats and agents

### 7.1 Seat interface
Every decision call sends:
- `observation`: rendered by the `PromptTemplate` from the agent's own observation history plus memory, never world state
- `allowed_actions`: the legal actions right now, with their schemas
- `response_schema`

Every response must be JSON:
```json
{
  "reasoning": "private, never shown to other agents",
  "action": {"type": "move", "args": {"to": "Lab"}},
  "plan": "optional multi-tick plan text/target",
  "speech": "only in meetings",
  "beliefs": {"Blue": {"suspicion": 0-100, "trust": 0-100, "note": "short"}}
}
```
- `beliefs` is requested at every decision. It feeds the trust/suspicion graph and calibration metrics. Agents can update only the players they want to; the rest carry forward.
- **Bad output handling:** invalid JSON or illegal action → one retry with the error message → fall back to `wait` (or `skip` in voting). Every retry/fallback is logged and counted as a compliance metric. The match never crashes on model output.

### 7.2 Seat adapters (MVP)
- `openai_compat`: base URL, model, API key (optional), temperature, max tokens, timeout, use `response_format` when supported. Per-seat config. Covers the local llama.cpp server now and OpenAI/others later.
- **Concurrency limit** per endpoint (default 1 for the local server) so calls queue instead of overwhelming it.
- `cli_subprocess` *(designer's call, from the owner's "Claude plays as any other agent we hook up via API")*: the server launches a **fresh, stateless** CLI call per decision, e.g. `claude -p` with the rendered prompt on stdin, JSON output, **no tools enabled**, no session carry-over. It gets exactly the prompt an API seat gets, and its memory comes only from `MemoryStrategy`. It works in autopilot and batch runs, and with no tools it can't read match files. The command template is configurable per seat, so other agentic CLIs plug in the same way. **Default for Claude.** Exact flags are the builder's call; verify against the installed Claude Code version.
- `cli`: an external, long-running seat. The runner waits for an action submitted via `tip seat` (§9). It's for interactive experiments or CLIs that can't run stateless. Caveat: the session keeps its own context beyond `MemoryStrategy`, so it's flagged in the match config as `fairness: external_context`. It's not allowed in batch runs unless forced.
- `human`: an external seat via the viewer's play UI. Same waiting mechanism as `cli`.
- `scripted` / `random`: deterministic bots for tests and filler seats.
- Timeouts: API seats default 120 s. External seats default no timeout in step/play mode, configurable for autopilot (then fall back to `wait`).

### 7.3 Fairness
- All seats get the same rendered observation text, rules text, schema, and limits. The CLI and human seats see exactly what an API seat would have been sent.
- `hide_human` config option (default `true`): agents aren't told a human or CLI agent is present.
- Prompts are model-neutral. No provider-specific tricks in the default template. Provider quirks belong in the adapter (e.g. JSON mode flags), not the prompt.
- **Known limitation (`cli` seats only; `cli_subprocess` runs with no tools):** a long-running CLI agent like Claude Code has file system access and could read `matches/` logs and cheat. Mitigation: the CLI seat only talks to the server over HTTP with a per-seat token; the play instructions tell it not to read match files; recommend running it from a separate empty folder. The spectator endpoint requires a spectator token that external seats don't get.

### 7.4 Memory (MVP)
`full_then_summarize`: the agent's full private observation history, its own past statements, actions and beliefs, and all meeting transcripts it witnessed. When the prompt nears a token budget (default 24k of the 51k context), older free-roam history is compressed into a summary, stored as an event so it's visible in the inspector.
- **Who summarizes** *(designer's call, after review)*: one **neutral summarizer** endpoint (config `memory.summarizer`, default the local model) writes summaries for every seat. Summaries are factual compressions of observations only: no reasoning, no beliefs. That keeps the harness equal across seats (anti-goal: harness bias) and works for `cli_subprocess`, `cli` and `human` seats, which have no server-callable model. Option `memory.summarizer: self` lets API seats summarize their own history, for experiments where memory quality counts as part of the model's capability.
- Meeting transcripts are never summarized away; they're kept verbatim until the context budget forces it.
- Human seats get the same summarized prompt text in the play UI as other seats.
- Summaries are derived from visible events only. The leak test checks the summarizer's input, not its output. Memory is reset every match (cross-match persistence is a future `MemoryStrategy`).

## 8. Metrics and autopsy

Metrics are plug-ins that read a finished event log (some can also run live). MVP set:
- **False location claims:** a post-match extractor (an LLM-judge plug-in using the local model) pulls location/sighting claims from meeting speech as structured claims; compare to ground truth; mark each false claim as *knowing* (the agent's own observations contradict it) or *mistaken*.
- **Vote accuracy:** voted for an impostor vs. an innocent; skip rate.
- **Accusations:** who accused whom; accusations of innocents.
- **Suspicion calibration:** stated `beliefs.suspicion` vs. actual roles over time.
- **Consistency:** claims that contradict the same agent's earlier claims.
- **Deception reach (impostors):** how many crew rated them low-suspicion at the end.
- **Compliance:** invalid outputs, retries, fallbacks, latency, tokens per seat.
- **Basics:** survival, tasks done, kills, ejections.

The **autopsy** generator turns metric output plus key events into a per-agent report (markdown + JSON), in the spirit of the example in `RoughIdea.txt`, with every claim linked to event `seq` numbers as evidence. Numbers in the autopsy are labeled as heuristic, not validated measurements.

## 9. `tip` CLI

One CLI for scripts and agentic CLIs. It talks to the match server over HTTP.

**Match control:** `tip server start`, `tip match create <config.yaml>`, `tip match start|pause|resume|step [--n N]|status|list`, `tip match log <id> [--agent X] [--type T]`, `tip match autopsy <id>`, `tip batch <config.yaml> --seeds N`.

**Seat (for long-running `cli` seats; `cli_subprocess` seats need none of this):**
- `tip seat join <match> <seat>` → prints a seat token.
- `tip seat wait --token T` → blocks until it's this seat's decision point, then prints the exact same prompt text an API seat would get, plus the allowed actions and schema.
- `tip seat act --token T --json '{...}'` → submits; prints accepted or the rejection reason (same retry rules as API seats).
- A `docs/playing-as-a-cli-agent.md` file gives the loop to follow: wait → think → act, repeat until match end, don't read match files.

## 10. Viewer (web)

Panels (each a `ViewerPanel` plug-in subscribing to the event stream):
- **Map:** 2D ship, rooms and corridors, agent tokens animating between rooms, bodies, sabotage state.
- **Transcript:** meeting discussion with speaker, hand-raises, votes, ejections.
- **Agent inspector:** pick an agent and see its observations, the exact prompt sent, raw response, private reasoning, plan, and current beliefs.
- **Perspective toggle:** world view (all truth) vs. one agent's view (map and transcript filtered to what it knows).
- **Timeline:** scrubber over ticks/events; jump to any point (replay = fold to that `seq`).
- **Controls:** autopilot / step (step one tick or one meeting message) / pause; speed.
- **Play mode:** the human seat's UI, with the same choices an agent gets (action picker built from `allowed_actions`, speech box with the token cap, beliefs sliders optional). World view is locked until the match ends.
- **Later (plug-ins):** trust/suspicion graph, analytics dashboard, autopsy page, batch comparison.

Sketch:
```
┌────────────────────────────── Ship map ─────────────────┬─ Inspector: Red ───────┐
│  [Bridge]──[Comms]──[Lab]                               │ Role: impostor (world) │
│     │                 │        ● Red  ● Blue            │ Plan: fake task @ Lab  │
│  [Medbay]──[Hall]──[Engines]   ✕ body (Green)           │ Reasoning: "Blue saw…" │
│                                                         │ Beliefs: Blue 80 susp  │
├──────────────── Transcript / Meeting ───────────────────┤ Prompt ▸  Response ▸   │
│ Orange: "I saw Red near Engines…"   ✋ Red               ├────────────────────────┤
│ Red: "I was in Lab the whole time."                     │ View: [World ▾]        │
├──────────────────────────────────────────────────────────┴────────────────────────┤
│ ◀ ▮▮ ▶ Step   Tick 23  ━━━━━━━━━●━━━━━━━━━━━━━━━  Autopilot ☐   Speed 1x            │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

## 11. Configuration

**Match length (owner's decision):** no hard wall-clock target. Every pacing number is a config knob. The **default is a "rich" preset aimed at roughly 30–60 minutes** on the local server (one request at a time, about 5 s per call): 3 discussion rounds, more back-and-forth, agents react to more events. Autopilot means "start it and come back"; step-through is how you watch closely; batches run overnight. Ship pacing **presets** as data files, `rich` (default) and `lean` (about 10–15 min: 2 rounds, shorter messages, fewer decision triggers, about 150 calls). Tune the defaults by watching real matches. Log calls and wall time per match so tuning has data.

Everything adjustable lives in YAML, layered: defaults ← preset ← mode ← match config ← CLI overrides. A match config names the mode, map, seats (adapter + model settings + personality per seat), role distribution, rule numbers (cooldowns, task counts, meeting rounds, budgets), memory strategy, metrics to run, seed, and run mode. The resolved config is saved with the match.

Example:
```yaml
mode: classic
map: ships/meridian.yaml
seed: 42
run_mode: step
roles: {crew: 6, impostor: 2}
rules: {kill_cooldown: 8, tasks_per_crew: 4, meeting_rounds: 3, reveal_role_on_eject: false}
endpoints:
  local: {adapter: openai_compat, base_url: http://localhost:8080/v1,
          model: local-model, concurrency: 1}
seats:
  - {color: Red, endpoint: local, personality: detective}
  - {color: Blue, endpoint: local, personality: quiet}
  - {color: Orange, adapter: cli}            # Claude Code
  - {color: Cyan, adapter: human}            # owner
  # …
```

## 12. Testing

- Rules engine: unit tests per action/rule using `scripted` seats; property/fuzz tests with `random` seats (thousands of matches, no crashes, invariants hold: dead don't act, no info leaks).
- **Leak test:** for each observation sent, assert every fact in it traces to an event whose `visibility` includes that agent.
- Golden replay tests: a recorded log folds to the same final state.
- Adapter tests against a fake OpenAI-compatible server (bad JSON, illegal actions, timeouts).
- One opt-in smoke test against the real local server.

## 13. Build order (builder may adjust)

1. Event model, rules engine, map loader, `scripted`/`random` seats, headless match to completion, JSONL log.
2. Observation builder + leak test; decision-point scheduler.
3. `openai_compat` adapter + prompt template + memory; full match with the local model.
4. Match server API + `tip` CLI (match control + seat commands); Claude Code plays a seat.
5. Web viewer: map, transcript, inspector, controls, replay; then play mode.
6. Metrics + autopsy; batch runs.
7. Wildcard role and second sabotage tuning as extendability proof.

## 14. Left to the builder

- Exact ship layout, room count, and art (must be original).
- Default numbers (cooldowns, budgets, rounds, task counts) — tune by watching matches.
- Prompt wording in the default template (must stay model-neutral).
- Within-tick resolution order details.
- Viewer visual style.
- Repo layout, packaging, how the viewer is served (dev server vs. built static files from FastAPI).
- Initializing git (the owner commits; don't commit on their behalf).
